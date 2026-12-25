"""Time Citefind on generated documents with the real models, for comparing two versions.

Run it once per installed version, in the same job, on the same machine:

    python scripts/bench_speed.py --label main --out main.json
    python scripts/bench_speed.py --label pr --out pr.json
    python scripts/bench_speed.py --compare main.json pr.json

It uses only calls that 2.3.1 already has, so the same script times old and
new. Everything is written under a temporary folder; nothing of yours is read.
With --judge it also times saves with the claim check on (downloads about
1.7 GB the first time).
"""

from __future__ import annotations

import argparse
import json
import os
import random
import resource
import statistics
import sys
import tempfile
import time
from pathlib import Path

WORDS = ("river budget review season engine signal protein market report planet theory battery climate "
         "garden window history league patient contract harbor network library college vaccine ocean "
         "music farmer castle rocket desert island bridge factory doctor teacher storm forest mountain "
         "village summer winter metal copper silver golden orange purple yellow ancient modern quiet "
         "rapid gentle strong narrow broad careful honest famous local global urban rural central").split()
FACTS = [
    ("The harbor bridge opened to traffic in 1932 after eight years of work.",
     "The harbor bridge opened to traffic in 1932", "The harbor bridge opened in 1932.",
     "The harbor bridge opened in 1950."),
    ("The copper factory employed four hundred workers in the summer season.",
     "employed four hundred workers in the summer season", "The copper factory employed 400 workers in summer.",
     "The copper factory employed forty workers in summer."),
    ("Every winter the village library lends rockets to the local college.",
     "the village library lends rockets to the local college", "The village library lends rockets to the college.",
     "The village library sells rockets to the college."),
]


def make_docs(root: Path, n: int, words_per_doc: int, seed: int = 7) -> list:
    rnd = random.Random(seed)
    root.mkdir(parents=True, exist_ok=True)
    planted = []
    for i in range(n):
        sentences = []
        while sum(len(s.split()) for s in sentences) < words_per_doc:
            k = rnd.randint(8, 18)
            s = " ".join(rnd.choice(WORDS) for _ in range(k))
            sentences.append(s[0].upper() + s[1:] + ".")
        if i % max(1, n // len(FACTS) // 4) == 0:
            fact = FACTS[len(planted) % len(FACTS)]
            sentences.insert(rnd.randint(0, len(sentences)), fact[0])
            planted.append((str(root / f"doc{i:05d}.txt"), fact))
        (root / f"doc{i:05d}.txt").write_text("\n".join(" ".join(sentences[j:j + 5])
                                                        for j in range(0, len(sentences), 5)) + "\n")
    return planted


def ms(seconds: float) -> float:
    return round(seconds * 1000, 2)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default="run")
    ap.add_argument("--out")
    ap.add_argument("--docs", type=int, default=1000)
    ap.add_argument("--words", type=int, default=400)
    ap.add_argument("--queries", type=int, default=30)
    ap.add_argument("--notes", type=int, default=30)
    ap.add_argument("--judge", action="store_true", help="also time saves with the claim check on")
    ap.add_argument("--compare", nargs=2, metavar=("BASE", "NEW"))
    args = ap.parse_args()
    if args.compare:
        return compare(*args.compare)

    work = Path(tempfile.mkdtemp(prefix="citefind-speed-"))
    docs = work / "docs"
    planted = make_docs(docs, args.docs, args.words)
    import yaml

    cfg = {"index": {"paths": [str(docs)]}, "qdrant": {"mode": "embedded"},
           "paths": {"store": str(work / "store")}, "zotero": {"data_dir": str(work / "Zotero")},
           "engine": {"claim_check": "off"}}
    (work / "config.yaml").write_text(yaml.safe_dump(cfg))
    os.environ["CITEFIND_CONFIG"] = str(work / "config.yaml")
    os.environ["CITEFIND_HOME"] = str(work / "home")

    import citefind
    from citefind.config import get_config

    out = {"label": args.label, "version": getattr(citefind, "__version__", "?"), "docs": args.docs,
           "words_per_doc": args.words, "python": sys.version.split()[0]}
    try:
        from citefind import model_loader

        out["backend"] = model_loader.active_backend() if hasattr(model_loader, "active_backend") else "torch"
    except Exception:
        out["backend"] = "?"
    config = get_config()

    from citefind.indexer import run_complete_index

    t = time.perf_counter()
    run_complete_index([str(docs)], config)
    out["index_s"] = round(time.perf_counter() - t, 2)
    t = time.perf_counter()
    run_complete_index([str(docs)], config)
    out["reindex_unchanged_s"] = round(time.perf_counter() - t, 2)
    changed = docs / "doc00001.txt"
    changed.write_text(changed.read_text() + "A new closing line about the harbor season.\n")
    time.sleep(1.1)  # mtime has one-second steps
    t = time.perf_counter()
    run_complete_index([str(docs)], config)
    out["reindex_one_changed_s"] = round(time.perf_counter() - t, 2)

    from citefind.api import SearchAPI, reset_api

    reset_api()
    t = time.perf_counter()
    api = SearchAPI(config)
    out["search_open_s"] = round(time.perf_counter() - t, 3)
    rnd = random.Random(3)
    queries = [" ".join(rnd.sample(WORDS, 3)) for _ in range(args.queries)]
    t = time.perf_counter()
    api.run("harbor bridge opened", per_page=10)
    out["search_first_ms"] = ms(time.perf_counter() - t)
    times = []
    for q in queries:
        t = time.perf_counter()
        api.run(q, per_page=10)
        times.append(time.perf_counter() - t)
    times.sort()
    out["search_p50_ms"] = ms(statistics.median(times))
    out["search_p95_ms"] = ms(times[int(0.95 * (len(times) - 1))])

    out.update(time_engine(config, planted, args.notes, judge=False))
    if args.judge:
        config["engine"]["claim_check"] = "contradiction"
        out.update(time_engine(config, planted, args.notes, judge=True))
    out["peak_rss_mb"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)
    text = json.dumps(out, indent=2)
    print(text)
    if args.out:
        Path(args.out).write_text(text)
    return 0


