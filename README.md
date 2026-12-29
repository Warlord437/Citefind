<p align="center">
  <img src="https://raw.githubusercontent.com/Warlord437/citefind/main/assets/banner.svg" alt="Citefind: private research memory. Find the exact quote and page in your own files, and give any AI model cited answers from them. Runs on your computer, free and open source." width="100%">
</p>

<p align="center">
  <a href="https://github.com/Warlord437/citefind/actions/workflows/ci.yml"><img src="https://github.com/Warlord437/citefind/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <img src="https://img.shields.io/badge/python-3.10%2B-3776ab?logo=python&logoColor=white" alt="Python 3.10+">
  <img src="https://img.shields.io/badge/license-MIT-22c55e" alt="License: MIT">
  <img src="https://img.shields.io/badge/runs-100%25%20local-6d5efc" alt="Runs 100% local">
  <img src="https://img.shields.io/badge/MCP-server-18b8a6" alt="MCP server">
  <a href="https://github.com/Warlord437/citefind/stargazers"><img src="https://img.shields.io/github/stars/Warlord437/citefind?style=flat&color=f5b301" alt="GitHub stars"></a>
</p>

<p align="center">
  <b>Private research memory: local semantic search for your PDFs, papers and notes, with the exact quote and page.</b><br>
  Give Claude, Cursor and other AI agents cited, checked answers through MCP. Runs on your computer. No account, no cloud, no telemetry.
</p>

<p align="center">
  <a href="https://warlord437.github.io/Citefind/"><b>Website</b></a> ·
  <a href="#try-it-in-a-minute">Try it</a> ·
  <a href="#see-it">Screenshots</a> ·
  <a href="#use-it-with-ai-assistants-and-agents">AI and agents</a> ·
  <a href="#documentation">Docs</a> ·
  <a href="https://github.com/Warlord437/citefind/blob/main/CONTRIBUTING.md">Contribute</a>
</p>

<p align="center">
  <img src="https://raw.githubusercontent.com/Warlord437/citefind/main/assets/demo.gif" alt="Searching sample files by meaning, then the folder map and the 3D map of files" width="880">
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

You read something once, in a paper, a report or your own notes. You remember
what it said, not where. Citefind reads your PDFs and documents and lets you
ask for it the way you would ask a person. Each result shows the file, the page
and the exact sentence, so you can quote it and check it.

The same index is a memory for AI assistants and agents. Connect Claude,
ChatGPT, a local Llama or any MCP client, and the model answers from your files
with quotes and page numbers you can verify.

## Try it in a minute

You need Python 3.10 or newer.

```bash
pip install citefind
citefind demo --papers        # six sample papers, answered with citations
```

The base install searches on ONNX Runtime, with no PyTorch. On the first run
in a terminal, Citefind offers optional parts with their download sizes: the
claim check (a model that checks each saved claim against its source), GPU
search, and reading scanned PDFs. Run `citefind setup` any time to add them,
or `pip install "citefind[claim-check]"` directly.

```
"plastic particles found in lake fish guts"
   1. Haugen et al. 2022, p. 2
      Microplastic Particles in the Digestive Tracts of Freshwater Fish from Three Lakes
      "Plastic particles were found in the gut of 41 percent of the fish."
```

The sample papers are invented for the demo. Then point it at your own files:

```bash
citefind index ~/Papers                  # read a folder once
citefind find "sleep and memory"         # search from the terminal
citefind serve --watch                   # web UI on 127.0.0.1:8000: add files or folders, kept in sync
citefind zotero                          # or index the PDFs in your Zotero library
```

The first run downloads the embedding model (about 90 MB). After that
everything works offline.

## See it

