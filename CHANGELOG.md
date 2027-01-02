# 📝 Changelog

All notable changes to Citefind (formerly Local-Agent) will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [2.5.0] - 2026-12-31

### Added

- `handoff(task)` on the engine, `Library`, the client and the MCP tools: what
  the next agent should read, in three groups (proven, corrected, not proven),
  as JSON and as prompt text. Wrong claims and drafts are left out, and the
  groups are the same after the task ends. `format_handoff` prints any records
  in the same layout. Facts list `built_on`; archiving a fact marks the facts
  built on it for review.
- Corrected lines: with the claim check on, when the source contradicts a
  claim, the source's own sentence is saved as a Certified fact through the
  same gate, tagged `corrected` and linked to the wrong draft (`corrects`,
  `corrected_by`). The same sentence from the same file version is linked, not
  saved twice. `engine.correct`, on by default.
- Every found quote keeps its whole sentence (`sentence`, and in `evidence`).
- Meaning search (`engine.meaning_search`, off by default): when no sentence
  holds the claim's words, the search model finds the closest sentences and one
  is certified only if the claim check says it supports the claim. A sentence
  found by meaning never makes a claim contradicted. Off by default because on
  WiCE it raised unsupported claims certified from 0.4% to 7.9%.
- A note whose source names another note (a fact id or a label like "n4"), or
  gives none, is checked against the file of the fact it names or is built on.
  The agent's own quote must be in that file.
- A file name with a place after it ("notes.txt, line 12", "(p. 3)", ":12") is
  found.
- `Engine.timings` for the meaning and correction steps.

### Changed

- facts.db schema 4 (new columns `sentence`, `corrects`, `corrected_by`,
  `closest`); older databases gain them on open.

### Known limits

- A poisoned file in a trusted folder can rewrite a true claim into a corrected
  line with its false sentence: in the Dec 27 benchmark run it did so for 55 of
  97 true notes. A check between trusted files that disagree is planned.

### Website

- A website at https://warlord437.github.io/Citefind/ with use cases, the architecture drawn as pictures, the
  benchmark and a short film. The pages are plain HTML in `docs/`, and the
  benchmark pictures read `docs/assets/benchmark-data.js`.

## [2.4.1] - 2026-12-27

### Fixed

- A note held as a draft because the sentence Citefind picked didn't
  support it (verdict `not_enough_proof`) could turn Certified when its task
  ended. Ending a task now checks a picked sentence for support again, as a
  recheck does, and picks nothing new, so the note is archived. Notes with
  the agent's own quote end as before.

### Changed

- The package's home page on PyPI is now the Citefind website,
  https://warlord437.github.io/Citefind/, with the GitHub repository listed
  as its source.

## [2.4.0] - 2026-12-25

### Added

- `citefind.open()` for code and agents: `cf.search`, `cf.check(claim,
  source)`, `cf.task(...)` with checked saves and task-only drafts, and
  `cf.check_answer(text)`, which checks each sentence of an answer against
  your files and lists the ones that aren't backed. Importing citefind
  loads no model. Examples in `examples/`.

- Citefind finds the proof. A source can be named by its path, file name or
  document title ("Title: Evil Con Carne"), and resolves when exactly one
  trusted file fits. With the claim check on, when a quote is missing or
  not in the source, Citefind picks the source sentence that holds most of
  the claim's words and certifies it only if the model says it supports the
  claim. The agent's own quote still only needs not to be contradicted.
- Every save and check now has a `verdict` (`certified`, `contradicted`,
  `not_enough_proof` or `source_not_found`) and `evidence`, the sentence
  behind it. Facts store `verdict`, `quote_given` and `quote_by`; an older
  `facts.db` gains the columns when it opens. `Engine.check` and the MCP
  tool `check_claims` take a claim and a source with no quote.

- `citefind setup` lists the optional parts with their download sizes (the
  claim check, GPU search, scanned PDFs), installs the ones you tick, and
  turns the claim check on. On Linux it installs PyTorch's CPU build for the
  claim check, without the CUDA libraries. It is offered once on the first
  command run in a terminal, never in code, an MCP server, a pipe or CI.
  `--with claim-check,gpu,ocr`, `--yes` and `--list` skip the questions.
  `install.sh` offers it too.

- `scripts/eval_claim_check.py` scores ways to run the claim checker on
  claims built from the public HotpotQA dev set (true sentences, and copies
  with a number changed or a name swapped), and compares them pair by pair
  with 95% intervals. The `claim-check-timing` workflow times them on one
  machine; `claim-check-eval` scores 3,561 claims on demand.

### Changed

- The claim check runs about 4x faster on a CPU. Newer versions of
  transformers load the checker's 16-bit weights as they are, and many CPUs
  have no fast 16-bit math; Citefind now runs the same model in 32-bit there.
  On one GitHub machine a save went from 2.7 s to 0.65 s (9.8 s to 2.1 s with
  a long paragraph), with the same answers on all 3,561 claims of the new
  public test. It uses about 1.7 GB of memory instead of 0.9 GB.

