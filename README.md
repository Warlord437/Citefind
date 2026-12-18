<p align="center">
  <img src="https://raw.githubusercontent.com/Warlord437/Context-Based-File-Search/main/assets/banner.svg" alt="Citefind: private research memory. Find the exact quote and page in your own files, and give any AI model cited answers from them. Runs on your computer, free and open source." width="100%">
</p>

<p align="center">
  <a href="https://github.com/Warlord437/Context-Based-File-Search/actions/workflows/ci.yml"><img src="https://github.com/Warlord437/Context-Based-File-Search/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <img src="https://img.shields.io/badge/python-3.10%2B-3776ab?logo=python&logoColor=white" alt="Python 3.10+">
  <img src="https://img.shields.io/badge/license-MIT-22c55e" alt="License: MIT">
  <img src="https://img.shields.io/badge/runs-100%25%20local-6d5efc" alt="Runs 100% local">
  <img src="https://img.shields.io/badge/MCP-server-18b8a6" alt="MCP server">
  <a href="https://github.com/Warlord437/Context-Based-File-Search/stargazers"><img src="https://img.shields.io/github/stars/Warlord437/Context-Based-File-Search?style=flat&color=f5b301" alt="GitHub stars"></a>
</p>

<p align="center">
  <b>Private research memory. Find the exact quote and page in your own files.</b><br>
  Give any AI model cited answers from them. Runs on your computer. No account, no cloud, no telemetry.
</p>

<p align="center">
  <a href="#try-it-in-a-minute">Try it</a> ·
  <a href="#see-it">Screenshots</a> ·
  <a href="#features">Features</a> ·
  <a href="#memory-for-any-ai-model">AI memory</a> ·
  <a href="#usage">Usage</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="https://github.com/Warlord437/Context-Based-File-Search/blob/main/CONTRIBUTING.md">Contribute</a>
</p>

<p align="center">
  <img src="https://raw.githubusercontent.com/Warlord437/Context-Based-File-Search/main/assets/demo.gif" alt="Searching sample files by meaning, then the folder map and the 3D map of files" width="880">
</p>

<p align="center">
  <sub>Works with</sub><br>
  <img src="https://img.shields.io/badge/Claude%20Desktop-d97757?logoColor=white" alt="Claude Desktop">
  <img src="https://img.shields.io/badge/Claude%20Code-d97757" alt="Claude Code">
  <img src="https://img.shields.io/badge/Cursor-111111" alt="Cursor">
  <img src="https://img.shields.io/badge/Ollama-333333" alt="Ollama">
  <img src="https://img.shields.io/badge/Open%20WebUI-4b5563" alt="Open WebUI">
  <img src="https://img.shields.io/badge/OpenAI-10a37f" alt="OpenAI">
  <img src="https://img.shields.io/badge/Groq-f55036" alt="Groq">
</p>

```bash
pip install citefind                      # Python 3.10 or newer
citefind index ~/Papers                   # read a folder once
citefind serve --watch                    # web UI on 127.0.0.1:8000, kept in sync as files change
citefind connect claude-desktop --write   # let Claude answer from your files, with page citations
```

You read something once, in a paper, a report or your own notes. You remember
what it said, not where. Citefind reads your PDFs and documents and lets you
ask for it the way you would ask a person: `which paper measured the effect of
sleep on memory`, `when is my rent due`, `notes from the offsite`. Each result
shows the file, the page and the exact sentence, so you can quote it and check
it.

The same index is a memory for AI models. Connect Claude, ChatGPT, a local
Llama or any MCP client, and the model answers from your files with quotes and
page numbers you can verify, instead of paraphrasing from memory.

It combines semantic search (sentence embeddings) with classic keyword search
(SQLite FTS5 / BM25), so it finds passages by meaning while exact names,
numbers and phrases still match. A warm search took about 20 ms on a 25,000
file index in our tests.

