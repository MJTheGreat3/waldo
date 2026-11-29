# ADR-001: A modular monolith API with two supporting services

- Status: accepted
- Date: 2026-11-29

## Context

The SRS asks whether the backend should be one modular monolith or a set of domain microservices. Waldo has a handful of domains (accounts, listings, claims, matching, notifications), two people, one server Mac with 16 GB that also runs Jenkins and later ELK, and a pipeline that has to build, scan, sign and deploy every image. Two parts of the work have very different runtime needs from the rest: image embedding is CPU heavy and model-versioned, and matching runs in the background.

## Decision

Three Python services, split by runtime need rather than by domain:

- **api** (FastAPI): one modular monolith for every user-facing domain. Each domain is a package inside the service with its own routes, models and migrations; they share one Postgres database through Alembic.
- **matcher** (FastAPI): serves the ONNX embedding model. It has its own release cycle, readiness that waits for the model, inference metrics, a model gate in CI and a canary release.
- **worker** (RQ on Redis): runs match jobs and other background work so requests stay fast and retries are bounded.

Plus the frontend (React with Vite, served by nginx-unprivileged) and three data stores:

- **Postgres 17 with pgvector** for all relational data and the image embeddings.
- **Redis** for the job queue.
- **SeaweedFS** as the S3-compatible store for item photos. The plan named MinIO, but MinIO no longer publishes container images, so it cannot be pinned and scanned like the rest. SeaweedFS speaks S3, runs as one non-root container with a read-only root, and refuses anonymous access. ADR-003 will cover the bucket layout and image access policy.

Shared code (JSON logging, request ids, HTTP metrics) lives in `services/common` and is installed into each Python image, so the services stay consistent without copying code. Auth uses cookie sessions with CSRF protection (details in ADR-006).

Kubernetes packaging is one Helm chart with a template per component rather than a subchart per service. The components always release together with one image tag, so subcharts would add versioning work without letting anything ship independently.

## Alternatives considered

- **Microservice per domain** (accounts, listings, claims, notifications). More images to build, scan, sign and run on a memory-limited host, network calls and distributed transactions between domains that share most of their data, and more deployment surface than two people can keep healthy. The domains are packages in the api, so one can be split out later if it ever needs to scale on its own.
- **Embedding inside the api.** Simplest, but ties the api's memory and startup time to the model, and removes the separate model release, gate and canary that the MLOps part of the project needs.
- **Database-backed job queue** instead of Redis and RQ. One fewer component, but polling Postgres for jobs adds load to the one database, and RQ gives retries, failure tracking and queue metrics out of the box (ADR-004).
- **A dedicated vector database.** Not needed at this scale; pgvector keeps embeddings next to the listings they belong to.
- **MinIO, or a PersistentVolume for photos.** MinIO is ruled out above. A plain volume would work for one pod but gives up the S3 API that presigned uploads and the worker rely on.

## Consequences

- Seven workloads in the cluster: api, worker, matcher, frontend, Postgres, Redis and SeaweedFS. Measured idle usage and the reduced-resource profile are in [docs/resources.md](../resources.md).
- Migrations belong to the api and run before it starts, so the schema has one owner.
- The matcher can be scaled, rolled back and canaried on its own; the api and worker scale with HPA in P6.
- Splitting a domain out of the api later means moving a package and its tables, not untangling a shared codebase.