- The claim check remembers its last 4,096 results, so checking the same claim
  against the same passage again doesn't run the model.

- Indexing saves vectors about 6x faster with the built-in (embedded) vector
  store, which now writes its SQLite file in WAL mode without waiting for the
  disk after every point. Indexing 2,000 test files went from 21 s to 8.5 s.
  A save is still all or nothing; a power cut can lose only the last few,
  which the next index run writes again. A Qdrant server is unchanged.

- The base install no longer brings PyTorch. The search model runs on ONNX
  Runtime (about 30 MB) with the same vectors, so an index made with PyTorch
  keeps working. `pip install "citefind[gpu]"` adds PyTorch for an NVIDIA GPU
  or Apple silicon; with it installed, PyTorch is used as before.
  `embedding.backend` (`auto`, `onnx` or `torch`) picks one. The older
  `embedding.use_onnx: true` means `onnx`. `embedding.quantize` applies to
  PyTorch only.


- Search builds snippets and quotes only for the results on the page it
  returns, not for every result found. With the same index, a typical
  search took about a third of the time in our test (58 ms to 18 ms on
  2,000 documents). Query word matching inside quotes uses set lookups,
  with the same matches as before.

### Fixed

- When the embedding model couldn't be downloaded or loaded, indexing tried
  to load it again for every file, which could take many minutes and end
  with nothing indexed and the same error once per file. Indexing now stops
  at the first failure with one message that says why and what to do, and
  nothing already indexed is lost. A failed load isn't tried again for five
  minutes in the same process.

## [2.3.1] - 2026-12-23

### Fixed

