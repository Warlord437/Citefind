# The fact engine

Citefind's fact engine keeps one promise: **every fact served as Certified has a quote that is present, right now, in a source you trust.** A source is a page of an indexed document or lines of a code file. When the source changes and the words are gone, the fact turns stale.

One engine serves every use of Citefind that needs claims to stay tied to evidence:

- **Draft check (planned for 2.3):** mark which sentences of a draft your own papers back, with page and words.
- **PR claim check (planned for 2.3):** mark which claims in a pull request description the changed code backs.
- **Shared memory for agents:** facts several agents can read and build on, where one agent's guess can't pass as a sourced fact.
- **The January benchmark:** error spread between agents with plain shared memory versus Certified facts.

People and agents use the same facts through the same calls.

## Layers

```mermaid
flowchart LR
    subgraph Sources
        D[DocumentSource<br/>indexed PDFs, Word, Markdown]
        C[CodeSource<br/>files under code_roots]
        X[more adapters later]
    end
    N[normalize + find_quote] --> G
    D --> N
    C --> N
    X --> N
    G[Gate<br/>only way to Certified] --> S[(FactStore<br/>facts.db)]
    W[Watcher events] --> K[Coherence<br/>source_changed]
    K --> S
    R[Check on read] --> S
    S --> L[Library API]
    L --> M[MCP tools]
    L --> H[HTTP API]
    L --> CLI[CLI]
    M --> A1[Agents]
    CLI --> A2[Draft check, PR check]
```

| Layer | Module | Job |
| --- | --- | --- |
| Sources | `citefind/engine/sources.py` | Read a source's current text, give its version, turn a span into a page or line range |
| Locator | `citefind/engine/normalize.py`, `locate.py` | Find a quote exactly, after unifying case, ligatures, quote marks, dashes, spaces and line-break hyphens |
| Gate and coherence | `citefind/engine/core.py` | Certify, check on read, re-check on change, end of task, lineage |
| Store | `citefind/engine/store.py` | Facts, parents, tasks and an event log in `<store>/facts.db` |
| Queries | `citefind/engine/query.py` | Django-style filters with a fixed list of fields |
| Python API | `citefind/engine/library.py` | `Library`, `Whiteboard` |

### Sources

Each source kind is an adapter with four methods: `trusted(path)`, `version(path)`, `read(path)` and, through the returned `SourceText`, `locate(start, end)`.

- **`DocumentSource`** reads text back from Citefind's own index. Each passage's words sit at their word offset in the document, so laying the passages back on their offsets rebuilds the extracted text that search and citations already use, with page numbers, without parsing the PDF again. `version` is the hash of that text, stored by the indexer. Only indexed files count, and `engine.trusted_roots` can narrow that to some folders.
- **`CodeSource`** reads files from disk, only under `engine.code_roots`. `version` is the SHA-256 of the file's bytes, and spans become line ranges.

A new kind of source (a web page snapshot, a Zotero note, a database row) is a new adapter registered in `SourceRegistry`. The gate, the store and every use above stay the same.

## Facts

| Field | Meaning |
| --- | --- |
| `text` | The claim, in the writer's words |
| `quote`, `source_kind`, `source_path` | The words that back it and where they are |
| `source_version`, `span_start`, `span_end` | The fingerprint: source version and the quote's position in it |
| `page`, `page_end`, `line_start`, `line_end` | Where a person finds it |
| `state`, `scope`, `reason` | See below; `reason` says why a fact isn't Certified, or what was corrected |
| `agent`, `task`, `tags` | Who wrote it, on which task |
| `needs_review` | A fact it was built from went stale |

Every change is also written to `fact_events`, so each fact has a history: certified, moved, stale, restored, archived.

### States

| State | Meaning | Who can read it |
| --- | --- | --- |
| `draft` | No quote, or the quote wasn't found in a trusted source | The task's whiteboard (`scope = task`) or the agent that wrote it (`scope = agent`) |
| `certified` | Quote found, fingerprint stored | Everyone (`scope = shared`) |
| `stale` | Was Certified; the source changed and the quote is gone | Everyone, marked stale |
| `archived` | A draft left at the end of its task, or archived by request | Kept for history |

```mermaid
stateDiagram-v2
    [*] --> draft: no quote, or not found
    [*] --> certified: quote found in a trusted source
    draft --> certified: end of task, quote now found
    draft --> archived: end of task, no quote found
    certified --> certified: source changed, quote moved
    certified --> stale: source changed, quote gone
    stale --> certified: words come back
    certified --> archived: by request
```

