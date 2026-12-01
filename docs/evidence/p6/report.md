# P6 evidence: autoscaling and live patch, 2026-11-30

All runs on the server Mac against the kind cluster. The load tests ran with 10,000 seeded active listings (NFR-001), deleted afterwards.

## Autoscaling, api: `tests/load/run.sh` (`api/`)

Passes. Run at 11:30 UTC on main 3377973 (#79).

- waldo-api went from 1 to 2 replicas at 11:31:50, a minute into the ramp, and reached 4 (the maximum) by 11:32:21. It stayed at 4 through the hold at 120 to 270% of the CPU target.
- The load stopped at about 11:37:25, and waldo-api was back at 1 replica (MINPODS) at 11:39:26.
- Search p95 was 8.99 ms against the 2 s limit, with 0 failed requests out of 53,740. k6 exited 0.

## Autoscaling, api and matcher: `MATCHER=1 tests/load/run.sh` (`api-and-matcher/`)

Passes. Run at 15:21 UTC on main 0ac3549, with the matcher's load shedding and tolerant probes (#82) and k6 running in the cluster (#83).

- waldo-matcher went from 1 to 3 replicas (the maximum) at about 15:22 and **stayed at 3 through the hold**, each pod at about 1,900% of its 50m CPU request. It was back at 1 at about 15:29, after the load stopped.
- waldo-api went 1 to 4 and back to 1 in the same run.
- 0 failed requests out of 57,758: 0 of 52,309 searches and 0 of 5,449 embeds. Search p95 was 25.46 ms. k6 exited 0.
- No matcher pod went unready during the load. The HPA's only "pods might be unready" warnings came from the deploy's rollout 18 minutes earlier.

The same run before those fixes is in `matcher-first-run/`. It failed: 99.23% of embeds failed, k6 exited 99. kubectl port-forward pinned all embed load to one matcher pod. At its 1-core limit that pod failed its 1-second readiness probe, so the HPA stopped counting it, scaled 3 to 1, and the ReplicaSet removed the busy pod, which ended the port-forward. Without a back-off, k6 then retried the dead port about 5,000 times a second. #82 made the matcher shed load with a fast 503 (a bounded queue in front of the model) and gave its probes 30 seconds of tolerance. #83 runs k6 as a pod behind the matcher's Service and backs off after a failure.

## Live patch: `tests/load/live-patch.sh` (`live-patch/`)

Passes: zero failed requests across four rolling restarts. Run at 14:29 UTC on main fe942bd (#80, the preStop wait), with the threshold fix from #83.

- 7,200 requests at 20 a second for 6 minutes through the frontend: the page, the listing search and the health check. 0 failed (`http_req_failed rate==0`), 7,200 of 7,200 checks passed, p95 9.57 ms.
- Rolling restarts during the traffic: waldo-api 14:30:10 to 14:30:26, waldo-matcher to 14:30:32, waldo-frontend to 14:30:38, waldo-worker to 14:30:44.
- An earlier run used `http_req_failed: ["count==0"]`. k6 rejects that, because `http_req_failed` is a rate, so it sent no traffic and proved nothing. #83 changed the threshold to `rate==0`.

## Listing creation: `tests/load/create.sh` (NFR-002, `nfr-002/`)

Passes. NFR-002 asks for listing creation to return within 3 seconds, not counting asynchronous matching. Run on 2026-12-02 at 14:35 UTC on the server, with the default settings (#102): 6 throwaway accounts, 2 listings a second for 2 minutes, each listing created and given a photo, all accounts deleted at the end.

| | p95 | max | limit |
|---|---|---|---|
| `POST /listings` (NFR-002) | 25.66 ms | 187 ms | 3,000 ms |
| photo upload | 40.71 ms | 282 ms | 5,000 ms (the test's own) |

- 241 iterations, 0 of 494 requests failed, 482 of 482 checks passed; k6 exited 0.
- The listings stayed drafts, so nothing was matched and nobody was notified.
- The first trial runs of the script failed: 1 of 240, then 40 of 121 listings created, the rest 401. Two cookie bugs in the test, not the api: k6 empties each VU's cookie jar between iterations, and registering the accounts one after another in one jar ended each previous account's session. Both are fixed in #102.

## Failure injection: `tests/failure/inject.sh` (SRS section 11)

Run on the server on 2026-12-01 between 05:28 and 05:33 UTC, all six scenarios in one go: 19 of 20 checks passed. The 20th was a bug in the script, not in the system (below). The raw `results.txt` and console output are on the server Mac in `~/waldo-failure-report/`; this section is the record kept in the repository.

| Scenario | SRS expectation | Result |
|---|---|---|
| crash | Kubernetes restarts the pod; readiness keeps traffic away until it is ready | The api answers again after its pod is deleted. A replacement pod was made. |
| matcher down | Listing creation succeeds; the job retries and stays visible; the user is not blocked | Upload and publish work with the matcher at 0. The job waits (1 scheduled for retry) and the photo gets its embedding once the matcher is back. |
| storage down | The upload fails with an actionable message and leaves no broken reference | 503 "Photo storage is unavailable. Try again shortly."; no photo row on the listing; the same upload works after the restore. |
| database down | A controlled 503; readiness fails; no false success | Readiness fails, no request succeeds, and it recovers with no manual step with the data intact. The status was a **504** from the frontend's proxy: with no api pod ready, nginx waited out its 60 second timeout. See below. |
| worker down | The backlog is visible; retries are bounded; no duplicate matches | 2 jobs waiting in the queue; the queue drains after the restore; no duplicate match rows. |
| bad release | The release is halted or rolled back | Kyverno's `verify-waldo-images` refused the pods at admission, because the tag does not exist and its digest cannot be resolved and verified. `helm upgrade --atomic` failed and rolled back (revision 102 superseded, 103 failed, 104 deployed). Every deployment stayed available and the site kept answering. |

Afterwards all 7 workloads were ready, the release was `deployed`, and the throwaway account was deleted.

**The one failed check** was in the crash scenario. The script read the first api pod as soon as the api answered. Since the `preStop` wait of the live patch step, the deleted pod keeps serving for 5 seconds, so the api answered at once while the old pod was still listed first, and the script reported "no replacement pod". Kubernetes had made one. The script now waits for the deleted pod to go and takes the replacement from the ready pods; the rerun of `crash` passed.

**The 504** was the one place the SRS was not met: it asks for a controlled 503. The decision is to fix it, not to accept 504. The frontend's nginx now gives up on an unreachable api after 5 seconds and answers 503 with a JSON body in the api's own shape and `Retry-After: 5`. Only errors nginx makes itself are mapped; the api's own error responses pass through. `inject.sh` now requires the 503 and the header, so the next run on the server checks it.
