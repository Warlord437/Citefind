# 🏗️ Citefind Architecture Guide

This document gives a technical overview of the Citefind system for developers and AI assistants.

![Citefind drawn as a house. The reader opens your files, words and meanings are stored, the finder picks the line, the checker tests a claim, and stamped facts go into the safe](assets/draw/architecture.svg)

## System Overview

Citefind is a hybrid document search engine built with Python that combines vector similarity search with lexical (BM25) search. It uses BFS streaming indexing, concurrent processing, and modern database technologies including Qdrant and SQLite FTS5.

## Core Components

### 1. CLI Interface (`citefind/cli.py`)
- **Purpose**: Main entry point and command-line interface
- **Key Functions**:
  - `_cmd_find()`: hybrid search with vector and lexical retrieval
  - `_cmd_index()`: the BFS indexer, which can stop and resume
  - `_cmd_setup()`: installs optional parts, such as the claim check
  - `_cmd_connect()`: sets up AI apps
  - `_cmd_status()` and `_cmd_reset_db()`: show or clear the index

### 2. Search Module (`citefind/`)
The new hybrid search system with clean separation of concerns:

#### Configuration (`citefind/config.py`)
- **Purpose**: Centralized configuration management
- **Features**:
  - YAML config file support with environment variable overlays
  - Sane defaults for all parameters
  - Type conversion and validation
  - Environment-specific overrides

#### Data Contracts (`citefind/types.py`)
- **Purpose**: Type definitions for data structures
- **Key Types**:
  - `Chunk`: Document chunk with metadata
  - `SearchHit`: Search result with scoring breakdown
  - `FileMeta`: File metadata and change tracking
  - `ScoreBreakdown`: Detailed scoring components

#### Storage Layer (`citefind/storage.py`)
- **Purpose**: Dual storage system (Qdrant + SQLite)
- **Components**:
  - **QdrantStore**: Vector storage with HNSW optimization
  - **Catalog**: SQLite database with FTS5 for lexical search
  - **Features**: Batch operations, connection management, error handling
- **v1.0.1 Improvements**:
  - Auto-creates database schema on first run
  - Transaction context manager for atomic operations
  - Context manager support (`with` statement)
  - Proper connection cleanup

#### Model Loader (`citefind/model_loader.py`) - NEW in v1.0.1
- **Purpose**: Thread-safe, cached model loading
- **Features**:
  - Singleton pattern for model instance
  - Thread-safe with locks
  - Two backends: ONNX Runtime (the base install) or PyTorch (`citefind[gpu]`), picked by `embedding.backend`
  - Automatic device detection with PyTorch (MPS/CUDA/CPU)
  - Lazy loading on first use
  - Loaded once per process (a few seconds); later calls reuse it instead of reloading

#### BFS Indexer (`citefind/indexer.py`)
- **Purpose**: Level-by-level, checkpointable indexing
- **Features**:
  - Frontier-based BFS traversal
  - Robust PDF extraction pipeline (pypdfium2 → pdfminer → OCR)
  - Streaming extract → chunk → embed → upsert
  - Time and size caps for incremental processing
  - SHA256-based change detection
- **v1.0.1 Improvements**:
  - Uses cached model loader for faster embedding
  - Atomic file processing with transaction management
  - Proper PDF resource cleanup with try-finally
  - Context manager support for cleanup

#### Hybrid Retriever (`citefind/retriever.py`)
- **Purpose**: Combines vector and lexical search
- **Components**:
  - **Vector Search**: Qdrant similarity search with cosine similarity
  - **Lexical Search**: SQLite FTS5 with BM25 scoring
  - **Score Fusion**: Weighted combination with exact match boosts
  - **Deduplication**: File-level result aggregation
- **v1.0.1 Improvements**:
  - Reuses the loaded model, and caches recent query vectors
  - Context manager support for proper cleanup
  - `close()` method for explicit resource cleanup

#### Public API (`citefind/api.py`)
- **Purpose**: Clean interface for search operations
- **Features**:
  - Pagination support
  - LRU result caching
  - Configurable search parameters
  - Comprehensive result formatting

