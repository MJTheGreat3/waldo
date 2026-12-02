# Runbook

## Set up the server (MacBook Air M5)

Everything runs on this one Mac as the logged-in user. Jenkins and ngrok are set up by Ansible; the steps below are the parts that are still manual.

### 1. Keep the Mac awake

```
sudo pmset -a sleep 0 disablesleep 1
caffeinate -dimsu &
```

Keep it on power and logged in (Jenkins and ngrok run as launchd user agents).

### 2. Tools

Only Homebrew and Ansible are needed by hand; `provision.yml` installs the rest.

```
brew install ansible
ansible-galaxy collection install -r deploy/ansible/requirements.yml
```

### 3. Container runtime and cluster

The `colima` and `kind` roles in `provision.yml` (step 5) set these up. For reference, they do the equivalent of:

```
colima start --cpu 6 --memory 10 --disk 60 --arch aarch64 --vm-type vz --mount-type virtiofs
docker context use colima
kind create cluster --config deploy/kind/kind-config.yaml --image <pinned kindest/node>
```

The frontend NodePort 30080 is published on the Mac at port 8080. For a smaller machine, change `colima_cpu` and `colima_memory` (see [resources.md](resources.md)).

### 4. Secrets file

Create `~/.waldo-secrets.yml` with mode 600. It is outside the repo and must never be committed.

```yaml
jenkins_secrets:
  DOCKERHUB_USER: <docker hub username>
  DOCKERHUB_TOKEN: <docker hub access token, Read & Write>
  GITHUB_USER: <github username>
  GITHUB_TOKEN: <classic token with the repo scope>
ngrok_authtoken: <ngrok authtoken>
ngrok_domain: <static domain>.ngrok-free.dev
```

```
chmod 600 ~/.waldo-secrets.yml
```

### 5. Jenkins and ngrok

```
cd deploy/ansible
ansible-playbook provision.yml -e @~/.waldo-secrets.yml
```

This runs seven roles, in order:

- `colima`: installs Colima, Docker and buildx, starts the VM at the size above, makes `colima` the Docker context, and adds a login agent (`com.waldo.colima`) so the VM starts again after a reboot. A running VM is never restarted; if its size differs from the role, the playbook prints a warning and resizing is a manual `colima stop` and rerun.
- `vault`: see Vault below.
- `kind`: installs kind, kubectl and Helm, and creates the `waldo` cluster on the pinned node image if it does not exist. An existing cluster is never recreated, since that would delete its volumes.
- `kyverno`: installs Kyverno, which admits only images signed with the Waldo key.
- `metrics_server`: installs metrics-server, which the HPAs and `kubectl top` need; it only applies when the cluster differs from the vendored manifest.
- `jenkins`: Jenkins LTS under launchd on `127.0.0.1:8081`, plugins from `plugins.txt` (a build's stages, grouped, are on its Pipeline Overview page from the Pipeline Graph View plugin), and configuration as code for the admin user, the `dockerhub`, `github` and `github-webhook-secret` credentials, and the `waldo` multibranch job. Builds always use Colima (`DOCKER_HOST`).
- `ngrok`: a tunnel on the static domain that forwards only `/github-webhook/` and returns 404 for everything else.

The playbook is safe to rerun, and one role can be run alone with its name as a tag: `--tags colima`, `vault`, `kind`, `kyverno`, `metrics_server`, `jenkins` or `ngrok` (`site.yml` has `helm_deploy`, `monitoring`, `logging` and `node_prune`). Settings that more than one role needs, such as the kube and Docker contexts and where Vault listens, are in `deploy/ansible/inventory/group_vars/all.yml`; everything else is in the role's `defaults/main.yml`. Change Jenkins settings in `roles/jenkins/templates/jenkins.yaml.j2`, not in the UI; UI changes are overwritten on restart.

Jenkins login: user `admin`, password in `~/.jenkins-secrets/JENKINS_ADMIN_PASSWORD`. The UI is only at `http://localhost:8081`.

### 6. GitHub webhook (repo admin)

In the repo, Settings, Webhooks, Add webhook:

- Payload URL: `https://<ngrok domain>/github-webhook/`
- Content type: `application/json`
- Secret: contents of `~/.jenkins-secrets/GITHUB_WEBHOOK_SECRET` (`pbcopy < ~/.jenkins-secrets/GITHUB_WEBHOOK_SECRET`)
- Events: pushes and pull requests

GitHub sends a ping on save. Jenkins logs `PING webhook received` in `~/.jenkins/jenkins.log`.

### 7. Branch protection (repo admin)

Settings, Branches, rule for `main`: require a pull request with one approval, dismiss stale approvals, require the `continuous-integration/jenkins/pr-merge` check, and do not allow bypassing.

### 8. Acceptance test

1. Change `services/frontend/public/index.html` on a branch, open a PR, get a review and a green check, merge.
2. Jenkins builds, pushes `<dockerhub-user>/waldo-frontend:<sha>`, deploys with Ansible and Helm, and smoke-tests.
3. `http://localhost:8080` shows the new commit hash in the footer.

## Metrics

`site.yml` installs Prometheus, Grafana and kube-state-metrics in the `monitoring` namespace, after the Waldo release.

- Grafana is at `http://localhost:3000` on a cluster created with the current `kind-config.yaml`. On an older cluster, which does not have that port mapping, run `kubectl --context kind-waldo -n monitoring port-forward svc/grafana 3000`.
- The user is `admin`. The password is generated on first install: `kubectl --context kind-waldo -n monitoring get secret grafana-admin -o jsonpath='{.data.password}' | base64 -d`.
- Prometheus has no public port. Use `kubectl --context kind-waldo -n monitoring port-forward svc/prometheus 9090`, then open the Status > Targets page. Prometheus, kube-state-metrics and the api, matcher and worker pods should all be up.
- Grafana has two dashboards in the Waldo folder: Waldo application (requests, 5xx ratio, latency, queue depth, worker jobs, matcher inference) and Waldo infrastructure (scrape targets, pod readiness, restarts, replicas).
- Alerts are rules in Prometheus (Alerts page): ServiceDown, DeploymentUnavailable, HighErrorRate, QueueBacklog, FailedJobs, MatcherModelNotReady and PodRestarting. There is no Alertmanager, so they only show on that page and in Grafana's alert list; nothing sends a notification.
- Metrics are kept for two days, in a pod volume that is lost when the Prometheus pod is replaced. Reinstalling the monitoring release starts with no history.

## Logs

`site.yml` also installs Elasticsearch, Kibana and Filebeat in the `logging` namespace. The small profile (`-e helm_profile=small`) leaves them out; use `kubectl logs` there.

- Kibana is at `http://localhost:5601` on a cluster created with the current `kind-config.yaml`. On an older cluster run `kubectl --context kind-waldo -n logging port-forward svc/kibana 5601`.
- The user is `elastic`. The password is generated on first install: `kubectl --context kind-waldo -n logging get secret elk-credentials -o jsonpath='{.data.elastic-password}' | base64 -d`.
- Filebeat ships the logs of the `waldo` namespace only. Each service logs one JSON object per line, which lands under `waldo.*` (`waldo.request_id`, `waldo.level`, `waldo.service`, `waldo.msg`). Open Discover on the "Waldo logs" data view and search `waldo.request_id : "<id>"` to follow one request.
- Logs are deleted after two days by a lifecycle policy, and Elasticsearch keeps them on a 3 GiB volume that survives a reinstall.
- The limits add up to about 3.2 GiB (Elasticsearch 1.5 GiB with a 512 MB heap, Kibana 1.5 GiB, Filebeat 160 MiB). Measured with everything running: the logging stack used about 2.2 GiB, and the kind node 4.5 of 9.7 GiB.
- The "Waldo logs" dashboard (log volume by level, errors, requests by status, top and slowest routes, latest logs) is imported when Kibana starts. Its route panels use `waldo.route`, the route template, so one route is one row.
- If Elasticsearch stays NotReady, read `kubectl -n logging logs statefulset/elasticsearch`. A StatefulSet does not replace a pod that never became Ready, even after a fixed upgrade, so run `kubectl -n logging delete pod elasticsearch-0`. If Filebeat shows no data, read `kubectl -n logging logs daemonset/filebeat`.

## Autoscaling

`provision.yml` installs metrics-server v0.9.1 from `deploy/metrics-server/components.yaml` (the `metrics_server` role), with `--kubelet-insecure-tls` because kind's kubelet certificate does not match the node address. The Waldo chart adds a HorizontalPodAutoscaler for the api (1 to 4 pods) and the matcher (1 to 3), both at 70% of the CPU request, with a 60 second scale-down delay so a demo shows the drop. The small profile turns them off.

- Check the metrics: `kubectl --context kind-waldo top pods -n waldo`. Without metrics-server this fails and the HPAs show `<unknown>` targets.
- Watch them: `kubectl --context kind-waldo -n waldo get hpa -w`.
- The target is a share of the request, so the api (request 50m) scales at about 35m of CPU. That is on purpose for a one-machine demo, and it is why a load test reaches the maximum quickly.
- With an HPA on, the Deployment has no `replicas` field, so `helm upgrade` leaves the count the HPA chose. `api.replicas` and `matcher.replicas` only matter when `autoscaling.enabled` is false.
- Extra pods cost memory. At the maximum, at the usage measured on the server, the matcher adds about 0.4 GiB (two more pods at about 200 MiB) and the api about 0.25 GiB (three more at about 83 MiB).

### Load test

`tests/load/run.sh` drives load with k6 (image `grafana/k6:2.4.0`, published 2026-11-12) and records how the HPAs react. Run it on the server Mac, from the repo root. k6 runs as a pod (`waldo-loadtest`) in the waldo namespace, so requests go through the Services and spread over every pod the HPAs add. For the length of the run a NetworkPolicy from `tests/load/loadtest-netpol.yaml` lets that pod reach the frontend and the matcher; the script deletes it, the pod and the ConfigMap holding the script when it ends, also on Ctrl-C.

```
tests/load/run.sh               # the api, through the frontend: public listing search
MATCHER=1 tests/load/run.sh     # the matcher's /embed as well, through its Service
```

- The ramp is 1 minute to a quarter of `PEAK_VUS` (default 40), 2 minutes to the peak, `HOLD` (default 3m) at the peak, then 30 seconds down. The matcher scenario uses an eighth of the clients, since one `/embed` call takes about 200 ms of a core.
- Pass criteria are the k6 thresholds, which come from NFR-001: the 95th percentile of the search under 2 seconds and under 1% failed requests. k6 exits non-zero if one fails.
- A failed request makes that client wait a second before its next one, so an outage shows as an outage and not as thousands of instant retries. A busy matcher answers 503 with Retry-After when more than `INFERENCE_QUEUE` requests are already waiting; those count as failed.
- After the load stops the script waits up to `COOLDOWN` seconds (default 420) for every HPA to return to its minimum, then prints the HPA rows it sampled every 10 seconds. Both files are in `reports/load/`: `k6.txt` and `hpa.txt`.
- The exit for the autoscaling step is in `hpa.txt`: REPLICAS goes above MINPODS during the hold and is back at MINPODS by the end.
- The search runs against whatever data is in the database. An empty database makes the search cheap, so seed listings first for a meaningful latency number.

### Listing creation (NFR-002)

`tests/load/create.sh` checks that creating a listing returns within 3 seconds at the 95th percentile, not counting asynchronous matching. It runs k6 as a pod, like the load test above, with the same temporary NetworkPolicy.

```
tests/load/create.sh                        # 2 listings a second for 2 minutes
RATE=4 DURATION=3m USERS=8 tests/load/create.sh
```

- It registers throwaway accounts (6 by default, at most 8, because registration is limited to 10 an hour per client), and each iteration creates a listing and uploads a photo to it. The measured call is `POST /listings`; the photo upload is timed too, with a looser limit of 5 seconds.
- An account may upload 60 photos an hour, so `RATE` times `DURATION` must stay under 60 times `USERS`: the defaults make 240 listings over 6 accounts (40 each). A higher rate or a longer run needs more `USERS`, or its uploads get a 429 and fail the checks.
- The listings stay drafts. Nothing is matched and nobody is notified. `PUBLISH=1` also publishes them, which queues real matching jobs and can notify real owners, so use it only on a cluster without real data.
- At the end every account is deleted, which removes its listings and photos. A run that crashed leaves accounts named `nfr002-*@example.com`; the next run's cleanup removes their rows.
- The result is `reports/load/create-k6.txt`. It passes when `listing_create_ms` has a p95 under 3000 ms and fewer than 1% of requests failed; k6 exits non-zero otherwise. A second run within the hour may stop at registration: wait, or lower `USERS`.

### Live patch

`tests/load/live-patch.sh` shows that a deploy during traffic fails no request. It sends 20 requests a second through the frontend for 6 minutes (the page, the listing search, the health check), and 30 seconds in it restarts the api, matcher, frontend and worker one after another with `kubectl rollout restart`. A restart is the same rolling update a new image causes.

```
tests/load/live-patch.sh        # RATE, DURATION and START_AFTER (seconds) can be set
```

- It passes only if k6 counts zero failed requests and every check passes, and the 95th percentile stays under 2 seconds. A single failed request fails the run.
- The output is in `reports/live-patch/`: `k6.txt` and `rollout.txt`, with the time each rollout started and became ready.
- What makes it hold: `maxUnavailable: 0`, readiness probes, and a `preStop` sleep of `shutdownDelaySeconds` (5) on the api, matcher and frontend. The sleep keeps a stopping pod serving while the Service takes it out of its endpoints. Without it a rollout drops the few requests that were already on their way.
- Only stateless pods are restarted. Postgres, Redis and SeaweedFS are single replicas, and restarting them means downtime, which is the failure-injection test.

## Matcher canary

A shadow canary runs a candidate model beside the served one (ADR-011). The first canary, `dinov2-small-int8` 1.1.0, was promoted on 2026-12-01 (numbers in ADR-011), so int8 is now served and the canary is off. Its `modelDir` points at the previous fp32 model, so turning it on compares the two again.

- **What it is.** `waldo-matcher-canary`: one pod with its own Service, serving `matcher.canary.modelDir`. Only the worker reaches it, through the `matcher-canary` NetworkPolicy. For `matcher.canary.share` of the photos it embeds (0.5 by default), the worker also sends the photo to the canary, times the answer and compares it with the stable embedding, then throws it away. Nothing the canary returns is stored, and a canary failure never fails a job. The small profile turns it off.
- **Where to look.** On the Grafana "Waldo application" dashboard:
  - "Matcher inference time" and "Matcher inference errors" show both models by version.
  - "Canary shadow embeds" shows ok, busy (it shed load) and error.
  - "Embed time from the worker" compares the two from the caller's side.
  - "Canary agreement with stable" is the cosine between the two embeddings of the same photo. For int8 against fp32 it should stay near 1.
- **It only sees traffic when photos are embedded,** which happens when listings with new photos are published or matched. Publishing a few listings with photos is enough to fill the panels.
- **Promote.** Quality is already decided offline, because every model in the image passes the evaluation gate in the matcher's test stage. When the canary's latency, errors and agreement look right, set `matcher.modelDir` to the candidate's directory and `matcher.canary.enabled: false` in `values.yaml`, through a PR. The worker then embeds photos for the new model version as listings are matched again (ADR-007).
- **Roll back.** Set `matcher.canary.enabled: false`. Nothing the canary produced was stored, so there is nothing to clean up.
- **A new candidate.** Add its weights as a layer and a manifest in the matcher image (as `model-int8` in the Dockerfile), let the gate score it, then point `matcher.canary.modelDir` at it.

## Backup and restore

`deploy/backup/backup.sh` saves what Waldo cannot rebuild, and `deploy/backup/restore.sh` puts it back. `tests/backup/test.sh` proves the round trip. Run all three on the server Mac from the repo root.

```
deploy/backup/backup.sh                  # to ~/waldo-backups/<UTC time>, mode 700
VAULT=1 deploy/backup/backup.sh          # and Vault's data volume
deploy/backup/restore.sh <directory>     # replaces the database and every photo
tests/backup/test.sh                     # the round trip, on a throwaway account
```

| Data | Backed up | How it comes back |
| --- | --- | --- |
| Postgres: accounts, listings, claims, matches, embeddings, audit trail, settings | yes, `pg_dump` custom format | `pg_restore` into an emptied schema |
| Photos in SeaweedFS | yes, every object in one tar | put back object by object |
| Vault's data volume `waldo-vault-data` | with `VAULT=1`, which stops Vault for the copy (a write during it could leave a half-written file) and leaves it sealed; unseal it with `provision.yml --tags vault` | stop `waldo-vault`, unpack the tar into the volume, start it and unseal. The unseal key and root token are in `~/.vault-secrets/init.json` and must be saved separately |
| `~/.waldo-secrets.yml`, `~/.vault-secrets`, `~/.jenkins-secrets` | no | keep a copy off this Mac, in a password manager |
| Redis: sessions and the job queue | no, and a restore leaves it alone | a session whose account is in the backup keeps working; one whose account was created after the backup gets a 401 and its owner signs in or registers again. A job lost from the queue is queued again when its listing changes |
| Elasticsearch logs, Prometheus metrics | no | two days of history, not worth keeping |

- The photos are copied first and the database second. A photo row is written only after its objects, so the dump never points at an object the tar lacks. A photo uploaded between the two steps can exist without a row; it costs space and nothing else.
- A backup is personal data: emails, password hashes, listings and photos. The directory is created with mode 700. It is not scheduled and not encrypted: copy it off this Mac only to somewhere you would trust with the user data.
- Restore first checks the backup (the checksums in the manifest, then that the dump and the tar can be read) and changes nothing if it is damaged. Then it stops the api, wipes the photos, stops the worker, replaces the schema, brings the worker back for the photos, and starts the api last, so nothing is written while data is replaced. It takes a minute or two, and the site is down meanwhile. The api's migration step runs on start and finds the restored schema already at its version. Everything scales back to 1 replica, which is what the chart sets today; change the script if `worker.replicas` changes.
- `tests/backup/test.sh` makes an account with one listing and one photo, backs up, deletes the rows and the object, restores, and checks: the listing answers again, the account signs in with its old password, the photo is byte for byte the same, and the migration version, the row counts and the object count match. Results go to `reports/backup/results.txt`. It should run when nothing else is using the cluster, because the restore replaces the whole database.

## Failure injection

`tests/failure/inject.sh` runs the failure scenarios of SRS section 11 on the running cluster. It breaks one thing at a time, checks what a user sees and what the system does, restores it, and checks that it recovers by itself. Run it on the server Mac from the repo root.

```
tests/failure/inject.sh               # all six
tests/failure/inject.sh matcher       # one of: crash matcher storage database worker release
```

| Scenario | What it does | What must hold |
| --- | --- | --- |
| `crash` | deletes the api pod | a replacement is made and the api answers again |
| `matcher` | scales the matcher to 0, then creates and publishes a listing with a photo | upload and publish still work; the job waits and, once the matcher is back, retries and stores the embedding |
| `storage` | scales storage to 0, then uploads a photo | the upload fails with 503 and leaves no photo row; the same upload works after the restore |
| `database` | scales postgres to 0 | the api's readiness fails, requests get a 5xx and never a false success; it recovers and the data is still there |
| `worker` | scales the worker to 0, then publishes two listings | the backlog is visible in the queue; it drains after the restore and no match row is duplicated |
| `release` | `helm upgrade --atomic` to an image tag that does not exist | the upgrade fails, the release is rolled back to `deployed`, every deployment is fully available |

- It creates a throwaway account and listings (`failure-injection-*@example.com`) and deletes them at the end. Everything it stops is started again, also on Ctrl-C.
- Results are in `reports/failure/results.txt`, one PASS or FAIL line per check, and the script exits non-zero if any failed.
- The matcher scenario waits up to 400 seconds, because the job's retries are after 10, 60 and 300 seconds.
- With the database down no api pod is ready, so the frontend's nginx cannot reach the api. It answers within about 5 seconds with a 503, a JSON body in the api's own shape and `Retry-After: 5`, instead of waiting out nginx's 60 second timeout for a 504. The script requires that 503.

## Moderation

Moderators review reported listings at `/moderation/reports` and can hide, restore or remove a listing, dismiss its reports, or suspend an ordinary user (ADR-013). Every action is in the audit trail, `/moderation/audit`.

Admins make moderators on the Admin page (ADR-014). The first admin, and any admin after that, is made in the database, which also works for moderators:

```
kubectl --context kind-waldo -n waldo exec waldo-postgres-0 -- \
  psql -U waldo -d waldo -c "UPDATE users SET role = 'moderator' WHERE email = 'name@example.com'"
```

Use `role = 'admin'` for an admin. The change applies on their next request; no new sign-in is needed. Set `role = 'user'` to take it back. A suspended account can be reinstated by a moderator, or here with `UPDATE users SET status = 'active' ...`.

Admin settings (match thresholds, upload limits) override the defaults from the next match job or upload. To go back to a default, delete its row: `DELETE FROM app_settings WHERE key = 'match_high'`.

## Vault

The `vault` role runs Vault 2.2.2 as a container named `waldo-vault` under Colima, on `127.0.0.1:8200` only, with its data in the Docker volume `waldo-vault-data`. It is outside the kind cluster, so a cluster rebuild does not touch it.

- First run: it initialises Vault with one key share and saves the unseal key and root token in `~/.vault-secrets/init.json` (mode 600). Anyone who can read that file owns Vault, so it is never copied off this Mac.
- The key-value store `waldo` holds `ci/dockerhub`, `ci/github` and `ci/cosign`. They are written from the same `~/.waldo-secrets.yml` as the Jenkins secrets, whenever that file is passed.
- Two AppRoles log in: `jenkins` can read all of `waldo/ci/*`, and `ansible` can read only `waldo/ci/dockerhub`. Their role ids and secret ids are in `~/.vault-secrets/<role>-role-id` and `<role>-secret-id`. To rotate a secret id, delete its file and rerun the playbook.
- Jenkins and Ansible read from it: the pipeline gets the Docker Hub and Cosign secrets, and the deploy gets the Docker Hub token for Kyverno. Only the GitHub login is still a file in `~/.jenkins-secrets`.
- After a reboot or a restart of the container Vault is sealed. Rerun `ansible-playbook provision.yml -e @~/.waldo-secrets.yml --tags vault`, which unseals it. Until then every build fails in its first stage.
- Check it: `curl -s http://127.0.0.1:8200/v1/sys/health` shows `"sealed":false`.
- First rollout on a server that still has the old secret files: run `ansible-playbook provision.yml -e @~/.waldo-secrets.yml --tags vault` first, which writes the secrets and the AppRole files. Then run the `jenkins` role, which installs the plugin and the Vault credential and restarts Jenkins. Only then merge the pipeline change, and watch the first `main` build through Push, Sign and Deploy.

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| Smoke test fails but the pod is running | Something else holds port 8080: `lsof -nP -iTCP:8080 -sTCP:LISTEN`. Stop it. |
| Builds land in Docker Desktop or OrbStack | Jenkins pins `DOCKER_HOST` to Colima. For your own shell, run `docker context use colima`. |
| Jenkins does not start | `tail -100 ~/.jenkins/jenkins.log`. A JCasC error names the bad key in the template. |
| Webhook builds do not start | `tail ~/.config/waldo-ngrok/ngrok.log`, and check Recent Deliveries on the GitHub webhook page. |
| The logging deploy fails with `cluster_block_exception`, or Elasticsearch will not start | The VM disk is full: Elasticsearch stops writing at 95% (its flood-stage watermark) and starts moving shards away at 90%; the write block lifts only once the disk is back under 90%. `docker exec waldo-control-plane df -h /var` shows it. Unused images pile up in the kind node; the deploy prunes them at its end, and by hand it is `docker exec waldo-control-plane crictl --timeout 120s rmi --prune`. The build cache on the Mac can also be large: `docker builder prune`. |
| Restart a service | `launchctl kickstart -k gui/$(id -u)/com.waldo.jenkins` (or `com.waldo.ngrok`) |

## Manual deploy (when Jenkins is down)

```
cd deploy/ansible
DOCKERHUB_PSW=<docker hub token> ansible-playbook site.yml -e dockerhub_user=<user> -e image_tag=<tag>
```

Kyverno logs in to Docker Hub with the Secret `dockerhub-credentials` in its namespace, which the deploy writes from `DOCKERHUB_PSW`. Jenkins sets it. By hand, leave it out only if the Secret already exists, otherwise the deploy stops at that step.

## Rebuild from scratch

```
kind delete cluster --name waldo
cd deploy/ansible && ansible-playbook provision.yml -e @~/.waldo-secrets.yml
```

The playbook recreates the cluster. Then rerun the Jenkins job on `main`. To rebuild Jenkins too, remove `~/.jenkins` and rerun `provision.yml`.

A rebuilt cluster starts empty. To give it believable content, run `SEED_PASSWORD=... python3 tests/demo/seed.py`: eight accounts (`seed-<name>@example.com`) publish 46 lost and found listings with photos from the evaluation set, twelve of which pair up as strong matches. `--delete` with the same password removes them again, photos included. To bring back real data instead, restore a backup (Backup and restore).

The full checklist, with the checks, what is likely to go wrong, and a sheet for the result, is [rebuild.md](rebuild.md).
