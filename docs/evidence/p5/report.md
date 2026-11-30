# P5 server checks, 2026-11-30 11:39 IST

## Pods
```
NAME                                  READY   STATUS    RESTARTS     AGE
grafana-df7cdd45c-74gfp               1/1     Running   2 (8m ago)   10h
kube-state-metrics-7ccff5c869-rmnkg   1/1     Running   0            10h
prometheus-65f6b78599-7x2hk           1/1     Running   0            10h

NAME                      READY   STATUS    RESTARTS   AGE
elasticsearch-0           1/1     Running   0          71m
filebeat-8s2lz            1/1     Running   0          71m
kibana-58c94dfc7f-4hdqm   1/1     Running   0          71m

NAME                              READY   STATUS    RESTARTS   AGE
waldo-api-959845b58-cb6bt         1/1     Running   0          9m33s
waldo-frontend-7678f49598-cblzm   1/1     Running   0          9m27s
waldo-matcher-55b7578f7f-xlrn2    1/1     Running   0          9m15s
waldo-postgres-0                  1/1     Running   0          23h
waldo-redis-0                     1/1     Running   0          23h
waldo-storage-0                   1/1     Running   0          23h
waldo-worker-65c856649-kgh46      1/1     Running   0          9m6s
```

## Memory
```
NAME                  MEM USAGE / LIMIT    MEM %
waldo-control-plane   4.764GiB / 9.69GiB   49.16%

Colima VM (free -m):
               total        used        free      shared  buff/cache   available
Mem:            9922        5778        1074          71        3375        4144
Swap:              0           0           0

Per container inside the kind node (working set):
  logging     elasticsearch          1023 MiB
  logging     filebeat                 51 MiB
  logging     kibana                 1146 MiB
  monitoring  grafana                 156 MiB
  monitoring  kube-state-metrics       16 MiB
  monitoring  prometheus               52 MiB
  waldo       api                      83 MiB
  waldo       frontend                  6 MiB
  waldo       matcher                 202 MiB
  waldo       postgres                 27 MiB
  waldo       redis                     8 MiB
  waldo       storage                 157 MiB
  waldo       worker                   31 MiB
  totals by namespace (MiB): {'kube-system': 940, 'kyverno': 189, 'local-path-storage': 10, 'logging': 2221, 'monitoring': 223, 'waldo': 514}
```

## Matcher traffic (step 1)
- 20 x POST /embed with chelsea.jpg: all 200 (dinov2-small 1.0.0, onnxruntime 1.32.0).
- Plus one text/plain body (415, reason unsupported_type) and one non-image body (422, reason bad_image), so the errors panel has data.
- Inference in Grafana: p50 about 180 ms, p95 about 245 ms.

## Alert test (step 4)
Scaled through Helm instead of `kubectl scale`, so Helm keeps owning spec.replicas
(`helm upgrade --reuse-values --set worker.replicas=0`, then `=1`, with the chart at e8b202f; revisions 77 and 78).
- 06:32:56 UTC worker scaled to 0
- 06:33:37 DeploymentUnavailable{deployment="waldo-worker"} pending, firing one minute later (screenshot at 4m17s active)
- 06:38:25 worker back to 1, pod 1/1 Running (Kyverno admitted it)
- 06:38:40 alert gone (inactive)

## Problems found (not fixed)
1. Grafana is OOMKilled at its 256Mi limit while serving the dashboards:
   `lastState.terminated: reason=OOMKilled exitCode=137 finishedAt=2026-11-30T06:39:13Z`, 3 restarts.
   Liveness also failed while it restarted: `Liveness probe failed: Get "http://10.244.0.123:3000/api/health": connect: connection refused`.
   Loading a dashboard sometimes showed "Grafana has failed to load its application files" while it was being killed.
2. Elasticsearch working set is 1023 MiB against a 1Gi limit.
3. Kibana "Top paths" shows /listings/<id> per listing because the api logs the raw path, not the route template.
4. `waldo.request_id : *` also matches startup lines whose request_id is "-"; use
   `waldo.request_id : * and not waldo.request_id : "-"` for requests only (kibana-discover-requests.png).

## Files
- grafana-application.png, grafana-infrastructure.png (the infrastructure one shows the worker drop and recovery)
- kibana-discover.png (the query as asked), kibana-discover-requests.png (requests only)
- kibana-dashboard.png, waldo-logs-dashboard.ndjson (Kibana export with related objects: 8 objects, 0 missing references)
- prometheus-alert-firing.png