### 3. Database Schema (`citefind/schemas.sql`)
- **Purpose**: SQLite schema for catalog and FTS5
- **Tables**:
  - `files`: File metadata and change tracking
  - `chunks`: Chunk metadata and indexing
  - `chunks_fts`: FTS5 virtual table for lexical search
  - `index_stats`: Indexing performance metrics
  - `search_stats`: Search performance metrics

## Live Updates (`citefind/watcher.py`)

`LiveIndexer` keeps the index in step with the file system. It is used by
`citefind watch`, by `citefind serve --watch` and by `POST /api/watch/start`.

```
OS file events (watchdog: FSEvents / inotify / ReadDirectoryChangesW, or polling)
        │  created, modified, moved (old and new path), deleted
        ▼
pending {path: last event time}      ← debounce: wait until a burst is over
        │
        ▼  one worker thread (the only writer)
BFSIndexer.update_paths(paths, roots)
        ├─ file exists      → skip if (path, mtime, size) unchanged, else extract → chunk → embed → store
        ├─ folder exists    → walk it with the normal rules, index its files, drop entries that are gone
        ├─ path is gone     → remove the file, or everything under the folder, from Qdrant and SQLite
        └─ hidden/excluded  → ignored, or removed if it was indexed before
        │
        ▼
recent_changes feed + version counter + search cache cleared
```

Safety nets: a catch-up pass when watching starts, and a full
`run_complete_index` every `watch.rescan_minutes` (60 by default) for events the
operating system dropped. Folders added at run time (`add_root`, or indexing a
folder in the web UI while watching) are saved in `<store>/watched_folders.json`
and watched again next time.

Settings (`watch:` in config.yaml): `enabled`, `debounce_seconds`,
`rescan_minutes`, `use_polling`. `CITEFIND_WATCH_ENABLED=1` turns it on.

## Fact Engine (`citefind/engine/`)

Certified facts for people and agents: a fact is Certified only when Citefind
finds its quote in a trusted source. The full design is in
[ENGINE.md](ENGINE.md); this is how the parts fit.

```
save(text, quote, source) ─┐                 check_claims (MCP), Library (CLI planned)
                           ▼
   sources.py   DocumentSource (text rebuilt from catalog.db, with pages)
                CodeSource     (files under engine.code_roots, with lines)
                           ▼
   normalize.py + locate.py   normalise both sides (case, ligatures, quote marks,
                              dashes, hyphen breaks) → exact match on word boundaries
                              miss + claim check on → closest sentence returned
                           ▼
   core.py      gate: quote length, trusted source, agent-work rule, fingerprint
                           ▼
   claimcheck.py  differences: claim lined up with the quote's sentences
                  (always on, no model)
                  ClaimJudge: NLI model, contradiction ≥ threshold → draft
                  (engine.claim_check: contradiction, citefind[claim-check])
                           ▼
   store.py     facts.db (schema 2): facts with differences and claim_check,
                parents, events, tasks; sealed Certified rows
                           ▼
   query.py / library.py   Django-style filters, whiteboards, check on read
```

- **Check on read:** every Certified fact is checked against its source's
  version before it is returned; a changed source is searched again, and the
  claim check runs again on the new surroundings.
- **Claim check:** off by default. The differences need no model and never
  block. The model (DeBERTa-v3-large NLI, about 1.7 GB) runs on every found
  quote, skips code and text mostly outside Latin script, refuses a claim in
  another script than its source, and
  keeps a contradicted claim a draft with the swapped words in its reason.
- **Settings** (`engine:` in config.yaml): `code_roots`, `trusted_roots`,
  `min_quote_words`, `mcp_writes`, `claim_check`, `claim_check_model`,
  `claim_check_threshold`.

## Using Citefind as a Component

Citefind is meant to be the file layer that other tools, agents or an "AI
OS" build on. It offers the same index through five interfaces:

