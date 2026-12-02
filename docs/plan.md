# Waldo project plan

Lost and found platform with image-based matching, delivered through a full DevSecOps and MLOps pipeline. This is the SPE (CSE 816) final project. The requirements live in [srs/README.md](srs/README.md); this file says how and in what order we build them.

Where this plan and the SRS disagree, this plan wins. The differences are:

- Docker Hub instead of GHCR (the course rubric asks for Docker Hub).
- ELK added for logs (rubric). Prometheus and Grafana stay for metrics.
- HashiCorp Vault for runtime secrets (rubric). Ansible Vault only for bootstrap variables.
- Jenkins runs on the server Mac and deploys locally (ADR-005). The GitHub webhook reaches it through ngrok; Tailscale is not used.

## Rubric mapping

| Rubric item | Where it is covered |
| --- | --- |
| Jenkins with GitHub hook trigger | P0, webhook through ngrok |
| Docker and Compose | P1 |
| Ansible playbooks, roles for the advanced mark | P0 `helm_deploy`, `jenkins`, `ngrok`; P1 roles; P6 cleanup |
| Kubernetes | kind on the server Mac, Helm charts |
| ELK with a Kibana dashboard | P5 |
| Push to Docker Hub | P0 |
| UI change visible on refresh | P0 exit gate, demo step 7 |
| Vault | P6 |
| HPA | P6 |
| Live patching | P6, rolling update with readiness probes |
| Innovation | matcher model gate and canary release (P3), signed images with Kyverno (P4) |
| MLOps and DevSecOps domain marks | P3 and P4 |

## Infrastructure

- **Server Mac** (MacBook Air M5, 16 GB): Jenkins (native, `localhost:8081`), Colima capped at 10 GB, kind, and later Vault, ELK, Prometheus and Grafana. The app is served at `localhost:8080`.
- **ngrok** on a static free domain exposes only `/github-webhook/`; every other path returns 404, so the Jenkins UI stays private.
- **Dev laptops**: code and open PRs only. Images are arm64.
- The server is set up with `deploy/ansible/provision.yml`; secrets live in `~/.waldo-secrets.yml` outside git. Steps are in [runbook.md](runbook.md).

## Stack (confirmed, ADR-001)

- Frontend: React with Vite, served by nginx
- API: FastAPI, modular monolith
- Worker: RQ on Redis
- Matcher: FastAPI service with a small pretrained ONNX embedding model
- Data: Postgres with pgvector, SeaweedFS (S3-compatible) for images. MinIO no longer publishes images, so it was replaced.
- Auth: cookie sessions with CSRF protection

## Pipeline

Runs on every push. Stages after "Push to Docker Hub" only run on `main`.

1. Gitleaks (secrets)
2. Lint and unit tests, Hadolint on Dockerfiles
3. Model gate (P3 onwards)
4. Semgrep
5. Trivy filesystem and config scan
6. Build images
7. Trivy image scan
8. Syft SBOM
9. Push to Docker Hub, tag is the git SHA
10. Cosign sign and attest (main)
11. Ansible and Helm deploy (main)
12. Smoke test (main)
13. ZAP baseline (main)

Kyverno `verifyImages` on the cluster rejects unsigned images. Deploys are rolling (`maxUnavailable: 0`) with readiness probes, which is what makes live patching work.

## Phases

### P0: Walking skeleton

Done: repo, CODEOWNERS, PR template, hello-world frontend, Helm chart, Jenkinsfile, and the Ansible roles `helm_deploy`, `jenkins` (configuration as code) and `ngrok` (webhook tunnel). The server Mac runs Colima, kind, Jenkins and ngrok, the Docker Hub and GitHub credentials are loaded, and the GitHub webhook triggers builds. ADR-005 is written.

Still to do: branch protection on `main` (one approval plus the `continuous-integration/jenkins/pr-merge` check).

- SRS: NFR-004, NFR-014, NFR-020, AC-11, ADR-005
- Exit: a merged PR changes the footer version at `localhost:8080` with no manual step. Met with PRs #2 and #4.

### P1: App skeletons

Every service gets a multi-stage Dockerfile, `.dockerignore`, non-root user, pinned base image, health and metrics endpoints and a Helm subchart.

