import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from search.indexer import run_complete_index  # noqa: E402


@pytest.fixture
def client(config, docs):
    from web.server import app

    with TestClient(app) as c:
        yield c


def test_status(client):
    data = client.get("/api/status").json()
    assert data["status"] == "ok"
    assert data["files_indexed"] == 0


def test_index_then_search(client, docs):
    r = client.post("/api/index", json={"path": str(docs)})
    assert r.status_code == 200, r.text
    assert r.json()["files_processed"] == 3

    r = client.post("/api/search", json={"query": "spaghetti basil"})
    assert r.status_code == 200
    items = r.json()["items"]
    assert items and items[0]["path"].endswith("pasta.txt")


def test_index_rejects_files_and_missing_paths(client, docs):
    assert client.post("/api/index", json={"path": str(docs / "recipes" / "pasta.txt")}).status_code == 400
    assert client.post("/api/index", json={"path": str(docs / "nope")}).status_code == 400


def test_foreign_host_header_is_rejected(client):
    r = client.get("/api/status", headers={"host": "evil.example.com"})
    assert r.status_code == 400


def test_no_cors_headers_for_other_sites(client):
    r = client.get("/api/status", headers={"origin": "https://evil.example.com"})
    assert "access-control-allow-origin" not in {k.lower() for k in r.headers}


def test_open_file_refuses_unindexed_paths(client, tmp_path, monkeypatch, config, docs):
    monkeypatch.setattr("pathlib.Path.home", classmethod(lambda cls: tmp_path))
    opened = []
    monkeypatch.setattr("subprocess.run", lambda *a, **k: opened.append(a))

    stray = tmp_path / "not-indexed.sh"
    stray.write_text("echo hi")
    assert client.post("/api/open-file", json={"path": str(stray)}).status_code == 403
    assert opened == []

    run_complete_index([str(docs)], config=config)
    r = client.post("/api/open-file", json={"path": str(docs / "recipes" / "pasta.txt")})
    # On a machine without a desktop opener the call may fail with 500/501,
    # but it must get past the access check.
    assert r.status_code != 403


def test_root_serves_ui(client):
    r = client.get("/")
    assert r.status_code == 200