## Rules

1. **Only the gate certifies.** Callers pass a quote and a source, never a state.
2. **Own quote only.** A fact built from other facts stays a draft unless it brings its own quote. Two real parents can't lend standing to a claim they don't support.
3. **Quotes need substance.** At least `engine.min_quote_words` words (default 4), so "the results" can't back anything.
4. **A file changed during a task can't certify that task's facts.** An agent can't write a file and then quote it. Indexed documents keep whole-second times, so the same second counts as during the task.
5. **Exact matching, no fuzzy match.** Normalisation covers what extractors change; anything else is a miss, reported as one.

## Paths

**Write.** `Library.save(text, quote=..., source=...)` picks the adapter, checks trust, reads the source, finds the quote, applies rule 4, and stores the fact as Certified with its fingerprint, or as a draft with a reason. A page or line hint only orders matches; if the quote is elsewhere, the real page is stored and `reason` says so.

**Read.** Every Certified fact returned by `get` or a query is checked first: the source's current version is compared with the stored one. For a document that is one row from the index; for code it is one file hash. If it differs, the quote is searched for again: found means the position is updated (`moved`), missing means `stale`. A query for Certified facts never returns one that turned stale while being checked.

**Change.** `Library.source_changed(path)` re-checks every Certified or stale fact quoting that file, or any file under that folder, and marks facts built on newly stale ones as `needs_review`. The next pull request connects it to the folder watcher, so this happens as files change.

**End of task.** `Whiteboard.end()` tries once more to certify the task's drafts that carry a quote, and archives the rest.

## Queries

```python
from citefind.engine import Library

lib = Library()
lib.certified.filter(source__kind="code", source__path__startswith="/repo/pkg")
lib.facts.filter(agent="reviewer", state__in=["draft", "stale"]).order_by("-created")[:20]
lib.facts.filter(tags__contains="methods").exclude(needs_review=True)
```

Fields: `id, text, state, scope, agent, task, quote, reason, source__kind, source__path, source__version, page, line, line_start, line_end, needs_review, created, updated, checked, tags`. Lookups: `exact, iexact, in, contains, icontains, startswith, endswith, gt, gte, lt, lte, isnull`. Field names are checked against this list and values are always bound parameters, so no caller text reaches SQL.

## Settings

```yaml
engine:
  code_roots: ["~/code/my-repo"]   # repositories whose files can back facts
  trusted_roots: []                 # if set, only indexed documents under these folders count
  min_quote_words: 4
paths:
  facts: null                       # default: <store>/facts.db
```

## How it scales

| Pressure | What handles it now | What changes when it grows |
| --- | --- | --- |
| Many facts per source | `facts_source` index; a change re-checks only that file's facts | Batch re-checks per file version instead of per fact |
| Many reads | Check on read is one version compare; text is read only after a change | Cache versions per request; the watcher pushes changes instead of reads polling |
| Large repositories | Code is read per file, capped at 2 MB, only under `code_roots` | Use git object ids as versions so unchanged files cost nothing |
| Many agents | One shared store, scopes for drafts, an event log | One server process as the single writer, agents over MCP or HTTP |
| Teams and labs | Not yet | The tables are plain SQL, so the store can move to Postgres with per-user keys |
| New kinds of source | `SourceRegistry` adapters | Web snapshots, Zotero notes, issue trackers |

## Limits

- **A true quote can back a wrong claim.** Matching proves the words exist, not that they support the claim. The draft and PR checkers will say "partly backed" where the quote and the claim share little, and a support score from a small entailment model is planned for 2.4 as a label, never as a gate.
- **Poison inside a trusted folder passes.** If false text sits in a file you trust, quoting it certifies it. `trusted_roots` and `code_roots` decide what counts.
- **Documents are checked against the index.** An edit to a PDF is seen once the file is re-indexed, which the watcher does within seconds when it runs. Code is read from disk on every check.
- **Scanned PDFs and odd layouts** can extract text that no quote matches. That shows as a draft with "quote not found", never as a wrong Certified fact.

## Built so far, and next

| Piece | Status |
| --- | --- |
| Sources for documents and code, normalisation, quote finder | This pull request |
| Gate, rules 1 to 5, check on read, re-check on change, lineage, end of task | This pull request |
| Fact store with history, Django-style queries, `Library` and `Whiteboard` | This pull request |
| Watcher hook, MCP tools, CLI (`citefind facts`) | Next pull request |
| `citefind check` for drafts, `citefind check-pr` | 2.3 |
