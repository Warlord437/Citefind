import asyncio, json, os, pathlib, subprocess, time, urllib.request, dataclasses
H = pathlib.Path.home(); R = pathlib.Path.cwd(); OUT = R / "out"; OUT.mkdir(exist_ok=True)
S = {}
def dump(): (OUT / "capture.json").write_text(json.dumps(S, indent=1, default=str))
def sh(name, cmd):
    t = time.time(); p = subprocess.run(cmd, shell=True, capture_output=True, text=True, errors="replace")
    S[name] = dict(cmd=cmd, out=p.stdout, err=p.stderr[-3000:], code=p.returncode, s=round(time.time() - t, 2)); dump()
    print("==", cmd, p.returncode, S[name]["s"]); print(p.stdout[-2500:]); print(p.stderr[-800:])
def step(name):
    def deco(f):
        t = time.time()
        try: S[name] = dict(result=f())
        except Exception as e:
            import traceback; S[name] = dict(error=traceback.format_exc())
        S[name]["s"] = round(time.time() - t, 2); dump()
        print("==", name); print(json.dumps(S[name], indent=1, default=str)[:4000])
    return deco

P = H / "Papers"; P.mkdir(exist_ok=True)
for name, url in {"attention-is-all-you-need.pdf": "https://arxiv.org/pdf/1706.03762",
                  "lost-in-the-middle.pdf": "https://arxiv.org/pdf/2307.03172",
                  "retrieval-augmented-generation.pdf": "https://arxiv.org/pdf/2005.11401"}.items():
    urllib.request.urlretrieve(url, P / name)
N = H / "Wiki"; N.mkdir(exist_ok=True)
(N / "My Sentimental Friend.txt").write_text('"My Sentimental Friend" is a song written by Geoff Stephens and John Carter and performed by the Herman\'s Hermits. It reached #2 in the United Kingdom and Ireland, #3 in Australia, and #6 in New Zealand in 1969.\n')
D = H / "Home"; D.mkdir(exist_ok=True)
import citefind
(D / "apartment-lease.md").write_text((pathlib.Path(citefind.__file__).parent / "demo_docs/apartment-lease.md").read_text())
C = H / "shop-api"; C.mkdir(exist_ok=True)
(C / "client.py").write_text('import time\n\nMAX_RETRIES = 3\nTIMEOUT_SECONDS = 10\n\n\ndef backoff(attempt):\n    """Wait longer after each failed try."""\n    return min(2 ** attempt, 30)\n')

sh("version", "citefind --version")
sh("setup_list", "citefind setup --list")
sh("demo_papers", "citefind demo --papers")
sh("index", "citefind index ~/Papers ~/Wiki ~/Home")
for i, q in enumerate(["long prompts make the model miss facts in the middle", "how many attention heads run side by side",
                       "how long did training take and on what hardware", "why drop recurrent networks", "swap the knowledge source without retraining"]):
    sh(f"find_{i}", f'citefind find "{q}"')
sh("find_lease", 'citefind find "what happens if I pay rent late"')
sh("find_json", 'citefind find "what happens if I pay rent late" --json')
sh("connect_list", "citefind connect --list"); sh("connect_claude_code", "citefind connect claude-code")
sh("connect_claude_desktop", "citefind connect claude-desktop"); sh("connect_cursor", "citefind connect cursor --allow-facts")

d = lambda x: dataclasses.asdict(x) if dataclasses.is_dataclass(x) else (x.to_dict() if hasattr(x, "to_dict") else str(x))
cf = citefind.open(claim_check=True)

@step("search_py")
def _(): return [[h.citation, h.quote, h.page, h.score] for h in cf.search("long prompts make the model miss facts in the middle", k=3)]

@step("checks")
def _():
    src = "My Sentimental Friend"; q = '"My Sentimental Friend" is a song written by Geoff Stephens and John Carter and performed by the Herman\'s Hermits.'
    out = {}
    for k, (c, qq) in {
        "true": ("My Sentimental Friend was performed by Herman's Hermits.", None),
        "swapped": ("My Sentimental Friend was performed by The Hollies.", q),
        "swapped_noquote": ("My Sentimental Friend was performed by The Hollies.", None),
        "invented": ("My Sentimental Friend reached number one in the United States in 1970.", "It reached #1 in the United States in 1970."),
        "invented2": ("My Sentimental Friend won a Grammy Award.", "The song won a Grammy Award in 1970."),
        "chart_true": ("My Sentimental Friend reached number 2 in the United Kingdom.", None),
        "nofile": ("My Sentimental Friend was performed by Herman's Hermits.", "x"),
    }.items():
        t = time.time(); r = cf.check(c, source=src if k != "nofile" else "Greatest Hits 1969", quote=qq)
        out[k] = d(r) | {"quote_given": qq, "ms": round(1000 * (time.time() - t))}
    return out

