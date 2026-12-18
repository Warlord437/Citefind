/**
 * File visualization: 3D force-directed graph and category breakdown
 * Uses API_BASE from app.js (avoid duplicate declaration)
 */

const CATEGORY_COLORS = [
  '#22d3c7', '#0ea5e9', '#fbbf24', '#f87171', '#a78bfa',
  '#34d399', '#38bdf8', '#fbbf24', '#fb7185', '#c084fc',
];

let graphInstance = null;

async function loadVisualization() {
  const container = document.getElementById('graph3d');
  const categoriesEl = document.getElementById('categoriesView');
  // The hint line belongs to the Folders tab while that tab is open.
  const hint = currentView === 'folders' ? { textContent: '' } : document.getElementById('vizHint');

  try {
    // Phase 1: fast load without AI labels (instant display)
    const res = await fetch(`${(typeof API_BASE !== 'undefined' ? API_BASE : '')}/api/visualization?limit=250&ai_labels=false`);
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || 'Failed to load');

    if (!data.nodes || data.nodes.length === 0) {
      hint.textContent = 'No indexed files yet. Index some folders or browser links first.';
      container.innerHTML = '<div class="viz-empty">Index content to see the visualization</div>';
      return;
    }

    const local = data.local_count ?? 0;
    const browser = data.browser_count ?? 0;
    const shown = data.total_files;
    const all = data.indexed_files ?? shown;
    const count = all > shown
      ? `Showing ${shown.toLocaleString()} of ${all.toLocaleString()} indexed files`
      : `${shown.toLocaleString()} files`;
    hint.textContent = `${count} (${local} local, ${browser} links). Lines join files of the same kind. Drag to rotate, scroll to zoom, click a dot to open it.`;

    // 3D Graph
    init3DGraph(container, data);

    // Categories view (instant)
    renderCategories(categoriesEl, data.categories);

    // Phase 2: fetch AI labels in background, update Categories tab when ready
    fetch(`${(typeof API_BASE !== 'undefined' ? API_BASE : '')}/api/visualization?limit=250&ai_labels=true`)
      .then(r => r.json())
      .then(aiData => {
        if (aiData.categories && aiData.categories.length > 0) {
          renderCategories(categoriesEl, aiData.categories);
        }
      })
      .catch(() => {});

  } catch (err) {
    hint.textContent = `Error: ${err.message}`;
    container.innerHTML = `<div class="viz-empty viz-error">${escapeHtml(err.message)}</div>`;
  }
}

// Colors match the legend above the tabs.
const SOURCE_COLORS = { local: '#22d3c7', browser: '#0ea5e9' };
let graphResizeObserver = null;

function init3DGraph(container, data) {
  const graphData = {
    nodes: data.nodes.map((n) => ({
      ...n,
      val: Math.max(2, Math.min(8, (n.chunk_count || 0) * 0.5 + 2)),
      color: n.source === 'local' ? SOURCE_COLORS.local : SOURCE_COLORS.browser,
    })),
    links: data.links,
  };

  const Graph = window.ForceGraph3D;
  if (!Graph) {
    container.innerHTML = '<div class="viz-empty">The 3D library did not load. Check your internet connection and reload the page.</div>';
    return;
  }

  // Reuse one graph. A new one per refresh adds a WebGL context each time,
  // and browsers stop drawing once a page holds too many.
  if (graphInstance) {
    graphInstance.graphData(graphData);
    sizeGraph(container);
    return;
  }

  container.innerHTML = '';
  graphInstance = Graph()(container)
    .graphData(graphData)
    .nodeLabel((n) => {
      const catLabel = (data.categories || []).find(c => c.name === n.category)?.label || n.category;
      // The graph library renders labels as HTML, so escape everything that came from file names or titles.
      return `${escapeHtml(n.name)}<br>${escapeHtml(n.source)} • ${escapeHtml(catLabel)} • ${escapeHtml(n.file_type)}`;
    })
    .nodeColor((n) => n.color || SOURCE_COLORS.browser)
    .nodeVal((n) => n.val || 3)
    .linkWidth(0.5)
    .linkDirectionalParticles(0)
    .backgroundColor('#0d1117')
    .onNodeClick((node) => {
      if (!node.path) return;
      if (node.source === 'browser' || node.path.startsWith('browser:')) {
        const url = node.path.startsWith('browser:') ? node.path.split(':').slice(2).join(':') : node.path;
        if (url.startsWith('http')) window.open(url, '_blank');
      } else if (node.source === 'local' && typeof openLocalFile === 'function') {
        openLocalFile(node.path);
      }
    });

  sizeGraph(container);
  // Watch the graph's own box: it is 0x0 while its tab is hidden, and gets
  // its real size the moment the tab is shown.
  if (!graphResizeObserver) {
    graphResizeObserver = new ResizeObserver(() => sizeGraph(container));
    graphResizeObserver.observe(container);
    window.addEventListener('resize', () => sizeGraph(container));
  }
}

