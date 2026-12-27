import subprocess, time, pathlib, shutil
from playwright.sync_api import sync_playwright
OUT = pathlib.Path("out"); OUT.mkdir(exist_ok=True)
p = subprocess.Popen(["citefind", "serve"], stdout=open(OUT / "serve.log", "w"), stderr=subprocess.STDOUT)
time.sleep(12)
try:
    with sync_playwright() as pw:
        b = pw.chromium.launch(); c = b.new_context(viewport={"width": 1280, "height": 720}, device_scale_factor=2)
        g = c.new_page(); g.goto("http://127.0.0.1:8000/"); g.wait_for_timeout(4000); g.screenshot(path=OUT / "web-home.png")
        (OUT / "web.html").write_text(g.content())
        box = g.locator("input:visible").first
        for i, q in enumerate(["long prompts make the model miss facts in the middle", "what happens if I pay rent late"]):
            box.click(); box.fill(""); box.press_sequentially(q, delay=20); box.press("Enter"); g.wait_for_timeout(3500)
            g.screenshot(path=OUT / f"web-search-{i}.png")
        c.close(); b.close()
finally: p.terminate()