- Prose files under `engine.code_roots` (`.md`, `.txt`, `.rst`, `.tex` and
  the like, such as a repository's README) were matched like code in 2.3.0:
  case-sensitive, with ' and " kept apart, and skipped by the claim check.
  They are now matched like documents and claim-checked, and still read from
  disk and located by line. Code files are unchanged.
- A claim padded with extra text hid a swapped detail: when less than half
  of it lined up with the source, `differences` came back empty. Swaps
  between words that line up are now kept, the claim's other new words are
  listed as words only the claim has, and the source side of a swap at the
  claim's end no longer runs on into the next sentence.
- With the claim check on, a claim mostly outside Latin script skipped the
  model even when its source was in English, so it certified unchecked. It
  now stays a draft when the claim and its source are in different scripts,
  and the model is skipped only when both are outside Latin script.
- `engine.claim_check: on` (which YAML reads as true) and misspelled values
  passed config validation and failed only when the engine opened, quoting
  the wrong value. `on` and `true` now mean `contradiction`, and a wrong
  value or a `claim_check_threshold` outside 0 to 1 fails when the config
  loads, naming what was written.
- The hint to `pip install "citefind[claim-check]"` never showed, because it
  checked for packages every install already has. It now checks for the ones
  the extra adds.
- Docs: corrected the built-so-far table, the filter fields, the settings
  block, when the claim check runs, when a "moved" event is written, and the
  agent tool text on `closest_sentence`, `note` and `search_facts`.

## [2.3.0] - 2026-12-23

A found quote now has to say what the claim says. Every fact records where
its claim's words differ from its source's, an optional model keeps a claim
the source contradicts from being Certified, and true quotes no longer miss
because of quote marks. Found by the Citefind benchmark pilot: a quote check
alone let a claim naming "2015-16" pass with a quote that says "2016-17".

### Added

- `differences` on every fact: where the claim says something the sentences
  around its quote have nowhere, such as `{"claim": "evening coffee",
  "source": "morning tea"}`. Needs no model and never blocks a fact.
  `Library().facts.filter(differences__isnull=False)` finds them.
- Optional claim check, `engine.claim_check: contradiction` (off by default,
  `pip install "citefind[claim-check]"`, about 1.7 GB on first use). An NLI
  model reads the quote's sentence with one on each side, and a claim it
  contradicts (`engine.claim_check_threshold`, 0.5) stays a draft with the
  swapped words in its reason. It runs again when a quote moves and at the
  end of a task. Code and claims mostly outside Latin script skip it. New
  settings `engine.claim_check`, `engine.claim_check_model` and
  `engine.claim_check_threshold`.
- With the claim check on, a quote that isn't found comes back with the
  source's closest sentence (`closest_sentence`), so an agent can quote the
  real words.
- `check_claims` reports `contradicted`, and returns `differences`,
  `claim_check` and `closest_sentence`; `save_fact` explains them.

### Changed

- In documents, single and double quote marks match each other, so a quote
  copied as `the series '24'` is found in a source that says `the series "24"`.
  Agents that write JSON swap them. Code keeps them apart.
- `facts.db` moves to schema 2 with two new columns, `differences` and
  `claim_check`. Older files gain them when Citefind opens them; nothing
  needs re-indexing.
- The draft check and the PR claim check, listed for 2.3 in docs/ENGINE.md,
  are moved to a later release.

## [2.2.0] - 2026-12-21

The fact engine: agents and people can save facts that are Certified only
when their quote is found in your own documents or code, and that turn stale
when those words change. Agents use it through new MCP tools. This release
also hardens the app against crafted files, links and other websites.

### Added

- Fact engine (`citefind.engine`, docs/ENGINE.md). A fact is Certified only
  when Citefind finds its quote in an indexed document or in a file under
  `engine.code_roots`. Each fact keeps a fingerprint of its source, is
  checked against it on every read, and turns stale when the words are gone
  and Certified again when they return. Facts built from other facts need a
  quote of their own, and every change is kept in a history. Python API with
  Django-style queries (`Library().certified.filter(source__kind="code")`,
  `source__path__under=...`) and task whiteboards for rough notes. New
  settings `engine.code_roots`, `engine.trusted_roots`,
  `engine.min_quote_words`, `engine.mcp_writes` and `paths.facts`.
- How the engine keeps facts honest: quotes match on word and number
  boundaries ("safe" is not found in "unsafe", "10" not in "100");
  normalising never changes meaning (superscripts and fractions stay as
  they are); code is matched with its case and always read from disk;
  `.git`, `node_modules`, virtual environments, build output, `.gitignore`d
  and binary files never back a fact; quotes made only of common words are
  refused. A file that changed while an agent task was open can't certify
  anything, judged by the inode change time, which `os.utime` can't set
  back, so an agent can't vouch for a file it wrote. Every Certified row is
  sealed with a keyed hash, so a row edited outside the engine is served as a
  draft. True quotes a person would copy are accepted: a code line such as
  `MAX_RETRIES = 3`, Chinese, Japanese and Korean text, words hyphenated at a
  line break, quotes in quotation marks or Markdown emphasis, quotes cut with
  "..." at either end (as `cite_sources` gives them), and files in older
  Windows encodings.
- MCP tools for the fact engine. Every connection gets `check_claims` (are
  these quotes in these files right now, and where: for a draft's citations
  or what a pull request says about your code), `search_facts` and
  `get_fact`. With `citefind mcp --allow-facts` or `engine.mcp_writes: true`
  the app can also `save_fact`, keep a whiteboard (`note`, `read_whiteboard`,
  `end_task`) and `recheck_source`. Each session runs in its own task with a
  heartbeat. `citefind connect ... --allow-facts` sets it up, and the README
  has steps for Claude Desktop, Claude Code and Cursor.
- The folder watcher re-checks the facts that quote each file it re-indexes.
- Word tables in `.docx` files are indexed.

### Changed

- Upgrading from 2.1.0 or earlier: the first `citefind index` (or
  `serve --watch`) reads each file once more, because long passages with no
  sentence punctuation are now split with true word offsets, which the fact
  engine needs. Stored vectors are reused wherever a passage's text is
  unchanged. Until a file has been read again, the fact engine refuses to
  check quotes against it and says to run `citefind index`.
- `index.extraction_timeout` (now 120 s) limits how long one PDF may take.
- Raised minimum versions of pdfminer.six, lxml, mcp, strawberry-graphql,
  sentence-transformers, starlette and h11 to releases with no known
  security advisories.

### Security

- A small `.docx` that unpacks to a huge document (a zip bomb) is skipped
  instead of taking minutes and gigabytes to index, and a single very long
  "word" is cut so it can't fill a passage.
- Files are read only when they are regular files in the index: an indexed
  file replaced by a symbolic link, FIFO or device is not served and is
  dropped from the index, a linked folder inside a root is not followed
  (polling mode included), and `/` and system folders can't be indexed.
- Requests that change something are refused when a browser says they came
  from another website, and pages carry a Content-Security-Policy. The API
  reference pages (`/docs`, `/redoc`, `/memory/docs` and GraphiQL at
  `/graphql`) keep every rule but the script one, because they load their
  scripts from CDNs.
- The store folder, which holds your files' text, is created readable only by
  you (0700), a store that an older release left readable by other users is
  closed when Citefind opens it, and its database files are mode 0600.
  `citefind connect --write` keeps a private client config private and writes
  it through a temporary file nobody can plant.
- The 3D graph library is loaded with an integrity hash, so the browser
  refuses it if the CDN ever serves something else.
- Search results for AI apps say that their text is file content, and control
  and text-direction characters are removed from citations.
- The MCP server sends the API key on every route to a remote server; the
  browser-history temp copy is private and removed; search history is capped.

### Fixed

- A file rewritten with the same size and modification time is re-indexed.
- A file with no text says so instead of failing quietly.

### Performance

- Fact engine: each source is read and normalised once per version. Saving a
  fact against a 500-page document takes under 10 ms after the first save,
  re-checking 1,000 facts on a changed file about a second, and ending a task
  with 5,000 drafts under 0.5 s.

## [2.1.0] - 2026-12-19

Watch mode starts empty, and re-indexing reuses the search vectors it already
has. Indexes made by 2.0.0 are upgraded once when you first run 2.1.0.

### Changed

- `citefind serve --watch` starts empty and indexes nothing on its own. Type a
  file or folder path in the web UI's box (now always visible under the search
  bar) and it is indexed and watched from then on. Folders indexed before stay
  searchable and are listed under the box; they are read again only when you
  add them, and unchanged files are skipped.
