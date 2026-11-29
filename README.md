# Waldo

Lost and found with image-based matching, delivered through an end-to-end DevSecOps and MLOps pipeline.

Runs on a local kind cluster on a server MacBook. A push to GitHub reaches Jenkins through an ngrok webhook; Jenkins tests, builds, pushes to Docker Hub and deploys with Ansible and Helm.

## Status

Phase P0 (walking skeleton) is done: a hello-world frontend goes through the whole pipeline, and the version in the page footer changes on every deploy.

## Layout

```
services/frontend/   nginx page with a version footer (more services come in P1)
deploy/helm/waldo/   Helm chart
deploy/ansible/      site.yml (deploy), provision.yml (server), roles
deploy/kind/         kind cluster config
ci/Jenkinsfile       pipeline
docs/plan.md         phases and decisions
docs/runbook.md      server setup and operations
docs/adr/            architecture decision records
```

## Run locally

```
cp .env.example .env        # optional: change ports or local passwords
make up                     # docker compose up --build --wait
open http://localhost:8080
```

This starts the frontend, api (`:8000`), worker, matcher (`:8001`), Postgres with pgvector, Redis, and SeaweedFS as the S3 store for photos (`:8333`). Check readiness with `curl localhost:8000/health/ready`. On the server Mac, kind already uses 8080, so set `FRONTEND_PORT` in `.env`.

`make down` stops everything and keeps the data; `make clean` also wipes it. `make check` runs the same checks as CI before the build (gitleaks, hadolint, semgrep, trivy, unit tests), and `make help` lists every target.

### Frontend development

The frontend is React with Vite and TypeScript in `services/frontend`. With Node 24 installed and the stack running (`make up`), `npm ci && npm run dev` in that folder serves it with hot reload on `:5173`, sending `/api` to the api on `:8000`. In the image, nginx serves the build and forwards `/api/` to the api with the prefix removed.

### Database migrations

Schema changes are Alembic migrations in `services/api/migrations/versions/`. They run automatically: the `migrate` service in compose, and an init container before each api pod in the cluster. To add one, copy the latest file, give it the next number (`0002_add_items.py`), and set `revision` to that number and `down_revision` to the previous one. CI fails if two branches leave two heads.

### API tests

`make test` runs every service's unit tests inside its image, with no database. The api's integration tests need Postgres and Redis: `make test-integration` starts them with compose, migrates a separate `waldo_test` database, and runs the tests marked `integration`.

## Contributing

- No direct pushes to `main`. Open a pull request, get one review, wait for a green Jenkins check.
- Branches: `feat/<area>-<thing>`, `fix/...`, `chore/...`, `docs/...`.
- Conventional Commits, squash merge, PRs under about 300 changed lines.
- Never commit secrets. Server secrets live in `~/.waldo-secrets.yml`, outside the repo.

Server setup is in [docs/runbook.md](docs/runbook.md).
