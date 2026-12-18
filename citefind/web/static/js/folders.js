/**
 * Folder map: a zoomable treemap of everything that is indexed, a list of the
 * files in the current folder, and a live feed of changes while folders are
 * watched. Plain SVG, no libraries, works offline.
 */

const FOLDER_COLORS = {
  pdf: '#f87171', docx: '#60a5fa', doc: '#60a5fa', md: '#22d3c7',
  txt: '#a3e635', html: '#fbbf24', htm: '#fbbf24', rtf: '#c084fc',
  png: '#fb7185', jpg: '#fb7185', jpeg: '#fb7185', csv: '#34d399',
  json: '#38bdf8', py: '#facc15',
};
const FOLDER_FALLBACK = '#64748b';

const folderState = {
  path: null,        // folder being shown (null = top of everything indexed)
  top: null,         // top folder of everything indexed, for the breadcrumb
  version: null,     // watcher version the map was drawn for
  pollTimer: null,
  loading: false,
};

function folderApi(path) {
  return `${typeof API_BASE !== 'undefined' ? API_BASE : ''}${path}`;
}

function fmtBytes(n) {
  if (!n) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let i = 0;
  while (n >= 1024 && i < units.length - 1) { n /= 1024; i += 1; }
  return `${n.toFixed(n >= 10 || i === 0 ? 0 : 1)} ${units[i]}`;
}

function fmtAgo(ts) {
  const s = Math.max(0, Math.round(Date.now() / 1000 - ts));
  if (s < 60) return `${s}s ago`;
  if (s < 3600) return `${Math.round(s / 60)}m ago`;
  if (s < 86400) return `${Math.round(s / 3600)}h ago`;
  return `${Math.round(s / 86400)}d ago`;
}

function topType(node) {
  const types = node.types || {};
  let best = null;
  Object.keys(types).forEach((t) => { if (!best || types[t] > types[best]) best = t; });
  return best;
}

function colorFor(node) {
  return FOLDER_COLORS[topType(node)] || FOLDER_FALLBACK;
}

/* Squarified treemap (Bruls, Huizing, van Wijk). Returns [{item, x, y, w, h}]. */
function squarify(items, x, y, w, h) {
  const total = items.reduce((s, it) => s + it.value, 0);
  if (!total || w <= 0 || h <= 0) return [];
  const scale = (w * h) / total;
  const nodes = items.map((it) => ({ item: it, area: it.value * scale }));
  const out = [];
  let row = [];
  let rect = { x, y, w, h };

  const worst = (r, side) => {
    const s = r.reduce((a, n) => a + n.area, 0);
    let max = 0;
    let min = Infinity;
    r.forEach((n) => { max = Math.max(max, n.area); min = Math.min(min, n.area); });
    return Math.max((side * side * max) / (s * s), (s * s) / (side * side * min));
  };

  const layoutRow = (r) => {
    const s = r.reduce((a, n) => a + n.area, 0);
    if (rect.w >= rect.h) {
      const colW = s / rect.h;
      let cy = rect.y;
      r.forEach((n) => { const nh = n.area / colW; out.push({ item: n.item, x: rect.x, y: cy, w: colW, h: nh }); cy += nh; });
      rect = { x: rect.x + colW, y: rect.y, w: rect.w - colW, h: rect.h };
    } else {
      const rowH = s / rect.w;
      let cx = rect.x;
      r.forEach((n) => { const nw = n.area / rowH; out.push({ item: n.item, x: cx, y: rect.y, w: nw, h: rowH }); cx += nw; });
      rect = { x: rect.x, y: rect.y + rowH, w: rect.w, h: rect.h - rowH };
    }
  };

  nodes.forEach((n) => {
    const side = Math.min(rect.w, rect.h);
    if (!row.length || worst(row.concat([n]), side) <= worst(row, side)) {
      row.push(n);
    } else {
      layoutRow(row);
      row = [n];
    }
  });
  if (row.length) layoutRow(row);
  return out;
}

