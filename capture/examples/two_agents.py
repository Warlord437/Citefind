import citefind

cf = citefind.open(claim_check=True)

# Agent 1 reads the files and saves what it learned.
with cf.task("song-question", agent="researcher") as task:
    for claim in ["My Sentimental Friend was performed by The Hollies.",
                  "My Sentimental Friend was written by Geoff Stephens and John Carter."]:
        fact = task.save(claim, source="My Sentimental Friend")
        print("saved:", fact.verdict, "|", claim)

# Agent 2 starts later and reads only what is proven.
for fact in cf.certified.filter(agent="researcher"):
    print("agent 2 reads:", fact.text)
    print("   backed by:", fact.quote)
