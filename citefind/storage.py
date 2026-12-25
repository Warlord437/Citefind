"""
Storage layer: Qdrant client + SQLite catalog/FTS5 integration.
"""

import json
import re
import sqlite3
import hashlib
import logging
import warnings
from pathlib import Path
from typing import List, Dict, Any, Optional, Tuple
from contextlib import contextmanager
import time
import os
import threading

from .types import Chunk
from .config import get_config

logger = logging.getLogger(__name__)

# How many recent searches the metrics page keeps.
SEARCH_HISTORY_KEPT = 5000


class QdrantStore:
    """Qdrant vector store.

    Supports a Qdrant server (``qdrant.mode: server``), local embedded storage
    that needs no Docker (``qdrant.mode: embedded``), or ``auto``, which uses the
    server when it answers and falls back to embedded storage otherwise.
    """

    def __init__(self, config: Dict[str, Any]):
        self.config = config
        self.client = None
        self.backend = None  # "server" | "embedded"
        self.location = None
        self.init_error: Optional[str] = None
        self.collection_name = config["qdrant"]["collection"]
        self.dim = config["qdrant"]["dim"]
        # Embedded Qdrant has no locking of its own, and the web server reads
        # while the watcher writes, so every embedded call takes this lock.
        self._client_lock = threading.RLock()
        self.memvec = None
        self._memvec_tried = 0.0
        self._init_client()

    def _init_client(self):
        try:
            from qdrant_client import QdrantClient
            from qdrant_client.models import VectorParams, Distance, PointStruct
        except ImportError:
            self.init_error = "qdrant-client is not installed (pip install qdrant-client)"
            logger.error(self.init_error)
            return

        self.QdrantClient = QdrantClient
        self.VectorParams = VectorParams
        self.Distance = Distance
        self.PointStruct = PointStruct

        from .validation import make_private_store

        make_private_store(self.config["paths"]["store"])  # before the vector store writes into it
        q = self.config["qdrant"]
        mode = (q.get("mode") or "auto").lower()
        url = q.get("url") or "http://localhost:6333"
        embedded_path = q.get("path") or str(Path(self.config["paths"]["store"]) / "qdrant")

        if mode in ("auto", "server"):
            try:
                with warnings.catch_warnings():
                    # In auto mode a missing server is normal: don't warn that its
                    # version could not be checked.
                    warnings.simplefilter("ignore")
                    client = QdrantClient(url=url, prefer_grpc=q.get("prefer_grpc", False),
                                          timeout=2 if mode == "auto" else 10)
                client.get_collections()
                self.client, self.backend, self.location = client, "server", url
                logger.info(f"Connected to Qdrant server at {url}")
                return
            except Exception as e:
                if mode == "server":
                    self.init_error = (f"Could not reach the Qdrant server at {url} ({e}). "
                                       "Start it with `docker compose up -d qdrant`, or set "
                                       "qdrant.mode to 'embedded' to store vectors locally.")
                    logger.error(self.init_error)
                    return
                logger.info(f"No Qdrant server at {url}; using embedded storage at {embedded_path}")

        try:
            Path(embedded_path).mkdir(parents=True, exist_ok=True)
            self.client = QdrantClient(path=embedded_path)
            self.backend, self.location = "embedded", embedded_path
            if q.get("memory_index", True):
                from .memvec import MemoryVectors
                # Loaded on the first search (or by preload()), so indexing-only
                # commands never pay for it.
                self.memvec = MemoryVectors(self.dim)
        except Exception as e:
            msg = str(e)
            if "already accessed by another instance" in msg or "lock" in msg.lower():
                self.init_error = (f"The embedded vector store at {embedded_path} is in use by another "
                                   "Citefind process (for example the web server or daemon). Stop it "
                                   "first, or run a Qdrant server so several processes can share the index.")
            else:
                self.init_error = f"Could not open embedded Qdrant storage at {embedded_path}: {e}"
            logger.error(self.init_error)

    def _require_client(self):
        if not self.client:
            raise RuntimeError(self.init_error or "Qdrant client not available")

    @contextmanager
    def _guard(self):
        """Hold the client lock in embedded mode (a server handles its own)."""
        if self.backend == "embedded":
            with self._client_lock:
                yield
        else:
            yield

    def preload(self) -> None:
        """Start loading the in-memory vector copy now (the web server does this)."""
        self._start_memvec()

    def _start_memvec(self) -> None:
        """Load the in-memory copy of the vectors in the background."""
        if self.memvec is None or self.memvec.ready:
            return
        now = time.time()
        if now - self._memvec_tried < 30:
            return
        self._memvec_tried = now

        def pages():
            offset = None
            while True:
                with self._guard():
                    if not self.client or not self.client.collection_exists(self.collection_name):
                        return
                    records, offset = self.client.scroll(
                        collection_name=self.collection_name, limit=2000, offset=offset,
                        with_payload=["file_id", "path"], with_vectors=True)
                yield [(r.id, r.vector, (r.payload or {}).get("file_id"),
                        (r.payload or {}).get("path", "")) for r in records]
                if offset is None or not records:
                    return

        self.memvec.start_build(pages)

    def ensure_collection(self):
        """Ensure the collection exists with the configured vector size."""
        self._require_client()
        if self.client.collection_exists(self.collection_name):
            info = self.client.get_collection(self.collection_name)
            vectors = info.config.params.vectors
            size = getattr(vectors, "size", None)
            if size is not None and size != self.dim:
                raise RuntimeError(
                    f"Qdrant collection '{self.collection_name}' stores {size}-dimensional vectors but "
                    f"qdrant.dim is {self.dim}. Use a different collection name or run `citefind reset-db`."
                )
            logger.debug(f"Using existing Qdrant collection: {self.collection_name}")
            self._tune_embedded_storage()
            return
        kwargs = {}
        if self.backend == "server":
            kwargs = {"hnsw_config": self.config["qdrant"].get("hnsw_config"),
                      "optimizers_config": self.config["qdrant"].get("optimizers_config")}
        self.client.create_collection(
            collection_name=self.collection_name,
            vectors_config=self.VectorParams(size=self.dim, distance=self.Distance.COSINE),
            **{k: v for k, v in kwargs.items() if v},
        )
        logger.info(f"Created Qdrant collection: {self.collection_name}")
        self._tune_embedded_storage()

    def _tune_embedded_storage(self) -> None:
        """Let embedded Qdrant save points without waiting for the disk after each one.

        Embedded Qdrant commits its SQLite file once per point, and by default
        each commit waits for the disk, which was about half of indexing time.
        In WAL mode with synchronous=NORMAL a commit is still atomic and the
        file can't be corrupted; a power cut can lose only the last commits,
        which the next index run writes again. About 6x faster writes. Servers
        are left alone, and any error leaves the defaults in place.
        """
        if self.backend != "embedded":
            return
        try:
            storage = self.client._client.collections[self.collection_name].storage.storage
            with self._guard():
                storage.execute("PRAGMA journal_mode=WAL")
                storage.execute("PRAGMA synchronous=NORMAL")
        except Exception as e:  # another qdrant-client layout: keep its defaults
            logger.debug(f"Could not tune embedded Qdrant storage: {e}")

    def delete_points_by_file_ids(self, file_ids: List[str]) -> None:
        """Delete every vector that belongs to the given file ids."""
        if not self.client or not file_ids:
            return
        from qdrant_client.models import Filter, FieldCondition, MatchAny, FilterSelector
        ids = list(file_ids)
        for i in range(0, len(ids), 500):
            with self._guard():
                self.client.delete(
                    collection_name=self.collection_name,
                    points_selector=FilterSelector(filter=Filter(must=[
                        FieldCondition(key="file_id", match=MatchAny(any=ids[i:i + 500]))
                    ])),
                )
        if self.memvec is not None:
            self.memvec.delete_file_ids(ids)

    def count(self) -> int:
        if not self.client:
            return 0
        try:
            with self._guard():
                return self.client.count(self.collection_name, exact=True).count
        except Exception:
            return 0

    def close(self):
        self.memvec = None
        if self.client is not None:
            try:
                self.client.close()
            except Exception:
                pass
            self.client = None

    def get_vectors(self, ids: List[str]) -> Dict[str, List[float]]:
        """Stored vectors for these point ids (missing ids are left out)."""
        out: Dict[str, List[float]] = {}
        if not self.client or not ids:
            return out
        ids = list(dict.fromkeys(ids))
        try:
            for i in range(0, len(ids), 256):
                with self._guard():
                    records = self.client.retrieve(
                        collection_name=self.collection_name, ids=ids[i:i + 256],
                        with_vectors=True, with_payload=False)
                for r in records:
                    if r.vector is not None:
                        out[str(r.id)] = list(r.vector)
        except Exception as e:
            logger.debug(f"Could not read stored vectors: {e}")
        return out

    def upsert_vectors(self, points: List[Dict[str, Any]]) -> bool:
        """Upsert vectors to Qdrant in batches."""
        self._require_client()
        
        if not points:
            return True
        
        try:
            # Convert to Qdrant points
            qdrant_points = []
            for point in points:
                qdrant_points.append(self.PointStruct(
                    id=point["id"],
                    vector=point["vector"],
                    payload=point["payload"]
                ))
            
            # Batch upsert
            batch_size = self.config["index"]["upsert_batch"]
            
            for i in range(0, len(qdrant_points), batch_size):
                batch = qdrant_points[i:i + batch_size]
                with self._guard():
                    self.client.upsert(
                        collection_name=self.collection_name,
                        points=batch
                    )
            if self.memvec is not None:
                self.memvec.upsert(
                    (p["id"], p["vector"], (p.get("payload") or {}).get("file_id"),
                     (p.get("payload") or {}).get("path", "")) for p in points)
            
            logger.info(f"Upserted {len(points)} vectors to Qdrant")
            return True
            
        except Exception as e:
            logger.error(f"Failed to upsert vectors: {e}")
            return False
    
    def vector_search(self, embedding: List[float], limit: int, timeout: float = 2.5) -> List[Dict[str, Any]]:
        """Search vectors in Qdrant with timeout. Uses query_points API (qdrant-client 1.7+)."""
        self._require_client()
        
        try:
            start_time = time.time()

            if self.memvec is not None:
                hits = self.memvec.search(embedding, limit)
                if hits is not None:
                    logger.debug(f"In-memory vector search returned {len(hits)} results in "
                                 f"{time.time() - start_time:.3f}s")
                    return hits
                self._start_memvec()

            # Use query_points (replaces deprecated search() in qdrant-client 1.7+)
            with self._guard():
                response = self.client.query_points(
                    collection_name=self.collection_name,
                    query=embedding,
                    limit=limit,
                    with_payload=False,
                    timeout=max(1, int(timeout)) if (timeout and self.backend == "server") else None
                )
            
            # Convert to our format (response.points = list of ScoredPoint)
            hits = []
            for point in (response.points or []):
                hits.append({
                    "chunk_id": point.id,
                    "score": point.score,
                    "payload": point.payload or {}
                })
            
            elapsed = time.time() - start_time
            logger.debug(f"Vector search returned {len(hits)} results in {elapsed:.3f}s")
            
            return hits
            
        except Exception as e:
            logger.error(f"Vector search failed: {e}")
            return []

    def delete_points_by_path_prefix(self, path_prefix: str) -> int:
        """
        Delete points whose payload path starts with prefix (e.g. 'browser:').
        Returns number of points deleted.
        """
        if not self.client or not path_prefix:
            return 0
        try:
            ids = []
            offset = None
            while True:
                with self._guard():
                    result, offset = self.client.scroll(
                        collection_name=self.collection_name,
                        scroll_filter=None,
                        limit=2000,
                        offset=offset,
                        with_payload=["path"],
                        with_vectors=False,
                    )
                for rec in result:
                    path_val = (rec.payload or {}).get("path", "")
                    if isinstance(path_val, str) and path_val.startswith(path_prefix):
                        ids.append(rec.id)
                if offset is None or not result:
                    break
            if ids:
                with self._guard():
                    self.client.delete(
                        collection_name=self.collection_name,
                        points_selector=ids,
                    )
                if self.memvec is not None:
                    self.memvec.delete_ids(ids)
                logger.info(f"Deleted {len(ids)} Qdrant points with path prefix '{path_prefix}'")
            return len(ids)
        except Exception as e:
            logger.warning(f"Qdrant delete by prefix failed: {e}")
            return 0


