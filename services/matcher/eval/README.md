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

`data/pairs.json` lists 56 pairs of two kinds:

- **48 real pairs from [Objectron](https://github.com/google-research-datasets/Objectron)** (Google, C-UDA-1.0, licence in `data/objectron/LICENSE`): eight each of cups, bottles, shoes, cameras, laptops and books. Each Objectron video is a phone walking around one object in a real room, so two frames far apart (15% and 65% of the way through) are certainly the same object from different angles, with real light and clutter. Eight of each kind make look-alikes. `fetch_objectron.py` rebuilds them; it takes the first videos of each category's test index, so nothing is picked by hand or by the model.
- **8 seed pairs**: CC0 and public-domain scikit-image samples, each with a synthetic second photo (closer and tilted, darker, a worse camera, mirrored, brighter and turned). `make_seed.py` rebuilds them.

**Limits.** Both frames of an Objectron pair come from one video, so the background is the same, which is easier than an owner's photo and a finder's photo taken in different places. Objectron has no bags, keys, wallets or phones.

**Adding pairs.** Any two photos of one object, taken as an owner and as a finder would, can join: save them as `data/<name>-lost.jpg` and `data/<name>-found.jpg`, add an entry to `pairs.json` with its source and licence, and rerun the evaluation.

## The gate

`gate.json` holds the minimums, set just under what DINOv2-small scores on the 56 pairs: recall@1 0.946, AUC 0.998, margin 0.720. `tests/test_eval.py` builds a deliberately bad model, one that only looks at a photo's average colour, and checks that the gate rejects it: it scores recall@1 0.25 and AUC 0.81. When pairs are added, rerun the evaluation, record the numbers in ADR-007 and move the minimums with them.