- Services: api (`/health/live`, `/health/ready`, `/metrics`), worker, matcher (`/health`, `/ready`, `/model-info`, `/metrics`), Postgres with pgvector, Redis, SeaweedFS.
- Also: compose file for local dev, DB migration tool, structured JSON logs with request ids, Hadolint in CI, unit-test scaffolding, Makefile, reduced-resource profile doc, ADR-001.
- Ansible roles: `colima`, `kind` (`jenkins`, `ngrok` and `helm_deploy` exist from P0).
- SRS: FR-027, FR-028 (endpoints), NFR-013, NFR-015, NFR-016, NFR-020, AC-10
- Exit: `docker compose up` works locally and the pipeline deploys all services to kind with probes green.

Done: all seven workloads deployed by the pipeline with probes green, compose stack, Alembic migrations with pgvector, the shared `services/common` package, JSON logs with request ids, Makefile, ADR-001 and the reduced-resource profile ([resources.md](resources.md)). The P4 gates started early: Gitleaks, Hadolint, Semgrep, Trivy (repo and images) all block, and Syft SBOMs are archived.


### P2: Core product

Two sub-phases, each shipped as small vertical slices.

**P2a: accounts, listings, search**

- Roles (visitor, user, moderator, admin), cookie sessions, CSRF, rate limits.
- Listings with the lifecycle, upload validation and re-encoding, SeaweedFS storage, browse, search, filters, pagination.
- Guided create form with photo preview, profile, account deletion, accessibility basics.
- ADR-003, ADR-004, ADR-006.
- SRS: FR-001 to FR-011, FR-030, NFR-001, 002, 007, 011, 012, 017, 018, 019. AC-01, 02, 03.

Done so far: accounts with cookie sessions, CSRF and rate limits (ADR-006); listings with the lifecycle and the create, edit and my-listings pages; photo upload with validation, re-encoding, SeaweedFS storage and visibility-checked serving (ADR-003), the photo picker, gallery and photo management in the UI; public browse and search with text search, filters, sorting and paging (`GET /listings` and the Browse page); the account page with name and password changes (signing out other devices) and account deletion that also removes the user's photo files; and an accessibility pass (NFR-012): a title for every page, a skip link, focus moved to the new page's heading after navigation and kept on a sensible control after confirm steps, photo removal and form errors, focus rings on every control, no sideways scrolling at 320 px, and axe-core checks on every page in the frontend tests. Next: P2b.

**P2b: claims and moderation**

- Claim flow with private proof; accept, reject or ask for info; resolve.
- Report listing, moderator queue, audit trail, in-app inbox, admin settings.
- Object-level authorization tests.
- SRS: FR-018 to FR-026, NFR-008 to 010. AC-07, 08, 09.

Exit: the full lost, found, claim, resolve and moderation story works on the cluster.

Done so far: the claims api (ADR-012). A claimant sends private proof; the owner asks questions, accepts or rejects; either side confirms the return, which resolves the listing and closes the other claims. Only the two parties and moderators can see a claim, and moderators can reject but not accept. Decisions go to a new audit trail and both sides get inbox notifications. Partial unique indexes and status-checked updates hold the rules under concurrent requests. The claims UI: "This is mine" or "I found this" on a listing, a Claims page, and a claim page with the private details, the message thread and only the actions the api allows; claim notifications link to the claim. Reports and moderation api (ADR-013): users report listings; moderators get a queue per listing and hide, restore (to where the listing was) or remove it, dismiss reports, or suspend and reinstate ordinary users, whose sessions end at once. Every action is audited, and moderators can read the trail. The moderation UI: Report this listing on public listings, a Moderation page for moderators with the queue (hide, dismiss, suspend or reinstate the owner) and an audit trail page, and hide, restore and remove on the listing page itself. Admin settings api (ADR-014): admins change the match thresholds and upload limits, which apply from the next match job or upload, and make users moderators; every change is audited. The admin page: settings with their bounds and defaults, saving only what changed with the api's errors on the field, and making or unmaking moderators by email. P2b is done.

Exit met, checked on the cluster on 2026-12-01 in a browser: Alice's lost listing and Bob's found one, each with a photo, were matched by the worker in the high band (score 0.95, visual 0.92, model 1.1.0); Alice claimed the item from her matches, Bob accepted, they arranged the hand-over in the claim thread and Bob marked it returned, which resolved the listing; Alice reported a fee-for-return listing and a moderator hid it from the queue, after which Alice got 404 for it; the audit trail showed the claim and the moderation. The test accounts were deleted.

### P3: Matching and MLOps

