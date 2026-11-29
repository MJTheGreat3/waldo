# ADR-008: Security gates in CI and on the cluster

- Status: accepted (NetworkPolicies pending)
- Date: 2026-11-29

## Context

The course asks for a DevSecOps pipeline, and the plan's P4 exit is that an unsigned image and an image with a known CRITICAL CVE are both rejected. The pipeline is one Jenkinsfile (`ci/Jenkinsfile`) that runs on the server Mac, and the cluster is a single kind node. We want every gate to say what it blocks on, so a red build always has a clear reason.

## Decision

Each gate was added report-only first and made blocking in a second PR, once the repo was clean.

| Gate | Scans | Blocks on |
| --- | --- | --- |
| Gitleaks | git history and files | any finding; false positives go in `.gitleaksignore` |
| Hadolint | Dockerfiles | warning or above |
| Semgrep | source | any finding (`--error`) |
| Trivy fs | dependencies, secrets and misconfigurations in the repo | HIGH or CRITICAL |
| Trivy config | the Helm chart rendered with default and `values-small.yaml`, and `deploy/` | HIGH or CRITICAL |
| Trivy image | each built image | fixable HIGH or CRITICAL (`--ignore-unfixed`) |
| Syft | each built image | never blocks; writes a CycloneDX SBOM |
| Cosign | pushed images | a failed sign or verify fails the build |
| Kyverno | pods in the `waldo` namespace | see below |
| ZAP baseline | the running app after the smoke test | never blocks; the stage turns UNSTABLE if ZAP itself fails |

**Signing.** Images are pushed with the git SHA as the tag, then signed by digest with a Cosign key pair. The CycloneDX SBOM is attached as an attestation. The private key and its password are Jenkins credentials loaded from `~/.waldo-secrets.yml`; the public key is committed at `deploy/cosign/cosign.pub`. The build verifies its own signature and attestation right after signing. The transparency log is off (`--tlog-upload=false`) because the cluster is local and has no need to depend on Rekor.

**Kyverno.** Kyverno 1.20 does not run the older `ClusterPolicy` type, so the policies use `ImageValidatingPolicy` and `ValidatingPolicy`. All three apply to the `waldo` namespace only and use `Deny`:

- `verify-waldo-images` checks the Cosign signature against the committed public key for our Docker Hub images. It uses `failurePolicy: Fail`.
- `require-run-as-non-root` and `require-resource-limits` use `failurePolicy: Ignore`.

The policies are applied by the `helm_deploy` role before each `helm upgrade`. The signature policy has the longest webhook timeout Kubernetes allows (30 seconds) and logs in to Docker Hub with a Secret that the same role writes from the pipeline's Docker Hub token, so the signature lookups use that account's pull limit and not the anonymous one.

**Reports.** Jenkins archives `reports/**` on every build: Trivy JSON, the rendered charts, SBOMs, integration test output and the ZAP HTML and JSON.

## Accepted findings

The Trivy config scan reports three findings we leave as they are, all below the blocking threshold:

- KSV-0020 and KSV-0021 (LOW): the containers run as a non-root UID, but the chart does not set a UID above 10000.
- KSV-0125 (MEDIUM): images come from our own Docker Hub namespace and from Docker Hub official images, not from a trusted-registry list.

## Alternatives considered

- **Fail the build on ZAP findings.** A baseline scan of an unauthenticated app produces noise, and a flaky security gate gets ignored. It stays a report for now.
- **`failurePolicy: Ignore` on the signature policy.** If Kyverno is down, unsigned images would get in. We chose to fail closed.
- **Keyless Cosign signing.** Needs an identity provider and the public transparency log, which we do not want for a local demo.
- **Blocking on unfixed CVEs.** Some base image CVEs have no patch yet, so the build could not be made green.

## Consequences

- Failing closed means that if Kyverno is unavailable, no pod in `waldo` can be created, including restarts. Recovery is to bring Kyverno back, or to delete the policy by hand with `kubectl`.
- An unsigned image is rejected at admission. A rejected rollout makes `helm upgrade --atomic` roll back.
- Images signed before the key existed are rejected too, so the cluster must be redeployed from a `main` build that signed.
- The Cosign private key is a single point of trust. Losing it means regenerating the pair and committing a new public key.
- ZAP runs unauthenticated and passive only, so it does not cover pages behind login.
- NetworkPolicies: the chart has a default deny for the namespace plus one policy per service, switched by `networkPolicy.enabled`. kind's own network plugin (kindnet) enforces them, checked on the server with a deny-all test namespace, so there is no Calico. Egress deny also blocks DNS, so each policy allows CoreDNS in `kube-system`. A new connection between services fails until its policy is added. Prometheus and Elasticsearch in later phases need their own allow rules.
