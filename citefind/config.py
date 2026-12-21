"""
Central configuration loader with sane defaults and environment overrides.

Lookup order for the config file:
  1. the path passed to ``load_config`` / ``--config``
  2. ``$CITEFIND_CONFIG``
  3. ``./config.yaml`` in the current directory
  4. ``~/.citefind/config.yaml``
  5. ``config.yaml`` in a source checkout (next to the ``citefind`` package)

Relative paths inside the config file are resolved relative to the file that
defines them. Without a config file, data is stored in ``~/.citefind``
(override with ``$CITEFIND_HOME`` or ``$CITEFIND_STORE_PATH``).

Citefind used to be called local-agent. For one release the old names still
work: ``$LOCAL_AGENT_CONFIG``, ``$LOCAL_AGENT_HOME``, every ``LA_*`` variable,
and ``~/.local-agent`` when ``~/.citefind`` does not exist yet. The new names
win when both are set.
"""

from __future__ import annotations

import copy
import logging
import os
from pathlib import Path
import re
from typing import Any, Dict, Optional, Tuple

import yaml

logger = logging.getLogger(__name__)

DEFAULT: Dict[str, Any] = {
    "index": {
        "paths": ["~/Documents"],
        "allow_exts": [".txt", ".md", ".markdown", ".pdf", ".docx", ".html", ".htm", ".rtf"],
        "exclude_patterns": [
            "**/node_modules/**",
            "**/.git/**",
            "**/__pycache__/**",
            "**/.venv/**",
            "**/venv/**",
            "**/.cache/**",
            "**/.Trash/**",
            "**/Library/**",
            # Hidden directories *inside* an indexed root are skipped.
            "**/.*/**",
        ],
        # Words per chunk. The embedding model reads only so many word pieces
        # (see embedding.max_seq_tokens), so chunks are capped to fit it and
        # every word of every file is searchable.
        "max_tokens": 180,
        "overlap": 30,
        "sentence_chunking": True,
        "embed_batch": 32,
        "upsert_batch": 2000,
        "max_items": 1000,
        "max_file_size_mb": 50,
        "max_pdf_pages": 500,
        "extraction_timeout": 120,  # seconds per PDF; later pages are skipped
        "extraction_workers": 0,
        "ocr_enabled": False,
        "ocr_paths": [],
        "ocr_backend": "tesseract",  # tesseract | paddleocr | easyocr
        # Languages OCR reads, as Tesseract names them joined with "+", for
        # example "eng+ben+hin". Each needs its language pack installed.
        "ocr_languages": "eng",
    },
    "daemon": {
        "idle_interval_minutes": 30,
        "max_items_per_slice": 1000,
    },
    "watch": {
        # Keep the index up to date while files change (citefind watch,
        # or citefind serve --watch). Folders: index.paths plus any folder
        # indexed from the web UI while watching.
        "enabled": False,
        "debounce_seconds": 2.0,  # wait this long after the last change before indexing
        "rescan_minutes": 60,  # full pass as a safety net for missed events; 0 turns it off
        "use_polling": False,  # poll instead of OS events (network drives, some containers)
    },
    "search": {
        "top_k": 50,
        "lex_k": 100,
        "vec_k": 150,
        "merge_k": 200,
        "timeout_sec": 2.5,
        "max_search_sec": 20.0,
        "parallel_search": True,
        "merge_strategy": "weighted",  # weighted | rrf
        "rrf_k": 60,
        "bm25_weight": 0.55,
        "cosine_weight": 0.45,
        "exact_boost": 0.20,
        "early_pos_boost": 0.10,
        "cache_size": 128,
        "snippet_radius": 50,
        "max_results_per_file": 1,
        "expand_query": False,
        "min_score_threshold": 0.08,
        "min_score_browser": 0.12,
    },
    "embedding": {
        "model": "sentence-transformers/all-MiniLM-L6-v2",
        # How many word pieces the model reads; the rest of a longer text is
        # cut off. 256 for all-MiniLM-L6-v2. Raise it for a model that reads more.
        "max_seq_tokens": 256,
        "normalize_embeddings": True,
        "use_onnx": False,
        # Run the model in 8-bit on a CPU: about 1.5x faster indexing, with
        # slightly different vectors. Off by default. Files indexed before
        # keep their vectors until they change.
        "quantize": False,
        # auto picks the Apple GPU (mps), then cuda, then cpu. Set cpu if the
        # GPU backend misbehaves on your machine.
        "device": "auto",
    },
    "qdrant": {
        # auto: use the Qdrant server at `url` if it answers, otherwise fall
        #       back to embedded storage under <store>/qdrant (no Docker needed)
        # server: always use the server at `url`
        # embedded: always use local on-disk storage
        "mode": "auto",
        "url": "http://localhost:6333",
        "prefer_grpc": False,
        "path": None,  # embedded storage dir; default <store>/qdrant
        "memory_index": True,  # embedded mode: also search vectors in memory
        "collection": "local_agent_vectors",  # old name kept so existing indexes still load
        "dim": 384,
        "hnsw_config": {"m": 32, "ef_construct": 256},
        "optimizers_config": {"default_segment_number": 4},
    },
    "paths": {
        "store": None,  # default: ~/.citefind/store, or ./store next to a config file
        "catalog": None,  # default: <store>/catalog.db
        "frontier": None,  # default: <store>/frontier.json
        "benchmarks": None,  # default: <store>/runs
        "cache": None,  # default: <store>/cache
        "memory": None,  # default: <store>/memory.db
        "facts": None,  # default: <store>/facts.db (Certified facts, see docs/ENGINE.md)
    },
    "web": {
        "host": "127.0.0.1",
        "port": 8000,
        # Extra Host header values accepted by the web server (localhost and
        # 127.0.0.1 are always allowed). Protects against DNS rebinding.
        "allowed_hosts": [],
    },
    "memory": {
        # Notes that AI models and agents save and search (citefind memory,
        # the /memory HTTP API and the MCP tools). Each agent has its own notes.
        "enabled": True,
        "default_agent": "default",
        "max_note_chars": 8000,
        "min_score": 0.15,
        # AI apps may only search and read unless this is true. When true, the
        # HTTP API and MCP servers also offer save_memory and forget_memory.
        # One MCP app can be allowed with `citefind connect <app> --allow-notes`.
        "allow_notes": False,
        # When set, HTTP requests to /memory must send "Authorization: Bearer <key>".
        # Also read from the CITEFIND_API_KEY environment variable.
        "api_key": None,
    },
    "engine": {
        # Certified facts (docs/ENGINE.md). A fact is Certified only when its
        # quote is found in an indexed document or in a file under code_roots.
        "code_roots": [],  # repositories whose files can back facts, read from disk
        "trusted_roots": [],  # if set, only indexed documents under these folders count
        "min_quote_words": 4,
        "mcp_writes": False,  # let MCP apps save facts (same as citefind mcp --allow-facts)
    },
    "llm": {
        "use_ollama": False,
        "model": "llama3.2:3b",
        "timeout_seconds": 15,
    },
    # Paper titles, authors and years from your Zotero library. "auto" uses it
    # when data_dir holds a zotero.sqlite. Citefind only ever reads it.
    "zotero": {
        "enabled": "auto",
        "data_dir": "~/Zotero",
    },
    "browser": {
        "enabled": True,
        "enabled_browsers": ["chrome", "firefox"],
        "max_bookmarks": 10000,
        "max_history": 5000,
    },
}