// Make the canvas exactly fill its panel. Skipped while the tab is hidden,
// since a hidden box measures 0x0.
function sizeGraph(container) {
  if (!graphInstance) return;
  const w = Math.round(container.clientWidth);
  const h = Math.round(container.clientHeight);
  if (w < 10 || h < 10) return;
  if (graphInstance.width() !== w) graphInstance.width(w);
  if (graphInstance.height() !== h) graphInstance.height(h);
}

function renderCategories(el, categories) {
  if (!categories || categories.length === 0) {
    el.innerHTML = '<div class="viz-empty">No categories</div>';
    return;
  }

  const maxCount = Math.max(...categories.map((c) => c.count), 1);
  el.innerHTML = `
    <div class="category-list">
      ${categories
        .map(
          (c, i) => `
        <div class="category-item">
          <div class="category-bar-wrap">
            <span class="category-bar" style="width: ${(c.count / maxCount) * 100}%; background: ${CATEGORY_COLORS[i % CATEGORY_COLORS.length]}"></span>
          </div>
          <span class="category-name">${escapeHtml(c.label || c.name)}</span>
          <span class="category-count">${c.count}</span>
        </div>
      `
        )
        .join('')}
    </div>
  `;
}

function escapeHtml(text) {
  return String(text ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

async function loadAnalytics(container) {
  if (!container) return;
  container.innerHTML = '<div class="viz-empty">Loading analytics...</div>';
  try {
    const res = await fetch(`${typeof API_BASE !== 'undefined' ? API_BASE : ''}/graphql`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        query: `{
          analytics(topQueriesLimit: 10, searchSinceHours: 24, indexSinceHours: 168) {
            fileTypeDistribution { fileType count }
            topQueries { query count avgDuration }
            searchPercentiles { p50 p95 p99 }
            searchSummary { totalSearches cacheHits cacheHitRate avgDuration }
            indexSummary { totalOps totalFiles avgDuration }
          }
        }`,
      }),
    });
    const { data, errors } = await res.json();
    if (errors) throw new Error(errors[0]?.message || 'GraphQL error');
    const a = data?.analytics;
    if (!a) throw new Error('No analytics data');

    const fileTypes = a.fileTypeDistribution || [];
    const topQueries = a.topQueries || [];
    const pct = a.searchPercentiles || {};
    const searchSum = a.searchSummary || {};
    const indexSum = a.indexSummary || {};
    const maxFileCount = Math.max(...fileTypes.map((f) => f.count), 1);

    container.innerHTML = `
      <div class="analytics-grid">
        <div class="analytics-card">
          <h3>File types</h3>
          <div class="analytics-list">
            ${fileTypes.map((f) => `
              <div class="analytics-row">
                <span class="analytics-label">${escapeHtml(f.fileType)}</span>
                <span class="analytics-bar-wrap"><span class="analytics-bar" style="width: ${(f.count / maxFileCount) * 100}%"></span></span>
                <span class="analytics-value">${f.count.toLocaleString()}</span>
              </div>
            `).join('')}
          </div>
        </div>
        <div class="analytics-card">
          <h3>Search latency (p50 / p95 / p99)</h3>
          <p class="analytics-metric">${(pct.p50 || 0).toFixed(2)}s / ${(pct.p95 || 0).toFixed(2)}s / ${(pct.p99 || 0).toFixed(2)}s</p>
        </div>
        <div class="analytics-card">
          <h3>Search stats</h3>
          <p class="analytics-metric">${(searchSum.totalSearches || 0).toLocaleString()} searches</p>
          <p class="analytics-metric">${searchSum.cacheHitRate != null ? searchSum.cacheHitRate + '%' : '—'} cache hit rate</p>
          <p class="analytics-metric">${(searchSum.avgDuration ?? 0).toFixed(2)}s avg</p>
        </div>
        <div class="analytics-card">
          <h3>Index stats</h3>
          <p class="analytics-metric">${(indexSum.totalOps || 0).toLocaleString()} ops</p>
          <p class="analytics-metric">${(indexSum.totalFiles || 0).toLocaleString()} files</p>
          <p class="analytics-metric">${(indexSum.avgDuration ?? 0).toFixed(2)}s avg</p>
        </div>
        <div class="analytics-card analytics-card-wide">
          <h3>Top queries</h3>
          ${topQueries.length ? `
            <div class="analytics-list">
              ${topQueries.slice(0, 8).map((q) => `
                <div class="analytics-row">
                  <span class="analytics-label" title="${escapeHtml(q.query)}">${escapeHtml(q.query.length > 40 ? q.query.slice(0, 40) + '…' : q.query)}</span>
                  <span class="analytics-value">${q.count}×</span>
                </div>
              `).join('')}
            </div>
          ` : '<p class="analytics-muted">Run some searches to see top queries</p>'}
        </div>
      </div>
    `;
  } catch (err) {
    container.innerHTML = `<div class="viz-empty viz-error">${escapeHtml(err.message)}</div>`;
  }
}

