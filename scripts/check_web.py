"""Open the web UI in a real browser (headless Chromium) and check that it works.

The check starts the server on the bundled sample files, with the small fake
embedding model the tests use, then checks in the browser that:

- the 3D graph tab draws its canvas, with the graph library loaded from its
  CDN under the page's Content-Security-Policy,
- the API reference pages (/docs, /redoc, /memory/docs and GraphiQL at
  /graphql) render,
- no page reports a Content-Security-Policy violation or a script error.

It also prints the Subresource Integrity hash of the graph library and checks
it against the integrity attribute in index.html, when there is one.

    pip install playwright && python -m playwright install --with-deps chromium
    python scripts/check_web.py --shots /tmp/web-shots

It needs network access to the CDNs the pages use, and a source checkout
(it borrows the fake embedding model from tests/conftest.py).
"""

import argparse
import base64
import hashlib
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

SERVER = r"""
import sys
sys.path.insert(0, sys.argv[3])
from conftest import FakeEmbedder
import citefind.indexer, citefind.model_loader, citefind.retriever
model = FakeEmbedder()
for mod in (citefind.model_loader, citefind.indexer, citefind.retriever):
    mod.get_embedding_model = lambda *a, **k: model
from citefind.indexer import run_complete_index
run_complete_index([sys.argv[1]])
import uvicorn
uvicorn.run("citefind.web.server:app", host="127.0.0.1", port=int(sys.argv[2]), log_level="warning")
"""

# Recorded before any page script runs, so a blocked script is seen too.
RECORD = """
window.__csp = [];
document.addEventListener('securitypolicyviolation', (e) => {
  window.__csp.push(e.violatedDirective + ' ' + (e.blockedURI || 'inline'));
});
"""


def fail(message):
    print(f"FAILED: {message}", flush=True)
    sys.exit(1)


def ok(message):
    print(f"ok: {message}", flush=True)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def graph_library():
    html = (ROOT / "citefind" / "web" / "static" / "index.html").read_text()
    tag = next((t for t in re.findall(r"<script[^>]+>", html) if "3d-force-graph" in t), None)
    if not tag:
        fail("index.html loads no 3d-force-graph script")
    url = re.search(r'src="([^"]+)"', tag)[1]
    integrity = re.search(r'integrity="([^"]+)"', tag)
    return url, integrity[1] if integrity else None


def check_integrity():
    url, integrity = graph_library()
    with urllib.request.urlopen(url, timeout=60) as r:
        body = r.read()
    actual = "sha384-" + base64.b64encode(hashlib.sha384(body).digest()).decode()
    print(f"graph library: {url} ({len(body)} bytes) integrity {actual}", flush=True)
    if integrity and integrity != actual:
        fail(f"index.html says integrity {integrity}, but the CDN serves {actual}")
    if integrity:
        ok("the graph library's integrity hash matches index.html")


def start_server(work):
    docs = work / "docs"
    shutil.copytree(ROOT / "citefind" / "demo_docs", docs, ignore=shutil.ignore_patterns("__init__.py", "__pycache__"))
    env = dict(os.environ, CITEFIND_HOME=str(work / "home"), CITEFIND_STORE_PATH=str(work / "store"))
    env.pop("CITEFIND_CONFIG", None)
    port = free_port()
    log = open(work / "server.log", "w")
    proc = subprocess.Popen([sys.executable, "-c", SERVER, str(docs), str(port), str(ROOT / "tests")],
                            stdout=log, stderr=subprocess.STDOUT, env=env, cwd=work)
    base = f"http://127.0.0.1:{port}"
    deadline = time.time() + 180
    while time.time() < deadline:
        if proc.poll() is not None:
            fail("the server stopped:\n" + (work / "server.log").read_text())
        try:
            urllib.request.urlopen(base + "/api/status", timeout=2)
            return proc, base
        except OSError:
            time.sleep(0.5)
    proc.kill()
    fail("the server did not start:\n" + (work / "server.log").read_text())


def open_page(browser, url):
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    errors = []
    page.on("pageerror", lambda e: errors.append(f"script error: {e}"))
    page.on("console", lambda m: errors.append(f"console: {m.text}") if m.type == "error" else None)
    page.add_init_script(RECORD)
    page.goto(url, wait_until="load")
    return page, errors


def finish(page, errors, shots, name, ignore=()):
    if shots:
        page.screenshot(path=str(Path(shots) / f"{name}.png"))
    violations = page.evaluate("window.__csp")
    problems = [e for e in errors + violations if not any(i in e for i in ignore)]
    page.close()
    return problems


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--shots", help="Folder for screenshots of each page")
    args = ap.parse_args()
    if args.shots:
        Path(args.shots).mkdir(parents=True, exist_ok=True)

    check_integrity()
    from playwright.sync_api import sync_playwright

    work = Path(tempfile.mkdtemp(prefix="citefind-web-"))
    proc, base = start_server(work)
    failed = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(args=["--use-gl=swiftshader", "--enable-unsafe-swiftshader"])

            page, errors = open_page(browser, base + "/")
            page.locator('.viz-tab[data-view="3d"]').click()
            try:
                page.wait_for_selector("#graph3d canvas", timeout=60000)
            except Exception:
                text = page.locator("#graph3d").inner_text()
                failed.append(f"3D graph: no canvas was drawn ({text.strip()[:200]!r})")
            else:
                page.wait_for_timeout(2000)
                if not page.evaluate("typeof window.ForceGraph3D === 'function'"):
                    failed.append("3D graph: the graph library did not load")
            problems = finish(page, errors, args.shots, "graph", ignore=("status of 404",))
            if problems:
                failed.append(f"3D graph: {problems}")
            else:
                ok("the 3D graph draws under the page's Content-Security-Policy")

            for path, ready in (("/docs", ".swagger-ui .info"), ("/memory/docs", ".swagger-ui .info"),
                                ("/redoc", "[role=search], .api-content, h1"),
                                ("/graphql", ".graphiql-container")):
                page, errors = open_page(browser, base + path)
                try:
                    page.wait_for_selector(ready, timeout=60000)
                except Exception:
                    failed.append(f"{path}: the page did not render")
                # The server has no favicon, which the browser reports as a 404.
                problems = finish(page, errors, args.shots, path.strip("/").replace("/", "-"),
                                  ignore=("status of 404",))
                if problems:
                    failed.append(f"{path}: {problems}")
                elif not any(f.startswith(path + ":") for f in failed):
                    ok(f"{path} renders with no policy violation or script error")
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(10)
        except subprocess.TimeoutExpired:
            proc.kill()
    if failed:
        print((work / "server.log").read_text()[-3000:])
        fail("\n  ".join([""] + failed))
    ok("all web checks passed")


if __name__ == "__main__":
    main()