NEW_HOME = Path("~/.citefind")
OLD_HOME = Path("~/.local-agent")


def env(name: str) -> Optional[str]:
    """Read ``CITEFIND_<name>``, or the old ``LA_<name>`` when only that is set."""
    value = os.getenv("CITEFIND_" + name)
    if value is None or value == "":
        value = os.getenv("LA_" + name)
    return value


def default_home() -> Path:
    """Directory for per-user data when no config file says otherwise.

    Existing users keep their index: when ``~/.citefind`` does not exist yet
    but ``~/.local-agent`` does, the old folder is used."""
    explicit = os.getenv("CITEFIND_HOME") or os.getenv("LOCAL_AGENT_HOME")
    if explicit:
        return Path(explicit).expanduser()
    new, old = NEW_HOME.expanduser(), OLD_HOME.expanduser()
    if not new.exists() and old.is_dir():
        return old
    return new


def _find_config_path() -> Optional[Path]:
    candidates = [
        os.getenv("CITEFIND_CONFIG") or os.getenv("LOCAL_AGENT_CONFIG"),
        Path.cwd() / "config.yaml",
        default_home() / "config.yaml",
        Path(__file__).resolve().parent.parent / "config.yaml",
    ]
    for p in candidates:
        if p and Path(p).expanduser().is_file():
            return Path(p).expanduser().resolve()
    return None


