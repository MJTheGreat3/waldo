"""Scores a matcher model on labelled lost/found pairs, and gates it.

Each pair in data/pairs.json is one object photographed twice: a "lost" photo and a
"found" photo. Every other lost/found combination is a different object. The script
embeds every photo with the model exactly as the service does (app.model.open_model,
app.embedding) and reports:

- recall@1 and recall@5: how often a lost photo's own found photo ranks first, or in
  the top five, among all the found photos (what the matches page shows first)
- AUC: the chance that a same-object pair scores above a different-object pair
- the mean score of same-object and of different-object pairs, and the margin between
- the lowest same-object score and the highest different-object score, as a guide for
  the visual thresholds in ADR-007

With --gate it compares those to the minimums in gate.json and exits 1 if any is
missed, so CI refuses a model (or a preprocessing change) that matches worse.

    python -m eval.evaluate [--model-dir DIR] [--data DIR]
                            [--gate eval/gate.json] [--out report.json]
"""

import argparse
import json
import sys
from pathlib import Path

import numpy as np

from app.embedding import decode, embed
from app.model import DEFAULT_DIR, open_model

HERE = Path(__file__).parent


def embed_files(session, preprocessing: dict, paths: list[Path]) -> np.ndarray:
    return np.stack([embed(session, decode(p.read_bytes()), preprocessing) for p in paths])


def auc(positives: np.ndarray, negatives: np.ndarray) -> float:
    """P(a positive scores above a negative), ties counting half."""
    greater = (positives[:, None] > negatives[None, :]).sum()
    ties = (positives[:, None] == negatives[None, :]).sum()
    return float((greater + 0.5 * ties) / (len(positives) * len(negatives)))


def evaluate(model_dir: Path, data_dir: Path) -> dict:
    pairs = json.loads((data_dir / "pairs.json").read_text())["pairs"]
    session, manifest = open_model(model_dir)
    pre = manifest["preprocessing"]
    lost = embed_files(session, pre, [data_dir / p["lost"] for p in pairs])
    found = embed_files(session, pre, [data_dir / p["found"] for p in pairs])

    scores = lost @ found.T  # unit vectors, so cosine similarity
    n = len(pairs)
    positives = np.diag(scores)
    negatives = scores[~np.eye(n, dtype=bool)]
    # Rank of each lost photo's own found photo among all found photos (0 = first).
    ranks = (scores > positives[:, None]).sum(axis=1)

    return {
        "model": {"name": manifest["name"], "version": manifest["version"]},
        "pairs": n,
        "recall_at_1": float(np.mean(ranks < 1)),
        "recall_at_5": float(np.mean(ranks < 5)),
        "auc": auc(positives, negatives),
        "mean_same": float(positives.mean()),
        "mean_different": float(negatives.mean()),
        "margin": float(positives.mean() - negatives.mean()),
        "lowest_same": float(positives.min()),
        "highest_different": float(negatives.max()),
        "per_pair": {
            p["id"]: {"score": round(float(positives[i]), 4), "rank": int(ranks[i]) + 1}
            for i, p in enumerate(pairs)
        },
    }


def check(report: dict, gate: dict) -> list[str]:
    """The gate's minimums that the report misses, as messages; empty when it passes."""
    return [
        f"{metric} {report[metric]:.3f} is below the minimum {minimum}"
        for metric, minimum in gate["minimum"].items()
        if report[metric] < minimum
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model-dir", type=Path, default=Path(DEFAULT_DIR))
    parser.add_argument("--data", type=Path, default=HERE / "data")
    parser.add_argument("--gate", type=Path, help="fail (exit 1) below the minimums in this file")
    parser.add_argument("--out", type=Path, help="write the report here as JSON")
    args = parser.parse_args(argv)

    report = evaluate(args.model_dir, args.data)
    if args.out:
        args.out.write_text(json.dumps(report, indent=2) + "\n")
    model = report["model"]
    print(f"model {model['name']} {model['version']} on {report['pairs']} pairs")
    keys = ("recall_at_1", "recall_at_5", "auc", "mean_same", "mean_different", "margin",
            "lowest_same", "highest_different")
    for key in keys:
        print(f"  {key:18} {report[key]:.3f}")
    if not args.gate:
        return 0
    failures = check(report, json.loads(args.gate.read_text()))
    for failure in failures:
        print(f"GATE FAILED: {failure}")
    if not failures:
        print("gate passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
