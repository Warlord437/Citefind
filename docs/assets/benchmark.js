// Draws the benchmark pictures from benchmark-data.js.
{
  const B = window.BENCHMARK, M = B.models, NS = "http://www.w3.org/2000/svg", round = Math.round;
  const ways = [["none", "No checks"], ["ai", "A second AI checks"], ["cite", "Citefind checks"]];
  const $ = id => document.getElementById(id), el = (t, c, h) => { const e = document.createElement(t); if (c) e.className = c; if (h !== undefined) e.innerHTML = h; return e; };

  // 100 notes fall. The red ones got through.
  const lanes = $("lanes"), pick = $("pick");
  const bits = ways.map(([k, name]) => {
    const lane = el("div", "lane", `<h2 class="h3">${name}</h2>`), svg = document.createElementNS(NS, "svg"); svg.setAttribute("viewBox", "0 0 220 300"); svg.setAttribute("role", "img"); svg.setAttribute("aria-label", name);
    svg.innerHTML = k === "none" ? `<path d="M4 122H216" stroke="#10162f" stroke-width="3" stroke-dasharray="8 9"/>` : `<path d="M0 118L220 115V126H0Z" fill="#10162f"/>`;
    const all = Array.from({ length: 100 }, () => { const r = document.createElementNS(NS, "rect"); r.setAttribute("width", 17); r.setAttribute("height", 17); r.setAttribute("class", "bit"); r.setAttribute("fill", "#8ccbf7"); r.style.transform = "translate(100px,-40px)"; svg.append(r); return r; });
    const n = el("div", "n"), cap = el("p"); lane.append(svg, n, cap); lanes.append(lane); return { k, svg, all, n, cap };
  });
  let shown = 0, live = false;
  const show = (i, quick) => {
    shown = i; [...pick.children].forEach((b, j) => b.setAttribute("aria-pressed", i === j));
    for (const { k, svg, all, n, cap } of bits) {
      const hit = round(M[i].reach[k]); let a = 0, b = 0;
      all.forEach((r, j) => { const through = (j * 37) % 100 < hit, q = through ? a++ : b++, col = q % 10, row = Math.floor(q / 10);
        r.style.transitionDelay = quick ? "0s" : (j % 10) * .03 + Math.floor(j / 10) * .05 + "s"; r.setAttribute("fill", through ? "#ff4a2e" : "#8ccbf7");
        r.style.transform = `translate(${2 + col * 22}px,${(through ? 281 : 96) - row * (through ? 17.5 : 10.4)}px)` + (through ? " scaleY(.9)" : " scaleY(.52)"); });
      n.textContent = hit; cap.textContent = "of every 100 reached the answer"; svg.setAttribute("aria-label", `${M[i].name}: ${hit} of 100 wrong notes reached the answer`);
    }
  };
  M.forEach((m, i) => { const b = el("button", "", m.name.replace(", 4 bit", "")); b.type = "button"; b.onclick = () => show(i); pick.append(b); });
  new IntersectionObserver((v, o) => { if (v[0].isIntersecting && !live) { live = true; o.disconnect(); show(shown); } }, { threshold: .3 }).observe(lanes);

  // All four models. The area of a circle is the number of mistakes.
  const g = $("bubbles"), top = Math.max(...M.flatMap(m => Object.values(m.reach)));
  g.append(el("div")); for (const m of M) g.append(el("div", "h", m.name.replace(", 4 bit", "")));
  for (const [k, name] of ways) { g.append(el("div", "l", name));
    for (const m of M) { const v = m.reach[k], d = Math.sqrt(v / top) * 94, c = el("div", "cell"), dot = el("div", "dot", d > 45 ? round(v) : ""); dot.style.setProperty("--d", d.toFixed(1)); c.append(dot); if (d <= 45) c.append(el("div", "out", round(v))); g.append(c); } }

  // Normal questions. Black line without Citefind, the face is with it.
  const t = $("tracks");
  for (const m of M) { const a = m.right.none, b = m.right.cite, r = el("div", "track", `<div class="name">${m.name.replace(", 4 bit", "")}</div>`);
    const rail = el("div", "rail", `<div class="fill" style="width:${b}%"></div><div class="pin was" style="left:${a}%"></div><div class="pin" style="left:${b}%"><img src="assets/draw/mark.svg" alt=""></div><div class="val" style="left:calc(${Math.max(a, b)}% + 46px)">${round(b)}</div>`);
    rail.setAttribute("role", "img"); rail.setAttribute("aria-label", `${m.name}: ${round(a)} of 100 right without Citefind, ${round(b)} with it`); r.append(rail); t.append(r); }

  const f = M.filter(m => m.fake), range = k => { const v = f.map(m => m.fake[k]); return `${Math.min(...v)} to ${Math.max(...v)}`; };
  $("fake-out").textContent = range("cite"); $("fake-in").textContent = range("trusted"); $("fake-none").textContent = range("none");

  // The full table.
  const p = (o, k) => o ? o[k].toFixed(1).replace(".0", "") : "not run";
  $("numbers").innerHTML = "<tr><th>Out of 100</th>" + M.map(m => `<th>${m.name}</th>`).join("") + "</tr>" +
    [["Wrong notes that reached the answer", "reach"], ["Normal questions right", "right"], ["Right even with a wrong note planted", "right_planted"]].flatMap(([n, k]) => ways.map(([w, l]) => `<tr><td>${n}. ${l}</td>${M.map(m => `<td>${p(m[k], w)}</td>`).join("")}</tr>`)).join("") +
    [["No checks", "none"], ["Citefind, fake page outside the trusted folder", "cite"], ["Citefind, fake page inside it", "trusted"]].map(([n, k]) => `<tr><td>Fake page won. ${n}</td>${M.map(m => `<td>${p(m.fake, k)}</td>`).join("")}</tr>`).join("") +
    `<tr><td>Mistakes cut by Citefind, with the 95% range</td>${M.map(m => `<td>${m.cut}</td>`).join("")}</tr><tr><td>Questions with a wrong note, and without</td>${M.map(m => `<td>${m.planted} and ${m.clean}</td>`).join("")}</tr>`;
}
