"""The model gate (eval/evaluate.py): the served model passes, a bad one fails (P3 exit)."""

import hashlib
import json
import shutil
from pathlib import Path

import onnx
import pytest
from onnx import TensorProto, helper

from app.model import DEFAULT_DIR
from eval.evaluate import HERE, auc, check, evaluate, main

GATE = HERE / "gate.json"


def colour_only_model(directory: Path) -> Path:
    """A plausible but bad matcher: the photo's average colour as its "embedding".

    Same input and output names as DINOv2, so it loads and serves like the real one.
    """
    graph = helper.make_graph(
        [
            helper.make_node("ReduceMean", ["pixel_values"], ["mean"], axes=[2, 3], keepdims=0),
            helper.make_node("Unsqueeze", ["mean", "axis"], ["last_hidden_state"]),
        ],
        "colour_mean",
        [helper.make_tensor_value_info("pixel_values", TensorProto.FLOAT, ["n", 3, "h", "w"])],
        [helper.make_tensor_value_info("last_hidden_state", TensorProto.FLOAT, ["n", 1, 3])],
        [helper.make_tensor("axis", TensorProto.INT64, [1], [1])],
    )
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17)])
    model.ir_version = 8
    directory.mkdir(parents=True, exist_ok=True)
    weights = directory / "model.onnx"
    onnx.save(model, weights)
    manifest = json.loads((Path(DEFAULT_DIR) / "manifest.json").read_text())
    manifest |= {
        "name": "colour-mean",
        "version": "0.0.1",
        "embedding_dim": 3,
        "sha256": hashlib.sha256(weights.read_bytes()).hexdigest(),
    }
    (directory / "manifest.json").write_text(json.dumps(manifest))
    return directory


@pytest.fixture(scope="module")
def real_report():
    return evaluate(Path(DEFAULT_DIR), HERE / "data")


def test_the_served_model_passes_the_gate(real_report):
    assert check(real_report, json.loads(GATE.read_text())) == []
    assert real_report["model"]["name"] == "dinov2-small-int8"


def test_the_previous_fp32_model_still_passes_the_gate():
    """dinov2-small 1.0.0 stays in the image for a rollback, so it stays gated."""
    report = evaluate(Path(DEFAULT_DIR).parent / "dinov2-small", HERE / "data")
    assert report["model"] == {"name": "dinov2-small", "version": "1.0.0"}
    assert check(report, json.loads(GATE.read_text())) == []


def test_a_colour_only_model_fails_the_gate(tmp_path):
    report = evaluate(colour_only_model(tmp_path), HERE / "data")
    failures = check(report, json.loads(GATE.read_text()))
    # Measured on the 56 pairs: recall@1 0.25 and AUC 0.81. Its margin (0.61) passes:
    # ImageNet normalisation spreads average colours apart, so the margin alone would not
    # catch it.
    failed = {f.split()[0] for f in failures}
    assert {"recall_at_1", "auc"} <= failed, report
    # Different objects can score higher than the same object photographed again.
    assert report["highest_different"] > report["lowest_same"]


def test_the_command_exits_1_when_the_gate_fails(tmp_path, capsys):
    bad = colour_only_model(tmp_path / "model")
    args = ["--model-dir", str(bad), "--gate", str(GATE), "--out", str(tmp_path / "r.json")]
    assert main(args) == 1
    assert "GATE FAILED" in capsys.readouterr().out
    assert json.loads((tmp_path / "r.json").read_text())["model"]["name"] == "colour-mean"


def test_a_model_whose_weights_do_not_match_its_manifest_is_not_scored(tmp_path):
    shutil.copy(Path(DEFAULT_DIR) / "manifest.json", tmp_path / "manifest.json")
    (tmp_path / "model.onnx").write_bytes(b"not the model")
    with pytest.raises(RuntimeError, match="sha256"):
        evaluate(tmp_path, HERE / "data")


def test_every_pair_is_a_real_file():
    pairs = json.loads((HERE / "data" / "pairs.json").read_text())["pairs"]
    assert len(pairs) >= 50
    assert {p["kind"] for p in pairs} == {"seed", "objectron"}
    for p in pairs:
        assert (HERE / "data" / p["lost"]).is_file() and (HERE / "data" / p["found"]).is_file()
        assert p["licence"]


@pytest.mark.parametrize(
    ("positives", "negatives", "expected"),
    [([0.9, 0.8], [0.1, 0.2], 1.0), ([0.1], [0.9], 0.0), ([0.5], [0.5], 0.5)],
)
def test_auc(positives, negatives, expected):
    import numpy as np

    assert auc(np.array(positives), np.array(negatives)) == expected
