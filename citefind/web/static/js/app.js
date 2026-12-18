/**
 * Citefind Web UI - Search client
 */

const API_BASE = '';

// DOM elements
const searchInput = document.getElementById('searchInput');
const searchBtn = document.getElementById('searchBtn');
const fileTypeInput = document.getElementById('fileType');
const pathContainsInput = document.getElementById('pathContains');
const expandQueryCheckbox = document.getElementById('expandQuery');
const statusBadge = document.getElementById('statusBadge');
const statsBar = document.getElementById('statsText');
const emptyState = document.getElementById('emptyState');
const resultsList = document.getElementById('resultsList');
const pagination = document.getElementById('pagination');
const prevBtn = document.getElementById('prevBtn');
const nextBtn = document.getElementById('nextBtn');
const pageInfo = document.getElementById('pageInfo');
const indexBtn = document.getElementById('indexBtn');
const indexBrowserBtn = document.getElementById('indexBrowserBtn');
const indexPath = document.getElementById('indexPath');
const indexHint = document.getElementById('indexHint');

// State
let currentPage = 1;
let totalPages = 1;
let currentQuery = '';

// Fetch status on load
async function fetchStatus() {
  try {
    const res = await fetch(`${API_BASE}/api/status`);
    const data = await res.json();

    statusBadge.classList.remove('error');
    statusBadge.classList.add('connected');

    if (data.status === 'ok') {
      statusBadge.querySelector('.status-text').textContent =
        `${data.files_indexed?.toLocaleString() || 0} files • ${data.vectors_count?.toLocaleString() || 0} vectors${data.live_updates ? ' • live' : ''}`;
      const versionEl = document.getElementById('appVersion');
      if (versionEl && data.version) versionEl.textContent = `Citefind v${data.version}`;
    } else {
      statusBadge.classList.remove('connected');
      statusBadge.classList.add('error');
      statusBadge.querySelector('.status-text').textContent = 'Connection error';
    }
  } catch (err) {
    statusBadge.classList.remove('connected');
    statusBadge.classList.add('error');
    statusBadge.querySelector('.status-text').textContent = 'Offline';
  }
}

// Perform search
async function search(page = 1) {
  const query = searchInput.value.trim();
  if (!query) return;

  currentPage = page;
  currentQuery = query;

  searchBtn.disabled = true;
  document.body.classList.add('loading');

  emptyState.style.display = 'none';
  resultsList.style.display = 'block';
  resultsList.innerHTML = `
    <div class="searching-skeleton">
      <div class="skeleton-card"></div>
      <div class="skeleton-card"></div>
      <div class="skeleton-card"></div>
    </div>
  `;
  pagination.style.display = 'none';

  try {
    const body = {
      query,
      page,
      per_page: 10,
      file_type: fileTypeInput.value.trim() || null,
      path_contains: pathContainsInput.value.trim() || null,
      exclude_images: document.getElementById('excludeImages')?.checked ?? false,
      expand_query: expandQueryCheckbox.checked,
    };

    const res = await fetch(`${API_BASE}/api/search`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });

    const data = await res.json();

    if (!res.ok) {
      throw new Error(data.detail || 'Search failed');
    }

    // Update stats
    statsBar.textContent = data.error
      ? `Error: ${data.error}`
      : `${(data.total_hits || 0).toLocaleString()} result${data.total_hits === 1 ? '' : 's'} in ${formatDuration(data.search_time || 0)}${data.cache_hit ? ' (cached)' : ''}`;

    // Render results
    if (!data.items || data.items.length === 0) {
      resultsList.innerHTML = `
        <div class="empty-state">
          <p>No context found for "${escapeHtml(query)}"</p>
          <p class="hint">Nothing in your indexed documents and links matches this query. Try different keywords or index more content.</p>
        </div>
      `;
    } else {
      resultsList.innerHTML = data.items.map((hit) => renderResultCard(hit)).join('');
      // Delegate Open button clicks
      resultsList.querySelectorAll('.open-file-btn').forEach((btn) => {
        btn.addEventListener('click', () => openLocalFile(btn.dataset.path));
      });
    }

    // Pagination
    totalPages = data.total_pages || 1;
    if (totalPages > 1) {
      pagination.style.display = 'flex';
      pageInfo.textContent = `Page ${data.page} of ${totalPages}`;
      prevBtn.disabled = !data.has_prev;
      nextBtn.disabled = !data.has_next;
    }
  } catch (err) {
    statsBar.textContent = `Error: ${err.message}`;
    resultsList.innerHTML = `
      <div class="empty-state">
        <p>Search failed: ${escapeHtml(err.message)}</p>
        <p class="hint">Make sure the server is running and Qdrant is started.</p>
      </div>
    `;
  } finally {
    searchBtn.disabled = false;
    document.body.classList.remove('loading');
  }
}

