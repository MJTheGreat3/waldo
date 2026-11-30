# Matcher evaluation and the model gate

`evaluate.py` scores a matcher model on labelled lost/found photo pairs. The matcher's Docker test stage runs it with `--gate gate.json`, so CI fails if a model or preprocessing change matches worse than the minimums there (ADR-007).

```sh
# Inside the matcher image (the model is in /models/dinov2-small):
python -m eval.evaluate --gate eval/gate.json --out report.json
# Another model directory (model.onnx + manifest.json, checked against its sha256):
python -m eval.evaluate --model-dir /path/to/model --out report.json
```

## What it measures

Each pair is one object photographed twice, a "lost" photo and a "found" photo. Every other combination is a different object.

| Metric | Meaning |
|---|---|
| `recall_at_1`, `recall_at_5` | How often a lost photo's own found photo ranks first, or in the top five, among all found photos |
| `auc` | The chance that a same-object pair scores above a different-object pair |
| `mean_same`, `mean_different`, `margin` | Average scores of the two kinds of pair, and the gap between them |
| `lowest_same`, `highest_different` | The overlap, if any: a guide for the visual thresholds |

## The data

`data/pairs.json` lists the pairs. Today it holds the **seed set**: eight CC0 or public-domain sample images from scikit-image, each with a "found" photo made from it by a change a second photo would bring (closer and tilted, darker, a worse camera, mirrored, brighter and turned). `make_seed.py` rebuilds it. It is easy on purpose and only shows that the pipeline works; it says little about real lost-and-found photos.

**Adding real pairs.** Photograph an everyday object twice, as an owner and as a finder would: different place, angle, light and phone if possible. Save them as `data/<name>-lost.jpg` and `data/<name>-found.jpg` (any size; the model shrinks them), and add an entry to `pairs.json` with `"kind": "real"` and the photographer's permission as the licence. 30 to 100 pairs is the goal (SRS 7.6). Similar-looking different objects (two black umbrellas) make the set honest.

## The gate

`gate.json` holds the minimums. DINOv2-small scores 1.0 / 1.0 / 0.92 (recall@1 / AUC / margin) on the seed set. `tests/test_eval.py` builds a deliberately bad model, one that only looks at a photo's average colour, and checks that the gate rejects it: it scores recall@1 0.5 and AUC 0.86. When real pairs replace the seed set, rerun the evaluation, record the numbers in ADR-007 and set the minimums just under them.