<table>
  <tr>
    <td width="50%"><img src="https://raw.githubusercontent.com/Warlord437/citefind/main/assets/search.png" alt="Search results with file type, folder and match score"><br><sub><b>Search by meaning.</b> Each result shows the file, its folder, the matching passage and a score.</sub></td>
    <td width="50%"><img src="https://raw.githubusercontent.com/Warlord437/citefind/main/assets/folder-map.png" alt="Folder map with a live feed of new and changed files"><br><sub><b>Folder map.</b> See where your files live, zoom into any folder, watch new files arrive.</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="https://raw.githubusercontent.com/Warlord437/citefind/main/assets/graph-3d.png" alt="3D map of indexed files grouped by folder"><br><sub><b>3D map.</b> Every indexed file as a point, grouped by folder and type.</sub></td>
    <td width="50%"><img src="https://raw.githubusercontent.com/Warlord437/citefind/main/assets/memory-cli.png" alt="Terminal connecting Claude Desktop and saving and recalling notes"><br><sub><b>Memory for AI.</b> One command connects Claude Desktop; you save notes and agents recall them later.</sub></td>
  </tr>
</table>

<sub>Screenshots use sample files from this repo.</sub>

## What it does

- **Finds passages by meaning and by exact words**: semantic search and BM25
  keyword search in one ranking, about 20 ms per search on a 25,000 file index
  in our tests.
- **Cites the page**: each result has the file or paper, the page and the
  sentence that matched. With Zotero, citations read `Okafor et al. 2021, p. 3`.
- **Reads your documents**: PDF, Word, HTML, Markdown, text and RTF, plus
  images with optional OCR.
- **Stays in sync**: `serve --watch` follows new, changed, moved and deleted
  files.
- **Shows your folders**: a folder map and a 3D map of everything indexed.

## Use it in your code

```python
import citefind

cf = citefind.open()                                   # your config and index
for hit in cf.search("sleep and memory", k=3):
    print(hit.citation, hit.quote)

r = cf.check("Sleep helps memory.", source="Title: Sleep study")
print(r.verdict, r.evidence)                           # certified, with the sentence that backs it

with cf.task("review-17", agent="my-agent") as t:      # agent memory: every save is checked
    t.save("The study ran for two weeks.", source="sleep-study.pdf")
    t.note("Sample size may be in the appendix")       # a draft, this task only

report = cf.check_answer(model_answer)                 # each sentence against your files
print(report.ok, [c.claim for c in report.flagged])

notes = cf.handoff("review-17")                        # what the next agent should read
next_prompt = "Answer from these notes only.\n" + notes["text"]
```

A source can be a path, a file name or a document's title. With the claim
check on (`citefind setup`), Citefind finds the sentence itself when the quote
is missing or slightly off, and certifies a claim only when that sentence
backs it. When a file contradicts a claim, Citefind keeps the file's own
sentence as a corrected line. `cf.handoff(task)` gives the next agent one clean
list: the task's proven facts and corrected lines, checked against their files
now, with each record's claim, quote, whole sentence, source, version, verdict
and what it was built on. Wrong claims and guesses are left out. A note built
on another note can name that note as its source, and Citefind reads its file.
See [examples/](examples/).

## Use it with AI assistants and agents

```bash
citefind connect claude-desktop --write   # Claude Desktop, with page citations
citefind connect cursor --write           # Cursor
claude mcp add citefind -- citefind mcp   # Claude Code or any MCP client
citefind connect --list                   # Ollama, OpenAI, Groq, Open WebUI and more
```

