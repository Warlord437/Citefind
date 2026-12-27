// Copy buttons and tabs, on every page.
document.addEventListener("click", async e => {
  const copy = e.target.closest(".cmd button");
  if (copy) {
    try { await navigator.clipboard.writeText(copy.previousElementSibling.textContent.trim()); copy.textContent = "Copied"; }
    catch { getSelection().selectAllChildren(copy.previousElementSibling); copy.textContent = "Selected"; }
    setTimeout(() => copy.textContent = "Copy", 1600);
  }
  const tab = e.target.closest("[data-tab]");
  if (tab) {
    for (const b of tab.parentElement.children) b.setAttribute("aria-pressed", b === tab);
    for (const p of document.querySelectorAll(`[data-group="${tab.parentElement.dataset.for}"]`)) p.hidden = p.id !== tab.dataset.tab;
  }
});

// The hero. Pick a note, Citefind opens the file, stamps the note and sends it on or drops it.
const scene = document.querySelector(".scene");
if (scene) {
  const stage = scene.parentElement, still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const lens = scene.querySelector(".lens"), pink = scene.querySelector(".pink"), paper = scene.querySelector(".paper");
  const bucket = scene.querySelector(".bucket"), say = stage.querySelector(".say"), draw = lens.src.replace(/lens\.svg.*/, "");
  let run = 0;
  const wait = ms => new Promise(r => setTimeout(r, still ? 0 : ms));
  const box = el => { const a = el.getBoundingClientRect(), s = stage.getBoundingClientRect(); return { x: a.left - s.left, y: a.top - s.top, w: a.width, h: a.height }; };
  async function play(note) {
    const me = ++run, on = () => me === run, kind = note.dataset.seal;
    stage.querySelector(".flywrap")?.remove(); scene.classList.remove("reading");
    for (const l of paper.querySelectorAll(".lit")) l.classList.toggle("on", l.dataset.for.includes(note.dataset.key));
    for (const b of scene.querySelectorAll(".sticky")) b.setAttribute("aria-pressed", b === note);
    lens.src = draw + "lens.svg"; pink.src = draw + "pink.svg"; say.textContent = "Citefind opens the file.";
    const from = box(note), at = box(lens), fly = document.createElement("div"), copy = note.cloneNode(true);
    copy.removeAttribute("aria-pressed"); copy.tabIndex = -1; copy.style.transform = "none"; copy.style.background = getComputedStyle(note).backgroundColor;
    fly.className = "flywrap"; fly.setAttribute("aria-hidden", "true"); fly.style.cssText = `left:${from.x}px;top:${from.y}px;width:${from.w}px`; fly.append(copy); stage.append(fly);
    let pos = { x: 0, y: 0, r: 0, k: 1 };
    const move = (x, y, r, k, ms, hop) => { const a = pos, t = p => `translate(${p.x}px,${p.y}px) rotate(${p.r}deg) scale(${p.k})`; pos = { x, y, r, k };
      return fly.animate([{ transform: t(a) }, { transform: t({ x: (a.x + x) / 2, y: (a.y + y) / 2 - hop, r: (a.r + r) / 2, k: (a.k + k) / 2 }) }, { transform: t(pos) }], { duration: still ? 1 : ms, easing: "ease-in-out", fill: "forwards" }).finished; };
    await move(at.x + at.w * .56 - from.x - Math.max(0, from.w - at.w * 1.1) / 2, at.y + at.h * .7 - from.y, 2, Math.min(.92, at.w * 1.1 / from.w), 750, 60); if (!on()) return;
    scene.classList.add("reading"); await wait(1250); if (!on()) return;
    lens.src = draw + "lens-stamp.svg"; await wait(140); if (!on()) return;
    const seal = new Image(); seal.src = draw + `seal-${kind}.svg`; seal.alt = ""; seal.className = "seal"; fly.append(seal);
    if (!still) { seal.animate([{ transform: "scale(3) rotate(-30deg)", opacity: 0 }, { transform: "scale(1) rotate(-10deg)", opacity: 1 }], { duration: 150, fill: "forwards" }); scene.animate([0, 7, -6, 4, -2, 0].map(d => ({ transform: `translate(${d}px,${d / 2}px)` })), 280); }
    say.innerHTML = note.dataset.say; await wait(750); if (!on()) return; lens.src = draw + "lens.svg";
    if (kind === "ok") { const p = box(pink); await move(p.x + p.w / 2 - from.w / 2 - 14 - from.x, p.y - from.h * .55 - from.y, -5, Math.min(.85, p.w * 1.1 / from.w), 750, 90); if (on()) pink.src = draw + "pink-happy.svg"; }
    else { pink.src = draw + "pink-wait.svg"; const b = box(bucket); await move(b.x + b.w / 2 - from.w / 2 - from.x, b.y - from.h * .35 - from.y, 24, Math.min(.42, b.w / from.w), 750, 130); if (on() && !still) bucket.animate([{ transform: "rotate(-6deg)" }, { transform: "rotate(5deg)" }, { transform: "none" }], 260); }
  }
  scene.addEventListener("click", e => { const n = e.target.closest(".sticky"); if (n) play(n); });
  addEventListener("resize", () => { run++; stage.querySelector(".flywrap")?.remove(); });
  const firstNote = scene.querySelector(".sticky");
  const seen = new IntersectionObserver(en => { if (en[0].isIntersecting) { seen.disconnect(); setTimeout(() => run || play(firstNote), 700); } }, { threshold: .6 });
  seen.observe(scene.querySelector(".lens"));
}
