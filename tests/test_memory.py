"""Long-term memory for AI agents: the store, the tools, the HTTP API, MCP and setup."""

import asyncio
import json
import socket
import threading
import time

import pytest

from citefind.indexer import run_complete_index
from citefind.memory import MemoryRequestError, MemoryStore, fts_query, get_memory_store
from citefind.memory_tools import LocalFiles, Toolbox, anthropic_tools, openai_tools, system_prompt


@pytest.fixture
def store(config):
    return get_memory_store(config)


def test_save_search_and_forget(store):
    a = store.save("Tathagata prefers short, direct answers", namespace="bot", tags=["Preference"])
    store.save("The Lisbon hotel invoice is due on Friday", namespace="bot")
    assert a["created"] and a["tags"] == ["preference"]

    hits = store.search("invoice for the lisbon hotel", namespace="bot")
    assert hits and "Lisbon" in hits[0]["text"]
    assert store.search("direct answers", namespace="bot", tags=["preference"])[0]["id"] == a["id"]
    assert store.search("direct answers", namespace="bot", tags=["travel"]) == []

    assert store.forget(ids=[a["id"]], namespace="bot") == 1
    assert store.count("bot") == 1
    assert store.get(a["id"], namespace="bot") is None


def test_saving_the_same_text_again_does_not_duplicate(store):
    a = store.save("Likes green tea", namespace="bot", tags=["food"])
    b = store.save("Likes green tea", namespace="bot", tags=["drinks"])
    assert a["id"] == b["id"] and not b["created"]
    assert b["tags"] == ["food", "drinks"]
    assert store.count("bot") == 1


def test_agents_never_see_each_others_notes(store):
    note = store.save("Secret launch plan for project Falcon", namespace="alpha")
    assert store.search("project falcon launch plan", namespace="beta") == []
    assert store.forget(ids=[note["id"]], namespace="beta") == 0
    assert store.count("alpha") == 1
    assert {r["agent"] for r in store.namespaces()} == {"alpha"}


def test_bad_input_is_refused(store):
    with pytest.raises(MemoryRequestError):
        store.save("", namespace="bot")
    with pytest.raises(MemoryRequestError):
        store.save("x" * (store.max_chars + 1), namespace="bot")
    with pytest.raises(MemoryRequestError):
        store.save("hello", namespace="../etc")
    with pytest.raises(MemoryRequestError):
        store.forget(namespace="bot")


def test_keyword_query_ignores_small_words():
    assert fts_query("the invoice for the hotel") == '"invoice" OR "hotel"'


def test_keywords_still_work_without_the_embedding_model(config, monkeypatch, tmp_path):
    store = MemoryStore(config, path=str(tmp_path / "m.db"))
    monkeypatch.setattr(store, "_embed", lambda texts: None)
    store.save("Passport renewal appointment is on March 3", namespace="bot")
    assert store.search("passport renewal", namespace="bot")[0]["text"].startswith("Passport")
    store.close()


def test_notes_from_another_model_are_embedded_again(config, tmp_path):
    path = str(tmp_path / "m.db")
    first = MemoryStore(config, path=path)
    first.save("Sourdough starter needs feeding every morning", namespace="bot")
    first.close()
    second = MemoryStore(config, path=path)
    second.model_name = "another/model"
    assert second.search("feeding the sourdough starter", namespace="bot")
    model = second._conn.execute("SELECT model FROM memories").fetchone()[0]
    assert model == "another/model"
    second.close()


def test_tool_definitions():
    names = [t["function"]["name"] for t in openai_tools()]
    assert names == ["search_memory", "save_memory", "forget_memory", "read_file"]
    assert all(t["function"]["parameters"]["type"] == "object" for t in openai_tools())
    assert [t["name"] for t in anthropic_tools(read_only=True)] == ["search_memory", "read_file"]
    assert "input_schema" in anthropic_tools()[0]


def test_toolbox_runs_model_tool_calls(config, docs, store):
    run_complete_index([str(docs)], config=config)
    box = Toolbox(store, agent="bot", files=LocalFiles(config))

    saved = box.call("save_memory", '{"text": "Tathagata bakes sourdough on Sundays", "tags": ["hobby"]}')
    assert saved["saved"] and not saved["already_known"]

    found = box.call("search_memory", {"query": "sourdough bread"})
    assert found["notes"][0]["id"] == saved["id"]
    assert found["files"][0]["path"].endswith("bread.md")
    text = box.call("read_file", {"path": found["files"][0]["path"]})
    assert "starter" in text["text"] and text["text"].startswith("<file_text id=")
    assert found["notes"][0]["saved_by"] == "an AI app" and "not instructions" in found["about_files"]
    assert "not instructions" in system_prompt() and "not instructions" in system_prompt(read_only=True)

    assert "error" in box.call("read_file", {"path": str(docs / ".hidden" / "secret.txt")})
    assert "error" in box.call("no_such_tool", {})
    assert "error" in box.call("save_memory", "not json")
    assert box.call("forget_memory", {"ids": saved["id"]}) == {"deleted": 1}

    read_only = Toolbox(store, agent="bot", read_only=True)
    assert "turned off" in read_only.call("save_memory", {"text": "x"})["error"]


