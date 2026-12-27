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
sh("find_lease", 'citefind find "what happens if I pay rent late"')
sh("find_json", 'citefind find "what happens if I pay rent late" --json')
(H / ".citefind").mkdir(exist_ok=True)
sh("connect_list", "citefind connect --list"); sh("connect_claude_code", "citefind connect claude-code")
sh("connect_claude_desktop", "citefind connect claude-desktop"); sh("connect_cursor", "citefind connect cursor --allow-facts")

for f in ["search_papers", "check_draft", "check_lease", "two_agents", "code_facts"]:
    sh("ex_" + f, f"python examples/{f}.py")
sh("readme_try", "citefind find 'swap the knowledge source without retraining' --per-page 1")
sh("status", "citefind status")

cfgdir = H / ".citefind"; S["cfg_files"] = [str(p) for p in cfgdir.rglob("*") if p.is_file()][:40]
(H / ".citefind").mkdir(exist_ok=True); (H / ".citefind" / "config.yaml").write_text("engine:\n  claim_check: contradiction\n")
async def mcp_run():
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    async with stdio_client(StdioServerParameters(command="citefind", args=["mcp", "--allow-facts", "--agent", "researcher"], env=dict(os.environ))) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize(); tools = await s.list_tools(); calls = []
            async def call(n, a):
                t = time.time(); x = await s.call_tool(n, a); calls.append(dict(tool=n, args=a, result=[c.text for c in x.content if hasattr(c, "text")], s=round(time.time() - t, 2)))
            await call("cite_sources", {"question": "swap the knowledge source without retraining"})
            await call("check_claims", {"claims": [{"claim": "The Transformer reached 29.4 BLEU on the WMT 2014 English-to-German task.", "source": "attention-is-all-you-need.pdf"}, {"claim": "The base model was trained for 100,000 steps or 12 hours.", "source": "attention-is-all-you-need.pdf"}]})
            await call("save_fact", {"text": "The base Transformer was trained for 100,000 steps or 12 hours.", "source": "attention-is-all-you-need.pdf"})
            await call("search_facts", {"text": "Transformer"}); await call("end_task", {})
            return dict(tools=[[t.name, (t.description or "").split("\n")[0]] for t in tools.tools], calls=calls)
@step("mcp")
def _(): return asyncio.run(mcp_run())
dump()
