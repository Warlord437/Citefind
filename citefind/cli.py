"""Command line interface for Citefind.

    citefind index ~/Documents          index a folder (alias: bfs-index)
    citefind find "tax return 2023"     search the index
    citefind serve                      start the web UI on http://127.0.0.1:8000
    citefind status                     show what is indexed and where it is stored
    citefind index-browser              index browser bookmarks and history
    citefind watch                      index, then keep the index up to date as files change
    citefind serve --watch              web UI that also keeps the index up to date
    citefind mcp                        let AI assistants search your files (MCP server)
    citefind connect claude-desktop     set up an AI app to use your files and memory
    citefind memory search "travel"     search the notes AI agents saved
    citefind daemon --idle-updates      re-index on a timer instead of watching
    citefind reset-db                   delete everything that was indexed
    citefind demo                       try it on bundled sample files (your index is untouched)
    citefind eval                       score search quality on questions with known answers
"""

from __future__ import annotations

import argparse
import logging
import os
import re
import signal
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

from . import __version__

logger = logging.getLogger("citefind")



def _format_snippet(snippet: str) -> str:
    """Show **matched** words in bold on a terminal, plain otherwise."""
    if sys.stdout.isatty() and not os.environ.get("NO_COLOR"):
        return re.sub(r"\*\*(.+?)\*\*", "\033[1m\\1\033[0m", snippet)
    return re.sub(r"\*\*(.+?)\*\*", r"\1", snippet)