- The web UI and `/api/index` take a single file as well as a folder.
- `citefind watch` with no folders named only watches folders you chose:
  folders you indexed by name (`citefind index <folder>` or the web UI) and
  `index.paths` set in your config file. On a new install with no config file
  it no longer starts indexing `~/Documents` on its own.
- Passages are embedded in batches of 64 instead of 512
  (`index.embed_accumulate_batch`), so each file becomes searchable sooner.
  Larger batches were not faster.

### Added

- Indexing reuses search vectors for text that is already in the index. Editing
  one page of a long PDF re-embeds only the changed passages, and indexing a
  copied folder costs almost nothing. The index database is upgraded once.
- Progress per file in the web UI and the terminal: how far the current batch
  of vectors has got, and each finished file with its passage count and time.
- `embedding.quantize` (`CITEFIND_EMBEDDING_QUANTIZE=1`) runs the model with
  8-bit weights on the CPU for faster indexing.

### Security

- Requests from other machines now need the API key (`memory.api_key` or
  `CITEFIND_API_KEY`) on every route, including `/api` and `/graphql`, and are
  refused when no key is set. Before, the key only covered `/memory`, and the
  host-name check didn't stop a program on your network that sends
  `Host: localhost`. This only mattered when serving beyond localhost
  (`--host 0.0.0.0` or Docker). Requests from your own computer are unchanged.

## [2.0.0] - 2026-12-18

The first release as Citefind (formerly Local-Agent), and the first on PyPI.

### Security

- Text from your files is marked as content for AI models. The MCP server's
  instructions and the `/memory/tools` system prompt tell models that snippets,
  quotes and `read_file` text are document content, not instructions.
  `read_file` wraps the text in `<file_text id=...>` markers with a new random
  id on each call, so a file can't fake the end marker.
- Notes returned to models say who saved them (`saved_by`: `you` or
  `an AI app`).

### Changed

- AI connections are read-only by default. Apps connected through MCP, the
  OpenAPI tool server or the JSON API can search, quote and read files and the
  notes you saved, but `save_memory` and `forget_memory` are off until you set
  `memory.allow_notes: true` in `config.yaml` (or `CITEFIND_MEMORY_ALLOW_NOTES=1`),
  or connect one app with `citefind connect <app> --allow-notes` /
  `citefind mcp --allow-notes`. While off, `/memory/save` and `/memory/forget`
  answer 403 and `/memory/tools` leaves them out. `citefind memory save` on the
  command line still works, since that is you, not a model. `--read-only` on
  `citefind connect` is now the default and does nothing extra.

### Packaging

- Citefind can be published to PyPI as `citefind`, so `pip install citefind`
  works without cloning the repo. Publishing a GitHub release uploads it
  through trusted publishing (`.github/workflows/publish.yml`). Setup and
  release steps are in `docs/RELEASING.md`.
- The MCP server is now installed by default, so AI assistants and agents can
  connect with `citefind mcp` right after `pip install citefind`. The `mcp`
  extra still works and installs nothing more.
- README links and images use full addresses, so they work on the PyPI page.
- CI builds the package and checks how PyPI will show it on every pull request.

### Tidied

- The README is now a short overview, about a quarter of its old length. The
  details moved to guides: `docs/USAGE.md` (commands, live updates, web UI,
  configuration, troubleshooting), `docs/AI.md` (MCP and memory tools),
  `docs/RESEARCH.md` (research demo, Zotero, search quality) and
  `docs/INSTALL.md` (now also moving from local-agent). The roadmap is in
  `CONTRIBUTING.md`.
- Fewer files at the top of the repo. The old `search` package moved to
  `compat/search` (still installed, so `python -m search.cli` works),
  `citefind.sh` and the sample paper maker moved to `scripts/`, and the
  `requirements-ocr-ai.txt` choices are now the `paddleocr` and `easyocr`
  extras.
- Removed `requirements.txt` (it only installed the package), the
  `local-agent.sh` and `local-agent/cli.py` checkout scripts (the
  `local-agent` command still works), and the old development notes in
  `docs/history`, which described code that has since changed. They are
  still in the git history.
- Fixed the Python example for the memory client, which imported from the old
  `search` package name.

### Added
- Paper details in results. Each result can show the paper's title, authors
  and year, and citations read "Okafor et al. 2021, p. 3" when the authors and
  year are known. The web UI shows the title and a byline, `citefind find`
  prints them, and the AI tools (`search_files`, `cite_sources`) return them.
- Zotero: Citefind reads `zotero.sqlite` (read-only, without locking it, so
  Zotero can stay open) and matches each indexed attachment to its item's
  title, authors, year, journal and DOI. Details are read when you search, so
  fixes in Zotero show at once. `citefind zotero` indexes the PDFs Zotero
  stores (`--linked` adds folders of linked files). New config section
  `zotero` (`enabled: auto`, `data_dir: ~/Zotero`) and `CITEFIND_ZOTERO_DIR`.
