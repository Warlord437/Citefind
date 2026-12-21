# Using Citefind

Install steps are in [INSTALL.md](INSTALL.md). Connecting AI assistants and agents is in [AI.md](AI.md), and papers, Zotero and the search quality score are in [RESEARCH.md](RESEARCH.md).

## The sample demo

`citefind demo` copies eight short sample files (a lease, a doctor's visit,
a trip plan, a budget, a recipe and so on) into `~/.citefind/demo`, indexes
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
citefind demo --query "plants are turning yellow"   # ask the samples your own question
citefind demo --serve                                # open the web UI on the samples
```

## Commands

```bash
# Index one or more folders (default: index.paths from your config)
citefind index ~/Documents ~/Notes
citefind index ~/Projects --allow md,txt,py      # choose file types
citefind index ~/Scans --ocr                     # also read text in images

# Search
citefind find "rental agreement deposit"
citefind find "Project Falcon" --exact           # the phrase must appear
citefind find "invoice" --file-type pdf --path-contains /Work/
citefind find "meeting notes" --per-file 3 --per-page 20 --page 2
citefind find "travel" --json                    # machine-readable output

# Keep the index up to date as files change
citefind serve --watch          # web UI with live updates
citefind watch ~/Documents      # live updates without the web UI

# Let AI assistants search your files (see AI.md)
citefind mcp

