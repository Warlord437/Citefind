"""Exact in-memory vector search for the embedded Qdrant store.

Embedded Qdrant (``QdrantClient(path=...)``) scans every point in Python, so a
query slows down as the index grows: about 80 ms at 50,000 vectors and 170 ms
at 100,000, and Qdrant itself warns above 20,000. Keeping the same vectors in
one numpy matrix answers the same query in a few milliseconds.

The matrix is loaded once in a background thread and then kept in step with
every write that goes through ``QdrantStore``. Until it is ready, searches go
to Qdrant as before, so results never wait on it.
"""

import logging
import threading
from typing import Any, Dict, Iterable, List, Optional, Tuple

import numpy as np

logger = logging.getLogger(__name__)


class MemoryVectors:
    """Cosine search over a numpy matrix that mirrors a Qdrant collection."""

    def __init__(self, dim: int):
        self.dim = dim
        self._lock = threading.RLock()
        self._mat = np.zeros((0, dim), dtype=np.float32)
        self._alive = np.zeros(0, dtype=bool)
        self._ids: List[Any] = []
        self._meta: List[Tuple[Optional[str], str]] = []  # (file_id, path) per row
        self._row: Dict[Any, int] = {}
        self._size = 0
        self._dead = 0
        self.ready = False
        self._building = False
        self._journal: Optional[List[Tuple[str, Any]]] = None

    # ------------------------------------------------------------------ build
    def start_build(self, load_pages) -> None:
        """Load every vector in a background thread.

        ``load_pages`` yields lists of (id, vector, file_id, path). Writes made
        while it runs are journaled and replayed afterwards, so nothing is lost.
        """
        with self._lock:
            if self._building or self.ready:
                return
            self._building = True
            self._journal = []
        threading.Thread(target=self._build, args=(load_pages,), name="memvec-build",
                         daemon=True).start()

    def _build(self, load_pages) -> None:
        ids, vecs, meta = [], [], []
        try:
            for page in load_pages():
                for pid, vec, file_id, path in page:
                    if vec is None:
                        continue
                    ids.append(pid)
                    vecs.append(vec)
                    meta.append((file_id, path))
        except Exception as e:  # the index stays on Qdrant; try again later
            logger.warning(f"In-memory vector index not built: {e}")
            with self._lock:
                self._building = False
                self._journal = None
            return
        mat = np.asarray(vecs, dtype=np.float32).reshape(-1, self.dim) if vecs \
            else np.zeros((0, self.dim), dtype=np.float32)
        mat = _normalize(mat)
        with self._lock:
            self._mat = mat
            self._alive = np.ones(len(ids), dtype=bool)
            self._ids = ids
            self._meta = meta
            self._row = {pid: i for i, pid in enumerate(ids)}
            self._size = len(ids)
            self._dead = 0
            for op, arg in self._journal or []:
                getattr(self, "_apply_" + op)(arg)
            self._journal = None
            self._building = False
            self.ready = True
        logger.info(f"In-memory vector index ready ({self._size - self._dead} vectors)")

    # ----------------------------------------------------------------- writes
    def _record(self, op: str, arg) -> None:
        with self._lock:
            if self._journal is not None:
                self._journal.append((op, arg))
            elif self.ready:
                getattr(self, "_apply_" + op)(arg)

    def upsert(self, points: Iterable[Tuple[Any, List[float], Optional[str], str]]) -> None:
        self._record("upsert", list(points))

    def delete_file_ids(self, file_ids: Iterable[str]) -> None:
        self._record("delete_file_ids", set(file_ids))

    def delete_ids(self, ids: Iterable[Any]) -> None:
        self._record("delete_ids", set(ids))

    def clear(self) -> None:
        self._record("clear", None)

    def _apply_upsert(self, points) -> None:
        if not points:
            return
        new = [p for p in points if p[0] not in self._row]
        need = self._size + len(new)
        if need > len(self._mat):
            cap = max(need, int(len(self._mat) * 1.5) + 1024)
            mat = np.zeros((cap, self.dim), dtype=np.float32)
            mat[:self._size] = self._mat[:self._size]
            alive = np.zeros(cap, dtype=bool)
            alive[:self._size] = self._alive[:self._size]
            self._mat, self._alive = mat, alive
        for pid, vec, file_id, path in points:
            v = _normalize(np.asarray(vec, dtype=np.float32).reshape(1, -1))[0]
            row = self._row.get(pid)
            if row is None:
                row = self._size
                self._size += 1
                self._ids.append(pid)
                self._meta.append((file_id, path))
                self._row[pid] = row
            else:
                if not self._alive[row]:
                    self._dead -= 1
                self._meta[row] = (file_id, path)
            self._mat[row] = v
            self._alive[row] = True

    def _kill(self, row: int) -> None:
        if self._alive[row]:
            self._alive[row] = False
            self._dead += 1
        self._row.pop(self._ids[row], None)

    def _apply_delete_file_ids(self, file_ids) -> None:
        for row in range(self._size):
            if self._alive[row] and self._meta[row][0] in file_ids:
                self._kill(row)
        self._maybe_compact()

    def _apply_delete_ids(self, ids) -> None:
        for pid in ids:
            row = self._row.get(pid)
            if row is not None:
                self._kill(row)
        self._maybe_compact()

    def _apply_clear(self, _arg) -> None:
        self._mat = np.zeros((0, self.dim), dtype=np.float32)
        self._alive = np.zeros(0, dtype=bool)
        self._ids, self._meta, self._row = [], [], {}
        self._size = self._dead = 0

    def _maybe_compact(self) -> None:
        if self._dead < 1024 or self._dead * 4 < self._size:
            return
        keep = np.flatnonzero(self._alive[:self._size])
        self._mat = self._mat[keep].copy()
        self._alive = np.ones(len(keep), dtype=bool)
        self._ids = [self._ids[i] for i in keep]
        self._meta = [self._meta[i] for i in keep]
        self._row = {pid: i for i, pid in enumerate(self._ids)}
        self._size, self._dead = len(keep), 0

    # ----------------------------------------------------------------- search
    def __len__(self) -> int:
        return self._size - self._dead

    def search(self, query: List[float], limit: int) -> Optional[List[Dict[str, Any]]]:
        """Top ``limit`` hits as Qdrant-style dicts, or None if not ready."""
        if not self.ready:
            return None
        q = _normalize(np.asarray(query, dtype=np.float32).reshape(1, -1))[0]
        with self._lock:
            n = self._size
            if n == 0 or limit <= 0:
                return []
            scores = self._mat[:n] @ q
            if self._dead:
                scores = np.where(self._alive[:n], scores, -np.inf)
            alive = n - self._dead
            k = min(limit, alive)
            if k <= 0:
                return []
            top = np.argpartition(-scores, k - 1)[:k] if k < n else np.arange(n)
            top = top[np.argsort(-scores[top])]
            return [{"chunk_id": self._ids[i], "score": float(scores[i]), "payload": {}}
                    for i in top if np.isfinite(scores[i])]


def _normalize(mat: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(mat, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return mat / norms