function renderBreadcrumb(el, tree) {
  // Path from the top of everything indexed down to the folder shown.
  const top = folderState.top || tree.path || '';
  const sep = top.includes('\\') && !top.includes('/') ? '\\' : '/';
  const topName = top.split(/[\\/]/).filter(Boolean).pop() || top || 'All indexed';
  const crumbs = [{ name: topName, path: '' }];
  const here = tree.path || '';
  if (here.length > top.length && here.startsWith(top)) {
    let acc = top;
    here.slice(top.length).split(/[\\/]/).filter(Boolean).forEach((seg) => {
      acc = `${acc.replace(/[\\/]$/, '')}${sep}${seg}`;
      crumbs.push({ name: seg, path: acc });
    });
  }
  el.innerHTML = crumbs.map((c, i) => (i === crumbs.length - 1
    ? `<span class="crumb current" title="${escapeHtml(i ? c.path : top)}">${escapeHtml(c.name)}</span>`
    : `<button type="button" class="crumb" data-path="${escapeHtml(c.path)}" title="${escapeHtml(i ? c.path : top)}">${escapeHtml(c.name)}</button>`
  )).join('<span class="crumb-sep">›</span>');
  el.querySelectorAll('button.crumb').forEach((b) => {
    b.addEventListener('click', () => openFolder(b.dataset.path || null));
  });
}

function renderTreemap(svgWrap, tree) {
  const w = Math.max(240, svgWrap.clientWidth || 600);
  const h = Math.max(220, svgWrap.clientHeight || 320);
  const children = (tree.children || []).filter((c) => c.files > 0);
  const items = children.map((c) => ({ node: c, value: c.files }));
  if (tree.own_files) {
    items.push({ node: { name: '(files here)', path: tree.path, files: tree.own_files, types: tree.types, here: true }, value: tree.own_files });
  }
  if (tree.other && tree.other.files) {
    items.push({ node: { name: `${tree.other.folders} more folders`, files: tree.other.files, size: tree.other.size, types: {}, other: true }, value: tree.other.files });
  }
  if (!items.length) {
    svgWrap.innerHTML = '<div class="viz-empty">No indexed files here yet.</div>';
    return;
  }
  items.sort((a, b) => b.value - a.value);
  const cells = squarify(items, 0, 0, w, h);
  const pad = 2;
  const svg = [`<svg class="treemap" viewBox="0 0 ${w} ${h}" width="${w}" height="${h}" role="img" aria-label="Folder map">`];
  const all = [];
  const drawCell = (c, depth) => {
    const n = c.item.node;
    const i = all.length;
    all.push(n);
    const cw = Math.max(0, c.w - pad);
    const ch = Math.max(0, c.h - pad);
    const clickable = !n.here && !n.other && !!n.path;
    const tip = `${n.path || n.name}\n${n.files} files${n.size ? ` · ${fmtBytes(n.size)}` : ''}`;
    svg.push(`<g class="tm-cell${clickable ? ' clickable' : ''} tm-depth-${depth}" data-i="${i}">`);
    svg.push(`<rect x="${c.x + 1}" y="${c.y + 1}" width="${cw}" height="${ch}" rx="${depth ? 3 : 4}" fill="${colorFor(n)}" fill-opacity="${n.here || n.other ? 0.3 : (depth ? 0.75 : 0.45)}"><title>${escapeHtml(tip)}</title></rect>`);
    const label = cw > 54 && ch > (depth ? 22 : 30);
    if (label) {
      const maxChars = Math.floor(cw / 7.2);
      const shown = n.name.length > maxChars ? `${n.name.slice(0, Math.max(1, maxChars - 1))}…` : n.name;
      svg.push(`<text x="${c.x + 7}" y="${c.y + 16}" class="tm-name">${escapeHtml(shown)}</text>`);
      if (!depth && ch > 44) svg.push(`<text x="${c.x + 7}" y="${c.y + 31}" class="tm-meta">${n.files} files${n.size ? ` · ${fmtBytes(n.size)}` : ''}</text>`);
    }
    svg.push('</g>');
    // Show the next level of folders inside big blocks.
    const kids = depth === 0 && !n.here ? (n.children || []).filter((k) => k.files > 0) : [];
    const innerTop = 38;
    if (depth === 0 && !n.other && cw > 90 && ch > innerTop + 40) {
      let inner;
      if (kids.length) {
        inner = kids.map((k) => ({ node: k, value: k.files }));
        if (n.own_files) inner.push({ node: { name: 'files here', path: n.path, files: n.own_files, types: n.types, here: true }, value: n.own_files });
      } else {
        // A folder with only files in it: show its mix of file types.
        inner = Object.entries(n.types || {}).map(([t, count]) => ({
          node: { name: `${t} · ${count}`, path: n.here ? null : n.path, files: count, types: { [t]: count } },
          value: count,
        }));
      }
      squarify(inner, c.x + 5, c.y + innerTop, cw - 8, ch - innerTop - 4).forEach((k) => drawCell(k, 1));
    }
  };
  cells.forEach((c) => drawCell(c, 0));
  svg.push('</svg>');
  svgWrap.innerHTML = svg.join('');
  svgWrap.querySelectorAll('.tm-cell.clickable').forEach((g) => {
    g.addEventListener('click', (ev) => {
      ev.stopPropagation();
      const n = all[Number(g.dataset.i)];
      if (n.path) openFolder(n.path);
    });
  });
}

