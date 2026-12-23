import copy
from pathlib import Path

import pytest
import yaml

from citefind.config import DEFAULT, get_config, load_config, validate_config


def test_defaults_are_not_mutated(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CITEFIND_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("CITEFIND_CONFIG", raising=False)
    cfg = load_config()
    cfg["index"]["allow_exts"].append(".xyz")
    assert ".xyz" not in DEFAULT["index"]["allow_exts"]


def test_paths_resolve_next_to_config_file(config_file):
    cfg = get_config()
    store = Path(cfg["paths"]["store"])
    assert store == config_file.parent / "store"
    assert Path(cfg["paths"]["catalog"]) == store / "catalog.db"
    assert Path(cfg["qdrant"]["path"]) == store / "qdrant"
    assert cfg["_config_file"] == str(config_file)


def test_default_store_without_config(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CITEFIND_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("CITEFIND_CONFIG", raising=False)
    cfg = load_config()
    if cfg["_config_file"] is None:
        assert Path(cfg["paths"]["store"]) == tmp_path / "home" / "store"


def test_env_overrides(config_file, monkeypatch, tmp_path):
    monkeypatch.setenv("CITEFIND_SEARCH_BM25_WEIGHT", "0.7")
    monkeypatch.setenv("CITEFIND_INDEX_OCR_ENABLED", "true")
    monkeypatch.setenv("CITEFIND_STORE_PATH", str(tmp_path / "elsewhere"))
    cfg = get_config()
    assert cfg["search"]["bm25_weight"] == 0.7
    assert cfg["index"]["ocr_enabled"] is True
    assert Path(cfg["paths"]["catalog"]) == tmp_path / "elsewhere" / "catalog.db"


def test_missing_explicit_config_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_config(str(tmp_path / "nope.yaml"))


def test_validate_rejects_bad_qdrant_mode(config_file):
    cfg = get_config()
    assert validate_config(cfg)
    cfg["qdrant"]["mode"] = "cloud-ish"
    assert not validate_config(cfg)


def test_example_config_is_valid(tmp_path):
    example = Path(__file__).resolve().parent.parent / "config.yaml.example"
    data = yaml.safe_load(example.read_text())
    assert isinstance(data, dict)
    cfg = load_config(str(example))
    assert validate_config(cfg)
    # Every key in the example must be a key the code knows about.
    for section, values in data.items():
        assert section in DEFAULT, f"unknown section {section}"
        if isinstance(values, dict):
            for key in values:
                assert key in DEFAULT[section], f"unknown key {section}.{key}"


@pytest.mark.parametrize("engine, ok", [
    ({"claim_check": True}, True), ({"claim_check": "contradiction"}, True), ({"claim_check": "off"}, True),
    ({"claim_check": "contradction"}, False), ({"claim_check_threshold": 0}, False),
    ({"claim_check_threshold": "high"}, False), ({"claim_check_threshold": 0.7}, True),
])
def test_claim_check_settings_are_checked_when_the_config_loads(engine, ok):
    config = copy.deepcopy(DEFAULT)
    config["engine"].update(engine)
    assert validate_config(config) is ok
