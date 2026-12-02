# Demo script

The live demo for the viva, and the script for the backup recording (AC-15). It covers SRS 14.2 and the plan's rubric items, in an order where nothing waits on anything slow. About 25 minutes for the core, plus optional steps if time allows. Both of us present: Dheeraj the app and the matching, Mathew the pipeline and the infrastructure (AC-16).

## The day before

- [ ] `main` is green and deployed, with no PRs waiting to merge.
- [ ] A one-line footer change is on a branch with its PR open and its check green: `demo/footer`, changing the footer to "Waldo · Lost & Found". It is merged live in step 1 and deployed by step 9.
- [ ] Rehearse once against the cluster, then run `tests/demo/cleanup.sh`.
- [ ] Record the backup video from a rehearsal that went through cleanly (see "Recording" below).

## 30 minutes before

```
DEMO_PASSWORD=... tests/demo/prepare.sh
```

If the site is empty (after a rebuild, say), first give it content to browse: `SEED_PASSWORD=... python3 tests/demo/seed.py` publishes 46 listings by eight accounts, with twelve strong matches between them (runbook, Rebuild from scratch). It leaves out the astronaut and brick photos, which the demo uses.

`prepare.sh` checks every part the demo shows and makes four accounts: `demo-alice`, `demo-bob` (users), `demo-mod` (moderator) and `demo-admin` (admin), all `@example.com` with `DEMO_PASSWORD`. It must end with "Ready for the demo." Each FIX line says what to do. Grafana (:3000) and Kibana (:5601) are mapped by the cluster's `kind-config.yaml`; only a cluster made before that needs the port-forward its FIX line gives.

Sign-ins are rate limited: 20 per client and 5 per account in 15 minutes, and every browser on the server Mac counts as one client. A rehearsal, `cleanup.sh` and `prepare.sh` in a row can use them up; `cleanup.sh` then says "too many attempts". Leave 15 minutes between the last rehearsal and the demo, which also lets the counters reset.

Open, each in its own window, at a size the room can read:

| Window | What | Signed in as |
|---|---|---|
| Browser profile 1 | `http://localhost:8080` | demo-alice |
| Browser profile 2 (or a private window) | `http://localhost:8080` | demo-bob |
| Browser profile 3 | `http://localhost:8080/moderation` | demo-mod |
| Grafana | Waldo application dashboard, last 15 minutes, refresh 10 s | admin |
| Jenkins | `http://localhost:8081/job/waldo/job/main/` | admin |
| Kibana | the "Waldo logs" dashboard | elastic |
| Terminal | repo root, large font | |

Photos are in the repo: `services/matcher/eval/data/astronaut-lost.jpg` (Alice), `astronaut-found.jpg` (Bob), `brick-found.jpg` as an item that is not a match, and `camera-found.jpg` for step 5. A listing cannot be published without a photo.

## The demo

| # | Who | Time | Step |
|---|---|---|---|
| 1 | Mathew | 1 min | Merge the footer PR. Jenkins starts a `main` build from the GitHub webhook (through ngrok). It runs in the background until step 9. |
| 2 | Dheeraj | 2 min | The app and the architecture |
| 3 | Dheeraj | 3 min | A lost item, a found item, and a match |
| 4 | Dheeraj | 3 min | The claim, private proof, and the return |
| 5 | Dheeraj | 2 min | Reporting and moderation, and the audit trail |
| 6 | Dheeraj | 2 min | The matching service: model, gate, canary |
| 7 | Mathew | 2 min | Kubernetes recovers a deleted pod |
| 8 | Mathew | 2 min | Kyverno refuses an unsigned image |
| 9 | Mathew | 4 min | The pipeline, and the new version with no downtime |
| 10 | Mathew | 2 min | Logs in Kibana, metrics and alerts in Grafana |
| 11 | Mathew | 2 min | Vault, autoscaling, failure injection: the evidence |
| 12 | Both | 1 min | Git history and close |

### 1. Start the pipeline (Mathew)

Merge `demo/footer` on GitHub. In Jenkins, show that a `main` build has started on its own: its cause is "Push event to branch main". Say it takes about 20 minutes, and we come back to it in step 9.

### 2. The app (Dheeraj)