async function renderFileList(el, tree) {
  if (!tree.path) { el.innerHTML = ''; return; }
  try {
    const res = await fetch(folderApi(`/api/folder-files?path=${encodeURIComponent(tree.path)}&limit=200`));
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || 'Failed to load files');
    const files = data.files || [];
    if (!files.length) {
      el.innerHTML = '<p class="panel-empty">No files directly in this folder. Click a block to open a subfolder.</p>';
      return;
    }
    el.innerHTML = `<ul class="folder-files">${files.map((f) => `
      <li title="${escapeHtml(f.path)}">
        <span class="ff-dot" style="background:${FOLDER_COLORS[f.type] || FOLDER_FALLBACK}"></span>
        <span class="ff-name">${escapeHtml(f.name)}</span>
        <span class="ff-meta">${fmtBytes(f.size)}</span>
      </li>`).join('')}</ul>`;
  } catch (err) {
    el.innerHTML = `<p class="panel-empty viz-error">${escapeHtml(err.message)}</p>`;
  }
}

function renderLegend(el, tree) {
  const types = Object.entries(tree.types || {}).slice(0, 6);
  el.innerHTML = types.map(([t, n]) =>
    `<span><span class="legend-dot" style="background:${FOLDER_COLORS[t] || FOLDER_FALLBACK}"></span>${escapeHtml(t || 'other')} ${n}</span>`
  ).join('');
}

async function loadFolders() {
  const view = document.getElementById('foldersView');
  if (!view || folderState.loading) return;
  folderState.loading = true;
  const mapEl = document.getElementById('folderMap');
  const crumbEl = document.getElementById('folderCrumbs');
  const filesEl = document.getElementById('folderFiles');
  const legendEl = document.getElementById('folderLegend');
  try {
    const q = folderState.path ? `&path=${encodeURIComponent(folderState.path)}` : '';
    const res = await fetch(folderApi(`/api/folders?depth=2${q}`));
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || 'Failed to load folders');
    const tree = data.tree;
    folderState.version = data.watch_version;
    if (!folderState.path) folderState.top = tree.path;
    if (!tree.files) {
      crumbEl.innerHTML = '';
      legendEl.innerHTML = '';
      filesEl.innerHTML = '';
      mapEl.innerHTML = '<div class="viz-empty">Index a folder to see its map here.</div>';
      return;
    }
    renderBreadcrumb(crumbEl, tree);
    renderLegend(legendEl, tree);
    renderTreemap(mapEl, tree);
    renderFileList(filesEl, tree);
  } catch (err) {
    mapEl.innerHTML = `<div class="viz-empty viz-error">${escapeHtml(err.message)}</div>`;
  } finally {
    folderState.loading = false;
  }
}

function openFolder(path) {
  folderState.path = path || null;
  loadFolders();
}

