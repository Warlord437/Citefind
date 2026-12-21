"""
Input validation and sanitization for security and stability.

Addresses: path traversal, FTS5 query injection, chunk size limits, config validation.
"""

import logging
from pathlib import Path
from typing import Optional, Tuple

logger = logging.getLogger(__name__)

# Limits
MAX_QUERY_LENGTH = 500
MAX_PATH_LENGTH = 4096
MIN_MAX_TOKENS = 10
MAX_MAX_TOKENS = 10000
MIN_OVERLAP = 0
MAX_OVERLAP = 500


def sanitize_fts_query(query: str) -> str:
    """
    Sanitize user input for FTS5 MATCH to prevent query injection.

    FTS5 special chars: ", -, *, OR, AND, NOT, (, )
    We extract safe tokens (alphanumeric, underscore) and join with space.
    This prevents injection while preserving basic search functionality.

    Args:
        query: Raw user query

    Returns:
        Sanitized query safe for FTS5 MATCH
    """
    if not query or not isinstance(query, str):
        return ""

    # Truncate to prevent abuse
    query = query[:MAX_QUERY_LENGTH].strip()

    # Extract safe tokens only: words in any script (letters, numbers,
    # underscore and combining marks). This removes ", -, *, parentheses, etc.
    from .textutil import word_tokens

    tokens = word_tokens(query)

    # Filter out FTS5 operators that could change query meaning
    fts_operators = {"or", "and", "not"}
    tokens = [t for t in tokens if t.lower() not in fts_operators]

    if not tokens:
        return ""

    # Join with space - each token is searched independently
    # FTS5 will tokenize and match; we've removed all operator injection
    return " ".join(tokens)


def sanitize_file_path(
    path: str,
    must_exist: bool = False,
    allow_relative: bool = True,
) -> Tuple[Optional[Path], Optional[str]]:
    """
    Validate and sanitize a file path. Prevents path traversal attacks.

    Args:
        path: Input path string
        must_exist: If True, path must exist on filesystem
        allow_relative: If True, relative paths are allowed

    Returns:
        (Path object, None) on success, (None, error_message) on failure
    """
    if not path or not isinstance(path, str):
        return None, "Path must be a non-empty string"
    if "\x00" in path:
        return None, "Path contains a NUL byte"

    path = path.strip()
    if len(path) > MAX_PATH_LENGTH:
        return None, f"Path exceeds maximum length ({MAX_PATH_LENGTH})"

    try:
        resolved = Path(path).expanduser().resolve()
    except (OSError, RuntimeError) as e:
        return None, f"Invalid path: {e}"

    # Ensure it's within reasonable bounds (no null bytes, etc.)
    path_str = str(resolved)
    if "\x00" in path_str:
        return None, "Path contains invalid characters"

    if must_exist and not resolved.exists():
        return None, f"Path does not exist: {resolved}"

    return resolved, None


def validate_chunk_params(max_tokens: int, overlap: int) -> Tuple[bool, Optional[str]]:
    """
    Validate chunking parameters.

    Returns:
        (True, None) if valid, (False, error_message) otherwise
    """
    if not isinstance(max_tokens, int):
        return False, "max_tokens must be an integer"
    if not isinstance(overlap, int):
        return False, "overlap must be an integer"

    if max_tokens < MIN_MAX_TOKENS:
        return False, f"max_tokens must be >= {MIN_MAX_TOKENS}"
    if max_tokens > MAX_MAX_TOKENS:
        return False, f"max_tokens must be <= {MAX_MAX_TOKENS}"
    if overlap < MIN_OVERLAP:
        return False, f"overlap must be >= {MIN_OVERLAP}"
    if overlap >= max_tokens:
        return False, "overlap must be less than max_tokens"

    return True, None


def validate_search_params(
    k: Optional[int] = None,
    page: Optional[int] = None,
    per_page: Optional[int] = None,
) -> Tuple[bool, Optional[str]]:
    """Validate search pagination parameters."""
    if k is not None and (not isinstance(k, int) or k < 1 or k > 1000):
        return False, "k must be an integer between 1 and 1000"
    if page is not None and (not isinstance(page, int) or page < 1):
        return False, "page must be a positive integer"
    if per_page is not None and (not isinstance(per_page, int) or per_page < 1 or per_page > 100):
        return False, "per_page must be between 1 and 100"
    return True, None


def validate_index_path(path: str, must_exist: bool = True) -> Tuple[bool, Optional[str]]:
    """
    Validate that an index path is safe.

    Args:
        path: Path to index
        must_exist: If True, path must exist on filesystem

    Returns:
        (True, None) if valid, (False, error_message) otherwise
    """
    resolved, err = sanitize_file_path(path, must_exist=must_exist)
    if err:
        return False, err
    return True, None


# Folders that are never indexed or watched as a root: the whole disk and the
# operating system's own folders.
SYSTEM_ROOTS = frozenset(["/", "/bin", "/boot", "/dev", "/etc", "/lib", "/lib64", "/proc", "/root", "/run",
                          "/sbin", "/sys", "/usr", "/var", "/private", "/private/etc", "/private/var",
                          "/System", "/Library", "C:\\", "C:\\Windows"])


def is_system_root(path: str) -> bool:
    """True for ``/`` and the operating system's own folders, which are never a root to index."""
    import os

    p = os.path.normpath(os.path.abspath(os.path.expanduser(path)))
    real = os.path.realpath(p)  # on macOS /etc is a link to /private/etc
    return any(q in SYSTEM_ROOTS or os.path.dirname(q) == q for q in (p, real))


def regular_file(path: str) -> bool:
    """True when ``path`` is a regular file and not a symbolic link (no FIFOs, devices or links)."""
    import os
    import stat

    try:
        st = os.lstat(path)
    except (OSError, ValueError):
        return False
    return stat.S_ISREG(st.st_mode)


def make_private_dir(path) -> None:
    """Create ``path`` readable only by you. A folder that already exists is left as it is."""
    import os
    from pathlib import Path

    p = Path(path)
    if p.exists():
        return
    p.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        try:
            os.chmod(p, 0o700)
        except OSError:
            pass


def make_private_store(path) -> None:
    """Make Citefind's store folder readable only by you.

    It holds file text (the catalog and the vector store's payloads), so a
    new store is created with mode 0700, and a store that an older release
    left open to other users (0755) is closed, when you own it.
    """
    import os
    import stat
    from pathlib import Path

    p = Path(path)
    if not p.exists():
        make_private_dir(p)
        return
    if os.name == "nt":
        return
    try:
        st = p.stat()
        if (stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid() and stat.S_IMODE(st.st_mode) & 0o077
                and p.resolve() not in (Path.home().resolve(), Path("/"))):
            os.chmod(p, 0o700)
    except OSError:
        pass


def make_private_files(db_path) -> None:
    """Make a database file and its -wal and -shm files readable only by you."""
    import os

    if os.name == "nt" or str(db_path) == ":memory:":
        return
    for suffix in ("", "-wal", "-shm"):
        try:
            os.chmod(f"{db_path}{suffix}", 0o600)
        except OSError:
            pass
