# ADR-005: Jenkins on the server Mac, deploying locally

- Status: accepted
- Date: 2026-11-29

## Context

The rubric asks for Jenkins triggered by a GitHub hook, images pushed to Docker Hub, and deployment with Ansible to Kubernetes. We have no paid cloud. The cluster is kind on Colima on one MacBook Air M5 with 16 GB, behind a home network with no public IP.

## Decision

- Jenkins LTS runs natively on the same Mac as the cluster, under launchd, on `127.0.0.1:8081`.
- The pipeline deploys locally: Ansible runs the `helm_deploy` role against `localhost`, which runs `helm upgrade --install` on the `kind-waldo` context.
- GitHub reaches Jenkins through an ngrok tunnel on a static domain. A traffic policy allows only `/github-webhook/`; everything else gets a 404. The webhook is signed with a shared secret.
- Jenkins is configured entirely as code by the `jenkins` Ansible role: pinned plugins, JCasC for users, credentials and the multibranch job. Secrets are files in `~/.jenkins-secrets`, filled from a vars file outside git.
- Builds use Colima's Docker socket explicitly, so other Docker apps on the Mac cannot take over.

## Alternatives considered

- **Hosted CI (GitHub Actions) with GitOps (Argo CD).** Does not meet the Jenkins requirement, and the cluster would have to pull from outside.
- **Jenkins in the kind cluster.** Needs Docker-in-Docker or Kaniko and more memory, on a machine that is already tight.
- **Tailscale Funnel for the webhook.** Works, but only one person uses the server, so a tailnet adds nothing; ngrok needs only an account.
- **SCM polling instead of a webhook.** No inbound access needed, but does not meet the hook trigger requirement. Kept as the fallback.
- **Configuring Jenkins in the UI.** Fastest once, but not reproducible and not reviewable.

## Consequences

- One machine is a single point of failure for CI and the cluster. The runbook covers rebuilding it, and `provision.yml` makes that repeatable.
- The Mac has to stay awake, on power and logged in.
- The ngrok free tier sets the limits on the webhook; if it is unavailable, the job switches to SCM polling.
- Jenkins, Colima and later ELK share 16 GB, so memory caps from the plan apply.