| Interface | Use it for | Entry point |
| --- | --- | --- |
| Python | Search, claim checks and agent memory in your own code | `citefind.open()` (`citefind/client.py`) |
| Python, lower level | Only the search parts | `citefind.api.SearchAPI`, `citefind.indexer.run_complete_index`, `citefind.watcher.LiveIndexer` |
| CLI with JSON | Scripts and shell pipelines | `citefind find ... --json` |
| HTTP | Other processes and languages | `citefind serve`: `/api/search`, `/api/folders`, `/api/folder-files`, `/api/file-text`, `/api/watch`, `/graphql` |
| MCP | AI assistants and agents | `citefind mcp` (`citefind/mcp_server.py`): `search_files`, `cite_sources`, `read_file`, `list_folders`, `index_status` |

The MCP server prefers a running `citefind serve` and talks to it over HTTP,
so a single process owns the embedded index and every client sees live updates.
With no server running it opens the index itself. All MCP tools are read-only,
and `read_file` only returns files that are already in the index, so an
assistant cannot use it to read arbitrary paths.

`citefind/folders.py` turns the catalog into a folder tree (files, size and file
types per folder), which feeds both the web UI's folder map and `list_folders`.

## Data Flow

### Indexing Flow
```
File Discovery → Text Extraction → Chunking → Embedding → Storage
     ↓              ↓              ↓          ↓           ↓
  BFS Walker    PDF/HTML/DOCX   Token Split  ONNX Batch  Dual Store
     ↓              ↓              ↓          ↓           ↓
  Frontier      Robust Pipeline   Overlap    Vectorize   Qdrant+SQLite
```

### Search Flow
```
Query → Embedding → Vector Search → Lexical Search → Score Fusion → Results
  ↓        ↓           ↓              ↓              ↓           ↓
Text    Vector      Qdrant         FTS5           Weighted    Paginated
Query   Embed       Similarity     BM25           Ranking     Display
```

## Hybrid Search Architecture

### Dual Retrieval System
```
Query: "machine learning algorithms"

┌─────────────────┐    ┌──────────────────┐
│ Vector Search   │    │ Lexical Search   │
│ (Semantic)      │    │ (Keyword)        │
│                 │    │                  │
│ Qdrant HNSW     │    │ SQLite FTS5      │
│ Cosine Similarity│    │ BM25 Scoring     │
│ 384-dim vectors │    │ Porter Stemming  │
└─────────────────┘    └──────────────────┘
         │                       │
         └───────────┬───────────┘
                     │
         ┌───────────────────────┐
         │ Score Fusion          │
         │                       │
         │ final = 0.45*cosine + │
         │         0.55*bm25 +   │
         │         0.20*exact +  │
         │         0.10*position │
         └───────────────────────┘
                     │
         ┌───────────────────────┐
         │ Deduplication         │
         │ (Best chunk per file) │
         └───────────────────────┘
                     │
         ┌───────────────────────┐
         │ Paginated Results     │
         │ (with snippets)       │
         └───────────────────────┘
```

### Scoring Algorithm
```python
def calculate_final_score(cosine_score, bm25_score, exact_match, position_bonus):
    """Calculate hybrid score with multiple factors."""
    return (
        0.45 * cosine_score +      # Semantic similarity
        0.55 * bm25_score +        # Keyword relevance  
        0.20 * exact_match +       # Exact match boost
        0.10 * position_bonus      # Early position bonus
    )
```

## BFS Streaming Indexer

### Level-by-Level Processing
```
Level 0: ~/Documents
├── Level 1: ~/Documents/Projects
├── Level 1: ~/Documents/Work
└── Level 1: ~/Documents/Personal

Level 1: ~/Documents/Projects
├── Level 2: ~/Documents/Projects/ai-search
├── Level 2: ~/Documents/Projects/web-app
└── Level 2: ~/Documents/Projects/mobile

Level 2: [Process all files in this level]
├── Extract text from files
├── Chunk documents (180 words, 30 overlap, sized to the model)
├── Generate embeddings (32 per batch, index.embed_batch)
└── Upsert to storage (2000 per batch, index.upsert_batch)
```

