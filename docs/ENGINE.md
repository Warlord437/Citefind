# The fact engine

Citefind's fact engine keeps one promise: **every fact served as Certified has a quote that is present, right now, in a source you trust.** A source is a page of an indexed document or lines of a code file. When the source changes and the words are gone, the fact turns stale.

One engine serves every use of Citefind that needs claims to stay tied to evidence:

- **Claim check (2.3):** every fact records where its claim's words differ from its quote's, and an optional model keeps a fact a draft when the source contradicts the claim.
- **Draft check (planned):** mark which sentences of a draft your own papers back, with page and words.
- **PR claim check (planned):** mark which claims in a pull request description the changed code backs.
- **Shared memory for agents:** facts several agents can read and build on, where one agent's guess can't pass as a sourced fact.
- **The January benchmark:** error spread between agents with plain shared memory versus Certified facts.

People and agents use the same facts through the same calls. Dashed boxes in the drawings below are planned, not built yet.

## 1. The parts and how they connect

```mermaid
flowchart TB
    subgraph IN["Your files"]
        PDF["Papers and notes<br/>PDF, Word, Markdown"]
        REPO["Code repositories<br/>under engine.code_roots"]
    end
    subgraph TODAY["Citefind today"]
        IDX["Indexer<br/>extracts text, splits passages,<br/>keeps word offsets and pages"]
        CAT[("catalog.db<br/>files, passages, text hash")]
        VEC[("Qdrant<br/>passage vectors")]
        WATCH["Folder watcher<br/>re-indexes changed files"]
    end
    subgraph ENGINE["Fact engine: citefind/engine"]
        DS["DocumentSource<br/>rebuilds a document's text<br/>from catalog.db, with pages"]
        CS["CodeSource<br/>reads files from disk,<br/>with line numbers"]
        LOC["Locator<br/>normalize + find_quote<br/>exact match only"]
        GATE["Gate<br/>the only way to Certified<br/>applies the rules"]
        CLM["Claim check<br/>differences always,<br/>model optional"]
        COH["Coherence<br/>check on read<br/>source_changed"]
        STORE[("facts.db<br/>facts, parents,<br/>events, tasks")]
        QRY["Query layer<br/>Django-style filters"]
    end
    subgraph ACCESS["Ways in"]
        LIB["Python Library<br/>and Whiteboard"]
        MCP["MCP tools"]
        CLI["CLI: citefind facts<br/>(planned)"]
        HTTP["HTTP API<br/>(planned)"]
    end
    subgraph APPS["What uses it"]
        DRAFT["Draft check<br/>(planned)"]
        PRC["PR claim check<br/>(planned)"]
        AG["Agents sharing memory"]
        BENCH["January benchmark"]
    end
    PDF --> IDX
    IDX --> CAT
    IDX --> VEC
    WATCH --> IDX
    CAT --> DS
    REPO --> CS
    DS --> LOC
    CS --> LOC
    LOC --> GATE
    GATE --> CLM
    GATE --> STORE
    COH --> STORE
    COH --> LOC
    WATCH -- "source_changed" --> COH
    STORE --> QRY
    QRY --> LIB
    GATE --> LIB
    LIB --> MCP
    LIB --> CLI
    LIB --> HTTP
    MCP --> AG
    MCP -- "check_claims" --> DRAFT
    MCP -- "check_claims" --> PRC
    CLI --> DRAFT
    CLI --> PRC
    LIB --> BENCH
    classDef planned stroke-dasharray: 5 5
    class CLI,HTTP,DRAFT,PRC planned
```

Read it top to bottom.

- **Your files.** Two kinds of file can back a fact. Documents (PDF, Word, Markdown, text) go through Citefind's normal indexing. Code lives in repositories that you name in `engine.code_roots`; the engine reads those files straight from disk.
- **Citefind today.** The indexer, the catalog and the vector store already exist and are unchanged by the engine. The indexer extracts each document's text, splits it into passages of about 180 words, and stores for each passage its words, the word offset where it starts in the whole document, its first page and the word offsets where page breaks fall inside it. It also stores a hash of the document's whole extracted text. These stored offsets are what let the engine rebuild a document's text later without opening the PDF. The watcher re-indexes a file when it changes.
- **The engine.** Two source adapters turn a path into "the text as Citefind sees it now, plus a version". The locator finds a quote in that text. The gate decides whether a fact is Certified, and is the only code that can make it so. Coherence keeps stored facts honest after they are saved: on every read, and whenever a source changes. The store keeps facts in their own database, `facts.db`, apart from the search index. The query layer answers Django-style filters.
- **Ways in.** The engine is a Python library (`Library` and `Whiteboard`) with MCP tools on top of it (`check_claims`, `search_facts`, `get_fact`, and with `--allow-facts` the write tools). CLI commands and HTTP routes are planned on the same library, so people and agents use one code path.
- **What uses it.** The two planned checkers, agents sharing memory, and the January benchmark all go through the library.

The one new line from the existing system into the engine is the arrow from the watcher to coherence: after each batch of re-indexed files, the watcher calls `source_changed` for each one. Check on read also catches any change the watcher missed.

## 2. What a fact is

