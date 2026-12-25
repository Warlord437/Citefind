"""Score claim-check models on public HotpotQA sentences: wrong claims stopped, true claims kept, speed.

    python scripts/eval_claim_check.py --variant large --n 1500 --out large.json
    python scripts/eval_claim_check.py --variant large-8bit --n 1500 --out large-8bit.json
    python scripts/eval_claim_check.py --compare large.json large-8bit.json

Variants: large (Citefind's checker as 2.3.1 runs it with newer transformers,
16-bit weights; the model every benchmark result used), large-8bit (the same model with 8-bit weights on the CPU), large-32bit
(the same model forced to 32-bit weights), large-short
(the same model reading only the quoted sentence), and base (the smaller
DeBERTa-v3-base NLI model). Every variant scores the same claims, so
--compare reports paired differences with 95% intervals.

Each case is one supporting sentence from HotpotQA's dev set (public, CC BY-SA)
and its paragraph. True claims are the sentence itself and the sentence with
any bracketed aside removed. Wrong claims change one detail: a number (a year
moved by a few years, other numbers changed) or a name swapped for a name from
another paragraph of the same question. Each claim is judged the two ways
Citefind uses the model:

* own quote: the model's own quote was found, so only a contradiction stops it
* picked: Citefind picked the sentence, so the paragraph must also support it

The paragraph read is the sentence with one sentence on each side, as in
Citefind itself. Needs pip install "citefind[claim-check]".
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import statistics
import sys
import time
import urllib.request
from pathlib import Path

URL = "http://curtis.ml.cmu.edu/datasets/hotpot/hotpot_dev_distractor_v1.json"
YEAR = re.compile(r"\b(1[5-9]\d\d|20[0-2]\d)\b")
NUMBER = re.compile(r"(?<![\w.,])(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)(?![\w.,]*\d)")
NAME = re.compile(r"\b([A-Z][a-z]+(?:\s+(?:of|de|the|van|von|la)?\s*[A-Z][a-z]+)+)\b")


def load(path: str):
    p = Path(path)
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        try:
            print(f"Downloading {URL}", file=sys.stderr)
            urllib.request.urlretrieve(URL, p)
        except Exception as e:  # the official site is often unreachable: use the Hugging Face copy
            print(f"{e}; using the Hugging Face copy", file=sys.stderr)
            from datasets import load_dataset

            ds = load_dataset("hotpotqa/hotpot_qa", "distractor", split="validation")
            rows = [{"_id": x["id"], "question": x["question"], "answer": x["answer"], "type": x["type"],
                     "context": [[t, s] for t, s in zip(x["context"]["title"], x["context"]["sentences"])],
                     "supporting_facts": [[t, i] for t, i in zip(x["supporting_facts"]["title"],
                                                                x["supporting_facts"]["sent_id"])]}
                    for x in ds]
            p.write_text(json.dumps(rows))
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def change_number(s: str, rnd: random.Random):
    m = YEAR.search(s)
    if m:
        y = int(m.group(1))
        return s[:m.start()] + str(y + rnd.choice([-4, -3, -2, 2, 3, 4])) + s[m.end():]
    m = NUMBER.search(s)
    if m:
        raw = m.group(1).replace(",", "")
        v = float(raw)
        new = v * rnd.choice([2, 3]) + 1 if v < 1000 else v * rnd.choice([0.5, 2])
        txt = f"{int(new):,}" if "," in m.group(1) else (str(int(new)) if raw.isdigit() else f"{new:.1f}")
        return s[:m.start()] + txt + s[m.end():]
    return None


def swap_name(s: str, paragraph: str, others: list, rnd: random.Random):
    names = [m for m in NAME.finditer(s)]
    pool = [n for o in others for n in NAME.findall(o) if n not in paragraph]
    if not names or not pool:
        return None
    m = rnd.choice(names)
    return s[:m.start()] + rnd.choice(pool) + s[m.end():]


def cases(data, n: int, seed: int = 11):
    rnd = random.Random(seed)
    rnd.shuffle(data)
    out = []
    for item in data:
        ctx = {t: s for t, s in item["context"]}
        for title, idx in item["supporting_facts"]:
            sents = ctx.get(title) or []
            if idx >= len(sents):
                continue
            s = sents[idx].strip()
            if len(s.split()) < 8:
                continue
            paragraph = " ".join(x.strip() for x in sents)
            others = [" ".join(v) for t, v in ctx.items() if t != title]
            wrong = change_number(s, rnd) if rnd.random() < 0.5 else None
            kind = "number"
            if wrong is None:
                wrong, kind = swap_name(s, paragraph, others, rnd), "name"
            if wrong is None:
                wrong, kind = change_number(s, rnd), "number"
            if wrong is None or wrong == s:
                continue
            start = paragraph.find(s)
            if start < 0:
                continue
            out.append({"title": title, "paragraph": paragraph, "start": start, "end": start + len(s),
                        "true": [s] + ([re.sub(r"\s*\([^)]*\)", "", s)] if "(" in s else []),
                        "wrong": wrong, "kind": kind})
            break
        if len(out) >= n:
            break
    return out


def model_size_mb(model: str) -> float:
    try:
        from huggingface_hub import HfApi

        info = HfApi().model_info(model, files_metadata=True)
        files = [s for s in info.siblings if s.size]
        weights = [s for s in files if s.rfilename.endswith(".safetensors")] or \
            [s for s in files if s.rfilename.endswith(".bin")]
        extra = [s for s in files if s.rfilename.endswith((".json", ".model", ".txt")) and "/" not in s.rfilename]
        return round(sum(s.size for s in weights + extra) / 1e6, 1)
    except Exception as e:  # no network or an older huggingface_hub
        print(f"Could not read the size of {model}: {e}", file=sys.stderr)
        return float("nan")


LARGE = "MoritzLaurer/DeBERTa-v3-large-mnli-fever-anli-ling-wanli"
BASE = "MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli"
VARIANTS = {
    "large": {"model": LARGE, "sixteen_bit": True},
    "large-8bit": {"model": LARGE, "eight_bit": True},
    "large-32bit": {"model": LARGE, "thirty_two_bit": True},
    "large-short": {"model": LARGE, "sentence_only": True},
    "base": {"model": BASE},
}


def _weights(judge) -> str:
    """The number type of the model's weights, such as torch.float16."""
    if spec_eight_bit(judge):
        return "qint8"
    p = next(iter(judge._model.parameters()), None) if judge._model is not None else None
    return str(p.dtype) if p is not None else ""