@step("answer_check")
def _():
    draft = ("The Transformer reached 29.4 BLEU on the WMT 2014 English-to-German task. "
             "The base model uses 8 parallel attention heads. "
             "The big model was trained for 3.5 days on eight P100 GPUs. "
             "Language models use information best when it sits at the start or the end of the input context. "
             "The Transformer was the most downloaded model of 2018.")
    r = cf.check_answer(draft); r2 = cf.check_answer(draft, sources=["attention-is-all-you-need.pdf", "lost-in-the-middle.pdf"])
    return dict(draft=draft, ok=r.ok, sentences=[d(c) for c in r.sentences], with_sources=[d(c) for c in r2.sentences])

@step("lease_check")
def _():
    out = []
    for c in ["Rent is 1,850 a month and due on the first.", "The late fee is 50.", "A late fee of 75 applies after the fifth.", "I can leave early with 30 days written notice.", "Large dogs are allowed."]:
        out.append(d(cf.check(c, source="apartment-lease.md")))
    return out

@step("two_agents")
def _():
    q = '"My Sentimental Friend" is a song written by Geoff Stephens and John Carter and performed by the Herman\'s Hermits.'
    with cf.task("song-question", agent="researcher") as t:
        a = t.save("My Sentimental Friend was performed by The Hollies.", source="My Sentimental Friend", quote=q)
        b = t.save("My Sentimental Friend was written by Geoff Stephens and John Carter.", source="My Sentimental Friend", quote=q)
        n = t.note("Maybe look for the B side")
        saved = [d(a), d(b), d(n)]
    seen = [d(f) for f in cf.certified]
    return dict(saved=saved, end=t.result, next_agent_sees=seen)

cf.close()
cf = citefind.open(claim_check=True, code_roots=[str(C)])
@step("code_stale")
def _():
    f = cf.save("The client retries a failed call three times.", source=str(C / "client.py"), quote="MAX_RETRIES = 3", agent="reviewer")
    g = cf.save("The client waits at most 30 seconds between tries.", source=str(C / "client.py"), quote="return min(2 ** attempt, 30)", agent="reviewer")
    before = [d(x) for x in cf.certified.filter(agent="reviewer")]
    time.sleep(1.2); (C / "client.py").write_text((C / "client.py").read_text().replace("import time\n", "import time\nimport random\n").replace("MAX_RETRIES = 3", "MAX_RETRIES = 5"))
    after = [d(x) for x in cf.certified.filter(agent="reviewer")]
    return dict(saved=[d(f), d(g)], before=before, after=after, first_now=d(cf.library.get(f.id)), history=cf.library.history(f.id))
cf.close()

cfgdir = H / ".citefind"; S["cfg_files"] = [str(p) for p in cfgdir.rglob("*") if p.is_file()][:40]
(R / "config.yaml").write_text("engine:\n  claim_check: contradiction\n")
async def mcp_run():
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    async with stdio_client(StdioServerParameters(command="citefind", args=["--config", str(R / "config.yaml"), "mcp", "--allow-facts", "--agent", "researcher"], env=dict(os.environ))) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize(); tools = await s.list_tools(); calls = []
            async def call(n, a):
                t = time.time(); x = await s.call_tool(n, a); calls.append(dict(tool=n, args=a, result=[c.text for c in x.content if hasattr(c, "text")], s=round(time.time() - t, 2)))
            await call("cite_sources", {"question": "Where in a long prompt do models miss facts?"})
            await call("check_claims", {"claims": [{"claim": "The Transformer reached 29.4 BLEU on the WMT 2014 English-to-German task.", "source": "attention-is-all-you-need.pdf"}, {"claim": "The base model was trained for 100,000 steps or 12 hours.", "source": "attention-is-all-you-need.pdf"}]})
            await call("save_fact", {"text": "The base Transformer was trained for 100,000 steps or 12 hours.", "source": "attention-is-all-you-need.pdf"})
            await call("search_facts", {"text": "Transformer"}); await call("end_task", {})
            return dict(tools=[[t.name, (t.description or "").split("\n")[0]] for t in tools.tools], calls=calls)
@step("mcp")
def _(): return asyncio.run(mcp_run())
dump()
