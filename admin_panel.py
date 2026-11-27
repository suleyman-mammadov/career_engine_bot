"""Professional multi-page Web Admin Panel UI for local & cloud management."""

from __future__ import annotations

import html
from typing import Dict

NAV_ITEMS = [
    ("dashboard", "/admin", "Dashboard", "📊"),
    ("jobs", "/admin/jobs", "Jobs Explorer", "💼"),
    ("filters", "/admin/filters", "Filters, CV & Blacklist", "🎛"),
    ("referrals", "/admin/referrals", "Referrals & Outreach", "🤝"),
    ("companies", "/admin/companies", "Companies & ATS", "🏢"),
]

SHARED_CSS = """
:root {
  --bg: #0b1120;
  --bg-elev: #111827;
  --card: #161f33;
  --card-hover: #1c2842;
  --border: rgba(148, 163, 184, 0.16);
  --text: #f1f5f9;
  --muted: #94a3b8;
  --accent: #3b82f6;
  --accent-hover: #2563eb;
  --success: #10b981;
  --warning: #f59e0b;
  --danger: #ef4444;
  --purple: #8b5cf6;
  --radius: 12px;
}
* { box-sizing: border-box; }
html, body {
  margin: 0;
  padding: 0;
  background: var(--bg);
  color: var(--text);
  font-family: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  font-size: 14px;
  line-height: 1.5;
}
a { color: #60a5fa; text-decoration: none; }
a:hover { text-decoration: underline; }
.layout {
  display: flex;
  min-height: 100vh;
}
.sidebar {
  width: 260px;
  background: var(--bg-elev);
  border-right: 1px solid var(--border);
  padding: 20px 16px;
  display: flex;
  flex-direction: column;
  gap: 18px;
  position: sticky;
  top: 0;
  height: 100vh;
}
.brand {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 1.05rem;
  font-weight: 700;
  letter-spacing: -0.01em;
  padding: 4px 8px;
}
.brand-badge {
  font-size: 0.68rem;
  background: rgba(59, 130, 246, 0.2);
  color: #93c5fd;
  border: 1px solid rgba(59, 130, 246, 0.35);
  padding: 2px 6px;
  border-radius: 6px;
}
.nav {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.nav-link {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 12px;
  border-radius: 10px;
  color: var(--muted);
  font-weight: 500;
  transition: all 0.15s ease;
}
.nav-link:hover {
  background: rgba(148, 163, 184, 0.08);
  color: var(--text);
  text-decoration: none;
}
.nav-link.active {
  background: rgba(59, 130, 246, 0.16);
  color: #fff;
  border: 1px solid rgba(59, 130, 246, 0.32);
}
.sidebar-footer {
  margin-top: auto;
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 12px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.main {
  flex: 1;
  min-width: 0;
  padding: 24px 28px 60px;
}
.topbar {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  margin-bottom: 22px;
}
.topbar h1 {
  margin: 0;
  font-size: 1.45rem;
  font-weight: 700;
}
.subtitle {
  color: var(--muted);
  font-size: 0.86rem;
  margin-top: 2px;
}
.actions-row {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}
.grid-kpi {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
  gap: 14px;
  margin-bottom: 22px;
}
.grid-2 {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(380px, 1fr));
  gap: 18px;
  margin-bottom: 20px;
}
.card {
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 18px;
  margin-bottom: 18px;
}
.card-title {
  font-size: 1rem;
  font-weight: 650;
  margin: 0 0 12px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
}
.kpi-label {
  font-size: 0.75rem;
  color: var(--muted);
  text-transform: uppercase;
  letter-spacing: 0.05em;
}
.kpi-value {
  font-size: 1.7rem;
  font-weight: 750;
  margin-top: 4px;
}
.kpi-sub {
  font-size: 0.78rem;
  color: var(--muted);
  margin-top: 2px;
}
.btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  border: 1px solid var(--border);
  background: var(--bg-elev);
  color: var(--text);
  padding: 8px 13px;
  border-radius: 9px;
  font-size: 0.85rem;
  font-weight: 600;
  cursor: pointer;
  transition: all 0.15s ease;
}
.btn:hover { background: var(--card-hover); text-decoration: none; }
.btn:disabled { opacity: 0.5; cursor: not-allowed; }
.btn-primary { background: var(--accent); border-color: var(--accent); color: #fff; }
.btn-primary:hover { background: var(--accent-hover); }
.btn-success { background: rgba(16, 185, 129, 0.18); border-color: rgba(16, 185, 129, 0.45); color: #34d399; }
.btn-warning { background: rgba(245, 158, 11, 0.16); border-color: rgba(245, 158, 11, 0.4); color: #fbbf24; }
.btn-danger { background: rgba(239, 68, 68, 0.16); border-color: rgba(239, 68, 68, 0.4); color: #f87171; }
.btn-sm { padding: 5px 10px; font-size: 0.78rem; border-radius: 7px; }
.badge {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 3px 9px;
  border-radius: 999px;
  font-size: 0.74rem;
  font-weight: 600;
  border: 1px solid var(--border);
  background: rgba(148, 163, 184, 0.1);
}
.badge-green { background: rgba(16, 185, 129, 0.15); border-color: rgba(16, 185, 129, 0.35); color: #34d399; }
.badge-blue { background: rgba(59, 130, 246, 0.16); border-color: rgba(59, 130, 246, 0.35); color: #60a5fa; }
.badge-amber { background: rgba(245, 158, 11, 0.16); border-color: rgba(245, 158, 11, 0.35); color: #fbbf24; }
.badge-red { background: rgba(239, 68, 68, 0.15); border-color: rgba(239, 68, 68, 0.35); color: #f87171; }
.badge-purple { background: rgba(139, 92, 246, 0.16); border-color: rgba(139, 92, 246, 0.35); color: #c4b5fd; }
.input, select, textarea {
  width: 100%;
  background: var(--bg);
  color: var(--text);
  border: 1px solid var(--border);
  border-radius: 9px;
  padding: 9px 11px;
  font-family: inherit;
  font-size: 0.86rem;
}
.input:focus, select:focus, textarea:focus {
  outline: none;
  border-color: var(--accent);
}
.form-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
  gap: 12px;
}
.field label {
  display: block;
  font-size: 0.76rem;
  color: var(--muted);
  margin-bottom: 5px;
  font-weight: 600;
}
.switch-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 10px 12px;
  border: 1px solid var(--border);
  border-radius: 10px;
  background: rgba(11, 17, 32, 0.45);
}
.table-wrap { overflow-x: auto; }
table {
  width: 100%;
  border-collapse: collapse;
  font-size: 0.84rem;
}
th, td {
  text-align: left;
  padding: 10px 10px;
  border-bottom: 1px solid var(--border);
  vertical-align: top;
}
th {
  color: var(--muted);
  font-size: 0.74rem;
  text-transform: uppercase;
  letter-spacing: 0.04em;
  font-weight: 600;
}
tr:hover td { background: rgba(148, 163, 184, 0.04); }
.pill-row { display: flex; flex-wrap: wrap; gap: 6px; }
.tabs { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 14px; }
.tab-btn {
  padding: 6px 12px;
  border-radius: 999px;
  border: 1px solid var(--border);
  background: var(--bg-elev);
  color: var(--muted);
  cursor: pointer;
  font-weight: 600;
  font-size: 0.8rem;
}
.tab-btn.active {
  background: var(--accent);
  border-color: var(--accent);
  color: #fff;
}
.drawer-backdrop {
  position: fixed;
  inset: 0;
  background: rgba(2, 6, 23, 0.72);
  display: none;
  justify-content: flex-end;
  z-index: 100;
}
.drawer-backdrop.open { display: flex; }
.drawer {
  width: min(680px, 100vw);
  height: 100vh;
  overflow-y: auto;
  background: var(--bg-elev);
  border-left: 1px solid var(--border);
  padding: 22px;
}
.toast-box {
  position: fixed;
  right: 20px;
  bottom: 20px;
  z-index: 200;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.toast {
  background: #1e293b;
  color: #fff;
  border: 1px solid var(--border);
  border-left: 4px solid var(--accent);
  padding: 11px 16px;
  border-radius: 10px;
  box-shadow: 0 10px 25px rgba(0,0,0,0.45);
  max-width: 380px;
  font-size: 0.84rem;
}
.toast.ok { border-left-color: var(--success); }
.toast.err { border-left-color: var(--danger); }
.progress-track {
  height: 8px;
  border-radius: 999px;
  background: rgba(148, 163, 184, 0.15);
  overflow: hidden;
  margin-top: 6px;
}
.progress-fill {
  height: 100%;
  background: linear-gradient(90deg, var(--accent), var(--success));
}
.muted { color: var(--muted); }
.pre-box {
  white-space: pre-wrap;
  word-break: break-word;
  background: var(--bg);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 14px;
  font-size: 0.86rem;
  line-height: 1.55;
}
@media (max-width: 900px) {
  .layout { flex-direction: column; }
  .sidebar { width: 100%; height: auto; position: static; }
  .grid-2 { grid-template-columns: 1fr; }
}
"""