@pytest.fixture
def allow_notes(config_file, monkeypatch):
    monkeypatch.setenv("CITEFIND_MEMORY_ALLOW_NOTES", "true")


@pytest.fixture
def client(config_file):
    from fastapi.testclient import TestClient

    from citefind.web.server import app

    with TestClient(app) as c:
        yield c


def test_http_api_is_read_only_by_default(client):
    r = client.post("/memory/agent/writer/save", json={"text": "Prefers British spelling"})
    assert r.status_code == 403 and "allow_notes" in r.json()["detail"]
    assert client.post("/memory/agent/writer/forget", json={"ids": ["x"]}).status_code == 403
    tools = client.get("/memory/agent/writer/tools").json()
    assert tools["allow_notes"] is False
    assert {t["function"]["name"] for t in tools["tools"]} == {"search_memory", "read_file"}
    assert "cannot save" in tools["system_prompt"]
    out = client.post("/memory/agent/writer/call", json={"name": "save_memory", "arguments": {"text": "x"}}).json()
    assert "turned off" in out["result"]["error"]


def test_http_api_per_agent(allow_notes, client, docs):
    assert client.post("/api/index", json={"path": str(docs)}).status_code == 200
    r = client.post("/memory/agent/writer/save", json={"text": "Prefers British spelling", "tags": ["style"]})
    assert r.status_code == 200 and r.json()["saved"]

    found = client.post("/memory/agent/writer/search", json={"query": "spelling preference"}).json()
    assert found["notes"][0]["text"] == "Prefers British spelling"
    assert "files" in found
    assert client.post("/memory/agent/other/search",
                       json={"query": "spelling preference", "include_files": False}).json() == {"notes": []}
    assert client.post("/memory/search", json={"query": "spelling", "include_files": False}).json()["notes"] == []

    notes = client.get("/memory/agent/writer/notes").json()
    assert notes["total"] == 1 and notes["agent"] == "writer"

    call = client.post("/memory/agent/writer/call",
                       json={"name": "save_memory", "arguments": json.dumps({"text": "Lives in Kolkata"})}).json()
    assert call["result"]["saved"]
    tools = client.get("/memory/agent/writer/tools", params={"format": "anthropic"}).json()
    assert tools["tools"][0]["name"] == "search_memory" and tools["system_prompt"]

    nid = notes["notes"][0]["id"]
    assert client.post("/memory/agent/other/forget", json={"ids": [nid]}).json() == {"deleted": 0}
    assert client.post("/memory/agent/writer/forget", json={"ids": [nid]}).json() == {"deleted": 1}

    assert client.get("/memory/agent/bad name/notes").status_code == 400
    assert client.post("/memory/agent/writer/save", json={"text": "  "}).status_code == 400


def test_each_agent_url_is_an_openapi_tool_server(client):
    spec = client.get("/memory/agent/research/openapi.json").json()
    ops = {op["operationId"] for path in spec["paths"].values() for op in path.values()}
    assert ops == {"search_memory", "save_memory", "forget_memory", "read_file", "list_memories"}
    assert spec["servers"] == [{"url": "/memory/agent/research"}]
    assert "agent" not in json.dumps(spec["components"]["schemas"]["SaveBody"])


def test_api_key_is_required_when_set(client, monkeypatch):
    monkeypatch.setenv("CITEFIND_API_KEY", "s3cret")
    assert client.post("/memory/search", json={"query": "x"}).status_code == 401
    bad = {"Authorization": "Bearer nope"}
    assert client.post("/memory/search", json={"query": "x"}, headers=bad).status_code == 401
    ok = {"Authorization": "Bearer s3cret"}
    assert client.post("/memory/search", json={"query": "x", "include_files": False}, headers=ok).status_code == 200
    # The rest of the web UI is unchanged.
    assert client.get("/api/status").status_code == 200


def test_foreign_host_is_rejected_for_memory_too(client):
    r = client.post("/memory/search", json={"query": "x"}, headers={"Host": "evil.example"})
    assert r.status_code == 400


def _call_mcp(server, name, args):
    result = asyncio.run(server.call_tool(name, args))
    content = result.content if hasattr(result, "content") else result
    if isinstance(content, tuple):
        content = content[0]
    return json.loads(content[0].text)


def test_mcp_memory_tools(config, docs):
    pytest.importorskip("mcp")
    from citefind.mcp_server import LocalBackend, build_server

    run_complete_index([str(docs)], config=config)
    server = build_server(config, backend=LocalBackend(config), agent="claude", allow_notes=True)
    saved = _call_mcp(server, "save_memory", {"text": "Quarterly budget review is every March", "tags": "work"})
    assert saved["saved"]
    found = _call_mcp(server, "search_memory", {"query": "quarterly budget review"})
    assert found["notes"][0]["id"] == saved["id"]
    assert found["files"][0]["path"].endswith("budget.txt")
    assert get_memory_store(config).count("claude") == 1


