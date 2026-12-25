"""ONNX Runtime gives the same vectors as PyTorch for the default model. Runs in CI (CITEFIND_REAL_MODELS=1)."""

import os

import numpy as np
import pytest

pytestmark = pytest.mark.skipif(os.environ.get("CITEFIND_REAL_MODELS") != "1",
                                reason="downloads the real search model; set CITEFIND_REAL_MODELS=1")

MODEL = "sentence-transformers/all-MiniLM-L6-v2"
TEXTS = [
    "Boil the spaghetti in salted water.",
    "Quarterly budget review: marketing spend, hiring plan and travel costs.",
    "Evil Con Carne is an American animated television series created by Maxwell Atoms.",
    "The 2016\u201317 NHL season was the 100th season of operation of the National Hockey League.",
    "short",
    " ".join(["a very long passage about rivers, harbors and bridges"] * 60),  # past the 256-token limit
]


def test_onnx_vectors_match_pytorch():
    from sentence_transformers import SentenceTransformer

    from citefind.onnx_embed import OnnxEmbedder

    torch_vecs = SentenceTransformer(MODEL, device="cpu").encode(TEXTS, normalize_embeddings=True)
    onnx_vecs = OnnxEmbedder(MODEL).encode(TEXTS, normalize_embeddings=True)
    cos = (torch_vecs * onnx_vecs).sum(axis=1)
    assert cos.min() > 0.999, cos
    assert np.abs(torch_vecs - onnx_vecs).max() < 0.01
