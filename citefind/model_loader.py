"""
Shared embedding model loader, with caching.

Two backends give the same vectors: ONNX Runtime (the default install, no
PyTorch) and sentence-transformers on PyTorch (``citefind[gpu]``, for a GPU
or Apple silicon). ``embedding.backend`` picks one: ``auto`` (the default)
uses PyTorch when it is installed and ONNX Runtime otherwise.
"""

import logging
import warnings
from typing import Optional
import threading
from contextlib import contextmanager

logger = logging.getLogger(__name__)

# The Hugging Face hub warns on every start that requests are unauthenticated.
# A token only raises download rate limits, which a 90 MB one-time download
# does not need, so keep that notice out of the terminal.
logging.getLogger("huggingface_hub").setLevel(logging.ERROR)
warnings.filterwarnings("ignore", message=".*unauthenticated requests to the HF Hub.*")

# Module-level cache for the model
_model_cache: Optional[object] = None
_model_lock = threading.Lock()
_model_device: Optional[str] = None
_model_name: Optional[str] = None
# One encode at a time. The web server and the folder watcher run in different
# threads, and the Apple GPU backend (MPS) is not safe to call from two at once.
_encode_lock = threading.RLock()

# Searches wait for the model too. Indexing encodes in small batches and calls
# yield_to_queries() between them, so a search never waits behind more than one
# small batch, even while a large folder is being indexed.
_waiting_queries = 0
_waiting_cond = threading.Condition()


@contextmanager
def query_priority():
    """Mark a search as waiting for the model, so indexing lets it go first."""
    global _waiting_queries
    with _waiting_cond:
        _waiting_queries += 1
    try:
        yield
    finally:
        with _waiting_cond:
            _waiting_queries -= 1
            _waiting_cond.notify_all()


def yield_to_queries(timeout: float = 5.0) -> None:
    """Called by indexing between batches: wait while a search needs the model."""
    with _waiting_cond:
        if _waiting_queries:
            _waiting_cond.wait_for(lambda: _waiting_queries == 0, timeout=timeout)


def _serialize_encode(model):
    """Make model.encode hold _encode_lock, so callers in any thread are safe."""
    if getattr(model, "_la_encode_locked", False):
        return model
    raw_encode = model.encode

    def encode(*args, **kwargs):
        with _encode_lock:
            return raw_encode(*args, **kwargs)

    model.encode = encode
    model._la_encode_locked = True
    return model


def _get_model_name_from_config() -> str:
    """Get model name from config, with fallback to default."""
    try:
        from .config import get_config
        config = get_config()
        model = config.get("embedding", {}).get("model", "sentence-transformers/all-MiniLM-L6-v2")
        if model and "/" not in model:
            return f"sentence-transformers/{model}"
        return model or "sentence-transformers/all-MiniLM-L6-v2"
    except Exception:
        return "sentence-transformers/all-MiniLM-L6-v2"


# Models that failed to load, by name, with when and why. A second call within
# RETRY_AFTER seconds returns None at once instead of trying the download again,
# so indexing a folder can't spend minutes retrying the same failed download
# for every file.
RETRY_AFTER = 300.0
_failed: dict = {}


def last_load_error(model_name: Optional[str] = None) -> Optional[str]:
    """Why the embedding model last failed to load in this process, or None."""
    if model_name is None:
        model_name = _get_model_name_from_config()
    hit = _failed.get(model_name)
    return hit[1] if hit else None


def _remember_failure(model_name: str, error: str) -> None:
    import time as _time
    _failed[model_name] = (_time.monotonic(), error)


def _recently_failed(model_name: str) -> bool:
    import time as _time
    hit = _failed.get(model_name)
    return bool(hit) and _time.monotonic() - hit[0] < RETRY_AFTER


def _backend() -> str:
    """``embedding.backend``: auto, onnx or torch. The older ``embedding.use_onnx: true`` means onnx."""
    try:
        from .config import get_config
        emb = get_config().get("embedding", {}) or {}
    except Exception:
        emb = {}
    value = str(emb.get("backend") or "auto").strip().lower()
    if value == "auto" and emb.get("use_onnx"):
        value = "onnx"
    return value if value in ("auto", "onnx", "torch") else "auto"


def _torch_installed() -> bool:
    import importlib.util

    return all(importlib.util.find_spec(m) is not None for m in ("sentence_transformers", "torch"))


def active_backend() -> str:
    """The backend the next model load uses: onnx or torch."""
    backend = _backend()
    if backend == "onnx" or (backend == "auto" and not _torch_installed()):
        return "onnx"
    return "torch"


