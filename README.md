<p align="center">
  <img src="assets/banner.svg" alt="Local-Agent: search your own files by meaning, not just keywords. Private, runs offline on your computer, free and open source." width="100%">
</p>

<p align="center">
  <a href="https://github.com/Warlord437/Context-Based-File-Search/actions/workflows/ci.yml"><img src="https://github.com/Warlord437/Context-Based-File-Search/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <img src="https://img.shields.io/badge/python-3.10%2B-blue" alt="Python 3.10+">
  <img src="https://img.shields.io/badge/license-MIT-green" alt="License: MIT">
  <img src="https://img.shields.io/badge/runs-100%25%20local-6d5efc" alt="Runs 100% local">
</p>

<p align="center">
  <a href="#try-it-in-a-minute">Try it</a> ·
  <a href="#why-local-agent">Why</a> ·
  <a href="#features">Features</a> ·
  <a href="#usage">Usage</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="CONTRIBUTING.md">Contribute</a>
</p>

You know the file is somewhere on your laptop. You remember what it was about,
not what you called it. Local-Agent reads your documents and lets you ask for
them the way you would ask a person: `when is my rent due`, `what did the
doctor say about my blood pressure`, `notes from the offsite`.

It combines semantic search (sentence embeddings) with classic keyword search
(SQLite FTS5 / BM25), so it finds files by meaning while exact names, numbers
and phrases still match. It runs entirely on your computer, with no account and
no cloud service.

![Search results showing local PDF files with match scores and Open buttons](assets/search-results-local-files.png)

## Try it in a minute

You need Python 3.10 or newer.

```bash
git clone https://github.com/Warlord437/Context-Based-File-Search.git
cd Context-Based-File-Search
python3 -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e .
local-agent demo
```

`local-agent demo` copies eight short sample files (a lease, a doctor's visit,
a trip plan, a budget, a recipe and so on) into `~/.local-agent/demo`, indexes
them into a separate demo index, and asks questions that mostly avoid the
files' own words:

| The demo asks | The file it should find |
| --- | --- |
| when is my rent due and what if I pay late | `apartment-lease.md` |
| what did the doctor tell me about my blood pressure | `cardiology-visit.txt` |
| temples and cherry blossoms vacation | `japan-trip-itinerary.md` |
| are we overspending on ads this quarter | `q3-marketing-budget.txt` |
| how to bake bread at home | `sourdough-recipe.md` |
| who is responsible for the database work | `team-offsite-notes.html` |
| how much will covering my car cost next year | `car-insurance-renewal.txt` |

It prints the best match and its score for each question, then tells you how
many found the right file first. Your own index is never touched.

```bash
local-agent demo --query "plants are turning yellow"   # ask the samples your own question
local-agent demo --serve                                # open the web UI on the samples
```

The first run downloads the embedding model (`all-MiniLM-L6-v2`, about 90 MB)
from Hugging Face. After that everything works offline.

## Why Local-Agent

| | Finds files by meaning | Exact words and names | Your files stay on your computer | Works offline | Free and open source |
| --- | :---: | :---: | :---: | :---: | :---: |
| **Local-Agent** | yes | yes | yes | yes | yes |
| Spotlight / Windows Search | limited [1] | yes | yes | yes | built in, closed |
| grep / ripgrep | no | yes | yes | yes | yes |
| Cloud AI assistants with file upload | yes | partly | no | no | usually not |

[1] Recent macOS versions and Windows on Copilot+ PCs add some natural-language
search, tied to that system and its own indexing rules.

Local-Agent is a good fit when you have years of PDFs, notes and Word files,
you search them by topic more than by file name, and you would rather not
upload them anywhere.

### Privacy

- Your files, their text and the index stay in folders on your computer
  (`~/.local-agent` by default). Nothing is sent anywhere and there is no
  telemetry.
- The only download is the embedding model on first run. The web UI also loads
  its fonts and the 3D graph library from public CDNs; the command line does
  not.
- The web UI listens on `127.0.0.1` only, has no login, and refuses requests
  for other host names. See [SECURITY.md](SECURITY.md).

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

Install as in [Try it in a minute](#try-it-in-a-minute), or run `./install.sh`,
which sets up its own virtual environment and links a `local-agent` command into
`~/.local/bin`.

Then index your own folders and search them:

```bash
local-agent index ~/Documents
local-agent find "quarterly budget review"
```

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
local-agent demo                   # try it on bundled sample files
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

## Roadmap and help wanted

These are the next things that would make Local-Agent better. Pull requests
are welcome, and the [issue tracker](https://github.com/Warlord437/Context-Based-File-Search/issues)
is the place to suggest more.

- Index in the background from the web UI, with progress.
- Read spreadsheets, slides and old `.doc` files.
- Ship the web UI's fonts and 3D library with the package, so it works fully offline.
- A packaged release on PyPI, so `pip install local-agent` works without cloning.
- A menu bar or tray app for macOS and Windows.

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
