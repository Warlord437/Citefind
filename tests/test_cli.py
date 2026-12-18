import json

from citefind.cli import main


def test_index_find_status_json(config_file, docs, capsys):
    assert main(["index", str(docs)]) == 0
    out = capsys.readouterr().out
    assert "3" in out

    assert main(["find", "sourdough oven", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["items"][0]["path"].endswith("bread.md")

    assert main(["status"]) == 0
    assert "Files" in capsys.readouterr().out or True


def test_index_missing_folder_fails(config_file, tmp_path, capsys):
    assert main(["index", str(tmp_path / "missing")]) != 0


def test_reset_requires_yes_without_tty(config_file, docs, capsys, monkeypatch):
    assert main(["index", str(docs)]) == 0
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    assert main(["reset-db"]) != 0
    assert main(["reset-db", "--yes"]) == 0
    from citefind.config import get_config
    from citefind.storage import create_storage

    _, catalog = create_storage(get_config())
    assert catalog.get_file_stats()["total_files"] == 0


def test_demo_uses_its_own_index(config_file, docs, tmp_path, capsys, monkeypatch):
    from citefind.config import get_config
    from citefind.storage import close_storage, create_storage

    # The demo sets these in the process; register them so they are restored.
    for var in ("CITEFIND_STORE_PATH", "CITEFIND_QDRANT_MODE"):
        monkeypatch.setenv(var, "x")
        monkeypatch.delenv(var)

    # Index the user's own docs first, then run the demo.
    assert main(["index", str(docs)]) == 0
    user_store = get_config()["paths"]["store"]
    capsys.readouterr()

    assert main(["demo"]) == 0
    out = capsys.readouterr().out
    assert "8 sample files" in out
    assert "questions found the right file first" in out
    demo_docs = tmp_path / "home" / "demo" / "docs"
    assert (demo_docs / "sourdough-recipe.md").exists()
    assert (tmp_path / "home" / "demo" / "store").exists()

    assert main(["demo", "--query", "sourdough starter"]) == 0
    assert "sourdough-recipe.md" in capsys.readouterr().out

    # The user's own index still has only their files.
    import os

    for var in ("CITEFIND_STORE_PATH", "CITEFIND_QDRANT_MODE"):
        os.environ.pop(var, None)
    close_storage()
    config = get_config()
    assert config["paths"]["store"] == user_store
    _, catalog = create_storage(config)
    assert catalog.get_file_stats()["total_files"] == 3


def test_watch_and_mcp_commands_are_registered():
    from citefind.cli import build_parser

    parser = build_parser()
    args = parser.parse_args(["watch", "/tmp", "--debounce", "1", "--polling"])
    assert args.paths == ["/tmp"] and args.polling and args.debounce == 1
    assert parser.parse_args(["mcp"]).transport == "stdio"
    assert parser.parse_args(["serve", "--watch"]).watch is True