def load_config(config_path: Optional[str] = None) -> Dict[str, Any]:
    """Load configuration from defaults, an optional YAML file and env vars."""
    config = copy.deepcopy(DEFAULT)

    path = Path(config_path).expanduser().resolve() if config_path else _find_config_path()
    base_dir: Optional[Path] = None
    if path is not None:
        if not path.is_file():
            raise FileNotFoundError(f"Config file not found: {path}")
        with open(path, "r", encoding="utf-8") as f:
            file_config = yaml.safe_load(f) or {}
        if not isinstance(file_config, dict):
            raise ValueError(f"Config file {path} must contain a YAML mapping")
        config = _deep_merge(config, file_config)
        base_dir = path.parent
        config["_config_file"] = str(path)
        # True when the user picked index.paths themselves. The built-in
        # default (~/Documents) is only a suggestion for `citefind index`; the
        # folder watcher doesn't start indexing it unasked.
        index_section = file_config.get("index")
        config["_index_paths_chosen"] = isinstance(index_section, dict) and "paths" in index_section
    else:
        config["_config_file"] = None
        config["_index_paths_chosen"] = False

    config = _apply_env_overrides(config)
    return _resolve_paths(config, base_dir)


def _deep_merge(base: Dict, override: Dict) -> Dict:
    result = copy.deepcopy(base)
    for key, value in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def _env_bool(value: str) -> bool:
    return value.strip().lower() in ("1", "true", "yes", "on")


# (CITEFIND_<name> or LA_<name>, section, key, parser)
_ENV_OVERRIDES = [
    ("API_KEY", "memory", "api_key", str),
    ("MEMORY_ALLOW_NOTES", "memory", "allow_notes", _env_bool),
    ("INDEX_MAX_TOKENS", "index", "max_tokens", int),
    ("INDEX_OCR_ENABLED", "index", "ocr_enabled", _env_bool),
    ("INDEX_OCR_BACKEND", "index", "ocr_backend", lambda v: v.strip().lower()),
    ("INDEX_OCR_LANGUAGES", "index", "ocr_languages", lambda v: v.strip()),
    ("INDEX_OCR_PATHS", "index", "ocr_paths", lambda v: [p.strip() for p in v.split(",") if p.strip()]),
    ("SEARCH_TIMEOUT", "search", "timeout_sec", float),
    ("SEARCH_BM25_WEIGHT", "search", "bm25_weight", float),
    ("SEARCH_COSINE_WEIGHT", "search", "cosine_weight", float),
    ("QDRANT_MODE", "qdrant", "mode", lambda v: v.strip().lower()),
    ("QDRANT_URL", "qdrant", "url", str),
    ("QDRANT_COLLECTION", "qdrant", "collection", str),
    ("EMBEDDING_MODEL", "embedding", "model", str),
    ("EMBEDDING_DEVICE", "embedding", "device", lambda v: v.strip().lower()),
    ("EMBEDDING_QUANTIZE", "embedding", "quantize", _env_bool),
    ("STORE_PATH", "paths", "store", str),
    ("WATCH_ENABLED", "watch", "enabled", _env_bool),
    ("ZOTERO_DIR", "zotero", "data_dir", str),
]


def _apply_env_overrides(config: Dict) -> Dict:
    for name, section, key, parse in _ENV_OVERRIDES:
        raw = env(name)
        if raw is None or raw == "":
            continue
        try:
            config[section][key] = parse(raw)
        except ValueError:
            logger.warning("Ignoring invalid value for CITEFIND_%s: %r", name, raw)
    if env("STORE_PATH"):
        # An explicit store path moves every derived path with it.
        for key in ("catalog", "frontier", "benchmarks", "cache", "memory", "facts"):
            config["paths"][key] = None
        config["qdrant"]["path"] = None
    return config


def _resolve(p: str, base_dir: Optional[Path]) -> Path:
    path = Path(p).expanduser()
    if not path.is_absolute():
        path = (base_dir or Path.cwd()) / path
    return path.resolve()


def _resolve_paths(config: Dict, base_dir: Optional[Path]) -> Dict:
    paths = config["paths"]
    if paths.get("store"):
        store = _resolve(paths["store"], base_dir)
    elif base_dir is not None:
        store = (base_dir / "store").resolve()
    else:
        store = (default_home() / "store").resolve()
    paths["store"] = str(store)

    defaults = {
        "catalog": store / "catalog.db",
        "frontier": store / "frontier.json",
        "benchmarks": store / "runs",
        "cache": store / "cache",
        "memory": store / "memory.db",
        "facts": store / "facts.db",
    }
    for key, default in defaults.items():
        value = paths.get(key)
        paths[key] = str(_resolve(value, base_dir) if value else default)

    q = config["qdrant"]
    q["path"] = str(_resolve(q["path"], base_dir) if q.get("path") else store / "qdrant")
    return config


def get_config(config_path: Optional[str] = None) -> Dict[str, Any]:
    """Get the current configuration."""
    return load_config(config_path)


# Words in English text come out as about 1.3 word pieces on average, so a
# chunk of this share of the model's limit fits inside it with room to spare.
WORDS_PER_MODEL_TOKEN = 0.7
_warned_chunk_cap = False