> **Renamed from Local-Agent.** This project used to be called `local-agent`.
> The `local-agent` command, the `LA_*` environment variables, the
> `~/.local-agent` folder and existing AI app connections keep working for one
> release, so nothing breaks when you update. Use `citefind` from now on; see
> [Moving from local-agent](#moving-from-local-agent).

## See it

<table>
  <tr>
    <td width="50%"><img src="https://raw.githubusercontent.com/Warlord437/Context-Based-File-Search/main/assets/search.png" alt="Search results with file type, folder and match score"><br><sub><b>Search by meaning.</b> Each result shows the file, its folder, the matching passage and a score.</sub></td>
    <td width="50%"><img src="https://raw.githubusercontent.com/Warlord437/Context-Based-File-Search/main/assets/folder-map.png" alt="Folder map with a live feed of new and changed files"><br><sub><b>Folder map.</b> See where your files live, zoom into any folder, watch new files arrive.</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="https://raw.githubusercontent.com/Warlord437/Context-Based-File-Search/main/assets/graph-3d.png" alt="3D map of indexed files grouped by folder"><br><sub><b>3D map.</b> Every indexed file as a point, grouped by folder and type.</sub></td>
    <td width="50%"><img src="https://raw.githubusercontent.com/Warlord437/Context-Based-File-Search/main/assets/memory-cli.png" alt="Terminal connecting Claude Desktop and saving and recalling notes"><br><sub><b>Memory for AI.</b> One command connects Claude Desktop; agents save notes and recall them later.</sub></td>
  </tr>
</table>

<sub>Screenshots use sample files from this repo.</sub>

## Try it in a minute

You need Python 3.10 or newer.

```bash
python3 -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install citefind
citefind demo
```

To work on the code instead, clone this repo and run `pip install -e ".[dev]"`.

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

### The research demo

```bash
citefind demo --papers
```

This one indexes six short sample papers (PDFs) kept in a small sample Zotero
library, and answers each question with a citation and the exact sentence:

```
"plastic particles found in lake fish guts"
   1. Haugen et al. 2022, p. 2
      Microplastic Particles in the Digestive Tracts of Freshwater Fish from Three Lakes
      "Plastic particles were found in the gut of 41 percent of the fish."
```

The studies, authors and numbers in the sample papers are invented for the
demo, and each PDF says so on its first page.

On the bundled paper questions the right paper comes first every time, but
the quoted sentence holds the answer for only about three in four. Broad
questions ("how much did short sleep hurt recall") often land on a paper's
first page, its title and abstract, instead of the results page. Picking the
quote from the whole paper is the next thing to improve.

The first run downloads the embedding model (`all-MiniLM-L6-v2`, about 90 MB)
from Hugging Face. After that everything works offline.

## Why Citefind

| | Finds passages by meaning | Exact words and names | Your files stay on your computer | Works offline | Free and open source |
| --- | :---: | :---: | :---: | :---: | :---: |
| **Citefind** | yes | yes | yes | yes | yes |
| Spotlight / Windows Search | limited [1] | yes | yes | yes | built in, closed |
| grep / ripgrep | no | yes | yes | yes | yes |
| Cloud AI assistants with file upload | yes | partly | no | no | usually not |

[1] Recent macOS versions and Windows on Copilot+ PCs add some natural-language
search, tied to that system and its own indexing rules.

Citefind is a good fit when you have years of papers, PDFs, notes and Word
files, you search them by topic more than by file name, you need the page to
cite, and you would rather not upload them anywhere.

### Privacy

- Your files, their text and the index stay in folders on your computer
  (`~/.citefind` by default). Nothing is sent anywhere and there is no
  telemetry.
- The only download is the embedding model on first run. The web UI also loads
  its fonts and the 3D graph library from public CDNs; the command line does
  not.
- The web UI listens on `127.0.0.1` only, has no login, and refuses requests
  for other host names. See [SECURITY.md](https://github.com/Warlord437/Context-Based-File-Search/blob/main/SECURITY.md).

## Features

- **Hybrid search**: vector similarity and BM25 keyword scores merged into one
  ranking, with phrase, case-sensitive, file type and folder filters.
- **Documents it reads**: PDF, Word (`.docx`), HTML, Markdown, plain text and
  RTF out of the box. Other text formats (code, CSV, JSON...) can be added in
  config. Images via optional OCR.
- **Live updates**: `citefind serve --watch` (or `citefind watch`) keeps the
  index in sync as files and folders are added, changed, moved or deleted.
- **Incremental indexing**: running `index` again skips unchanged files, updates
  changed ones and drops deleted ones.
- **Folder map**: see how your indexed files are spread across folders, zoom
  into any folder and watch new files arrive.
- **A tool for AI assistants**: `citefind mcp` lets Claude Desktop, Claude
  Code, Cursor and other MCP clients search and read your files, on your machine.
- **Memory for any AI model**: Claude, GPT, Groq or a local Llama can save notes,
  recall them later and search your files, with one memory space per agent and
  one-command setup (`citefind connect claude-desktop --write`).
- **No server needed**: vectors are stored on disk by an embedded Qdrant. If you
  already run a Qdrant server, it is used automatically.
- **Web UI** with the folder map, a 3D map of your indexed files, plus a GraphQL
  endpoint for index and search metrics.
- **Browser bookmarks and history** (Chrome, Firefox) can be indexed too.

## Quick start

Install as in [Try it in a minute](#try-it-in-a-minute), or run `./install.sh`,
which sets up its own virtual environment and links a `citefind` command into
`~/.local/bin`.

Then index your own folders and search them:

```bash
citefind index ~/Documents
citefind find "quarterly budget review"
```

Start the web UI:

```bash
citefind serve
# open http://127.0.0.1:8000
```

## Usage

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

# Let AI assistants search your files
citefind mcp

# Everything else
citefind status                 # where the index lives and how big it is
citefind serve --port 8080      # web UI
citefind index-browser          # Chrome and Firefox bookmarks + history
citefind daemon --startup-index --idle-updates --interval 30
citefind reset-db               # delete the index (asks first; -y to skip)
citefind zotero                 # index your Zotero library's PDFs (see below)
citefind demo                   # try it on bundled sample files
citefind demo --papers          # try it on sample research papers
citefind eval                   # score search quality (see below)
```

Put `-v` (or `-vv`) before the command for more logging, and
`--config path/to/config.yaml` to use a specific config file.

## Zotero and paper details

If you keep papers in [Zotero](https://www.zotero.org), Citefind can index the
PDFs Zotero stores and show each result with its title, authors and year.
Citations then read `Okafor et al. 2021, p. 3` instead of a file name.

```bash
citefind zotero                          # index the PDFs in ~/Zotero/storage
citefind zotero --data-dir /path/Zotero  # a library somewhere else
citefind zotero --linked                 # also index folders of linked files
citefind find "sleep and memory consolidation"
```

- Citefind only reads `zotero.sqlite`, without locking it, so Zotero can stay
  open. It never writes to your library.
- Details are read from Zotero each time you search, so a title or author you
  fix in Zotero shows in the next search, with no re-index.
- PDFs outside Zotero still show their title and authors when the PDF itself
  records them. The year comes only from Zotero, because a PDF's own dates say
  when the file was made, not when the paper came out.
- Zotero shows its data folder under Settings > Advanced > Files and Folders.
  Set it once in `config.yaml` (`zotero.data_dir`) or in
  `CITEFIND_ZOTERO_DIR` if it is not `~/Zotero`.
- Linked files stored relative to Zotero's "linked attachment base directory"
  are skipped, because that setting is kept in Zotero's preferences, not in
  its database.

The AI tools (`search_files` and `cite_sources`) return the same title,
authors, year and citation, so an assistant can cite papers properly.

## Live updates: new and changed files

Start the web UI with `--watch`, or run `citefind watch` on its own, and the
index follows your folders as they change:

```bash
citefind serve --watch                    # watches index.paths and folders you index
citefind watch ~/Documents ~/Downloads    # same, without the web UI
```

The first pass reads every document once, so on a large Documents folder it
takes a while. A progress bar under the search box shows how many files have
been read and indexed and which file is being read, and the terminal prints the
same every few seconds and a summary when the index is up to date. Search works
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

![Folder map with live updates](https://raw.githubusercontent.com/Warlord437/Context-Based-File-Search/main/assets/folder-map.png)

The same tree is available as JSON from `GET /api/folders` and to AI tools
through MCP.

## Use it from AI assistants (MCP)

Citefind can be the file memory of an AI assistant. `citefind mcp` runs a
[Model Context Protocol](https://modelcontextprotocol.io) server with these
file tools, plus the memory tools described in
[Memory for any AI model](#memory-for-any-ai-model):

| Tool | What it does |
| --- | --- |
| `search_files` | Hybrid search, with optional file type and folder filters. Each hit has a citation such as `paper.pdf, p. 5` and the sentence that matched |
| `cite_sources` | Answers a question with exact quotes from your files, each with its file and page, so the AI can cite instead of paraphrase |
| `read_file` | Text of a file that is in the index |
| `list_folders` | The folder tree with counts, sizes and file types |
| `index_status` | How much is indexed and whether live updates are on |

`citefind connect claude-desktop --write` sets it up for you. To do it by
hand, add it to your client. For Claude Desktop, put this in
`claude_desktop_config.json` (use the full path to `citefind` if your client
does not see your shell's `PATH`, for example the one `which citefind` prints):

```json
{
  "mcpServers": {
    "citefind": {
      "command": "citefind",
      "args": ["mcp"]
    }
  }
}
```

```bash
claude mcp add citefind -- citefind mcp          # Claude Code
claude mcp add citefind -- uvx citefind mcp      # same, without installing first (needs uv)
```

If `citefind serve` is running, the MCP server talks to it over HTTP, so the
assistant sees live updates and the two never fight over the index. Otherwise it
opens the index itself. It can only read files that are already indexed, and
nothing leaves your computer unless your AI client sends it.

`citefind mcp --transport streamable-http` serves the same tools over HTTP
for clients that prefer that.

## Memory for any AI model

Citefind can be the long-term memory of any AI model, from Claude and GPT to
a Llama running on your laptop. It gives a model memory tools next to its file
tools, and everything stays on your computer:

| Tool | What it does |
| --- | --- |
| `search_memory` | Searches the model's saved notes and your indexed files together, by meaning and by keywords |
| `save_memory` | Saves a fact or note for later, with optional tags. Saving the same note twice keeps one copy |
| `forget_memory` | Deletes notes by id |
| `read_file` | Text of an indexed file that a search found |

Notes live in their own small database (`memory.db` next to the index), so the
file index is never changed by a model.

![Connecting Claude Desktop, then saving and recalling notes from the command line](https://raw.githubusercontent.com/Warlord437/Context-Based-File-Search/main/assets/memory-cli.png)

### Connect an app in one command

```bash
citefind connect --list                  # the apps it knows
citefind connect claude-desktop --write  # adds Citefind to Claude Desktop's config
citefind connect cursor --write          # same for Cursor
citefind connect claude-code             # prints the `claude mcp add` command
citefind connect open-webui              # steps and the URL for Open WebUI
citefind connect ollama                  # a short Python example for Ollama
```

`--write` keeps your other MCP servers, saves a backup of the old file next to
it, and refuses to touch a config file it can't read. Without `--write` it only
prints what it would add. Restart the app afterwards.

For Ollama, OpenAI, Groq, LM Studio and the Anthropic API, `connect` prints a
complete Python example (`citefind connect groq`, `citefind connect
anthropic`...). They all use the same loop: hand the model the tool
definitions, run the tool calls it makes against Citefind, send back the
results.

### Open WebUI and other OpenAPI tool clients

`citefind serve` also serves the memory tools as an OpenAPI tool server at
`http://127.0.0.1:8000/memory`. In Open WebUI, add that URL under Settings >
Tools and turn the tools on in a chat. The interactive API docs are at
`http://127.0.0.1:8000/memory/docs`.

### One memory space per agent

Each agent can have its own notes, so a coding assistant and a research agent
don't mix their memories. The agent comes from the URL or the command line:

```bash
citefind connect claude-desktop --agent research --write
citefind mcp --agent coder
# OpenAPI tool server for one agent:
#   http://127.0.0.1:8000/memory/agent/research
```

All agents still search the same file index. `citefind connect
claude-desktop --read-only` gives an app search and read only, with no saving
or forgetting.

### From your own code

`citefind/memory_client.py` is a small client with no extra dependencies:

```python
from search.memory_client import MemoryClient

memory = MemoryClient("http://127.0.0.1:8000", agent="research")
tools = memory.tools("openai")     # or "anthropic"
# ...pass `tools` to the model, then for each tool call it makes:
# results = memory.openai_results(message.tool_calls)
memory.save("The client prefers quarterly reports", tags=["work"])
print(memory.search("what does the client want"))
```

There is also a JSON API on the same URLs: `POST /memory/search`,
`POST /memory/save`, `POST /memory/forget`, `GET /memory/notes`,
`GET /memory/read-file`, `GET /memory/tools?format=openai|anthropic` and
`POST /memory/call`.

### From the command line

```bash
citefind memory save "Rent goes up to 1,450 in March" --tags home
citefind memory search "how much is rent"
citefind memory list --agent research
citefind memory forget 4f9c2a1b7d3e8a60   # an id from list or search
citefind memory agents
```

### Keeping it private

The memory server has the same rules as the web UI: it listens on `127.0.0.1`
and refuses other host names. If something else on your computer shouldn't be
able to use it, set an API key with `memory.api_key` in `config.yaml` or the
`CITEFIND_API_KEY` environment variable. Clients then send it as
`Authorization: Bearer <key>`, and `MemoryClient` and the MCP server read
`CITEFIND_API_KEY` by themselves. A cloud model such as Claude or GPT sees what its
tool calls return, so only the search results and notes it asks for leave your
computer, through your AI client. A local model keeps all of it on your
machine.

## Moving from local-agent

Citefind is the new name of `local-agent`. Updating keeps everything you had:

- **Command**: `local-agent` still runs and prints a short note. Use `citefind`
  instead; the old command goes away in the next release.
- **Your index and settings**: if `~/.local-agent` exists and `~/.citefind`
  does not, Citefind keeps using `~/.local-agent`, so nothing is re-indexed.
- **Environment variables**: `LA_*` names still work, and `CITEFIND_*` names
  win when both are set. `LOCAL_AGENT_HOME` and `LOCAL_AGENT_CONFIG` still work
  too.
- **AI apps**: a Claude Desktop or Cursor entry made by `local-agent connect`
  keeps working. Run `citefind connect claude-desktop --write` once and it
  replaces the old entry with a `citefind` one.
- **Python code**: the package is now `citefind`. The old `search` package
  is kept only so `python -m search.cli`, which older AI app entries run,
  still starts.

## Configuration

Every setting has a default, so a config file is optional. To change
something, copy [`config.yaml.example`](https://github.com/Warlord437/Context-Based-File-Search/blob/main/config.yaml.example) to one of these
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
| `index.paths` | `[~/Documents]` | Folders `citefind index` uses when you don't name any |
| `index.allow_exts` | pdf, docx, html, md, txt, rtf | File types to index |
| `index.exclude_patterns` | `node_modules`, `.git`, hidden folders... | Globs matched inside each indexed folder |
| `index.max_file_size_mb` | `50` | Bigger files are skipped |
| `search.bm25_weight` / `cosine_weight` | `0.55` / `0.45` | Balance between keyword and semantic scores |
| `search.min_score_threshold` | `0.08` | Hide weak matches |
| `qdrant.mode` | `auto` | `auto`, `server` or `embedded` |
| `embedding.model` | `all-MiniLM-L6-v2` | Any sentence-transformers model (re-index after changing) |
| `web.host` / `web.port` | `127.0.0.1` / `8000` | Where the web UI listens |
| `zotero.data_dir` | `~/Zotero` | Zotero library to read paper details from (`zotero.enabled: false` turns it off) |

Environment variables override the file. The most useful ones:
`CITEFIND_STORE_PATH`, `CITEFIND_QDRANT_MODE`, `CITEFIND_QDRANT_URL`,
`CITEFIND_EMBEDDING_MODEL`, `CITEFIND_INDEX_OCR_ENABLED`,
`CITEFIND_SEARCH_BM25_WEIGHT`, `CITEFIND_SEARCH_COSINE_WEIGHT`.
`CITEFIND_HOME` moves the per-user folder away from `~/.citefind`.

## Optional extras

Install with `pip install "citefind[extra1,extra2]"`.

| Extra | Adds |
| --- | --- |
| `ocr` | Text from images with Tesseract (also install the `tesseract` program) |
| `pymupdf` | Faster PDF parsing with PyMuPDF (AGPL licensed, so it is opt-in) |
| `rtf` | Better RTF parsing with `striprtf` |
| `synonyms` | Query expansion with WordNet (`find --expand`) |
| `ai-labels` | Names for clusters in the 3D view from a local Ollama model |
| `mcp` | `citefind mcp`, the server for AI assistants |
| `dev` | pytest, httpx and ruff for development |

For GPU OCR backends (PaddleOCR, EasyOCR) see `requirements-ocr-ai.txt`.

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
[`Dockerfile`](https://github.com/Warlord437/Context-Based-File-Search/blob/main/Dockerfile).

## How it works

<p align="center"><img src="https://raw.githubusercontent.com/Warlord437/Context-Based-File-Search/main/assets/how-it-works.svg" alt="Your files are watched and indexed into embeddings and keyword search; you use the web UI and command line, AI models use MCP and the tools API" width="100%"></p>

1. **Walk** the folders breadth first, skipping excluded and hidden folders.
   Progress is saved, so a big first index can be interrupted and resumed.
2. **Extract** text (pypdfium2 or pdfminer for PDFs, python-docx,
   BeautifulSoup, optional OCR) and split it into overlapping chunks.
3. **Store** each chunk twice: as a vector in Qdrant and as text in an SQLite
   FTS5 table. A catalog table tracks each file's size and modification time.
4. **Search** both indexes, normalise the scores, merge them (weighted sum or
   reciprocal rank fusion), add small boosts for exact phrases and early
   matches, then keep the best chunk per file.

More detail in [docs/ARCHITECTURE.md](https://github.com/Warlord437/Context-Based-File-Search/blob/main/docs/ARCHITECTURE.md).

### Search quality score

`citefind eval` asks 24 questions about the sample files, each with a known
right file and answer, and reports how often the right file comes first, how
often it is in the top 5, and whether the quoted sentence holds the answer.
Questions come in three kinds: meaning (different words from the file),
keyword (an exact name or number) and detail (a fact asked in plain words).
`citefind eval --set papers` asks 15 questions about the sample research
papers and also checks that each citation gives the right page. CI runs both
with the real embedding model on every pull request, so a change that makes
search worse shows up there.

To check search on your own files, write your own questions and run them
against your index:

```yaml
# my-questions.yaml
name: my-papers
questions:
  - q: does the zebrafish retina regenerate
    file: retina-paper.pdf   # file name, or the end of its path
    answer: regenerates      # optional: text the quote should contain
    page: 5                  # optional: the page it should cite
```

```bash
citefind eval --questions my-questions.yaml
```

`--json` prints every answer, and `--min-found 0.8` exits with an error when
fewer than 80% of questions find the right file in the top 5.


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

The web UI has no login. Keep it on localhost unless you put your own
authentication in front of it. See [SECURITY.md](https://github.com/Warlord437/Context-Based-File-Search/blob/main/SECURITY.md).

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
- The default embedding model is English-focused. Multilingual models work but
  need a fresh index and a matching `qdrant.dim`.

## Roadmap and help wanted

These are the next things that would make Citefind better. Pull requests
are welcome, and the [issue tracker](https://github.com/Warlord437/Context-Based-File-Search/issues)
is the place to suggest more.

- MCP tools that write, such as tagging or moving files, behind a confirmation.
- Read spreadsheets, slides and old `.doc` files.
- Ship the web UI's fonts and 3D library with the package, so it works fully offline.
- Pick the quote from the best sentences across a whole paper, not only the
  best matching passage, so broad questions quote the result instead of the
  abstract.
- A menu bar or tray app for macOS and Windows.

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
  refused on purpose.
- **The model never uses the memory tools**: pick a model that supports tool
  calls, and give it the system prompt from `citefind memory tools` or
  `MemoryClient.system_prompt`, which tells it when to search and save.
- **`segmentation fault`**: run `CITEFIND_EMBEDDING_DEVICE=cpu citefind serve --watch`
  to rule out the GPU backend. If it still crashes, run it with
  `PYTHONFAULTHANDLER=1` and include the printed trace in an issue.

## Contributing

Issues and pull requests are welcome. See [CONTRIBUTING.md](https://github.com/Warlord437/Context-Based-File-Search/blob/main/CONTRIBUTING.md)
for setup and how to run the tests. Release notes are in
[CHANGELOG.md](https://github.com/Warlord437/Context-Based-File-Search/blob/main/CHANGELOG.md).

## License

[MIT](https://github.com/Warlord437/Context-Based-File-Search/blob/main/LICENSE)
