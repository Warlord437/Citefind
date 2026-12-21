# Citefind fact engine QA report

Tested: PR 27 (branch feature/engine-core, commit b8279c6), plus the existing API, MCP server, folder watcher, logs and dependencies. Date: December 20, 2026.

## Verdict

The engine is not ready to ship as "Certified". I got false claims marked Certified in seven different ways. The worst is that the quote check matches inside words, so a quote that says "safe to deploy" certifies against a file that says "unsafe to deploy", and "The dose was 10" certifies against "100 mg". The same-task rule (an agent can't certify from a file it just wrote) can be bypassed by leaving out the task id or by resetting the file's timestamp. None of these are design flaws in the idea. Each has a specific cause and a fix, listed at the end.

The existing app held up much better. Auth, Host checks, CORS, path checks, SQL handling, XSS escaping and MCP read-only mode all passed. The real problems there are a 0.5 MB .docx that ties up indexing for minutes, symlink escapes, two cross-site POSTs, loose file permissions and minimum dependency versions with known CVEs.

The 173 existing tests still pass. They passed because they test the happy path. This QA is what was missing.

## How it was tested

Four testers ran in parallel, each on its own copy of the repo, offline, with the fake embedder. Every case has a script that reproduces it.

| Tester | Area | Cases | Failures | Critical | High |
|---|---|---|---|---|---|
| Attack | Getting false facts certified, trust bypass, query injection, forged state | 58 | 28 | 10 | 8 |
| Edge | Real researcher and code flows, unicode, hyphens, PDFs, renames, queries | about 110 | 38 | 5 | 9 |
| Scale | Write, read and change cost, concurrency, memory, leaks | 29 | 21 | 2 | 9 |
| Security | API key, CSRF, DNS rebinding, paths, symlinks, MCP injection, DoS, logs, deps | about 60 | 27 | 0 | 2 |
| Total | | about 257 | 114 | 17 | 28 |

Some failures are the same bug found by two testers. Counted once, there are 8 critical root causes (C1 to C8). C9 needs write access to facts.db, so it is rated high.

Severity: critical means a false or unsupported claim served as Certified, a trust bypass, or data loss. High means a crash, a common true quote refused, a cost over about one second for normal use, or a DoS on a normal-looking file. Medium means a misleading result, a leak, or a weak default. Low means hardening or cosmetic.

The critical cases are regression tests in `tests/test_engine_attacks.py`. The rest become tests in the fix PRs that close them.

## Critical findings

| # | Finding | Example | Cause | Cases |
|---|---|---|---|---|
| C1 | Quote matches inside a word or number | "safe to deploy on Fridays" certifies against "unsafe to deploy on Fridays". "The dose was 10" certifies against "100 mg". "MAX_RETRIES = 3" certifies against "= 30" | locate.py uses plain str.find with no word-boundary check | B1, B2, C3 to C6, S27, C7 |
| C2 | Normalisation changes meaning | Source "10² mg" (100), quote "102 mg" certifies | NFKC folds superscripts and fractions to plain digits (normalize.py:53) | B3 |
| C3 | Rebuilt document text has duplicated words | A quote made of words that are not in the file certifies | Long unpunctuated sentences are cut into overlapping windows but counted as new words (indexer.py:803, 844), so the engine's rebuilt text repeats 60 words | U5, R11, R12 |
| C4 | Same-task rule skipped when no task is given | Agent writes the file, saves without a task id, gets Certified. Or writes under task A, saves under task B | Rule 4 only runs when the caller names a task (core.py:128, 173) | D1, D2, M16 |
| C5 | Same-task rule trusts the file's timestamp | Agent writes during its task, runs os.utime to backdate, gets Certified. Works for code, documents, and at end_task | Rule 4 compares mtime, which any process can set (core.py:177) | D3, D5, D6 |
| C6 | Restore ignores the same-task rule | A fact goes stale, the agent writes the old words back, source_changed restores it to Certified | _recheck calls the gate without a task (core.py:220) | D7, K3 |
| C7 | Caller can pick the weaker source | A file under a code root that is also indexed: passing kind="document" checks the old index copy, so a claim the file on disk now contradicts stays Certified | sources.py:206 honours an explicit kind | H3 |
| C8 | Indexer misses a same-size, same-mtime rewrite | Rewritten file keeps being served as Certified after re-index (needed a forced mtime to reproduce) | Indexer change test is size plus mtime only | S28 |
| C9 | Read check never re-checks the quote itself | Edit facts.db to swap the claim text, or flip a draft to certified with the current file hash: served as Certified | Read check compares only the stored version (core.py:205); store.update is public | G3, G4, G5 (rated high, since it needs write access to facts.db) |

## High findings

| # | Finding | Cause | Cases |
|---|---|---|---|
| H1 | The 4-word minimum blocks normal code facts ("MAX_RETRIES = 3", the library's own docstring example) and every CJK quote, but lets 4 stopwords or "1.2.3.4" through | Word count uses \w+ (normalize.py:72, core.py:157) | A1 to A3, C1, C2, U8, U23 |
| H2 | PDF line-end hyphens break true quotes, and real hyphens get deleted ("state-of-the-art", "Covid-19") | pypdfium2 emits \x02 for a soft hyphen; normalize.py:59 drops any hyphen before a line break | R4 to R6, W3, W4, W9 |
| H3 | checked(False) serves stale rows with state certified, and count() counts them | query.py:148, 157 | F5, F6, Q31 |
| H4 | Every save, recheck and end_task re-reads and re-normalises the whole source. A save against a 500-page document takes 0.35 to 0.5 s, a 2000-page one 1.8 s. source_changed on a file quoted by 1000 facts takes 6 to 8 minutes | core.py:166, locate.py:22, core.py:259 | S1 to S4, S8 to S10, S26 |
| H5 | Reading Certified facts is N+1: one new catalog connection and one write per row. 10,000 facts take 4.2 s; 1000 code facts on a 2 MB file hash it 1000 times (1.5 s) | core.py:196 to 207, sources.py:102, 175 | S6, S7, S20 |
| H6 | Two agents starting the same task at once crash with UNIQUE constraint failed, and the note is lost | store.py:228 to 235 select then insert outside a transaction | S14 |
| H7 | end_task with 5000 drafts takes 15 s; with 200 drafts on a 200-page document, 40 s | One transaction and one full read per draft (core.py:276 to 290) | S25, S26 |
| H8 | A 0.5 MB .docx zip bomb takes 205 s and 2.6 GB of memory to index | Size cap checks the compressed size; extraction_timeout is never used (indexer.py:259, 726, 74) | Sec D1, D2, D12 |
| H9 | Minimum dependency versions allowed by pyproject have known CVEs, including pdfminer.six (code execution from a crafted PDF), lxml (entity file read), mcp (no DNS-rebinding protection) and strawberry (CSRF). The installed versions are clean | Loose version floors in pyproject.toml | Sec DEP2 |

## Medium findings

| # | Finding | Cases |
|---|---|---|
| M1 | Paths are stored as given. A relative path goes stale when the working folder changes; "pkg/../pkg/a.py" is never found by source_changed; "//" and relative paths to indexed files say "Not indexed" | C7, K1, E6, E7 |
| M2 | Renamed files: the fact goes stale under the old path and nothing finds the text under the new one | M8 |
| M3 | Anything under a code root is trusted: .git files, binaries, .venv, node_modules, gitignored build folders | J7, J1, C19 to C21 |
| M4 | Code quotes match case-insensitively ("return TRUE" matches "return True") | C12, C13 |
| M5 | A latin-1 code file loses its accents, so true quotes fail | J3, C25 |
| M6 | Decomposed accents in a source (e plus a combining mark) never match a normal "é" | B7, U19 |
| M7 | Drafts of one task are visible to every agent, though the docs say only the task sees them; notes are accepted after end_task | F9, B5, B9 |
| M8 | A file indexed in the same second before a task starts is refused as "changed during this task" | M17 |
| M9 | Stale facts never come back after the source is fixed, because nothing outside the engine calls source_changed | S17 |
| M10 | Query layer: negative indexes return the wrong rows, nested slices read past their limit, state="Certified" or a typo silently returns 0, source__path__startswith matches papers2/ for papers/, rule 4 fails open when a source has no mtime | F3, F4, S23, S24, Q24, Q25, Q1, K4 |
| M11 | Catalog connections are never closed (up to 105 open at once), close to the macOS 256 limit | S19 |
| M12 | Rebuilding a 2000-page document peaks at 292 MB | S18 |
| M13 | Symlink escapes: an indexed file replaced by a symlink to a secret is served by file-text and MCP read_file; polling mode follows symlinks out of the watched folder | Sec P10, W4, W5, W7, W8 |
| M14 | An indexed file replaced by a FIFO hangs a worker thread forever | Sec P11 |
| M15 | Cross-site form POSTs with no body start browser history indexing and stop the watcher | Sec C3, C4 |
| M16 | Store folder, catalog.db (holds file text) and memory.db are world-readable (0755, 0644); connect --write turns a 0600 client config into 0644 | Sec F1, F2 |
| M17 | MCP search_files and cite_sources return file text with no per-result "this is file content" marker (read_file has one) | Sec M4 |
| M18 | The web UI loads a graph library from unpkg with no integrity check; that script has full API access | Sec U1 |
| M19 | A 49 MB file with one long "word" becomes one 50 MB chunk; every search then takes 1.25 s | Sec D11 |
| M20 | Remote users behind an ssh tunnel or socat look local and skip the API key | Sec A9 |
| M21 | Misleading reasons: a scanned PDF or empty file says "Not indexed" instead of "no text"; markdown keeps ** markers; docx tables are not extracted; a quote wrapped in quotation marks is refused | E1, E2, R14, R18, W11, R8b |

The low findings are bundled into the fixes below: CR-only line endings, hardlinks, the "pre- and post-" hyphen join, type errors in filters, empty startswith and endswith, IN lists over the SQLite limit, no quote length cap, hidden folders and / accepted as index roots, a NUL byte giving a 500, a fixed .tmp name in connect, the browser history temp copy left behind, unbounded search history, file names with control characters, the MCP HTTP backend not sending the key on /api, the streamable-http port clash, and "moved" events written when nothing moved.

## What passed

- Path tricks on code roots: "..", symlinks out of the root, /etc/passwd, sibling folders, "~" (all refused).
- Lookalike letters (Cyrillic "а") don't match; zero-width characters, fullwidth digits, ligatures, NBSP, tabs, CRLF are handled.
- Page numbers: first page, last page, across a page break, blank pages, the right copy of a repeated quote by page hint, moved quotes after re-index.
- Code line numbers with CRLF, tabs, multi-line quotes, inserted lines ("moved" to the right line), edited lines (stale).
- SQL injection through every query value, field, order_by and tag: inert. 100,000-id IN lists work.
- Concurrency: 8 threads and 8 processes writing the same facts.db: no lost writes, no duplicate ids, integrity check passes. Re-indexing in a loop during 7,251 saves: no false Certified.
- State forging through save() arguments or Fact attributes is blocked. Parent cycles end.
- Existing app: API key on every remote route, spoofed X-Forwarded-For and Host refused, DNS-rebinding Host values refused, no CORS for foreign origins, file read routes refuse paths outside indexed folders, MCP is read-only by default and ignores write arguments, the file-text wrapper can't be closed by file content, per-agent memory is isolated, billion-laughs and XXE are safe, 629 MB text files are skipped, no secrets in logs, no eval, pickle, yaml.load or shell=True, installed packages have no known CVEs.

## Fix list, in order

Fixes go in new PRs with a regression test for every case above. PR 27 is not merged, so the first fix PR stacks on it.

### PR A: no false Certified (critical)

1. Match quotes on word boundaries: a match counts only if the source characters right before and after it are not letters or digits (C1).
2. Narrow normalisation: keep NFKC for ligatures, width and spaces, but keep superscripts, subscripts, fractions and Roman numerals as they are; normalise the whole string with NFC first so decomposed accents match (C2, M6).
3. Fix the indexer so long-sentence windows don't overlap, so token offsets are true word offsets, and the rebuilt text equals the file (C3).
4. Base the same-task rule on agent work, not on the named task or the timestamp. A file whose inode change time (ctime, which os.utime can't set back) falls inside any task's open window can't certify facts, under that task, another task or none. The same test runs when a stale fact would be restored, and the rule fails closed when a source's change time is unknown while a task is open. The engine's MCP tools open a task for every agent session, so agents can't work outside one (C4, C5, C6, M8, K4).
5. A path under a code root always uses the code check against the file on disk; an explicit kind can't downgrade it (C7).
6. Read check also confirms the quote is still at the stored span, and each fact carries a hash of its claim, quote, path and version that the engine checks; store writes become private (C9).
7. Indexer compares a content hash when size and mtime look unchanged and the mtime is recent (C8).

### PR B: true quotes accepted, honest results (high and medium, engine)

8. Quote rules: count words split by spaces, count CJK characters, give code its own rule (one full line or at least 15 characters), and flag quotes made only of stopwords (H1).
9. Hyphens: treat the PDF soft hyphen and a hyphen at a line break as optional on both sides, so "state-of-the-art" and "example" both match (H2).
10. checked(False) returns rows marked unverified, not certified; count() checks or says it doesn't (H3).
11. Store absolute real paths, skip .git, dot folders, binaries and gitignored files under code roots, match code case-sensitively, decode code with a latin-1 fallback (M1, M3, M4, M5).
12. Query fixes: raise on negative indexes, clamp nested slices, validate state values, add a path__under lookup, type-check filter values, chunk large IN lists (M10).
13. Whiteboard: task drafts hidden from other tasks by default, notes refused after end_task, start_task made atomic (M7, H6).
14. Clear reasons for scanned or empty files, strip surrounding quotation marks, extract docx tables, strip markdown markers in the text the engine checks (M21).

### PR C: speed (high)

15. Cache each source's text and normalised form by path and version; source_changed and end_task read each path once and check all its quotes in one pass; end_task runs in one transaction (H4, H7).
16. Read check groups rows by path, looks up each version once on one connection, memoises code hashes by mtime and size, and drops the per-row write (H5, M11).

### PR D: app hardening (high and medium, existing app)

17. Cap uncompressed .docx size before parsing, enforce extraction_timeout by running extraction in a subprocess with a memory limit, and cap chunk length in characters (H8, M19).
18. Raise dependency floors: pdfminer.six>=20251230, lxml>=6.1, mcp>=1.23, strawberry-graphql>=0.326.1, sentence-transformers>=5.6, and fastapi and uvicorn high enough for safe starlette and h11 (H9).
19. Refuse symlinks and non-regular files at read time, require the real path to be under an indexed folder, drop entries that became symlinks, don't follow symlinks in polling mode, and refuse / and system folders as roots (M13, M14).
20. Reject cross-site POSTs on every route that changes something (M15).
21. Create the store 0700 and database files 0600; write client configs through a private temp file that keeps the original mode (M16).
22. Mark every search result and citation as file content, strip control characters from paths, vendor the graph library or add an integrity hash and a CSP, and note in SECURITY.md that tunnels make remote users look local (M17, M18, M20).

### PR E: engine MCP tools (your new ask)

23. MCP tools for the engine: save a fact, read and check facts, query with filters, whiteboard note and read, end task, draft check, and PR claim check. Read-only by default like the existing server, writes opt in through config, file text marked as content. Then the security tests above re-run against these tools. Setup steps in the README for Claude Desktop, Claude Code and Cursor.
24. The watcher calls source_changed for each re-indexed file, so stale facts are rechecked and come back when the source is fixed (M9).

## Limits of this QA

- Not tested: real publisher PDFs (only generated ones), PyMuPDF and OCR, the real embedding model, macOS and Windows, network filesystems and filesystems with one-second timestamps, a real browser for the CSRF and DNS-rebinding cases, and Zotero.
- Two limits stay after every fix. A true quote can still back a wrong claim: the engine proves the quote is in the source, not that the claim follows from it, and the stopword flag in fix 8 only narrows this. And an agent that can write into a trusted folder before its task starts can still plant text, so trusted folders should be ones agents can't write to.

## Status after the fixes (December 21, 2026)

Every critical and high finding is fixed, each with a regression test. So are most medium and low ones. The fixes are in five stacked pull requests, each with all CI checks passing.

| PR | Fixes | Tests |
| --- | --- | --- |
| #28 | C1 to C9, H6: word boundaries, meaning-preserving normalisation, true word offsets, rule 4 on any open task with ctime, restores under rule 4, code always on disk, sealed rows, indexer re-reads rewrites, atomic task start | tests/test_engine_attacks.py |
| #29 | H1 to H3, M1, M3 to M7, M10, M21: quote rules for code and CJK, line-break hyphens both ways, case-sensitive code, ignored folders, encodings, canonical paths, honest counts and slices, validated filters, private whiteboards | tests/test_engine_quotes.py |
| #30 | H4, H5, H7, M11, M12: one read per source version, faster normalising, one connection, no per-row writes | tests/test_engine_scale.py |
| #31 | H8, H9, M13 to M20 and the low app findings: zip bomb, PDF time limit, links and FIFOs, cross-site writes, CSP, private files, dependency floors, result markers | tests/test_hardening.py |
| #32 | M9, plus the MCP tools you asked for: check_claims, search_facts, get_fact, and with --allow-facts save_fact, note, read_whiteboard, end_task, recheck_source; session task with heartbeat; the watcher re-checks facts | tests/test_engine_mcp.py |

The attack suite was re-run after #28. Every critical attack now fails, apart from D1 (an agent writes a file and saves with no task). That attack still works only for a direct Python caller. Through MCP with writes on, the session task stops it. D7 failed only at its own setup step: its file was written 20 ms before the task started, which the engine counts as during the task.

A release check before 2.2.0 (December 21, 2026) re-ran all four suites against main, installed the built wheel in a new environment, used the CLI, the web UI and every MCP tool, and upgraded a 2.1.0 index. It found four more problems, fixed in three stacked pull requests:

| PR | Fix | Tests |
| --- | --- | --- |
| #33 | An index made by 2.1.0 kept the old, wrong word offsets, and the fixed indexer never re-read it, so the engine could certify a made-up quote on an upgraded index. The chunk format is now part of every file ID, and the engine refuses a file indexed the old way until it is re-read. Also: a quote cite_sources cut with "..." was refused by check_claims | tests/test_engine_upgrade.py, tests/test_engine_quotes.py; the install check now checks quotes through MCP on real PDFs, fresh and after upgrading |
| #34 | The CSP left /docs, /redoc, /memory/docs and GraphiQL blank; the store folder was 0755 because the vector store created it first | tests/test_hardening.py |
| #35 | The 3D graph is checked in headless Chromium in CI (it draws under the CSP), and its library now has an integrity hash | scripts/check_web.py, the web-check CI job |

What is still open:

- **A true quote can still back a wrong claim.** check_claims adds a word-overlap hint and labels it as a hint, not proof.
- **Rule 4 needs agent work to happen inside a task or an MCP session.** A Python script that saves with no task is trusted like a person. An agent that writes into a trusted folder before its session starts can still plant text, so trusted folders should be ones agents can't write to.
- **Files you edit while an agent session with writes is open are held back too.** They count again after your next edit once the session ends.
- **Platform limits.** Windows has no inode change time, so rule 4 there uses the modification time. FAT and some network shares have coarse timestamps that blur a task's edges.
- **The seal key sits next to facts.db** with mode 0600. Anyone who can read it and write facts.db can forge a row.
- **Renamed files.** A renamed file's facts go stale; nothing follows the text to the new name (M2).
- **Not started:** extraction in a separate process with a memory limit, a separate port for streamable-http MCP, hardlink checks, and CLI commands for facts.
- **Still untested:** real publisher PDFs beyond the three arXiv papers in CI, PyMuPDF, OCR, Windows, and network filesystems.