class Catalog:
    """SQLite catalog for file metadata and FTS5 search.

    SQLite connections can only be used on the thread that created them, and
    the web server answers requests on a thread pool, so each thread gets its
    own connection (``self.conn`` is per-thread).
    """

    def __init__(self, db_path: str):
        from .validation import make_private_dir

        self.db_path = Path(db_path)
        make_private_dir(self.db_path.parent)
        self._local = threading.local()
        self._all_conns: List[sqlite3.Connection] = []
        self._conns_lock = threading.Lock()
        self._closed = False
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        from .validation import make_private_files

        conn = sqlite3.connect(str(self.db_path), timeout=30, check_same_thread=False)
        make_private_files(self.db_path)  # the catalog holds the text of your files
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute("PRAGMA synchronous = NORMAL")
            conn.execute("PRAGMA cache_size = -64000")  # 64MB cache
            conn.execute("PRAGMA temp_store = MEMORY")
        except Exception as e:
            logger.debug("SQLite pragmas (non-fatal): %s", e)
        conn.execute("PRAGMA foreign_keys = ON")
        with self._conns_lock:
            self._all_conns.append(conn)
        return conn

    @property
    def conn(self) -> sqlite3.Connection:
        if self._closed:
            raise RuntimeError("Catalog is closed")
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = self._connect()
            self._local.conn = conn
        return conn

    # 2: chunks_fts rows share their chunk's rowid (fast text lookups).
    # 3: chunks have page_start and page_end (PDF page numbers).
    # 4: doc_meta holds title and authors read from PDF details.
    SCHEMA_VERSION = 5
    _FTS_VIEWS = ("db_stats", "orphaned_fts", "missing_fts")

    def _init_db(self):
        """Ensure the schema exists and is current."""
        cursor = self.conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='files'")
        if not cursor.fetchone():
            logger.info("Database schema not found. Creating schema...")
            self._create_schema()
            self.conn.execute(f"PRAGMA user_version = {self.SCHEMA_VERSION}")
            return
        version = self.conn.execute("PRAGMA user_version").fetchone()[0]
        if version < 2:
            self._migrate_fts_rowids()
        if version < 3:
            self._add_page_columns()
        if version < 4:
            self._add_doc_meta()
        if version < 5:
            self._add_vector_keys()

    def _add_vector_keys(self):
        """Add chunks.vector_key. Old chunks have none, so their vectors are
        reused only after their file is indexed again."""
        cols = {r["name"] for r in self.conn.execute("PRAGMA table_info(chunks)")}
        with self.transaction():
            if "vector_key" not in cols:
                self.conn.execute("ALTER TABLE chunks ADD COLUMN vector_key TEXT")
            self.conn.execute("CREATE INDEX IF NOT EXISTS idx_chunks_vector_key ON chunks (vector_key)")
        self.conn.execute(f"PRAGMA user_version = {self.SCHEMA_VERSION}")

    def _add_doc_meta(self):
        """Add the doc_meta table. PDFs fill it as they are next indexed."""
        schema = (Path(__file__).parent / "schemas.sql").read_text(encoding="utf-8")
        sql = re.search(r"CREATE TABLE IF NOT EXISTS doc_meta.*?\);", schema, re.S).group(0)
        with self.transaction():
            self.conn.execute(sql)
        self.conn.execute(f"PRAGMA user_version = {self.SCHEMA_VERSION}")

    def _add_page_columns(self):
        """Add page numbers to chunks. Old chunks keep no page until re-indexed."""
        cols = {r["name"] for r in self.conn.execute("PRAGMA table_info(chunks)")}
        with self.transaction():
            for name, kind in (("page_start", "INTEGER"), ("page_end", "INTEGER"), ("page_breaks", "TEXT")):
                if name not in cols:
                    self.conn.execute(f"ALTER TABLE chunks ADD COLUMN {name} {kind}")
        self.conn.execute(f"PRAGMA user_version = {self.SCHEMA_VERSION}")

    def _migrate_fts_rowids(self):
        """Give every FTS row its chunk's rowid, once, for indexes made before 1.3.

        Before this, finding a chunk's text meant reading every row of text,
        which made searches and file updates slow on large indexes.
        """
        started = time.time()
        logger.warning("Updating the search index to a faster format. This runs once and "
                       "can take a minute on a large index.")
        conn = self.conn
        with self.transaction():
            for name in ("chunks_fts_update_chunk", "chunks_fts_update_file",
                         "chunks_fts_delete", "chunks_fts_delete_file"):
                conn.execute(f"DROP TRIGGER IF EXISTS {name}")
            for name in self._FTS_VIEWS:
                conn.execute(f"DROP VIEW IF EXISTS {name}")
            conn.execute("DROP TABLE IF EXISTS chunks_fts_new")
            conn.execute("""CREATE VIRTUAL TABLE chunks_fts_new USING fts5(
                chunk_id, text, path, tokenize = 'porter')""")
            # CROSS JOIN keeps the FTS table as the outer loop (one pass over the
            # text). Later rows replace earlier ones, so the newest text wins if
            # a chunk was ever stored twice. Rows with no chunk are dropped.
            conn.execute("""
                INSERT OR REPLACE INTO chunks_fts_new (rowid, chunk_id, text, path)
                SELECT c.rowid, t.chunk_id, t.text, t.path
                FROM chunks_fts t CROSS JOIN chunks c ON c.chunk_id = t.chunk_id
                ORDER BY t.rowid
            """)
            conn.execute("DROP TABLE chunks_fts")
            conn.execute("ALTER TABLE chunks_fts_new RENAME TO chunks_fts")
        schema = (Path(__file__).parent / "schemas.sql").read_text(encoding="utf-8")
        statements = re.findall(r"CREATE TRIGGER IF NOT EXISTS chunks_fts.*?END;", schema, re.S)
        statements += re.findall(r"CREATE VIEW IF NOT EXISTS (?:%s) AS.*?;" % "|".join(self._FTS_VIEWS),
                                 schema, re.S)
        with self.transaction():
            for sql in statements:
                conn.execute(sql)
        conn.execute(f"PRAGMA user_version = {self.SCHEMA_VERSION}")
        logger.warning(f"Search index updated in {time.time() - started:.1f}s.")
    
    def _create_schema(self):
        """Create database schema from schemas.sql file."""
        try:
            # Get the path to schemas.sql relative to this file
            schema_path = Path(__file__).parent / "schemas.sql"
            
            if not schema_path.exists():
                logger.error(f"Schema file not found at {schema_path}")
                raise FileNotFoundError(f"Schema file not found: {schema_path}")
            
            # Read and execute schema
            with open(schema_path, 'r', encoding='utf-8') as f:
                schema_sql = f.read()
            
            # Execute the schema (executescript handles multiple statements)
            self.conn.executescript(schema_sql)
            self.conn.commit()
            
            logger.info("Database schema created successfully")
            
        except Exception as e:
            logger.error(f"Failed to create database schema: {e}")
            raise RuntimeError(f"Failed to initialize database schema: {e}") from e
    
    @contextmanager
    def transaction(self):
        """
        Context manager for database transactions with automatic rollback on errors.
        
        Usage:
            with catalog.transaction():
                catalog.conn.execute("INSERT ...")
                # Auto-commits on success, auto-rollback on error
        """
        try:
            yield self.conn
            self.conn.commit()
            logger.debug("Transaction committed successfully")
        except Exception as e:
            self.conn.rollback()
            logger.error(f"Transaction rolled back due to error: {e}")
            raise
    
    def upsert_file(self, path: str, size: int, mtime: int, sha256: str, 
                    in_transaction: bool = False, file_id: str = None,
                    indexed_at: Optional[float] = None) -> str:
        """
        Upsert file metadata and return file_id.
        
        Args:
            path: File path
            size: File size in bytes
            mtime: Modification time
            sha256: File hash
            in_transaction: If True, don't commit (caller handles transaction)
            file_id: Optional explicit file_id (e.g. for browser entries)
            indexed_at: When the file was looked at (defaults to now). The
                indexer passes the time just before it read the file, so a
                change after that is seen on the next run.
        
        Returns:
            file_id string
        """
        file_id = file_id or self._generate_file_id(path, mtime, size)
        indexed_at = time.time() if indexed_at is None else float(indexed_at)

        try:
            if in_transaction:
                # Part of larger transaction, don't commit here
                self.conn.execute("""
                    INSERT OR REPLACE INTO files (file_id, path, size, mtime, sha256, indexed_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                """, (file_id, path, size, mtime, sha256, indexed_at))
            else:
                # Standalone operation, use transaction
                with self.transaction():
                    self.conn.execute("""
                        INSERT OR REPLACE INTO files (file_id, path, size, mtime, sha256, indexed_at)
                        VALUES (?, ?, ?, ?, ?, ?)
                    """, (file_id, path, size, mtime, sha256, indexed_at))
            
            return file_id
            
        except Exception as e:
            logger.error(f"Failed to upsert file {path}: {e}")
            raise
    
    def delete_file(self, file_id: str) -> bool:
        """Delete file and cascade to chunks."""
        try:
            with self.transaction():
                self.conn.execute("DELETE FROM doc_meta WHERE path IN "
                                  "(SELECT path FROM files WHERE file_id = ?)", (file_id,))
                cursor = self.conn.execute("DELETE FROM files WHERE file_id = ?", (file_id,))
                # Auto-commits on success, auto-rollback on error
            
            deleted = cursor.rowcount > 0
            if deleted:
                logger.info(f"Deleted file {file_id}")
            
            return deleted
            
        except Exception as e:
            logger.error(f"Failed to delete file {file_id}: {e}")
            return False
    
    def insert_chunks(self, file_id: str, chunks: List[Chunk], 
                     in_transaction: bool = False) -> bool:
        """
        Insert chunk metadata into catalog.
        
        Args:
            file_id: File ID
            chunks: List of Chunk objects
            in_transaction: If True, don't commit (caller handles transaction)
        
        Returns:
            True if successful
        """
        try:
            if in_transaction:
                # Part of larger transaction, don't commit here
                # Delete existing chunks for this file
                self.conn.execute("DELETE FROM chunks WHERE file_id = ?", (file_id,))
                
                # Insert new chunks
                chunk_data = []
                for chunk in chunks:
                    chunk_data.append((
                        chunk.chunk_id,
                        file_id,
                        chunk.idx,
                        chunk.token_start,
                        chunk.token_end,
                        chunk.page_start,
                        chunk.page_end,
                        json.dumps(chunk.page_breaks) if chunk.page_breaks else None,
                        chunk.vector_key,
                    ))
                
                self.conn.executemany("""
                    INSERT INTO chunks (chunk_id, file_id, idx, token_start, token_end, page_start, page_end, page_breaks, vector_key, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, strftime('%s', 'now'))
                """, chunk_data)
            else:
                # Standalone operation, use transaction
                with self.transaction():
                    # Delete existing chunks for this file
                    self.conn.execute("DELETE FROM chunks WHERE file_id = ?", (file_id,))
                    
                    # Insert new chunks
                    chunk_data = []
                    for chunk in chunks:
                        chunk_data.append((
                            chunk.chunk_id,
                            file_id,
                            chunk.idx,
                            chunk.token_start,
                            chunk.token_end,
                            chunk.page_start,
                            chunk.page_end,
                            json.dumps(chunk.page_breaks) if chunk.page_breaks else None,
                            chunk.vector_key,
                        ))
                    
                    self.conn.executemany("""
                        INSERT INTO chunks (chunk_id, file_id, idx, token_start, token_end, page_start, page_end, page_breaks, vector_key, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, strftime('%s', 'now'))
                    """, chunk_data)
            
            return True
            
        except Exception as e:
            logger.error(f"Failed to insert chunks for file {file_id}: {e}")
            return False
    
    # The text row takes its chunk's rowid; see SCHEMA_VERSION.
    _FTS_INSERT = """
        INSERT OR REPLACE INTO chunks_fts (rowid, chunk_id, text, path)
        VALUES ((SELECT rowid FROM chunks WHERE chunk_id = ?), ?, ?, ?)
    """

    def fts_insert(self, chunk_id: str, text: str, path: str, 
                   in_transaction: bool = False) -> bool:
        """
        Insert text into FTS5 index.
        
        Args:
            chunk_id: Chunk ID
            text: Chunk text
            path: File path
            in_transaction: If True, don't commit (caller handles transaction)
        
        Returns:
            True if successful
        """
        try:
            if in_transaction:
                # Part of larger transaction, don't commit here
                self.conn.execute(self._FTS_INSERT, (chunk_id, chunk_id, text, path))
            else:
                # Standalone operation, use transaction
                with self.transaction():
                    self.conn.execute(self._FTS_INSERT, (chunk_id, chunk_id, text, path))
            
            return True
            
        except Exception as e:
            logger.error(f"Failed to insert FTS entry for chunk {chunk_id}: {e}")
            return False
    
    def fts_search(self, query: str, k: int = 200, any_term: bool = False) -> List[Tuple[str, float]]:
        """Search FTS5 index and return (chunk_id, bm25_score) tuples.

        By default a chunk must hold every word; with ``any_term`` one is enough.
        """
        try:
            # Sanitize query (defense-in-depth if called directly)
            from .validation import sanitize_fts_query
            query = sanitize_fts_query(query)
            if not query:
                return []
            if any_term:
                query = " OR ".join(query.split())
            k = max(1, min(int(k) if isinstance(k, (int, float)) else 200, 1000))

            # Use FTS5 match syntax with BM25 ranking
            cursor = self.conn.execute("""
                SELECT chunk_id, bm25(chunks_fts) as score
                FROM chunks_fts
                WHERE chunks_fts MATCH ?
                ORDER BY bm25(chunks_fts)
                LIMIT ?
            """, (query, k))
            
            results = []
            for row in cursor:
                # BM25 scores are typically negative, convert to positive
                score = abs(float(row["score"]))
                results.append((row["chunk_id"], score))
            
            logger.debug(f"FTS search returned {len(results)} results for query: {query}")
            return results
            
        except Exception as e:
            logger.error(f"FTS search failed for query '{query}': {e}")
            return []
    
    def get_sample_texts_for_paths(self, paths: List[str], max_chars: int = 600) -> str:
        """Get combined sample text from chunks_fts for given paths (for AI categorization)."""
        if not paths:
            return ""
        try:
            limited_paths = paths[:20]
            placeholders = ",".join("?" * len(limited_paths))
            cursor = self.conn.execute(f"""
                SELECT t.text FROM files f
                JOIN chunks c ON c.file_id = f.file_id
                JOIN chunks_fts t ON t.rowid = c.rowid
                WHERE f.path IN ({placeholders})
                LIMIT 5
            """, limited_paths)
            texts = []
            total = 0
            for row in cursor:
                t = (row["text"] or "").strip()
                if t and total < max_chars:
                    snippet = t[:max_chars - total] if len(t) + total > max_chars else t
                    texts.append(snippet)
                    total += len(snippet)
            return "\n---\n".join(texts) if texts else ""
        except Exception as e:
            logger.debug(f"get_sample_texts_for_paths failed: {e}")
            return ""

    def get_chunk_text(self, chunk_id: str) -> Optional[str]:
        """Get chunk text from FTS5 index."""
        try:
            cursor = self.conn.execute("""
                SELECT t.text FROM chunks c JOIN chunks_fts t ON t.rowid = c.rowid
                WHERE c.chunk_id = ?
            """, (chunk_id,))
            
            row = cursor.fetchone()
            return row["text"] if row else None
            
        except Exception as e:
            logger.error(f"Failed to get chunk text for {chunk_id}: {e}")
            return None
    
    def get_file_path(self, file_id: str) -> Optional[str]:
        """Get file path by file_id."""
        try:
            cursor = self.conn.execute("""
                SELECT path FROM files WHERE file_id = ?
            """, (file_id,))
            
            row = cursor.fetchone()
            return row["path"] if row else None
            
        except Exception as e:
            logger.error(f"Failed to get file path for {file_id}: {e}")
            return None
    
    def chunk_meta(self, chunk_id: str) -> Optional[Dict[str, Any]]:
        """Get chunk metadata."""
        try:
            cursor = self.conn.execute("""
                SELECT c.chunk_id, c.file_id, c.idx, c.token_start, c.token_end, f.path,
                       c.page_start, c.page_end
                FROM chunks c
                JOIN files f ON c.file_id = f.file_id
                WHERE c.chunk_id = ?
            """, (chunk_id,))
            
            row = cursor.fetchone()
            if row:
                return {
                    "chunk_id": row["chunk_id"],
                    "file_id": row["file_id"],
                    "idx": row["idx"],
                    "token_start": row["token_start"],
                    "token_end": row["token_end"],
                    "path": row["path"],
                    "page_start": row["page_start"],
                    "page_end": row["page_end"],
                }
            return None
            
        except Exception as e:
            logger.error(f"Failed to get chunk metadata for {chunk_id}: {e}")
            return None

    def chunks_meta_and_text_batch(self, chunk_ids: List[str]) -> Dict[str, Tuple[Dict[str, Any], str]]:
        """
        Batch fetch chunk metadata and text for many chunk IDs in 2 queries.
        Returns dict: chunk_id -> (meta_dict, text)
        """
        if not chunk_ids:
            return {}
        try:
            seen = set(chunk_ids)
            chunk_ids = list(seen)
            placeholders = ",".join("?" * len(chunk_ids))

            # One query: the text row shares the chunk's rowid, so this is an
            # index lookup per chunk, not a scan of all stored text.
            meta_rows = self.conn.execute(f"""
                SELECT c.chunk_id, c.file_id, c.idx, c.token_start, c.token_end, f.path,
                       c.page_start, c.page_end, c.page_breaks, t.text AS text
                FROM chunks c
                JOIN files f ON c.file_id = f.file_id
                LEFT JOIN chunks_fts t ON t.rowid = c.rowid
                WHERE c.chunk_id IN ({placeholders})
            """, chunk_ids).fetchall()
            text_map = {r["chunk_id"]: (r["text"] or "") for r in meta_rows}
            result = {}
            for row in meta_rows:
                cid = row["chunk_id"]
                meta = {
                    "chunk_id": cid,
                    "file_id": row["file_id"],
                    "idx": row["idx"],
                    "token_start": row["token_start"],
                    "token_end": row["token_end"],
                    "path": row["path"],
                    "page_start": row["page_start"],
                    "page_end": row["page_end"],
                    "page_breaks": json.loads(row["page_breaks"]) if row["page_breaks"] else None,
                }
                result[cid] = (meta, text_map.get(cid, ""))
            return result
        except Exception as e:
            logger.error(f"Batch chunk fetch failed: {e}")
            return {}
    
    def list_files_for_visualization(self, limit: int = 500) -> List[Dict[str, Any]]:
        """
        List files with path and metadata for visualization.
        Returns path, file_id, derived category, file_type, and source (local|browser).
        Uses balanced sampling so both local files and browser links are included.
        """
        try:
            # Balanced sampling: get ~half from local, ~half from browser (if both exist)
            half = max(limit // 2, 50)
            query = """
                SELECT f.file_id, f.path, f.size,
                       (SELECT COUNT(*) FROM chunks c WHERE c.file_id = f.file_id) as chunk_count
                FROM files f
                WHERE f.path {op} LIKE 'browser:%'
                ORDER BY f.indexed_at DESC
                LIMIT ?
            """
            browser_rows = [dict(r) for r in self.conn.execute(query.format(op=""), (half,))]
            # Local files get every slot the browser links don't use.
            local_rows = [dict(r) for r in self.conn.execute(
                query.format(op="NOT"), (max(limit - len(browser_rows), half),))]
            # Interleave: local first, then browser, up to limit
            rows = (local_rows + browser_rows)[:limit]
            result = []
            for row in rows:
                path = row["path"]
                category, file_type = self._derive_category_and_type(path)
                source = "browser" if path.lower().startswith("browser:") else "local"
                result.append({
                    "file_id": row["file_id"],
                    "path": path,
                    "size": row["size"],
                    "chunk_count": row["chunk_count"],
                    "category": category,
                    "file_type": file_type,
                    "source": source,
                })
            return result
        except Exception as e:
            logger.error(f"Failed to list files for visualization: {e}")
            return []

    def _derive_category_and_type(self, path: str) -> Tuple[str, str]:
        """Derive category (folder/source) and file type from path."""
        path_lower = path.lower()
        if path_lower.startswith("browser:"):
            parts = path.split(":", 3)
            source = parts[1] if len(parts) > 1 else "browser"
            return f"browser/{source}", "url"
        ext = Path(path).suffix.lower() if "." in path else ""
        if not ext and ("http" in path_lower or "www." in path_lower):
            return "web", "url"
        # Local file: use parent path as category (e.g. Documents/Projects)
        try:
            p = Path(path).expanduser()
            parts = p.parts
            if len(parts) >= 2:
                # Skip root, use first 2 dirs e.g. Users/name/Documents/Projects -> Documents/Projects
                home_parts = Path.home().parts
                if len(parts) > len(home_parts) and parts[: len(home_parts)] == home_parts:
                    category = "/".join(parts[len(home_parts) : -1]) or "root"
                else:
                    category = "/".join(parts[-2:-1]) if len(parts) > 1 else "root"
            else:
                category = "root"
        except Exception:
            category = "other"
        type_map = {
            ".pdf": "pdf", ".md": "markdown", ".markdown": "markdown",
            ".txt": "text", ".docx": "docx", ".html": "html", ".htm": "html",
            ".rtf": "rtf",
        }
        file_type = type_map.get(ext, ext.lstrip(".") or "file")
        return category, file_type

    def get_file_stats(self) -> Dict[str, int]:
        """Get database statistics."""
        try:
            cursor = self.conn.execute("SELECT * FROM db_stats")
            row = cursor.fetchone()
            
            if row:
                return {
                    "total_files": row["total_files"],
                    "total_chunks": row["total_chunks"],
                    "total_fts_entries": row["total_fts_entries"],
                    "unique_paths": row["unique_paths"],
                    "total_size_bytes": row["total_size_bytes"]
                }
            return {}
            
        except Exception as e:
            logger.error(f"Failed to get file stats: {e}")
            return {}

    def get_recent_indexing(self, limit: int = 10) -> List[Dict[str, Any]]:
        """Get recent indexing operations for metrics."""
        try:
            cursor = self.conn.execute(
                "SELECT operation, files_processed, chunks_created, files_skipped, errors, "
                "duration_seconds, timestamp, datetime(timestamp, 'unixepoch') as timestamp_str "
                "FROM index_stats ORDER BY timestamp DESC LIMIT ?",
                (limit,),
            )
            return [dict(row) for row in cursor.fetchall()]
        except Exception as e:
            logger.debug(f"get_recent_indexing: {e}")
            return []

    def get_recent_searches(self, limit: int = 10) -> List[Dict[str, Any]]:
        """Get recent search operations for metrics."""
        try:
            cursor = self.conn.execute(
                "SELECT query, total_candidates, vector_candidates, lexical_candidates, "
                "final_results, duration_seconds, cache_hit, timestamp, "
                "datetime(timestamp, 'unixepoch') as timestamp_str "
                "FROM search_stats ORDER BY timestamp DESC LIMIT ?",
                (max(0, min(int(limit), 1000)),),
            )
            return [dict(row) for row in cursor.fetchall()]
        except Exception as e:
            logger.debug(f"get_recent_searches: {e}")
            return []

    def get_index_stats_summary(self) -> Dict[str, Any]:
        """Get aggregated indexing metrics."""
        try:
            cursor = self.conn.execute(
                "SELECT COUNT(*) as total_ops, SUM(files_processed) as total_files, "
                "SUM(chunks_created) as total_chunks, SUM(errors) as total_errors, "
                "AVG(duration_seconds) as avg_duration "
                "FROM index_stats"
            )
            row = cursor.fetchone()
            return dict(row) if row else {}
        except Exception as e:
            logger.debug(f"get_index_stats_summary: {e}")
            return {}

    def get_search_stats_summary(self) -> Dict[str, Any]:
        """Get aggregated search metrics."""
        try:
            cursor = self.conn.execute(
                "SELECT COUNT(*) as total_searches, SUM(cache_hit) as cache_hits, "
                "AVG(duration_seconds) as avg_duration, AVG(final_results) as avg_results "
                "FROM search_stats"
            )
            row = cursor.fetchone()
            return dict(row) if row else {}
        except Exception as e:
            logger.debug(f"get_search_stats_summary: {e}")
            return {}

    def insert_index_stats(
        self,
        operation: str = "bfs_slice",
        files_processed: int = 0,
        chunks_created: int = 0,
        files_skipped: int = 0,
        errors: int = 0,
        duration_seconds: float = 0,
    ) -> None:
        """Record an indexing operation for metrics."""
        try:
            self.conn.execute(
                "INSERT INTO index_stats (operation, files_processed, chunks_created, files_skipped, errors, duration_seconds) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (operation, files_processed, chunks_created, files_skipped, errors, duration_seconds),
            )
            self.conn.commit()
        except Exception as e:
            logger.debug(f"insert_index_stats: {e}")

    def insert_search_stats(
        self,
        query: str,
        total_candidates: int = 0,
        vector_candidates: int = 0,
        lexical_candidates: int = 0,
        final_results: int = 0,
        duration_seconds: float = 0,
        cache_hit: bool = False,
    ) -> None:
        """Record a search operation for metrics."""
        try:
            self.conn.execute(
                "INSERT INTO search_stats (query, total_candidates, vector_candidates, lexical_candidates, "
                "final_results, duration_seconds, cache_hit) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (query[:500], total_candidates, vector_candidates, lexical_candidates, final_results, duration_seconds, 1 if cache_hit else 0),
            )
            # Keep only the newest searches; older ones are dropped now and then.
            row = self.conn.execute("SELECT MAX(id) FROM search_stats").fetchone()
            if row and row[0] and row[0] % 100 == 0:
                self.conn.execute("DELETE FROM search_stats WHERE id <= ?", (row[0] - SEARCH_HISTORY_KEPT,))
            self.conn.commit()
        except Exception as e:
            logger.debug(f"insert_search_stats: {e}")

    def get_file_type_distribution(self) -> List[Dict[str, Any]]:
        """Get file count by type (extension) for analytics."""
        try:
            cursor = self.conn.execute("""
                SELECT
                  CASE
                    WHEN path LIKE 'browser:%' THEN 'link'
                    WHEN path LIKE '%.pdf' THEN 'pdf'
                    WHEN path LIKE '%.md' OR path LIKE '%.markdown' THEN 'markdown'
                    WHEN path LIKE '%.txt' THEN 'txt'
                    WHEN path LIKE '%.docx' OR path LIKE '%.doc' THEN 'docx'
                    WHEN path LIKE '%.html' OR path LIKE '%.htm' THEN 'html'
                    WHEN path LIKE '%.png' OR path LIKE '%.jpg' OR path LIKE '%.jpeg' THEN 'image'
                    ELSE 'other'
                  END as file_type,
                  COUNT(*) as count
                FROM files
                GROUP BY file_type
                ORDER BY count DESC
            """)
            return [dict(row) for row in cursor.fetchall()]
        except Exception as e:
            logger.debug(f"get_file_type_distribution: {e}")
            return []

    def get_top_queries(self, limit: int = 20, since_hours: Optional[int] = None) -> List[Dict[str, Any]]:
        """Get most frequent search queries."""
        try:
            if since_hours:
                since_ts = int(time.time()) - (since_hours * 3600)
                cursor = self.conn.execute("""
                    SELECT query, COUNT(*) as count, AVG(duration_seconds) as avg_duration
                    FROM search_stats WHERE timestamp >= ?
                    GROUP BY LOWER(TRIM(query))
                    ORDER BY count DESC LIMIT ?
                """, (since_ts, limit))
            else:
                cursor = self.conn.execute("""
                    SELECT query, COUNT(*) as count, AVG(duration_seconds) as avg_duration
                    FROM search_stats
                    GROUP BY LOWER(TRIM(query))
                    ORDER BY count DESC LIMIT ?
                """, (limit,))
            return [dict(row) for row in cursor.fetchall()]
        except Exception as e:
            logger.debug(f"get_top_queries: {e}")
            return []

    def get_search_time_series(
        self, since_hours: int = 24, bucket_hours: int = 1
    ) -> List[Dict[str, Any]]:
        """Get search volume over time (bucket by hour)."""
        try:
            since_ts = int(time.time()) - (since_hours * 3600)
            cursor = self.conn.execute("""
                SELECT
                  (timestamp / ?) * ? as bucket_start,
                  datetime((timestamp / ?) * ?, 'unixepoch') as bucket_str,
                  COUNT(*) as count,
                  AVG(duration_seconds) as avg_duration,
                  SUM(cache_hit) as cache_hits
                FROM search_stats
                WHERE timestamp >= ?
                GROUP BY bucket_start
                ORDER BY bucket_start
            """, (bucket_hours * 3600, bucket_hours * 3600, bucket_hours * 3600, bucket_hours * 3600, since_ts))
            return [dict(row) for row in cursor.fetchall()]
        except Exception as e:
            logger.debug(f"get_search_time_series: {e}")
            return []

    def get_index_time_series(
        self, since_hours: int = 168, bucket_hours: int = 24
    ) -> List[Dict[str, Any]]:
        """Get indexing volume over time (bucket by day by default)."""
        try:
            since_ts = int(time.time()) - (since_hours * 3600)
            bucket_sec = bucket_hours * 3600
            cursor = self.conn.execute("""
                SELECT
                  (timestamp / ?) * ? as bucket_start,
                  datetime((timestamp / ?) * ?, 'unixepoch') as bucket_str,
                  SUM(files_processed) as files_processed,
                  SUM(chunks_created) as chunks_created,
                  COUNT(*) as ops_count
                FROM index_stats
                WHERE timestamp >= ?
                GROUP BY bucket_start
                ORDER BY bucket_start
            """, (bucket_sec, bucket_sec, bucket_sec, bucket_sec, since_ts))
            return [dict(row) for row in cursor.fetchall()]
        except Exception as e:
            logger.debug(f"get_index_time_series: {e}")
            return []

    def get_search_percentiles(self, since_hours: Optional[int] = None) -> Dict[str, float]:
        """Get p50, p95, p99 for search duration (seconds)."""
        try:
            if since_hours:
                since_ts = int(time.time()) - (since_hours * 3600)
                cursor = self.conn.execute(
                    "SELECT duration_seconds FROM search_stats WHERE timestamp >= ? ORDER BY duration_seconds",
                    (since_ts,),
                )
            else:
                cursor = self.conn.execute(
                    "SELECT duration_seconds FROM search_stats ORDER BY duration_seconds"
                )
            rows = [r["duration_seconds"] for r in cursor.fetchall()]
            if not rows:
                return {"p50": 0, "p95": 0, "p99": 0}
            n = len(rows)
            return {
                "p50": float(rows[int(n * 0.50)]),
                "p95": float(rows[int(n * 0.95)]) if n > 20 else float(rows[-1]),
                "p99": float(rows[int(n * 0.99)]) if n > 100 else float(rows[-1]),
            }
        except Exception as e:
            logger.debug(f"get_search_percentiles: {e}")
            return {"p50": 0, "p95": 0, "p99": 0}

    def chunk_ids_for_vector_keys(self, keys: List[str]) -> Dict[str, str]:
        """One indexed chunk id for each vector key that is already in the index."""
        out: Dict[str, str] = {}
        keys = [k for k in dict.fromkeys(keys) if k]
        for i in range(0, len(keys), 500):
            part = keys[i:i + 500]
            rows = self.conn.execute(
                f"SELECT vector_key, chunk_id FROM chunks WHERE vector_key IN ({','.join('?' * len(part))})",
                part)
            for key, cid in rows:
                out.setdefault(key, cid)
        return out

    def get_file_row(self, path: str) -> Optional[Dict[str, Any]]:
        """Return the catalog row for a path, or None."""
        row = self.conn.execute(
            "SELECT file_id, path, size, mtime, sha256, indexed_at FROM files WHERE path = ?", (path,)
        ).fetchone()
        return dict(row) if row else None

    def delete_file_in_transaction(self, file_id: str) -> None:
        """Delete a file row; chunks and FTS rows go with it (FK cascade + triggers)."""
        self.conn.execute("DELETE FROM doc_meta WHERE path IN (SELECT path FROM files WHERE file_id = ?)",
                          (file_id,))
        self.conn.execute("DELETE FROM files WHERE file_id = ?", (file_id,))

    def iter_files_under(self, root: str) -> List[Tuple[str, str]]:
        """(file_id, path) for every indexed file at or below ``root``."""
        root = str(root).rstrip("/\\") or "/"
        prefix = root if root.endswith(("/", "\\")) else root + os.sep
        escaped = prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        rows = self.conn.execute(
            "SELECT file_id, path FROM files WHERE path = ? OR path LIKE ? ESCAPE '\\'",
            (root, escaped + "%"),
        ).fetchall()
        # LIKE is case-insensitive for ASCII, so check the prefix exactly.
        return [(r["file_id"], r["path"]) for r in rows
                if r["path"] == root or r["path"].startswith(prefix)]

    def file_rows(self, under: Optional[str] = None) -> List[Dict[str, Any]]:
        """path, size and mtime of every indexed local file, optionally only below ``under``."""
        if under:
            root = str(under).rstrip("/\\") or "/"
            prefix = root if root.endswith(("/", "\\")) else root + os.sep
            escaped = prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            rows = self.conn.execute(
                "SELECT path, size, mtime FROM files WHERE path LIKE ? ESCAPE '\\'", (escaped + "%",)
            ).fetchall()
            return [dict(r) for r in rows if r["path"].startswith(prefix)]
        rows = self.conn.execute(
            "SELECT path, size, mtime FROM files WHERE path NOT LIKE 'browser:%'"
        ).fetchall()
        return [dict(r) for r in rows]

    def is_indexed_path(self, path: str) -> bool:
        return self.conn.execute("SELECT 1 FROM files WHERE path = ?", (path,)).fetchone() is not None

    def set_doc_meta(self, path: str, meta: Optional[Dict[str, Any]], in_transaction: bool = False) -> None:
        """Store the title, authors and year read from a file. With no meta, an
        empty row records that the file was checked and has none."""
        meta = meta or {}

        def write():
            self.conn.execute(
                "INSERT OR REPLACE INTO doc_meta (path, title, authors, year, source, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (path, meta.get("title") or None, json.dumps(meta.get("authors") or []),
                 meta.get("year"), meta.get("source") or "pdf", int(time.time())),
            )
        if in_transaction:
            write()
        else:
            with self.transaction():
                write()

    def has_doc_meta(self, path: str) -> bool:
        """Whether this file's details were read (even if it had none)."""
        return self.conn.execute("SELECT 1 FROM doc_meta WHERE path = ?", (path,)).fetchone() is not None

    def get_doc_meta(self, paths: List[str]) -> Dict[str, Dict[str, Any]]:
        """Title, authors and year for each of ``paths`` that has them."""
        out: Dict[str, Dict[str, Any]] = {}
        paths = list(dict.fromkeys(p for p in paths if p))
        for i in range(0, len(paths), 500):
            batch = paths[i:i + 500]
            rows = self.conn.execute(
                f"SELECT path, title, authors, year, source FROM doc_meta "
                f"WHERE path IN ({','.join('?' * len(batch))})", batch)
            for row in rows:
                try:
                    authors = json.loads(row["authors"] or "[]")
                except ValueError:
                    authors = []
                if row["title"] or authors:
                    out[row["path"]] = {"title": row["title"], "authors": authors,
                                        "year": row["year"], "source": row["source"]}
        return out

    def index_version(self) -> Tuple[int, int]:
        """Cheap fingerprint that changes whenever the index content changes."""
        row = self.conn.execute(
            "SELECT COUNT(*) AS n, COALESCE(MAX(indexed_at), 0) AS t, "
            "COALESCE(SUM(mtime), 0) AS m FROM files"
        ).fetchone()
        return (int(row["n"]), int(row["t"]) ^ int(row["m"]))

    def close(self):
        """Close every connection this catalog opened."""
        with self._conns_lock:
            conns, self._all_conns = self._all_conns, []
        for conn in conns:
            try:
                conn.close()
            except Exception as e:
                logger.debug(f"Error closing database connection: {e}")
        self._local = threading.local()
        self._closed = True
    
    def __enter__(self):
        """Context manager entry - allows 'with Catalog(...)' usage."""
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        """Context manager exit - automatically closes connection."""
        self.close()
        return False  # Don't suppress exceptions
    
    def _generate_file_id(self, path: str, mtime: int, size: int) -> str:
        """Generate stable file ID."""
        content = f"{path}|{mtime}|{size}"
        return hashlib.sha1(content.encode()).hexdigest()


