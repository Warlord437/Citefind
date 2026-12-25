"""Agent memory with checked saves: certified facts are shared, guesses stay on the task.

    python examples/agent_memory.py ~/Papers/sleep-study.pdf

Each save names the claim and its source (a path, a file name or a title).
Citefind finds the proof; the claim is certified only when the source backs it.
"""

import sys

import citefind

source = sys.argv[1] if len(sys.argv) > 1 else "README.md"

with citefind.open(claim_check=True) as cf:
    with cf.task("read-one-source", agent="example") as t:
        fact = t.save("The study followed participants for two weeks.", source=source)
        print(fact.verdict, "-", fact.reason or "", fact.evidence[:1])
        t.note("Check whether the sample size is in the appendix")  # a draft only this task sees
    print("After the task:", t.result)
    print("Certified so far:", cf.certified.count())