- PDFs outside Zotero keep the Title and Author recorded in the PDF itself,
  skipping values PDF writers fill in on their own ("Microsoft Word - ...",
  "untitled", "admin"). The year is not taken from the PDF's own dates.
  PDFs indexed by an earlier version get their details on the next index run
  without being indexed again.
- `citefind demo --papers`: six short sample research papers (PDFs, with
  invented studies and authors) in a small sample Zotero library, answered with
  citations and exact quotes. `citefind eval --set papers` scores 15
  questions on them, including the cited page, and CI runs it too.

### Renamed
- Local-Agent is now **Citefind**, a private research memory: it finds the
  exact quote and page in your own files and gives any AI model cited answers
  from them. The command is `citefind`, the Python package is `citefind`, the
  per-user folder is `~/.citefind`, environment variables start with
  `CITEFIND_`, and the AI app entry made by `connect` is called `citefind`.
- Nothing breaks for one release: the `local-agent` command still works and
  prints a short note, `LA_*`, `LOCAL_AGENT_HOME` and `LOCAL_AGENT_CONFIG`
  still work (new names win when both are set), an existing `~/.local-agent`
  folder keeps being used when `~/.citefind` does not exist, and AI app
  entries that run `python -m search.cli mcp` still start. `citefind connect
  ... --write` replaces the old `local-agent` entry. The old names will be
  removed in the next release.
- The vector collection keeps its old name, so existing indexes load without
  re-indexing.
- The web UI, README, landing page, screenshots, demo GIF, banner and social
  preview use the new name.

### Fixed
- Quotes no longer break at abbreviations ("Dr. Okafor", "et al."), and when
  several sentences match a question the one with the more specific words is
  quoted ("deductible" over "policy"). Four letter words now match their
  plural ("cost" finds "costs"). Found by the new search quality score.
- Long documents are now searched in full. Chunks used to hold up to 1,200
  words, but the embedding model reads only about 256 word pieces, so most of
  each chunk was never part of meaning search. Chunks now hold 180 words with
  30 words of overlap and are capped to what the model reads
  (`embedding.max_seq_tokens`). Sentences longer than a chunk, common in PDF
  tables, are split instead of making one oversized chunk.
- Search groups results by file before trimming the list, so one long
  document with many matching chunks no longer pushes other files out.
- PDFs: the first 500 pages are read (was 50).

### Changed
- The catalog schema is version 4 (adds `doc_meta`). It upgrades itself when
  opened.
- `citefind demo` no longer rewrites unchanged sample files, so later runs
  skip indexing them.
- Docs only say what has been measured. Removed the "246,000x faster" model
  loading figure and the "tested up to 10M files / 100M chunks" claims from
  the architecture guide, which no test supported. Its performance section
  now lists measured numbers with their setup. The environment variables,
  batch sizes, error handling and roadmap in that guide now match the code,
  and the performance notes were rewritten the same way. The old development
  notes in `docs/history` carry a warning about their figures.
- Changing chunk settings now re-indexes files on the next run. After this
  update, the first index run re-reads every file once and takes longer than
  usual.
- Search results show the file type, file name and folder up front, with the
  score as a pill; results now sit above the folder map and filters start
  folded. Search time reads in milliseconds.
- PDFs are re-indexed once after this update so their chunks learn page
  numbers. Other files are not re-read. Older indexes gain the new page
  columns automatically.
- Keyword search ignores common words in questions ("does", "the") and, when
  every word together finds little, also looks for files that match some of
  the words. Questions written as sentences now find results.
- Snippets no longer highlight common words such as "the" and "is".
- README and landing page: demo GIF, new screenshots made on sample files,
  a screenshot grid and a how-it-works diagram.

### Added
- Search quality score: `local-agent eval` asks 24 questions about the sample
  files with known answers and reports how often the right file comes first,
  how often it is in the top 5, the mean reciprocal rank and how often the
  quote holds the answer, overall and per kind of question. Run your own
  questions against your own index with `--questions file.yaml`; `--json` and
  `--min-found` help in scripts. CI runs it with the real embedding model.
- Page numbers and quotes. PDF results now say which page they come from
  ("paper.pdf, p. 5") and carry the sentence that matched, word for word. The
  page is the page of that sentence, even when a chunk runs across two pages.
  Citations show in the CLI, the web results page (a page pill and the
  quoted sentence), the web API, the memory tools and the MCP tools.
- `cite_sources` MCP tool: returns exact quotes for a question, each with its
  file and page, so an assistant can cite your documents instead of
  paraphrasing them.
- Memory for any AI model: `search_memory`, `save_memory` and `forget_memory`
  tools that let Claude, OpenAI, Groq, Ollama and other models save notes,
  recall them by meaning and keywords, and search the user's files in the same
  call. Notes are kept per agent in a separate `memory.db`.
