"""
Breadth-first file indexer with checkpointing.

The indexer walks the configured roots breadth first, extracts text from
supported files, chunks it, stores chunks in the SQLite catalog (with FTS5
for keyword search) and stores embeddings in Qdrant for semantic search.

Progress is kept in a small frontier file, so a long index run can be done in
slices (``run_bfs_slice``) and resumed. When a pass over the roots finishes,
files that were deleted (or are now excluded) are removed from the index.
"""

import fnmatch
import hashlib
import json
import logging
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .config import chunk_salt, chunk_sizes, get_config
from .ids import chunk_id, file_id
from .model_loader import get_embedding_model, last_load_error, yield_to_queries
from .ocr import get_ocr_extractor
from .storage import create_storage
from .types import Chunk, IndexStats

# Separates PDF pages in extracted text, so each chunk knows its page.
PAGE_BREAK = "\f"

# PDFium (pypdfium2) and MuPDF are not thread-safe: two threads opening PDFs at the
# same time can crash the whole process with a segmentation fault. Text extraction
# runs in a thread pool, so every PDF is read under this one lock.
_PDF_LOCK = threading.Lock()

# pdfminer logs a warning for every odd font or copy-protection flag it meets,
# which floods the terminal on a real Documents folder. Keep its errors only.
logging.getLogger("pdfminer").setLevel(logging.ERROR)

logger = logging.getLogger(__name__)

FRONTIER_VERSION = 2
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tiff", ".tif", ".webp"}
TEXT_EXTS = {".txt", ".md", ".markdown", ".pdf", ".docx", ".html", ".htm", ".rtf"}


# A .docx unpacks to XML; real documents stay far below this.
DOCX_MAX_UNPACKED = 100 * 1024 * 1024
# A "word" longer than this (a base64 blob, a minified file) is cut into pieces,
# so one passage never holds megabytes of text.
MAX_WORD_CHARS = 1000


class ModelUnavailable(RuntimeError):
    """The embedding model can't be loaded, so indexing stops instead of failing every file."""