async function refreshWatch() {
  const statusEl = document.getElementById('watchStatus');
  const feedEl = document.getElementById('watchFeed');
  const btn = document.getElementById('watchToggle');
  if (!statusEl) return;
  try {
    const res = await fetch(folderApi('/api/watch'));
    const w = await res.json();
    btn.dataset.running = w.running ? '1' : '0';
    btn.textContent = w.running ? 'Stop live updates' : 'Start live updates';
    const prog = w.progress ? ` · ${w.progress.read || 0} read, ${w.progress.indexed || 0} indexed` : '';
    statusEl.innerHTML = w.running
      ? `<span class="live-dot"></span> Live: ${escapeHtml(w.state || 'watching')}${prog} · ${(w.roots || []).length} folder${(w.roots || []).length === 1 ? '' : 's'}`
      : 'Live updates are off. New and changed files are picked up when you index again.';
    const changes = w.recent_changes || [];
    feedEl.innerHTML = changes.length
      ? `<ul class="watch-feed">${changes.slice(0, 30).map((c) => {
          const name = c.detail || (c.path || '').split(/[\\/]/).pop() || c.path;
          return `<li title="${escapeHtml(c.path)}"><span class="wf-action wf-${escapeHtml((c.action || '').split(' ')[0])}">${escapeHtml(c.action)}</span> <span class="wf-name">${escapeHtml(name)}</span> <span class="wf-time">${fmtAgo(c.time)}</span></li>`;
        }).join('')}</ul>`
      : (w.running ? '<p class="panel-empty">Watching. Add, change or delete a file to see it here.</p>' : '');
    if (w.running && folderState.version !== null && w.version !== folderState.version) {
      loadFolders();
      if (typeof fetchStatus === 'function') fetchStatus();
    }
  } catch (err) {
    statusEl.textContent = `Could not read live status: ${err.message}`;
  }
}

async function toggleWatch() {
  const btn = document.getElementById('watchToggle');
  const running = btn.dataset.running === '1';
  btn.disabled = true;
  try {
    const res = await fetch(folderApi(running ? '/api/watch/stop' : '/api/watch/start'), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: '{}',
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || 'Failed');
  } catch (err) {
    document.getElementById('watchStatus').textContent = err.message;
  } finally {
    btn.disabled = false;
    refreshWatch();
  }
}

const progressState = { timer: null, wasIndexing: false, doneUntil: 0, statusAt: 0 };

function shortPath(path, folder) {
  if (!path) return '';
  let rel = path;
  if (folder && path.startsWith(folder)) rel = path.slice(folder.length).replace(/^[\\/]/, '');
  return rel.length > 80 ? `...${rel.slice(-77)}` : rel;
}

function fmtDuration(seconds) {
  const s = Math.max(0, Math.round(seconds));
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  return m < 60 ? `${m}m ${s % 60}s` : `${Math.floor(m / 60)}h ${m % 60}m`;
}

const TASK_LABELS = {
  'first scan': 'Indexing your files',
  rescan: 'Checking for changes',
  'new folder': 'Indexing a new folder',
  'new file': 'Indexing a file',
  update: 'Updating changed files',
};

// Folders indexed in an earlier session: searchable, but not read again
// until you add them, which updates them and keeps them up to date.
function renderEarlier(w) {
  const el = document.getElementById('indexEarlier');
  if (!el) return;
  const earlier = (w && w.earlier) || [];
  const roots = (w && w.roots) || [];
  let html = '';
  if (w && w.running && !roots.length && !w.progress) {
    html += '<p class="index-empty">Nothing is being indexed. Type a file or folder path above to start.</p>';
  }
  if (earlier.length) {
    html += `<p class="index-earlier-title">Indexed before and still searchable. Add one to update it and watch it:</p>
      <div class="index-chips">${earlier.map((f) => `<button type="button" class="index-chip" data-path="${escapeHtml(f.path)}" title="${escapeHtml(f.path)}">${escapeHtml(f.path.split(/[\\/]/).pop() || f.path)} <span class="chip-count">${f.files} file${f.files === 1 ? '' : 's'}</span></button>`).join('')}</div>`;
  }
  el.innerHTML = html;
  el.hidden = !html;
  el.querySelectorAll('.index-chip').forEach((b) => b.addEventListener('click', () => {
    const input = document.getElementById('indexPath');
    input.value = b.dataset.path;
    document.getElementById('indexBtn').click();
  }));
}

