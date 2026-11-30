# ADR-007: Match scoring, thresholds and the model gate

- Status: accepted, with provisional numbers until the labelled set has real pairs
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

**Bands.** High at 0.75, medium at 0.6, low at 0.45. Below a visual score of 0.25 nothing is a match, whatever the metadata says, so the same category, place and day can never make a match without the photos. A worked example: two photos of the same object usually score 0.8 or more visually, which with the same category, place and day gives about 0.88, high. Unrelated photos score under 0.15, which with everything else the same gives at most 0.49, and the visual floor rejects it.

**Bounds.** At most 200 candidates per job, ranked by visual similarity in Postgres, and at most 50 matches kept per listing. Found items count from one day before the loss window to sixty days after it.

All of these are environment settings on the worker (`MATCH_WEIGHT_*`, `MATCH_HIGH`, `MATCH_MEDIUM`, `MATCH_LOW`, `MATCH_MIN_VISUAL`, `MATCH_WINDOW_DAYS`), so they can be tuned without a release.

**Evaluation and gate.** `services/matcher/eval/evaluate.py` embeds labelled lost/found pairs with the served model, through the same code path as the service, and reports recall@1, recall@5, AUC, the mean same-object and different-object scores, and their overlap. The matcher's Docker test stage runs it against `eval/gate.json`, so CI fails a model or preprocessing change that falls below the minimums: recall@1 0.875, AUC 0.95, margin 0.5. The gate needs both ranking and separation: a deliberately bad model that only looks at average colour still has a margin of 0.83 on the seed set, but its recall@1 is 0.5 and its AUC 0.86, so it fails. `tests/test_eval.py` checks exactly that.

**Owner feedback** (helpful, not helpful, confirmed) is kept with its match even when re-matching would drop the pair, because those verdicts are labels for the next round of tuning.

## Measurements

On the seed set (8 pairs from CC0 and public-domain images, each with a synthetic second photo):

| Model | recall@1 | recall@5 | AUC | same | different | margin |
|---|---|---|---|---|---|---|
| dinov2-small 1.0.0 | 1.000 | 1.000 | 1.000 | 0.921 | 0.005 | 0.916 |
| colour mean (bad) | 0.500 | 1.000 | 0.862 | 0.796 | -0.030 | 0.826 |

In compose and on the cluster, a photo of a cat and a cropped, tilted, recompressed photo of the same cat scored 0.93 visually and became a high match; a coffee cup scored nothing.

## Alternatives considered

- **A learned combiner** (logistic regression over the signals). Needs hundreds of labelled pairs to beat hand weights; the feedback table can supply them later.
- **Text similarity of the descriptions.** SRS 7.3 makes it optional. Descriptions are short and written differently by owners and finders; it can join as a fifth weight once the labelled set shows whether it helps.
- **Gating only on recall@1.** Ranking alone accepts a model whose scores overlap badly, which the bands then misreport. AUC and the margin cover that.
- **Running the gate as a separate Jenkins stage.** The matcher's test stage already runs on every build that touches it, and keeping the gate there leaves the Jenkinsfile alone.

## Consequences

- The numbers above are provisional. The seed set is easy by construction; real photos taken twice, with similar-looking different objects among them, will lower recall and AUC. When they replace the seed set, rerun the evaluation, update the table and set the gate just under the new scores.
- A threshold change is an environment change on the worker, but it only affects matches computed after it: existing matches keep their band until their listings are matched again.
- The gate adds about three seconds to the matcher's test stage.