```mermaid
erDiagram
    TASKS ||--o{ FACTS : "drafts on its whiteboard"
    FACTS ||--o{ FACT_EVENTS : "history"
    FACTS ||--o{ FACT_PARENTS : "is child in"
    FACTS ||--o{ FACT_PARENTS : "is parent in"
    FACTS {
        text id PK "f_ plus 16 hex"
        text text "the claim"
        text state "draft, certified, stale, archived"
        text scope "shared, task or agent"
        text agent "who wrote it"
        text task "task id or empty"
        text tags "JSON list"
        text reason "why not certified, or what was corrected"
        text quote "the backing words"
        text source_kind "document or code"
        text source_path "file the quote is in"
        text source_version "text hash or file hash"
        int span_start "quote start in source text"
        int span_end "quote end"
        int page "first page, documents"
        int page_end "last page if it spans two"
        int line_start "first line, code"
        int line_end "last line, code"
        int needs_review "a parent went stale"
        real created_at
        real updated_at
        real checked_at "last check against source"
        text differences "JSON: where the claim's words differ"
        text claim_check "JSON: model, contradiction score"
    }
    FACT_PARENTS {
        text child_id PK
        text parent_id PK
    }
    FACT_EVENTS {
        int seq PK
        text fact_id FK
        real at
        text event "certified, drafted, moved, stale, restored, archived, parent_changed"
        text state_from
        text state_to
        text detail "JSON"
    }
    TASKS {
        text id PK
        text agent
        real started_at
        real ended_at
    }
```

A fact is one row in `facts`. The fields fall into six groups.

- **The claim:** `text` is what the writer says, in their own words. `tags` are free labels.
- **The evidence:** `quote` is the exact words that back the claim. `source_kind` says which adapter reads it (`document` or `code`) and `source_path` says which file.
- **The fingerprint:** `source_version` is the version of the source when the quote was last found. For a document it is the hash of the extracted text that the indexer stored; for code it is the SHA-256 of the file's bytes. `span_start` and `span_end` are the quote's character positions in that text. Together they say exactly which words, in exactly which version, back the fact.
- **The human location:** `page` and `page_end` for documents, `line_start` and `line_end` for code. These are what a person reads: "client.py:7" or "retina-paper.pdf, p. 5".
- **The claim check:** `differences` lists where the claim says something its quote's sentences don't, such as `[{"claim": "evening coffee", "source": "morning tea"}]`, or is null when there are none. `claim_check` holds the model's name and its contradiction and entailment scores when the optional check is on, or why it was skipped.
- **The status:** `state` is one of draft, certified, stale or archived. `scope` says who can see it: `shared` for Certified facts, `task` for drafts on a task's whiteboard, `agent` for drafts saved outside a task. `reason` says, in words, why a fact is not Certified ("quote not found in the source") or what was corrected ("quote is on page 5, not page 2"). `needs_review` is set when a fact this one was built from went stale. `checked_at` is the last time the fact was checked against its source.

Three small tables sit beside it:

- **`fact_parents`** links a fact to the facts it was built from. A fact can have many parents and many children. The engine uses these links only to pass a warning down (`needs_review`), never to pass trust down. Every fact read from the store carries them as `built_on`.
- **`fact_events`** records every change of every fact, in order: created as certified or drafted, moved, stale, restored, archived, parent changed. Each row keeps the state before and after and a small JSON detail, such as the reason or the new location. This is the audit trail: you can always ask why a fact is in the state it is.
- **`tasks`** records when each task started and ended. These windows are what rule 4 below checks against: a file that changed while any task was open can't certify facts.

The schema is plain SQL apart from SQLite's JSON functions for tags, so the same tables can move to Postgres for a team server later.

## 3. How a fact gets saved: the gate

```mermaid
flowchart TD
    A["save(text, quote, source, page or line,<br/>agent, task, parents, tags)"] --> B{"Text empty or<br/>over 8,000 characters?"}
    B -- yes --> X1["Refused: EngineError"]
    B -- no --> C{"Every parent id<br/>exists?"}
    C -- no --> X2["Refused: unknown parent"]
    C -- yes --> D{"A source? named by path,<br/>file name or title"}
    D -- no --> DR1["Draft<br/>reason: no source, or<br/>built on other facts and<br/>needs a quote of its own"]
    D -- yes --> E{"Quote has at least<br/>min_quote_words words?"}
    E -- no --> DR2["Draft<br/>reason: quote too short"]
    E -- yes --> F{"Path under a<br/>code root?"}
    F -- yes --> G1["CodeSource"]
    F -- no --> G2["DocumentSource"]
    G1 --> H{"Source trusted?"}
    G2 --> H
    H -- no --> DR3["Draft<br/>reason: not a folder you trust"]
    H -- yes --> I["Read the current text<br/>and its version"]
    I -- "missing, not indexed,<br/>too large" --> DR4["Draft<br/>reason: source unavailable"]
    I --> J["Normalise source and quote:<br/>case, ligatures, quote marks,<br/>dashes, spaces, line-break hyphens"]
    J --> K{"Exact match on word<br/>boundaries? page or line<br/>hint only orders matches"}
    K -- no --> PK{"Claim check on and a sentence<br/>holds 60% of the claim's words?"}
    PK -- no --> DR5["Draft<br/>reason: quote not found"]
    PK -- yes --> PS["Citefind picks that sentence;<br/>it must also be supported"]
    PS --> L
    K -- yes --> L{"File changed while any<br/>agent task was open?"}
    L -- yes --> DR6["Draft<br/>reason: source changed while<br/>an agent task was open"]
    L -- no --> M["Locate: page or line range<br/>Fingerprint: version, span start, span end"]
    M --> CL["Line up the claim with the sentences<br/>around the quote: keep differences"]
    CL --> CC{"Claim check on, and the model says<br/>the source contradicts the claim?"}
    CC -- yes --> DR7["Draft<br/>reason: the source contradicts this claim,<br/>with the swapped words"]
    CC -- no --> N{"Hint points elsewhere?"}
    N -- yes --> O["Keep the real page or line,<br/>note it in reason"]
    N -- no --> P["Certified, scope shared,<br/>sealed"]
    O --> P
    P --> Q[("Write fact row, parent links<br/>and a 'certified' event")]
    DR1 & DR2 & DR3 & DR4 & DR5 & DR6 & DR7 --> R[("Write draft row: scope task if in a task,<br/>else agent; event 'drafted'")]
```

