# ADR-011: A shadow canary for matcher models

- Status: accepted
- Date: 2026-12-01

## Context

The plan asks for a canary matcher release: run a new version beside the current one, compare latency and quality, then promote or roll back (SRS section 11). A matcher version is mostly its model, and a new model is not a drop-in change: its embeddings are not comparable with the stored ones (ADR-002, ADR-007). If a share of live `/embed` calls went to a new model and their results were stored, the matches computed from them would mix two vector spaces until every photo was embedded again.

There is a real candidate. The same DINOv2-small, quantized to int8 by the same ONNX export (`onnx/model_quantized.onnx` at the pinned revision), measured in the matcher image on one CPU:

| | dinov2-small 1.0.0 (served) | dinov2-small-int8 1.1.0 |
|---|---|---|
| recall@1 / recall@5 / AUC on the 56 pairs | 0.946 / 1.000 / 0.998 | 0.946 / 1.000 / 0.998 |
| margin, lowest same, highest different | 0.720, 0.519, 0.809 | 0.718, 0.519, 0.807 |
| time per image, one CPU | 129 ms | 60 ms |
| memory when serving | about 200 MiB | about 126 MiB |
| weights | 88 MB | 24 MB |

## Decision

**Ship both models in one image.** The int8 weights get their own layer under `/models/dinov2-small-int8`, with a manifest naming it `dinov2-small-int8` 1.1.0 and checked by sha256 like the first. `MODEL_DIR` chooses what a pod serves. The canary therefore needs no second image or CI change, and both models pass through the same evaluation gate in the test stage on every build.

**Quality is judged offline, latency and errors online.** The evaluation gate (ADR-007) decides whether a model may serve at all, so the int8 model must pass it as the fp32 one does. What only production traffic shows (latency on the real pod, errors, memory, behaviour under load) comes from a shadow canary:

- A second Deployment, `waldo-matcher-canary`, serves the candidate, with its own Service, outside the main matcher Service.
- The worker sends every embed to the stable matcher as now, and a configurable share of them also to the canary. The canary's answer is timed, compared with the stable embedding when the two have the same size (the cosine between them shows how far the candidate drifts), and thrown away. Nothing the canary returns is stored, so users never see it, and a canary failure never fails a job.
- Grafana shows both matchers' latency by model version, the canary's errors, and the stable-to-canary cosine.

How it is built: the waldo chart's `matcher.canary` values add the `waldo-matcher-canary` Deployment, Service and NetworkPolicy, under their own name so their selectors never overlap the stable matcher's. Both render the same container from one helper, and differ only in `MODEL_DIR` and resources. The worker gets `MATCHER_CANARY_URL` and `MATCHER_CANARY_SHARE` (`app/canary.py`), and its metrics are `worker_canary_embeds_total{result}`, `worker_embed_seconds{track}` and `worker_canary_agreement`. Prometheus scrapes the canary as `service="matcher-canary"`. The MatcherModelNotReady alert watches the stable matcher only.

**Promotion** sets the stable matcher's `MODEL_DIR` to the candidate and turns the canary off, in Helm values. The worker then embeds photos for the new model version as listings are matched again (ADR-007). **Rollback** turns the canary off.

## Result: int8 promoted, 2026-12-01

The canary ran on the cluster with `share: 0.5`. Real traffic: 56 listings with 112 photos (the evaluation images), published by two throwaway accounts that were deleted afterwards.

| | stable dinov2-small 1.0.0 | canary dinov2-small-int8 1.1.0 |
|---|---|---|
| embeds | 112 | 47 shadow calls |
| errors | 0 | 0 (all 47 ok) |
| inference time in the matcher, mean | 141 ms | 69 ms |
| `/embed` as the worker sees it, mean | 144 ms | 72 ms |

Agreement between the two embeddings of the same photo: mean cosine 0.990, none at or below 0.95, 2 of 47 between 0.95 and 0.98, 45 above 0.98. Offline, both score recall@1 0.946 and AUC 0.998 on the 56 evaluation pairs. The criteria set before the batch were no canary errors and no agreement at or below 0.95; both held, so int8 was promoted. `matcher.modelDir` and the matcher's built-in default are `/models/dinov2-small-int8`, and the canary is off with `/models/dinov2-small` as its model, so turning it on compares the two again. fp32 stays in the image and stays gated, so a rollback is a values change.

## Alternatives considered

- **Split live traffic between versions** (a share of `/embed` answered by the new model and stored). Simple for a code change, wrong for a model change: stored embeddings of two models cannot be compared.
- **A separate image per model.** Cleaner images, but a second build, scan, signature and Kyverno path in Jenkins for something an environment variable can choose.
- **fp16** (44 MB). Not measured: CPU inference usually needs hardware fp16 support to gain from it, while int8 was measured here at half the time with the same scores.
- **Promote int8 without a canary.** The offline numbers already match, but a canary is the plan's requirement and the only way to see how the candidate behaves on the real pod.

## Consequences

- The matcher image grows by 24 MB, to about 662 MB, whether or not the canary runs.
- A promotion changes the model version, so photos are embedded again as listings are matched; until then, older listings are matched by the old model's vectors. That is the same cost as any model change.
- Shadow calls add matcher load: a canary at share 1.0 does every embed twice. The share is a setting, low by default.