# Everything else
citefind status                 # where the index lives and how big it is
citefind serve --port 8080      # web UI
citefind index-browser          # Chrome and Firefox bookmarks + history
citefind daemon --startup-index --idle-updates --interval 30
citefind reset-db               # delete the index (asks first; -y to skip)
citefind zotero                 # index your Zotero library's PDFs (see RESEARCH.md)
citefind demo                   # try it on bundled sample files
citefind demo --papers          # try it on sample research papers
citefind eval                   # score search quality (see RESEARCH.md)
```

Put `-v` (or `-vv`) before the command for more logging, and
`--config path/to/config.yaml` to use a specific config file.

## Live updates: new and changed files

Start the web UI with `--watch`, or run `citefind watch` on its own, and the
index follows your folders as they change:

```bash
citefind serve --watch                    # web UI; you add files and folders there
citefind watch ~/Documents ~/Downloads    # watch these, without the web UI
```

`serve --watch` starts empty and reads nothing on its own. Type the path of a
file or a folder in the box under the search bar and press Index: it is
indexed, and kept up to date from then on while the server runs.

Folders you indexed before (in an earlier session, with `citefind index`, or
from `index.paths` in your config file) stay searchable, but they are not read
again or watched until you add them. The web UI lists them under the box with
their file counts, so adding one again is a click. That pass skips every file
whose size and modified time did not change, so it only reads what is new or
changed. `citefind watch` with no folders named watches these same folders.

The first pass over a folder reads every document once, so on a large folder it
takes a while. A progress bar under the box shows how many files have been read
and are searchable, how far the current batch of search vectors has got, and the
last few files finished with how long each took. The terminal prints the same
every few seconds, a line for each file that took two seconds or more, and a
summary when the index is up to date. Text that is already in the index, such as
a copied folder or the unchanged pages of an edited PDF, is not embedded again. Search works
during the pass and finds files as they are added. Later starts skip files whose
size and modified time did not change.

What happens when a file appears:

1. **The operating system tells us.** File events come from FSEvents on macOS,
   inotify on Linux and ReadDirectoryChangesW on Windows (through `watchdog`),
   so nothing is polled. Use `--polling` for network drives that send no events.
2. **We wait for the burst to end.** Events are collected for a couple of
   seconds (`watch.debounce_seconds`), so a download or a save in several steps
   is read once, when it is finished.
3. **Only what changed is touched.** A new or changed file is read with the
   parser for its type (PDF, Word, HTML, Markdown, text, RTF, OCR for images),
   split into chunks, embedded and stored. A file whose size and modified time
   did not change is skipped. A new folder is walked with the same rules as a
   full index, so hidden and excluded folders stay out.
4. **Deletes and moves are cleaned up.** A deleted file, or everything under a
   deleted folder, is removed from both the vector and keyword index. A move is
   a delete of the old path and an add of the new one.
5. **A safety net catches the rest.** Watching starts with a quick catch-up pass
   for changes made while it was off, and a full rescan runs every hour
   (`watch.rescan_minutes`), in case the operating system dropped events, for
   example after sleep.

All writes happen on one background thread, so searches keep working while
files are indexed. Folders you index from the web UI are remembered and
watched from then on.

## Folder map

The web UI opens on **Folders**: every indexed folder is a block, sized by how
many files it holds and colored by its most common file type. Click a block to
zoom in, use the path above the map to go back, and see the files in the
folder on the right. With live updates on, new, changed and deleted files show
up in the feed next to the map, and the map redraws itself.

![Folder map with live updates](../assets/folder-map.png)

The same tree is available as JSON from `GET /api/folders` and to AI tools
through MCP.

## Web UI and API

`citefind serve` starts a FastAPI app on `127.0.0.1:8000`:

- `/` search page, folder indexing, the folder map and the 3D file map
- `POST /api/search`, `POST /api/index`, `GET /api/status` JSON API
  (interactive docs at `/docs`)
- `GET /api/folders`, `GET /api/folder-files`, `GET /api/file-text` for the
  folder tree and file text
- `GET /api/watch`, `POST /api/watch/start`, `POST /api/watch/stop` for live
  updates
- `/graphql` metrics: index runs, search latency, top queries, file types

The web UI has no login for requests from your own computer. Requests from
other machines need the API key (`memory.api_key` or `CITEFIND_API_KEY`) and
are refused when none is set. See [SECURITY.md](../SECURITY.md).

## Configuration

Every setting has a default, so a config file is optional. To change
something, copy [`config.yaml.example`](../config.yaml.example) to one of these
places (the first one found wins):

1. the path given with `--config`
2. `$CITEFIND_CONFIG`
3. `./config.yaml` in the folder you run the command from
4. `~/.citefind/config.yaml`

Relative paths inside the file are resolved from the file's folder. The index is
stored in `store/` next to the config file, or in `~/.citefind/store` when
there is no config file.

The settings people change most:

| Setting | Default | What it does |
| --- | --- | --- |
| `index.paths` | `[~/Documents]` | Folders `citefind index` uses when you don't name any. Watched only when set in your config file or already indexed |
| `index.allow_exts` | pdf, docx, html, md, txt, rtf | File types to index |
| `index.exclude_patterns` | `node_modules`, `.git`, hidden folders... | Globs matched inside each indexed folder |
| `index.max_file_size_mb` | `50` | Bigger files are skipped |
| `search.bm25_weight` / `cosine_weight` | `0.55` / `0.45` | Balance between keyword and semantic scores |
| `search.min_score_threshold` | `0.08` | Hide weak matches |
| `qdrant.mode` | `auto` | `auto`, `server` or `embedded` |
| `embedding.model` | `all-MiniLM-L6-v2` | `multilingual` for Bengali, Hindi and about 100 other languages, or any sentence-transformers model. See [Other languages](#other-languages) |
| `index.ocr_languages` | `eng` | Languages OCR reads, such as `eng+ben+hin` |
| `web.host` / `web.port` | `127.0.0.1` / `8000` | Where the web UI listens |
| `zotero.data_dir` | `~/Zotero` | Zotero library to read paper details from (`zotero.enabled: false` turns it off) |

Environment variables override the file. The most useful ones:
`CITEFIND_STORE_PATH`, `CITEFIND_QDRANT_MODE`, `CITEFIND_QDRANT_URL`,
`CITEFIND_EMBEDDING_MODEL`, `CITEFIND_INDEX_OCR_ENABLED`, `CITEFIND_INDEX_OCR_LANGUAGES`,
`CITEFIND_SEARCH_BM25_WEIGHT`, `CITEFIND_SEARCH_COSINE_WEIGHT`.
`CITEFIND_HOME` moves the per-user folder away from `~/.citefind`.

## Other languages

Citefind reads files in any language, and keyword search, quotes, citations
and the fact engine work in any script, including Bengali (বাংলা), Hindi
(हिंदी) and other Indic languages, where the danda (।) ends a sentence.

Search by meaning uses an English model by default. For files in other
languages, or English questions about them, switch to the multilingual model:

```yaml
embedding:
  model: multilingual   # intfloat/multilingual-e5-small, about 100 languages