function escapeHtml(text) {
  // Escapes quotes too, because the result is also used inside HTML attributes.
  return String(text ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

// Snippets mark matched words as **word**. Escape first, then turn the markers into <mark>.
function formatDuration(seconds) {
  return seconds < 1 ? `${Math.max(1, Math.round(seconds * 1000))} ms` : `${seconds.toFixed(2)} s`;
}

function renderSnippet(text) {
  return escapeHtml(text).replace(/\*\*(.+?)\*\*/g, '<mark>$1</mark>');
}

function shortenPath(path, maxLen = 60) {
  // Browser links: browser:bookmark:https://... or browser:history:https://...
  if (path.startsWith('browser:')) {
    const parts = path.split(':', 3);
    const url = parts[2] || path;
    return (url.length <= maxLen - 2) ? `🔗 ${url}` : `🔗 ...${url.slice(-(maxLen - 6))}`;
  }
  if (path.length <= maxLen) return path;
  return '...' + path.slice(-maxLen);
}

/**
 * Detect result type from path for proper link handling.
 * @returns {'web'|'local'|'email'}
 */
function getResultType(path) {
  if (!path || typeof path !== 'string') return 'local';
  const lower = path.toLowerCase();
  if (lower.startsWith('browser:')) {
    const parts = path.split(':', 3);
    const url = parts[2] || '';
    if (url.startsWith('mailto:')) return 'email';
    if (url.startsWith('http://') || url.startsWith('https://')) return 'web';
  }
  if (lower.startsWith('mailto:')) return 'email';
  if (lower.startsWith('http://') || lower.startsWith('https://')) return 'web';
  return 'local';
}

/**
 * Extract target URL for web/email links, or null for local files.
 */
function getTargetUrl(path) {
  const type = getResultType(path);
  if (type === 'web' || type === 'email') {
    if (path.startsWith('browser:')) {
      const parts = path.split(':', 3);
      return parts[2] || null;
    }
    return path;
  }
  return null;
}

function splitPath(path) {
  const clean = String(path || '').replace(/\\/g, '/');
  const i = clean.lastIndexOf('/');
  return i === -1 ? { name: clean, folder: '' } : { name: clean.slice(i + 1), folder: clean.slice(0, i) };
}

function shortenFolder(folder, maxLen = 64) {
  let f = folder.replace(/^\/(Users|home)\/[^/]+/, '~');
  if (f.length <= maxLen) return f;
  return '…' + f.slice(-(maxLen - 1));
}

const TYPE_LABELS = { markdown: 'MD', text: 'TXT', pdf: 'PDF', docx: 'DOCX', html: 'HTML', rtf: 'RTF', image: 'IMG' };

function renderResultCard(hit) {
  const type = getResultType(hit.path);
  const targetUrl = getTargetUrl(hit.path);
  const snippet = renderSnippet(hit.snippet || '(no snippet)');
  const page = hit.page
    ? `<span class="result-page" title="${escapeHtml(hit.citation || '')}">${hit.page_end && hit.page_end !== hit.page ? `pp. ${hit.page}-${hit.page_end}` : `p. ${hit.page}`}</span>`
    : '';
  const authors = Array.isArray(hit.authors) ? hit.authors : [];
  const quote = hit.quote
    ? `<blockquote class="result-quote">${escapeHtml(hit.quote)}${
        authors.length && hit.year ? `<cite class="result-cite">${escapeHtml(hit.citation || '')}</cite>` : ''
      }</blockquote>`
    : '';
  const score = `<span class="result-score" title="Relevance">${Math.min(100, Number(hit.score) * 100).toFixed(0)}%</span>`;
  const ft = String(hit.file_type || '').toLowerCase();
  const badge = `<span class="result-type" data-type="${escapeHtml(ft)}">${escapeHtml(TYPE_LABELS[ft] || ft.slice(0, 4).toUpperCase() || 'FILE')}</span>`;

  let title;
  let sub;
  let action = '';
  if (type === 'web' && targetUrl) {
    title = `<a href="${escapeHtml(targetUrl)}" target="_blank" rel="noopener" class="result-title result-path-link" title="${escapeHtml(hit.path)}">${escapeHtml(shortenPath(hit.path))} ↗</a>`;
    sub = '';
  } else if (type === 'local') {
    const { name, folder } = splitPath(hit.path);
    if (hit.title) {
      // A paper: its title, then who wrote it and when, then the file.
      const who = authors.length > 3 ? `${authors.slice(0, 3).join(', ')} et al.` : authors.join(', ');
      const byline = [who, hit.year, name].filter(Boolean).join(' · ');
      title = `<span class="result-title" title="${escapeHtml(hit.path)}">${escapeHtml(hit.title)}</span>`;
      sub = `<span class="result-folder" title="${escapeHtml(hit.path)}">${escapeHtml(byline)}</span>`;
    } else {
      title = `<span class="result-title" title="${escapeHtml(hit.path)}">${escapeHtml(name)}</span>`;
      sub = `<span class="result-folder" title="${escapeHtml(folder)}">${escapeHtml(shortenFolder(folder))}</span>`;
    }
    action = `<button type="button" class="open-file-btn" data-path="${escapeHtml(hit.path)}" title="Open file">Open</button>`;
  } else {
    title = `<span class="result-title result-path-email" title="${escapeHtml(hit.path)}">${escapeHtml(shortenPath(hit.path))}</span>`;
    sub = '<span class="result-badge">email</span>';
  }

  return `
    <article class="result-card" data-type="${type}">
      <div class="result-header">
        ${badge}
        <div class="result-heading">${title}${sub}</div>
        <div class="result-actions">${page}${score}${action}</div>
      </div>
      <div class="result-snippet">${snippet}</div>
      ${quote}
    </article>
  `;
}

// Index folder
async function runIndex() {
  const path = indexPath.value.trim();
  if (!path) {
    indexHint.textContent = 'Type the path of a file or folder, e.g. ~/Papers';
    indexPath.focus();
    return;
  }

  indexBtn.disabled = true;
  indexHint.textContent = 'Starting...';

  try {
    const res = await fetch(`${API_BASE}/api/index`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path }),
    });

    const data = await res.json();

    if (!res.ok) {
      throw new Error(data.detail || 'Indexing failed');
    }

    if (data.status === 'queued') {
      indexHint.textContent = `Indexing ${data.path}. Progress shows above, and the ${data.kind === 'file' ? 'file' : 'folder'} stays up to date while live updates are on.`;
      indexPath.value = '';
      if (typeof pollProgressSoon === 'function') pollProgressSoon();
    } else {
      indexHint.textContent = `Indexed ${data.files_processed} file${data.files_processed === 1 ? '' : 's'} (${data.files_skipped} unchanged, ${data.files_removed} removed), ${data.chunks_created} passages in ${data.duration_seconds}s`;
    }
    fetchStatus();
    if (typeof refreshVisualizations === 'function') refreshVisualizations();
  } catch (err) {
    indexHint.textContent = `Error: ${err.message}`;
  } finally {
    indexBtn.disabled = false;
  }
}

