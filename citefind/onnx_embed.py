"""Embeddings on ONNX Runtime, without PyTorch.

The default install runs the embedding model with ONNX Runtime (about 30 MB)
and the ``tokenizers`` library instead of PyTorch (1 to 2 GB). It reads the
ONNX copy that sentence-transformers models publish (``onnx/model.onnx``) and
pools and normalises the way sentence-transformers does, so its vectors match
the PyTorch model's to within rounding. CI checks that they do.

``citefind[gpu]`` installs PyTorch and sentence-transformers; with them
installed, the PyTorch model is used, as before (see ``model_loader``).
"""

from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path
from typing import List, Optional, Sequence

import numpy as np

logger = logging.getLogger(__name__)

ONNX_FILES = ("onnx/model.onnx", "model.onnx")
DEFAULT_MAX_LENGTH = 256


def available() -> bool:
    """True when ONNX Runtime and tokenizers are installed."""
    import importlib.util

    return all(importlib.util.find_spec(m) is not None for m in ("onnxruntime", "tokenizers"))


def _fetch(model: str, name: str, required: bool = True) -> Optional[str]:
    """The local path of one of the model's files: from a folder on disk, or downloaded once and cached."""
    local = Path(os.path.expanduser(model))
    if local.is_dir():
        path = local / name
        if path.is_file():
            return str(path)
        if required:
            raise FileNotFoundError(f"{name} is not in {local}")
        return None
    from huggingface_hub import hf_hub_download

    try:
        return hf_hub_download(model, name)
    except Exception as e:  # missing optional file, or no network
        if required:
            raise
        logger.debug("No %s in %s: %s", name, model, e)
        return None


def _json(path: Optional[str]) -> dict:
    if not path:
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


class OnnxEmbedder:
    """A sentence-transformers model run on ONNX Runtime, with the ``encode`` the rest of Citefind uses."""

    backend = "onnx"
    _citefind_8bit = False

    def __init__(self, model: str, threads: Optional[int] = None):
        import onnxruntime as ort
        from tokenizers import Tokenizer

        self.model_name = model
        onnx_path = None
        errors = []
        for name in ONNX_FILES:
            try:
                onnx_path = _fetch(model, name)
                break
            except Exception as e:
                errors.append(f"{name}: {e}")
        if onnx_path is None:
            raise RuntimeError(f"{model} has no ONNX copy ({'; '.join(errors)}). Use a sentence-transformers "
                               'model that publishes onnx/model.onnx, or pip install "citefind[gpu]".')
        st = _json(_fetch(model, "sentence_bert_config.json", required=False))
        modules = _json(_fetch(model, "modules.json", required=False))
        pooling = _json(_fetch(model, "1_Pooling/config.json", required=False))
        self.max_length = int(st.get("max_seq_length") or DEFAULT_MAX_LENGTH)
        self.pooling = "cls" if pooling.get("pooling_mode_cls_token") else "mean"
        self.normalizes = any("Normalize" in str(m.get("type", "")) for m in modules) if isinstance(modules, list) \
            else False
        self.tokenizer = Tokenizer.from_file(_fetch(model, "tokenizer.json"))
        if not hasattr(self.tokenizer, "enable_truncation"):
            raise RuntimeError('this version of the tokenizers package is not supported yet; '
                               'pip install "tokenizers<1"')
        self.tokenizer.enable_truncation(self.max_length)
        self.tokenizer.enable_padding()
        opts = ort.SessionOptions()
        if threads:
            opts.intra_op_num_threads = int(threads)
        self.session = ort.InferenceSession(onnx_path, sess_options=opts, providers=["CPUExecutionProvider"])
        self._inputs = {i.name for i in self.session.get_inputs()}
        self._lock = threading.Lock()
        self._dim: Optional[int] = None

    def get_sentence_embedding_dimension(self) -> int:
        if self._dim is None:
            self._dim = int(self.encode(["dimension"]).shape[1])
        return self._dim

    def _run(self, texts: Sequence[str]) -> np.ndarray:
        encs = self.tokenizer.encode_batch(list(texts))
        ids = np.array([e.ids for e in encs], dtype=np.int64)
        mask = np.array([e.attention_mask for e in encs], dtype=np.int64)
        feed = {"input_ids": ids, "attention_mask": mask}
        if "token_type_ids" in self._inputs:
            feed["token_type_ids"] = np.array([e.type_ids for e in encs], dtype=np.int64)
        with self._lock:
            hidden = self.session.run(None, {k: v for k, v in feed.items() if k in self._inputs})[0]
        if self.pooling == "cls":
            return hidden[:, 0, :]
        m = mask[:, :, None].astype(hidden.dtype)
        return (hidden * m).sum(axis=1) / np.clip(m.sum(axis=1), 1e-9, None)

    def encode(self, sentences, batch_size: int = 32, convert_to_tensor: bool = False,
               convert_to_numpy: bool = True, show_progress_bar: bool = False,
               normalize_embeddings: bool = False, **_ignored) -> np.ndarray:
        """Vectors for ``sentences`` as a float32 array, one row each (one vector for a single string)."""
        single = isinstance(sentences, str)
        texts: List[str] = [sentences] if single else list(sentences)
        if not texts:
            return np.zeros((0, self._dim or 0), dtype=np.float32)
        # Sort by length so each batch pads to similar lengths, then put them back.
        order = sorted(range(len(texts)), key=lambda i: len(texts[i]))
        out = np.zeros((len(texts),), dtype=object)
        rows = []
        step = max(1, int(batch_size))
        for i in range(0, len(order), step):
            idx = order[i:i + step]
            rows.append((idx, self._run([texts[j] for j in idx])))
        dim = rows[0][1].shape[1]
        out = np.zeros((len(texts), dim), dtype=np.float32)
        for idx, vecs in rows:
            out[idx] = vecs
        if self.normalizes or normalize_embeddings:
            out /= np.clip(np.linalg.norm(out, axis=1, keepdims=True), 1e-12, None)
        self._dim = dim
        return out[0] if single else out
