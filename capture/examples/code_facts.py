from pathlib import Path
import citefind

repo = Path("~/shop-api").expanduser()
cf = citefind.open(code_roots=[repo])

cf.save("The client retries a failed call three times.",
        source=str(repo / "client.py"), quote="MAX_RETRIES = 3", agent="reviewer")
print("before:", [(f.text, f.location) for f in cf.certified.filter(agent="reviewer")])

# Someone changes the code.
code = repo / "client.py"
code.write_text(code.read_text().replace("MAX_RETRIES = 3", "MAX_RETRIES = 5"))

print("after: ", [(f.text, f.location) for f in cf.certified.filter(agent="reviewer")])
print("stale: ", [(f.text, f.reason) for f in cf.facts.filter(state="stale")])