### Checkpointing System
```json
{
  "queue": ["/path/to/level2/dir1", "/path/to/level2/dir2"],
  "seen": {
    "device1:inode1": true,
    "device2:inode2": true
  },
  "level": 2,
  "processed_count": 150,
  "last_checkpoint": "2024-01-15T10:30:00Z"
}
```

## File Type Support Matrix

| Format | Extension | Parser Pipeline | Dependencies | Performance |
|--------|-----------|----------------|--------------|-------------|
| Text | `.txt`, `.md` | Native | None | Fast |
| PDF | `.pdf` | pypdfium2 → pdfminer.six → OCR | pypdfium2, pdfminer.six, tesseract | Medium |
| Word | `.docx`, `.doc` | python-docx | python-docx | Medium |
| HTML | `.html`, `.htm` | BeautifulSoup + lxml | beautifulsoup4, lxml | Fast |
| Code | `.py`, `.js`, etc. | Native | None | Fast |
| Images | `.png`, `.jpg`, etc. | Tesseract OCR | pytesseract, Pillow | Slow |

### Robust PDF Pipeline
```python
def extract_pdf_text(path: Path, ocr_enabled: bool = False) -> str:
    """Robust PDF extraction with multiple fallbacks."""
    try:
        # Primary: pypdfium2 (fastest)
        return extract_with_pypdfium2(path)
    except Exception:
        try:
            # Fallback: pdfminer.six (more robust)
            return extract_with_pdfminer(path)
        except Exception:
            if ocr_enabled:
                # Last resort: OCR (slowest but most comprehensive)
                return extract_with_ocr(path)
            return ""
```

## Configuration System

### Environment Variables
Each one overrides the matching setting in `config.yaml`.
```bash
CITEFIND_HOME=~/.citefind        # where the index and config live
CITEFIND_CONFIG=/path/to/config.yaml
CITEFIND_STORE_PATH=~/.citefind/store
CITEFIND_QDRANT_MODE=auto                    # auto | server | embedded
CITEFIND_QDRANT_URL=http://localhost:6333
CITEFIND_QDRANT_COLLECTION=local_agent_vectors
CITEFIND_EMBEDDING_MODEL=sentence-transformers/all-MiniLM-L6-v2
CITEFIND_EMBEDDING_DEVICE=auto               # auto | mps | cuda | cpu
CITEFIND_INDEX_MAX_TOKENS=180                # words per chunk
CITEFIND_INDEX_OCR_ENABLED=false
CITEFIND_INDEX_OCR_BACKEND=tesseract
CITEFIND_INDEX_OCR_PATHS=
CITEFIND_SEARCH_TIMEOUT=2.5
CITEFIND_SEARCH_BM25_WEIGHT=0.55
CITEFIND_SEARCH_COSINE_WEIGHT=0.45
CITEFIND_WATCH_ENABLED=false
CITEFIND_ZOTERO_DIR=~/Zotero                 # Zotero data folder for paper details
CITEFIND_API_KEY=                            # protects the memory API when set
```

### Config File (`config.yaml`)
[`config.yaml.example`](../config.yaml.example) lists every option with its
default and a short note. The ones that matter most:
```yaml
index:
  max_tokens: 180      # words per chunk, capped to what the model reads
  overlap: 30
  embed_batch: 32
  upsert_batch: 2000
  max_pdf_pages: 500

search:
  top_k: 50
  bm25_weight: 0.55
  cosine_weight: 0.45

embedding:
  model: sentence-transformers/all-MiniLM-L6-v2
  max_seq_tokens: 256  # word pieces the model reads

qdrant:
  mode: auto           # server if it answers, otherwise embedded storage
```

## Performance Characteristics

These are the numbers we have measured. Anything not listed here has not
been measured, so it is left out rather than guessed.

| What | Measured | Setup |
| --- | --- | --- |
| Warm search | about 20 ms | 25,000 files, 58,000 chunks, embedded mode |
| Vector search in memory | about 3 ms | same index, numpy over 58,000 vectors |
| Vector search in embedded Qdrant | 80 to 170 ms | same index, before the in-memory search was added |
| Search while indexing runs | under 0.1 s | same index |

