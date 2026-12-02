# Rebuild from scratch: checklist

The plan's P7 exit is that a clean rebuild reaches a working demo. This is the checklist for proving it on the server Mac, and the sheet to write the result on. Do it once, ahead of the rehearsals, so that anything it finds is fixed before the demo.

Two levels. Level 1 is the one to do: it throws away the cluster and everything in it and builds it again. Level 2 also throws away Jenkins, Vault and the container runtime, which is what a replacement Mac would need; it costs a lot more and is optional.

Write down the time at each step in the result table at the end. The exit is not "it worked once" but "I know how long it takes and what goes wrong".

## Before you start (both levels)

- [ ] Nothing is deploying and no PR is waiting to merge. `main` is green.
- [ ] Take a backup, with Vault: `VAULT=1 deploy/backup/backup.sh`. Vault comes back sealed afterwards; unseal it with `cd deploy/ansible && ansible-playbook provision.yml -e @~/.waldo-secrets.yml --tags vault`. Note the folder it prints.
- [ ] Copy these off the Mac, to somewhere you trust with passwords: `~/.waldo-secrets.yml`, `~/.vault-secrets/`, `~/.jenkins-secrets/`, and the backup folder. The backup holds user data.
- [ ] `~/.waldo-secrets.yml` has all of: `DOCKERHUB_USER`, `DOCKERHUB_TOKEN`, `GITHUB_USER`, `GITHUB_TOKEN`, `COSIGN_KEY`, `COSIGN_PASSWORD`, `ngrok_authtoken`, `ngrok_domain`, under the keys the runbook shows. A rebuild reads every secret from this file; one missing is found out half-way.
- [ ] Note the starting state: `DEMO_PASSWORD=<10 or more characters> tests/demo/prepare.sh` (it makes four demo accounts; run `tests/demo/cleanup.sh` with the same password after), and the commit being served at `http://localhost:8080`.
- [ ] Note the current `main` commit: `git rev-parse --short=8 origin/main`. The rebuilt cluster has to serve this one.

## Level 1: rebuild the cluster

| # | Step | Command or check | Expect |
| --- | --- | --- | --- |
| 1 | Delete the cluster | `kind delete cluster --name waldo` | The site is down. The Vault container, Jenkins and ngrok are untouched. |
| 2 | Provision | `cd deploy/ansible && ansible-playbook provision.yml -e @~/.waldo-secrets.yml` | The `kind` role creates the cluster from `deploy/kind/kind-config.yaml` (ports 8080, 3000 and 5601 are mapped), then Kyverno and metrics-server install. It ends with no failed tasks. Rerunning it must change nothing. |
| 3 | Check the cluster | `kubectl --context kind-waldo get nodes`; `kubectl --context kind-waldo -n kyverno get pods`; `kubectl --context kind-waldo top nodes` | The node is Ready, Kyverno's pods are Running, `top` answers. |
| 4 | Deploy | In Jenkins, Build Now on `waldo/main`; or by hand, `DOCKERHUB_PSW=<token> ansible-playbook site.yml -e dockerhub_user=<user> -e image_tag=<8-character main commit>` (the tag must be one that Jenkins pushed and signed) | The Waldo release, then monitoring, then logging, all installed. The first install pulls about 1.5 GB of images for the logging stack. |
| 5 | Wait for everything | `kubectl --context kind-waldo get pods -A` | Every pod Running and Ready in `waldo`, `monitoring`, `logging`, `kyverno`. |
| 6 | Put data back | Either `deploy/backup/restore.sh <backup folder>` for the real data, or `SEED_PASSWORD=... python3 tests/demo/seed.py` for demo data | Restore: a minute or two, then everyone's data is back. Seed: 46 listings and some matches. |
| 7 | Verify | `DEMO_PASSWORD=... tests/demo/prepare.sh`, then the checks below | "Ready for the demo." |

### Checks after the deploy

- [ ] The site at `http://localhost:8080` serves the `main` commit noted above (the footer shows it).
- [ ] Grafana answers on `:3000` and Kibana on `:5601` **without** a port-forward: a new cluster has the mappings. Prometheus Status, Targets: the api, matcher, worker, kube-state-metrics and Prometheus itself are up.
- [ ] The "Waldo logs" dashboard in Kibana shows lines from the last few minutes.
- [ ] Both HPAs exist: `kubectl --context kind-waldo -n waldo get hpa` shows real percentages, not `<unknown>`.
- [ ] Kyverno refuses an unsigned image: `kubectl --context kind-waldo apply --dry-run=server -f tests/demo/unsigned-pod.yaml` is denied.
- [ ] A short run of the demo: register, publish a lost and a found listing with the astronaut photos, see the match, claim it, accept, mark it returned.
- [ ] `tests/failure/inject.sh crash` passes.
- [ ] A Jenkins build on `main` goes green end to end, through Push, Sign and Deploy. This is the proof that the rebuilt cluster can be deployed to by the pipeline, not only by hand.

