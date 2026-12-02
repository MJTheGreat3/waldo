# Rebuild from scratch: result (Level 1)

Three runs on 2026-12-01/02 (UTC). Runs 1 and 2 failed by the pass rule and found the defects; run 3 passed with the fixes, which were merged in #108 (b77de488).

## Result (run 3)

| | |
| --- | --- |
| Date, who ran it | 2026-12-02, 00:06 to 00:48 UTC; run on the server Mac by Claude for Dheeraj |
| Level | 1 |
| `main` commit served at the end | 8fb96ada (the commit served before the rebuild) |
| Step 1 to 2, from deleting the cluster to a finished `provision.yml` | 4 min 4 s (delete 4 s, provision 4 min 0 s, 0 failed); rerun 15 s with **changed=0** |
| Step 4 to 5, from the deploy to every pod Ready | 19 min 40 s (by hand from the fixed `site.yml`, as step 4 allows); 0 failed; 13 images pulled into the node first; all four releases deployed, every pod Ready |
| Step 6, data back | restore of the pre-rebuild backup, 25 s; migration 0011, 11 users, 47 listings, 47 photos, 17 matches, the same as the manifest |
| Total, from deleting the cluster to "Ready for the demo." | 25 min 5 s (00:06:15 to 00:31:20) |
| First green `main` build on the new cluster | #118, 15 min 4 s, every stage through Push, Sign, Deploy, Smoke test and ZAP |
| Steps that needed a manual fix, and what was done about them | none in run 3 (runs 1 and 2 below) |
| Result | **pass** |

Checks after the deploy, run 3: `prepare.sh` "Ready for the demo." with Grafana on :3000 and Kibana on :5601 without a port-forward; Prometheus targets all up; Kibana's Waldo dashboard present and 179 log lines in the last 10 minutes; both HPAs with real percentages (api 9%, matcher 6%); Kyverno refuses `tests/demo/unsigned-pod.yaml`; the browser story (lost and found matched in the high band at 0.95, claim, accept, returned, report, hide, audit trail) passed and its accounts were deleted; `tests/failure/inject.sh crash` passed.

## What runs 1 and 2 found

**Run 1** (2026-12-01, 22:24 to 23:34). Delete 5 s, provision 3 min 46 s, both clean.
- `main` build #115 failed in Deploy: on the new node every image had to be pulled (the matcher, Postgres and SeaweedFS over a minute each), the api's migrate init container and the worker restarted with back-off until Postgres was up, and at 300 s `--atomic` uninstalled the release.
- The retry, #116, deployed waldo and monitoring, then failed the same way on logging (Kibana not ready in 600 s while its images were still pulling).
- `helm_deploy` pruned unused images straight after the Waldo rollout, before monitoring and logging, so the failed logging install's 1.4 GB of images would be deleted and pulled again on every retry.
- Rerunning `provision.yml` reported "Apply metrics-server" as changed every time, although `kubectl diff` found no difference.
- Manual step (so a fail): the logging role alone, which with cached images installed in 60 s. Then the restore (23 s), the checks and #117 were green.

**Run 2** (23:35 to 00:00), with longer first-install timeouts and the prune moved last.
- Provision rerun changed=0: the metrics-server fix worked. Waldo and monitoring installed on the cold node.
- Logging failed again, at 10 minutes although Helm had 1,200 s: Kibana's Deployment hit its own progress deadline (600 s, "Progress deadline exceeded"), because docker.elastic.co was slow (Kibana 3 min 36 s, Elasticsearch 4 min 40 s, plus 5 minutes queued). A Helm timeout cannot fix that.

## The fix (PR #108)

- `node_images`: before each `helm upgrade --install`, the role renders its chart with `helm template` and pulls any image the node lacks with `crictl pull`, outside every Kubernetes deadline. Used by `helm_deploy`, `monitoring` and `logging`. An ordinary deploy pulls only its new app images.
- First installs (no release yet, or after `--atomic` removed one) get `*_install_timeout`: 900 s, 1,200 s for logging. Upgrades keep 300 s and 600 s.
- `node_prune`: the image prune is its own role, last in `site.yml`, so a failed release keeps its images for the next attempt.
- `metrics_server`: `kubectl diff` decides; apply only, and report a change only, on a real difference.
- `ansible-lint --profile production`: 0 failures, 0 warnings; both playbooks pass `--syntax-check`.

#108 is merged, so Jenkins now deploys with these roles. Run 3 ran them by hand from `site.yml`; a Jenkins deploy to a brand-new cluster with them has not been run yet. #118 went green on the already warm cluster.

## Where the logs are

On the server Mac, in `~/waldo-rebuild` (mode 700), not in the repository: `run3/timeline.txt`, `run3/before-prepare.txt`, `run3/after-prepare.txt`, `run3/provision.log`, `run3/provision-rerun.log`, `run3/deploy.log`, `run3/restore.log`, `run3/story.txt` and `run3/build-118.log`, with the run 1 and run 2 logs alongside. The backups taken during the runs held user data and have been deleted; the pre-rebuild backup is kept off the Mac.
