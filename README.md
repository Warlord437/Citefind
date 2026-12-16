# Local-Agent: search your own files by meaning

Local-Agent indexes the documents on your computer and lets you search them by
what they are about, not just by exact words. It combines semantic search
(sentence embeddings) with classic keyword search (SQLite FTS5 / BM25), so a
query like `tax receipts from the move` can find the right PDF even if it never
uses those words, while exact names and numbers still match.

Everything runs locally. Your files and the index never leave your machine.

[![CI](https://github.com/Warlord437/Context-Based-File-Search/actions/workflows/ci.yml/badge.svg)](https://github.com/Warlord437/Context-Based-File-Search/actions/workflows/ci.yml)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

![Search results showing local PDF files with match scores and Open buttons](assets/search-results-local-files.png)

## Features

- **Hybrid search**: vector similarity and BM25 keyword scores merged into one
  ranking, with phrase, case-sensitive, file type and folder filters.
- **Documents it reads**: PDF, Word (`.docx`), HTML, Markdown, plain text and
  RTF out of the box. Other text formats (code, CSV, JSON...) can be added in
  config. Images via optional OCR.
- **Incremental indexing**: running `index` again skips unchanged files, updates
  changed ones and drops deleted ones.
- **No server needed**: vectors are stored on disk by an embedded Qdrant. If you
  already run a Qdrant server, it is used automatically.
- **Web UI** with a 3D map of your indexed files, plus a GraphQL endpoint for
  index and search metrics.
- **Browser bookmarks and history** (Chrome, Firefox) can be indexed too.

## Quick start

You need Python 3.10 or newer.

```bash
git clone https://github.com/Warlord437/Context-Based-File-Search.git
cd Context-Based-File-Search
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e .
```

Or run `./install.sh`, which does the same in its own virtual environment and
links a `local-agent` command into `~/.local/bin`.

Then index a folder and search it:

```bash
local-agent index ~/Documents
local-agent find "quarterly budget review"
```

The first run downloads the embedding model (`all-MiniLM-L6-v2`, about 90 MB)
from Hugging Face. After that everything works offline.

Start the web UI:

```bash
local-agent serve
# open http://127.0.0.1:8000
```

## Usage

```bash
# Index one or more folders (default: index.paths from your config)
local-agent index ~/Documents ~/Notes
local-agent index ~/Projects --allow md,txt,py      # choose file types
local-agent index ~/Scans --ocr                     # also read text in images

# Search
local-agent find "rental agreement deposit"
local-agent find "Project Falcon" --exact           # the phrase must appear
local-agent find "invoice" --file-type pdf --path-contains /Work/
local-agent find "meeting notes" --per-file 3 --per-page 20 --page 2
local-agent find "travel" --json                    # machine-readable output

# Everything else
local-agent status                 # where the index lives and how big it is
local-agent serve --port 8080      # web UI
local-agent index-browser          # Chrome and Firefox bookmarks + history
local-agent daemon --startup-index --idle-updates --interval 30
local-agent reset-db               # delete the index (asks first; -y to skip)
```

Put `-v` (or `-vv`) before the command for more logging, and
`--config path/to/config.yaml` to use a specific config file.

## Configuration

Every setting has a default, so a config file is optional. To change
something, copy [`config.yaml.example`](config.yaml.example) to one of these
places (the first one found wins):

1. the path given with `--config`
2. `$LOCAL_AGENT_CONFIG`
3. `./config.yaml` in the folder you run the command from
4. `~/.local-agent/config.yaml`

Relative paths inside the file are resolved from the file's folder. The index is
stored in `store/` next to the config file, or in `~/.local-agent/store` when
there is no config file.

The settings people change most:

| Setting | Default | What it does |
| --- | --- | --- |
| `index.paths` | `[~/Documents]` | Folders `local-agent index` uses when you don't name any |
| `index.allow_exts` | pdf, docx, html, md, txt, rtf | File types to index |
| `index.exclude_patterns` | `node_modules`, `.git`, hidden folders... | Globs matched inside each indexed folder |
| `index.max_file_size_mb` | `50` | Bigger files are skipped |
| `search.bm25_weight` / `cosine_weight` | `0.55` / `0.45` | Balance between keyword and semantic scores |
| `search.min_score_threshold` | `0.08` | Hide weak matches |
| `qdrant.mode` | `auto` | `auto`, `server` or `embedded` |
| `embedding.model` | `all-MiniLM-L6-v2` | Any sentence-transformers model (re-index after changing) |
| `web.host` / `web.port` | `127.0.0.1` / `8000` | Where the web UI listens |

Environment variables override the file. The most useful ones:
`LA_STORE_PATH`, `LA_QDRANT_MODE`, `LA_QDRANT_URL`, `LA_EMBEDDING_MODEL`,
`LA_INDEX_OCR_ENABLED`, `LA_SEARCH_BM25_WEIGHT`, `LA_SEARCH_COSINE_WEIGHT`.
`LOCAL_AGENT_HOME` moves the per-user folder away from `~/.local-agent`.

## Optional extras

Install with `pip install -e ".[extra1,extra2]"`.

| Extra | Adds |
| --- | --- |
| `ocr` | Text from images with Tesseract (also install the `tesseract` program) |
| `pymupdf` | Faster PDF parsing with PyMuPDF (AGPL licensed, so it is opt-in) |
| `rtf` | Better RTF parsing with `striprtf` |
| `synonyms` | Query expansion with WordNet (`find --expand`) |
| `ai-labels` | Names for clusters in the 3D view from a local Ollama model |
| `dev` | pytest, httpx and ruff for development |

For GPU OCR backends (PaddleOCR, EasyOCR) see `requirements-ocr-ai.txt`.

## Using a Qdrant server or Docker

You don't need either. If you want a standalone Qdrant server, for example for
a very large index or to index and serve at the same time:

```bash
docker compose up -d          # starts Qdrant on 127.0.0.1:6333
local-agent status            # vector store: server ...
```

With `qdrant.mode: auto` (the default) Local-Agent uses the server when it
answers and embedded storage when it doesn't. The two keep separate data, so
index again after switching.

To run Local-Agent itself in a container, see the comments at the top of the
[`Dockerfile`](Dockerfile).

## How it works

1. **Walk** the folders breadth first, skipping excluded and hidden folders.
   Progress is saved, so a big first index can be interrupted and resumed.
2. **Extract** text (pypdfium2 or pdfminer for PDFs, python-docx,
   BeautifulSoup, optional OCR) and split it into overlapping chunks.
3. **Store** each chunk twice: as a vector in Qdrant and as text in an SQLite
   FTS5 table. A catalog table tracks each file's size and modification time.
4. **Search** both indexes, normalise the scores, merge them (weighted sum or
   reciprocal rank fusion), add small boosts for exact phrases and early
   matches, then keep the best chunk per file.

More detail in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

![3D force-directed graph of indexed files](assets/visualization-3d-graph.png)

## Web UI and API

`local-agent serve` starts a FastAPI app on `127.0.0.1:8000`:

- `/` search page, folder indexing and the 3D file map
- `POST /api/search`, `POST /api/index`, `GET /api/status` JSON API
  (interactive docs at `/docs`)
- `/graphql` metrics: index runs, search latency, top queries, file types

The web UI has no login. Keep it on localhost unless you put your own
authentication in front of it. See [SECURITY.md](SECURITY.md).

## Limitations

- With embedded storage only one process can open the index at a time. Stop the
  web UI before indexing from the command line, or run a Qdrant server.
- Indexing from the web UI runs inside the request, so very large folders are
  better indexed with `local-agent index`.
- Old Word `.doc`, spreadsheets and slides are not parsed yet.
- Scanned PDFs need OCR, which is slow and off by default.
- The default embedding model is English-focused. Multilingual models work but
  need a fresh index and a matching `qdrant.dim`.

## Troubleshooting

- **"Could not load the embedding model"**: the first run needs internet access
  to download the model. Behind a proxy, set `HTTPS_PROXY`, or download the
  model once and point `embedding.model` at the local folder.
- **"The embedded vector store ... is in use by another local-agent process"**:
  the web UI or daemon has the index open. Stop it, or use a Qdrant server.
- **A folder isn't indexed**: check `index.exclude_patterns` and
  `index.allow_exts`, and run with `-vv` to see why files are skipped.
- **Odd results after changing the model**: run `local-agent reset-db` and
  index again.

## Contributing

Issues and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md)
for setup and how to run the tests. Release notes are in
[CHANGELOG.md](CHANGELOG.md).

## License

[MIT](LICENSE)
