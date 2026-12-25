"""The claim checker remembers scores, so the same claim and passage are never run twice."""

import pytest

from citefind.engine.claimcheck import ClaimJudge


class FakeTorch:
    class _NoGrad:
        def __enter__(self):
            return None

        def __exit__(self, *a):
            return False

    def no_grad(self):
        return self._NoGrad()


class FakeProbs(list):
    def softmax(self, dim):
        return self


def make_judge():
    j = ClaimJudge("stand-in")
    seen = []

    def load():
        j._torch = FakeTorch()
        j._tok = lambda premises, claims, **kw: {"n": list(zip(premises, claims))}
        j._entail, j._contra = 0, 1

        class Model:
            def __call__(self, n):
                seen.extend(n)
                return type("Out", (), {"logits": FakeProbs([[0.9, 0.1] for _ in n])})()

        j._model = Model()

    j._load = load
    return j, seen


def test_repeat_pairs_are_not_run_again():
    j, seen = make_judge()
    assert j.scores([("p1", "c1"), ("p2", "c2")]) == [(0.9, 0.1), (0.9, 0.1)]
    assert j.scores([("p1", "c1"), ("p3", "c3")]) == [(0.9, 0.1), (0.9, 0.1)]
    assert seen == [("p1", "c1"), ("p2", "c2"), ("p3", "c3")] and j.model_calls == 3


def test_the_cache_is_capped():
    j, _ = make_judge()
    j.CACHE_SIZE = 2
    j.scores([("a", "1"), ("b", "2"), ("c", "3")])
    assert len(j._cache) == 2


def test_sixteen_bit_checkpoint_runs_in_32_bit(monkeypatch):
    torch = pytest.importorskip("torch")  # the claim check's own extra
    transformers = pytest.importorskip("transformers")

    from citefind.engine.claimcheck import ClaimJudge

    class Tiny(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.lin = torch.nn.Linear(2, 3)
            self.config = type("C", (), {"id2label": {0: "entailment", 1: "neutral", 2: "contradiction"}})()

    monkeypatch.setattr(transformers.AutoTokenizer, "from_pretrained", staticmethod(lambda name: object()))
    monkeypatch.setattr(transformers.AutoModelForSequenceClassification, "from_pretrained",
                        staticmethod(lambda name: Tiny().half()))
    judge = ClaimJudge("tiny")
    judge._load()
    assert next(judge._model.parameters()).dtype == torch.float32