```

or set `CITEFIND_EMBEDDING_MODEL=multilingual`. Its vectors have the same size
as the default model's, so `qdrant.dim` stays 384. The model is about 470 MB
(the default is about 90 MB) and indexing takes about twice as long. After
the change, the next `citefind index` (or `serve --watch`) embeds every file
again; until a file has been indexed with the new model, the fact engine
waits for it. `citefind eval --set languages` scores questions in Bengali,
Hindi and English.

Other models work too: give their sentence-transformers name. E5 models get
the `query: ` and `passage: ` text they expect; set
`embedding.query_prefix` and `embedding.passage_prefix` for a model that
needs something else.

For scanned pages and images, OCR reads English unless you add languages,
with their Tesseract language packs installed:

```yaml
index:
  ocr_enabled: true
  ocr_languages: eng+ben+hin
```

## Optional extras

Install with `pip install "citefind[extra1,extra2]"`.

| Extra | Adds |
| --- | --- |
| `ocr` | Text from images with Tesseract (also install the `tesseract` program) |
| `pymupdf` | Faster PDF parsing with PyMuPDF (AGPL licensed, so it is opt-in) |
| `rtf` | Better RTF parsing with `striprtf` |
| `synonyms` | Query expansion with WordNet (`find --expand`) |
| `ai-labels` | Names for clusters in the 3D view from a local Ollama model |
| `paddleocr`, `easyocr` | Faster OCR on a GPU; choose it with `index.ocr_backend` |
| `dev` | pytest, httpx and ruff for development |

## Using a Qdrant server or Docker

You don't need either. If you want a standalone Qdrant server, for example for
a very large index or to index and serve at the same time:

```bash
docker compose up -d          # starts Qdrant on 127.0.0.1:6333
citefind status            # vector store: server ...
```

With `qdrant.mode: auto` (the default) Citefind uses the server when it
answers and embedded storage when it doesn't. The two keep separate data, so
index again after switching.

To run Citefind itself in a container, see the comments at the top of the
[`Dockerfile`](../Dockerfile).

## Limitations

- With embedded storage only one process can open the index at a time. Stop the
  web UI before indexing from the command line, or run a Qdrant server.
- Without live updates on, indexing from the web UI runs inside the request,
  so very large folders are better indexed with `citefind index` or with
  `serve --watch`, which indexes in the background.
- `citefind watch` and the MCP server open the index themselves when no web
  UI is running, so with embedded storage run either `serve --watch` (and MCP
  goes through it) or `watch`, not both.
- Old Word `.doc`, spreadsheets and slides are not parsed yet.
- Scanned PDFs need OCR, which is slow and off by default.
- The default embedding model is English-focused; set `embedding.model:
  multilingual` for other languages (see [Other languages](#other-languages)).
  A model with another vector size also needs a matching `qdrant.dim` and
  `citefind reset-db`.

## Troubleshooting

- **"Could not load the embedding model"**: the first run needs internet access
  to download the model. Behind a proxy, set `HTTPS_PROXY`, or download the
  model once and point `embedding.model` at the local folder.
- **"The embedded vector store ... is in use by another citefind process"**:
  the web UI or daemon has the index open. Stop it, or use a Qdrant server.
- **A folder isn't indexed**: check `index.exclude_patterns` and
  `index.allow_exts`, and run with `-vv` to see why files are skipped.
- **Odd results after changing the model**: run `citefind reset-db` and
  index again.
- **Searches feel slow**: the status line above the results shows how long the
  search took on the server. The first start after upgrading converts the index
  once (a minute on a large index). With a very large index (several hundred
  thousand chunks), a Qdrant server (`docker compose up -d qdrant`) keeps memory
  use lower than the in-memory vector copy used in embedded mode.
- **Open WebUI in Docker can't reach the memory tools**: use
  `http://host.docker.internal:8000/memory` and add `host.docker.internal` to
  `web.allowed_hosts` in `config.yaml`. Requests for other host names are
  refused on purpose. If the requests come from outside your computer (Docker
  on Linux, or `web.host: 0.0.0.0`), also set `memory.api_key` and give Open
  WebUI the same key.
- **The model never uses the memory tools**: pick a model that supports tool
  calls, and give it the system prompt from `citefind memory tools` or
  `MemoryClient.system_prompt`, which tells it when to search and save.
- **`segmentation fault`**: run `CITEFIND_EMBEDDING_DEVICE=cpu citefind serve --watch`
  to rule out the GPU backend. If it still crashes, run it with
  `PYTHONFAULTHANDLER=1` and include the printed trace in an issue.
