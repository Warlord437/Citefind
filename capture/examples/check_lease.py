import citefind

cf = citefind.open(claim_check=True)

for claim in ["Rent is 1,850 a month and due on the first.",
              "The late fee is 50.",
              "I can leave early with 30 days written notice.",
              "Large dogs are allowed."]:
    r = cf.check(claim, source="apartment-lease.md")
    print(r.verdict, "|", claim, "|", r.evidence[0]["quote"] if r.evidence else r.reason)
