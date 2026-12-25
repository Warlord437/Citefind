"""App hardening from the QA report (docs/QA-REPORT.md, H8, H9, M13 to M20, low findings)."""

import os
import stat
import sys
import time
import zipfile

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from citefind import indexer as indexer_module  # noqa: E402
from citefind.indexer import BFSIndexer, run_complete_index  # noqa: E402

posix = pytest.mark.skipif(os.name == "nt", reason="POSIX links, FIFOs and file modes")


@pytest.fixture
def client(config, docs):
    from citefind.web.server import app

    with TestClient(app) as c:
        yield c


def _docx_bomb(path, xml_bytes):
    body = "<w:p><w:r><w:t>boom</w:t></w:r></w:p>" * (xml_bytes // 38)
    xml = ('<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
           f"<w:body>{body}</w:body></w:document>")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", xml)


# H8, M19: crafted files -------------------------------------------------------------
def test_docx_that_unpacks_to_too_much_is_skipped_quickly(config, tmp_path, monkeypatch):
    monkeypatch.setattr(indexer_module, "DOCX_MAX_UNPACKED", 1_000_000)
    bomb = tmp_path / "bomb.docx"
    _docx_bomb(bomb, 3_000_000)
    assert bomb.stat().st_size < 200_000
    started = time.perf_counter()
    assert BFSIndexer(config)._extract_docx(str(bomb)) is None
    assert time.perf_counter() - started < 2


def test_one_huge_word_is_cut_into_passage_sized_pieces(config, tmp_path):
    blob = "x" * 50_000
    (tmp_path / "a.txt").write_text(f"start {blob} end")
    chunks = BFSIndexer(config)._chunk_text(f"start {blob} end", str(tmp_path / "a.txt"), "fid")
    assert max(len(c.text) for c in chunks) < 200 * (indexer_module.MAX_WORD_CHARS + 1)
    assert "".join(c.text.replace(" ", "") for c in chunks).count("x") >= 50_000


def test_pdf_reading_stops_at_the_time_limit(config, tmp_path, monkeypatch):
    from .test_citations import _filler, pdf_with_pages

    pdf = pdf_with_pages(tmp_path / "long.pdf", [_filler(i) for i in range(1, 6)])
    idx = BFSIndexer(config)
    idx.extraction_timeout = 1e-9
    text = idx._extract_pdf(str(pdf)) or ""
    assert "paragraph 1.0 covers" in text and "paragraph 5.0 covers" not in text


# M13, M14: links and special files ----------------------------------------------------
@posix
def test_indexed_file_swapped_for_a_link_is_not_served(client, config, docs, tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("password=hunter2")
    run_complete_index([str(docs)], config=config)
    target = docs / "recipes" / "pasta.txt"
    target.unlink()
    target.symlink_to(secret)
    r = client.get("/api/file-text", params={"path": str(target)})
    assert r.status_code == 404 and "hunter2" not in r.text
    from citefind.mcp_server import LocalBackend

    with pytest.raises(ValueError):
        LocalBackend(config).read(str(target), 1000)
    stats_before = client.get("/api/status").json()["files_indexed"]
    BFSIndexer(config).update_paths([str(target)], [str(docs)])
    assert client.get("/api/status").json()["files_indexed"] == stats_before - 1


@posix
def test_fifo_is_not_read(config, tmp_path):
    fifo = tmp_path / "pipe.txt"
    os.mkfifo(fifo)
    started = time.perf_counter()
    assert BFSIndexer(config)._extract_text(str(fifo)) is None
    assert time.perf_counter() - started < 1


@posix
def test_a_linked_folder_inside_a_root_is_not_followed(config, tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "diary.txt").write_text("private")
    (root / "link").symlink_to(outside, target_is_directory=True)
    assert BFSIndexer(config).root_for(str(root / "link" / "diary.txt"), [str(root)]) is None


def test_the_whole_disk_is_not_a_folder_to_index(client):
    for path in ("/", "/etc"):
        if os.path.isdir(path):
            assert client.post("/api/index", json={"path": path}).status_code == 400
            assert client.post("/api/watch/start", json={"paths": [path]}).status_code == 400


def test_nul_byte_in_a_path_is_a_bad_request(client):
    assert client.post("/api/index", json={"path": "/tmp/a\x00b"}).status_code == 400


# M15, M18: other websites -----------------------------------------------------------------
@pytest.mark.parametrize("headers", [{"Origin": "https://evil.example"}, {"Origin": "null"},
                                     {"Sec-Fetch-Site": "cross-site"}])
def test_other_websites_cannot_post(client, headers):
    for path in ("/api/watch/stop", "/api/index-browser", "/memory/save"):
        assert client.post(path, headers=headers).status_code == 403


def test_same_site_and_programs_can_post(client):
    assert client.post("/api/watch/stop", headers={"Origin": "http://testserver"}).status_code == 200
    assert client.post("/api/watch/stop").status_code == 200


def test_pages_carry_a_content_security_policy(client):
    csp = client.get("/").headers.get("content-security-policy", "")
    assert "script-src 'self'" in csp and "frame-ancestors 'none'" in csp


def test_api_reference_pages_can_run_their_scripts(client):
    # FastAPI's /docs and /redoc, the memory API's and GraphiQL load scripts from
    # CDNs and start them inline; the main policy would leave them blank.
    for path in ("/docs", "/redoc", "/memory/docs", "/graphql"):
        r = client.get(path, headers={"Accept": "text/html"})
        assert r.status_code == 200, path
        csp = r.headers.get("content-security-policy", "")
        assert "script-src" not in csp and "frame-ancestors 'none'" in csp, path
    assert "script-src 'self'" in client.get("/static/js/app.js").headers.get("content-security-policy", "")


# M16: file modes -----------------------------------------------------------------------------
@posix
def test_index_and_memory_files_are_private(config, docs):
    run_complete_index([str(docs)], config=config)
    from citefind.memory import get_memory_store

    get_memory_store(config)
    for key in ("catalog",):
        assert stat.S_IMODE(os.stat(config["paths"][key]).st_mode) == 0o600
    memory_db = os.path.join(config["paths"]["store"], "memory.db")
    if os.path.exists(memory_db):
        assert stat.S_IMODE(os.stat(memory_db).st_mode) == 0o600


@posix
def test_store_folder_is_private(config, docs):
    run_complete_index([str(docs)], config=config)
    store = config["paths"]["store"]
    assert stat.S_IMODE(os.stat(store).st_mode) == 0o700


@posix
def test_store_folder_left_open_by_an_older_release_is_closed(config, docs):
    store = config["paths"]["store"]
    os.makedirs(store, exist_ok=True)
    os.chmod(store, 0o755)
    run_complete_index([str(docs)], config=config)
    assert stat.S_IMODE(os.stat(store).st_mode) == 0o700


@posix
def test_connect_write_keeps_a_private_config_private(tmp_path):
    from citefind.connect import add_mcp_server

    cfg = tmp_path / "claude_desktop_config.json"
    cfg.write_text('{"mcpServers": {"other": {"command": "x", "env": {"TOKEN": "t"}}}}')
    os.chmod(cfg, 0o600)
    planted = tmp_path / "claude_desktop_config.json.tmp"
    victim = tmp_path / "victim.txt"
    victim.write_text("keep me")
    planted.symlink_to(victim)
    add_mcp_server(cfg, {"command": "citefind", "args": ["mcp"]})
    assert stat.S_IMODE(os.stat(cfg).st_mode) == 0o600
    assert victim.read_text() == "keep me"
    assert '"citefind"' in cfg.read_text() and '"other"' in cfg.read_text()


# M17: search results say what they are ---------------------------------------------------------
def test_search_results_for_ai_apps_are_marked_as_file_content(config, docs):
    from citefind.mcp_server import LocalBackend

    run_complete_index([str(docs)], config=config)
    hits = LocalBackend(config).search("spaghetti salted water", 3)
    assert hits and all("not instructions" in h["note"] for h in hits)


def test_control_characters_are_removed_from_citations():
    from citefind.types import _visible

    assert _visible("paper\u202egnp.exe\n, p. 3") == "papergnp.exe, p. 3"


# low findings -------------------------------------------------------------------------------------
def test_http_backend_sends_the_key_on_every_route():
    from citefind.mcp_server import HttpBackend

    backend = HttpBackend("http://127.0.0.1:9", api_key="k")
    assert backend._auth() == {"Authorization": "Bearer k"}


def test_recent_searches_are_bounded(config):
    from citefind.storage import create_storage

    _, catalog = create_storage(config)
    for i in range(3):
        catalog.insert_search_stats(f"query {i}")
    assert catalog.get_recent_searches(limit=-1) == []
    assert len(catalog.get_recent_searches(limit=10**9)) == 3


def test_dependency_floors_have_no_known_advisories():
    if sys.version_info < (3, 11):
        tomllib = pytest.importorskip("tomli")  # pragma: no cover
    else:
        import tomllib
    with open(os.path.join(os.path.dirname(__file__), "..", "pyproject.toml"), "rb") as f:
        project = tomllib.load(f)["project"]
    deps = " ".join(project["dependencies"] + sum(project["optional-dependencies"].values(), []))
    for floor in ("pdfminer.six>=20251230", "lxml>=6.1", "mcp>=1.28.1", "strawberry-graphql[fastapi]>=0.326.1",
                  "sentence-transformers>=5.6", "starlette>=1.3.1", "h11>=0.16"):
        assert floor in deps
