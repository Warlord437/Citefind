"""The ONNX Runtime embedder, on a tiny model built in the test (no download)."""

import json

import numpy as np
import pytest

pytest.importorskip("onnxruntime")
onnx = pytest.importorskip("onnx")
pytest.importorskip("tokenizers")

WORDS = ["[PAD]", "[UNK]", "boil", "the", "spaghetti", "in", "salted", "water", "budget", "review"]
DIM = 8


@pytest.fixture
def tiny_model(tmp_path):
    from onnx import TensorProto, helper, numpy_helper
    from tokenizers import Tokenizer, models, pre_tokenizers

    folder = tmp_path / "tiny"
    (folder / "onnx").mkdir(parents=True)
    (folder / "1_Pooling").mkdir()
    tok = Tokenizer(models.WordLevel({w: i for i, w in enumerate(WORDS)}, unk_token="[UNK]"))
    tok.pre_tokenizer = pre_tokenizers.Whitespace()
    tok.save(str(folder / "tokenizer.json"))
    rng = np.random.default_rng(0)
    table = rng.normal(size=(len(WORDS), DIM)).astype(np.float32)
    graph = helper.make_graph(
        [helper.make_node("Gather", ["table", "input_ids"], ["last_hidden_state"])],
        "tiny",
        [helper.make_tensor_value_info("input_ids", TensorProto.INT64, [None, None]),
         helper.make_tensor_value_info("attention_mask", TensorProto.INT64, [None, None]),
         helper.make_tensor_value_info("token_type_ids", TensorProto.INT64, [None, None])],
        [helper.make_tensor_value_info("last_hidden_state", TensorProto.FLOAT, [None, None, DIM])],
        [numpy_helper.from_array(table, "table")],
    )
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 13)])
    model.ir_version = 8
    onnx.save(model, str(folder / "onnx" / "model.onnx"))
    (folder / "sentence_bert_config.json").write_text(json.dumps({"max_seq_length": 4}))
    (folder / "modules.json").write_text(json.dumps([
        {"type": "sentence_transformers.models.Transformer"}, {"type": "sentence_transformers.models.Pooling"},
        {"type": "sentence_transformers.models.Normalize"}]))
    (folder / "1_Pooling" / "config.json").write_text(json.dumps({"pooling_mode_mean_tokens": True}))
    return folder, table


def _expected(table, text, max_len=4):
    ids = [WORDS.index(w) if w in WORDS else 1 for w in text.lower().split()][:max_len]
    v = table[ids].mean(axis=0)
    return v / np.linalg.norm(v)


def test_vectors_are_mean_pooled_and_normalised(tiny_model):
    from citefind.onnx_embed import OnnxEmbedder

    folder, table = tiny_model
    model = OnnxEmbedder(str(folder))
    texts = ["boil the spaghetti", "budget review", "boil the spaghetti in salted water"]
    out = model.encode(texts, batch_size=2)
    assert out.shape == (3, DIM) and out.dtype == np.float32
    for row, text in zip(out, texts):
        np.testing.assert_allclose(row, _expected(table, text), rtol=1e-5, atol=1e-6)
    np.testing.assert_allclose(model.encode("budget review"), out[1], rtol=1e-6)
    assert model.get_sentence_embedding_dimension() == DIM


def test_the_loader_uses_onnx_without_pytorch(tiny_model, monkeypatch):
    import citefind.model_loader as ml
    from citefind.onnx_embed import OnnxEmbedder

    monkeypatch.undo()  # the real loader, not the suite's stand-in model
    folder, _ = tiny_model
    ml.clear_model_cache()
    monkeypatch.setattr(ml, "_torch_installed", lambda: False)
    assert ml.active_backend() == "onnx"
    model = ml.get_embedding_model(model_name=str(folder))
    assert isinstance(model, OnnxEmbedder)
    assert ml.get_embedding_model(model_name=str(folder)) is model  # cached
    ml.clear_model_cache()


def test_a_model_without_an_onnx_copy_fails_once_with_the_reason(tmp_path, monkeypatch):
    import citefind.model_loader as ml

    monkeypatch.undo()
    ml.clear_model_cache()
    monkeypatch.setattr(ml, "_torch_installed", lambda: False)
    (tmp_path / "empty").mkdir()
    assert ml.get_embedding_model(model_name=str(tmp_path / "empty")) is None
    assert "no ONNX copy" in ml.last_load_error(str(tmp_path / "empty"))
    ml.clear_model_cache()


def test_backend_setting(monkeypatch, config_file):
    import citefind.model_loader as ml
    monkeypatch.setenv("CITEFIND_EMBEDDING_BACKEND", "torch")
    monkeypatch.setattr(ml, "_torch_installed", lambda: False)
    assert ml.active_backend() == "torch"  # asked for; the load then says PyTorch is missing
    monkeypatch.setenv("CITEFIND_EMBEDDING_BACKEND", "auto")
    assert ml.active_backend() == "onnx"
    monkeypatch.setattr(ml, "_torch_installed", lambda: True)
    assert ml.active_backend() == "torch"