Indexing speed depends mostly on the mix of files: PDFs and OCR are much
slower than text. The `index_stats` table keeps the file count and time of
each of your own indexing runs.

### Limits we know about
- **Chunk size**: the default model reads about 256 word pieces, so chunks
  hold about 180 words. Use a model with a longer window to change this.
- **Vector dimensions**: 384, set by the default model.
- **Index size**: the largest index we have tried is the one above
  (25,000 files). Larger indexes should work but have not been tested.
- **PDFs**: the first 500 pages of each file are read
  (`index.max_pdf_pages`).

## Error Handling

### Graceful Degradation
1. **Qdrant server not running**: with `qdrant.mode: auto`, vectors are stored
   in embedded storage on disk instead
2. **PDF parsing failures**: the next extractor in the pipeline is tried
3. **Embedding model missing**: indexing stops with a message that says how to
   install it; search returns no results rather than wrong ones
4. **File access errors**: the file is skipped and indexing continues

### Robust PDF Pipeline
```python
def extract_pdf_with_fallbacks(path: Path) -> str:
    """Try multiple PDF extraction methods."""
    methods = [
        ("pypdfium2", extract_with_pypdfium2),
        ("pdfminer", extract_with_pdfminer),
        ("ocr", extract_with_ocr)
    ]
    
    for method_name, method_func in methods:
        try:
            result = method_func(path)
            if result.strip():
                logger.info(f"PDF extraction successful with {method_name}")
                return result
        except Exception as e:
            logger.debug(f"PDF extraction failed with {method_name}: {e}")
            continue
    
    logger.warning(f"All PDF extraction methods failed for {path}")
    return ""
```

## Security Considerations

### File Access
- **User Permissions**: Respects filesystem permissions
- **Path Traversal**: Prevents directory traversal attacks
- **Sensitive Files**: Excludes system directories and temporary files
- **Content Filtering**: No automatic content filtering (user responsibility)

### Data Storage
- **Local Storage**: All data stays on local machine
- **Encryption**: Not implemented (filesystem-level encryption recommended)
- **Access Control**: Inherits from filesystem permissions
- **Data Retention**: Manual cleanup with `reset-db` command

## Extension Points

### Custom File Types
```python
# In citefind/indexer.py
def _extract_text_from_file(path: Path, ocr_enabled: bool = False) -> str:
    """Add support for new file formats."""
    suffix = path.suffix.lower()
    
    if suffix == ".custom":
        return _extract_custom_format(path)
    # ... existing parsers
```

### Custom Embedding Models
```python
# In citefind/retriever.py
def embed_query(text: str) -> np.ndarray:
    """Use different embedding models."""
    model = SentenceTransformer("your-model-name", device=device)
    return model.encode([text])[0]
```

### Custom Scoring
```python
# In citefind/retriever.py
def merge_and_score(query: str, vec_cands: dict, lex_cands: dict) -> list:
    """Implement custom scoring logic."""
    # Custom scoring algorithm
    return scored_results
```

## Deployment Options

### Local Development
```bash
# Start Qdrant server
docker compose up -d   # optional: only needed for a Qdrant server

# Index documents
citefind index ~/Documents

# Search
citefind find "query"
```

### Docker Deployment
```bash
# Full stack with Docker Compose
docker compose up -d   # optional: only needed for a Qdrant server
```

### Running it for other programs
`citefind serve` starts the web UI and the HTTP API on your machine. It is
meant for one person's files on one machine. Put it behind your own
authentication before you expose it on a network.

## Monitoring and Observability

### Built-in Records
- **Indexing runs**: files processed, chunks created, errors (`index_stats`)
- **Searches**: query time and result counts (`search_stats`)
- **Database counts**: files, chunks and text rows (`db_stats`)

### Database Tables for Monitoring
```sql
-- Indexing performance
SELECT * FROM index_stats ORDER BY timestamp DESC LIMIT 10;

-- Search performance  
SELECT * FROM search_stats ORDER BY timestamp DESC LIMIT 10;

-- File and chunk counts
SELECT * FROM file_chunk_counts;
```