SHARED_JS = """
function showToast(msg, type = 'ok') {
  const box = document.getElementById('toastBox');
  const el = document.createElement('div');
  el.className = 'toast ' + type;
  el.textContent = msg;
  box.appendChild(el);
  setTimeout(() => el.remove(), 3800);
}

async function apiFetch(url, options = {}) {
  const opts = {
    headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
    ...options,
  };
  const resp = await fetch(url, opts);
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    throw new Error(data.detail || data.error || ('HTTP ' + resp.status));
  }
  return data;
}

function esc(str) {
  return String(str ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    showToast('Copied to clipboard!');
  } catch (e) {
    const ta = document.createElement('textarea');
    ta.value = text;
    document.body.appendChild(ta);
    ta.select();
    document.execCommand('copy');
    ta.remove();
    showToast('Copied to clipboard!');
  }
}

async function triggerQuickScan(btn) {
  if (btn) btn.disabled = true;
  showToast('Starting full scrape cycle across boards & companies...');
  try {
    const res = await apiFetch('/api/admin/actions/scan', { method: 'POST' });
    showToast(`Scan finished: +${res.jobs_discovered ?? 0} discovered, ${res.jobs_matched ?? 0} matched`);
    if (typeof window.onAdminRefresh === 'function') window.onAdminRefresh();
  } catch (err) {
    showToast('Scan error: ' + err.message, 'err');
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function triggerQuickSeed(btn) {
  if (btn) btn.disabled = true;
  showToast('Running Poland company discovery seeder...');
  try {
    const res = await apiFetch('/api/admin/actions/seed', { method: 'POST' });
    showToast(`Seeder done: ${res.total_active_companies ?? 0} active companies`);
    if (typeof window.onAdminRefresh === 'function') window.onAdminRefresh();
  } catch (err) {
    showToast('Seeder error: ' + err.message, 'err');
  } finally {
    if (btn) btn.disabled = false;
  }
}
"""


def render_admin_shell(
    *,
    active_tab: str,
    page_title: str,
    telegram_connected: bool,
    body_html: str,
    page_script: str,
) -> str:
    """Wrap page content inside the shared Pro Admin Panel shell."""
    nav_links = "\n".join(
        f'<a class="nav-link {"active" if key == active_tab else ""}" href="{href}">'
        f'<span>{icon}</span><span>{html.escape(label)}</span></a>'
        for key, href, label, icon in NAV_ITEMS
    )
    tg_badge = (
        '<span class="badge badge-green">● Telegram Connected</span>'
        if telegram_connected
        else '<span class="badge badge-amber">● Local Mode (Telegram Off)</span>'
    )
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{html.escape(page_title)} — Poland Job Hunter Pro</title>
  <style>{SHARED_CSS}</style>
</head>
<body>
  <div class="layout">
    <aside class="sidebar">
      <div class="brand">
        <span>🇵🇱 Job Hunter</span>
        <span class="brand-badge">PRO</span>
      </div>
      <nav class="nav">
        {nav_links}
      </nav>
      <div class="sidebar-footer">
        <div>{tg_badge}</div>
        <div class="muted" style="font-size:0.75rem;">
          All jobs, filters &amp; referrals run locally in SQLite WAL even without Telegram.
        </div>
        <button class="btn btn-primary btn-sm" onclick="triggerQuickScan(this)">▶ Run Scrape Now</button>
        <button class="btn btn-sm" onclick="triggerQuickSeed(this)">🌱 Seed Companies</button>
      </div>
    </aside>
    <main class="main">
      {body_html}
    </main>
  </div>
  <div id="toastBox" class="toast-box"></div>
  <script>{SHARED_JS}</script>
  <script>{page_script}</script>