This is the write path, `Library.save(...)`, step by step.

1. **Basic checks.** Empty text, text over 8,000 characters, or a parent id that does not exist is refused with an error, and nothing is saved.
2. **No source, no certificate.** A fact with no source is saved as a draft. If it has parents, the reason says it was built on other facts and needs a quote of its own. This is rule 2: parents never lend their standing to a child. A fact with a source and no quote goes on: with the claim check on, Citefind picks the sentence (step 14).
   **Sources by name.** Models name sources the way people do. A source that isn't an indexed path or a file under a code root is looked up among the files you trust by file name, by name without the extension, or by the document's title, with "Title:" in front ignored: "Title: Evil Con Carne" and "evil con carne.txt" both find `Evil Con Carne.txt`. A near spelling (85% alike) counts too. It resolves only when exactly one trusted file fits; two files called `notes.txt` give `source_not_found` with both listed in `candidates`, so the caller gives the path. A relative path is tried under each code root. A place written after the name, as in "notes.txt, line 12", "report.pdf (p. 3)" or "notes.md:12", is dropped when the whole name finds no file.

   **A source that names another note (2.5).** Agents that build on earlier notes often give the note as the source ("n4", or a fact id) or give no source at all. When the source named doesn't resolve to a file and the fact names parents, or names a fact by its id, Citefind reads the quote in that fact's file, then in each parent's file, in that order, and runs every rule below as if the agent had named that file. Only the file is borrowed: the agent's own quote must be in it (Citefind picks no sentence from a borrowed file) and the claim check runs as usual, exactly as if the agent had named the file. So a wrong claim is caught here only when the claim check would catch it there: in a stress test that sent 25 notes built on planted notes through this route, 2 that the whole passage contradicts were certified, the same 2 as when the agent named the file. A parent with no file lends nothing. The history records which fact's file was read (`source_from_fact`). In the Dec 27 benchmark run this was the most common reason a note was held back: 108 of 403 held-back notes. It is rarer across a whole run: 227 of 5,617 notes the whole passage supports named a note or added a line number.
3. **Quote length.** A quote shorter than `engine.min_quote_words` words (default 4) makes a draft, because two or three words can be found almost anywhere. Words are counted between spaces, so "1.2.3.4" is one word. In Chinese, Japanese and Korean text every two characters count as a word. Prose also needs at least two words that carry meaning, so "one of the best" is refused. A code quote may instead be one line of at least 12 characters other than spaces, such as `MAX_RETRIES = 3`.
4. **Pick the adapter.** If the path is under one of your code roots, the code adapter reads it from disk, whatever kind the caller names, so a code file can't be checked against an older copy in the index. Otherwise the document adapter does. A prose file under a code root (`.md`, `.txt`, `.rst`, `.tex` and the like, such as a repository's README) is still read from disk and located by line, but its quotes are matched like a document's (case, quote marks and Markdown marks ignored), and the claim check reads it.
5. **Trust.** The document adapter trusts only files that are in the index, and, if you set `engine.trusted_roots`, only those under them. The code adapter trusts only text files under `engine.code_roots`, and never files in `.git`, `node_modules`, virtual environments, caches, `build` or `dist`, files the root's `.gitignore` names, or binary files. Anything else makes a draft.
6. **Read the source as it is now.** The adapter returns the current text and its version. A file that is missing, not indexed, or over 2 MB of code makes a draft with the reason "source unavailable".
7. **Normalise both sides.** The source text and the quote both go through the same normalisation: lower case, accents composed (so "e" plus a combining accent matches "é"), compatibility forms folded only where that keeps the meaning (the ligature "ﬁ" becomes "fi" and fullwidth "Ａ" becomes "a", but "10²" stays "10²" and "½" stays "½"), curly quotes to straight quotes and, in documents, double quote marks to single ones (an agent that writes its notes as JSON often turns "24" into '24'; code keeps the two apart), every kind of dash to "-", runs of spaces and line breaks to one space, soft hyphens and zero-width characters removed, quotation marks wrapped around the whole quote dropped, and Markdown's `*` and backtick marks dropped in documents. A hyphen at a line break (or the mark some PDF extractors put there) is read both ways, so "exam-" then "ple" on the next line matches "example", and "state-of-the-" then "art" matches "state-of-the-art". Code keeps its case: "return TRUE" doesn't match "return True". The normaliser keeps a map from every character it outputs back to the original text, so a match can be reported at its real place.
8. **Exact match on word boundaries.** The normalised quote must appear in the normalised source, character for character, and must start and end on a word boundary. So "safe to deploy" is not found in "unsafe to deploy", "dose was 10" is not found in "dose was 100", and "10" is not found in "10,000". There is no fuzzy matching (rule 5): a near miss is reported as a miss. If you gave a page or line hint, matches there are tried first, but a hint never makes a match.
9. **Agent-work rule.** If the source file changed while any task was open, the fact stays a draft (rule 4), whichever task it is saved under, or none. This stops an agent from writing a file and then quoting it to make its own claim look sourced, including by switching to a new task id or leaving the task out. The change time is the file's inode change time (ctime), which `os.utime` can't set back, so backdating a file doesn't hide the change. When the engine can't tell when a source changed (a document whose file is gone from disk) and a task is open, it refuses rather than guesses. A person editing files while no task is open is not affected; once agent work is over, any later edit by a person makes the file a usable source again.
10. **Locate and fingerprint.** The match's original span becomes a page range or a line range. The version, span start and span end are stored.
11. **Correct a wrong hint.** If you said page 2 and the quote is on page 5, the fact is still Certified, the real page is stored, and `reason` says so.
12. **Differences.** The claim is lined up word by word with the sentences around the quote, and the places where the claim says something those sentences have nowhere are kept in `differences`. "She drinks evening coffee before work" against "Every day she drinks morning tea before work" gives `claim says "evening coffee", source says "morning tea"`. Words only the source has, and the source's words in another order, show nothing. A swap between words that line up is paired with the source's words; at the start or end of the claim, the source side keeps as many words as the claim side has. When less than half the claim lines up, the claim is a rewording: swaps between lined-up words are still paired, so extra text around a swapped detail can't hide it, and its other new words are listed as words only the claim has. This needs no model and never blocks a fact: it shows a person or an agent what to look at.
13. **Claim check (optional).** With `engine.claim_check: contradiction`, a natural language inference model reads the quote's sentence with one sentence on each side and the claim, and gives the probability that both can't be true. At `engine.claim_check_threshold` (0.5) or more, the fact stays a draft, and the reason names the differences: "the source contradicts this claim (0.99): claim says "evening coffee", source says "morning tea"". A similarity score would not do this: "evening coffee" and "morning tea" are close in meaning, both drinks at a time of day, but they say different things. Code files skip the model, because it reads English prose; so do claims whose claim and source are both mostly outside Latin script, which go through the quote check alone. A claim in one script quoted from a source in another stays a draft, because the model can't compare them. `claim_check` says which. Prose files under a code root are not code, so the model reads them.
14. **Citefind picks the sentence.** Small models often reword a quote or leave it out. With the claim check on, when the quote is missing, too short or not in the source, Citefind takes the source sentence that holds the largest share of the claim's (or the quote's) meaningful words, if it holds 60% or more, and checks that sentence instead. A picked sentence must pass a stricter check than the agent's own quote: the model must say the sentences around it support the claim (entailment 0.5 or more), not only that they don't contradict it. The fact stores the picked sentence as its `quote`, the agent's words as `quote_given`, and `quote_by: citefind`; on re-check the support check runs again, and Citefind never picks a second sentence for a stored fact. With the check off nothing is picked, because a real sentence could then certify a claim it doesn't support; a quote that isn't found keeps the reason "quote not found in the source". Code is never picked: code quotes must match exactly.
    **By meaning, when no sentence holds the words (off by default).** With `engine.meaning_search: true` and the claim check on, when no sentence holds 60% of the claim's words, Citefind compares the claim with every sentence of the named source (up to 5,000) using the search model it already ships, and checks the three closest, closest first. The first one the model says supports the claim is certified as a picked sentence, with `claim_check.found_by: meaning`. A sentence found by meaning can never make a claim contradicted (rule 9), because it may be about something else: when none supports the claim, the claim is a draft with verdict `not_enough_proof`, and the closest sentence is kept on it as `closest` (sentence, source, place, similarity score), marked not proven. Sentence vectors are kept per source version, so asking about the same file again costs one claim embedding. It is off by default because it trades one kind of mistake for another: on WiCE, claims from Wikipedia that five people labelled, it raised the share of supported claims Citefind certified from 27.8% to 58.9%, and the share of claims people marked unsupported from 0.4% to 7.9%. Turn it on when finding more true notes matters more than letting a few wrong ones through.