def spec_eight_bit(judge) -> bool:
    return getattr(judge, "_eight_bit", False)


def _thirty_two_bit(judge):
    """Load the judge's model with 32-bit weights, which most CPUs run fastest."""
    judge._load()
    judge._model = judge._model.float()


def _eight_bit(judge):
    """Load the judge's model, then run its linear layers in 8-bit on the CPU."""
    import torch

    judge._load()
    engines = torch.backends.quantized.supported_engines
    if "qnnpack" in engines and "fbgemm" not in engines:
        torch.backends.quantized.engine = "qnnpack"
    # The checkpoint can load in 16-bit; 8-bit layers need 32-bit inputs
    judge._model = torch.quantization.quantize_dynamic(judge._model.float(), {torch.nn.Linear}, dtype=torch.qint8)
    judge._eight_bit = True


def evaluate(variant: str, items, threshold: float = 0.5, support: float = 0.5):
    from citefind.engine.claimcheck import ClaimJudge, paragraph_around

    spec = VARIANTS[variant]
    model = spec["model"]
    judge = ClaimJudge(model, threshold)
    t = time.perf_counter()
    if spec.get("eight_bit"):
        _eight_bit(judge)
    elif spec.get("thirty_two_bit"):
        _thirty_two_bit(judge)
    elif spec.get("sixteen_bit"):  # how 2.3.1 ran it with newer transformers
        judge._load()
        judge._model = judge._model.half()
    judge.scores([("warm up", "warm up")])
    load_s = time.perf_counter() - t
    pairs, labels = [], []
    for c in items:
        prem = c["paragraph"][c["start"]:c["end"]] if spec.get("sentence_only") else \
            paragraph_around(c["paragraph"], c["start"], c["end"])
        for claim in c["true"]:
            pairs.append((prem, claim)); labels.append(("true", c["kind"]))
        pairs.append((prem, c["wrong"])); labels.append(("wrong", c["kind"]))
    # one save checks one pair: time that, then score the rest in batches
    single = []
    for p in pairs[:20]:
        judge._cache.clear()
        t = time.perf_counter()
        judge.scores([p])
        single.append(time.perf_counter() - t)
    # Citefind reads up to PREMISE_CHARS around a quote; long paragraphs fill it
    from citefind.engine.claimcheck import PREMISE_CHARS

    long_single = []
    if not spec.get("sentence_only"):
        filler = " ".join(c["paragraph"] for c in items[:40])
        for i, (_, claim) in enumerate(pairs[:20]):
            prem = (items[i]["paragraph"] + " " + filler)[:PREMISE_CHARS]
            judge._cache.clear()
            t = time.perf_counter()
            judge.scores([(prem, claim)])
            long_single.append(time.perf_counter() - t)
    judge._cache.clear()
    t = time.perf_counter()
    scores = []
    for i in range(0, len(pairs), 16):
        scores += judge.scores(pairs[i:i + 16])
    batch_s = (time.perf_counter() - t) / len(pairs)
    res = {"variant": variant, "model": model,
           "weights": _weights(judge),
           "load_s": round(load_s, 1), "seconds_per_save": round(statistics.median(single), 3),
           "seconds_per_save_long_paragraph": round(statistics.median(long_single), 3) if long_single else "",
           "seconds_per_claim_in_batches_of_16": round(batch_s, 3), "size_mb": model_size_mb(model)}
    res["decisions"] = {}
    for mode in ("own_quote", "picked"):
        ok = lambda e, c: c < threshold and (mode == "own_quote" or e >= support)
        # 1 = the right call (a true claim kept, a wrong claim stopped), per claim, in a fixed order
        res["decisions"][mode] = [int(ok(e, c) == (lab == "true")) for (e, c), (lab, _) in zip(scores, labels)]
        res["labels"] = [lab for lab, _ in labels]
        tr = [ok(e, c) for (e, c), (lab, _) in zip(scores, labels) if lab == "true"]
        wr = [not ok(e, c) for (e, c), (lab, _) in zip(scores, labels) if lab == "wrong"]
        res[f"{mode}_true_kept"] = f"{sum(tr)}/{len(tr)}"
        res[f"{mode}_true_kept_pct"] = round(100 * sum(tr) / len(tr), 1)
        res[f"{mode}_wrong_stopped"] = f"{sum(wr)}/{len(wr)}"
        res[f"{mode}_wrong_stopped_pct"] = round(100 * sum(wr) / len(wr), 1)
        for kind in ("number", "name"):
            k = [not ok(e, c) for (e, c), (lab, kd) in zip(scores, labels) if lab == "wrong" and kd == kind]
            if k:
                res[f"{mode}_wrong_stopped_{kind}"] = f"{sum(k)}/{len(k)}"
    return res