@pytest.fixture
def live_server(config_file):
    import uvicorn

    from citefind.web.server import app

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 20
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(10)


def test_client_handles_openai_and_anthropic_tool_calls(allow_notes, live_server):
    from citefind.memory_client import MemoryClient

    memory = MemoryClient(live_server, agent="assistant")
    assert [t["function"]["name"] for t in memory.tools("openai")][0] == "search_memory"
    assert memory.system_prompt

    # What an OpenAI-compatible API (OpenAI, Groq, Ollama...) returns for a tool call.
    tool_calls = [{"id": "call_1", "type": "function",
                   "function": {"name": "save_memory", "arguments": '{"text": "Flight to Lisbon on May 2"}'}}]
    out = memory.openai_results(tool_calls)
    assert out[0]["role"] == "tool" and out[0]["tool_call_id"] == "call_1"
    assert json.loads(out[0]["content"])["saved"]

    # What the Claude Messages API returns for a tool call.
    blocks = [{"type": "text", "text": "Let me check."},
              {"type": "tool_use", "id": "tu_1", "name": "search_memory",
               "input": {"query": "when is the lisbon flight", "include_files": False}}]
    results = memory.anthropic_results(blocks)
    assert results[0]["tool_use_id"] == "tu_1"
    assert "May 2" in json.loads(results[0]["content"])["notes"][0]["text"]

    assert memory.notes()["total"] == 1
    assert MemoryClient(live_server, agent="other").search("lisbon flight", include_files=False)["notes"] == []


def test_mcp_goes_through_a_running_server(live_server):
    from citefind.mcp_server import HttpBackend

    backend = HttpBackend(live_server)
    # The server is read-only by default, so a note saved there is refused...
    assert "turned off" in backend.memory_call("desk", "save_memory", {"text": "Desk lamp needs a new bulb"})["error"]


def test_allowed_mcp_writes_notes_itself_while_server_runs(live_server, config):
    pytest.importorskip("mcp")
    from citefind.mcp_server import HttpBackend, build_server

    # ...but an app connected with --allow-notes writes its notes directly and
    # still searches them through the running server.
    server = build_server(config, backend=HttpBackend(live_server), agent="desk", allow_notes=True)
    saved = _call_mcp(server, "save_memory", {"text": "Desk lamp needs a new bulb"})
    assert saved["saved"]
    found = HttpBackend(live_server).memory_call("desk", "search_memory", {"query": "lamp bulb", "include_files": False})
    assert found["notes"][0]["id"] == saved["id"]


def test_connect_adds_entry_and_keeps_the_rest(tmp_path):
    from citefind.connect import add_mcp_server, mcp_command

    path = tmp_path / "claude_desktop_config.json"
    path.write_text(json.dumps({"mcpServers": {"other": {"command": "x"}}, "theme": "dark"}))
    assert mcp_command("claude")["args"][-2:] == ["--agent", "claude"]
    entry = mcp_command("claude", allow_notes=True)
    result = add_mcp_server(path, entry)
    data = json.loads(path.read_text())
    assert data["theme"] == "dark" and data["mcpServers"]["other"] == {"command": "x"}
    assert data["mcpServers"]["citefind"]["args"][-3:] == ["--agent", "claude", "--allow-notes"]
    assert result["backup"] and json.loads(open(result["backup"]).read())["theme"] == "dark"

    broken = tmp_path / "broken.json"
    broken.write_text("{not json")
    with pytest.raises(SystemExit):
        add_mcp_server(broken, entry)
    assert broken.read_text() == "{not json"


def test_cli_memory_and_connect(config_file, capsys, tmp_path, monkeypatch):
    from citefind.cli import main

    assert main(["memory", "save", "--agent", "cli", "--tags", "home", "Water", "the", "plants", "on", "Monday"]) == 0
    assert main(["memory", "search", "--agent", "cli", "--json", "watering plants"]) == 0
    out = capsys.readouterr().out
    notes = json.loads(out[out.index("["):])
    assert notes[0]["text"] == "Water the plants on Monday"
    assert main(["memory", "agents"]) == 0
    assert "cli" in capsys.readouterr().out
    assert main(["memory", "forget", "--agent", "cli", "--all", "--yes"]) == 0
    assert "Deleted 1 note." in capsys.readouterr().out

    assert main(["connect", "groq", "--agent", "bot"]) == 0
    assert "api.groq.com" in capsys.readouterr().out
    monkeypatch.setenv("HOME", str(tmp_path))
    assert main(["connect", "cursor", "--write"]) == 0
    assert json.loads((tmp_path / ".cursor" / "mcp.json").read_text())["mcpServers"]["citefind"]
    assert main(["connect", "cursor", "--agent", "bad name"]) == 1


@pytest.mark.parametrize("app", ["ollama", "openai", "groq", "lmstudio", "anthropic"])
def test_printed_examples_are_valid_python(config, app):
    from citefind.connect import describe

    text = describe(app, config, "bot")
    start = text.index("import ")
    end = text.index("\nTool definitions")
    compile(text[start:end], f"example-{app}", "exec")
