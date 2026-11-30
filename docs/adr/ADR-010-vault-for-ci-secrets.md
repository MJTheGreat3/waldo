# ADR-010: Vault for the CI secrets

- Status: accepted
- Date: 2026-11-30

## Context

The CI secrets (Docker Hub token, GitHub token, Cosign key and password) sit in `~/.waldo-secrets.yml`, and the Jenkins role copies them into plain files under `~/.jenkins-secrets` that Jenkins reads at start. Every job that has Jenkins can read all of them, and Ansible gets the Docker Hub token only because Jenkins passes it as an environment variable. The plan asks for Vault with AppRole for Jenkins and Ansible.

## Decision

- **Vault runs in Docker on the server Mac**, as the container `waldo-vault` under Colima, version 2.2.2 (published 2026-11-12, inside the two-week rule). It listens on `127.0.0.1:8200` only and keeps its data in a Docker volume. It is not in the kind cluster, so a cluster rebuild does not wipe it and Jenkins can read from it before any cluster exists.
- **Single node, file storage, no TLS.** The port is reachable only from this Mac, so TLS would add a certificate to manage for no gain.
- **One unseal key share.** The unseal key and root token are in `~/.vault-secrets/init.json`, mode 600, next to the other secrets on this Mac. Several shares would only mean several files in the same place.
- **Secrets** are in a key-value v2 store `waldo`, under `ci/dockerhub`, `ci/github` and `ci/cosign`. The `vault` role writes them from `~/.waldo-secrets.yml`.
- **Two AppRoles.** `jenkins` can read `waldo/ci/*`. `ansible` can read `waldo/ci/dockerhub` only, which is all the Kyverno pull secret needs. Tokens last one hour, with a four hour maximum. Secret ids do not expire and are kept in `~/.vault-secrets`; deleting one and rerunning the playbook makes a new one.
- The `vault` role runs after `colima` and before `jenkins` in `provision.yml`.
- **Jenkins** logs in with the `jenkins` AppRole through the HashiCorp Vault plugin (pinned, published 2026-08-05). The first stage reads the Docker Hub user name. The push and sign stages read the Docker Hub token and the Cosign key and password with `withVault`, so the values are masked in the log. The `dockerhub`, `cosign-key` and `cosign-password` Jenkins credentials are gone, and so are their files.
- **Ansible** logs in with the `ansible` AppRole and reads only the Docker Hub token, for the Kyverno pull secret. `DOCKERHUB_PSW` still wins if it is set, for a manual deploy.
- **The GitHub token stays a Jenkins credential.** Jenkins uses it for branch scanning and commit status outside any pipeline, where `withVault` cannot reach. It is also in Vault, but nothing reads it from there yet.

## Alternatives considered

- **Vault in the kind cluster.** Easy to install with Helm, but the cluster is rebuilt from scratch in the demo plan, and Jenkins would depend on the cluster it deploys to.
- **Vault dev mode.** Starts unsealed with an in-memory store, so every restart loses the secrets.
- **Auto-unseal.** Needs a cloud KMS or a second Vault. Neither is worth it for one Mac.
- **Sealed Secrets or SOPS.** They keep secrets in git, encrypted. They do not give per-role access or a login for Jenkins, which is the point of the AppRole item in the plan.

## Consequences

- Vault is sealed after every restart of the container and every reboot. Until `ansible-playbook provision.yml --tags vault` unseals it, nothing can read secrets. Once Jenkins reads from Vault, a sealed Vault stops builds, which is the failure to watch for.
- The root token and unseal key in `init.json` are as sensitive as every secret in Vault together. The role never prints them, and the file is not backed up anywhere.
- Every build, pull requests included, starts with a Vault read, so a sealed Vault fails builds at the first stage.
- The pipeline cannot be tested before it runs on a real Jenkins. A broken push or sign stage shows only on a `main` build.
- Secret ids that never expire are a long-lived credential on disk. They are limited to read access, and the files are mode 600.
