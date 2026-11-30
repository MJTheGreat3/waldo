# ADR-007: Match scoring, thresholds and the model gate

- Status: accepted
- Date: 2026-11-30

## Context

The worker ranks the other kind's listings for each active listing and keeps the pairs that look like the same item (SRS 7.3, 7.4). It needs weights for its signals, thresholds for the high, medium and low bands, and a way to stop a worse model reaching users. SRS 7.6 asks for a small labelled set and a regression gate when the model changes. ADR-002 chose the model, DINOv2-small, which serves 384-number embeddings.

## Decision

**Score.** Each signal is 0 to 1, and the score is their weighted sum (`services/worker/app/scoring.py`):

| Signal | Weight | Meaning |
|---|---|---|
| visual | 0.6 | best cosine similarity between any photo of one listing and any photo of the other |
| category | 0.15 | 1 when the categories are the same |
| area | 0.1 | share of the shorter area description's words found in the other |
| time | 0.15 | 1 when found during or soon after the loss window, falling to 0 sixty days later |

**Bands.** High at 0.75, medium at 0.6, low at 0.45. Below a visual score of 0.5 nothing is a match, whatever the metadata says, so the same category, place and day can never make a match without the photos. On the evaluation set that floor keeps every same-object pair and lets through 2.2% of different-object pairs; the first guess, 0.25, let through 9.5%, mostly look-alikes of the same kind. A worked example: same-object pairs average 0.81 visually, which with the same category, place and day gives about 0.88, high; the weakest, 0.52, gives about 0.71, medium. Look-alikes average 0.36 and are cut by the floor.

**Bounds.** At most 200 candidates per job, ranked by visual similarity in Postgres, and at most 50 matches kept per listing. Found items count from one day before the loss window to sixty days after it.

All of these are environment settings on the worker (`MATCH_WEIGHT_*`, `MATCH_HIGH`, `MATCH_MEDIUM`, `MATCH_LOW`, `MATCH_MIN_VISUAL`, `MATCH_WINDOW_DAYS`), so they can be tuned without a release.

**Evaluation and gate.** `services/matcher/eval/evaluate.py` embeds labelled lost/found pairs with the served model, through the same code path as the service, and reports recall@1, recall@5, AUC, the mean same-object and different-object scores, and their overlap. The matcher's Docker test stage runs it against `eval/gate.json`, so CI fails a model or preprocessing change that falls below the minimums, set just under the measured scores: recall@1 0.9, AUC 0.98, margin 0.6. The gate needs both ranking and separation: a deliberately bad model that only looks at average colour still has a margin of 0.61, but its recall@1 is 0.25 and its AUC 0.81, so it fails. `tests/test_eval.py` checks exactly that.

**Owner feedback** (helpful, not helpful, confirmed) is kept with its match even when re-matching would drop the pair, because those verdicts are labels for the next round of tuning.

## Measurements

On 56 pairs: 48 real pairs from Objectron (C-UDA-1.0; a phone walking around a cup, bottle, shoe, camera, laptop or book, two frames far apart, eight of each kind) and 8 seed pairs (CC0 and public-domain samples with a synthetic second photo). See `services/matcher/eval/README.md`.

| Model | recall@1 | recall@5 | AUC | same | different | margin | lowest same | highest different |
|---|---|---|---|---|---|---|---|---|
| dinov2-small 1.0.0 | 0.946 | 1.000 | 0.998 | 0.806 | 0.086 | 0.720 | 0.519 | 0.809 |
| colour mean (bad) | 0.250 | 0.571 | 0.814 | 0.753 | 0.141 | 0.613 | -0.988 | 1.000 |

The three pairs DINOv2 did not rank first were a cup and two cameras, each beaten by another object of the same kind. Look-alikes (same kind, different object) average 0.358 and reach 0.809; unrelated objects average 0.051 and reach 0.580. By visual threshold, on all 56 same-object pairs and 3,080 different-object pairs:

| Visual at least | Same pairs kept | Different pairs let through |
|---|---|---|
| 0.25 | 100% | 9.48% |
| 0.40 | 100% | 4.71% |
| **0.50 (chosen)** | **100%** | **2.21%** |
| 0.60 | 93% | 0.91% |
| 0.70 | 82% | 0.39% |

In compose and on the cluster, a photo of a cat and a cropped, tilted, recompressed photo of the same cat scored 0.93 visually and became a high match; a coffee cup scored nothing.

## Alternatives considered

- **A learned combiner** (logistic regression over the signals). Needs hundreds of labelled pairs to beat hand weights; the feedback table can supply them later.
- **Text similarity of the descriptions.** SRS 7.3 makes it optional. Descriptions are short and written differently by owners and finders; it can join as a fifth weight once the labelled set shows whether it helps.
- **Hand-picked pairs from a product catalogue (Amazon Berkeley Objects).** Its second photos are often a size chart, the packaging or a different item, so pairs would have had to be chosen by eye; Objectron's videos make the pairs certain without anyone choosing.
- **Gating only on recall@1.** Ranking alone accepts a model whose scores overlap badly, which the bands then misreport. AUC and the margin cover that.
- **Running the gate as a separate Jenkins stage.** The matcher's test stage already runs on every build that touches it, and keeping the gate there leaves the Jenkinsfile alone.

## Consequences

- The evaluation set is easier than real use in one way: both photos of an Objectron pair come from one video, so they share a background. Owners and finders photograph in different places. It also lacks bags, keys, wallets and phones. Pairs that fix either can be added (`eval/README.md`); rerun the evaluation, update these tables and move the gate with them.
- A threshold change is an environment change on the worker, but it only affects matches computed after it: existing matches keep their band until their listings are matched again.
- The gate adds about three seconds to the matcher's test stage.