// Index browser (bookmarks + history)
async function runIndexBrowser() {
  indexBrowserBtn.disabled = true;
  indexHint.textContent = 'Indexing browser bookmarks & history...';

  try {
    const res = await fetch(`${API_BASE}/api/index-browser`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
    });

    const data = await res.json();

    if (!res.ok) {
      throw new Error(data.detail || 'Browser indexing failed');
    }

    indexHint.textContent = `Indexed ${data.links_indexed} links in ${data.duration_seconds}s${data.errors ? ` (${data.errors} errors)` : ''}`;
    fetchStatus();
    if (typeof refreshVisualizations === 'function') refreshVisualizations();
  } catch (err) {
    indexHint.textContent = `Error: ${err.message}`;
  } finally {
    indexBrowserBtn.disabled = false;
  }
}

async function openLocalFile(path) {
  if (!path) return;
  try {
    const res = await fetch(`${API_BASE}/api/open-file`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || 'Failed to open file');
    // Success - file should open in default app
  } catch (err) {
    alert(`Could not open file: ${err.message}`);
  }
}

// Event listeners
indexBtn.addEventListener('click', runIndex);
indexPath.addEventListener('keydown', (e) => { if (e.key === 'Enter') runIndex(); });
indexBrowserBtn.addEventListener('click', runIndexBrowser);
searchBtn.addEventListener('click', () => search(1));
searchInput.addEventListener('keydown', (e) => {
  if (e.key === 'Enter') search(1);
});
prevBtn.addEventListener('click', () => search(currentPage - 1));
nextBtn.addEventListener('click', () => search(currentPage + 1));

