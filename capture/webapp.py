import subprocess, time, pathlib
from playwright.sync_api import sync_playwright
OUT = pathlib.Path("out"); (OUT / "f").mkdir(parents=True, exist_ok=True)
p = subprocess.Popen(["citefind", "serve"], stdout=open(OUT / "serve.log", "w"), stderr=subprocess.STDOUT); time.sleep(10)
n = 0
try:
    with sync_playwright() as pw:
        b = pw.chromium.launch(); g = b.new_context(viewport={"width": 1280, "height": 720}, device_scale_factor=1.5).new_page()
        g.goto("http://127.0.0.1:8000/"); g.wait_for_timeout(4000)
        def shot(name=None):
            global n
            g.screenshot(path=OUT / "f" / f"{name or 'type'}-{n:03d}.jpg", type="jpeg", quality=88); n += 1
        shot("home"); box = g.locator("input:visible").first; box.click(); q = "swap the knowledge source without retraining"
        for i in range(0, len(q), 3): box.press_sequentially(q[i:i+3], delay=5); shot()
        box.press("Enter"); g.wait_for_timeout(3000); shot("results"); g.mouse.wheel(0, 420); g.wait_for_timeout(700); shot("scrolled")
        g.screenshot(path=OUT / "f" / "full.jpg", type="jpeg", quality=85, full_page=True)
        box.fill("what happens if I pay rent late"); box.press("Enter"); g.wait_for_timeout(2500); g.screenshot(path=OUT / "f" / "rent.jpg", type="jpeg", quality=88)
        b.close()
finally: p.terminate()
