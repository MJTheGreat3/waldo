# ADR-009: Metrics with Prometheus and Grafana, logs with Elasticsearch, Kibana and Filebeat

- Status: accepted
- Date: 2026-11-30

## Context

The course asks for a Kibana log dashboard, and the SRS asks for request counts, matching jobs, inference time, queue depth and pod health, with alerts for a service being down, a high error rate and a queue backlog. The whole cluster is one kind node on a 16 GB Mac, with Colima capped at 10 GB. The kind node used about 3.2 GiB before this work, so the monitoring and logging stacks have to be small and easy to leave out.

## Decision

**Metrics** run in a `monitoring` namespace, from the chart in `deploy/helm/monitoring`:

- **Prometheus** v3.15.1 with two days of retention, kept in a pod volume. It finds the api, matcher and worker through Kubernetes service discovery on the `http` port of their Services, one target per pod, and reads kube-state-metrics and itself. Its access is a Role in the `waldo` namespace only.
- **kube-state-metrics** v2.20.0, limited to the `waldo` namespace, so pod health comes from the API objects. There is no metrics-server and no cAdvisor scrape.
- **Grafana** 13.0.13, with the Prometheus data source and two dashboards provisioned from files in the chart: Waldo application (requests, 5xx ratio, latency, queue depth, worker jobs, matcher inference) and Waldo infrastructure (targets, pod readiness, restarts, replicas). The admin password is generated on first install and kept in a Secret.
- **Alerts** are seven rules in a ConfigMap: ServiceDown, DeploymentUnavailable, HighErrorRate (5xx above 5% for 5 minutes), QueueBacklog (more than 50 jobs for 5 minutes), FailedJobs, MatcherModelNotReady and PodRestarting. The rules and every dashboard query were checked with `promtool` when they were written.

**Logs** run in a `logging` namespace, from the chart in `deploy/helm/logging`:

- **Filebeat** runs on the node and reads the container log files of the `waldo` namespace only. Each service logs one JSON object per line. The object goes under `waldo.*`, because the top-level `service` field is an object in Elastic's schema and a plain string would be rejected. `@timestamp` comes from `waldo.ts`. Postgres and Redis log plain text, which goes through as `message`.
- **Elasticsearch** 9.5.6 runs as one node with a 512 MB heap and a 3 GiB volume. Security is on, over plain HTTP inside the cluster. The users are defined in files (a file realm), so nothing has to be set up after it starts. Filebeat's user can only write data streams that match `filebeat-*`; it writes `filebeat-waldo`.
- **Kibana** 9.5.6 has a "Waldo logs" data view and a "Waldo logs" dashboard, both created by a hook Job. The dashboard was built in the running Kibana and exported as saved objects, which the chart carries as a file. The services log the route template (`waldo.route`) next to the raw path, so the route panels show one row per route and not one per listing id.
- A lifecycle policy deletes logs after two days.

Both namespaces have a default deny on ingress and one allow per connection. The `waldo` namespace has one extra policy that lets only the Prometheus pod scrape the metrics ports of the api, matcher and worker. nginx returns 404 for `/api/metrics`, so the metrics are not public.

Both stacks are installed by the `site.yml` playbook, after the Waldo release. The reduced-resource profile leaves out the logging stack.

Image versions follow the same rule as the rest of the project: nothing newer than two weeks.

## Alternatives considered

- **kube-prometheus-stack.** Brings the Prometheus Operator, Alertmanager, node exporter and many dashboards. It is far heavier than this cluster needs, and a few plain manifests are easier to explain.
- **Loki and Promtail instead of Elasticsearch.** Much lighter, but the rubric asks for ELK and Kibana.
- **Fluentd or Logstash instead of Filebeat.** Filebeat is smaller and is enough to read files and ship JSON.
- **Alertmanager.** The alerts only show on Prometheus's Alerts page and in Grafana. Nothing sends a notification, which is acceptable for a demo on one machine.
- **Elasticsearch with security off.** It would remove the user files, but Kibana is exposed on a NodePort, and that would make it an open login to the logs.
- **Metrics in a persistent volume.** Two days of history is enough for the demo, and a pod volume keeps the chart simple.

## Consequences

- The limits of the logging stack add up to about 3.2 GiB. Measured on the server with everything running, the logging stack used about 2.2 GiB and the kind node 4.5 of 9.7 GiB. Kibana needed a 1 GiB heap, because 512 MB ran out of memory during startup. Elasticsearch's working set was 1023 MiB against a 1 GiB limit, and Grafana was killed for memory at 256 MiB while loading dashboards, so their limits are 1.5 GiB and 512 MiB.
- Prometheus loses its history when its pod is replaced. A rolling update of the monitoring release starts with no data.
- Prometheus logs a deprecation warning for Endpoints discovery. Switching to EndpointSlice needs a different role, new relabel labels and more RBAC, and can be done later.
- Egress is open in both new namespaces, because Prometheus, kube-state-metrics, Filebeat and Kibana need the API server and the address it is reached on differs between network plugins. Only ingress is restricted there.
- Filebeat runs as root and mounts `/var/log/containers` and `/var/log/pods` from the node, read-only. The Trivy config scan reports this as MEDIUM and LOW and it is accepted in the Jenkinsfile.
- A StatefulSet does not replace a pod that never became ready, even after a fixed upgrade. If Elasticsearch gets stuck, delete `elasticsearch-0`.
- The first install pulls about 1.5 GB of images. The Elasticsearch image once hit the kubelet's pull deadline and only got through on a retry.
- Grafana and Kibana are on host ports 3000 and 5601 only on a cluster created from the current `kind-config.yaml`. An older cluster needs `kubectl port-forward`.
