# Waldo: final report

Waldo is a lost and found platform with image-based matching, delivered through a DevSecOps and MLOps pipeline. It is the final project for SPE (CSE 816), built by two people. This report says what was built, how each rubric item and each SRS requirement is covered, where the evidence is, and what is still open. The requirements are in [srs/README.md](srs/README.md), the order of work in [plan.md](plan.md), the decisions in [adr/](adr/), and the way to run everything in [runbook.md](runbook.md).

## 1. What it is

A person who lost something and a person who found something each report it with photos. Waldo compares the photos (a DINOv2 embedding) with the category, the place and the time, shows each owner a ranked list of candidates with the reasons, and notifies them when a match is strong. The owner of the found item reviews a claim with private proof, and the two arrange the return. Reports, moderation, an audit trail and admin settings keep it safe to run.

| Part | Technology | Notes |
| --- | --- | --- |
| frontend | React and TypeScript, served by nginx | accessible, tested with axe; proxies `/api`, and when no api pod is ready answers 503 with `Retry-After` (checked on the server by the failure injection's database scenario) |
| api | FastAPI, SQLAlchemy, Alembic | cookie sessions with CSRF, argon2id, rate limits, object-level authorization |
| worker | RQ on Redis | matching job with bounded retries and idempotent writes |
| matcher | FastAPI and ONNX Runtime | DINOv2-small int8, bounded queue that sheds load with a 503 |
| data | Postgres with pgvector, SeaweedFS (S3), Redis | photos are never in the database |
| platform | kind on the server Mac, Helm charts, Ansible | one Jenkins on the same Mac deploys locally |

## 2. The pipeline

A push to GitHub reaches Jenkins through an ngrok webhook (ADR-005). Every build, in order:

1. **Vault.** The Docker Hub user is read from Vault (ADR-010).
2. **Static checks.** Gitleaks, Hadolint, Semgrep, Trivy for the filesystem and for the rendered charts (ADR-008). Each blocks on its own threshold.
3. **Tests.** Unit tests and the matcher's model gate in each image's test stage, then the api's and the worker's integration tests against a throwaway Postgres, Redis and SeaweedFS.
4. **Images.** Build, Trivy image scan (a fixable HIGH or CRITICAL blocks), Syft SBOM.
5. **Publish (main only).** Push to Docker Hub, then Cosign signs each image by digest and attaches the SBOM. The Cosign key and the Docker Hub token are read from Vault by `withVault`.
6. **Deploy (main only).** Ansible pulls any image the node lacks, then Helm installs the release with `--atomic`; Kyverno admits only signed images. Unused images are pruned last. Then the smoke test and the ZAP baseline.

Pull requests run the first four stages. `main` is protected: one approval, a stale approval dismissed on a new push, the Jenkins check required, and no bypass, including for admins.

## 3. Rubric mapping

| Rubric item | Where it is covered | Evidence |
| --- | --- | --- |
| Jenkins with a GitHub hook trigger | multibranch job configured as code; webhook through ngrok that forwards only `/github-webhook/` | runbook, Set up the server; demo step 1 |
| Docker and Compose | one Dockerfile per service, multi-stage with a test target; `docker-compose.yml` runs the whole stack | `make up` |
| Ansible, roles for the advanced mark | twelve roles (`colima`, `kind`, `kyverno`, `vault`, `metrics_server`, `jenkins`, `ngrok`, `helm_deploy`, `monitoring`, `logging`, `node_images`, `node_prune`), shared settings in `group_vars`, tags per role, `ansible-lint` passes at its strictest profile | plan P6 |
| Kubernetes | kind, Helm charts for the app, monitoring and logging, NetworkPolicies, probes, HPAs | ADR-001, ADR-008 |
| ELK with a Kibana dashboard | Filebeat, Elasticsearch, Kibana, a "Waldo logs" dashboard imported by the chart | [evidence/p5](evidence/p5/report.md), ADR-009 |
| Push to Docker Hub | every `main` build, tagged by commit, signed | demo step 9 |
| A UI change visible on refresh | the footer change in the demo | demo steps 1 and 9 |
| Vault | AppRole logins for Jenkins and Ansible; the Docker Hub and Cosign secrets are read at run time | ADR-010, [evidence/p6](evidence/p6/report.md) |
| HPA | api 1 to 4 pods and matcher 1 to 3, with a k6 load test | [evidence/p6](evidence/p6/report.md) |
| Live patching | rolling restarts of four services during steady traffic, 0 of 7,200 requests failed | [evidence/p6](evidence/p6/report.md) |
| Innovation | the matcher's model gate and shadow canary release (ADR-007, ADR-011); signed images checked at admission by Kyverno (ADR-008) | plan P3 and P4 |
| MLOps domain | evaluation set, gate in CI that fails a bad model, versioned model with a checksum, canary and promotion | ADR-002, ADR-007, ADR-011 |
| DevSecOps domain | the security gates above, SBOMs, signing, admission control, NetworkPolicies, secrets in Vault | ADR-008, ADR-010 |

## 4. Machine learning

- **Model.** `dinov2-small`, exported to ONNX, pinned by revision and sha256 in its own image layer. The int8 export (version 1.1.0) is served: the same scores as fp32 at about half the time per image (ADR-002, ADR-011).
- **Evaluation.** 56 labelled pairs, 48 of them real two-view photos from Objectron (C-UDA-1.0) and 8 seed pairs. recall@1 0.946, recall@5 1.0, AUC 0.998. A deliberately bad colour-only model scores 0.25 and 0.81 and fails the gate (ADR-007).
- **Gate.** `eval.evaluate --gate` runs in the matcher's test stage for the served model and the fallback on every build. A change that matches worse does not ship.
- **Canary.** The worker copied half of its embeds to a second matcher serving int8, compared the answers and stored nothing it returned. 47 shadow calls: no errors, 69 ms against 141 ms, mean agreement 0.990. Promotion was a values change (ADR-011).
- **Scoring.** Visual 0.6, category 0.15, place 0.1, time 0.15, with bands at 0.75, 0.6 and 0.45 and a visual floor of 0.5 that keeps every real pair and cuts look-alikes from 9.5% to 2.2%. An admin can change the thresholds without a restart (ADR-014).

## 5. Security and privacy

- **Accounts.** argon2id, sessions in Redis, CSRF tokens, rate limits on sign-in, registration, uploads, claims and reports (ADR-006).
- **Authorization.** Every route checks the caller against the object. A stranger gets a 404 on someone else's claim, listing edit or photo; moderator and admin routes answer 404 to everyone else. Claim proof is visible only to the claimant, the owner and moderators, and a moderator opening it is recorded (ADR-012).
- **Uploads.** Type, size and content are checked, the image is re-encoded, and photos are served only by the api with a visibility check (ADR-003).
- **Audit.** Claim decisions, moderation actions, role changes and settings changes are recorded with the actor, the target and small details, never claim text (ADR-012, ADR-013, ADR-014).
- **Supply chain.** Every image is scanned, has an SBOM, is signed, and is refused by Kyverno if it is not signed with the Waldo key. Images with fixable CRITICAL CVEs never get pushed (plan P4, PR #50).
- **Network.** Default deny in the app namespace with one allow per connection; Prometheus may scrape only the metrics ports.
- **Secrets.** The CI secrets are in Vault; Kubernetes Secrets hold generated database and storage credentials; none is in an image.

## 6. Operations and resilience

- **Metrics and alerts.** Prometheus, kube-state-metrics and Grafana with an application and an infrastructure dashboard, and seven alert rules (ADR-009). An injected failure fired and cleared an alert ([evidence/p5](evidence/p5/report.md)).
- **Logs.** One JSON line per request with a request id, shipped by Filebeat to Elasticsearch and shown in Kibana.
- **Autoscaling.** metrics-server and two HPAs. Under 53,740 requests the api went from 1 to 4 pods and back with a search p95 of 8.99 ms against 10,000 listings. The matcher went from 1 to 3 and back with 0 failed embeds out of 5,449, after it learned to shed load; the first run failed, and why is recorded.
- **Failure injection.** Six SRS scenarios were run on the server: pod crash, matcher, storage, database and worker down, and a bad release. 19 of 20 checks passed on the first run and the 20th was a bug in the script (evidence in [evidence/p6](evidence/p6/report.md)). With the script fixed (#93) the crash scenario passed on a rerun, and with the nginx change (#95) the database scenario answered a controlled 503 with `Retry-After` on the server, so all six now behave as the SRS says; the database scenario passed again on 2026-12-02 with the 503 and `Retry-After` checked by the script ([evidence/p7](evidence/p7/report.md)).
- **Backup and restore.** `deploy/backup` saves the database and the photos and restores them after checking the backup (runbook, Backup and restore). `tests/backup/test.sh` passed on the server on 2026-12-01, 9 of 9 checks: a 3 second backup, a 24 second restore, the deleted listing and account back, and the photo byte for byte the same (results in #100). It passed again on 2026-12-02 after the rebuild, on a larger database ([evidence/p7](evidence/p7/report.md)).
- **Resources.** Minimum and measured memory and the reduced-resource profile are in [resources.md](resources.md).

## 7. Requirements traceability

### Functional

| ID | Where it is built | Verified by |
| --- | --- | --- |
| FR-001, 002 | accounts and sessions (ADR-006) | api unit and integration tests; sign-up and sign-in pages |
| FR-003 | account page: name, password, sign out other devices | frontend tests |
| FR-004 | roles `user`, `moderator`, `admin`, each route guarded; admins make moderators (ADR-014) | `test_moderation`, `test_admin` |
| FR-005, 006 | create form with photo picker; upload validation and re-encoding (ADR-003) | api tests; photo tests |
| FR-007, 008 | edit and withdraw; lifecycle `draft`, `active`, `claim_pending`, `resolved`, `closed` (withdrawn by the owner), `hidden`, `removed`, with checked transitions | `test_lifecycle` |
| FR-009, 010, 011 | browse, text search, filters, sorting, paging; detail with photos and no contact details | api and Browse tests |
| FR-012 to 014 | worker `match_listing` job; ranking and bands (ADR-007) | worker unit and integration tests; model gate |
| FR-015, 016 | matches shown only to the two owners while both listings are active; feedback `helpful`, `not_helpful`, `confirmed` | `test_matches` |
| FR-017, 025 | one in-app notification per owner when a match first reaches high; inbox with unread count | notification tests |
| FR-018 to 021 | claims with private proof, ask, answer, accept, reject, withdraw, resolve (ADR-012) | `test_claims`, Postgres tests, a browser run |
| FR-022 to 024 | reports, moderation queue with hide, restore, remove, suspend, audit trail (ADR-013) | `test_moderation`, Postgres tests, a browser run |
| FR-026 | admin settings for match thresholds and upload limits (ADR-014) | `test_admin` |
| FR-027, 028 | `/health/live` and `/health/ready` on every service; Prometheus metrics for requests, jobs, queue, inference | probes; the dashboards |
| FR-029 | `/model-info`: name, version, preprocessing | matcher tests |
| FR-030 | account deletion that also removes the photo files | api tests |

### Non-functional

| ID | Covered by | Result |
| --- | --- | --- |
| NFR-001 | search p95 under 2 s | 8.99 ms at 10,000 listings |
| NFR-002 | k6 `create.js`, listing creation p95 under 3 s | 25.66 ms in the default server run (0 of 494 requests failed, [evidence/p6](evidence/p6/report.md)) |
| NFR-003 | embedding time after warm-up | about 60 to 70 ms per image on one core |
| NFR-004 | start from documented commands; pod crash and rolling restart | failure injection; live patch |
| NFR-005 | HPAs on the api and matcher; Postgres, Redis and storage are single replicas, documented | load test |
| NFR-006 | RQ retries (10, 60, 300 s) and a failed registry; idempotent upserts | worker integration tests; matcher scenario |
| NFR-007 | argon2id | ADR-006 |
| NFR-008, 010 | authentication and object-level authorization on every route; proof visible only to the parties and moderators | authorization tests |
| NFR-009 | areas only, never coordinates; no emails in claim or match views | tests of the response shapes |
| NFR-011, 012 | guided create flow; keyboard, labels, focus handling, axe on every page | frontend tests |
| NFR-013 | tests in every service | about 300 test functions across the api, worker and matcher, and over 120 frontend tests |
| NFR-014, 015 | runs on kind with no cloud service; JSON logs with request ids, metrics, probes | the cluster |
| NFR-016 | measured memory and the `values-small.yaml` profile | resources.md |
| NFR-017 | Alembic migrations 0001 to 0011, applied by an init container | ADR-014 notes the rolling-update caveat |
| NFR-019 | limits on sign-in, registration, uploads, claims and reports | api tests |
| NFR-020 | configuration in the environment and Helm values; secrets not in images | Trivy and Gitleaks gates |

NFR-018 (current desktop and mobile browsers) was checked in Chromium, including a 320 px width, and with axe. Other browsers were not run.

### Acceptance criteria

| ID | Status | Evidence |
| --- | --- | --- |
| AC-01 to 03 | met | api and browser tests; the demo |
| AC-04 to 06 | met | the match shows in the browser within seconds; matching runs in the worker after publish |
| AC-07 to 09 | met | claims, moderation and authorization tests; a full-story browser run on the cluster |
| AC-10 | met | `site.yml` and `provision.yml`; the runbook has setup, backup and rebuild; a clean Level 1 rebuild passed in 25 minutes ([evidence/p7](evidence/p7/rebuild.md)) |
| AC-11 | met | the pipeline above |
| AC-12 | met | Prometheus targets, two Grafana dashboards, the Kibana dashboard |
| AC-13 | met | pod crash and failure injection; recovery visible in Grafana |
| AC-14 | met | `/model-info`, the gate, inference metrics |
| AC-15 | open | the demo script is written ([demo.md](demo.md)); the recording is not made yet |
| AC-16 | see section 9 | commit history |

## 8. Evidence index

| What | Where |
| --- | --- |
| Observability on the server: pods, memory, alert timeline, screenshots | [evidence/p5](evidence/p5/report.md) |
| Autoscaling, the failed and the clean matcher run, live patch, failure injection | [evidence/p6](evidence/p6/report.md) |
| Security gates: an unsigned image refused, a CRITICAL CVE stopping a build | plan P4 section |
| Why each choice was made | [adr/](adr/), 13 records |
| A clean rebuild of the cluster: three runs, the defects found, the timings | [evidence/p7](evidence/p7/rebuild.md) |
| Backup and restore after the rebuild, and the database-down 503 | [evidence/p7](evidence/p7/report.md) |
| How to run, back up, restore, recover | [runbook.md](runbook.md) |
| The demo and what to do when it goes wrong | [demo.md](demo.md) |

## 9. Team

Two people worked on one repository through pull requests, each reviewed and approved by the other, with `main` protected. The history has over 100 merged pull requests, and 57 and 52 commits by the two authors. In broad terms, Mathew built the platform and the pipeline: Ansible, Jenkins, Kyverno, Vault, the charts, NetworkPolicies, monitoring and logging, autoscaling, the load, live patch, failure and backup tests. Dheeraj built the services and the product: the api, the worker, the matcher, the frontend, the claims, moderation and admin work, and the model evaluation and canary. Both reviewed and fixed each other's work; several defects found in review are recorded in the pull requests.

## 10. Limitations and what is still open

- **Not yet done.** The recorded backup demo (AC-15).
- **Matcher data.** The evaluation pairs share a background across both frames, which is easier than real owner and finder photos, so the 0.5 visual floor is provisional. Embeddings are keyed by model version, so a listing not matched since the model changed needs a backfill job before it ranks against new listings.
- **Single node.** Postgres, Redis and SeaweedFS are single replicas on one machine. A node loss is a restore from backup, not a failover.
- **Notifications** are in-app only; there is no email.
- **Admins** are made in the database, by design. Moderators are made on the Admin page.
- **Disk.** The logging stack can fill the VM disk. Images no container uses are pruned at the end of each deploy, and the demo preparation script checks the disk.