let graphLoaded = false;
let currentView = 'folders';

function showView(view) {
  currentView = view;
  document.querySelectorAll('.viz-tab').forEach((t) => t.classList.toggle('active', t.dataset.view === view));
  const panes = { folders: 'foldersView', '3d': 'graph3d', categories: 'categoriesView', analytics: 'analyticsView' };
  Object.entries(panes).forEach(([name, id]) => {
    const el = document.getElementById(id);
    if (el) el.style.display = name === view ? (name === 'folders' ? 'flex' : 'block') : 'none';
  });
  const hint = document.getElementById('vizHint');
  const legend = document.querySelector('.viz-legend');
  if (legend) legend.style.visibility = view === '3d' ? 'visible' : 'hidden';
  if (view === 'folders') {
    if (hint) hint.textContent = 'Each block is a folder, sized by how many files it holds and colored by its most common file type. Click to open it.';
    if (typeof loadFolders === 'function') loadFolders();
    if (typeof startFolderPolling === 'function') startFolderPolling();
  } else if (view === '3d' || view === 'categories') {
    if (!graphLoaded) {
      graphLoaded = true;
      if (hint) hint.textContent = 'Loading...';
      loadVisualization();
    } else if (view === '3d') {
      sizeGraph(document.getElementById('graph3d'));
    }
  } else if (view === 'analytics') {
    loadAnalytics(document.getElementById('analyticsView'));
  }
}

// Called after indexing: redraw whatever has already been loaded.
function refreshVisualizations() {
  if (typeof loadFolders === 'function') loadFolders();
  if (!graphLoaded) return;
  if (currentView === '3d' || currentView === 'categories') {
    loadVisualization();
  } else {
    graphLoaded = false;  // reload when the tab is next opened
  }
}

// Lazy load when viz section scrolls into view (faster initial page load)
function initVizWhenVisible() {
  const section = document.getElementById('vizSection');
  if (!section) return;
  document.querySelectorAll('.viz-tab').forEach((tab) => {
    tab.addEventListener('click', () => showView(tab.dataset.view));
  });
  const io = new IntersectionObserver(
    (entries) => {
      if (entries[0].isIntersecting) {
        io.disconnect();
        showView(currentView);
      }
    },
    { rootMargin: '100px', threshold: 0 }
  );
  io.observe(section);
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', initVizWhenVisible);
} else {
  initVizWhenVisible();
}
