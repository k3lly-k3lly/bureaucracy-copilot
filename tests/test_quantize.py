"""Tests for copilot.quantize, on a tiny hand-made model instead of the real 640 MB one."""

import numpy as np
import onnx
import onnxruntime
from onnx import TensorProto, helper, numpy_helper

from copilot.quantize import MODEL_FILE, build


def tiny_model(path):
    """y = x @ W with a 256x256 weight matrix: enough for quantization to shrink it."""
    weights = np.random.default_rng(0).normal(size=(256, 256)).astype(np.float32)
    graph = helper.make_graph(
        [helper.make_node("MatMul", ["x", "W"], ["y"])],
        "tiny",
        [helper.make_tensor_value_info("x", TensorProto.FLOAT, [1, 256])],
        [helper.make_tensor_value_info("y", TensorProto.FLOAT, [1, 256])],
        [numpy_helper.from_array(weights, "W")],
    )
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17)])
    model.ir_version = 8
    path.parent.mkdir(parents=True, exist_ok=True)
    onnx.save(model, path)


def run(path, x):
    session = onnxruntime.InferenceSession(str(path), providers=["CPUExecutionProvider"])
    return session.run(None, {"x": x})[0]


def test_build_makes_a_smaller_model_that_gives_nearly_the_same_output(tmp_path):
    original = tmp_path / "original"
    tiny_model(original / MODEL_FILE)
    (original / "tokenizer.json").write_text("{}")
    (original / "config.json").write_text("{}")

    output = build(original, tmp_path / "int8", ourselves=True)

    assert (output / "tokenizer.json").exists()  # tokenizer + config copied alongside
    assert (output / "config.json").exists()
    small, big = (output / MODEL_FILE).stat().st_size, (original / MODEL_FILE).stat().st_size
    assert small < big / 3  # 8-bit weights: roughly 4x smaller

    x = np.random.default_rng(1).normal(size=(1, 256)).astype(np.float32)
    exact, approx = run(original / MODEL_FILE, x), run(output / MODEL_FILE, x)
    exact, approx = exact.ravel(), approx.ravel()
    cosine = float(exact @ approx / (np.linalg.norm(exact) * np.linalg.norm(approx)))
    assert cosine > 0.99  # same direction: what matters for similarity search


def test_default_uses_jinas_official_8bit_file(tmp_path, monkeypatch):
    from copilot import quantize

    original = tmp_path / "original"
    tiny_model(original / MODEL_FILE)
    (original / "tokenizer.json").write_text("{}")
    official = tmp_path / "hf_cache" / "model_quantized.onnx"
    official.parent.mkdir()
    official.write_bytes(b"official int8 model")
    requested = []

    def fake_download(repo, filename):
        requested.append((repo, filename))
        return str(official)

    monkeypatch.setattr("huggingface_hub.hf_hub_download", fake_download)
    output = quantize.build(original, tmp_path / "int8")
    assert requested == [("jinaai/jina-embeddings-v2-base-de", "onnx/model_quantized.onnx")]
    assert (output / MODEL_FILE).read_bytes() == b"official int8 model"
    assert (output / "tokenizer.json").exists()


def test_build_can_replace_a_read_only_earlier_version(tmp_path):
    # Regression: a copy of the read-only Hugging Face cache file blocked the next build.
    original = tmp_path / "original"
    tiny_model(original / MODEL_FILE)
    old = tmp_path / "int8" / MODEL_FILE
    old.parent.mkdir(parents=True)
    old.write_bytes(b"old")
    old.chmod(0o444)
    build(original, tmp_path / "int8", ourselves=True)
    assert (tmp_path / "int8" / MODEL_FILE).read_bytes() != b"old"
