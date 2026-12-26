"""Two agents, one clean hand-off: the reader sees only what the files back.

    python examples/two_agents.py ~/Papers/sleep-study.pdf
"""

import sys

import citefind

source = sys.argv[1] if len(sys.argv) > 1 else "README.md"

with citefind.open(claim_check=True) as cf:
    with cf.task("research-1", agent="writer") as writer:     # agent 1 takes notes
        writer.save("The study followed participants for two weeks.", source=source)
        writer.save("The study followed participants for two years.", source=source)
        writer.note("Maybe the sample was small")              # a guess: never handed on

    notes = cf.handoff("research-1")                           # agent 2 reads one clean list
    prompt = "Answer only from these notes.\n" + notes["text"]
    print(prompt)
    print(len(notes["proven"]), "proven,", len(notes["corrected"]), "corrected,",
          len(notes["left_out"]), "left out")