Agents get tools to search your files and quote sources. They only read unless
you let them keep their own notes, with one memory space per agent. They work through MCP, an OpenAPI tool server
or a small Python client. See [docs/AI.md](https://github.com/Warlord437/citefind/blob/main/docs/AI.md).

### Let agents check and keep facts (fact engine)

Every MCP connection also gets `check_claims`: an agent sends the claims it
wants to make, each with the exact quote and the file, and hears back which
quotes are in your files right now, with the page or line. Use it for a
draft's citations or for what a pull request says about your code. It saves
nothing. `search_facts` and `get_fact` read facts that are Certified against
their sources.

To let an agent save facts too, add `--allow-facts`. A fact is Certified only
when Citefind finds its quote in a trusted source, and a file that changes
while the agent's session is open can't certify anything, so an agent can't
vouch for a file it wrote. To check code, add your repository to
`engine.code_roots` in `config.yaml`.

A found quote proves the words exist, not that the claim says the same thing,
so every fact also records where its claim's words differ from the source's:
a claim of "evening coffee" against a source that says "morning tea" comes back
with exactly that. For a stricter gate, `pip install "citefind[claim-check]"`
and set `engine.claim_check: contradiction`: a model then keeps a fact a draft
when the source contradicts it, and offers the closest real sentence when a
quote isn't found.

**Claude Desktop**

```bash
citefind connect claude-desktop --write                  # read and check
citefind connect claude-desktop --write --allow-facts    # also save facts
```

Then quit and reopen Claude Desktop.

**Claude Code**

```bash
claude mcp add citefind -- citefind mcp                  # read and check
claude mcp add citefind -- citefind mcp --allow-facts    # also save facts
```

Add `--scope user` after `add` to use it in every project.

**Cursor**

```bash
citefind connect cursor --write --allow-facts
```

Or add it to `~/.cursor/mcp.json` by hand:

```json
{ "mcpServers": { "citefind": { "command": "citefind", "args": ["mcp", "--allow-facts"] } } }
```

Then restart Cursor. In every app, use the full path to `citefind` (from
`which citefind`) if the app doesn't see your shell's `PATH`. See
[docs/ENGINE.md](https://github.com/Warlord437/citefind/blob/main/docs/ENGINE.md) for how facts are checked.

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

## Privacy

- Your files, their text and the index stay in folders on your computer
  (`~/.citefind` by default). Nothing is sent anywhere and there is no
  telemetry.
- The only download is the embedding model on first run. The web UI also loads
  its fonts and the 3D graph library (pinned with an integrity hash) from
  public CDNs; the command line does not.
- The web UI listens on `127.0.0.1` only, has no login, and refuses requests
  for other host names. See [SECURITY.md](https://github.com/Warlord437/citefind/blob/main/SECURITY.md).

## Documentation

Start at the website: [warlord437.github.io/Citefind](https://warlord437.github.io/Citefind/), with use cases, the architecture and the benchmark.

- [Install](https://github.com/Warlord437/citefind/blob/main/docs/INSTALL.md): platforms, extras, Docker, moving from `local-agent`
- [Usage](https://github.com/Warlord437/citefind/blob/main/docs/USAGE.md): commands, live updates, web UI, configuration, troubleshooting
- [AI assistants and agents](https://github.com/Warlord437/citefind/blob/main/docs/AI.md): MCP tools, memory API, connecting apps
- [Research and Zotero](https://github.com/Warlord437/citefind/blob/main/docs/RESEARCH.md): paper details, the research demo, search quality score
- [Architecture](https://github.com/Warlord437/citefind/blob/main/docs/ARCHITECTURE.md): how indexing and ranking work
- [Fact engine](https://github.com/Warlord437/citefind/blob/main/docs/ENGINE.md): Certified facts that stay tied to the words of their sources

> **Renamed from Local-Agent.** The `local-agent` command, `LA_*` variables,
> the `~/.local-agent` folder and existing AI app connections keep working for
> one release. See [moving from local-agent](https://github.com/Warlord437/citefind/blob/main/docs/INSTALL.md#moving-from-local-agent).

## Contributing

Issues and pull requests are welcome. See [CONTRIBUTING.md](https://github.com/Warlord437/citefind/blob/main/CONTRIBUTING.md)
for setup, tests and the roadmap. Release notes are in
[CHANGELOG.md](https://github.com/Warlord437/citefind/blob/main/CHANGELOG.md).

## License

[MIT](https://github.com/Warlord437/citefind/blob/main/LICENSE)