Show the home page, Browse with its search and filters, and the footer's version and api status. One sentence on the architecture: React behind nginx, a FastAPI api, an RQ worker, a separate matcher service, Postgres with pgvector, SeaweedFS for photos, all on kind with Helm (AC-10).

### 3. Lost, found, matched (Dheeraj, AC-01, AC-04, AC-05, AC-06)

1. As **Alice**: New listing, Lost, "Astronaut photo", Other, Library, yesterday; add `astronaut-lost.jpg`; Publish.
2. As **Bob**: New listing, Found, "Astronaut picture found on a desk", the same place and day; add `astronaut-found.jpg`; Publish. Also publish a found "Brick" with `brick-found.jpg`.
3. In Grafana, point at the worker's jobs and the matcher's inference panels moving. The match ran in the background; publishing did not wait for it.
4. As **Alice**: Notifications shows a strong match. Matches shows Bob's listing in the **Strong match** band, with the reasons (the photos look very alike, same category, same place, around the same time). The brick is not there. Answer "Yes, this is it".

Say: the band is a likelihood, not a certainty. The photo signal comes from a DINOv2 model; the score also weighs category, place and time.

### 4. Claim and return (Dheeraj, AC-07, AC-09)

1. As **Alice**, from the match: open Bob's listing, then **This is mine**. Private details: "A NASA patch on the left shoulder and a pen mark on the back." Send claim.
2. Copy the claim's URL. Open it as **demo-mod** and then signed out, or as any third account. Signed out, it asks you to sign in. As the moderator it opens and says the view was recorded. Any other account gets **Claim not found**, and the proof is never in the page.
3. As **Bob**: Notifications, then Open the claim. Read the proof, Accept. The listing is now **Claim pending**, and nobody else can claim it.
4. As **Alice**: write "I'll collect it at the library desk at 5." As **Bob**: **Mark as returned**. The listing is **Resolved** and the claim **Returned**.

### 5. Moderation (Dheeraj, AC-08)

1. As **Bob**: publish a found listing, "Camera found", Electronics, with `camera-found.jpg`, saying "Pay a small fee and I will return it."
2. As **Alice**: open it, **Report this listing**, choose "Suspicious or a scam", add "Asks for a fee". Send.
3. As **demo-mod**: Moderation shows the listing with the report, and no reporter name. Add the note "Fee for return", then **Hide listing**. As Alice, the listing is gone (404).
4. As **demo-mod**: the Audit trail shows the hide with its note, and the claim's accept and return from step 4.

Optional, 1 minute: as **demo-admin**, the Admin page has the match thresholds and upload limits, and makes a user a moderator. Every change is audited.

### 6. The matching service (Dheeraj, AC-14)

```
kubectl --context kind-waldo -n waldo exec deploy/waldo-matcher -- \
  python -c 'import urllib.request; print(urllib.request.urlopen("http://127.0.0.1:8001/model-info").read().decode())'
```

It serves `dinov2-small-int8` 1.1.0, pinned by sha256, in its own image layer.
- **The gate:** the evaluation on 56 pairs (recall@1 0.946, AUC 0.998) runs in the test stage of every build and fails the build below its thresholds. A deliberately bad model fails it (ADR-007).
- **The canary:** int8 was promoted from a shadow canary after 47 live comparisons: no errors, half the time per image, mean agreement 0.990 (ADR-011).
- Show the inference latency panel in Grafana.

### 7. A pod is deleted and comes back (Mathew, AC-13)

```
kubectl --context kind-waldo -n waldo get pods -w &
kubectl --context kind-waldo -n waldo delete pod -l app.kubernetes.io/name=waldo-matcher
```

A replacement starts and turns ready. Meanwhile uploads and publishing keep working, because matching jobs wait and retry. In Grafana's infrastructure dashboard, pod readiness dips and recovers. Stop the watch with `kill %1`.

### 8. An unsigned image is refused (Mathew)

```
kubectl --context kind-waldo apply --dry-run=server -f tests/demo/unsigned-pod.yaml
```