function renderProgress(w) {
  const el = document.getElementById('indexProgress');
  if (!el) return;
  const p = w && w.progress;
  if (p) {
    const folder = p.folder || '';
    const label = TASK_LABELS[p.task] || 'Indexing';
    el.hidden = false;
    el.classList.remove('ip-done');
    document.getElementById('ipTitle').textContent = `${label}: ${folder.split(/[\\/]/).pop() || folder}`;
    document.getElementById('ipTitle').title = folder;
    document.getElementById('ipCounts').textContent =
      `${p.read || 0} read · ${p.searchable || 0} searchable · ${fmtDuration(Date.now() / 1000 - p.started)}`;
    const track = el.querySelector('.ip-track');
    const bar = el.querySelector('.ip-bar');
    const emb = p.embedding;
    if (emb && emb.of) {
      // Most of the time goes here: turning each passage into a search vector.
      track.classList.add('ip-known');
      bar.style.width = `${Math.max(2, Math.round((100 * emb.done) / emb.of))}%`;
      document.getElementById('ipCurrent').textContent =
        `Making search vectors for ${shortPath(p.current, folder)}: ${emb.done} of ${emb.of} passages`;
    } else {
      track.classList.remove('ip-known');
      bar.style.width = '';
      document.getElementById('ipCurrent').textContent = p.current ? `Reading ${shortPath(p.current, folder)}` : 'Looking through folders...';
    }
    document.getElementById('ipRecent').innerHTML = (p.recent || []).map((f) =>
      `<li title="${escapeHtml(f.path)}">${escapeHtml(shortPath(f.path, folder))} · ${f.chunks} passage${f.chunks === 1 ? '' : 's'}${f.reused ? ` (${f.reused} reused)` : ''} · ${fmtDuration(f.seconds)}</li>`).join('');
    progressState.wasIndexing = true;
    // Keep the file count in the header moving while the index grows.
    if (typeof fetchStatus === 'function' && Date.now() - progressState.statusAt > 10000) {
      progressState.statusAt = Date.now();
      fetchStatus();
    }
    return;
  }
  if (progressState.wasIndexing && w && w.last_scan) {
    const s = w.last_scan;
    progressState.wasIndexing = false;
    progressState.doneUntil = Date.now() + 8000;
    el.hidden = false;
    el.classList.add('ip-done');
    el.querySelector('.ip-track').classList.remove('ip-known');
    el.querySelector('.ip-bar').style.width = '';
    document.getElementById('ipTitle').textContent = 'Index up to date';
    document.getElementById('ipCounts').textContent = `${s.indexed} indexed in ${fmtDuration(s.seconds)}`;
    document.getElementById('ipCurrent').textContent = 'Watching for new and changed files.';
    if (typeof fetchStatus === 'function') fetchStatus();
    if (typeof refreshVisualizations === 'function') refreshVisualizations();
    return;
  }
  progressState.wasIndexing = false;
  if (Date.now() > progressState.doneUntil) el.hidden = true;
}

async function pollProgress() {
  let w = null;
  try {
    const res = await fetch(folderApi('/api/watch'));
    if (res.ok) w = await res.json();
  } catch (err) {
    w = null;
  }
  renderProgress(w);
  renderEarlier(w);
  const busy = w && w.progress;
  progressState.timer = setTimeout(pollProgress, document.hidden ? 10000 : busy ? 1500 : 4000);
}

function pollProgressSoon() {
  clearTimeout(progressState.timer);
  progressState.timer = setTimeout(pollProgress, 300);
}

function startFolderPolling() {
  if (folderState.pollTimer) return;
  refreshWatch();
  folderState.pollTimer = setInterval(() => {
    const view = document.getElementById('foldersView');
    if (view && view.style.display !== 'none' && !document.hidden) refreshWatch();
  }, 3000);
}

function initFolders() {
  if (!progressState.timer) pollProgress();
  const btn = document.getElementById('watchToggle');
  if (btn) btn.addEventListener('click', toggleWatch);
  let resizeTimer = null;
  window.addEventListener('resize', () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => {
      const view = document.getElementById('foldersView');
      if (view && view.style.display !== 'none') loadFolders();
    }, 200);
  });
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', initFolders);
} else {
  initFolders();
}
