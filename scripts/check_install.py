"""Check an installed Citefind end to end, the way a new user would use it.

Run it with the Python of the environment Citefind is installed in. It uses a
temporary home folder and index, so it never touches your own index.

    python scripts/check_install.py --papers tests/install/papers.json --pdfs DIR

DIR holds the PDFs named in the papers file (CI downloads them from arXiv).
The check indexes them with the command line, searches each paper's question,
indexes a copy of the folder (which should reuse the stored vectors), starts
the web UI in watch mode and adds a file through it, and asks the MCP server.

With --upgraded it checks an index made by an older version instead: search
works before anything is re-indexed, and indexing again skips every file.
"""

import argparse
import asyncio
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path


def fail(message):
    print(f"FAILED: {message}", file=sys.stderr)
    sys.exit(1)


def ok(message):
    print(f"ok: {message}", flush=True)


def download(papers, folder):
    """Fetch the papers that are not in the folder yet, trying each a few times."""
    folder.mkdir(parents=True, exist_ok=True)
    for p in papers:
        target = folder / p["file"]
        if target.is_file() and target.stat().st_size > 0:
            continue
        for attempt in range(4):
            try:
                req = urllib.request.Request(p["url"], headers={"User-Agent": "citefind-install-check"})
                with urllib.request.urlopen(req, timeout=120) as r:
                    data = r.read()
                if not data.startswith(b"%PDF"):
                    raise ValueError("not a PDF")
                target.write_bytes(data)
                ok(f"downloaded {p['file']} ({len(data) // 1024} KB)")
                break
            except Exception as e:
                if attempt == 3:
                    fail(f"could not download {p['url']}: {e}")
                time.sleep(10 * (attempt + 1))


def citefind_exe():
    name = "citefind.exe" if os.name == "nt" else "citefind"
    exe = Path(sys.executable).parent / name
    if not exe.exists():
        exe = shutil.which("citefind")
    if not exe:
        fail("the citefind command is not installed in this environment")
    return str(exe)