## 🎯 Current Implementation Status

### ✅ Working today
- **BFS Streaming Indexer**: Level-by-level, checkpointable indexing
- **Hybrid Search**: Vector (Qdrant) + Lexical (SQLite FTS5) search
- **Dual Storage**: Qdrant for vectors + SQLite for metadata and FTS
- **Multi-Format Support**: PDF, DOCX, HTML, Markdown, Code, Images (OCR)
- **Robust PDF Pipeline**: pypdfium2 → pdfminer.six → OCR fallback
- **Search model on ONNX Runtime**, or on a GPU through PyTorch with `citefind[gpu]`
- **Batch Processing**: 32 texts per embedding batch, 2000 vectors per upsert
- **Smart Cataloging**: SHA256-based change detection
- **CLI Interface**: `index`, `find`, `serve`, `mcp`, `setup`, `connect` and more
- **Score Fusion**: BM25 + cosine + exact match + position bonuses
- **LRU Caching**: Fast repeated searches

### 🚧 Not Yet Implemented (Roadmap)

#### Phase 2: Enhanced Search & UX (Next Priority)
- **LLM Integration**: Question answering with context retrieval
- **Advanced Filters**: Date, file type, size filters
- **Boolean Queries**: AND, OR, NOT operators
- **Search History**: Track and reuse searches
- **Improved Ranking**: ML-based relevance scoring

#### Phase 3: Automation & Real-time
- ✅ **File System Watcher**: Real-time indexing of changes (`citefind watch`, `serve --watch`)
- **Auto-Indexing Daemon**: Background indexing with idle detection
- **Incremental Updates**: Re-index only changed portions
- **Root Scanning**: Safe system-wide indexing with exclusions
- **Smart Scheduling**: Load-aware indexing

#### Phase 4: Interfaces & APIs
- ✅ **MCP Server**: Search and read files from AI assistants (`citefind mcp`)
- ✅ **Web UI**: Browser-based search interface (`citefind serve`)
- ✅ **REST API**: HTTP endpoints for integrations
- ✅ **GraphQL API**: `/graphql`
- **Browser Extension**: Quick search from browser
- **Mobile App**: iOS/Android apps

#### Phase 5: Advanced Features
- **Multi-Language Support**: Multiple language embeddings
- **Custom Models**: Domain-specific embedding models
- **Distributed Processing**: Multi-machine indexing
- **Vector Quantization**: Compressed storage
- **Semantic Caching**: Cache similar queries
- **Plugin System**: Extensible parser architecture

#### Phase 6: Enterprise Features
- **User Authentication**: Multi-user support
- **Team Collaboration**: Shared indexes
- **Audit Logging**: Operation tracking
- **Encryption**: Data security
- **Cloud Backup**: Automatic backups
- **Monitoring Dashboard**: Prometheus/Grafana

### 🐛 Known Limitations
1. **Single-threaded BFS**: Sequential level processing (future: parallel)
2. **Large PDFs**: only the first 500 pages are read, and big PDFs use a lot of memory while they are read
3. **OCR Speed**: Image OCR is slow
4. **No LLM Q&A**: search returns quotes and citations, and answering is left to the AI that calls it
5. **No Root Scanning**: Safety features incomplete

### Performance Improvements (Future)
- **Parallel BFS**: Process multiple levels simultaneously
- **GPU Clusters**: Multi-GPU embedding generation
- **Streaming**: Real-time document processing
- **Advanced Caching**: Intelligent result caching with invalidation
- **Compression**: Vector quantization for storage efficiency
- **Database Sharding**: Horizontal scaling for massive datasets

## 📊 Measuring It Yourself

The performance table above lists what has been measured so far. To measure
on your own files, index a folder and search from the web UI
(`citefind serve`), which shows each search's time in milliseconds;
`/api/search` returns it as `search_time` in seconds. The `index_stats` and
`search_stats` tables keep the time of every indexing run and search. A
repeatable search quality score is planned so changes can be compared on the
same questions.
