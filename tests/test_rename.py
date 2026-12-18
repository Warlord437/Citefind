"""Citefind used to be called local-agent. For one release the old names keep working."""

import json
import subprocess
import sys

from citefind import config as cfg
from citefind import connect


def test_new_env_names_and_old_ones(monkeypatch, tmp_path):
    monkeypatch.setenv("CITEFIND_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("LA_SEARCH_BM25_WEIGHT", "0.7")
    assert cfg.load_config()["search"]["bm25_weight"] == 0.7

    monkeypatch.setenv("CITEFIND_SEARCH_BM25_WEIGHT", "0.4")
    assert cfg.load_config()["search"]["bm25_weight"] == 0.4


def test_home_keeps_an_existing_old_folder(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    assert cfg.default_home() == tmp_path / ".citefind"

    (tmp_path / ".local-agent").mkdir()
    assert cfg.default_home() == tmp_path / ".local-agent"

    (tmp_path / ".citefind").mkdir()
    assert cfg.default_home() == tmp_path / ".citefind"


def test_home_from_env_old_and_new(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCAL_AGENT_HOME", str(tmp_path / "old"))
    assert cfg.default_home() == tmp_path / "old"
    monkeypatch.setenv("CITEFIND_HOME", str(tmp_path / "new"))
    assert cfg.default_home() == tmp_path / "new"


def test_old_command_prints_a_notice(capsys):
    from citefind.cli import legacy_main

    legacy_main([])
    assert "now called citefind" in capsys.readouterr().err


def test_connect_replaces_the_old_entry(tmp_path):
    path = tmp_path / "claude_desktop_config.json"
    path.write_text(json.dumps({"mcpServers": {"local-agent": {"command": "x"}, "other": {"command": "y"}}}))
    result = connect.add_mcp_server(path, {"command": "z"})
    servers = json.loads(path.read_text())["mcpServers"]
    assert result["removed_old"] is True
    assert set(servers) == {"citefind", "other"}


def test_old_module_path_still_runs():
    """Old MCP settings start `python -m search.cli mcp`."""
    out = subprocess.run([sys.executable, "-m", "search.cli", "--help"], capture_output=True, text=True)
    assert out.returncode == 0
    assert "citefind" in out.stdout
    assert "now called citefind" in out.stderr
