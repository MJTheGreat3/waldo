# Common tasks. Run `make` or `make help` to list them.
# Everything runs in containers, so the only requirements are docker and make.
# Scanner images are read from ci/Jenkinsfile, so local runs match CI.
# Loops end in `|| exit 1` because macOS make (3.81) has no .SHELLFLAGS.

SHELL := /bin/bash
.DEFAULT_GOAL := help

PYTHON_SERVICES := api matcher worker
SERVICES := frontend $(PYTHON_SERVICES)
TAG ?= local

# Pinned image from the Jenkinsfile environment block, e.g. $(call ci_image,TRIVY_IMAGE)
ci_image = $(shell sed -n "s/^ *$(1) = '\(.*\)'/\1/p" ci/Jenkinsfile)
GITLEAKS_IMAGE := $(call ci_image,GITLEAKS_IMAGE)
HADOLINT_IMAGE := $(call ci_image,HADOLINT_IMAGE)
SEMGREP_IMAGE := $(call ci_image,SEMGREP_IMAGE)
TRIVY_IMAGE := $(call ci_image,TRIVY_IMAGE)
TRIVY_CACHE ?= $(HOME)/.cache/trivy

.PHONY: help
help: ## List the targets
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F ':.*## ' '{printf "  %-12s %s\n", $$1, $$2}'

## Local stack

.PHONY: up
up: ## Build and start the stack with docker compose, wait until healthy
	docker compose up --build --wait

.PHONY: down
down: ## Stop the stack and keep its data
	docker compose down

.PHONY: clean
clean: ## Stop the stack and delete its data volumes
	docker compose down -v

.PHONY: logs
logs: ## Follow the logs of every service
	docker compose logs -f

.PHONY: ps
ps: ## Show the stack's containers and health
	docker compose ps

.PHONY: migrate
migrate: ## Apply database migrations to the running stack
	docker compose run --rm migrate

## Checks (the same ones CI runs)

.PHONY: test
test: ## Type-check and unit-test every service (ruff + pytest, tsc + vitest)
	@for s in $(SERVICES); do \
	  echo "== $$s"; \
	  docker build --target test --build-context common=services/common -t waldo-$$s:test services/$$s || exit 1; \
	done

.PHONY: test-integration
test-integration: ## Run the api's and worker's integration tests against the compose services
	docker compose --profile test run --rm --build api-test
	docker compose --profile test run --rm --build worker-test

.PHONY: lint
lint: ## Lint the Dockerfiles with hadolint
	@for f in services/*/Dockerfile; do \
	  echo "== $$f"; \
	  docker run --rm -i $(HADOLINT_IMAGE) hadolint --failure-threshold warning - < $$f || exit 1; \
	done

.PHONY: secrets
secrets: ## Scan the git history for secrets with gitleaks
	docker run --rm -v "$(CURDIR):/repo" $(GITLEAKS_IMAGE) git /repo --redact --no-banner

.PHONY: semgrep
semgrep: ## Static analysis with semgrep
	docker run --rm -v "$(CURDIR):/src" -w /src $(SEMGREP_IMAGE) semgrep scan \
	  --config p/python --config p/typescript --config p/react --config p/dockerfile --config p/secrets --config p/owasp-top-ten \
	  --metrics=off --quiet --error

.PHONY: trivy
trivy: ## Scan the repo for vulnerable dependencies and misconfigurations
	mkdir -p "$(TRIVY_CACHE)"
	docker run --rm -v "$(CURDIR):/src:ro" -v "$(TRIVY_CACHE):/root/.cache/trivy" $(TRIVY_IMAGE) \
	  fs --scanners vuln,secret,misconfig --severity HIGH,CRITICAL --exit-code 1 --no-progress --quiet /src

.PHONY: images
images: ## Build every service image as waldo-<service>:TAG (TAG=local)
	@for s in $(SERVICES); do \
	  echo "== $$s"; \
	  docker build --build-arg APP_VERSION=$(TAG) --build-context common=services/common \
	    -t waldo-$$s:$(TAG) services/$$s || exit 1; \
	done

.PHONY: scan-images
scan-images: images ## Build the images and scan them for fixable HIGH/CRITICAL CVEs
	mkdir -p "$(TRIVY_CACHE)"
	@for s in $(SERVICES); do \
	  echo "== $$s"; \
	  docker run --rm -v /var/run/docker.sock:/var/run/docker.sock \
	    -v "$(TRIVY_CACHE):/root/.cache/trivy" $(TRIVY_IMAGE) image --scanners vuln \
	    --ignore-unfixed --severity HIGH,CRITICAL --exit-code 1 --no-progress --quiet waldo-$$s:$(TAG) || exit 1; \
	done

.PHONY: check
check: secrets lint semgrep trivy test ## Run every check CI runs before the build
