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
