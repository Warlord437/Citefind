import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from citefind.indexer import run_complete_index  # noqa: E402


@pytest.fixture
def client(config, docs):
    from citefind.web.server import app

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


@pytest.fixture
def remote(config, docs):
    """A client on another machine that sends a trusted host name."""
    from citefind.web.server import app

    with TestClient(app, client=("192.168.1.50", 50000)) as c:
        yield c


def test_other_machines_are_refused_without_a_key(remote):
    # The host-name check doesn't stop them: they can send "localhost".
    for method, url in (("get", "/api/status"), ("get", "/api/folders"),
                        ("post", "/memory/search"), ("get", "/graphql?query={__typename}")):
        r = getattr(remote, method)(url, headers={"host": "localhost"})
        assert r.status_code == 403, (url, r.text)
        assert "api_key" in r.json()["detail"]


def test_other_machines_need_the_key_on_every_route(remote, monkeypatch):
    monkeypatch.setenv("CITEFIND_API_KEY", "s3cret")
    assert remote.get("/api/status").status_code == 401
    assert remote.get("/api/status", headers={"Authorization": "Bearer nope"}).status_code == 401
    ok = {"Authorization": "Bearer s3cret"}
    assert remote.get("/api/status", headers=ok).status_code == 200
    r = remote.post("/memory/search", json={"query": "x", "include_files": False}, headers=ok)
    assert r.status_code == 200


def test_this_computer_needs_no_key_for_the_web_ui(client, monkeypatch):
    monkeypatch.setenv("CITEFIND_API_KEY", "s3cret")
    assert client.get("/api/status").status_code == 200
    assert client.post("/memory/search", json={"query": "x"}).status_code == 401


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


def test_folder_map_endpoints(client, docs):
    run_complete_index([str(docs)])
    tree = client.get("/api/folders").json()["tree"]
    assert tree["files"] == 3
    assert {c["name"] for c in tree["children"]} == {"recipes", "work"}

    files = client.get("/api/folder-files", params={"path": str(docs / "recipes")}).json()["files"]
    assert sorted(f["name"] for f in files) == ["bread.md", "pasta.txt"]


def test_file_text_only_for_indexed_files(client, docs):
    run_complete_index([str(docs)])
    r = client.get("/api/file-text", params={"path": str(docs / "recipes" / "pasta.txt")})
    assert r.status_code == 200
    assert "spaghetti" in r.json()["text"]
    r = client.get("/api/file-text", params={"path": str(docs / ".hidden" / "secret.txt")})
    assert r.status_code == 404


def test_watch_start_and_stop(client, docs):
    assert client.get("/api/watch").json()["running"] is False
    r = client.post("/api/watch/start", json={"paths": [str(docs)]})
    assert r.status_code == 200, r.text
    assert r.json()["running"] is True
    # With live updates on, indexing a folder runs in the background.
    r = client.post("/api/index", json={"path": str(docs / "recipes")})
    assert r.json()["status"] == "queued"
    assert client.post("/api/watch/stop").json()["running"] is False
    assert client.post("/api/watch/start", json={"paths": [str(docs / "nope")]}).status_code == 400


def test_serve_watch_indexes_nothing_until_a_folder_is_chosen(config_file, docs, tmp_path, monkeypatch):
    import yaml

    plain = tmp_path / "plain.yaml"
    plain.write_text(yaml.safe_dump({"qdrant": {"mode": "embedded"}, "paths": {"store": str(tmp_path / "store")}}))
    monkeypatch.setenv("CITEFIND_CONFIG", str(plain))
    monkeypatch.setenv("CITEFIND_WATCH_ENABLED", "1")
    from citefind.web.server import app, get_watcher, stop_watcher

    try:
        with TestClient(app) as c:
            # Nothing was chosen, so nothing is watched or indexed at start.
            assert get_watcher() is None
            assert c.get("/api/watch").json()["running"] is False
            # The first folder picked in the web UI is indexed and watched.
            r = c.post("/api/index", json={"path": str(docs)})
            assert r.status_code == 200, r.text
            assert r.json()["watching"] is True
            assert get_watcher() is not None
    finally:
        stop_watcher()
