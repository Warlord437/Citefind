import citefind

draft = """The Transformer reached 29.4 BLEU on the WMT 2014 English-to-German task.
Language models use information best when it sits at the start or the end of the input context.
The Transformer was the most downloaded model of 2018."""

cf = citefind.open(claim_check=True)
report = cf.check_answer(draft)

for s in report.sentences:
    print(s.verdict, "|", s.claim)
    for proof in s.evidence:
        print("   ", proof["quote"], "|", proof["location"])