15. **Whole sentences and corrected lines.** Every found quote also keeps the whole sentence around it, as `sentence` and in `evidence`, so a fragment like "is a song performed by Herman's Hermits" reaches the next agent with its subject. With `engine.correct` on (the default) and the claim check on, when the source contradicts a claim, Citefind saves the source's own sentence as a second fact, through the same gate: its text and quote are that whole sentence (the one holding the quote, or the sentence before or after it when that one holds more of the claim's words), tagged `corrected`, with `corrects` pointing to the wrong draft and the draft's `corrected_by` pointing to it. If a Certified fact with that sentence from the same version of the same file already exists, the draft is linked to it and nothing new is saved. The wrong claim stays a draft and is archived at the end of its task as before. `check()` saves nothing; it shows the line a save would keep as `correction`. A sentence from a poisoned file you trust is still saved this way: the folder is trusted.
16. **Verdict.** Every save and check ends in one word: `certified`, `contradicted` (the source says otherwise), `not_enough_proof` (no quote found, or a picked sentence that doesn't clearly support the claim) or `source_not_found` (no single trusted file has that name). `evidence` lists the sentence behind it, with its place and `picked_by` (`agent` or `citefind`), so a contradicted claim shows the sentence that contradicts it. `disputed` is reserved for when trusted sources disagree with each other; this version doesn't check that yet.
17. **Write.** A Certified fact gets scope `shared` and a "certified" event; a draft gets scope `task` or `agent` and a "drafted" event with its reason. Parent links are written in the same transaction.

Only this path can produce the state `certified`. No call takes a state from the caller.

## 4. How a fact is checked when it is read

```mermaid
sequenceDiagram
    autonumber
    participant U as Person or agent
    participant L as Library / QuerySet
    participant S as facts.db
    participant E as Engine
    participant A as Source adapter
    U->>L: get(id) or lib.certified.filter(...)
    L->>S: SELECT matching rows
    S-->>L: rows
    loop each row that is certified
        L->>E: check_row(row)
        E->>E: check the row's seal
        alt seal broken
            E->>S: state draft, reason 'changed outside the engine', event 'seal_broken'
        else seal holds
            E->>A: version(source_path)
            Note over A: Document: one row from catalog.db<br/>Code: SHA-256 of the file
            alt version unchanged
                A-->>E: same version
                E->>S: set checked_at
            else version changed or file gone
                E->>A: read(path) and find the quote again
                alt quote still there and claim not contradicted
                    E->>S: new version, span, page or line, differences, event 'moved' if it moved
                else quote gone, or claim check says contradicted
                    E->>S: state stale, reason, event 'stale'
                    E->>S: mark children needs_review, event 'parent_changed'
                end
            end
        end
        E-->>L: row as it stands now
    end
    L->>L: drop rows no longer in the requested state
    L-->>U: Fact objects
```

Every Certified fact is checked before anyone sees it, whether it is fetched by id or comes back from a query.

1. The library reads the matching rows from `facts.db`.
2. **Seal.** Each Certified row carries a seal: a keyed hash (HMAC-SHA-256) of its id, claim, quote, source, version, span and state, made by the engine when it certified the row. The key is in `facts.db.key`, readable only by you. A row whose seal doesn't match was changed outside the engine, for example by editing `facts.db` directly, so it is turned into a draft with the reason "record was changed outside the engine" and is not served as Certified.
3. For each Certified row it asks the row's adapter for the source's current version. This is cheap: for a document it is one row from `catalog.db`, for code it is one hash of one file.
4. **Same version:** nothing could have changed, so `checked_at` is updated and the fact is returned as it is.
5. **Different version, or the file is gone:** the adapter reads the source again and the locator looks for the quote again.
   - **Found:** the fact stays Certified. Its version, span and page or line are updated, and if the quote is at a new place a "moved" event records it; if it is where it was, no event is written. This is what happens when someone adds a paragraph above the quoted sentence, or a line above the quoted code. The differences are worked out again, and with the claim check on the model reads the new surroundings; if it now finds the claim contradicted, the fact turns stale with that reason.
   - **Not found:** the fact turns stale, with the reason, and a "stale" event. Every fact built on it, and every fact built on those, is marked `needs_review` with a "parent_changed" event.
6. **The query keeps its word.** A query for Certified facts remembers that it asked for Certified facts, so a row that turned stale while being checked is dropped from the result instead of being returned under the wrong label.

Stale facts are not re-read on every get. They come back only through a change check (next section).

Documents are checked against the index, not the file on disk. An edit to a PDF is seen once the file is re-indexed, which the watcher does within seconds when it runs. Code is read from disk, so every edit is seen on the next read.

## 5. What happens when a source changes

```mermaid
flowchart TD
    A["A file changes on disk"] --> B{"Kind of source"}
    B -- "document" --> C["Watcher re-indexes it:<br/>new passages, new text hash<br/>in catalog.db"]
    B -- "code" --> D["Nothing to re-index:<br/>the file itself is the source"]
    C --> E["source_changed(path)<br/>(called by the watcher)"]
    D --> E
    E --> F["Look up facts quoting this path,<br/>or any file under this folder<br/>(index on source_path)"]
    F --> G["Recheck each certified or stale fact:<br/>read the source, find the quote"]
    G --> H{"Outcome"}
    H -- "same version, same place" --> K1["kept: set checked_at"]
    H -- "found at a new place" --> K2["moved: new span and page or line"]
    H -- "was stale, words are back" --> K3["restored: certified again"]
    H -- "quote gone" --> K4["stale: reason saved"]
    K4 --> P["Walk fact_parents breadth first:<br/>every child, grandchild and so on<br/>gets needs_review"]
    K1 & K2 & K3 & P --> R["Return lists: kept, moved,<br/>restored, stale"]
```

`Library.source_changed(path)` re-checks every fact that quotes a file, or any file under a folder.

1. A file changes. For a document, the watcher re-indexes it, which writes new passages and a new text hash to `catalog.db`. For code, there is nothing to re-index, because the file itself is the source.
2. `source_changed(path)` finds the facts that quote that path, using the index on `source_path`. If the path is a folder, it takes every fact whose source is under it.
3. Each Certified or stale fact is checked the same way as on read, and gets one of four outcomes:
   - **kept:** same version, quote in the same place.
   - **moved:** the quote is still there, at a new place.
   - **restored:** the fact was stale and its words are back, so it is Certified again. A restore goes through rule 4: if the file changed while a task was open, the fact stays stale, so an agent can't bring a fact back by writing its words into the file.
   - **stale:** the quote is gone, or, with the claim check on, the source around it now contradicts the claim.
4. For every fact that turned stale, the engine walks the `fact_parents` links breadth first and marks every descendant `needs_review`. It does not turn them stale, because each descendant that is Certified rests on its own quote, which may still be true; it only warns that what it was built on changed.
5. The call returns the four lists, so a caller (the watcher, a CLI command, an agent) can report what changed.

The folder watcher calls it for every file it re-indexes, so facts turn stale when their words go and come back when they return (through rule 4). Code files are checked on every read, and the MCP tool `recheck_source` checks a file or folder on request.

## 6. The states a fact moves through

```mermaid
stateDiagram-v2
    [*] --> draft: saved without a found quote
    [*] --> certified: quote found in a trusted source
    draft --> certified: end of task, quote now found
    draft --> archived: end of task, no quote found
    certified --> certified: source changed, quote moved
    certified --> stale: source changed, quote gone or claim contradicted
    stale --> certified: words come back
    certified --> archived: archived by request
    stale --> archived: archived by request
    draft --> archived: archived by request
```

- **draft:** saved without a quote that the gate found. Visible only on its task's whiteboard (scope `task`) or to the agent that wrote it (scope `agent`). Never served as Certified.
- **certified:** the gate found the quote in a trusted source and stored the fingerprint. Visible to everyone (scope `shared`). Stays Certified as long as its words are in its source, even if they move.
- **stale:** was Certified, then its words disappeared from its source, or, with the claim check on, the source around them came to contradict the claim. Still visible, clearly marked, with the reason. It comes back to Certified on its own if the words return.
- **archived:** a draft left over at the end of its task, or any fact archived by request. Kept, with its history, but out of the way. Archiving a fact by request warns what was built on it: every fact built on it, and on those, is marked `needs_review`, as when a fact turns stale.

## 7. The whiteboard and the end of a task

```mermaid
sequenceDiagram
    autonumber
    participant W as Writer agent
    participant B as Whiteboard task-7
    participant E as Engine
    participant S as facts.db
    participant R as Reader agent
    W->>B: lib.whiteboard("task-7", agent="writer")
    B->>S: tasks row with started_at
    W->>B: note("Maybe the cache is the cause")
    B->>E: propose, no quote
    E->>S: draft, scope task
    W->>B: note("Timeout is 30 s", quote, source)
    B->>E: propose with quote
    E->>S: certified, scope shared
    R->>S: lib.certified.filter(...)
    S-->>R: sees the certified fact only, never the task's drafts
    W->>B: note("Deploys are safe", quote from a file written after started_at)
    E->>S: draft, reason: source changed while an agent task was open
    W->>B: end()
    B->>E: end_task("task-7")
    loop each draft of the task
        alt it has a quote that is now found and allowed
            E->>S: certified, scope shared, event 'certified'
        else no quote, or still not found
            E->>S: archived, reason 'task ended: ...'
        end
    end
    E->>S: tasks row gets ended_at
    E-->>W: lists of certified and archived ids
```

A whiteboard is scratch space for one task: an agent's or a person's rough notes while working, which nobody else needs to see.

1. `lib.whiteboard("task-7", agent="writer")` records the task and its start time.
2. A note without a quote ("Maybe the cache is the cause") is saved as a draft with scope `task`. Only the whiteboard (`board.facts`, `board.drafts`) shows it: `lib.facts` and `lib.drafts` leave other tasks' drafts out, and `lib.all` is there for when you do want everything.
3. A note with a quote that the gate finds is Certified straight away and becomes shared. Notes don't have to wait for the end of the task to become useful to others.
4. A note that quotes a file written while any task was open stays a draft, with the reason "source changed while an agent task was open". This is rule 4 at work, and it holds for other tasks and for saves with no task too.
5. `end()` goes through every draft of the task. A draft that carries a quote is tried once more, under the same rules, because the source may now be indexed or the quote may now be present. If it passes, it is Certified and shared. Every other draft is archived with the reason "task ended: ..." and stays in the history.
6. The task's end time is recorded and the lists of certified and archived ids are returned. A note for a task that has ended is refused; start a new task instead.

Nothing is promoted for being repeated or used often. The only way up is a found quote.

### Handing a task on to the next agent

`lib.handoff(task)` (also `cf.handoff(task)`, `board.handoff()`, `Engine.handoff(task)` and the read-only MCP tool `handoff`) is what the next agent should read from a task, in three groups:

- **proven:** the task's Certified facts, each checked against its source first, as on any read.
- **corrected:** lines Citefind saved from a source where the source contradicted a claim: what the file really says.
- **not_proven:** the source's closest line to a claim that couldn't be proven, found by meaning, marked to check before using.

Each record has `claim`, `quote`, `sentence`, `source`, `version`, `verdict` and `built_on`, and the call also returns `text`, the same three groups laid out for a prompt. Wrong claims and plain drafts are left out, so a mistake can't reach the next agent's prompt through the hand-off; their ids are in `left_out`. The groups are read from the task's facts in whatever state they are now, so the hand-off is the same during the task and after it has ended. `format_handoff` lays out any records the same way, for code that wants to show its own notes in this form.

## 8. How a query runs

```mermaid
flowchart LR
    A["lib.certified<br/>.filter(source__path__startswith='/repo',<br/>agent='reviewer')<br/>.order_by('-created')[:10]"] --> B["QuerySet<br/>lazy: nothing runs yet"]
    B --> C["Split each key into field and lookup:<br/>source__path + startswith"]
    C --> D{"Field in the fixed list?<br/>Lookup known?"}
    D -- no --> X["QueryError,<br/>nothing reaches SQL"]
    D -- yes --> E["Condition with ? placeholders:<br/>substr(source_path, 1, ?) = ?"]
    E --> F["Remember asked-for states:<br/>state = certified"]
    F --> G["On iteration: SELECT * FROM facts<br/>WHERE ... ORDER BY created_at DESC<br/>LIMIT 10"]
    G --> H["check_row on each certified row<br/>(see the read-time check)"]
    H --> I["Drop rows that left<br/>the asked-for states"]
    I --> J["Fact objects:<br/>id, state, quote, location, history"]
```

Queries use Django's style: `field__lookup=value`.

1. Building a query runs nothing. Each `.filter()`, `.exclude()` or `.order_by()` returns a new query.
2. Each key is split into a field and a lookup: `source__path__startswith` is the field `source__path` and the lookup `startswith`.
3. The field must be in a fixed list, and the lookup must be one of `exact, iexact, in, contains, icontains, startswith, endswith, under, gt, gte, lt, lte, isnull`. Anything else raises `QueryError` before any SQL exists, and so does a value of the wrong type (a list where one value is expected, a string for `__in`) or a state that doesn't exist (`state="Certified"`). Field names are never pasted into SQL from the caller; they are looked up in the list. `source__path__under="/papers"` matches that folder and what is inside it, but not `/papers2`.
4. Each condition becomes SQL with `?` placeholders, and every value is a bound parameter. `tags__contains` uses SQLite's JSON functions, and `__in` passes its list as one JSON value, so a list of any length works.
5. The query remembers which states it asked for, if any.
6. When the query is iterated, sliced, counted or asked for `.first()`, it runs one `SELECT` with the conditions, the order and the limit.
7. Every Certified row is checked as in section 4, and rows that left the asked-for states are dropped. `count()` checks too, so it always agrees with iterating. `.checked(False)` skips the check for bulk exports; rows read that way come back with `verified` False and `.certified` False, because nobody checked them. Negative indexes raise `QueryError` (use `order_by("-created")` instead), and a slice of a slice stays inside the first slice.
8. The caller gets `Fact` objects, which carry the fields above, a readable `location`, and `lib.history(fact.id)` for the event log.

Fields you can filter on: `id, text, state, scope, agent, task, quote, reason, source__kind, source__path, source__version, page, line, line_start, line_end, needs_review, created, updated, checked, tags, differences`.

## 9. The two checkers on the shared engine (planned)

```mermaid
flowchart TB
    subgraph DRAFTC["Draft check: citefind check draft.md (planned)"]
        D1["Draft text"] --> D2["Split into sentences;<br/>keep citations like (Author, 2024)"]
        D2 --> D3["Hybrid search over your library<br/>finds candidate passages per sentence"]
        D3 --> D4["Pick the best quote<br/>in each candidate"]
    end
    subgraph PRC["PR claim check: citefind check-pr (planned)"]
        P1["PR description<br/>and commit messages"] --> P2["Split into claims:<br/>'adds a test for the empty case'"]
        P3["git diff of the branch"] --> P4["Changed files and line ranges,<br/>including tests"]
        P2 --> P5["Match each claim to changed<br/>hunks by names and words"]
        P4 --> P5
    end
    subgraph CORE["Shared engine"]
        G["Gate: find_quote in a trusted source,<br/>fingerprint, page or line"]
        S[("facts.db")]
    end
    D4 --> G
    P5 --> G
    G --> V1["Backed: quote found,<br/>page and words shown"]
    G --> V2["Partly backed: quote found,<br/>shares little with the claim"]
    G --> V3["Not found in your library,<br/>or not in the diff"]
    P2 --> V4["Not checkable by text:<br/>'no change in behaviour'"]
    G -. "optional: save backed claims<br/>as certified facts" .-> S
```

Both checkers are planned for a later release and are not built yet. They share the gate, so "backed" means the same thing in both. Today an agent can do the same claim by claim with the MCP tool `check_claims`, which reports each claim as backed, contradicted (claim check on) or not backed, with its differences.

**Draft check, for researchers.**

1. Split the draft into sentences, keeping citations such as "(Author, 2024)" attached to their sentence.
2. For each sentence, use Citefind's existing hybrid search to find candidate passages in your library. Search only finds candidates; it proves nothing.
3. In each candidate, pick the best quote, using the code that already picks quotes for search results.
4. Send the quote to the gate. If the gate finds it in a trusted source, the sentence is backed, shown with page and words.
5. If the quote is found but shares little with the sentence, it is marked partly backed, so you read it yourself. If nothing is found, it is marked not found in your library.

**PR claim check, for codebases.**

1. Read the PR description and commit messages on a local branch and split them into claims, such as "adds a test for the empty case".
2. Read the branch's `git diff`: which files changed and which line ranges, tests included.
3. Match each claim to changed hunks by the names and words they share.
4. Send each matched hunk to the gate through the code adapter, so a backed claim points to exact lines in the changed code.
5. Claims with no matching change are marked not in the diff. Claims that text matching cannot settle, such as "no change in behaviour", are marked not checkable, never passed.

Either checker can save backed claims as Certified facts, so an agent reviewing the PR later reads them from shared memory with their sources. Nothing is posted to GitHub.

## 10. How it scales

```mermaid
flowchart LR
    subgraph S1["Stage 1, now: your laptop"]
        A1["One Citefind process"]
        A2[("facts.db, SQLite WAL")]
        A3[("catalog.db and<br/>embedded Qdrant")]
        A1 --> A2
        A1 --> A3
    end
    subgraph S2["Stage 2: one server, many agents"]
        B1["citefind serve<br/>single writer to facts.db"]
        B2["Agents over MCP or HTTP<br/>with an API key"]
        B3["Watcher pushes changes;<br/>rechecks batched per file version"]
        B2 --> B1
        B3 --> B1
    end
    subgraph S3["Stage 3, later: team or lab"]
        C1["API servers"]
        C2[("Postgres: same tables,<br/>per-user keys")]
        C3["Workers re-check facts<br/>when a source changes"]
        C4["Source mirrors: shared library,<br/>git object ids as versions"]
        C1 --> C2
        C3 --> C2
        C4 --> C3
    end
    S1 -- "more agents" --> S2
    S2 -- "more people" --> S3
```

- **Stage 1, now: your laptop.** One Citefind process, `facts.db` in SQLite with write-ahead logging, and the existing index. Writing a fact costs one read of one source and a text search inside it. Reading a Certified fact costs one version compare. A change costs a re-check of only the facts that quote the changed file.
- **Stage 2: one server, many agents.** `citefind serve` becomes the single writer to `facts.db`, and agents reach it over MCP or HTTP with an API key, as the memory API already does. The watcher pushes changes, and re-checks are grouped by file version, so a hundred facts quoting one edited file cost one read of that file instead of a hundred.
- **Stage 3, later: a team or a lab.** The same tables move to Postgres with a key per person. Workers re-check facts when a source changes. Shared sources (a lab's library, a team's repository) live as mirrors, and code uses git object ids as versions, so unchanged files cost nothing to check.

| Pressure | What handles it now | What changes when it grows |
| --- | --- | --- |
| Many facts per source | Index on `source_path`; a change re-checks only that file's facts; each source is read and normalised once per version and kept in a small cache, so 1,000 facts on one changed file take about a second | Normalised text stored at index time |
| Many reads | Check on read is one version compare on one reused connection (a code file is hashed again only when its stat changes), and nothing is written for a fact checked in the last minute: 1,000 Certified facts list in about 35 ms | The watcher pushes changes |
| Large repositories | Code is read per file, capped at 2 MB, only under `code_roots` | Git object ids as versions |
| Many agents | One shared store, scopes for drafts, an event log | One server process as the single writer |
| Teams and labs | Not yet | Postgres with per-user keys |
| New kinds of source | `SourceRegistry` adapters | Web snapshots, Zotero notes, issue trackers |

A new kind of source is one new adapter with four methods (`trusted`, `version`, `read`, and `locate` on the text it returns). The gate, the store, the queries and both checkers stay the same.

## Rules, in one place

1. **Only the gate certifies.** Callers pass a quote and a source, never a state.
2. **Own quote only.** A fact built from other facts stays a draft unless it brings its own quote.
3. **Quotes need substance.** At least `engine.min_quote_words` words (default 4), two of them words that carry meaning, or one code line of at least 12 characters.
4. **A file changed while any task was open can't certify facts,** under that task, another task or none. The change time comes from a clock programs can't set back.
5. **Exact matching only.** Normalisation covers what extractors change; anything else is a miss, and a match must start and end on a word boundary.
6. **Sealed records.** Every Certified row carries a keyed hash of its claim, quote, source and version. A row edited outside the engine fails the check on read and is served as a draft.
7. **A contradicted claim isn't certified (optional).** With `engine.claim_check: contradiction`, a claim the model finds contradicted by the sentences around its quote stays a draft, on save, on re-check and at the end of a task. With the check off, the differences are still kept, but nothing is blocked.
8. **A sentence Citefind picked must support the claim.** With the claim check on, a sentence Citefind chose because the agent's quote was missing or not found is certified only when the model says it supports the claim. With the check off, Citefind picks nothing.
9. **Meaning finds, it never decides.** A sentence found by meaning can certify a claim only when the claim check says it supports it, and it can never make a claim contradicted. When it doesn't support the claim it is shown as the closest line, not proven.

## Settings

```yaml
engine:
  code_roots: ["~/code/my-repo"]   # repositories whose files can back facts
  trusted_roots: []                 # if set, only indexed documents under these folders count
  min_quote_words: 4
  mcp_writes: false                 # true lets MCP agents save facts without --allow-facts
  claim_check: off                  # off, or contradiction (on also works; pip install "citefind[claim-check]")
  claim_check_model: MoritzLaurer/DeBERTa-v3-large-mnli-fever-anli-ling-wanli
  claim_check_threshold: 0.5        # contradiction probability at which a fact stays a draft
  correct: true                     # with the claim check on: keep the source's own line when it contradicts a claim
  meaning_search: false             # with the claim check on: find a reworded sentence by meaning (off by default)
paths:
  facts: null                       # default: <store>/facts.db
```

## Limits

- **A true quote can back a wrong claim.** Matching proves the words exist, not that they support the claim. `differences` shows where the claim's words depart from the source's, and the optional claim check blocks a claim the source contradicts. With the check off, a swapped detail is Certified with its differences shown. With it on, a claim that only adds something the source never says is not a contradiction, so it passes; and the model can be wrong, so a vague but true claim is now and then kept a draft, with its reason.
- **The claim check is a model.** It downloads about 1.7 GB on first use and runs on every found quote: on save, in check_claims, on re-check and at the end of a task. It reads English prose: code, and claims whose claim and source are both mostly in other scripts, go through the quote check alone, and a claim in another script than its source stays a draft.
- **Poison inside a trusted folder passes.** If false text sits in a file you trust, quoting it certifies it. `trusted_roots` and `code_roots` decide what counts.
- **Agents that can write to a trusted folder before any task opens can still plant text.** Rule 4 only knows about agent work that happens inside a task. Keep trusted folders to ones agents can't write to. The engine's MCP tools open a task for each agent session that may save facts, so those agents can't work outside one.
- **Windows has no inode change time**, so rule 4 there falls back to the file's modification time, which a program can set. Filesystems with coarse timestamps (FAT, some network shares) also blur the edges of a task.
- **The seal key sits next to `facts.db`** (`facts.db.key`, readable only by you). Anyone who can read it and write `facts.db` can forge a sealed row; the seal stops edits made without it.
- **Documents are checked against the index.** An edit to a PDF is seen once the file is re-indexed. Code is read from disk on every check. A file indexed by an older release, or with other chunk settings, is refused until it is indexed again, because its stored offsets may not match its words.
- **Scanned PDFs and odd layouts** can extract text that no quote matches. That shows as a draft with "quote not found", never as a wrong Certified fact.

## Built so far, and next

| Piece | Status |
| --- | --- |
| Sources for documents and code, normalisation, quote finder | 2.2.0 |
| Gate, rules 1 to 6 (sealed rows), check on read, re-check on change, lineage, end of task | 2.2.0 |
| Fact store with history, Django-style queries, `Library` and `Whiteboard` | 2.2.0 |
| Watcher hook and MCP tools (`check_claims`, `search_facts`, `get_fact`; with `--allow-facts` also `save_fact`, `note`, `read_whiteboard`, `end_task`, `recheck_source`) | 2.2.0 |
| CLI commands for facts | Next |
| Quote marks: ' and " match in documents | 2.3.0 |
| Differences on every fact; optional claim check; closest sentence on a miss | 2.3.0 |
| Sources by name, picked sentences, verdicts and evidence | 2.4.0 |
| Hand-off to the next agent, `built_on`, archive warns children | 2.5.0 |
| Whole sentences, corrected lines, meaning search (rule 9; off by default) | 2.5.0 |
| A source that names another note or a place in a file | 2.5.0 |
| Draft check and PR claim check | Planned |
