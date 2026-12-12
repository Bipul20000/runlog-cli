let runs = [];
let selectedRunId = null;
let currentView = "incident";

const runsList = document.getElementById("runs-list");
const viewContent = document.getElementById("view-content");
const searchInput = document.getElementById("run-search");

async function fetchJson(url) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

function renderRuns() {
  const q = (searchInput.value || "").toLowerCase();
  const filtered = runs.filter(r => r.name.toLowerCase().includes(q) || String(r.id).includes(q));
  if (!filtered.length) {
    runsList.innerHTML = `<li class="empty">No runs yet.</li>`;
    return;
  }
  runsList.innerHTML = filtered.map(r => `
    <li class="run-item ${r.id === selectedRunId ? "active" : ""}" data-id="${r.id}">
      <div><span class="status-${r.status}">●</span> #${r.id} <strong>${r.name}</strong></div>
      <div style="color:var(--muted);font-size:11px">${r.status}</div>
    </li>
  `).join("");
  runsList.querySelectorAll(".run-item").forEach(el => {
    el.addEventListener("click", () => {
      selectedRunId = Number(el.dataset.id);
      renderRuns();
      renderView();
    });
  });
}

async function renderView() {
  if (!selectedRunId && !["ports", "stats", "plugins", "settings"].includes(currentView)) {
    viewContent.innerHTML = `<div class="empty">Select a run or run <code>bb run -- &lt;cmd&gt;</code></div>`;
    return;
  }
  if (currentView === "incident") {
    const data = await fetchJson(`/api/runs/${selectedRunId}/report`);
    const rep = data.report || {};
    viewContent.innerHTML = `
      <div class="banner"><strong>${rep.verdict || "Run summary"}</strong></div>
      <pre style="white-space:pre-wrap">${data.report_md || ""}</pre>
    `;
  } else if (currentView === "timeline") {
    const events = await fetchJson(`/api/runs/${selectedRunId}/events?limit=1000`);
    viewContent.innerHTML = events.map(e => `
      <div class="event-row lvl-${e.level}">
        <span>${new Date(e.ts_ns / 1e6).toISOString().slice(11, 23)}</span>
        <span>${e.source}</span>
        <span>${e.level.toUpperCase()}</span>
        <span>${e.message}</span>
      </div>
    `).join("") || `<div class="empty">No events</div>`;
  } else if (currentView === "changes") {
    const diff = await fetchJson(`/api/runs/${selectedRunId}/diff`);
    const rows = (diff.changes || []).map(c => `<tr><td>${c.risk}</td><td>${c.category}</td><td>${c.detail}</td></tr>`).join("");
    viewContent.innerHTML = rows ? `<table><tr><th>Risk</th><th>Category</th><th>Detail</th></tr>${rows}</table>` : `<div class="empty">${diff.note || "No changes"}</div>`;
  } else if (currentView === "resources") {
    const samples = await fetchJson(`/api/runs/${selectedRunId}/resources`);
    const rows = samples.map(s => `<tr><td>${s.pid}</td><td>${s.cpu_pct.toFixed(1)}%</td><td>${(s.rss_bytes / 1048576).toFixed(1)} MB</td><td>${s.threads}</td></tr>`).join("");
    viewContent.innerHTML = rows ? `<table><tr><th>PID</th><th>CPU</th><th>RSS</th><th>Threads</th></tr>${rows}</table>` : `<div class="empty">No resource samples</div>`;
  } else if (currentView === "ports") {
    const ports = await fetchJson("/api/ports");
    const rows = ports.map(p => `<tr><td>${p.port}</td><td>${p.proc}</td><td>${p.pid}</td><td><button class="kill-btn" data-port="${p.port}">Kill</button></td></tr>`).join("");
    viewContent.innerHTML = `<h3>Listening Ports</h3><table><tr><th>Port</th><th>Process</th><th>PID</th><th>Action</th></tr>${rows}</table>`;
    viewContent.querySelectorAll(".kill-btn").forEach(btn => {
      btn.addEventListener("click", async () => {
        const port = btn.dataset.port;
        if (!confirm(`Send SIGTERM to process on port ${port}?`)) return;
        await fetch(`/api/ports/${port}/kill`, { method: "POST" });
        renderView();
      });
    });
  } else {
    viewContent.innerHTML = `<div class="empty">View: ${currentView}</div>`;
  }
}

document.querySelectorAll(".tab").forEach(btn => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach(b => b.classList.remove("active"));
    btn.classList.add("active");
    currentView = btn.dataset.view;
    renderView();
  });
});

searchInput.addEventListener("input", renderRuns);

document.addEventListener("keydown", e => {
  if (e.key === "/" && document.activeElement !== searchInput) {
    e.preventDefault();
    searchInput.focus();
  }
});

async function init() {
  runs = await fetchJson("/api/runs?limit=50");
  if (runs.length) selectedRunId = runs[0].id;
  renderRuns();
  renderView();
  const sse = new EventSource("/api/stream");
  sse.addEventListener("run_update", async () => {
    runs = await fetchJson("/api/runs?limit=50");
    renderRuns();
  });
}

init();