</body>
</html>"""


# ----------------------------------------------------------------------
# Page 1: Dashboard (/admin)
# ----------------------------------------------------------------------


def render_dashboard_page(telegram_connected: bool) -> str:
    body = """
    <div class="topbar">
      <div>
        <h1>Command Center</h1>
        <div class="subtitle">Real-time overview of Poland job discovery, filters, CV match &amp; LinkedIn referral outreach</div>
      </div>
      <div class="actions-row">
        <button class="btn btn-primary" onclick="triggerQuickScan(this)">▶ Run Scrape Now</button>
        <button class="btn btn-success" onclick="reevaluateAll(this)">♻️ Re-score All Jobs</button>
        <button class="btn" onclick="probeAts(this)">🔎 Probe ATS Boards</button>
        <button id="pauseBtn" class="btn btn-warning" onclick="togglePauseAlerts()">⏸ Toggle Alerts</button>
      </div>
    </div>

    <div id="kpiGrid" class="grid-kpi"></div>

    <div class="grid-2">
      <div class="card">
        <div class="card-title">
          <span>Tracked Companies by ATS</span>
          <a href="/admin/companies" class="btn btn-sm">Manage Companies →</a>
        </div>
        <div id="atsBreakdown" class="muted">Loading...</div>
      </div>
      <div class="card">
        <div class="card-title">
          <span>Active Filter &amp; CV Summary</span>
          <a href="/admin/filters" class="btn btn-sm">Edit Filters →</a>
        </div>
        <div id="activeSummary" class="muted">Loading...</div>
      </div>
    </div>

    <div class="card">
      <div class="card-title">
        <span>Recent Scrape Runs</span>
        <span class="muted" style="font-size:0.78rem;">Auto-polling every configured interval</span>
      </div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Run</th>
              <th>Status</th>
              <th>Started (UTC)</th>
              <th>Companies</th>
              <th>Boards</th>
              <th>Discovered</th>
              <th>Matched</th>
              <th>Errors</th>
            </tr>
          </thead>
          <tbody id="runsBody"></tbody>
        </table>
      </div>
    </div>
    """

    script = """
    async function loadDashboard() {
      const data = await apiFetch('/api/admin/overview');
      const s = data.stats || {};
      const ref = s.referrals || {};
      const f = data.filters || {};
      const caps = data.outreach_caps || {};

      document.getElementById('pauseBtn').textContent = f.alerts_paused ? '▶ Resume Alerts' : '⏸ Pause Alerts';

      document.getElementById('kpiGrid').innerHTML = `
        <div class="card" style="margin:0;">
          <div class="kpi-label">Active Companies</div>
          <div class="kpi-value">${s.active_companies ?? 0}</div>
          <div class="kpi-sub">Total tracked: ${s.total_companies ?? 0}</div>
        </div>
        <div class="card" style="margin:0;">
          <div class="kpi-label">Matched Jobs</div>
          <div class="kpi-value" style="color:var(--success);">${s.matched_jobs ?? 0}</div>
          <div class="kpi-sub">Total stored: ${s.total_jobs ?? 0} (Today: ${s.jobs_today ?? 0})</div>
        </div>
        <div class="card" style="margin:0;">
          <div class="kpi-label">Referral Targets</div>
          <div class="kpi-value" style="color:#60a5fa;">${(ref.discovered ?? 0) + (ref.queued ?? 0)}</div>
          <div class="kpi-sub">Discovered: ${ref.discovered ?? 0} | Queued: ${ref.queued ?? 0} | DMs: ${ref.dm_sent ?? 0}</div>
        </div>
        <div class="card" style="margin:0;">
          <div class="kpi-label">24h Outreach Caps</div>
          <div class="kpi-value">${caps.connects_24h ?? 0}/${caps.max_connects ?? 15}</div>
          <div class="kpi-sub">DMs: ${caps.dms_24h ?? 0}/${caps.max_dms ?? 25} • ${caps.active_hours ? 'Warsaw Active Hours' : 'Outside Hours'}</div>
        </div>
      `;

      const ats = s.companies_by_ats || {};
      const totalCo = Math.max(s.active_companies || 1, 1);
      document.getElementById('atsBreakdown').innerHTML = Object.keys(ats).length
        ? Object.entries(ats).map(([k, v]) => `
            <div style="margin-bottom:10px;">
              <div style="display:flex;justify-content:space-between;font-size:0.82rem;">
                <span><b>${esc(k)}</b></span><span>${v}</span>
              </div>
              <div class="progress-track"><div class="progress-fill" style="width:${Math.min(100, (v/totalCo)*100).toFixed(1)}%"></div></div>
            </div>`).join('')
        : '<div class="muted">No companies seeded yet. Click "Seed Companies".</div>';

      const cv = data.cv || {};
      document.getElementById('activeSummary').innerHTML = `
        <div style="display:flex;flex-direction:column;gap:8px;font-size:0.85rem;">
          <div>🎯 <b>Min CV Score:</b> ${f.min_cv_score ?? 25}% | <b>Remote Only:</b> ${f.remote_only ? 'ON' : 'OFF'}</div>
          <div>🇬🇧 <b>English Only:</b> ${f.english_only !== false ? 'ON' : 'OFF'} | <b>Block Polish Req:</b> ${f.block_polish_required !== false ? 'ON' : 'OFF'}</div>
          <div>🚫 <b>Blacklist Rules:</b> ${s.blacklist_count ?? 0} active</div>
          <div>📄 <b>CV Profile:</b> ${esc((cv.roles || []).join(', ') || 'software')} (${esc(cv.seniority || 'mid')}) — ${(cv.skills || []).length} skills</div>
          <div class="pill-row">${(cv.skills || []).slice(0, 12).map(sk => `<span class="badge badge-blue">${esc(sk)}</span>`).join('')}</div>
        </div>
      `;

      const runs = data.runs || [];
      document.getElementById('runsBody').innerHTML = runs.length
        ? runs.map(r => `
            <tr>
              <td>#${r.id}</td>
              <td><span class="badge ${r.status === 'completed' ? 'badge-green' : r.status === 'running' ? 'badge-amber' : 'badge-red'}">${esc(r.status)}</span></td>
              <td>${esc(String(r.started_at || '').slice(0, 19).replace('T', ' '))}</td>
              <td>${r.companies_checked}</td>
              <td>${r.boards_checked}</td>
              <td>${r.jobs_discovered}</td>
              <td><b>${r.jobs_matched}</b></td>
              <td>${r.errors_count}</td>
            </tr>`).join('')
        : '<tr><td colspan="8" class="muted">No scrape runs yet. Click "Run Scrape Now".</td></tr>';
    }

    async function reevaluateAll(btn) {
      btn.disabled = true;
      try {
        const res = await apiFetch('/api/admin/filters/reevaluate', { method: 'POST', body: JSON.stringify({ discover_referrals: true }) });
        showToast(`Re-evaluated ${res.total_evaluated} jobs: ${res.matched} matched, +${res.referrals_added} referrals`);
        loadDashboard();
      } catch (e) { showToast(e.message, 'err'); } finally { btn.disabled = false; }
    }

    async function probeAts(btn) {
      btn.disabled = true;
      showToast('Probing unmapped companies against ATS APIs...');
      try {
        const res = await apiFetch('/api/admin/actions/probe-ats', { method: 'POST' });
        showToast(`Mapped ${res.probed ?? 0} companies to ATS boards`);
        loadDashboard();
      } catch (e) { showToast(e.message, 'err'); } finally { btn.disabled = false; }
    }

    async function togglePauseAlerts() {
      const data = await apiFetch('/api/admin/filters');
      const paused = !data.filters.alerts_paused;
      await apiFetch('/api/admin/filters', { method: 'PUT', body: JSON.stringify({ alerts_paused: paused }) });
      showToast(paused ? 'Alerts paused' : 'Alerts active');
      loadDashboard();
    }

    window.onAdminRefresh = loadDashboard;
    loadDashboard();
    """
    return render_admin_shell(
        active_tab="dashboard",
        page_title="Dashboard",
        telegram_connected=telegram_connected,
        body_html=body,
        page_script=script,
    )


# ----------------------------------------------------------------------
# Page 2: Jobs Explorer (/admin/jobs)
# ----------------------------------------------------------------------


def render_jobs_page(telegram_connected: bool) -> str:
    body = """
    <div class="topbar">
      <div>
        <h1>Jobs Explorer</h1>
        <div class="subtitle">Browse locally matched &amp; filtered Poland jobs, inspect full descriptions, copy text, or discover referrals</div>
      </div>
      <div class="actions-row">
        <button class="btn btn-primary" onclick="triggerQuickScan(this)">▶ Scrape Fresh Jobs</button>
      </div>
    </div>

    <div class="card">
      <div class="form-grid">
        <div class="field">
          <label>Search (Title, Company, City, Skill)</label>
          <input id="qSearch" class="input" placeholder="e.g. Python, Allegro, Warsaw..." onkeydown="if(event.key==='Enter')loadJobs(0)" />
        </div>
        <div class="field">
          <label>Match Status</label>
          <select id="qStatus" onchange="loadJobs(0)">
            <option value="matched">Matched Only</option>
            <option value="all">All Jobs</option>
            <option value="filtered">Filtered Out</option>
          </select>
        </div>
        <div class="field">
          <label>Source</label>
          <select id="qSource" onchange="loadJobs(0)">
            <option value="all">All Sources</option>
          </select>
        </div>
        <div class="field">
          <label>Min CV Score (%)</label>
          <input id="qMinScore" class="input" type="number" min="0" max="100" value="0" />
        </div>
        <div class="field">
          <label>Sort By</label>
          <select id="qSort" onchange="loadJobs(0)">
            <option value="discovered_desc">Newest Discovered</option>
            <option value="score_desc">Highest CV Match %</option>
            <option value="published_desc">Published Date</option>
          </select>
        </div>
      </div>
      <div style="display:flex;justify-content:space-between;align-items:center;margin-top:12px;flex-wrap:wrap;gap:10px;">
        <label style="display:flex;align-items:center;gap:8px;cursor:pointer;">
          <input id="qRemote" type="checkbox" onchange="loadJobs(0)" />
          <span>Remote Only</span>
        </label>
        <div class="actions-row">
          <span id="jobsCountLabel" class="muted"></span>
          <button class="btn btn-primary btn-sm" onclick="loadJobs(0)">Apply Search</button>
        </div>
      </div>
    </div>

    <div class="card">
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Match</th>
              <th>Company &amp; Role</th>
              <th>Location</th>
              <th>Source</th>
              <th>Published</th>
              <th>Status</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody id="jobsBody"></tbody>
        </table>
      </div>
      <div style="display:flex;justify-content:space-between;align-items:center;margin-top:14px;">
        <button id="prevBtn" class="btn btn-sm" onclick="changePage(-1)">← Previous</button>
        <span id="pageLabel" class="muted">Page 1</span>
        <button id="nextBtn" class="btn btn-sm" onclick="changePage(1)">Next →</button>
      </div>
    </div>

    <div id="jobDrawerBackdrop" class="drawer-backdrop" onclick="if(event.target===this)closeJobDrawer()">
      <div class="drawer" id="jobDrawerContent"></div>
    </div>
    """

    script = """
    let currentOffset = 0;
    const pageSize = 40;
    let totalJobs = 0;

    async function loadJobs(offset = 0) {
      currentOffset = Math.max(0, offset);
      const params = new URLSearchParams({
        search: document.getElementById('qSearch').value,
        status: document.getElementById('qStatus').value,
        source: document.getElementById('qSource').value,
        min_score: document.getElementById('qMinScore').value || '0',
        remote_only: document.getElementById('qRemote').checked ? 'true' : 'false',
        sort_by: document.getElementById('qSort').value,
        limit: String(pageSize),
        offset: String(currentOffset),
      });
      const data = await apiFetch('/api/admin/jobs?' + params.toString());
      totalJobs = data.total || 0;

      const srcSelect = document.getElementById('qSource');
      if (srcSelect.options.length <= 1 && Array.isArray(data.sources)) {
        data.sources.forEach(s => {
          const opt = document.createElement('option');
          opt.value = s;
          opt.textContent = s;
          srcSelect.appendChild(opt);
        });
      }

      document.getElementById('jobsCountLabel').textContent = `${totalJobs} job(s) found`;
      document.getElementById('pageLabel').textContent = `Showing ${Math.min(totalJobs, currentOffset + 1)}–${Math.min(totalJobs, currentOffset + (data.items || []).length)} of ${totalJobs}`;
      document.getElementById('prevBtn').disabled = currentOffset === 0;
      document.getElementById('nextBtn').disabled = currentOffset + pageSize >= totalJobs;

      const body = document.getElementById('jobsBody');
      if (!data.items || !data.items.length) {
        body.innerHTML = '<tr><td colspan="7" class="muted">No jobs match the current query. Try adjusting filters or running a scrape.</td></tr>';
        return;
      }
      body.innerHTML = data.items.map(j => {
        const sc = Number(j.cv_match_score || 0);
        const scClass = sc >= 75 ? 'badge-green' : sc >= 40 ? 'badge-blue' : 'badge';
        const statusBadge = j.is_filtered_out
          ? `<span class="badge badge-red" title="${esc(j.filter_reason)}">Filtered</span>`
          : `<span class="badge badge-green">Matched</span>`;
        const skills = (j.matched_skills || []).slice(0, 4).map(s => `<span class="badge badge-blue">${esc(s)}</span>`).join(' ');
        const pub = esc((j.published_at || j.discovered_at || '').slice(0, 16).replace('T', ' '));
        return `
          <tr>
            <td><span class="badge ${scClass}">${sc.toFixed(1)}%</span></td>
            <td>
              <div style="font-weight:700;cursor:pointer;color:#93c5fd;" onclick="openJobDrawer(${j.id})">${esc(j.job_title)}</div>
              <div class="muted" style="font-size:0.8rem;">${esc(j.company_name)} ${j.salary ? '• ' + esc(j.salary) : ''}</div>
              <div class="pill-row" style="margin-top:4px;">${skills}</div>
            </td>
            <td>${esc(j.location || 'Poland')} ${j.is_remote ? '<span class="badge badge-purple">Remote</span>' : ''}</td>
            <td><span class="badge">${esc(j.source_name)}</span></td>
            <td class="muted">${pub}</td>
            <td>${statusBadge}</td>
            <td>
              <div class="actions-row">
                <button class="btn btn-sm" onclick="openJobDrawer(${j.id})">Inspect</button>
                <a class="btn btn-sm btn-primary" href="${esc(j.apply_url)}" target="_blank" rel="noopener">Apply ↗</a>
              </div>
            </td>
          </tr>`;
      }).join('');
    }

    function changePage(dir) {
      loadJobs(currentOffset + dir * pageSize);
    }

    async function openJobDrawer(jobId) {
      const j = await apiFetch('/api/jobs/' + jobId);
      const skillsHtml = (j.matched_skills || []).map(s => `<span class="badge badge-blue">${esc(s)}</span>`).join(' ') || '<span class="muted">None</span>';
      const copyPayload = [
        `${j.job_title} — ${j.company_name}`,
        `Location: ${j.location || 'Poland'}`,
        `Experience: ${j.experience_level || 'N/A'}`,
        `Salary: ${j.salary || 'N/A'}`,
        `Source: ${j.source_name}`,
        `Apply URL: ${j.apply_url}`,
        '----------------------------------------',
        j.description_text || ''
      ].join('\\n');

      window.__currentDrawerPayload = copyPayload;

      document.getElementById('jobDrawerContent').innerHTML = `
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:14px;">
          <span class="badge ${j.cv_match_score >= 75 ? 'badge-green' : 'badge-blue'}">CV Match: ${Number(j.cv_match_score).toFixed(1)}%</span>
          <button class="btn btn-sm" onclick="closeJobDrawer()">✕ Close</button>
        </div>
        <h2 style="margin:0 0 4px;">${esc(j.job_title)}</h2>
        <div style="color:#60a5fa;font-weight:600;margin-bottom:12px;">${esc(j.company_name)} • ${esc(j.location || 'Poland')}</div>
        ${j.is_filtered_out ? `<div class="badge badge-red" style="margin-bottom:12px;">Filtered out: ${esc(j.filter_reason)}</div>` : ''}
        <div class="pill-row" style="margin-bottom:14px;">${skillsHtml}</div>
        <div class="actions-row" style="margin-bottom:16px;">
          <button class="btn btn-primary btn-sm" onclick="copyText(window.__currentDrawerPayload)">📋 Copy Full Job Text</button>
          <a class="btn btn-sm" href="${esc(j.apply_url)}" target="_blank" rel="noopener">🔗 Apply Now</a>
          <button class="btn btn-success btn-sm" onclick="findReferralsForJob(${j.id}, this)">🤝 Find Referrals</button>
          <button class="btn btn-danger btn-sm" onclick="banCompany(${j.id})">🚫 Ban Company</button>
        </div>
        <div id="drawerReferralResult" style="margin-bottom:14px;"></div>
        <div class="kpi-label" style="margin-bottom:6px;">About this job</div>
        <div class="pre-box">${esc(j.description_text)}</div>
      `;
      document.getElementById('jobDrawerBackdrop').classList.add('open');
    }

    function closeJobDrawer() {
      document.getElementById('jobDrawerBackdrop').classList.remove('open');
    }

    async function findReferralsForJob(jobId, btn) {
      btn.disabled = true;
      try {
        const res = await apiFetch(`/api/admin/jobs/${jobId}/find-referrals`, { method: 'POST' });
        const box = document.getElementById('drawerReferralResult');
        if (!res.targets || !res.targets.length) {
          box.innerHTML = `<div class="badge badge-amber">${esc(res.note || 'No new unique profiles found (check SERPER_API_KEY).')}</div>`;
        } else {
          box.innerHTML = `<div class="card" style="margin:0;padding:12px;">
            <div style="font-weight:700;margin-bottom:8px;">Found ${res.targets.length} New Referral Targets:</div>
            ${res.targets.map(t => `<div style="margin-bottom:6px;"><span class="badge badge-purple">${esc(t.tier)}</span> <a href="${esc(t.linkedin_url)}" target="_blank">${esc(t.full_name)}</a> — <span class="muted">${esc(t.headline)}</span></div>`).join('')}
            <a href="/admin/referrals" class="btn btn-sm btn-primary" style="margin-top:8px;">Open Referrals Page →</a>
          </div>`;
        }
        showToast(`Referral search finished (${(res.targets || []).length} added)`);
      } catch (e) { showToast(e.message, 'err'); } finally { btn.disabled = false; }
    }

    async function banCompany(jobId) {
      const res = await apiFetch(`/api/admin/jobs/${jobId}/ban-company`, { method: 'POST' });
      showToast(`Blacklisted ${res.company}`);
      closeJobDrawer();
      loadJobs(currentOffset);
    }

    window.onAdminRefresh = () => loadJobs(currentOffset);
    loadJobs(0);
    """
    return render_admin_shell(
        active_tab="jobs",
        page_title="Jobs Explorer",
        telegram_connected=telegram_connected,
        body_html=body,
        page_script=script,
    )


# ----------------------------------------------------------------------
# Page 3: Filters, CV & Blacklist (/admin/filters)
# ----------------------------------------------------------------------


def render_filters_page(telegram_connected: bool) -> str:
    body = """
    <div class="topbar">
      <div>
        <h1>Filters, CV &amp; Blacklist Builder</h1>
        <div class="subtitle">Create custom filter presets, edit rules, upload your CV, and immediately match jobs + discover referrals</div>
      </div>
      <div class="actions-row">
        <button class="btn btn-success" onclick="saveAndMatch(true)">💾 Save, Match Jobs &amp; Find Referrals</button>
      </div>
    </div>

    <div class="grid-2">
      <div class="card">
        <div class="card-title">
          <span>Active Filter Configuration</span>
          <span class="badge badge-blue">Synced with Bot &amp; Scheduler</span>
        </div>
        <div class="form-grid" style="margin-bottom:12px;">
          <div class="field">
            <label>Minimum CV Match Score (%)</label>
            <input id="fMinScore" class="input" type="number" min="0" max="100" step="1" />
          </div>
          <div class="field">
            <label>Include Keywords (comma-separated)</label>
            <input id="fInclude" class="input" placeholder="e.g. Python, FastAPI, Kubernetes" />
          </div>
          <div class="field">
            <label>Exclude Keywords (comma-separated)</label>
            <input id="fExclude" class="input" placeholder="e.g. PHP, WordPress, SAP" />
          </div>
        </div>

        <div class="field" style="margin-bottom:12px;">
          <label>Allowed Experience Levels (leave all unchecked for any)</label>
          <div class="pill-row" id="expCheckboxes">
            <label class="badge" style="cursor:pointer;"><input type="checkbox" value="intern" /> Intern</label>
            <label class="badge" style="cursor:pointer;"><input type="checkbox" value="junior" /> Junior</label>
            <label class="badge" style="cursor:pointer;"><input type="checkbox" value="mid" /> Mid</label>
            <label class="badge" style="cursor:pointer;"><input type="checkbox" value="senior" /> Senior</label>
            <label class="badge" style="cursor:pointer;"><input type="checkbox" value="lead" /> Lead</label>
            <label class="badge" style="cursor:pointer;"><input type="checkbox" value="principal" /> Principal</label>
          </div>
        </div>

        <div style="display:flex;flex-direction:column;gap:8px;margin-bottom:14px;">
          <label class="switch-row"><span>🌍 Remote Only</span><input id="fRemoteOnly" type="checkbox" /></label>
          <label class="switch-row"><span>🇬🇧 English-Language Postings Only</span><input id="fEnglishOnly" type="checkbox" /></label>
          <label class="switch-row"><span>🇵🇱 Block Jobs Requiring Polish Language</span><input id="fBlockPolish" type="checkbox" /></label>
          <label class="switch-row"><span>⏸ Pause Telegram Notifications</span><input id="fPaused" type="checkbox" /></label>
        </div>

        <div class="actions-row">
          <button class="btn btn-primary" onclick="saveAndMatch(false)">Save Active Filter</button>
          <button class="btn btn-success" onclick="saveAndMatch(true)">Save &amp; Re-match + Find Referrals</button>
        </div>
      </div>

      <div class="card">
        <div class="card-title">
          <span>Saved Custom Filter Presets (Yeni Filtr Yarat)</span>
        </div>
        <div style="display:flex;gap:8px;margin-bottom:10px;">
          <input id="presetName" class="input" placeholder="New Filter Name (e.g. Senior Python Remote)" />
          <button class="btn btn-primary" onclick="createPreset()">+ Create &amp; Match</button>
        </div>
        <label style="display:flex;align-items:center;gap:8px;margin-bottom:14px;font-size:0.82rem;color:var(--muted);">
          <input id="presetRunScan" type="checkbox" checked />
          <span>Also run live scrape &amp; referral discovery for matching jobs after activating</span>
        </label>
        <div id="presetsList" style="display:flex;flex-direction:column;gap:8px;"></div>
      </div>
    </div>

    <div class="grid-2">
      <div class="card">
        <div class="card-title">
          <span>CV Profile &amp; Skill Matching</span>
          <span id="cvMeta" class="badge badge-purple"></span>
        </div>
        <div class="field" style="margin-bottom:10px;">
          <label>Your Skills (comma-separated)</label>
          <textarea id="cvSkillsInput" rows="3" class="input"></textarea>
        </div>
        <div class="actions-row" style="margin-bottom:14px;">
          <button class="btn btn-primary btn-sm" onclick="updateCvSkills()">Save Skills &amp; Re-score Jobs</button>
          <label class="btn btn-sm" style="cursor:pointer;">
            📄 Upload CV (.pdf / .txt / .json)
            <input id="cvFileInput" type="file" accept=".pdf,.txt,.md,.json" style="display:none;" onchange="uploadCvFile(this)" />
          </label>
        </div>
        <div id="cvPills" class="pill-row"></div>
      </div>

      <div class="card">
        <div class="card-title"><span>Blacklist Rules</span></div>
        <div class="form-grid" style="margin-bottom:10px;">
          <div class="field">
            <label>Rule Type</label>
            <select id="blType">
              <option value="company">Company</option>
              <option value="keyword">Keyword</option>
              <option value="title">Job Title</option>
              <option value="location">Location</option>
              <option value="domain">URL Domain</option>
            </select>
          </div>
          <div class="field">
            <label>Pattern</label>
            <input id="blPattern" class="input" placeholder="e.g. SpamCorp or \\bPHP\\b" />
          </div>
          <div class="field">
            <label>Reason</label>
            <input id="blReason" class="input" placeholder="Optional note" />
          </div>
        </div>
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:12px;">
          <label style="display:flex;align-items:center;gap:8px;"><input id="blRegex" type="checkbox" /> <span>Use Regex</span></label>
          <button class="btn btn-danger btn-sm" onclick="addBlacklistRule()">+ Add Blacklist Rule</button>
        </div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Type</th><th>Pattern</th><th>Reason</th><th></th></tr></thead>
            <tbody id="blBody"></tbody>
          </table>
        </div>
      </div>
    </div>
    """

    script = """
    function readFormFilters() {
      const exp = Array.from(document.querySelectorAll('#expCheckboxes input:checked')).map(el => el.value);
      const splitCsv = (v) => v.split(',').map(x => x.trim()).filter(Boolean);
      return {
        min_cv_score: Number(document.getElementById('fMinScore').value || 0),
        include_keywords: splitCsv(document.getElementById('fInclude').value),
        exclude_keywords: splitCsv(document.getElementById('fExclude').value),
        experience_levels: exp,
        remote_only: document.getElementById('fRemoteOnly').checked,
        english_only: document.getElementById('fEnglishOnly').checked,
        block_polish_required: document.getElementById('fBlockPolish').checked,
        alerts_paused: document.getElementById('fPaused').checked,
      };
    }

    async function loadFiltersPage() {
      const [fltData, cvData, blData] = await Promise.all([
        apiFetch('/api/admin/filters'),
        apiFetch('/api/admin/cv'),
        apiFetch('/api/admin/blacklist'),
      ]);
      const f = fltData.filters || {};
      document.getElementById('fMinScore').value = f.min_cv_score ?? 25;
      document.getElementById('fInclude').value = (f.include_keywords || []).join(', ');
      document.getElementById('fExclude').value = (f.exclude_keywords || []).join(', ');
      document.getElementById('fRemoteOnly').checked = !!f.remote_only;
      document.getElementById('fEnglishOnly').checked = f.english_only !== false;
      document.getElementById('fBlockPolish').checked = f.block_polish_required !== false;
      document.getElementById('fPaused').checked = !!f.alerts_paused;

      const selectedExp = new Set((f.experience_levels || []).map(x => x.toLowerCase()));
      document.querySelectorAll('#expCheckboxes input').forEach(cb => {
        cb.checked = selectedExp.has(cb.value);
      });

      const presets = fltData.presets || [];
      document.getElementById('presetsList').innerHTML = presets.length
        ? presets.map(p => {
            const cfg = p.config || {};
            return `
              <div class="switch-row" style="gap:10px;">
                <div>
                  <div style="font-weight:700;">${esc(p.name)} ${p.is_active ? '<span class="badge badge-green">ACTIVE</span>' : ''}</div>
                  <div class="muted" style="font-size:0.77rem;">
                    Min: ${cfg.min_cv_score ?? 0}% • Include: ${esc((cfg.include_keywords || []).join(', ') || 'Any')} • Remote: ${cfg.remote_only ? 'Yes' : 'No'}
                  </div>
                </div>
                <div class="actions-row">
                  <button class="btn btn-sm btn-primary" onclick="activatePreset(${p.id}, this)">Activate &amp; Match</button>
                  <button class="btn btn-sm btn-danger" onclick="deletePreset(${p.id})">🗑</button>
                </div>
              </div>`;
          }).join('')
        : '<div class="muted">No saved filter presets yet. Create one above!</div>';

      document.getElementById('cvMeta').textContent = `${(cvData.roles || []).join(', ') || 'software'} • ${cvData.seniority || 'mid'}`;
      document.getElementById('cvSkillsInput').value = (cvData.skills || []).join(', ');
      document.getElementById('cvPills').innerHTML = (cvData.skills || []).map(s => `<span class="badge badge-blue">${esc(s)}</span>`).join('');

      const rules = blData.rules || [];
      document.getElementById('blBody').innerHTML = rules.length
        ? rules.map(r => `
            <tr>
              <td><span class="badge">${esc(r.rule_type)}${r.is_regex ? ' (regex)' : ''}</span></td>
              <td><code>${esc(r.pattern)}</code></td>
              <td class="muted">${esc(r.reason || '')}</td>
              <td><button class="btn btn-sm btn-danger" onclick="deleteBlacklistRule(${r.id})">✕</button></td>
            </tr>`).join('')
        : '<tr><td colspan="4" class="muted">No active blacklist rules.</td></tr>';
    }

    async function saveAndMatch(reeval) {
      const payload = readFormFilters();
      await apiFetch('/api/admin/filters', { method: 'PUT', body: JSON.stringify(payload) });
      if (reeval) {
        showToast('Filter saved. Re-evaluating jobs & finding referrals...');
        const res = await apiFetch('/api/admin/filters/reevaluate', {
          method: 'POST',
          body: JSON.stringify({ discover_referrals: true }),
        });
        showToast(`Matched ${res.matched} jobs, +${res.referrals_added} new referrals!`);
      } else {
        showToast('Active filter saved!');
      }
      loadFiltersPage();
    }

    async function createPreset() {
      const name = document.getElementById('presetName').value.trim();
      if (!name) { showToast('Enter a filter preset name first.', 'err'); return; }
      const runScan = document.getElementById('presetRunScan').checked;
      showToast('Creating filter preset & matching jobs...');
      const res = await apiFetch('/api/admin/filters/presets', {
        method: 'POST',
        body: JSON.stringify({
          name,
          config: readFormFilters(),
          activate: true,
          reevaluate: true,
          run_scan: runScan,
        }),
      });
      document.getElementById('presetName').value = '';
      showToast(`Filter "${name}" active! Matched: ${res.reeval?.matched ?? 0}, Referrals added: ${res.reeval?.referrals_added ?? 0}`);
      loadFiltersPage();
    }

    async function activatePreset(id, btn) {
      btn.disabled = true;
      showToast('Activating filter preset & matching jobs...');
      try {
        const res = await apiFetch(`/api/admin/filters/presets/${id}/activate`, {
          method: 'POST',
          body: JSON.stringify({ reevaluate: true, discover_referrals: true }),
        });
        showToast(`Preset activated! Matched ${res.reeval?.matched ?? 0} jobs, +${res.reeval?.referrals_added ?? 0} referrals.`);
        loadFiltersPage();
      } catch (e) { showToast(e.message, 'err'); } finally { btn.disabled = false; }
    }

    async function deletePreset(id) {
      await apiFetch(`/api/admin/filters/presets/${id}`, { method: 'DELETE' });
      showToast('Preset deleted.');
      loadFiltersPage();
    }

    async function updateCvSkills() {
      const raw = document.getElementById('cvSkillsInput').value;
      const skills = raw.split(',').map(x => x.trim()).filter(Boolean);
      const res = await apiFetch('/api/admin/cv/skills', { method: 'POST', body: JSON.stringify({ skills, reevaluate: true }) });
      showToast(`Updated ${res.skills.length} skills & re-scored ${res.reeval?.total_evaluated ?? 0} jobs`);
      loadFiltersPage();
    }

    async function uploadCvFile(input) {
      const file = input.files[0];
      if (!file) return;
      const reader = new FileReader();
      reader.onload = async () => {
        const b64 = String(reader.result).split(',')[1] || '';
        const res = await apiFetch('/api/admin/cv/upload', {
          method: 'POST',
          body: JSON.stringify({ filename: file.name, content_base64: b64, reevaluate: true }),
        });
        showToast(`Loaded CV (${res.skills.length} skills) & re-scored jobs!`);
        loadFiltersPage();
      };
      reader.readAsDataURL(file);
    }

    async function addBlacklistRule() {
      const pattern = document.getElementById('blPattern').value.trim();
      if (!pattern) { showToast('Enter a pattern', 'err'); return; }
      await apiFetch('/api/admin/blacklist', {
        method: 'POST',
        body: JSON.stringify({
          rule_type: document.getElementById('blType').value,
          pattern,
          is_regex: document.getElementById('blRegex').checked,
          reason: document.getElementById('blReason').value.trim(),
        }),
      });
      document.getElementById('blPattern').value = '';
      showToast('Blacklist rule added');
      loadFiltersPage();
    }

    async function deleteBlacklistRule(id) {
      await apiFetch(`/api/admin/blacklist/${id}`, { method: 'DELETE' });
      showToast('Rule removed');
      loadFiltersPage();
    }

    window.onAdminRefresh = loadFiltersPage;
    loadFiltersPage();
    """
    return render_admin_shell(
        active_tab="filters",
        page_title="Filters, CV & Blacklist",
        telegram_connected=telegram_connected,
        body_html=body,
        page_script=script,
    )


# ----------------------------------------------------------------------
# Page 4: Referrals & Outreach (/admin/referrals)
# ----------------------------------------------------------------------


def render_referrals_page(telegram_connected: bool) -> str:
    body = """
    <div class="topbar">
      <div>
        <h1>LinkedIn Referrals &amp; Outreach</h1>
        <div class="subtitle">Manage cascading Google X-Ray discovered peers, edit spintax DMs, and queue for Chrome CDP auto-connect</div>
      </div>
      <div class="actions-row">
        <button class="btn btn-success" onclick="bulkStatus('discovered', 'queued')">✅ Queue All Discovered</button>
        <button class="btn btn-danger" onclick="bulkStatus('discovered', 'skipped')">❌ Skip All Discovered</button>
      </div>
    </div>

    <div class="card">
      <div id="capBanner" style="display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:12px;">
        <div class="muted">Loading outreach limits...</div>
      </div>
    </div>

    <div class="card">
      <div class="card-title"><span>Manual X-Ray Referral Discovery (Serper.dev)</span></div>
      <div class="form-grid">
        <div class="field"><label>Company Name *</label><input id="mCompany" class="input" placeholder="e.g. UBS, Google, EPAM" /></div>
        <div class="field"><label>Job Title *</label><input id="mTitle" class="input" placeholder="e.g. Senior Python Engineer" /></div>
        <div class="field"><label>Location</label><input id="mLoc" class="input" value="Kraków" /></div>
        <div class="field"><label>Job URL *</label><input id="mUrl" class="input" placeholder="https://..." /></div>
        <div class="field"><label>Job ID</label><input id="mJobId" class="input" placeholder="Optional (e.g. 12345)" /></div>
      </div>
      <div style="margin-top:12px;">
        <button class="btn btn-primary btn-sm" onclick="manualDiscover(this)">🔍 Search 5 Priority Tiers Now</button>
      </div>
    </div>

    <div class="card">
      <div style="display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:10px;margin-bottom:12px;">
        <div class="tabs" id="refTabs">
          <button class="tab-btn active" data-st="all" onclick="setRefTab('all', this)">All</button>
          <button class="tab-btn" data-st="discovered" onclick="setRefTab('discovered', this)">Discovered</button>
          <button class="tab-btn" data-st="queued" onclick="setRefTab('queued', this)">Queued</button>
          <button class="tab-btn" data-st="connect_sent" onclick="setRefTab('connect_sent', this)">Connect Sent</button>
          <button class="tab-btn" data-st="connected" onclick="setRefTab('connected', this)">Connected</button>
          <button class="tab-btn" data-st="dm_sent" onclick="setRefTab('dm_sent', this)">DM Sent</button>
          <button class="tab-btn" data-st="skipped" onclick="setRefTab('skipped', this)">Skipped</button>
        </div>
        <input id="refSearch" class="input" style="max-width:260px;" placeholder="Search person, company, tier..." onkeydown="if(event.key==='Enter')loadReferrals()" />
      </div>
      <div id="referralsList" style="display:flex;flex-direction:column;gap:12px;"></div>
    </div>
    """

    script = """
    let currentRefStatus = 'all';

    function setRefTab(st, btn) {
      currentRefStatus = st;
      document.querySelectorAll('#refTabs .tab-btn').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      loadReferrals();
    }

    async function loadReferrals() {
      const params = new URLSearchParams({
        status: currentRefStatus,
        search: document.getElementById('refSearch').value,
        limit: '100',
      });
      const data = await apiFetch('/api/admin/referrals?' + params.toString());
      const caps = data.outreach_caps || {};
      const stats = data.stats || {};

      document.getElementById('capBanner').innerHTML = `
        <div>
          <div style="font-weight:700;">Local Chrome CDP Outreach Guard (${caps.active_hours ? '<span style="color:var(--success)">ACTIVE HOURS</span>' : '<span style="color:var(--warning)">OUTSIDE HOURS (Mon-Fri 09:30–18:30 Warsaw)</span>'})</div>
          <div class="muted" style="font-size:0.8rem;">Run <code>start_chrome_debug.bat</code> then <code>python outreach_worker.py</code> locally on Windows.</div>
        </div>
        <div class="actions-row">
          <span class="badge badge-blue">Connects 24h: ${caps.connects_24h ?? 0} / ${caps.max_connects ?? 15}</span>
          <span class="badge badge-green">DMs 24h: ${caps.dms_24h ?? 0} / ${caps.max_dms ?? 25}</span>
          <span class="badge">Queued: ${stats.queued ?? 0}</span>
        </div>
      `;

      const list = document.getElementById('referralsList');
      if (!data.items || !data.items.length) {
        list.innerHTML = '<div class="muted">No referral targets in this view yet.</div>';
        return;
      }

      list.innerHTML = data.items.map(r => {
        const badgeCls = r.status === 'dm_sent' || r.status === 'connected'
          ? 'badge-green'
          : r.status === 'queued' || r.status === 'connect_sent'
            ? 'badge-blue'
            : r.status === 'skipped' || r.status === 'failed'
              ? 'badge-red'
              : 'badge-amber';
        return `
          <div class="card" style="margin:0;background:rgba(11,17,32,0.55);">
            <div style="display:flex;flex-wrap:wrap;justify-content:space-between;gap:10px;margin-bottom:8px;">
              <div>
                <span class="badge badge-purple">${esc(r.tier)}</span>
                <a href="${esc(r.linkedin_url)}" target="_blank" style="font-weight:700;font-size:0.98rem;margin-left:6px;">${esc(r.full_name || 'LinkedIn Member')} ↗</a>
                <div class="muted" style="font-size:0.82rem;margin-top:2px;">${esc(r.headline || '')}</div>
                <div style="font-size:0.82rem;margin-top:4px;">
                  Target Role: <a href="${esc(r.job_url)}" target="_blank">${esc(r.job_title)}</a> at <b>${esc(r.company_name)}</b> (ID: <code>${esc(r.job_id)}</code>)
                </div>
              </div>
              <div style="display:flex;flex-direction:column;align-items:flex-end;gap:6px;">
                <span class="badge ${badgeCls}">${esc(r.status)}</span>
                <div class="actions-row">
                  ${r.status !== 'queued' ? `<button class="btn btn-sm btn-success" onclick="setSingleStatus(${r.id}, 'queued')">✅ Queue</button>` : ''}
                  ${r.status !== 'skipped' ? `<button class="btn btn-sm btn-danger" onclick="setSingleStatus(${r.id}, 'skipped')">❌ Skip</button>` : ''}
                </div>
              </div>
            </div>
            <div style="display:flex;gap:8px;align-items:flex-start;">
              <textarea id="dm_${r.id}" rows="2" class="input">${esc(r.message_text || '')}</textarea>
              <div style="display:flex;flex-direction:column;gap:6px;min-width:110px;">
                <button class="btn btn-sm btn-primary" onclick="saveDm(${r.id})">💾 Save DM</button>
                <button class="btn btn-sm" onclick="copyText(document.getElementById('dm_${r.id}').value)">📋 Copy</button>
              </div>
            </div>
          </div>`;
      }).join('');
    }

    async function setSingleStatus(id, status) {
      await apiFetch('/api/admin/referrals/' + id, { method: 'PATCH', body: JSON.stringify({ status }) });
      showToast(`Target #${id} -> ${status}`);
      loadReferrals();
    }

    async function saveDm(id) {
      const message_text = document.getElementById('dm_' + id).value;
      await apiFetch('/api/admin/referrals/' + id, { method: 'PATCH', body: JSON.stringify({ message_text }) });
      showToast('DM message updated!');
    }

    async function bulkStatus(from_status, to_status) {
      const res = await apiFetch('/api/admin/referrals/bulk-status', {
        method: 'POST',
        body: JSON.stringify({ from_status, to_status }),
      });
      showToast(`Updated ${res.updated} target(s) -> ${to_status}`);
      loadReferrals();
    }

    async function manualDiscover(btn) {
      const company_name = document.getElementById('mCompany').value.trim();
      const job_title = document.getElementById('mTitle').value.trim();
      const location = document.getElementById('mLoc').value.trim() || 'Kraków';
      const job_url = document.getElementById('mUrl').value.trim();
      const job_id = document.getElementById('mJobId').value.trim();
      if (!company_name || !job_title || !job_url) {
        showToast('Company, Job Title, and Job URL are required.', 'err');
        return;
      }
      btn.disabled = true;
      try {
        const res = await apiFetch('/api/admin/referrals/discover', {
          method: 'POST',
          body: JSON.stringify({ company_name, job_title, location, job_url, job_id }),
        });
        showToast(res.note || `Added ${(res.targets || []).length} referral target(s)!`);
        loadReferrals();
      } catch (e) { showToast(e.message, 'err'); } finally { btn.disabled = false; }
    }

    window.onAdminRefresh = loadReferrals;
    loadReferrals();
    """
    return render_admin_shell(
        active_tab="referrals",
        page_title="Referrals & Outreach",
        telegram_connected=telegram_connected,
        body_html=body,
        page_script=script,
    )


# ----------------------------------------------------------------------
# Page 5: Companies & ATS (/admin/companies)
# ----------------------------------------------------------------------


def render_companies_page(telegram_connected: bool) -> str:
    body = """
    <div class="topbar">
      <div>
        <h1>Companies &amp; ATS Directory</h1>
        <div class="subtitle">Manage 1,000–10,000+ tracked companies in Poland, bulk import CSV/JSON, and trigger ATS probing</div>
      </div>
      <div class="actions-row">
        <button class="btn btn-primary" onclick="triggerQuickSeed(this)">🌱 Seed From Boards</button>
        <button class="btn" onclick="probeAtsNow(this)">🔎 Probe Unmapped ATS</button>
      </div>
    </div>

    <div class="grid-2">
      <div class="card">
        <div class="card-title"><span>Add Single Company</span></div>
        <div class="form-grid" style="margin-bottom:10px;">
          <div class="field"><label>Name *</label><input id="cName" class="input" placeholder="e.g. Allegro" /></div>
          <div class="field"><label>Domain</label><input id="cDomain" class="input" placeholder="allegro.pl" /></div>
          <div class="field">
            <label>ATS Type</label>
            <select id="cAts">
              <option value="generic">generic (auto-detect)</option>
              <option value="greenhouse">greenhouse</option>
              <option value="lever">lever</option>
              <option value="smartrecruiters">smartrecruiters</option>
              <option value="ashby">ashby</option>
              <option value="workday">workday</option>
              <option value="teamtailor">teamtailor</option>
              <option value="traffit">traffit</option>
              <option value="erecruiter">erecruiter</option>
              <option value="recruitee">recruitee</option>
            </select>
          </div>
          <div class="field"><label>ATS Slug</label><input id="cSlug" class="input" placeholder="e.g. allegro" /></div>
          <div class="field"><label>Career URL</label><input id="cUrl" class="input" placeholder="https://..." /></div>
        </div>
        <button class="btn btn-primary btn-sm" onclick="addCompany()">+ Add / Update Company</button>
      </div>

      <div class="card">
        <div class="card-title"><span>Bulk Import (JSON Array or CSV)</span></div>
        <textarea id="bulkPayload" rows="4" class="input" placeholder='name,domain,ats_type,ats_slug,career_url&#10;Docplanner,docplanner.com,greenhouse,docplanner,'></textarea>
        <div style="margin-top:10px;">
          <button class="btn btn-success btn-sm" onclick="bulkImportCompanies()">📥 Import Companies</button>
        </div>
      </div>
    </div>

    <div class="card">
      <div style="display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin-bottom:12px;">
        <input id="coSearch" class="input" style="max-width:280px;" placeholder="Search company, domain, slug..." onkeydown="if(event.key==='Enter')loadCompanies(0)" />
        <select id="coAts" class="input" style="max-width:190px;" onchange="loadCompanies(0)">
          <option value="all">All ATS Types</option>
          <option value="greenhouse">greenhouse</option>
          <option value="lever">lever</option>
          <option value="smartrecruiters">smartrecruiters</option>
          <option value="ashby">ashby</option>
          <option value="workday">workday</option>
          <option value="teamtailor">teamtailor</option>
          <option value="traffit">traffit</option>
          <option value="erecruiter">erecruiter</option>
          <option value="recruitee">recruitee</option>
          <option value="generic">generic</option>
        </select>
        <label style="display:flex;align-items:center;gap:6px;"><input id="coActiveOnly" type="checkbox" onchange="loadCompanies(0)" /> Active Only</label>
        <button class="btn btn-sm btn-primary" onclick="loadCompanies(0)">Search</button>
        <span id="coTotalLabel" class="muted" style="margin-left:auto;"></span>
      </div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Company</th><th>ATS</th><th>Slug / Career URL</th><th>Jobs Found</th><th>Errors</th><th>Status</th><th></th></tr></thead>
          <tbody id="coBody"></tbody>
        </table>
      </div>
      <div style="display:flex;justify-content:space-between;align-items:center;margin-top:12px;">
        <button id="coPrev" class="btn btn-sm" onclick="loadCompanies(coOffset - 50)">← Previous</button>
        <button id="coNext" class="btn btn-sm" onclick="loadCompanies(coOffset + 50)">Next →</button>
      </div>
    </div>
    """

    script = """
    let coOffset = 0;
    const coLimit = 50;

    async function loadCompanies(offset = 0) {
      coOffset = Math.max(0, offset);
      const params = new URLSearchParams({
        search: document.getElementById('coSearch').value,
        ats_type: document.getElementById('coAts').value,
        active_only: document.getElementById('coActiveOnly').checked ? 'true' : 'false',
        limit: String(coLimit),
        offset: String(coOffset),
      });
      const data = await apiFetch('/api/admin/companies?' + params.toString());
      document.getElementById('coTotalLabel').textContent = `${data.total ?? 0} companies`;
      document.getElementById('coPrev').disabled = coOffset === 0;
      document.getElementById('coNext').disabled = coOffset + coLimit >= (data.total || 0);

      document.getElementById('coBody').innerHTML = (data.items || []).map(c => `
        <tr>
          <td><b>${esc(c.name)}</b><div class="muted" style="font-size:0.78rem;">${esc(c.domain)}</div></td>
          <td><span class="badge badge-blue">${esc(c.ats_type)}</span></td>
          <td style="max-width:280px;word-break:break-all;"><code>${esc(c.ats_slug || c.career_url || '-')}</code></td>
          <td>${c.jobs_found_total}</td>
          <td>${c.error_count}</td>
          <td><span class="badge ${c.is_active ? 'badge-green' : 'badge-red'}">${c.is_active ? 'Active' : 'Disabled'}</span></td>
          <td><button class="btn btn-sm" onclick="toggleCompany(${c.id}, ${!c.is_active})">${c.is_active ? 'Disable' : 'Enable'}</button></td>
        </tr>`).join('') || '<tr><td colspan="7" class="muted">No companies found.</td></tr>';
    }

    async function addCompany() {
      const name = document.getElementById('cName').value.trim();
      if (!name) { showToast('Company name required', 'err'); return; }
      await apiFetch('/api/admin/companies', {
        method: 'POST',
        body: JSON.stringify({
          name,
          domain: document.getElementById('cDomain').value.trim(),
          ats_type: document.getElementById('cAts').value,
          ats_slug: document.getElementById('cSlug').value.trim(),
          career_url: document.getElementById('cUrl').value.trim(),
        }),
      });
      document.getElementById('cName').value = '';
      showToast('Company saved!');
      loadCompanies(0);
    }

    async function bulkImportCompanies() {
      const raw = document.getElementById('bulkPayload').value.trim();
      if (!raw) return;
      const res = await apiFetch('/api/admin/companies/import', { method: 'POST', body: JSON.stringify({ payload: raw }) });
      showToast(`Imported ${res.imported} companies!`);
      document.getElementById('bulkPayload').value = '';
      loadCompanies(0);
    }

    async function toggleCompany(id, is_active) {
      await apiFetch(`/api/admin/companies/${id}`, { method: 'PATCH', body: JSON.stringify({ is_active }) });
      loadCompanies(coOffset);
    }

    async function probeAtsNow(btn) {
      btn.disabled = true;
      try {
        const res = await apiFetch('/api/admin/actions/probe-ats', { method: 'POST' });
        showToast(`Mapped ${res.probed ?? 0} companies to ATS APIs`);
        loadCompanies(coOffset);
      } finally { btn.disabled = false; }
    }

    window.onAdminRefresh = () => loadCompanies(coOffset);
    loadCompanies(0);
    """
    return render_admin_shell(
        active_tab="companies",
        page_title="Companies & ATS",
        telegram_connected=telegram_connected,
        body_html=body,
        page_script=script,
    )