# How files are split into passages. It is part of every file ID, so a change
# here re-indexes each file once. v3 (2.2.0): long passages with no sentence
# punctuation keep true word offsets, which the fact engine relies on.
CHUNK_FORMAT = "chunks-v3"


def chunk_salt(config: Dict, path: str) -> str:
    """The part of a file's ID that says how it was indexed: chunk format,
    sizes, PDF page settings and, when it isn't the default, the embedding
    model, so changing the model re-embeds every file on the next index run."""
    idx = config.get("index", {})
    words, overlap = chunk_sizes(config)
    salt = (f"{CHUNK_FORMAT}:{words}:{overlap}:"
            f"{int(bool(idx.get('sentence_chunking', True)))}:{idx.get('max_pdf_pages', 500)}")
    model = embedding_model_name(config)
    if model != DEFAULT_EMBEDDING_MODEL:
        salt += f":model={model}"
    return salt + (":pages1" if str(path).lower().endswith(".pdf") else "")


DEFAULT_EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
# Short names for embedding.model.
MODEL_ALIASES = {
    "english": DEFAULT_EMBEDDING_MODEL,
    # About 100 languages, Bengali and Hindi among them, and English queries
    # find passages in other languages. 384 numbers per vector like the
    # default, so qdrant.dim stays the same; about 5 times larger and about
    # twice as slow to index (12 layers instead of 6).
    "multilingual": "intfloat/multilingual-e5-small",
}


def resolve_model_name(name: Optional[str]) -> str:
    """A model's full name: short names resolved, sentence-transformers/ added."""
    name = str(name or DEFAULT_EMBEDDING_MODEL).strip()
    name = MODEL_ALIASES.get(name.lower(), name)
    return name if "/" in name else f"sentence-transformers/{name}"


def embedding_model_name(config: Dict) -> str:
    """The configured embedding model's full name."""
    return resolve_model_name((config.get("embedding", {}) or {}).get("model"))


def embedding_prefixes(config: Dict) -> Tuple[str, str]:
    """Text put before a query and before a passage when they are embedded.

    E5 models were trained with "query: " and "passage: " in front and give
    worse results without them. embedding.query_prefix and
    embedding.passage_prefix set them for any other model.
    """
    emb = config.get("embedding", {}) or {}
    is_e5 = re.search(r"(^|[-_])e5([-_]|$)", embedding_model_name(config).lower().split("/")[-1])
    auto = ("query: ", "passage: ") if is_e5 else ("", "")
    q, p = emb.get("query_prefix"), emb.get("passage_prefix")
    return (auto[0] if q is None else str(q)), (auto[1] if p is None else str(p))


def chunk_sizes(config: Dict) -> Tuple[int, int]:
    """Return (words per chunk, overlap words), capped to what the embedding
    model reads. Longer chunks would be cut off by the model unseen."""
    global _warned_chunk_cap
    idx = config.get("index", {})
    words = int(idx.get("max_tokens", 180))
    overlap = int(idx.get("overlap", 30))
    seq = int(config.get("embedding", {}).get("max_seq_tokens", 256) or 256)
    cap = max(10, int(seq * WORDS_PER_MODEL_TOKEN))
    if words > cap:
        # Small overshoots (like the default 180 against a 179 cap) are trimmed
        # quietly; only a size well past the model's reach is worth a warning.
        if not _warned_chunk_cap and words > cap * 1.1:
            logger.warning(
                f"index.max_tokens is {words} words, but the embedding model reads only "
                f"about {cap} words ({seq} word pieces). Using {cap} words per chunk so "
                f"no text is cut off. Raise embedding.max_seq_tokens for a model that reads more."
            )
            _warned_chunk_cap = True
        words = cap
    overlap = max(0, min(overlap, words // 2))
    return words, overlap


def validate_config(config: Dict) -> bool:
    """Validate configuration values. Logs the problem and returns False if invalid."""
    try:
        from .validation import validate_chunk_params

        s = config["search"]
        if not (0 <= s["bm25_weight"] <= 1 and 0 <= s["cosine_weight"] <= 1):
            logger.error("Search weights must be between 0 and 1")
            return False
        if s["timeout_sec"] <= 0:
            logger.error("Search timeout must be positive")
            return False
        if config["index"]["embed_batch"] <= 0 or config["index"]["upsert_batch"] <= 0:
            logger.error("Batch sizes must be positive")
            return False
        if config["qdrant"].get("mode") not in ("auto", "server", "embedded"):
            logger.error("qdrant.mode must be one of: auto, server, embedded")
            return False
        valid, err = validate_chunk_params(config["index"]["max_tokens"], config["index"]["overlap"])
        if not valid:
            logger.error(f"Invalid chunk params: {err}")
            return False
        return True
    except KeyError as e:
        logger.error(f"Missing required config key: {e}")
        return False