def compare(paths) -> int:
    """Paired differences against the first file, with 95% bootstrap intervals over claims."""
    runs = [json.loads(Path(p).read_text()) for p in paths]
    base = runs[0]
    rnd = random.Random(5)
    keys = ["weights", "seconds_per_save", "seconds_per_save_long_paragraph", "seconds_per_claim_in_batches_of_16", "size_mb", "load_s",
            "own_quote_true_kept", "own_quote_wrong_stopped", "picked_true_kept", "picked_wrong_stopped",
            "own_quote_wrong_stopped_number", "own_quote_wrong_stopped_name"]
    print("| Measure | " + " | ".join(r["variant"] for r in runs) + " |")
    print("|---|" + "---|" * len(runs))
    for k in keys:
        print(f"| {k} | " + " | ".join(str(r.get(k, "")) for r in runs) + " |")
    print()
    labels = base["labels"]
    for r in runs[1:]:
        if r["labels"] != labels:
            print(f"{r['variant']}: scored other claims, can't pair"); continue
        for mode in ("own_quote", "picked"):
            for lab, name in (("wrong", "wrong claims stopped"), ("true", "true claims kept")):
                idx = [i for i, x in enumerate(labels) if x == lab]
                d = [r["decisions"][mode][i] - base["decisions"][mode][i] for i in idx]
                mean = 100 * sum(d) / len(d)
                boots = sorted(100 * sum(rnd.choice(d) for _ in d) / len(d) for _ in range(1000))
                print(f"{r['variant']} vs {base['variant']}, {mode}, {name}: {mean:+.1f} points "
                      f"(95% interval {boots[25]:+.1f} to {boots[974]:+.1f}, {len(d)} claims)")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--variant", choices=sorted(VARIANTS))
    ap.add_argument("--n", type=int, default=1500)
    ap.add_argument("--timing-only", action="store_true", help="time saves on 60 sentences, skip accuracy")
    ap.add_argument("--data", default=os.path.expanduser("~/.cache/citefind-eval/hotpot_dev_distractor_v1.json"))
    ap.add_argument("--out")
    ap.add_argument("--compare", nargs="+", metavar="RESULT")
    args = ap.parse_args()
    if args.compare:
        return compare(args.compare)
    items = cases(load(args.data), 60 if args.timing_only else args.n)
    print(f"{len(items)} sentences, {sum(len(c['true']) for c in items)} true claims, {len(items)} wrong claims",
          file=sys.stderr)
    res = evaluate(args.variant, items)
    print(json.dumps({k: v for k, v in res.items() if k not in ("decisions", "labels")}, indent=2))
    if args.out:
        Path(args.out).write_text(json.dumps(res))
    return 0


if __name__ == "__main__":
    sys.exit(main())