def time_engine(config, planted, n, judge):
    from citefind.engine.library import engine_from_config, Library

    tag = "judge_" if judge else ""
    res = {}
    t = time.perf_counter()
    lib = Library(engine=engine_from_config(config))
    res[tag + "engine_open_s"] = round(time.perf_counter() - t, 3)
    notes = [planted[i % len(planted)] for i in range(n)]
    if judge:  # load the model before timing notes
        t = time.perf_counter()
        lib.save(notes[0][1][2], quote=notes[0][1][1], source=notes[0][0])
        res["judge_first_save_s"] = round(time.perf_counter() - t, 2)
    for kind, idx in (("save_true", 2), ("save_false", 3)):
        times, certified = [], 0
        for path, fact in notes:
            t = time.perf_counter()
            f = lib.save(fact[idx], quote=fact[1], source=path)
            times.append(time.perf_counter() - t)
            certified += f.state == "certified"
        res[f"{tag}{kind}_ms"] = ms(statistics.mean(times))
        res[f"{tag}{kind}_certified"] = f"{certified}/{len(notes)}"
    times = []
    for path, fact in notes:
        t = time.perf_counter()
        lib.engine.check(fact[1], path, claim=fact[2])
        times.append(time.perf_counter() - t)
    res[tag + "check_ms"] = ms(statistics.mean(times))
    # No quote: 2.4 picks the sentence (claim check on); 2.3.1 just keeps a draft.
    times, certified = [], 0
    for path, fact in notes:
        t = time.perf_counter()
        try:
            f = lib.save(fact[2], source=path)
            certified += f.state == "certified"
        except Exception:
            pass
        times.append(time.perf_counter() - t)
    res[f"{tag}save_no_quote_ms"] = ms(statistics.mean(times))
    res[f"{tag}save_no_quote_certified"] = f"{certified}/{len(notes)}"
    lib.close()
    return res


def compare(base_path: str, new_path: str) -> int:
    base, new = json.loads(Path(base_path).read_text()), json.loads(Path(new_path).read_text())
    print(f"| Measure | {base['label']} ({base['version']}, {base.get('backend')}) | "
          f"{new['label']} ({new['version']}, {new.get('backend')}) | Change |")
    print("|---|---|---|---|")
    for key in base:
        if key in ("label", "version", "backend", "python", "docs", "words_per_doc") or key not in new:
            continue
        a, b = base[key], new[key]
        change = ""
        if isinstance(a, (int, float)) and isinstance(b, (int, float)) and a:
            change = f"{(b - a) / a * 100:+.0f}%"
        print(f"| {key} | {a} | {b} | {change} |")
    print(f"\n{base['docs']} generated documents of about {base['words_per_doc']} words, Python {base['python']}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