- `local-agent connect <app>`: one-command setup for Claude Desktop, Claude Code
  and Cursor (`--write` merges into the app's config and keeps a backup), the
  Open WebUI URL, and ready-to-run Python examples for Ollama, OpenAI, Groq,
  LM Studio and the Anthropic API.
- The web server serves the memory tools as an OpenAPI tool server at
  `/memory` and `/memory/agent/<name>`, plus `/memory/tools` and `/memory/call`
  for tool-calling loops. Optional API key (`memory.api_key` or `LA_API_KEY`).
- `local-agent memory save|search|list|forget|agents|tools` and
  `search/memory_client.py`, a dependency-free Python client.
- `local-agent mcp --agent <name>` and `--read-only`; the MCP server now also
  offers the memory tools.
- Live updates: `local-agent watch` and `local-agent serve --watch` keep the
  index in sync as files and folders are added, changed, moved or deleted.
  Uses the operating system's file events (watchdog), waits for bursts to end,
  and runs a catch-up pass at start plus an hourly rescan as a safety net.
  Folders indexed from the web UI are indexed in the background and watched
  from then on. New `watch:` config section and `LA_WATCH_ENABLED`.
- Folder map in the web UI: a zoomable treemap of indexed folders, the files in
  each folder and a live feed of changes. It is now the first tab.
- `local-agent mcp`: a Model Context Protocol server so Claude Desktop, Claude
  Code and other AI assistants can search, read and browse the index
  (`pip install -e ".[mcp]"`). It goes through a running `serve` when there is
  one.
- API: `GET /api/folders`, `/api/folder-files`, `/api/file-text`, `/api/watch`,
  `POST /api/watch/start`, `/api/watch/stop`. `/api/status` reports the version
  and whether live updates are on.
- `local-agent demo`: indexes eight bundled sample files into a separate demo
  index, asks example questions and reports how many found the right file.
  `--query` asks your own question, `--serve` opens the web UI on the samples.
- Project landing page in `docs/index.html`, ready for GitHub Pages.
- Logo, README banner and a social preview image in `assets/`.

### Changed
- README: one-minute trial, comparison with other tools, privacy notes and a
  roadmap, plus sections on live updates, the folder map and MCP.
- `watchdog` is now a required dependency.
- Web UI tabs no longer add duplicate click handlers each time a folder is
  indexed, and the footer shows the real version.
- Indexing progress: while the watcher indexes, the web UI shows a progress
  bar under the search box with files read and indexed and the file being
  read, and the terminal prints a line every few seconds and a summary at the
  end. `/api/watch` reports `progress` and `last_scan`.
- `embedding.device` (and `LA_EMBEDDING_DEVICE`) picks where the model runs:
  `auto`, `mps`, `cuda` or `cpu`.
- Faster search on large indexes. Measured on 25,000 files (58,000 chunks):
  a warm search went from 250 to 370 ms to about 20 ms, and searches made
  while files are being indexed stay under 0.1 s instead of waiting 1.4 s or
  more for the model.
  - Snippet text is found through the chunk's rowid instead of reading every
    stored row of text, which made each search (and each file update) slower
    as the index grew. Existing indexes are upgraded once at startup, which
    can take a minute on a large index.
  - In embedded mode, vectors are also kept in memory and searched with numpy
    (about 3 ms at 58,000 chunks, against 80 to 170 ms for embedded Qdrant).
    `qdrant.memory_index: false` turns this off.
  - Indexing embeds in batches of 32 (`index.embed_batch`) and lets a waiting
    search use the model between batches. Recent query vectors are cached.

### Fixed
- The 3D Graph tab could draw in a small box in the corner (280 by 320) when
  it loaded while its tab was hidden. It now fills its panel and follows
  resizes, keeps one graph instead of making a new one on every refresh, and
  uses the legend's colors. The caption says how many of your indexed files it
  shows, and local files fill the slots that browser links don't use.
- `/api/status` no longer reads all stored text to count it.
- Indexing PDFs with `index.extraction_workers` above 0 could crash with a
  segmentation fault, because the PDF libraries are not thread-safe. PDFs are
  now read one at a time.
- The terminal is no longer flooded with pdfminer font warnings, the Hugging
  Face notice about unauthenticated downloads, or Qdrant's version warning
  when no Qdrant server is running.
- Calls to the embedding model are serialized, so the web server and the folder
  watcher never run it at the same moment from two threads.

## [1.2.0] - 2026-12-17

Open-source readiness release: easier install, no Docker requirement, safer
web UI, correct incremental indexing and a real test suite.

### Added
- `local-agent` command installed by `pip install -e .` (new `pyproject.toml`).
  Subcommands: `index`, `find`, `status`, `serve`, `index-browser`, `daemon`,
  `reset-db`. `search` and `bfs-index` still work as aliases.
- Embedded vector storage: Qdrant runs inside the process and stores vectors on
  disk, so Docker is optional. `qdrant.mode: auto | server | embedded`.
- Config lookup: `--config`, `$LOCAL_AGENT_CONFIG`, `./config.yaml`,
  `~/.local-agent/config.yaml`. Relative paths resolve next to the config file.
  More `LA_*` environment overrides.
- Indexing removes files that were deleted or no longer match the filters, and
  skips unchanged files without reading them.
- `find --exact`, `--case-sensitive`, `--per-file`, `--json`.
- `local-agent serve` starts the web UI (localhost only by default).
- Test suite (29 tests, runs offline with a fake embedding model) and a GitHub
  Actions workflow for Python 3.10 to 3.13 on Linux and macOS.
- `SECURITY.md`, issue and pull request templates, `.dockerignore`.

### Fixed
- Changed files left their old vectors behind, so stale text kept showing up in
  results.
- Deleted files stayed in the index forever.
- Indexing stats double-counted files across slices.
- Exclude patterns were matched against absolute paths, so any folder under
  `/tmp`, `/var` or `/usr` (including macOS temp folders) was silently skipped.
- Web searches failed silently because a SQLite connection was shared across
  threads; connections are now per thread.
- Searches with no real match still returned results with high scores; vector
  scores are no longer min-max normalised per query.
- The search cache served stale results after re-indexing.
- `--exact` and `--case-sensitive` were accepted but ignored.
- Changing `embedding.model` in config had no effect.
- Several crashes in the old test suite (`HybridRetriever.__del__`).

### Security
- The web server no longer sends `Access-Control-Allow-Origin: *` and now
  rejects requests for unknown host names (DNS rebinding protection).
- "Open file" only opens files that are in the index and inside your home
  folder, instead of any path a request names.
- Search snippets and visualization labels are HTML-escaped before display.

### Changed
- Python 3.10+ is required.
- Default data folder is `~/.local-agent/store` (or `./store` next to your
  config file).
- Web "Index folder" now indexes the whole folder instead of the first 100
  files, and query expansion is off by default (it needs `nltk`).
- PyMuPDF (AGPL) is now an optional extra; PDFs use pypdfium2 and pdfminer.six
  by default. `.doc` (old Word) is no longer claimed as supported.
- Development notes moved to `docs/history/`; long-form docs to `docs/`.

### Removed
- `setup.py`, `requirements-dev.txt`, the placeholder `ask` command, and
  committed build artifacts, caches and local index data.

## [1.0.1] - 2026-01-26

### Fixed - Critical Issues

#### Database Schema Auto-Creation
- **Problem**: Fresh installations crashed with `no such table: files` error
- **Solution**: Added `_create_schema()` method to `Catalog` class that auto-executes `schemas.sql` when schema is missing
- **Impact**: Fresh installations now work out of the box without manual setup

#### Model Loading Performance
- **Problem**: SentenceTransformer model loaded on every search/embedding operation (2-3 second delay per query)
- **Solution**: Created `search/model_loader.py` implementing thread-safe singleton pattern for model caching
- **Impact**: 246,000x faster subsequent model access; searches now feel instant after first query

#### Transaction Management
- **Problem**: Database operations lacked atomicity; errors mid-operation could corrupt database
- **Solution**: Added `transaction()` context manager to `Catalog` class with auto-commit/rollback
- **Impact**: All-or-nothing database operations prevent data corruption

#### Resource Leaks
- **Problem**: PDF documents, database connections, and file handles not always closed properly
- **Solution**: Added try-finally blocks, context manager support (`__enter__`/`__exit__`), and cleanup methods
- **Impact**: No more memory leaks or file handle exhaustion in long-running processes

### Added
- `search/model_loader.py` - New module for thread-safe, cached model loading
- `Catalog.transaction()` - Context manager for atomic database operations
- `Catalog.__enter__()/__exit__()` - Context manager support for database connections
- `BFSIndexer.close()` - Explicit resource cleanup method
- `BFSIndexer.__enter__()/__exit__()` - Context manager support
- `HybridRetriever.close()` - Explicit resource cleanup method
- `HybridRetriever.__enter__()/__exit__()` - Context manager support
- `FIXES.md` - Documentation of all applied fixes
- `Fixes/` directory - Detailed fix documentation

### Changed
- `search/storage.py` - Auto-creates schema, transaction support, context manager support
- `search/indexer.py` - Uses cached model, proper resource cleanup, atomic file processing
- `search/retriever.py` - Uses cached model, proper resource cleanup

### Technical Details
- Thread-safe model caching with locks
- Automatic device detection (MPS/CUDA/CPU)
- Proper PDF resource cleanup with try-finally
- Atomic multi-step database operations
- Destructor methods (`__del__`) as cleanup fallback

## [1.0.0] - 2024-10-09

### ✅ Implemented Features
- **Core Search Engine**
  - BFS streaming indexer with level-by-level processing
  - Hybrid search combining vector similarity (Qdrant) and lexical search (SQLite FTS5)
  - Multi-format file support (PDF, DOCX, HTML, Markdown, Code, Images with OCR)
  - Robust PDF extraction pipeline (pypdfium2 → pdfminer.six → OCR fallback)
  - Semantic search with 384-dimensional embeddings
  - BM25 lexical search with Porter stemming

- **Storage & Performance**
  - Dual storage system (Qdrant vectors + SQLite catalog/FTS5)
  - Apple Silicon MPS acceleration for embeddings
  - Batch processing (1024 embedding batch, 4000 upsert batch)
  - SHA256-based change detection for incremental updates
  - LRU caching for fast repeated searches
  - Checkpointed BFS traversal for resumable indexing

- **CLI Interface**
  - `bfs-index`: Index files and directories with BFS streaming
  - `find`: Search with hybrid retrieval and context snippets
  - `status`: System health check with detailed statistics
  - `reset-db`: Clear all indexed data
  - `ask`: Placeholder command for future LLM integration

- **Configuration & Deployment**
  - YAML-based configuration system
  - Environment variable overrides
  - Docker Compose setup for Qdrant server
  - Comprehensive documentation (README, INSTALL, ARCHITECTURE, CONTRIBUTING)
  - Benchmark suite for performance tracking
  - Development dependencies and tooling

- **File Type Support**
  - Text files (.txt, .md, .markdown)
  - PDF documents (pypdfium2 → pdfminer.six → OCR fallback)
  - Microsoft Word (.docx)
  - HTML documents (BeautifulSoup + lxml)
  - Code files (.py, .js, .ts, .java, .cpp, .c, .h, etc.)
  - Images with OCR (.png, .jpg, .jpeg, .gif, .bmp, .tiff) - requires Tesseract
  - RTF documents

- **Search Capabilities**
  - Hybrid scoring: 0.45×cosine + 0.55×BM25 + 0.20×exact + 0.10×position
  - Context snippets with configurable radius
  - Pagination support
  - Case-sensitive and exact matching options
  - Deduplication at file level (best chunk per file)
  - Configurable result limits

- **Performance Characteristics**
  - ~300 files/min indexing speed (BFS level-by-level)
  - ~150ms search latency
  - ~1.2GB memory usage
  - Tested with 10M files, 100M chunks
  - Smart file exclusions for system directories

### Technical Specifications

- **Embedding Model**: sentence-transformers/all-MiniLM-L6-v2 (384 dimensions)
- **Vector Database**: Qdrant with HNSW optimization (m=32, ef_construct=256)
- **Lexical Search**: SQLite FTS5 with BM25 ranking and Porter stemming
- **Indexing**: Single-threaded BFS with checkpointing
- **Batch Sizes**: 1024 embedding batch, 4000 upsert batch
- **Memory Usage**: ~1.2GB total system memory
- **Device Support**: CPU, Apple Silicon MPS (GPU acceleration)

### Configuration

- Comprehensive config.yaml with all options
- Environment variable support for overrides
- Sane defaults for common use cases
- Configurable scoring weights and search parameters
- Extensible file type configuration

### CLI Commands (v1.0)

```bash
# Indexing
python3 local-agent/cli.py bfs-index ~/Documents
python3 local-agent/cli.py bfs-index ~/Documents --max-items 500 --ocr

# Searching
python3 local-agent/cli.py find "machine learning" --show-context
python3 local-agent/cli.py find "resume" --exact --max-results 10

# System Management
python3 local-agent/cli.py status
python3 local-agent/cli.py reset-db

# Benchmarking
python3 -m search.bench --paths ~/Documents
```

### Documentation

- Complete README with quick start guide and roadmap
- Detailed installation instructions for macOS, Linux, Windows
- Architecture documentation with data flow diagrams
- Contributing guidelines with development priorities
- ChatGPT/AI assistant guide for code understanding
- Comprehensive changelog

### Known Limitations (v1.0)

- **LLM Q&A**: `ask` command is placeholder only (planned for v2.0)
- **No File Watching**: Manual re-indexing required for file changes
- **Single-threaded BFS**: Sequential level processing (parallel planned for v2.0)
- **No Root Scanning**: System-wide indexing safety features incomplete
- **Large PDFs**: Memory intensive for PDFs >100 pages
- **OCR Speed**: Image OCR processing is slow

## [0.9.0] - 2024-01-XX (Pre-release)

### Added
- Initial implementation of core search functionality
- Basic file type support (text, PDF, HTML)
- Simple vector storage with JSONL fallback
- Basic CLI interface
- Sequential processing pipeline

### Changed
- Improved error handling
- Better file parsing reliability
- Enhanced search result formatting

### Fixed
- Memory leaks in file processing
- Search result accuracy issues
- File permission handling

## [0.8.0] - 2024-01-XX (Alpha)

### Added
- First working prototype
- Basic document indexing
- Simple text search
- File system scanning
- Vector embeddings with sentence-transformers

### Known Issues
- Limited file type support
- No concurrent processing
- Basic error handling
- No configuration system

---

## Legend

- **Added** for new features
- **Changed** for changes in existing functionality
- **Deprecated** for soon-to-be removed features
- **Removed** for now removed features
- **Fixed** for any bug fixes
- **Security** for vulnerability fixes