def run(*args, timeout=900):
    started = time.perf_counter()
    proc = subprocess.run([citefind_exe(), *args], capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        fail(f"citefind {' '.join(args)} exited with {proc.returncode}\n{proc.stdout}\n{proc.stderr}")
    return proc.stdout, time.perf_counter() - started


def find(question, folder=None):
    args = ["find", question, "--json", "--per-page", "5"]
    if folder:
        args += ["--path-contains", folder]
    out, _ = run(*args)
    return json.loads(out)["items"]


def check_search(papers, folder=None, label="search"):
    for p in papers:
        items = find(p["question"], folder)
        names = [Path(h["path"]).name for h in items[:3]]
        if p["file"] not in names:
            fail(f"{label}: '{p['question']}' did not find {p['file']} in the top 3 (got {names})")
        hit = items[names.index(p["file"])]
        if not hit.get("page_start"):
            fail(f"{label}: the result for {p['file']} has no page number")
        if not (hit.get("quote") or hit.get("snippet")):
            fail(f"{label}: the result for {p['file']} has no quote or snippet")
        ok(f"{label}: found {p['file']} (rank {names.index(p['file']) + 1}, page {hit['page_start']})")


def index_stats(folder):
    """Index in a separate process to see what was embedded and what was reused.

    A separate process, because the embedded vector store can only be open in
    one process at a time and the web UI is started later.
    """
    code = ("import json, sys; from citefind.config import load_config; "
            "from citefind.indexer import run_complete_index; "
            "s = run_complete_index([sys.argv[1]], config=load_config(None)); "
            "print('STATS ' + json.dumps({'files': s.files_processed, 'created': s.chunks_created, "
            "'reused': s.chunks_reused}))")
    proc = subprocess.run([sys.executable, "-c", code, str(folder)], capture_output=True, text=True, timeout=900)
    lines = [ln for ln in proc.stdout.splitlines() if ln.startswith("STATS ")]
    if proc.returncode != 0 or not lines:
        fail(f"indexing {folder} failed\n{proc.stdout}\n{proc.stderr}")
    return json.loads(lines[-1][6:])


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def http(port, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())


def check_watch_ui(pdf, question, work):
    port = free_port()
    log = open(work / "serve.log", "w")
    server = subprocess.Popen([citefind_exe(), "serve", "--watch", "--host", "127.0.0.1", "--port", str(port)],
                              stdout=log, stderr=subprocess.STDOUT)
    try:
        deadline = time.time() + 180
        while True:
            try:
                http(port, "/api/status")
                break
            except Exception:
                if server.poll() is not None or time.time() > deadline:
                    fail("the web UI did not start:\n" + (work / "serve.log").read_text())
                time.sleep(1)
        watch = http(port, "/api/watch")
        if watch.get("roots"):
            fail(f"serve --watch started on its own: {watch['roots']}")
        ok("serve --watch starts with nothing being indexed")

        added = work / "added-in-the-web-ui"
        added.mkdir()
        target = added / ("new-" + pdf.name)
        shutil.copy(pdf, target)
        reply = http(port, "/api/index", {"path": str(target)})
        if reply.get("kind") != "file":
            fail(f"adding a file in the web UI was refused: {reply}")
        deadline = time.time() + 300
        while time.time() < deadline:
            items = http(port, "/api/search", {"query": question, "path_contains": "added-in-the-web-ui"}).get("items", [])
            if any(Path(h["path"]).name == target.name for h in items):
                ok("a file typed into the web UI was indexed and is searchable")
                return
            time.sleep(2)
        fail("the file added in the web UI never became searchable:\n" + (work / "serve.log").read_text())
    finally:
        server.terminate()
        try:
            server.wait(30)
        except subprocess.TimeoutExpired:
            server.kill()
        log.close()


async def _ask_mcp(question):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(command=citefind_exe(), args=["mcp"], env=dict(os.environ))
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = {t.name for t in (await session.list_tools()).tools}
            result = await session.call_tool("cite_sources", {"question": question, "limit": 3})
            text = "".join(getattr(c, "text", "") for c in result.content)
            return tools, text


def check_mcp(paper):
    tools, text = asyncio.run(asyncio.wait_for(_ask_mcp(paper["question"]), 300))
    for name in ("search_files", "cite_sources", "read_file"):
        if name not in tools:
            fail(f"the MCP server does not offer {name} (offers {sorted(tools)})")
    if "save_memory" in tools:
        fail("the MCP server offers save_memory, but it should be read-only by default")
    if paper["file"] not in text:
        fail(f"the MCP cite_sources tool did not cite {paper['file']}: {text[:1500]}")
    ok("the MCP server answers with read-only tools and cites the right paper")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--papers", required=True, help="JSON file listing the papers and their questions")
    ap.add_argument("--pdfs", required=True, help="Folder holding the PDFs")
    ap.add_argument("--download", action="store_true", help="Download the papers missing from --pdfs, then stop")
    ap.add_argument("--home", help="Home folder to use (default: a new temporary one)")
    ap.add_argument("--expect-version", help="Fail unless citefind --version reports this")
    ap.add_argument("--upgraded", action="store_true",
                    help="Check an index that an older version made in --home, instead of a new one")
    args = ap.parse_args()

    papers = json.loads(Path(args.papers).read_text())["papers"]
    pdfs = Path(args.pdfs).resolve()
    if args.download:
        download(papers, pdfs)
        return
    missing = [p["file"] for p in papers if not (pdfs / p["file"]).is_file()]
    if missing:
        fail(f"missing PDFs in {pdfs}: {missing}")

    work = Path(tempfile.mkdtemp(prefix="citefind-check-"))
    # Run from an empty folder, so Python never picks up a source checkout of
    # Citefind instead of the installed package.
    os.chdir(work)
    home = Path(args.home).resolve() if args.home else work / "home"
    home.mkdir(parents=True, exist_ok=True)
    os.environ["HOME"] = str(home)
    os.environ["USERPROFILE"] = str(home)
    os.environ.setdefault("CITEFIND_STORE_PATH", str(home / "citefind-index"))

    out, _ = run("--version")
    ok(out.strip())
    if args.expect_version and args.expect_version not in out:
        fail(f"expected version {args.expect_version}, got {out.strip()}")

    if args.upgraded:
        check_search(papers, label="search on the old index")
        stats = index_stats(pdfs)
        if stats["files"]:
            fail(f"indexing the same folder again re-read {stats['files']} unchanged files")
        ok("indexing the same folder again skipped every unchanged file")
        check_search(papers, label="search after re-indexing")
        return

    _, seconds = run("index", str(pdfs))
    ok(f"indexed {len(papers)} real PDFs in {seconds:.0f}s")
    check_search(papers)

    copy = work / "copy-of-papers"
    shutil.copytree(pdfs, copy)
    started = time.perf_counter()
    stats = index_stats(copy)
    if stats["created"] == 0 or stats["reused"] != stats["created"]:
        fail(f"a copied folder was embedded again ({stats['reused']} of {stats['created']} passages reused)")
    ok(f"a copy of the folder reused all {stats['reused']} passages in {time.perf_counter() - started:.0f}s")

    check_watch_ui(pdfs / papers[0]["file"], papers[0]["question"], work)
    check_mcp(papers[1])
    ok("all checks passed")


if __name__ == "__main__":
    main()