// Filters: toggle, presets, reset, active count
const filtersToggle = document.getElementById('filtersToggle');
const filtersCard = document.getElementById('filtersCard');
const filtersBadge = document.getElementById('filtersBadge');
const filtersReset = document.getElementById('filtersReset');

const PRESETS = {
  all: { fileType: '', pathContains: '', excludeImages: false, expandQuery: true },
  documents: { fileType: 'pdf, docx, txt, md, rtf', pathContains: '', excludeImages: true, expandQuery: true },
  code: { fileType: 'py, js, ts, jsx, tsx, html, css, json, yaml, md', pathContains: '', excludeImages: true, expandQuery: false },
  'images-off': { fileType: '', pathContains: '', excludeImages: true, expandQuery: true },
};

function updateFiltersBadge() {
  if (!filtersBadge) return;
  let count = 0;
  if (fileTypeInput.value.trim()) count++;
  if (pathContainsInput.value.trim()) count++;
  if (document.getElementById('excludeImages')?.checked) count++;
  if (!expandQueryCheckbox.checked) count++;
  filtersBadge.textContent = count ? `${count} active` : '0 active';
  filtersBadge.classList.toggle('active', count > 0);
}

function applyPreset(presetId) {
  const p = PRESETS[presetId];
  if (!p) return;
  fileTypeInput.value = p.fileType;
  pathContainsInput.value = p.pathContains;
  const excludeImagesEl = document.getElementById('excludeImages');
  if (excludeImagesEl) excludeImagesEl.checked = p.excludeImages;
  expandQueryCheckbox.checked = p.expandQuery;
  document.querySelectorAll('.filter-preset').forEach((btn) => btn.classList.remove('active'));
  const btn = document.querySelector(`.filter-preset[data-preset="${presetId}"]`);
  if (btn) btn.classList.add('active');
  updateFiltersBadge();
}

function resetFilters() {
  applyPreset('all');
}

function setFiltersOpen(open) {
  filtersCard.classList.toggle('collapsed', !open);
  filtersToggle.classList.toggle('expanded', open);
  filtersToggle.setAttribute('aria-expanded', open ? 'true' : 'false');
}

if (filtersToggle && filtersCard) {
  filtersToggle.addEventListener('click', () => {
    const open = filtersCard.classList.contains('collapsed');
    setFiltersOpen(open);
    try { localStorage.setItem('la.filtersOpen', open ? '1' : '0'); } catch (e) { /* private mode */ }
  });
  // Closed by default so results sit right under the search box; remember the user's choice.
  let saved = null;
  try { saved = localStorage.getItem('la.filtersOpen'); } catch (e) { /* private mode */ }
  setFiltersOpen(saved === '1');
}

if (filtersReset) filtersReset.addEventListener('click', resetFilters);

document.querySelectorAll('.filter-preset').forEach((btn) => {
  btn.addEventListener('click', () => applyPreset(btn.dataset.preset));
});

[fileTypeInput, pathContainsInput, expandQueryCheckbox, document.getElementById('excludeImages')].forEach((el) => {
  if (el) el.addEventListener('change', () => { document.querySelectorAll('.filter-preset').forEach((b) => b.classList.remove('active')); updateFiltersBadge(); });
});
[fileTypeInput, pathContainsInput].forEach((el) => {
  if (el) el.addEventListener('input', updateFiltersBadge);
});

updateFiltersBadge();

// Init
fetchStatus();