def _load_onnx(model_name: str):
    """The model on ONNX Runtime, cached like the PyTorch one. None (with the reason remembered) on failure."""
    global _model_cache, _model_device, _model_name
    from . import onnx_embed

    with _model_lock:
        if _model_cache is not None and _model_device == "onnx" and _model_name == model_name:
            return _model_cache
        if not onnx_embed.available():
            _remember_failure(model_name, 'onnxruntime and tokenizers are not installed (pip install citefind), '
                                          'and neither is PyTorch (pip install "citefind[gpu]")')
            logger.error("No embedding backend installed")
            return None
        if _quantize_wanted():
            logger.warning("embedding.quantize applies to the PyTorch backend only; ONNX runs the full model")
        logger.info(f"Loading embedding model '{model_name}' on ONNX Runtime")
        try:
            model = onnx_embed.OnnxEmbedder(model_name)
        except Exception as e:
            logger.error(f"Failed to load model: {e}")
            _remember_failure(model_name, str(e) or type(e).__name__)
            return None
        _model_cache, _model_device, _model_name = model, "onnx", model_name
        return model


def get_embedding_model(device: Optional[str] = None, model_name: Optional[str] = None):
    """
    Get or create the SentenceTransformer model instance.
    
    Uses singleton pattern to cache the model and avoid reloading.
    Model name is read from config.embedding.model when not provided.
    
    Args:
        device: Device to load model on ('mps', 'cuda', 'cpu', or None for auto-detect)
        model_name: Name of the model to load (None = use config)
    
    Returns:
        SentenceTransformer model instance, or None if import fails
    """
    global _model_cache, _model_device, _model_name
    
    if model_name is None:
        model_name = _get_model_name_from_config()
    
    if _recently_failed(model_name):
        return None
    if active_backend() == "onnx":
        return _load_onnx(model_name)
    try:
        from sentence_transformers import SentenceTransformer
        import torch
    except ImportError as e:
        logger.error("sentence-transformers not available")
        _remember_failure(model_name, f'embedding.backend is torch, but PyTorch is not installed ({e}); '
                                      'pip install "citefind[gpu]" or set embedding.backend: auto')
        return None
    
    # Device from the caller, then config (embedding.device), then auto-detect
    if device is None:
        try:
            from .config import get_config
            configured = str(get_config().get("embedding", {}).get("device") or "auto").lower()
        except Exception:
            configured = "auto"
        if configured != "auto":
            device = configured
    if device is None:
        if torch.backends.mps.is_available():
            device = 'mps'
        elif torch.cuda.is_available():
            device = 'cuda'
        else:
            device = 'cpu'
    
    # Check if we have a cached model for the same device and model
    with _model_lock:
        if _model_cache is not None and _model_device == device and _model_name == model_name:
            logger.debug(f"Reusing cached model '{model_name}' on device: {device}")
            return _model_cache
        
        # Load model (first time or device/model changed)
        logger.info(f"Loading SentenceTransformer model '{model_name}' on device: {device}")
        try:
            _model_cache = SentenceTransformer(model_name, device=device)
            if device == "cpu" and _quantize_wanted():
                _model_cache = _quantize(_model_cache)
            _serialize_encode(_model_cache)
            _model_device = device
            _model_name = model_name
            logger.info(f"Model loaded successfully on {device}")
            return _model_cache
        except Exception as e:
            logger.error(f"Failed to load model: {e}")
            _remember_failure(model_name, str(e) or type(e).__name__)
            return None


def _quantize_wanted() -> bool:
    try:
        from .config import get_config
        return bool(get_config().get("embedding", {}).get("quantize", False))
    except Exception:
        return False


def _quantize(model):
    """Run the model's linear layers in 8-bit on the CPU (embedding.quantize).

    About 1.5x faster on a CPU. Vectors differ slightly from the full model's.
    Files indexed before keep their vectors until they change, and vectors are
    only reused between chunks made with the same setting.
    """
    try:
        import torch

        engines = torch.backends.quantized.supported_engines
        if "qnnpack" in engines and "fbgemm" not in engines:
            torch.backends.quantized.engine = "qnnpack"  # Apple silicon and other ARM CPUs
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            quantized = torch.quantization.quantize_dynamic(model, {torch.nn.Linear}, dtype=torch.qint8)
        quantized._citefind_8bit = True
        logger.info("Embedding model runs in 8-bit on the CPU (embedding.quantize)")
        return quantized
    except Exception as e:
        logger.warning(f"Could not run the model in 8-bit, using it as is: {e}")
        return model


def clear_model_cache():
    """Clear the cached model (useful for testing or memory management)."""
    global _model_cache, _model_device, _model_name
    with _model_lock:
        _model_cache = None
        _model_device = None
        _model_name = None
        _failed.clear()
        logger.info("Model cache cleared")


def encode_text(texts, model_name: str = 'all-MiniLM-L6-v2', device: Optional[str] = None, 
                convert_to_tensor: bool = False):
    """
    Convenience function to encode text(s) using cached model.
    
    Args:
        texts: Single string or list of strings to encode
        model_name: Name of the model to use
        device: Device to use (None for auto-detect)
        convert_to_tensor: Whether to return tensors or numpy arrays
    
    Returns:
        Embeddings as numpy array or tensor
    """
    model = get_embedding_model(device=device, model_name=model_name)
    if model is None:
        return None
    
    # Ensure texts is a list
    if isinstance(texts, str):
        texts = [texts]
    
    return model.encode(texts, convert_to_tensor=convert_to_tensor)