_storage_cache: Dict[Tuple, Tuple[QdrantStore, Catalog]] = {}
_storage_lock = threading.Lock()


def _storage_key(config: Dict[str, Any]) -> Tuple:
    q = config["qdrant"]
    return (q.get("mode"), q.get("url"), q.get("path"), q.get("collection"), config["paths"]["catalog"])


def create_storage(config: Dict[str, Any]) -> Tuple[QdrantStore, Catalog]:
    """Return the vector store and catalog for this config.

    Instances are shared per process: embedded Qdrant storage can only be
    opened once per process, and reusing connections avoids leaking them on
    every web request.
    """
    key = _storage_key(config)
    with _storage_lock:
        cached = _storage_cache.get(key)
        if cached and not cached[1]._closed and cached[0].client is not None:
            return cached
        qdrant_store = QdrantStore(config)
        qdrant_store.ensure_collection()
        catalog = Catalog(config["paths"]["catalog"])
        _storage_cache[key] = (qdrant_store, catalog)
        return qdrant_store, catalog


def close_storage() -> None:
    """Close every shared storage instance (used on shutdown and in tests)."""
    with _storage_lock:
        items = list(_storage_cache.values())
        _storage_cache.clear()
    for qdrant_store, catalog in items:
        catalog.close()
        qdrant_store.close()


if __name__ == "__main__":
    # Test storage layer
    config = get_config()
    qdrant, catalog = create_storage(config)
    
    print("Storage layer initialized:")
    print(f"Qdrant: {'Connected' if qdrant.client else 'Not available'}")
    print(f"Catalog: {catalog.db_path}")
    
    # Test FTS search
    results = catalog.fts_search("test", 10)
    print(f"FTS search test: {len(results)} results")
    
    catalog.close()
