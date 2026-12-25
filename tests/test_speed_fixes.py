"""Speed and failure fixes from 2.3.2: model load failures, page-only quotes, word matching."""

import random

import pytest


def test_a_failed_model_load_stops_indexing_once(config, docs, monkeypatch):
    import citefind.indexer as ix
    import citefind.model_loader as ml

    calls = []

    def broken(*args, **kwargs):
        calls.append(1)
        ml._remember_failure(kwargs.get("model_name") or "m", "download blocked")
        return None

    monkeypatch.setattr(ix, "get_embedding_model", broken)
    with pytest.raises(ix.ModelUnavailable) as err:
        ix.run_complete_index([str(docs)], config)
    assert "download blocked" in str(err.value)
    assert "nothing was lost" in str(err.value)
    assert len(calls) == 1  # not once per file
    from citefind.storage import create_storage

    _, catalog = create_storage(config)
    assert catalog.get_file_row(str(docs / "recipes" / "pasta.txt")) is None  # retried next run


def test_model_loader_does_not_retry_a_recent_failure(monkeypatch):
    import citefind.model_loader as ml

    ml.clear_model_cache()
    ml._remember_failure("some/model", "offline")
    assert ml._recently_failed("some/model")  # get_embedding_model returns None without trying again
    assert ml.last_load_error("some/model") == "offline"
    ml.clear_model_cache()
    assert ml.last_load_error("some/model") is None


def test_cli_prints_one_clear_error(config_file, docs, monkeypatch, capsys):
    import citefind.indexer as ix
    import citefind.model_loader as ml
    from citefind.cli import main

    def broken(*args, **kwargs):
        ml._remember_failure(kwargs.get("model_name") or "m", "no network")
        return None

    monkeypatch.setattr(ix, "get_embedding_model", broken)
    assert main(["index", str(docs)]) == 1
    err = capsys.readouterr().err
    assert err.count("Could not load the embedding model") == 1


def test_quotes_are_built_only_for_the_page(config, docs, monkeypatch):
    from citefind.api import SearchAPI
    from citefind.indexer import run_complete_index

    for i in range(30):
        (docs / f"note{i}.txt").write_text(f"Budget note {i}: the marketing budget and travel budget for team {i}.")
    run_complete_index([str(docs)], config)
    api = SearchAPI(config)
    built = []
    real = api._create_search_hit
    monkeypatch.setattr(api, "_create_search_hit", lambda *a, **k: built.append(1) or real(*a, **k))
    out = api.run("budget", per_page=5, opts={"max_results_per_file": 1})
    assert out["total_hits"] > 5
    assert len(out["items"]) == 5
    assert len(built) == 5


def test_fast_word_matching_agrees_with_the_old_rule():
    from citefind.snippets import _matches_any, _term_matches, _word_keys

    rnd = random.Random(4)
    letters = "abcdeft"
    words = ["".join(rnd.choice(letters) for _ in range(rnd.randint(1, 8))) for _ in range(400)]
    for _ in range(300):
        sentence = rnd.sample(words, 12)
        term = rnd.choice(words)
        assert _matches_any(_word_keys(sentence), term) == any(_term_matches(w, term) for w in sentence)
