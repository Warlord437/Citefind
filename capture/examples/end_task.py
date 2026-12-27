import citefind
cf = citefind.open(claim_check=True)
src = "My Sentimental Friend"
claims = ["My Sentimental Friend is a song written by Geoff Stephens and John Carter in Paris.",
          "My Sentimental Friend is a song written by Geoff Stephens and John Carter and performed by the Herman's Hermits on television.",
          "The base Transformer was trained for 100,000 steps or 12 hours."]
with cf.task("t", agent="probe") as t:
    for c in claims:
        f = t.save(c, source="attention-is-all-you-need.pdf" if "Transformer" in c else src)
        print("on save:", f.state, f.verdict, "|", f.reason, "|", c)
print(t.result)
for f in cf.certified.filter(agent="probe"): print("after end_task certified:", f.text)
