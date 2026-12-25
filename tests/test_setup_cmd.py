"""citefind setup: which parts it offers, what it installs, and that it never asks where nobody can answer."""

import sys

import pytest

import citefind.setup_cmd as sc


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("CITEFIND_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("CITEFIND_CONFIG", raising=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sc, "installed", lambda part: False)
    return tmp_path


def test_never_prompts_in_ci_or_a_pipe(monkeypatch):
    monkeypatch.setenv("CI", "true")
    assert not sc.can_prompt()
    asked = []
    out = []
    assert sc.run(ask=lambda *_: asked.append(1) or "", say=out.append) == 0
    assert asked == [] and "--with" in out[0]


def test_first_run_offer_skips_mcp(monkeypatch):
    monkeypatch.setattr(sc, "can_prompt", lambda: True)
    monkeypatch.setattr("builtins.input", lambda *_: pytest.fail("mcp must never be asked"))
    sc.first_run_offer("mcp")


def test_choose_takes_the_ticked_parts_and_toggles(monkeypatch):
    answers = iter(["2", ""])
    chosen = sc.choose(sc.PARTS, ask=lambda *_: next(answers), say=lambda *_: None)
    assert chosen == ["claim-check", "gpu"]
    assert sc.choose(sc.PARTS, ask=lambda *_: "n", say=lambda *_: None) == []


def test_claim_check_on_linux_uses_the_cpu_torch(monkeypatch):
    monkeypatch.setattr(sc.platform, "system", lambda: "Linux")
    monkeypatch.setattr(sc, "requirements", lambda extra: {"claim-check": ["transformers>=4.40", "torch>=2.1"],
                                                            "gpu": ["torch>=2.1"]}[extra])
    real = sc.importlib.util.find_spec
    monkeypatch.setattr(sc.importlib.util, "find_spec", lambda n: None if n == "torch" else real(n))
    cmds = sc.install_commands(["claim-check"])
    assert cmds[0][-3:] == ["torch", "--index-url", sc.CPU_TORCH_INDEX]
    assert cmds[1] == [sys.executable, "-m", "pip", "install", "transformers>=4.40"]
    assert all("--index-url" not in c for c in sc.install_commands(["claim-check", "gpu"]))


def test_with_installs_without_asking_and_turns_the_claim_check_on(home, monkeypatch):
    calls = []
    monkeypatch.setattr(sc.subprocess, "call", lambda cmd: calls.append(cmd) or 0)
    monkeypatch.setattr(sc, "install_commands", lambda names: [["py", "-m", "pip", "install", *names]])
    assert sc.run(with_parts=["claim-check"], say=lambda *_: None) == 0
    assert calls == [["py", "-m", "pip", "install", "claim-check"]]
    cfg = home / "home" / "config.yaml"
    assert "claim_check: on" in cfg.read_text()
    assert sc.marker_path().exists()


def test_an_existing_config_is_added_to_not_rewritten(home, monkeypatch):
    cfg = home / "config.yaml"
    cfg.write_text("# my settings\nindex:\n  paths: [~/papers]\n")
    sc.enable_claim_check(lambda *_: None)
    text = cfg.read_text()
    assert text.startswith("# my settings\nindex:\n  paths: [~/papers]\n") and text.endswith("engine:\n  claim_check: on\n")
    said = []
    cfg.write_text("engine:\n  min_quote_words: 5\n")
    sc.enable_claim_check(said.append)
    assert cfg.read_text() == "engine:\n  min_quote_words: 5\n" and "claim_check: on" in said[0]


def test_without_pip_it_prints_the_command(monkeypatch):
    monkeypatch.setattr(sc, "pip_available", lambda: False)
    out = []
    assert sc.run(with_parts=["gpu"], say=out.append) == 0
    assert 'citefind[gpu]' in out[0]


def test_unknown_part():
    out = []
    assert sc.run(with_parts=["rust"], say=out.append) == 2