- Pretrained embedding model. ADR-002 for model and licence, ADR-007 for weights and thresholds.
- Async match jobs with bounded retries, idempotency, and invalidation when a listing is edited.
- pgvector candidate ranking, score and confidence bands in the UI, feedback buttons.
- Match notifications (FR-017).
- Labelled set of 30 to 100 pairs, eval script, CI model gate.
- Inference metrics, versioned model layer, canary matcher release.
- SRS: FR-012 to FR-017, FR-029, NFR-003, NFR-006. AC-04, 05, 06, 14.
- Exit: the gate fails on a deliberately bad model and passes on the good one. A similar photo ranks high and a dissimilar one does not.

Done so far: the matcher serves DINOv2-small (ONNX, CPU) with `/embed` and `/similarity`, the weights pinned by sha256 in their own image layer, and input checks and inference metrics (ADR-002); embeddings in pgvector and a `match_listing` job that the api queues on publish, edits and photo changes, ranking the other kind by visual similarity, category, area and time, with idempotent upserts, retries and stale-match removal (migration 0006); and the matches api for owners (`GET /me/matches`, `GET /listings/{id}/matches`, and feedback with `PUT`/`DELETE /matches/{id}/feedback`), which shows a match only to the owners of its two listings while both are active, with the worker keeping any match that has feedback (migration 0007). The Matches page and a "Possible matches" section on the owner's active listing show each match with its band as a likelihood, the shared signals in words, and three feedback buttons. In-app notifications (FR-017): the worker notifies both owners once when a match first reaches the high band, naming only each owner's own listing, and `GET /me/notifications` with `POST /me/notifications/read` serve them (migration 0008). The header shows a Notifications link with the unread count, and the notifications page lists them newest first and marks them read when opened. The evaluation script and the model gate are in the matcher's test stage (ADR-007): on the seed set DINOv2-small scores recall@1 1.0 and AUC 1.0, and a deliberately bad colour-only model fails the gate at recall@1 0.5 and AUC 0.86. Checked on the cluster: a lost and a found photo of the same cat became a high match within a second and notified both owners. The evaluation set now has 56 pairs, 48 of them real two-view photos from Objectron (C-UDA-1.0): DINOv2-small scores recall@1 0.946 and AUC 0.998 against 0.25 and 0.81 for the bad model, the gate sits just under those scores, and the worker's visual floor rose from 0.25 to 0.5, which keeps every real pair and cuts look-alike candidates from 9.5% to 2.2%. The int8 export of the same model ships in the image as dinov2-small-int8 1.1.0 (ADR-011): the same scores on the 56 pairs at 60 ms per image instead of 129 ms, and both models pass the gate on every build. The shadow canary serves it beside the stable matcher: the worker copies half of its embeds to the canary, records latency, errors and the cosine with the stable embedding, and stores nothing it returns; promotion and rollback are a values change (runbook, Matcher canary). On the cluster, 47 shadow calls over 112 photos had no errors, ran at 69 ms against 141 ms, and agreed with fp32 at a mean cosine of 0.990 (none at or below 0.95), so int8 was promoted on 2026-12-01 and is the served model. P3 is done.

### P4: DevSecOps gates

One gate per PR, report-only first and then blocking: Gitleaks, Semgrep, Trivy fs, Trivy config, Hadolint, Trivy image, Syft, Cosign, Kyverno, ZAP.

- Hardening: read-only root filesystem, dropped capabilities, resource limits, NetworkPolicies. kind's own network plugin (kindnet) enforces them, so there is no Calico.
- ADR-008. Scan reports archived in Jenkins.
- SRS: section 9.2, section 10.1
- Exit: an unsigned image and an image with a known CRITICAL CVE are both rejected.

Done: every gate is in and blocking except Syft and ZAP, which only report. Images are signed with Cosign and the SBOM is attached. Kyverno rejects unsigned images in the `waldo` namespace and pods without limits or a non-root user. The chart has a default-deny NetworkPolicy plus one per service, and ADR-008 records the choices.

Exit met. Both rejections were shown on the server:

- **Unsigned image.** With the Kyverno policies applied and the policy reports clean (58 reports, no failures), creating a pod from an unsigned tag in `waldo` is denied (PR #40):

  ```
  Error from server: admission webhook "ivpol.validate.kyverno.svc-fail-finegrained-verify-waldo-images" denied the request:
  Policy verify-waldo-images failed: image is not signed with the Waldo Cosign key; ... no signatures found
  ```

- **Image with CRITICAL CVEs.** PR #50 (a throwaway, never merged) switched the frontend to an old nginx base with no patching. The Trivy image scan found 5 fixable CRITICAL and 23 HIGH findings, and the build stopped there, so nothing was pushed, signed or deployed:

  ```
  dheerajmurthy/waldo-frontend:160425ac (alpine 3.14.6)
  Total: 28 (HIGH: 23, CRITICAL: 5)
  curl     CVE-2022-32207  CRITICAL  7.79.1-r1  fixed in 7.79.1-r2
  curl     CVE-2023-23914  CRITICAL  7.79.1-r1  fixed in 7.79.1-r5
  libcurl  CVE-2022-32207  CRITICAL  7.79.1-r1  fixed in 7.79.1-r2
  libcurl  CVE-2023-23914  CRITICAL  7.79.1-r1  fixed in 7.79.1-r5
  zlib     CVE-2022-37434  CRITICAL  1.2.12-r0  fixed in 1.2.12-r2
  Stage "SBOM" skipped due to earlier failure(s)
  Stage "Push to Docker Hub" skipped due to earlier failure(s)
  ERROR: Fixable HIGH/CRITICAL CVEs in: frontend
  Finished: FAILURE
  ```

The first `main` builds with the Sign, Trivy config and ZAP stages have run, and the Cosign key and password are in `~/.waldo-secrets.yml`.

### P5: Observability

- ELK: Filebeat, Elasticsearch (single node, 512 MB heap), Kibana log dashboard.
- Prometheus and Grafana: application dashboard, infrastructure dashboard, alerts for service down, high error rate and queue backlog.
- Metrics from the SRS: request counts, matching jobs, inference duration, queue depth, pod health.
- ADR-009.
- SRS: NFR-015, section 10.4. AC-12.
- Exit: Kibana shows live app logs, Grafana shows traffic and matcher latency, and an injected failure fires the alert.

Done: Prometheus, Grafana, kube-state-metrics, Elasticsearch, Kibana and Filebeat are installed by `site.yml`, and ADR-009 records the choices. Grafana has an application and an infrastructure dashboard, Prometheus has seven alert rules, and Kibana has a "Waldo logs" dashboard that the logging chart imports.

Exit met, checked on the server on 2026-11-30 (the raw report and screenshots are in [evidence/p5](evidence/p5/report.md)):

- **Live logs.** Kibana shows the api, matcher and worker logs with request ids. `waldo.request_id : *` also matches startup lines with the id `-`, so the requests-only query excludes it.
- **Traffic and matcher latency.** After 20 `/embed` calls, Grafana showed a p50 of about 180 ms and a p95 of about 245 ms for inference, plus the two error requests (415 and 422).
- **Alert.** The worker was scaled to 0 through Helm at 06:32:56 UTC. DeploymentUnavailable went pending at 06:33:37 and fired a minute later. The worker came back at 06:38:25 and the alert cleared at 06:38:40.
- **Memory.** The kind node used 4.8 GiB of 9.7 GiB with everything running. The logging namespace is the largest at 2.2 GiB.

The same check found three problems, fixed in PR #67: Grafana was killed at its 256 Mi limit, Elasticsearch ran at its 1 Gi limit, and Kibana's top paths showed one row per listing id. Limits are now 512 Mi for Grafana and 1.5 Gi for Elasticsearch, and the api logs the route template as `waldo.route`. These fixes have not been checked on the server yet.

### P6: Advanced and resilience

- Vault with AppRole for Jenkins and Ansible. ADR-010.
- Ansible roles cleaned up.
- HPA on API and matcher, with a load test.
- Live patch: a deploy during traffic with zero failed requests.
- Failure injection from the SRS: matcher, storage, DB, worker, bad release.
- SRS: NFR-004, NFR-005, section 11. AC-13.
- Exit: the load test scales pods up and back down, and each failure scenario behaves as the SRS says.

Done so far (evidence in [evidence/p6](evidence/p6/report.md)): Vault holds the CI secrets, and Jenkins and Ansible read them with their own AppRoles (ADR-010). metrics-server and HPAs run on the api (1 to 4 pods) and the matcher (1 to 3). Under the k6 load test with 10,000 listings, the api went from 1 to 4 pods and back to 1 with a search p95 of 8.99 ms. The matcher went from 1 to 3 and back to 1 with 0 failed embeds out of 5,449, after it learned to shed load with a fast 503 and the load test moved into the cluster; the first run had failed, and why is recorded there. The live patch restarted the api, matcher, frontend and worker during steady traffic with 0 failed requests out of 7,200, thanks to a 5 s preStop wait. The Ansible roles are cleaned up: settings several roles share are in `inventory/group_vars/all.yml`, role variables carry their role's prefix, and `ansible-lint` passes at its strictest profile. Failure injection ran all six SRS scenarios on the server (matcher, storage, database, worker, bad release and pod crash) and each behaved as the SRS says except one status, 19 of 20 checks on the first run and the 20th a bug in the script. The exception was the database-down status, a 504 from the frontend's proxy where the SRS asks for a controlled 503; nginx now answers 503 with `Retry-After`, which the script confirmed on the server. P6 is done.

### P7: Freeze and demo

- Feature freeze.
- k6 or Locust run against NFR-001 and NFR-002, backup and restore test, rebuild-from-scratch test of the server Mac.
- Demo script rehearsed twice, backup demo recording, final report with rubric and SRS traceability.
- SRS: AC-15, AC-16.
- Exit: a clean rebuild reaches a working demo and the recording exists.

Done so far: NFR-001 (search p95 8.99 ms at 10,000 listings, P6) and NFR-002 (listing creation p95 25.66 ms, 0 of 494 requests failed) are measured on the server ([evidence/p6](evidence/p6/report.md)); the backup and restore round trip passed on the server, 9 of 9 checks (#100); the demo script with its prepare and cleanup scripts is written ([demo.md](demo.md)); the final report with rubric and SRS traceability is in [final-report.md](final-report.md); the rebuild-from-scratch test (Level 1, checklist in [rebuild.md](rebuild.md)) passed on its third run in 25 minutes, after two runs found cold-cluster deploy defects that #108 fixes ([evidence/p7](evidence/p7/rebuild.md)). The feature freeze started on 2026-12-02 at main 79daba24 (below). Still open: two rehearsals and the recording.

**Feature freeze, from 2026-12-02.** Until the demo, a pull request to `main` is only one of these:
- a fix for a defect, found in a rehearsal or otherwise, with how it was found in its description;
- a security fix that a pipeline gate requires, such as a base image or dependency update for a fixable HIGH or CRITICAL CVE that Trivy blocks;
- documentation and evidence: the report, the runbook, the demo script, the evidence files;
- the demo's footer PR (#112), merged live in step 1.

No new features, no refactoring, and no dependency upgrades for their own sake. Every PR still goes through review and the Jenkins check.

**Cut order if time runs out:** Should-priority items go first (FR-003, FR-016, FR-025, FR-026, FR-029, FR-030, and the Should NFRs). The mandatory rubric items stay.

## Git and PR workflow

- Trunk-based. Short branches off `main`, PR-only merges.
- One review from the other person, and a green Jenkins check.
- Squash merge. Conventional Commit style, short messages.
- PRs under about 300 lines.
- CODEOWNERS makes each of us review the other's area.
- Branch protection gets switched on once Jenkins reports a status check.

## Work split

- MJTheGreat3: Ansible, Jenkins, Kyverno, Vault, server Mac, CI.
- Dheeraj-Murthy: services, ML, frontend.
- Helm charts and docs are shared.

## Risks

| Risk | Plan |
| --- | --- |
| 16 GB is tight for ELK plus kind plus Jenkins | Colima cap of 10 GB, ES heap 512 MB, scale ELK to zero when not demoing |
| Server Mac sleeps or ngrok drops | `pmset` and `caffeinate`, keep on power; Jenkins and ngrok run under launchd with `KeepAlive`; runbook for manual deploy |
| ngrok unavailable or free-tier limits hit | switch the job to SCM polling until the tunnel is back |
| Another app takes port 8080 or the Docker context | Jenkins pins `DOCKER_HOST` to Colima; runbook covers freeing 8080 |
| Matcher model too heavy or inaccurate | small ONNX model, labelled set and gate catch regressions early |
| Time runs out | cut order above, mandatory rubric items protected |

## Demo script

The full script, with commands, timings, who presents what and fallbacks, is [demo.md](demo.md); `tests/demo/prepare.sh` gets the server ready and `tests/demo/cleanup.sh` removes the demo accounts afterwards. The outline:

1. Show the app and Grafana.
2. User A reports a lost item.
3. User B reports a found item.
4. Async match runs and a ranked suggestion appears.
5. Claim, accept, resolve.
6. Open a PR that changes the footer, merge it.
7. Show the Jenkins stages, then refresh and see the new version with no downtime.
8. Kibana shows the logs.
9. Matcher version and inference metrics.
10. Delete the matcher pod and watch it recover.
11. Kyverno rejects an unsigned image.
12. Load test, HPA scales.
13. Vault and the canary release.
14. Close with the architecture and the Git history.

## Open decisions

Confirmed (ADR-001): React, FastAPI, cookie sessions, SeaweedFS, Redis with RQ, pgvector. Still open: the embedding model (ADR-002, P3).