def _setup_logging(verbose: int) -> None:
    level = logging.WARNING if verbose == 0 else logging.INFO if verbose == 1 else logging.DEBUG
    logging.basicConfig(level=level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if verbose < 2:
        for noisy in ("httpx", "urllib3", "sentence_transformers", "qdrant_client"):
            logging.getLogger(noisy).setLevel(logging.WARNING)


def _load_config(args) -> Dict[str, Any]:
    from .config import load_config, validate_config

    config = load_config(getattr(args, "config", None))
    if not validate_config(config):
        raise SystemExit("Invalid configuration; see the error above.")
    return config


# --------------------------------------------------------------------- index

def _cmd_index(args) -> int:
    from .indexer import run_complete_index

    config = _load_config(args)
    idx = config["index"]
    if args.allow:
        idx["allow_exts"] = [e.strip() if e.strip().startswith(".") else "." + e.strip()
                             for e in args.allow.split(",") if e.strip()]
    if args.max_tokens:
        idx["max_tokens"] = args.max_tokens
    if args.overlap is not None:
        idx["overlap"] = args.overlap
    if args.ocr:
        idx["ocr_enabled"] = True
    if args.max_pdf_pages:
        idx["max_pdf_pages"] = args.max_pdf_pages

    roots = args.paths or idx.get("paths") or []
    if not roots:
        print("Nothing to index: pass a folder, or set index.paths in config.yaml.", file=sys.stderr)
        return 2

    def progress(s):
        if sys.stderr.isatty():
            print(f"\r  indexed {s.files_processed}  unchanged/skipped {s.files_skipped}  "
                  f"errors {s.errors}", end="", file=sys.stderr, flush=True)

    print(f"Indexing {', '.join(str(Path(r).expanduser()) for r in roots)}")
    stats = run_complete_index(roots, config=config, progress=progress,
                               max_items_per_slice=args.max_items)
    if args.paths:
        # Folders you index by name are kept up to date by citefind watch and
        # citefind serve --watch.
        from .watcher import remember_watch_root

        for r in args.paths:
            if Path(r).expanduser().is_dir():
                remember_watch_root(config, str(r))
    if sys.stderr.isatty():
        print(file=sys.stderr)
    rate = stats.files_processed / stats.duration_seconds if stats.duration_seconds > 0 else 0.0
    print(f"Done in {stats.duration_seconds:.1f}s")
    print(f"  files indexed:        {stats.files_processed} ({rate:.1f}/s)")
    print(f"  chunks created:       {stats.chunks_created}")
    print(f"  unchanged or skipped: {stats.files_skipped}")
    print(f"  removed from index:   {stats.files_removed}")
    if stats.errors:
        print(f"  errors:               {stats.errors} (run with -v for details)")
    return 1 if stats.errors and stats.files_processed == 0 else 0


# ---------------------------------------------------------------------- find

def _display_path(path: str) -> str:
    if path.startswith("browser:"):
        parts = path.split(":", 2)
        if len(parts) == 3:
            return f"{parts[2]} ({parts[1]})"
    return path


def _paper_line(hit) -> str:
    """'Okafor et al. 2021. Short Sleep and Next-Day Recall...' for a paper."""
    from .metadata import author_year

    who = author_year(hit.authors, hit.year) or ", ".join(hit.authors[:3])
    return ". ".join(part for part in (who, hit.title) if part)


def _cmd_find(args) -> int:
    from .api import SearchAPI

    config = _load_config(args)
    filters: Dict[str, Any] = {}
    if args.file_type:
        filters["file_ext"] = [e.strip() if e.strip().startswith(".") else "." + e.strip()
                               for e in args.file_type.split(",") if e.strip()]
    if args.path_contains:
        filters["path_contains"] = args.path_contains

    api = SearchAPI(config)
    result = api.run(
        query=args.query,
        k=args.max_results,
        page=args.page,
        per_page=args.per_page,
        opts={
            "case_sensitive": args.case_sensitive,
            "exact_match": args.exact,
            "filters": filters,
            "expand_query": args.expand,
            "max_results_per_file": args.per_file,
        },
    )
    if result.get("error"):
        print(f"Search failed: {result['error']}", file=sys.stderr)
        return 1

    if args.json:
        import json
        from dataclasses import asdict

        out = dict(result)
        out["items"] = [{**asdict(h), "citation": h.citation} for h in result["items"]]
        print(json.dumps(out, indent=2, default=str))
        return 0

    total, pages = result["total_hits"], max(result["total_pages"], 1)
    print(f'{total} result{"s" if total != 1 else ""} for "{args.query}" (page {result["page"]} of {pages})')
    if not result["items"]:
        print("No matches. If you have not indexed anything yet, run: citefind index ~/Documents")
        return 0
    start = (result["page"] - 1) * result["per_page"]
    for i, hit in enumerate(result["items"], start + 1):
        page = f"  ({hit.citation.split(', ', 1)[1]})" if hit.page_start else ""
        print(f"\n{i}. {_display_path(hit.path)}{page}")
        if hit.title or (hit.authors and hit.year):
            print(f"   {_paper_line(hit)}")
        b = hit.score_breakdown
        print(f"   score {hit.score:.3f}  (semantic {b.cosine:.2f}, keyword {b.bm25:.2f}, exact {b.exact:.2f})  {hit.file_type}")
        if hit.snippet and not args.no_snippets:
            print(f"   {_format_snippet(hit.snippet)}")
    return 0


# -------------------------------------------------------------------- status

def _cmd_status(args) -> int:
    from .storage import create_storage

    config = _load_config(args)
    print(f"citefind {__version__}")
    print(f"  config file: {config.get('_config_file') or 'none (using defaults)'}")
    print(f"  data folder: {config['paths']['store']}")
    try:
        qdrant, catalog = create_storage(config)
    except Exception as e:
        print(f"  vector store: unavailable ({e})")
        return 1
    print(f"  vector store: {qdrant.backend} ({qdrant.location}), {qdrant.count():,} vectors")
    files = catalog.conn.execute("SELECT COUNT(*) FROM files").fetchone()[0]
    chunks = catalog.conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
    print(f"  catalog: {files:,} files, {chunks:,} chunks")
    if files == 0:
        print("\nNothing indexed yet. Try: citefind index ~/Documents")
    return 0


# ------------------------------------------------------------------- browser

def _cmd_zotero(args) -> int:
    """Index the PDFs in a Zotero library. Titles, authors and years then show in results."""
    from .indexer import run_complete_index
    from .zotero import attachments

    config = _load_config(args)
    z = config.get("zotero") or {}
    configured = Path(str(z.get("data_dir") or "~/Zotero")).expanduser()
    folder = Path(args.data_dir).expanduser() if args.data_dir else configured
    if not (folder / "zotero.sqlite").is_file():
        print(f"No Zotero library found in {folder}. Zotero shows its data folder under "
              "Settings > Advanced > Files and Folders; pass it with --data-dir.", file=sys.stderr)
        return 2
    if str(z.get("enabled", "auto")).lower() in ("false", "no", "off", "0"):
        print("Zotero is turned off in config (zotero.enabled), so results will not show "
              "paper details. Indexing the files anyway.")

    files = attachments(folder)
    storage = folder / "storage"
    linked = sorted({str(Path(f).parent) for f in files if not Path(f).is_relative_to(storage)})
    print(f"Zotero library: {folder} ({len(files)} attached files on disk)")
    roots = [str(storage)] if storage.is_dir() else []
    if args.linked:
        roots += linked
    elif linked:
        print(f"{len(linked)} folders hold linked files outside Zotero's storage. "
              "Add --linked to index those folders too.")
    if not roots:
        print("Nothing to index yet.")
        return 0
    stats = run_complete_index(roots, config=config)
    print(f"Indexed {stats.files_processed} new or changed files into {stats.chunks_created} chunks "
          f"in {stats.duration_seconds:.1f}s ({stats.files_skipped} unchanged or skipped).")
    if folder.resolve() != configured.resolve():
        print(f"To show titles and authors in every search, set zotero.data_dir: {folder} "
              "in config.yaml, or the CITEFIND_ZOTERO_DIR environment variable.")
    print('Search with: citefind find "your question"')
    return 0


def _cmd_index_browser(args) -> int:
    from .browser_indexer import run_browser_index

    config = _load_config(args)
    if not config.get("browser", {}).get("enabled", True):
        print("Browser indexing is disabled in config (browser.enabled).")
        return 0
    stats = run_browser_index(config)
    print(f"Indexed {stats.chunks_created} links in {stats.duration_seconds:.1f}s")
    if stats.errors:
        print(f"Errors: {stats.errors}")
        return 1
    return 0


# -------------------------------------------------------------------- daemon

def _daemon_roots(config: Dict[str, Any]) -> List[str]:
    roots = []
    for p in config["index"].get("paths") or []:
        resolved = Path(p).expanduser().resolve()
        if resolved.exists():
            roots.append(str(resolved))
        else:
            logger.warning("Skipping missing path from config: %s", p)
    return roots


def _cmd_daemon(args) -> int:
    from .indexer import run_complete_index

    config = _load_config(args)
    roots = _daemon_roots(config)
    if not roots:
        print("No existing folders in index.paths; nothing to watch.", file=sys.stderr)
        return 2
    interval = args.interval or config["daemon"].get("idle_interval_minutes", 30)
    per_slice = args.max_items or config["daemon"].get("max_items_per_slice", 1000)

    stop = [False]

    def _on_signal(signum, frame):
        stop[0] = True

    signal.signal(signal.SIGINT, _on_signal)
    signal.signal(signal.SIGTERM, _on_signal)

    def run_once(label: str):
        try:
            s = run_complete_index(roots, config=config, max_items_per_slice=per_slice)
            print(f"{label}: {s.files_processed} indexed, {s.files_removed} removed, {s.errors} errors", flush=True)
        except Exception as e:
            logger.error("%s failed: %s", label, e)

    print(f"Watching: {', '.join(roots)}", flush=True)
    if args.startup_index:
        run_once("Startup index")
    if not args.idle_updates:
        return 0
    print(f"Re-indexing every {interval} minutes (Ctrl+C to stop)", flush=True)
    last = time.time()
    while not stop[0]:
        if time.time() - last >= interval * 60:
            run_once("Update")
            last = time.time()
        time.sleep(1)
    return 0


# --------------------------------------------------------------------- watch

def _cmd_watch(args) -> int:
    from .watcher import LiveIndexer, console_progress, load_watch_roots

    config = _load_config(args)
    if args.debounce is not None:
        config["watch"]["debounce_seconds"] = args.debounce
    if args.rescan is not None:
        config["watch"]["rescan_minutes"] = args.rescan
    if args.polling:
        config["watch"]["use_polling"] = True
    roots = [str(Path(p).expanduser()) for p in args.paths] if args.paths else load_watch_roots(config)
    if not roots:
        print("Nothing to watch yet: pass a folder, index one with citefind index <folder>, "
              "or set index.paths in config.yaml.", file=sys.stderr)
        return 2

    def show(change):
        detail = f"  ({change['detail']})" if change.get("detail") else ""
        print(f"{time.strftime('%H:%M:%S')}  {change['action']:<10} {change['path']}{detail}", flush=True)

    watcher = LiveIndexer(roots, config, on_change=show, on_progress=console_progress()).start(initial_scan=not args.no_initial_scan)
    print(f"Watching {', '.join(watcher.roots)} ({watcher.mode}). Press Ctrl+C to stop.")
    if not args.no_initial_scan:
        print("Checking for changes since the last run first...")
    stop = {"now": False}

    def _on_signal(signum, frame):
        stop["now"] = True

    signal.signal(signal.SIGINT, _on_signal)
    signal.signal(signal.SIGTERM, _on_signal)
    try:
        while not stop["now"]:
            time.sleep(0.5)
    finally:
        print("\nStopping...")
        watcher.stop()
        from .storage import close_storage
        close_storage()
    return 0


# ------------------------------------------------------------------- reset

def _cmd_reset_db(args) -> int:
    from .storage import close_storage, create_storage

    config = _load_config(args)
    if not args.yes:
        if not sys.stdin.isatty():
            print("Refusing to delete the index without --yes.", file=sys.stderr)
            return 2
        answer = input(f"Delete everything indexed in {config['paths']['store']}? [y/N] ")
        if answer.strip().lower() not in ("y", "yes"):
            print("Cancelled.")
            return 1

    qdrant, catalog = create_storage(config)
    try:
        qdrant.client.delete_collection(qdrant.collection_name)
    except Exception as e:
        logger.warning("Could not delete vector collection: %s", e)
    with catalog.transaction():
        for table in ("chunks", "files", "doc_meta", "index_stats", "search_stats"):
            catalog.conn.execute(f"DELETE FROM {table}")
        catalog.conn.execute("DELETE FROM chunks_fts")
    close_storage()
    frontier = Path(config["paths"]["frontier"])
    if frontier.exists():
        frontier.unlink()
    print("Index cleared. Run `citefind index <folder>` to start again.")
    return 0


# ---------------------------------------------------------------------- demo

# Each query is phrased the way a person would ask, mostly with words that do
# not appear in the matching file, so a keyword search alone would miss it.
DEMO_QUERIES = [
    ("when is my rent due and what if I pay late", "apartment-lease.md"),
    ("what did the doctor tell me about my blood pressure", "cardiology-visit.txt"),
    ("temples and cherry blossoms vacation", "japan-trip-itinerary.md"),
    ("are we overspending on ads this quarter", "q3-marketing-budget.txt"),
    ("how to bake bread at home", "sourdough-recipe.md"),
    ("who is responsible for the database work", "team-offsite-notes.html"),
    ("how much will covering my car cost next year", "car-insurance-renewal.txt"),
]


def _demo_home() -> Path:
    from .config import default_home

    return default_home() / "demo"


# Questions a researcher might ask of their reading list, in words the papers
# mostly do not use. Each names the paper and page that should be cited.
PAPER_QUERIES = [
    ("how much did short sleep hurt recall", "sleep-and-word-pair-recall.pdf"),
    ("does planting trees cool down cities and by how much", "tree-canopy-and-street-heat.pdf"),
    ("why do mistakes compound in chains of AI agents", "error-propagation-in-agent-chains.pdf"),
    ("plastic particles found in lake fish guts", "microplastics-in-lake-fish.pdf"),
    ("did people get more done working from home", "remote-work-and-output.pdf"),
    ("do cover crops store carbon in farmland", "cover-crops-and-soil-carbon.pdf"),
]


def _copy_demo_docs(target: Path, folder: str = "demo_docs") -> List[str]:
    """Copy the bundled sample files into ``target`` and return their names."""
    from importlib.resources import files

    target.mkdir(parents=True, exist_ok=True)
    names = []
    for item in files("citefind").joinpath(folder).iterdir():
        if item.is_file() and not item.name.startswith("."):
            data = item.read_bytes()
            dest = target / item.name
            if not dest.is_file() or dest.read_bytes() != data:  # unchanged files skip re-indexing
                dest.write_bytes(data)
            names.append(item.name)
    return sorted(names)


def _demo_papers() -> List[Dict[str, Any]]:
    import yaml
    from importlib.resources import files

    text = files("citefind").joinpath("demo_papers", "library.yaml").read_text(encoding="utf-8")
    return yaml.safe_load(text)["papers"]


def _index_samples(args, label: str, quiet: bool = False, papers: bool = False) -> Dict[str, Any]:
    """Index the bundled sample files into their own store and return the config.

    The samples keep their own index so they never touch yours. With
    ``papers``, the samples are six sample research papers (PDFs) kept in a
    small Zotero library, so results carry titles, authors and years."""
    from importlib.resources import files

    from .indexer import run_complete_index

    home = _demo_home()
    os.environ["CITEFIND_STORE_PATH"] = str(home / ("papers-store" if papers else "store"))
    os.environ["CITEFIND_QDRANT_MODE"] = "embedded"
    for var in ("CITEFIND_QDRANT_URL", "LA_QDRANT_URL", "LA_STORE_PATH", "LA_QDRANT_MODE",
                "CITEFIND_ZOTERO_DIR", "LA_ZOTERO_DIR"):
        os.environ.pop(var, None)

    config = _load_config(args)
    if papers:
        from .zotero import build_sample_library

        library = home / "zotero"
        entries = _demo_papers()
        build_sample_library(library, entries, Path(str(files("citefind").joinpath("demo_papers"))))
        config["zotero"] = {"enabled": True, "data_dir": str(library)}
        os.environ["CITEFIND_ZOTERO_DIR"] = str(library)  # so --serve finds it too
        config["index"]["allow_exts"] = [".pdf"]
        docs = library / "storage"
        count, kind = len(entries), "sample papers (PDF) in a sample Zotero library"
    else:
        config["index"]["allow_exts"] = [".md", ".txt", ".html"]
        docs = home / "docs"
        count, kind = len(_copy_demo_docs(docs)), "sample files"

    say = (lambda *a, **k: None) if quiet else print
    say(f"citefind {label}: {count} {kind} in {docs}")
    if papers:
        say("The studies, authors and numbers in these papers are invented for the demo.")
    say("Indexing them. The first run downloads the embedding model (about 90 MB), later runs are quick.\n")
    stats = run_complete_index([str(docs)], config=config)
    say(f"Indexed {stats.files_processed} new or changed files into {stats.chunks_created} chunks "
        f"in {stats.duration_seconds:.1f}s.\n")
    return config


def _cmd_demo(args) -> int:
    from .api import SearchAPI, reset_api
    from .storage import close_storage

    papers = bool(getattr(args, "papers", False))
    config = _index_samples(args, "demo", papers=papers)

    api = SearchAPI(config)
    queries = [(args.query, None)] if args.query else (PAPER_QUERIES if papers else DEMO_QUERIES)
    found = 0
    for query, expected in queries:
        result = api.run(query=query, k=5, per_page=3, opts={"filters": {}})
        items = result.get("items") or []
        print(f'"{query}"')
        if not items:
            print("   no match\n")
            continue
        for rank, hit in enumerate(items[: 1 if expected else 3], 1):
            name = Path(hit.path).name
            mark = ""
            if expected:
                ok = name == expected
                found += ok
                mark = "  [ok]" if ok else f"  [expected {expected}]"
            if papers:
                print(f"   {rank}. {hit.citation}  score {hit.score:.2f}{mark}")
                if hit.title:
                    print(f"      {hit.title}")
                if hit.quote:
                    print(f'      "{hit.quote[:220]}"')
            else:
                print(f"   {rank}. {name}  score {hit.score:.2f}{mark}")
                if hit.snippet:
                    print(f"      {_format_snippet(hit.snippet)[:160]}")
        print()

    if not args.query:
        print(f"{found} of {len(queries)} questions found the right file first.")
        if found * 2 < len(queries):
            print("Most questions missed. If you changed search.embedding_model, try the default "
                  "all-MiniLM-L6-v2, and if that does not help please open an issue with this output.")
    flag = " --papers" if papers else ""
    print(f"\nTry your own question:  citefind demo{flag} --query \"your words\"")
    print(f"Open the web UI on the samples:  citefind demo{flag} --serve")
    if papers:
        print("Search your own Zotero library:  citefind zotero  then  citefind find \"...\"")
    else:
        print("See citations from research papers:  citefind demo --papers")
        print("Search your own files:  citefind index ~/Documents  then  citefind find \"...\"")

    if args.serve:
        reset_api()
        close_storage()
        return _cmd_serve(args)
    return 0


# ---------------------------------------------------------------------- eval

def _cmd_eval(args) -> int:
    import json as _json

    from .api import SearchAPI
    from .evaluate import bundled_questions_path, format_report, load_questions, run_eval

    path = Path(args.questions).expanduser() if args.questions else bundled_questions_path(args.set)
    try:
        name, questions, docs = load_questions(path)
    except (OSError, ValueError) as e:
        print(f"Could not read the questions: {e}", file=sys.stderr)
        return 2

    if args.questions:
        # Your own questions run against your own index.
        config = _load_config(args)
    else:
        config = _index_samples(args, "eval", quiet=args.json, papers=docs == "demo_papers")

    score = run_eval(SearchAPI(config), questions, name=name, k=args.k)
    if args.json:
        print(_json.dumps(score.to_dict(), indent=2))
    else:
        print(format_report(score))

    if args.min_found is not None and score.found_in_k < args.min_found:
        print(f"\nRight file in top {args.k} is {score.found_in_k:.0%}, below the minimum "
              f"{args.min_found:.0%}.", file=sys.stderr)
        return 1
    return 0


# ----------------------------------------------------------------------- mcp

def _cmd_mcp(args) -> int:
    try:
        from .mcp_server import build_server
    except ImportError as e:
        print(f"The MCP server needs the mcp package: pip install --upgrade citefind ({e})", file=sys.stderr)
        return 1
    config = _load_config(args)
    server = build_server(config, agent=args.agent, read_only=args.read_only,
                          allow_notes=True if args.allow_notes else None,
                          allow_facts=True if getattr(args, "allow_facts", False) else None)
    server.run(args.transport)
    return 0



# -------------------------------------------------------------------- memory

def _memory_store(args):
    from .memory import get_memory_store

    return get_memory_store(_load_config(args))


def _cmd_memory(args) -> int:
    import json as _json
    from datetime import datetime

    from .memory import MemoryRequestError
    from .memory_tools import SYSTEM_PROMPT, tools_in_format

    action = args.memory_cmd
    if action == "tools":
        print(_json.dumps({"system_prompt": SYSTEM_PROMPT, "tools": tools_in_format(args.format),
                           "note": "AI apps get save_memory and forget_memory only when memory.allow_notes "
                                   "is true or they are connected with --allow-notes."}, indent=2))
        return 0
    store = _memory_store(args)
    agent = args.agent
    try:
        if action == "save":
            note = store.save(" ".join(args.text), namespace=agent, tags=args.tags, source="cli")
            verb = "Saved" if note["created"] else "Already saved; tags updated for"
            print(f"{verb} note {note['id']} for agent {note['agent']}.")
            return 0
        if action == "agents":
            rows = store.namespaces()
            if not rows:
                print("No notes saved yet.")
            for r in rows:
                when = datetime.fromtimestamp(r["last_updated"]).strftime("%Y-%m-%d %H:%M")
                print(f"{r['agent']:<24} {r['notes']:>6} notes   last change {when}")
            return 0
        if action == "forget":
            if args.all:
                ns = agent or store.default_namespace
                if not args.yes:
                    reply = input(f"Delete all {store.count(ns)} notes of agent {ns}? [y/N] ").strip().lower()
                    if reply not in ("y", "yes"):
                        print("Nothing deleted.")
                        return 1
                n = store.forget(namespace=agent, all=True)
            else:
                n = store.forget(ids=args.ids, namespace=agent)
            print(f"Deleted {n} note{'s' if n != 1 else ''}.")
            return 0
        if action == "search":
            notes = store.search(" ".join(args.query), namespace=agent, limit=args.limit, tags=args.tags)
        else:  # list
            notes = store.list(namespace=agent, limit=args.limit, tags=args.tags)
    except MemoryRequestError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    if args.json:
        print(_json.dumps(notes, indent=2))
        return 0
    if not notes:
        print("No matching notes." if action == "search" else "No notes saved yet.")
        return 0
    for n in notes:
        when = datetime.fromtimestamp(n["created_at"]).strftime("%Y-%m-%d")
        score = f"  {n['score']:.2f}" if "score" in n else ""
        tags = f"  [{', '.join(n['tags'])}]" if n["tags"] else ""
        print(f"{n['id']}  {when}{score}{tags}\n    {n['text']}")
    return 0


# ------------------------------------------------------------------- connect

def _cmd_connect(args) -> int:
    from . import connect

    if args.list or not args.app:
        print("Apps you can connect:")
        for name, about in connect.TARGETS.items():
            print(f"  {name:<15} {about}")
        print("\nExample: citefind connect claude-desktop --write")
        return 0 if args.list else 1
    config = _load_config(args)
    from .memory import MemoryRequestError, check_namespace

    try:
        agent = check_namespace(args.agent) if args.agent else None
    except MemoryRequestError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    if args.write:
        path = connect.config_file_for(args.app)
        if path is None:
            print(f"--write only works for apps with an MCP config file (claude-desktop, cursor). "
                  f"For {args.app}, follow these steps:\n", file=sys.stderr)
        else:
            entry = connect.mcp_command(agent, args.allow_notes, getattr(args, "config", None),
                                        getattr(args, "allow_facts", False))
            result = connect.add_mcp_server(path, entry)
            app = "Claude Desktop" if args.app == "claude-desktop" else "Cursor"
            print(f"{'Updated' if result['replaced'] else 'Added'} the citefind entry in {result['path']}.")
            if result.get("removed_old"):
                print("Removed the old local-agent entry, which this one replaces.")
            if result["backup"]:
                print(f"Your previous file is saved as {result['backup']}.")
            print(f"Quit and reopen {app} to use it.")
            return 0
    print(connect.describe(args.app, config, agent, args.allow_notes, getattr(args, "config", None),
                           getattr(args, "allow_facts", False)))
    return 0

# --------------------------------------------------------------------- serve

def _cmd_serve(args) -> int:
    try:
        import uvicorn
    except ImportError:
        print("The web UI needs uvicorn: pip install citefind", file=sys.stderr)
        return 1
    config = _load_config(args)
    if getattr(args, "config", None):
        os.environ["CITEFIND_CONFIG"] = str(Path(args.config).expanduser().resolve())
    if getattr(args, "watch", False):
        os.environ["CITEFIND_WATCH_ENABLED"] = "1"
        print("Live updates are on. Nothing is indexed until you add a file or folder: type its "
              "path in the web UI, and it is indexed and kept up to date from then on.")
        print("Folders you indexed before stay searchable. Add one again to update it and watch "
              "it; unchanged files are skipped, so that is quick.")
    host = args.host or config["web"]["host"]
    port = args.port or config["web"]["port"]
    if host not in ("127.0.0.1", "localhost", "::1"):
        if (config.get("memory", {}) or {}).get("api_key"):
            print(f"Serving on {host}. Other machines must send your API key "
                  "(Authorization: Bearer <key>) on every request.", file=sys.stderr)
        else:
            print(f"Warning: serving on {host}, but no API key is set, so requests from other "
                  "machines will be refused. Set memory.api_key in config.yaml or "
                  "CITEFIND_API_KEY to allow them.", file=sys.stderr)
    print(f"Citefind web UI: http://{'127.0.0.1' if host in ('0.0.0.0', '::') else host}:{port}")
    uvicorn.run("citefind.web.server:app", host=host, port=port, log_level="warning" if args.verbose == 0 else "info")
    return 0


# ---------------------------------------------------------------------- main

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="citefind",
                                     description="Private research memory: find the exact quote and page in your own files.")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("-c", "--config", help="Path to config.yaml")
    parser.add_argument("-v", "--verbose", action="count", default=0, help="More logging (-vv for debug)")
    sub = parser.add_subparsers(dest="cmd", metavar="command")

    p = sub.add_parser("index", aliases=["bfs-index"], help="Index files in one or more folders")
    p.add_argument("paths", nargs="*", help="Folders or files to index (default: index.paths from config)")
    p.add_argument("--max-items", type=int, default=None, help="Paths processed per checkpointed slice")
    p.add_argument("--max-tokens", type=int, default=None, help="Maximum words per chunk")
    p.add_argument("--overlap", type=int, default=None, help="Word overlap between chunks")
    p.add_argument("--ocr", action="store_true", help="Also OCR images (needs the ocr extra)")
    p.add_argument("--max-pdf-pages", type=int, default=None, help="Maximum PDF pages to read")
    p.add_argument("--allow", help="Comma-separated extensions to index, e.g. pdf,md,txt")
    p.set_defaults(func=_cmd_index)

    p = sub.add_parser("find", aliases=["search"], help="Search indexed files")
    p.add_argument("query")
    p.add_argument("-n", "--max-results", type=int, default=None, help="Results to consider (default: search.top_k)")
    p.add_argument("--page", type=int, default=1)
    p.add_argument("--per-page", type=int, default=10)
    p.add_argument("--per-file", type=int, default=None, help="Results to show per file (default 1)")
    p.add_argument("--exact", action="store_true", help="Only results containing the exact phrase")
    p.add_argument("--case-sensitive", action="store_true", help="Match letter case")
    p.add_argument("--file-type", help="Only these extensions, e.g. pdf,docx")
    p.add_argument("--path-contains", help="Only paths containing this text")
    p.add_argument("--expand", action="store_true", help="Expand the query with WordNet synonyms (needs nltk)")
    p.add_argument("--no-snippets", action="store_true", help="Hide text snippets")
    p.add_argument("--show-context", action="store_true", help=argparse.SUPPRESS)  # kept for old scripts
    p.add_argument("--json", action="store_true", help="Print results as JSON")
    p.set_defaults(func=_cmd_find)

    p = sub.add_parser("status", help="Show index location and size")
    p.set_defaults(func=_cmd_status)

    p = sub.add_parser("serve", help="Start the web UI (local only by default)")
    p.add_argument("--host", default=None)
    p.add_argument("--port", type=int, default=None)
    p.add_argument("--watch", action="store_true", help="Also keep the index up to date as files change")
    p.set_defaults(func=_cmd_serve)

    p = sub.add_parser("watch", help="Index, then keep the index up to date as files change")
    p.add_argument("paths", nargs="*", help="Folders to watch (default: index.paths and folders added in the web UI)")
    p.add_argument("--debounce", type=float, default=None, help="Seconds to wait after the last change")
    p.add_argument("--rescan", type=float, default=None, help="Minutes between full safety rescans (0 = off)")
    p.add_argument("--polling", action="store_true", help="Poll instead of OS file events (network drives)")
    p.add_argument("--no-initial-scan", action="store_true", help="Skip the catch-up pass at start")
    p.set_defaults(func=_cmd_watch)

    p = sub.add_parser("mcp", help="Run an MCP server so AI assistants can search your files and keep memory")
    p.add_argument("--transport", choices=["stdio", "streamable-http"], default="stdio")
    p.add_argument("--agent", default=None, help="Whose notes to use (each agent has its own memory)")
    p.add_argument("--allow-notes", action="store_true",
                   help="Also offer save_memory and forget_memory (off unless memory.allow_notes is true)")
    p.add_argument("--allow-facts", action="store_true",
                   help="Also offer save_fact, note and end_task (off unless engine.mcp_writes is true)")
    p.add_argument("--read-only", action="store_true",
                   help="Never offer the tools that save or forget notes or facts")
    p.set_defaults(func=_cmd_mcp)

    p = sub.add_parser("memory", help="Search, add or delete the notes AI agents keep")
    msub = p.add_subparsers(dest="memory_cmd", metavar="action", required=True)
    def _mem(name, help_text):
        q = msub.add_parser(name, help=help_text)
        q.add_argument("--agent", default=None, help="Whose notes (default: memory.default_agent)")
        q.set_defaults(func=_cmd_memory)
        return q
    q = _mem("save", "Save a note")
    q.add_argument("text", nargs="+")
    q.add_argument("--tags", default=None, help="Comma-separated tags")
    q = _mem("search", "Search notes by meaning and keywords")
    q.add_argument("query", nargs="+")
    q.add_argument("-n", "--limit", type=int, default=10)
    q.add_argument("--tags", default=None, help="Only notes with one of these comma-separated tags")
    q.add_argument("--json", action="store_true")
    q = _mem("list", "Show notes, newest first")
    q.add_argument("-n", "--limit", type=int, default=50)
    q.add_argument("--tags", default=None, help="Only notes with one of these comma-separated tags")
    q.add_argument("--json", action="store_true")
    q = _mem("forget", "Delete notes by id, or all of an agent's notes")
    q.add_argument("ids", nargs="*")
    q.add_argument("--all", action="store_true", help="Delete every note of the agent")
    q.add_argument("-y", "--yes", action="store_true", help="Do not ask for confirmation")
    _mem("agents", "List agents that have notes")
    q = _mem("tools", "Print the memory tool definitions as JSON")
    q.add_argument("--format", default="openai", choices=["openai", "anthropic", "plain"])

    p = sub.add_parser("connect", help="Set up an AI app (Claude, Cursor, Ollama, OpenAI, Groq...) to use Citefind")
    p.add_argument("app", nargs="?", help="claude-desktop, claude-code, cursor, open-webui, ollama, openai, groq, "
                                          "lmstudio or anthropic")
    p.add_argument("--agent", default=None, help="Give this app its own notes, apart from other agents")
    p.add_argument("--allow-notes", action="store_true", help="Let the app save and forget notes, not only search")
    p.add_argument("--allow-facts", action="store_true", help="Let the app save Certified facts and keep a whiteboard")
    p.add_argument("--read-only", action="store_true", help=argparse.SUPPRESS)  # the default now
    p.add_argument("--write", action="store_true", help="Add the entry to the app's config file for you")
    p.add_argument("--list", action="store_true", help="List the apps you can connect")
    p.set_defaults(func=_cmd_connect)

    p = sub.add_parser("zotero", help="Index the PDFs in your Zotero library, with titles, authors and years")
    p.add_argument("--data-dir", help="Zotero data folder (default ~/Zotero, or zotero.data_dir in config)")
    p.add_argument("--linked", action="store_true",
                   help="Also index the folders that hold linked files outside Zotero's storage")
    p.set_defaults(func=_cmd_zotero)

    p = sub.add_parser("index-browser", help="Index browser bookmarks and history")
    p.set_defaults(func=_cmd_index_browser)

    p = sub.add_parser("daemon", help="Re-index index.paths periodically")
    p.add_argument("--startup-index", action="store_true", help="Index once at start")
    p.add_argument("--idle-updates", action="store_true", help="Keep running and re-index on an interval")
    p.add_argument("--interval", type=int, default=None, help="Minutes between updates")
    p.add_argument("--max-items", type=int, default=None, help="Paths per checkpointed slice")
    p.set_defaults(func=_cmd_daemon)

    p = sub.add_parser("reset-db", help="Delete everything that was indexed")
    p.add_argument("-y", "--yes", action="store_true", help="Do not ask for confirmation")
    p.set_defaults(func=_cmd_reset_db)

    p = sub.add_parser("demo", help="Index bundled sample files and run example searches")
    p.add_argument("-q", "--query", help="Search the sample files for your own question")
    p.add_argument("--papers", action="store_true",
                   help="Use sample research papers in a sample Zotero library, with page citations")
    p.add_argument("--serve", action="store_true", help="Then open the web UI on the sample index")
    p.add_argument("--host", default=None)
    p.add_argument("--port", type=int, default=None)
    p.set_defaults(func=_cmd_demo)

    p = sub.add_parser("eval", help="Score search quality on questions with known answers")
    p.add_argument("--questions", help="Your own question file (YAML) to run against your index. "
                                       "Without it, the bundled questions run on the sample files.")
    p.add_argument("--set", default="samples", choices=["samples", "papers"],
                   help="Which bundled questions to run: everyday files (samples) or research papers")
    p.add_argument("-k", type=int, default=5, help="How many results count as found (default 5)")
    p.add_argument("--json", action="store_true", help="Print the full result as JSON")
    p.add_argument("--min-found", type=float, default=None,
                   help="Exit with an error if the share of questions found in the top k is below "
                        "this (0 to 1). Useful in CI.")
    p.set_defaults(func=_cmd_eval)

    p = sub.add_parser("setup", help="Choose optional parts: the claim check, GPU search, scanned PDFs")
    p.add_argument("--with", dest="with_parts", default=None,
                   help="Install these parts without asking, comma-separated: claim-check, gpu, ocr")
    p.add_argument("--yes", action="store_true", help="Install the suggested parts without asking")
    p.add_argument("--list", action="store_true", help="List the parts, their download sizes and what's installed")
    p.set_defaults(func=_cmd_setup)
    return parser


def _cmd_setup(args) -> int:
    from .setup_cmd import run

    parts = [s.strip() for s in args.with_parts.split(",") if s.strip()] if args.with_parts else None
    return run(with_parts=parts, yes=args.yes, list_only=args.list)


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    _setup_logging(args.verbose)
    if not getattr(args, "func", None):
        parser.print_help()
        return 1
    try:
        from .setup_cmd import first_run_offer

        first_run_offer(args.cmd)
    except Exception:
        pass  # an offer must never stop the command itself
    try:
        return int(args.func(args) or 0)
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        return 130
    except SystemExit:
        raise
    except Exception as e:
        if args.verbose >= 2:
            logger.exception("Command failed")
        print(f"Error: {e}", file=sys.stderr)
        return 1


def legacy_main(argv: Optional[List[str]] = None) -> int:
    """The old `local-agent` command. Kept for one release, then removed."""
    print("Note: local-agent is now called citefind. The local-agent command will be removed "
          "in the next release; use citefind instead.", file=sys.stderr)
    return main(argv)


if __name__ == "__main__":
    sys.exit(main())