The output is `denied the request: Policy verify-waldo-images failed: image is not signed with the Waldo Cosign key`. That image (`be9e4cb6`) was pushed before signing existed. Every image Jenkins pushes now is signed with Cosign, with its SBOM attached, and Kyverno checks the signature at admission. Images with CRITICAL CVEs never get that far: Trivy stops the build (P4 evidence, PR #50).

### 9. The pipeline and the new version (Mathew, AC-11)

Back in Jenkins, the build from step 1 walks through its stages:
1. Gitleaks, Hadolint, Semgrep and Trivy (filesystem and config).
2. The tests and the model gate, then the integration tests on a throwaway Postgres, Redis and SeaweedFS.
3. The image build, the Trivy image scan and the Syft SBOM.
4. Push to Docker Hub, then sign with Cosign. The keys come from Vault.
5. Ansible deploys with Helm, then the smoke test and the ZAP baseline run.

When it is green, refresh the app: the footer is the new one, and its version is the new commit. Nobody saw an error during the rollout. The live-patch test drove 7,200 requests through four rolling restarts with 0 failures (P6 evidence).

If the build is not done yet, show the previous `main` build's stage view, and come back at the end.

### 10. Logs and metrics (Mathew, AC-12)

- **Kibana**, the "Waldo logs" dashboard: requests by status, the slowest routes. Search for one `request_id` and show the matching api line.
- **Grafana**:
  - The Waldo application dashboard: requests, the 5xx ratio, latency, queue depth, worker jobs, matcher inference.
  - The Waldo infrastructure dashboard.
  - The alert rules: ServiceDown, HighErrorRate, MatcherModelNotReady and the others.

### 11. Evidence for what takes too long to run live (Mathew)

It is in `docs/evidence/p6/report.md`, and the reruns after the rebuild are in `docs/evidence/p7/`:
- **Vault:** `docker exec -e VAULT_ADDR=http://127.0.0.1:8200 waldo-vault vault status` shows it unsealed. Without `VAULT_ADDR` the CLI tries HTTPS and fails, since Vault listens on loopback without TLS. The Jenkins log of step 9 shows the Docker Hub and Cosign secrets read with the `jenkins` AppRole, and nothing in Jenkins' own credentials (ADR-010).
- **Autoscaling:** under the k6 load test the api went from 1 to 4 pods and back, with a search p95 of 8.99 ms, and the matcher went from 1 to 3 with no failed embeds.
- **Failure injection:** all six SRS scenarios pass: matcher, storage and database down, worker down, a bad release, and a pod crash. The database case answers a controlled 503 with `Retry-After` (rerun in P7).
- **Backup and restore:** `tests/backup/test.sh` passed 9 of 9 again after the rebuild: a 3 s backup, a 24 s restore, and the photo byte for byte the same (P7).

### 12. Close (both, AC-16)

```
git shortlog -sn origin/main
gh pr list -R MJTheGreat3/waldo --state merged --limit 200 --json author --jq 'group_by(.author.login) | map({(.[0].author.login): length}) | add'
```

Each of us says which parts we built: Dheeraj the services, ML and frontend; Mathew Ansible, Jenkins, Kyverno and Vault; and the Helm charts and docs together. End with the ADR list in `docs/adr` as the record of why things are the way they are.

## If something goes wrong

| Symptom | Do |
|---|---|
| The match does not show within a minute | The worker queue panel in Grafana; `kubectl -n waldo logs deploy/waldo-worker --tail 20`. Republish Bob's listing (edit and save) to queue it again. |
| A page answers 503 "The service is unavailable" | The api is not ready: `kubectl -n waldo get pods`. It recovers by itself; say so, it is the controlled failure from step 11. |
| The Jenkins build fails on a download (Debian, Docker Hub) | A network blip: rebuild. Use the previous build's stage view meanwhile. |
| The footer build is slow | Carry on; show it in the close. |
| Anything else | Switch to the recording. |

## Afterwards

```
DEMO_PASSWORD=... tests/demo/cleanup.sh
```

It deletes the four demo accounts with their listings, claims and photo files. Revert the footer only if wanted, with a normal PR.

## Recording (AC-15)

Record a full rehearsal, steps 1 to 12, at 1920×1080 with the terminal font enlarged. Keep the Jenkins build in the recording: it is the "full pipeline" part. Cut the waiting, not the steps. Store the file outside the repo, and keep its link in the final report.