### Pass

The rebuild passes when step 7 ends with "Ready for the demo.", the checks above pass, and a `main` build goes green on the new cluster, with no step that needed a fix that is not written down. If a step needed a manual fix, the rebuild did not pass: fix the cause, write the fix in the runbook or the scripts, and run it again from step 1.

## What is likely to go wrong

These have all happened on this project at least once.

| Symptom | Cause and fix |
| --- | --- |
| Step 4 stops at "Require Docker Hub credentials for Kyverno" | A manual deploy without `DOCKERHUB_PSW`. Set it, or unseal Vault so the `ansible` AppRole can read the token. |
| Every Jenkins build fails in its first stage | Vault is sealed (a restart, or a backup with `VAULT=1`). Unseal: `provision.yml --tags vault`. |
| The deploy is refused by Kyverno | The tag has no signature. Use a tag from a `main` build that ran Sign, never one from before signing. |
| Kyverno's signature checks time out or hit a rate limit | The `dockerhub-credentials` Secret in the `kyverno` namespace is missing. The deploy writes it from the Docker Hub token. |
| Elasticsearch never becomes Ready, or the pull times out | The Elasticsearch image once hit the kubelet's pull deadline. Delete `elasticsearch-0` and let it retry. A full disk also stops it: see below. |
| Logging deploy fails with a `cluster_block_exception` | The VM disk is over Elasticsearch's flood-stage watermark (95%); the write block lifts only once it is back under 90%. Prune: `docker exec waldo-control-plane crictl --timeout 120s rmi --prune`. The deploy now does this by itself at its end. |
| Grafana or Kibana is not on its port | The cluster was not created from the current `kind-config.yaml`. Delete and rebuild, or port-forward. |
| The api cannot reach the database right after a restore | Give it a minute: the api's init container migrates, then it becomes ready. |
| A push hangs for an hour | The macOS keychain is locked; the push stage now avoids it, but a build from before that fix would hang. |

## Level 2: also rebuild Jenkins, Vault and the container runtime

Do this only when you want to prove the Mac itself can be replaced. It destroys things that are hard to get back, so every item in "Before you start" must be done, and the copies must be off the Mac.

1. After step 1, also remove what Level 2 covers: `colima delete` (this removes the Docker volumes inside the VM, including Vault's `waldo-vault-data`) and `rm -rf ~/.jenkins ~/.jenkins-secrets ~/.vault-secrets`.
2. Run `provision.yml -e @~/.waldo-secrets.yml` as in step 2. This also installs Colima, makes a new Vault with new keys, writes the secrets from the file into it, installs Jenkins with its plugins and starts ngrok.
3. **Update the GitHub webhook.** Removing `~/.jenkins-secrets` generates a new webhook secret, so the secret in the repository's webhook settings no longer matches. Copy it with `pbcopy < ~/.jenkins-secrets/GITHUB_WEBHOOK_SECRET`, as in the runbook. Until then, pushes do not start builds.
4. The Jenkins admin password is new too: `~/.jenkins-secrets/JENKINS_ADMIN_PASSWORD`.
5. The new Vault has a new root token and unseal key in `~/.vault-secrets/init.json`. Save them off the Mac again.
6. In Jenkins, let the `waldo` job scan the repository (or Scan Repository Now), then continue from step 3 of Level 1. The first builds are slow: nothing is cached, and every image is pulled.

## Result

Copy this, fill it in, and commit it to `docs/evidence/p7/` with the output of `prepare.sh`.

| | |
| --- | --- |
| Date, who ran it | |
| Level | 1 or 2 |
| `main` commit served at the end | |
| Step 1 to 2, from deleting the cluster to a finished `provision.yml` | |
| Step 4 to 5, from the deploy to every pod Ready | |
| Step 6, data back | restore or seed, and how long |
| Total, from deleting the cluster to "Ready for the demo." | |
| First green `main` build on the new cluster | build number and how long |
| Steps that needed a manual fix, and what was done about them | |
| Result | pass, or what stopped it |