class BFSIndexer:
    """Breadth-first indexer with checkpointing and incremental updates."""

    def __init__(self, config: Dict[str, Any] = None):
        self.config = config or get_config()
        self.qdrant, self.catalog = create_storage(self.config)
        # Optional callback, called after each file is checked with a dict:
        # {"path", "read", "indexed"} (running totals for this indexer).
        self.on_progress = None
        self._files_checked = 0
        idx = self.config["index"]
        self.frontier_path = Path(self.config["paths"]["frontier"])
        self.max_items = idx.get("max_items", 1000)
        self.exclude_patterns = list(idx.get("exclude_patterns") or [])
        self.allow_exts = {e.lower() for e in idx["allow_exts"]}
        self.ocr_enabled = idx.get("ocr_enabled", False)
        self.ocr_backend = idx.get("ocr_backend", "tesseract")
        self.ocr_paths = idx.get("ocr_paths") or []
        if self.ocr_enabled:
            self.allow_exts |= IMAGE_EXTS
        else:
            self.allow_exts -= IMAGE_EXTS
        self.max_pdf_pages = idx.get("max_pdf_pages", 500)
        # Seconds a PDF may take to read; pages after that are left out, with a warning.
        self.extraction_timeout = float(idx.get("extraction_timeout") or 0)
        self.extraction_workers = int(idx.get("extraction_workers", 0) or 0)
        self.max_file_bytes = int(float(idx.get("max_file_size_mb", 50)) * 1024 * 1024)
        self.chunk_words, self.chunk_overlap = chunk_sizes(self.config)

        self.stats = IndexStats()
        self._embed_buffer: List[Chunk] = []
        # Chunks are embedded once this many are waiting, and a file counts as
        # done (searchable) once its chunks are embedded.
        self._embed_accumulate_batch = int(idx.get("embed_accumulate_batch", 64) or 64)
        self._waiting_files: List[Dict[str, Any]] = []
        # Vectors are reused only when made by the same model and settings.
        self._vector_tag: Optional[str] = None
        self._model = None
        self._closed = False

    # ------------------------------------------------------------------ setup

    def _get_model(self):
        if self._model is None:
            model_name = self.config.get("embedding", {}).get("model")
            if model_name and "/" not in model_name:
                model_name = f"sentence-transformers/{model_name}"
            model = get_embedding_model(model_name=model_name)
            if model is None:
                why = last_load_error(model_name)
                raise ModelUnavailable(
                    f"Could not load the embedding model {model_name}"
                    + (f" ({why})" if why else "")
                    + ". Indexing stopped; nothing was lost. Check that this computer can download the "
                    "model once (it is cached after that), or set embedding.model to a model on disk, "
                    "then run the same command again."
                )
            dim_fn = getattr(model, "get_sentence_embedding_dimension", None)
            dim = dim_fn() if dim_fn else None
            if dim and dim != self.qdrant.dim:
                raise RuntimeError(
                    f"Embedding model produces {dim}-dimensional vectors but qdrant.dim is "
                    f"{self.qdrant.dim}. Set qdrant.dim to {dim} and use a new collection."
                )
            self._model = model
        return self._model

    def close(self):
        """Release resources. Storage is shared per process and stays open."""
        self._closed = True

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()
        return False

    # -------------------------------------------------------------- frontier

    def _new_frontier(self, roots: List[str]) -> Dict[str, Any]:
        return {
            "version": FRONTIER_VERSION,
            "roots": list(roots),
            "queue": [[r, r] for r in roots],  # [path, root it belongs to]
            "visited_dirs": [],
            "pass_started": time.time(),
            "errors": [],
        }

    def _load_frontier(self) -> Optional[Dict[str, Any]]:
        try:
            if self.frontier_path.exists():
                with open(self.frontier_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if data.get("version") == FRONTIER_VERSION:
                    return data
        except Exception as e:
            logger.warning(f"Ignoring unreadable frontier file: {e}")
        return None

    def _save_frontier(self, frontier: Optional[Dict[str, Any]]):
        if frontier is None:
            try:
                self.frontier_path.unlink()
            except FileNotFoundError:
                pass
            return
        self.frontier_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.frontier_path.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(frontier, f)
        os.replace(tmp, self.frontier_path)

    # ------------------------------------------------------------------ run

    def run_bfs_slice(self, roots: List[str], max_items: int = None) -> IndexStats:
        """Process up to ``max_items`` queued paths. Returns stats for this slice.

        ``self.pass_complete`` is True when the pass over ``roots`` finished in
        this slice (and deleted files were pruned).
        """
        max_items = max_items or self.max_items
        self.stats = IndexStats()
        self.pass_complete = False
        roots = [str(Path(r).expanduser().resolve()) for r in roots]

        frontier = self._load_frontier()
        if frontier is None or not frontier["queue"] or sorted(frontier["roots"]) != sorted(roots):
            frontier = self._new_frontier(roots)
            logger.info(f"Starting a new index pass over: {', '.join(roots)}")

        visited = {tuple(v) for v in frontier["visited_dirs"]}
        files: List[Tuple[str, str]] = []
        taken = 0
        while frontier["queue"] and taken < max_items:
            path, root = frontier["queue"].pop(0)
            taken += 1
            try:
                if os.path.islink(path) and path != root:
                    continue  # never follow symlinks inside a root (avoids loops and escapes)
                if os.path.isdir(path):
                    st = os.stat(path)
                    key = (st.st_dev, st.st_ino)
                    if key in visited:
                        continue
                    visited.add(key)
                    self._expand_directory(path, root, frontier)
                elif os.path.isfile(path):
                    files.append((path, root))
            except OSError as e:
                logger.warning(f"Cannot access {path}: {e}")
                self.stats.errors += 1

        frontier["visited_dirs"] = [list(v) for v in visited]
        self._process_files(files, frontier)
        self._flush_embed_buffer()

        if not frontier["queue"]:
            for root in frontier["roots"]:
                self._prune_missing(root)
            self.pass_complete = True
            self._save_frontier(None)
            logger.info("Index pass complete")
        else:
            self._save_frontier(frontier)
        return self.stats

    def _expand_directory(self, dir_path: str, root: str, frontier: Dict[str, Any]):
        try:
            children = sorted(os.scandir(dir_path), key=lambda e: e.name)
        except OSError as e:
            logger.warning(f"Cannot read directory {dir_path}: {e}")
            return
        dirs, files = [], []
        for entry in children:
            if entry.name.startswith("."):
                continue  # hidden files and folders are never indexed
            if self._should_exclude(entry.path, root, is_dir=entry.is_dir(follow_symlinks=False)):
                continue
            try:
                if entry.is_symlink():
                    continue
                (dirs if entry.is_dir() else files).append([entry.path, root])
            except OSError:
                continue
        frontier["queue"].extend(files + dirs)

    # ---------------------------------------------------------------- files

    def _wants(self, path: str, root: str) -> bool:
        ext = Path(path).suffix.lower()
        if ext not in self.allow_exts:
            return False
        if ext in IMAGE_EXTS and not self._image_in_ocr_paths(path):
            return False
        return not self._should_exclude(path, root)

    def _process_files(self, files: List[Tuple[str, str]], frontier: Dict[str, Any]):
        # 1. Decide which files need (re)indexing without reading them.
        todo = []
        details_missing = []
        for path, root in files:
            if not self._wants(path, root):
                self.stats.files_skipped += 1
                continue
            scanned = time.time()
            try:
                st = os.stat(path)
            except OSError:
                continue
            if st.st_size > self.max_file_bytes:
                logger.info(f"Skipping large file ({st.st_size} bytes): {path}")
                self.stats.files_skipped += 1
                continue
            mtime, size = int(st.st_mtime), st.st_size
            # Part of every file ID: changing how files are chunked re-indexes them.
            fid = file_id(path, mtime, size, chunk_salt(self.config, path))
            existing = self.catalog.get_file_row(path)
            # Size and mtime can be kept the same by a rewrite that resets mtime;
            # the inode change time can't be set back, so a change after the
            # last index means the file is read again.
            rewritten = bool(existing) and os.name != "nt" and \
                st.st_ctime > float(existing.get("indexed_at") or 0)
            if existing and existing["file_id"] == fid and not rewritten:
                self.stats.files_skipped += 1  # unchanged
                if path.lower().endswith(".pdf") and not self.catalog.has_doc_meta(path):
                    details_missing.append(path)  # indexed before PDF details were read
                continue
            todo.append((path, mtime, size, fid, existing, scanned))

        # Unchanged PDFs indexed by an older version: read only their details,
        # once, instead of indexing them again.
        for path in details_missing:
            try:
                self.catalog.set_doc_meta(path, self._pdf_details(path))
            except Exception as e:
                logger.debug(f"Could not store PDF details of {path}: {e}")

        if not todo:
            return

        # 2. Extract text (optionally in parallel), then 3. write each file to the
        # catalog and queue its embeddings. Results are consumed as they arrive,
        # so progress is reported file by file.
        def extract(item):
            started = time.perf_counter()
            text = self._extract_text(item[0])
            meta = self._pdf_details(item[0]) if text and item[0].lower().endswith(".pdf") else None
            return item, text, meta, time.perf_counter() - started

        def store(results):
            for (path, mtime, size, fid, existing, scanned), text, meta, seconds in results:
                try:
                    self._store_file(path, mtime, size, fid, existing, text, meta, read_seconds=seconds,
                                     scanned=scanned)
                except ModelUnavailable:
                    raise  # every other file would fail the same way
                except Exception as e:
                    logger.error(f"Failed to index {path}: {e}")
                    frontier["errors"] = (frontier.get("errors") or [])[-99:] + [f"{path}: {e}"]
                    self.stats.errors += 1
                self._report_progress(path)

        if self.extraction_workers > 0 and len(todo) > 1:
            with ThreadPoolExecutor(max_workers=min(self.extraction_workers, 8)) as ex:
                store(ex.map(extract, todo))
        else:
            store(extract(item) for item in todo)

    def _report_progress(self, path: str, count: bool = True, **extra) -> None:
        if count:
            self._files_checked += 1
        if self.on_progress is None:
            return
        try:
            self.on_progress({"path": path, "read": self._files_checked,
                              "indexed": self.stats.files_processed, **extra})
        except Exception:
            pass

    def _store_file(self, path, mtime, size, fid, existing, text, meta=None, read_seconds: float = 0.0,
                    scanned: Optional[float] = None):
        old_fid = existing["file_id"] if existing else None
        if not text or not text.strip():
            if old_fid:
                self._delete_files([old_fid])
            logger.debug(f"No text extracted from {path}")
            self.stats.files_skipped += 1
            return

        sha = hashlib.sha256(text.encode("utf-8", errors="ignore")).hexdigest()
        chunks = self._chunk_text(text, path, fid)
        for c in chunks:
            c.mtime = mtime
        self._attach_known_vectors(chunks)  # before the old version is deleted
        with self.catalog.transaction():
            if old_fid:
                self.catalog.delete_file_in_transaction(old_fid)
            self.catalog.upsert_file(path, size, mtime, sha, in_transaction=True, file_id=fid, indexed_at=scanned)
            if path.lower().endswith(".pdf"):
                self.catalog.set_doc_meta(path, meta, in_transaction=True)
            self.catalog.insert_chunks(fid, chunks, in_transaction=True)
            for chunk in chunks:
                self.catalog.fts_insert(chunk.chunk_id, chunk.text, chunk.path, in_transaction=True)
        if old_fid:
            self.qdrant.delete_points_by_file_ids([old_fid])

        self._embed_buffer.extend(chunks)
        self._waiting_files.append({"path": path, "chunks": len(chunks), "read_seconds": read_seconds,
                                    "reused": sum(1 for c in chunks if c.vector is not None)})
        self.stats.files_processed += 1
        if len(self._embed_buffer) >= self._embed_accumulate_batch:
            self._flush_embed_buffer()
        self.stats.chunks_created += len(chunks)
        logger.debug(f"Indexed {path} ({len(chunks)} chunks)")

    def _delete_files(self, file_ids: List[str]):
        if not file_ids:
            return
        with self.catalog.transaction():
            for fid in file_ids:
                self.catalog.delete_file_in_transaction(fid)
        self.qdrant.delete_points_by_file_ids(file_ids)

    def _prune_missing(self, root: str) -> int:
        """Remove index entries under ``root`` whose files are gone or no longer wanted."""
        stale = []
        for fid, path in self.catalog.iter_files_under(root):
            if not os.path.isfile(path) or not self._wants(path, root):
                stale.append(fid)
        if stale:
            self._delete_files(stale)
            self.stats.files_removed += len(stale)
            logger.info(f"Removed {len(stale)} deleted or excluded files from the index")
        return len(stale)

    # ------------------------------------------------------- live updates

    def root_for(self, path: str, roots: List[str]) -> Optional[str]:
        """The indexed root that contains ``path``, or None when it is outside them,
        hidden (any part starts with a dot) or excluded."""
        path = os.path.abspath(path)
        for root in sorted(roots, key=len, reverse=True):
            root = os.path.abspath(root)
            if path != root and not path.startswith(root.rstrip(os.sep) + os.sep):
                continue
            # A folder inside the root may be a link to somewhere else.
            real, real_root = os.path.realpath(path), os.path.realpath(root)
            if real != real_root and not real.startswith(real_root.rstrip(os.sep) + os.sep):
                return None
            rel_parts = Path(os.path.relpath(path, root)).parts
            if any(part.startswith(".") for part in rel_parts if part != "."):
                return None
            # Every folder between the root and the path must pass the excludes too.
            current = root
            for part in rel_parts[:-1]:
                current = os.path.join(current, part)
                if self._should_exclude(current, root, is_dir=True):
                    return None
            return root
        return None

    def update_paths(self, paths: List[str], roots: List[str]) -> IndexStats:
        """Bring the index up to date for specific files or folders.

        Existing files are indexed (or skipped when unchanged), folders are
        walked with the same rules as a full pass, and paths that no longer
        exist are removed together with everything indexed below them. This is
        what the folder watcher calls for each batch of changes.
        """
        self.stats = IndexStats()
        files: List[Tuple[str, str]] = []
        gone: List[str] = []
        for path in dict.fromkeys(os.path.abspath(p) for p in paths):
            if os.path.isdir(path) and not os.path.islink(path):
                root = self.root_for(path, roots)
                if root is None:
                    continue
                files.extend(self._walk(path, root))
                self._remove_missing_under(path, root)
            elif os.path.islink(path) or (os.path.exists(path) and not os.path.isdir(path)
                                          and not os.path.isfile(path)):
                gone.append(path)  # became a link, FIFO or device: drop what was indexed
            elif os.path.isfile(path):
                root = self.root_for(path, roots)
                if root is None:
                    gone.append(path)  # now hidden or excluded
                    continue
                files.append((path, root))
            elif not os.path.exists(path):
                gone.append(path)
        if gone:
            self.remove_paths(gone)
        # A file can arrive both on its own and inside a changed folder.
        files = list({path: (path, root) for path, root in files}.values())
        # Work in slices so a big folder that appears at once is not held in memory.
        for i in range(0, len(files), 200):
            self._process_files(files[i:i + 200], {})
            self._flush_embed_buffer()
        return self.stats

    def remove_paths(self, paths: List[str]) -> int:
        """Remove files (or whole folders) from the index. Returns files removed."""
        fids = []
        for path in paths:
            fids.extend(fid for fid, _ in self.catalog.iter_files_under(os.path.abspath(path)))
        fids = sorted(set(fids))
        self._delete_files(fids)
        self.stats.files_removed += len(fids)
        return len(fids)

    def _walk(self, folder: str, root: str) -> List[Tuple[str, str]]:
        """All candidate files below ``folder``, using the same rules as a full pass."""
        frontier = {"queue": [[folder, root]]}
        found: List[Tuple[str, str]] = []
        seen = set()
        while frontier["queue"]:
            path, r = frontier["queue"].pop(0)
            try:
                if os.path.isdir(path):
                    st = os.stat(path)
                    if (st.st_dev, st.st_ino) in seen:
                        continue
                    seen.add((st.st_dev, st.st_ino))
                    self._expand_directory(path, r, frontier)
                elif os.path.isfile(path):
                    found.append((path, r))
            except OSError:
                continue
        return found

    def _remove_missing_under(self, folder: str, root: str) -> None:
        stale = [fid for fid, path in self.catalog.iter_files_under(folder)
                 if not os.path.isfile(path) or self.root_for(path, [root]) is None
                 or not self._wants(path, root)]
        if stale:
            self._delete_files(stale)
            self.stats.files_removed += len(stale)

    def _image_in_ocr_paths(self, file_path: str) -> bool:
        """When ocr_paths is set, only OCR images whose path contains one of them."""
        if not self.ocr_paths:
            return True
        path_norm = file_path.lower()
        return any(part.lower() in path_norm for part in self.ocr_paths)

    def _should_exclude(self, path: str, root: str, is_dir: bool = False) -> bool:
        """Match exclude patterns against the path *relative to the indexed root*.

        Patterns like ``**/.git/**`` therefore never exclude a root just because
        it happens to live under such a directory (for example /tmp/...).
        """
        try:
            rel = os.path.relpath(path, root)
        except ValueError:
            rel = path
        if rel == ".":
            return False
        rel = "/" + rel.replace(os.sep, "/")
        candidates = [rel, rel + "/"] if is_dir else [rel]
        for pattern in self.exclude_patterns:
            for cand in candidates:
                if fnmatch.fnmatchcase(cand, pattern):
                    return True
                if is_dir and fnmatch.fnmatchcase(cand + "x", pattern):
                    return True
        return False

    def _out_of_time(self, started: float, file_path: str, pages_read: int) -> bool:
        if pages_read and self.extraction_timeout and time.perf_counter() - started > self.extraction_timeout:
            logger.warning(f"Stopped reading {file_path} after {pages_read} pages: it took longer than "
                           f"index.extraction_timeout ({self.extraction_timeout:g} s)")
            return True
        return False

    def _extract_text(self, file_path: str) -> Optional[str]:
        """Extract text from file with robust pipeline."""
        from .validation import regular_file

        # A symbolic link, FIFO or device is never read: a link can point
        # outside the indexed folders and a FIFO would block forever.
        if not regular_file(file_path):
            logger.debug(f"Not a regular file, skipped: {file_path}")
            return None
        path = Path(file_path)
        suffix = path.suffix.lower()
        
        try:
            if suffix in ('.txt', '.md', '.markdown'):
                return self._extract_txt(file_path)
            elif suffix == '.pdf':
                return self._extract_pdf(file_path)
            elif suffix in ['.html', '.htm']:
                return self._extract_html(file_path)
            elif suffix == '.docx':
                return self._extract_docx(file_path)
            elif suffix == '.rtf':
                return self._extract_rtf(file_path)
            elif suffix in ['.png', '.jpg', '.jpeg', '.gif', '.bmp', '.tiff', '.tif', '.webp']:
                return self._extract_image(file_path) if self.ocr_enabled else None
            else:
                # Try as plain text
                return self._extract_txt(file_path)
                
        except Exception as e:
            logger.error(f"Text extraction failed for {file_path}: {e}")
            return None
    
    def _extract_txt(self, file_path: str) -> str:
        """Extract text from plain text file."""
        with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
            return f.read()
    
    def _extract_rtf(self, file_path: str) -> Optional[str]:
        """Extract readable text from an RTF file (control words stripped)."""
        raw = self._extract_txt(file_path)
        try:
            from striprtf.striprtf import rtf_to_text  # optional dependency
            return rtf_to_text(raw)
        except ImportError:
            pass
        text = re.sub(r"\\'[0-9a-fA-F]{2}", " ", raw)
        text = re.sub(r"\\[a-zA-Z]+-?\d* ?", " ", text)
        text = re.sub(r"[{}]", " ", text)
        return re.sub(r"\s+", " ", text).strip()

    def _attach_known_vectors(self, chunks: List[Chunk]) -> None:
        """Give each chunk its reuse key, and the vector already stored for the
        same text, if any (an unchanged part of an edited file, or a copy)."""
        if self._vector_tag is None:
            # Vectors are only shared between chunks made the same way: same
            # model, same normalisation, and 8-bit or not as actually loaded.
            emb = self.config.get("embedding", {})
            eight_bit = bool(getattr(self._get_model(), "_citefind_8bit", False))
            self._vector_tag = "|".join(str(x) for x in (
                emb.get("model"), eight_bit, emb.get("normalize_embeddings", True)))
        for c in chunks:
            c.vector_key = hashlib.sha256(
                f"{self._vector_tag}\0{c.text}".encode("utf-8", errors="ignore")).hexdigest()
        try:
            known = self.catalog.chunk_ids_for_vector_keys([c.vector_key for c in chunks])
            vectors = self.qdrant.get_vectors(list(known.values())) if known else {}
        except Exception as e:
            logger.debug(f"Could not look up stored vectors: {e}")
            return
        for c in chunks:
            vec = vectors.get(known.get(c.vector_key, ""))
            if vec is not None and len(vec) == self.qdrant.dim:
                c.vector = vec

    def _pdf_details(self, file_path: str) -> Optional[Dict[str, Any]]:
        """Title and authors from the PDF's own details, or None. Never fails."""
        from .metadata import pdf_details

        with _PDF_LOCK:
            try:
                import pypdfium2 as pdfium

                pdf = pdfium.PdfDocument(file_path)
                try:
                    return pdf_details(pdf.get_metadata_dict(skip_empty=True))
                finally:
                    pdf.close()
            except ImportError:
                pass
            except Exception as e:
                logger.debug(f"Could not read PDF details of {file_path}: {e}")
                return None
            try:
                import fitz  # PyMuPDF

                doc = fitz.open(file_path)
                try:
                    return pdf_details(doc.metadata or {})
                finally:
                    doc.close()
            except Exception as e:
                logger.debug(f"Could not read PDF details of {file_path}: {e}")
                return None

    def _extract_pdf(self, file_path: str) -> Optional[str]:
        """Extract text from a PDF. Holds _PDF_LOCK, because the PDF libraries crash
        when two threads use them at once."""
        with _PDF_LOCK:
            return self._extract_pdf_unlocked(file_path)

    def _extract_pdf_unlocked(self, file_path: str) -> Optional[str]:
        """Extract text from PDF with robust pipeline and proper resource cleanup."""
        text_parts = []
        
        # Try PyMuPDF first (fastest)
        doc = None
        try:
            import fitz  # PyMuPDF
            doc = fitz.open(file_path)
            
            started = time.perf_counter()
            for page_num in range(min(len(doc), self.max_pdf_pages)):
                if self._out_of_time(started, file_path, page_num):
                    break
                page = doc.load_page(page_num)
                text_parts.append(page.get_text())

            # Pages are joined with a form feed, so chunks know their page number.
            if any(p.strip() for p in text_parts):
                return PAGE_BREAK.join(text_parts)
            text_parts = []
                
        except ImportError:
            logger.debug("PyMuPDF not available")
        except Exception as e:
            logger.debug(f"PyMuPDF extraction failed: {e}")
        finally:
            # Always close PDF document, even on error
            if doc is not None:
                try:
                    doc.close()
                except Exception:
                    pass  # Ignore errors during cleanup
        
        # Try pypdfium2
        pdf = None
        try:
            import pypdfium2 as pdfium
            
            pdf = pdfium.PdfDocument(file_path)
            
            started = time.perf_counter()
            for page_num in range(min(len(pdf), self.max_pdf_pages)):
                if self._out_of_time(started, file_path, page_num):
                    break
                page = None
                textpage = None
                try:
                    page = pdf[page_num]
                    textpage = page.get_textpage()
                    
                    text_parts.append(textpage.get_text_bounded())
                finally:
                    # Always close page resources
                    if textpage is not None:
                        try:
                            textpage.close()
                        except Exception:
                            pass
                    if page is not None:
                        try:
                            page.close()
                        except Exception:
                            pass
            
            if any(p.strip() for p in text_parts):
                return PAGE_BREAK.join(text_parts)
                
        except ImportError:
            logger.debug("pypdfium2 not available")
        except Exception as e:
            logger.debug(f"pypdfium2 extraction failed: {e}")
        finally:
            # Always close PDF document, even on error
            if pdf is not None:
                try:
                    pdf.close()
                except Exception:
                    pass  # Ignore errors during cleanup
        
        # Try pdfminer as fallback (no resource management needed - handles internally)
        try:
            from pdfminer.high_level import extract_text
            # pdfminer already ends each page with a form feed.
            text = extract_text(file_path, maxpages=self.max_pdf_pages)
            if text.strip():
                return text.rstrip("\f")
                
        except ImportError:
            logger.debug("pdfminer not available")
        except Exception as e:
            logger.debug(f"pdfminer extraction failed: {e}")
        
        logger.warning(f"All PDF extraction methods failed for: {file_path}")
        return None
    
    def _extract_html(self, file_path: str) -> Optional[str]:
        """Extract text from HTML file."""
        try:
            from bs4 import BeautifulSoup
            
            with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
                content = f.read()
            
            soup = BeautifulSoup(content, 'lxml')
            
            # Remove script and style elements
            for script in soup(["script", "style", "nav", "footer", "header"]):
                script.decompose()
            
            # Get text
            text = soup.get_text()
            
            # Clean up whitespace
            lines = (line.strip() for line in text.splitlines())
            chunks = (phrase.strip() for line in lines for phrase in line.split("  "))
            text = ' '.join(chunk for chunk in chunks if chunk)
            
            return text
            
        except ImportError:
            logger.debug("BeautifulSoup not available, using plain text extraction")
            return self._extract_txt(file_path)
        except Exception as e:
            logger.error(f"HTML extraction failed for {file_path}: {e}")
            return None
    
    def _extract_docx(self, file_path: str) -> Optional[str]:
        """Extract text from DOCX file."""
        try:
            import zipfile

            from docx import Document
            from docx.table import Table

            # A small .docx can unpack to gigabytes of XML. Refuse it before parsing.
            with zipfile.ZipFile(file_path) as z:
                unpacked = sum(info.file_size for info in z.infolist())
            packed = max(1, os.path.getsize(file_path))
            if unpacked > DOCX_MAX_UNPACKED or (unpacked > 10_000_000 and unpacked / packed > 200):
                logger.warning(f"Skipping {file_path}: it unpacks to {unpacked} bytes from {packed}, "
                               "which looks like a zip bomb")
                return None
            from docx.text.paragraph import Paragraph

            doc = Document(file_path)
            # Paragraphs and tables in document order; each table row is one
            # line with its cells separated by tabs (merged cells once).
            lines = []
            for child in doc.element.body.iterchildren():
                tag = child.tag.rsplit('}', 1)[-1]
                if tag == 'p':
                    text = Paragraph(child, doc).text
                    if text.strip():
                        lines.append(text)
                elif tag == 'tbl':
                    for row in Table(child, doc).rows:
                        cells, seen = [], []
                        for cell in row.cells:
                            if any(cell._tc is tc for tc in seen):
                                continue
                            seen.append(cell._tc)
                            if cell.text.strip():
                                cells.append(cell.text.strip())
                        if cells:
                            lines.append('\t'.join(cells))
            return '\n'.join(lines)
            
        except ImportError:
            logger.debug("python-docx not available")
            return None
        except Exception as e:
            logger.error(f"DOCX extraction failed for {file_path}: {e}")
            return None

    def _extract_image(self, file_path: str) -> Optional[str]:
        """Extract text from image using configured OCR backend (tesseract, paddleocr, easyocr)."""
        extract = get_ocr_extractor(self.ocr_backend)
        text = extract(file_path)
        # Fallback to tesseract if AI backend failed and we're not already using it
        if text is None and self.ocr_backend != "tesseract":
            extract = get_ocr_extractor("tesseract")
            text = extract(file_path)
        return text

    def _chunk_text(self, text: str, file_path, file_id: str) -> List[Chunk]:
        """
        Chunk text into overlapping segments with sentence-aware boundaries.

        Each chunk holds at most ``self.chunk_words`` words, which fits what the
        embedding model reads, so no part of a long document is cut off unseen.
        Sentences longer than that are split by words.
        """
        max_words, overlap = self.chunk_words, self.chunk_overlap
        if re.search(r"\S{%d}" % (MAX_WORD_CHARS + 1), text):
            text = re.sub(r"\S{%d,}" % (MAX_WORD_CHARS + 1),
                          lambda m: " ".join(m.group()[i:i + MAX_WORD_CHARS]
                                             for i in range(0, len(m.group()), MAX_WORD_CHARS)), text)
        if not str(file_path).lower().endswith(".pdf"):
            text = text.replace(PAGE_BREAK, "\n")  # page numbers only mean something in PDFs
        use_sentences = self.config["index"].get("sentence_chunking", True)

        # Try sentence-aware chunking first (better for prose, docs)
        if use_sentences:
            chunks = self._chunk_by_sentences(text, file_path, file_id, max_words, overlap)
            if chunks:
                return chunks

        # Fallback: word-based chunking (for code, lists, etc.)
        return self._chunk_by_words(text, file_path, file_id, max_words, overlap)

    @staticmethod
    def _pages(text: str):
        """Yield (page number or None, page text). PDF pages are separated by
        form feeds; other files are one piece with no page number."""
        if PAGE_BREAK not in text:
            yield None, text
            return
        for n, page in enumerate(text.split(PAGE_BREAK), 1):
            yield n, page

    def _chunk_by_sentences(self, text: str, file_path, file_id: str,
                            max_words: int, overlap: int) -> List[Chunk]:
        """Chunk text respecting sentence boundaries, never past ``max_words``."""
        import re
        # Split on sentence boundaries: . ! ? followed by whitespace, or a blank line
        sentence_pattern = re.compile(r'(?<=[.!?])\s+|\n\s*\n')
        # Each piece keeps the word offset of its first word in the whole
        # document, so token_start is always a true offset, even where long
        # sentences are cut into overlapping windows. The fact engine lays
        # passages back on these offsets to rebuild the document's text.
        pieces: List[Tuple[Optional[int], int, List[str]]] = []
        step = max(1, max_words - overlap)
        offset = 0
        for page, page_text in self._pages(text):
            for s in sentence_pattern.split(page_text):
                words = s.split()
                if not words:
                    continue
                if len(words) <= max_words:
                    pieces.append((page, offset, words))
                    offset += len(words)
                    continue
                # A "sentence" longer than a chunk (tables, PDFs without
                # punctuation): cut it into overlapping word windows.
                for i in range(0, len(words), step):
                    pieces.append((page, offset + i, words[i:i + max_words]))
                    if i + max_words >= len(words):
                        break
                offset += len(words)

        if not pieces:
            return []

        chunks: List[Chunk] = []
        current: List[Tuple[Optional[int], int, List[str]]] = []
        length = 0

        def emit():
            breaks, rel, prev = [], 0, None
            for page, _, ws in current:
                if prev is not None and page is not None and page != prev:
                    breaks.extend([rel] * (page - prev))  # skipped blank pages count too
                prev = page if page is not None else prev
                rel += len(ws)
            pages = [p for p, _, _ in current if p is not None]
            first = current[0][1]
            chunk = self._create_chunk(
                ' '.join(w for _, _, ws in current for w in ws), file_path, file_id, len(chunks),
                token_start=first, token_end=first + length,
                page_start=min(pages) if pages else None, page_end=max(pages) if pages else None)
            chunk.page_breaks = breaks or None
            chunks.append(chunk)

        for piece in pieces:
            words = piece[2]
            # Pieces in one passage must follow each other with no gap or overlap.
            joins = current and current[-1][1] + len(current[-1][2]) == piece[1]
            if current and (length + len(words) > max_words or not joins):
                emit()
                # Carry trailing sentences into the next chunk, up to `overlap` words.
                keep: List[Tuple[Optional[int], int, List[str]]] = []
                kept = 0
                if joins:
                    for p in reversed(current):
                        n = len(p[2])
                        if kept + n > overlap or kept + n + len(words) > max_words:
                            break
                        keep.insert(0, p)
                        kept += n
                current, length = keep, kept
            current.append(piece)
            length += len(words)

        if current:
            emit()
        return chunks

    def _chunk_by_words(self, text: str, file_path, file_id: str,
                        max_words: int, overlap: int) -> List[Chunk]:
        """Fallback: chunk by word count."""
        words: List[str] = []
        pages: List[Optional[int]] = []
        for page, page_text in self._pages(text):
            ws = page_text.split()
            words.extend(ws)
            pages.extend([page] * len(ws))
        chunks = []
        i = 0
        step = max(1, max_words - overlap)
        while i < len(words):
            chunk_words = words[i:i + max_words]
            chunk_pages = [p for p in pages[i:i + max_words] if p is not None]
            chunk = self._create_chunk(
                ' '.join(chunk_words), file_path, file_id, len(chunks),
                token_start=i, token_end=i + len(chunk_words),
                page_start=min(chunk_pages) if chunk_pages else None,
                page_end=max(chunk_pages) if chunk_pages else None)
            if chunk_pages:
                breaks = [j for j in range(1, len(chunk_pages)) for _ in range(chunk_pages[j] - chunk_pages[j - 1])]
                chunk.page_breaks = breaks or None
            chunks.append(chunk)
            if i + max_words >= len(words):
                break
            i += step
        return chunks

    def _create_chunk(self, chunk_text: str, file_path, file_id: str, chunk_idx: int,
                      token_start: int = 0, token_end: int = None, mtime: int = None,
                      page_start: Optional[int] = None, page_end: Optional[int] = None) -> Chunk:
        """Create a Chunk object with metadata."""
        if token_end is None:
            token_end = token_start + len(chunk_text.split())
        if mtime is None:
            mtime = int(Path(file_path).stat().st_mtime)
        return Chunk(
            path=str(file_path),
            file_id=file_id,
            chunk_id=chunk_id(file_id, chunk_idx),
            text=chunk_text,
            token_start=token_start,
            token_end=token_end,
            mtime=mtime,
            sha256=hashlib.sha256(chunk_text.encode()).hexdigest(),
            idx=chunk_idx,
            page_start=page_start,
            page_end=page_end,
        )
    
    def _flush_embed_buffer(self):
        """Embed and upload buffered chunks.

        If that fails, the affected files are removed from the catalog again so
        the next run retries them instead of treating them as unchanged.
        """
        if not self._embed_buffer:
            return
        chunks, self._embed_buffer = self._embed_buffer, []
        files, self._waiting_files = self._waiting_files, []
        started = time.perf_counter()
        try:
            self._embed_and_upsert(chunks, files)
        except Exception:
            fids = sorted({c.file_id for c in chunks})
            try:
                self._delete_files(fids)
            finally:
                self.stats.files_processed = max(0, self.stats.files_processed - len(fids))
                self.stats.chunks_created = max(0, self.stats.chunks_created - len(chunks))
                self.stats.errors += len(fids)
            raise
        # Each file is searchable now. Its time is its reading time plus its
        # share of this batch's embedding time.
        spent = time.perf_counter() - started
        total = max(1, len(chunks))
        for f in files:
            self._report_progress(f["path"], count=False, finished_file={
                "path": f["path"], "chunks": f["chunks"], "reused": f["reused"],
                "seconds": round(f["read_seconds"] + spent * f["chunks"] / total, 1)})

    def _embed_and_upsert(self, chunks: List[Chunk], files: Optional[List[Dict[str, Any]]] = None):
        """Embed the chunks that have no vector yet and upsert all of them to Qdrant.

        The same text is embedded once, even when several chunks (copies of a
        file, or repeated passages) share it.
        """
        if not chunks:
            return
        slots: Dict[str, int] = {}
        texts: List[str] = []
        owners: List[str] = []  # the file each text comes from, for progress
        for c in chunks:
            if c.vector is None:
                key = c.vector_key or c.text
                if key not in slots:
                    slots[key] = len(texts)
                    texts.append(c.text)
                    owners.append(c.path)
        self.stats.chunks_reused += len(chunks) - len(texts)

        embeddings: List[List[float]] = []
        if texts:
            model = self._get_model()
            batch_size = max(1, int(self.config["index"].get("embed_batch", 32)))
            normalize = self.config.get("embedding", {}).get("normalize_embeddings", True)
            for i in range(0, len(texts), batch_size):
                yield_to_queries()  # let a waiting search use the model first
                self._report_progress(owners[i], count=False, embedding={"done": i, "of": len(texts)})
                batch = model.encode(
                    texts[i:i + batch_size],
                    convert_to_tensor=False,
                    show_progress_bar=False,
                    normalize_embeddings=normalize,
                )
                embeddings.extend(batch.tolist() if hasattr(batch, "tolist") else list(batch))
        for c in chunks:
            if c.vector is None:
                c.vector = embeddings[slots[c.vector_key or c.text]]

        points = []
        for chunk in chunks:
            embedding = chunk.vector
            text_snippet = (chunk.text[:500] + "...") if len(chunk.text) > 500 else chunk.text
            points.append({
                "id": chunk.chunk_id,
                "vector": embedding,
                "payload": {
                    "path": chunk.path,
                    "file_id": chunk.file_id,
                    "chunk_id": chunk.chunk_id,
                    "idx": chunk.idx,
                    "text": text_snippet,
                },
            })
        if not self.qdrant.upsert_vectors(points):
            raise RuntimeError("Failed to write vectors to Qdrant")


def _validated_roots(roots: List[str]) -> List[str]:
    from .validation import sanitize_file_path

    valid = []
    for r in roots:
        resolved, err = sanitize_file_path(r, must_exist=True)
        if err:
            logger.warning(f"Skipping invalid root {r}: {err}")
            continue
        valid.append(str(resolved))
    if not valid:
        raise ValueError("No valid index roots provided")
    return valid


def _apply_overrides(config: Dict[str, Any], kwargs: Dict[str, Any]) -> Dict[str, Any]:
    for key, value in kwargs.items():
        if key in config.get("index", {}):
            config["index"][key] = value
    return config


def run_bfs_slice(roots: List[str], config: Dict[str, Any] = None, **kwargs) -> IndexStats:
    """Run one indexing slice over ``roots`` (resumes from the saved frontier)."""
    valid_roots = _validated_roots(roots)
    config = _apply_overrides(config or get_config(), kwargs)
    indexer = BFSIndexer(config)
    start = time.time()
    stats = indexer.run_bfs_slice(valid_roots, kwargs.get("max_items"))
    stats.duration_seconds = time.time() - start
    stats.complete = indexer.pass_complete
    _record(indexer, "bfs_slice", stats)
    return stats


def run_complete_index(roots: List[str], config: Dict[str, Any] = None,
                       progress=None, on_file=None, **kwargs) -> IndexStats:
    """Index everything under ``roots``, then prune deleted files.

    ``progress`` is an optional callback receiving the running IndexStats
    after each slice. ``on_file`` is called after each new or changed file is
    read, with {"path", "read", "indexed"} running totals for the whole run.
    """
    valid_roots = _validated_roots(roots)
    config = _apply_overrides(config or get_config(), kwargs)
    indexer = BFSIndexer(config)
    done_before = 0
    if on_file is not None:
        def _on_file(info):
            on_file({**info, "indexed": done_before + info["indexed"]})
        indexer.on_progress = _on_file
    # Start a fresh pass so every file is checked (unchanged files are cheap).
    indexer._save_frontier(None)
    per_slice = kwargs.get("max_items_per_slice") or config["daemon"].get("max_items_per_slice", 1000)

    total = IndexStats()
    start = time.time()
    while True:
        s = indexer.run_bfs_slice(valid_roots, per_slice)
        done_before += s.files_processed
        total.files_processed += s.files_processed
        total.chunks_created += s.chunks_created
        total.files_skipped += s.files_skipped
        total.files_removed += s.files_removed
        total.errors += s.errors
        total.chunks_reused += s.chunks_reused
        if progress:
            progress(total)
        if indexer.pass_complete:
            break
    total.duration_seconds = time.time() - start
    total.complete = True
    _record(indexer, "complete_index", total)
    logger.info(
        f"Indexing finished: {total.files_processed} indexed, {total.files_skipped} skipped, "
        f"{total.files_removed} removed, {total.errors} errors in {total.duration_seconds:.1f}s"
    )
    return total


def _record(indexer: BFSIndexer, operation: str, stats: IndexStats):
    try:
        indexer.catalog.insert_index_stats(
            operation=operation,
            files_processed=stats.files_processed,
            chunks_created=stats.chunks_created,
            files_skipped=stats.files_skipped,
            errors=stats.errors,
            duration_seconds=stats.duration_seconds,
        )
    except Exception as e:
        logger.debug(f"Could not record index stats: {e}")
