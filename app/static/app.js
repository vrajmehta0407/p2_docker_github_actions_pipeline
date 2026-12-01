/* Shipyard Multi-Page Control Plane Frontend */
(() => {
  const state = {
    path: window.location.pathname || "/",
    search: "",
    boardFilter: "all",
    compactBoard: false,
    pinnedIds: JSON.parse(localStorage.getItem("shipyard_pins") || "[]"),
    selectedRunId: null,
    compareRunA: null,
    compareRunB: null,
    overview: null,
    selectedArchNode: "github",
    logLevelFilter: "ALL",
    logSearch: "",
  };

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function toast(msg) {
    const el = $("#toast");
    el.textContent = msg;
    el.classList.add("show");
    clearTimeout(toast._t);
    toast._t = setTimeout(() => el.classList.remove("show"), 3200);
  }

  async function api(url, opts = {}) {
    const res = await fetch(url, {
      headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
      ...opts,
    });
    const text = await res.text();
    let data = {};
    try {
      data = text ? JSON.parse(text) : {};
    } catch {
      data = { raw: text };
    }
    if (!res.ok) {
      throw new Error(data.detail || `Request failed (${res.status})`);
    }
    return data;
  }

  function fmtStatus(status, failedStage) {
    if (status === "passed") return `<span class="pill passed">passed</span>`;
    if (status === "rolled_back") return `<span class="pill rolled_back">auto-rolled back</span>`;
    if (status === "failed") {
      return `<span class="pill failed">failed${failedStage ? " at " + esc(failedStage) : ""}</span>`;
    }
    return `<span class="pill neutral">${esc(status)}</span>`;
  }

  function copyText(text, label = "Copied to clipboard") {
    navigator.clipboard?.writeText(text).then(() => toast(label)).catch(() => toast("Copy ready"));
  }

  /* Theme toggle */
  const savedTheme = localStorage.getItem("shipyard_theme");
  if (savedTheme) document.documentElement.setAttribute("data-theme", savedTheme);
  $("#theme-toggle").onclick = () => {
    const cur = document.documentElement.getAttribute("data-theme");
    const next = cur === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    localStorage.setItem("shipyard_theme", next);
    toast(`Switched to ${next} mode`);
  };

  /* Modals */
  function openModal(id) {
    $("#" + id).classList.add("open");
  }
  function closeModal(id) {
    $("#" + id).classList.remove("open");
  }
  $$("[data-close-modal]").forEach((btn) => {
    btn.onclick = () => closeModal(btn.dataset.closeModal);
  });
  $("#open-run-modal").onclick = () => openModal("run-modal");

  async function openRollbackModal(preselectTag = null) {
    const imgs = await api("/api/images");
    const sel = $("#rb-tag");
    sel.innerHTML = imgs.images
      .filter((i) => i.tag !== "latest")
      .map(
        (i) =>
          `<option value="${esc(i.tag)}" ${i.tag === (preselectTag || imgs.last_good_tag) ? "selected" : ""}>${esc(i.tag)} (${i.size_mb} MB · ${esc(i.scan_status)}${i.is_active ? " · CURRENT" : ""})</option>`
      )
      .join("");
    openModal("rollback-modal");
  }

  $("#run-workflow-form").onsubmit = async (e) => {
    e.preventDefault();
    try {
      const payload = {
        workflow_type: $("#wf-type").value,
        branch: $("#wf-branch").value.trim(),
        commit_message: $("#wf-msg").value.trim(),
        author: $("#wf-author").value.trim(),
        simulate_failure: $("#wf-sim").value,
      };
      const res = await api("/api/runs/trigger", { method: "POST", body: JSON.stringify(payload) });
      closeModal("run-modal");
      toast(`Run #${res.run.run_number} finished: ${res.run.status}`);
      state.selectedRunId = res.run.id;
      await refreshHeaderAndPage();
    } catch (err) {
      toast(err.message);
    }
  };

  $("#rollback-form").onsubmit = async (e) => {
    e.preventDefault();
    try {
      const payload = {
        target_tag: $("#rb-tag").value,
        reason: $("#rb-reason").value.trim(),
        actor: "maintainer",
      };
      const res = await api("/api/rollback", { method: "POST", body: JSON.stringify(payload) });
      closeModal("rollback-modal");
      toast(`Rolled back EC2 to ${res.active_tag} (${res.ssm_command_id})`);
      await refreshHeaderAndPage();
    } catch (err) {
      toast(err.message);
    }
  };

  /* Global Freeze Button */
  $("#freeze-btn").onclick = async () => {
    const isFrozen = state.overview?.deploy_freeze;
    const reason = isFrozen ? "" : prompt("Reason for deployment freeze?", "Incident investigation / change window") ?? "Manual freeze";
    if (!isFrozen && reason === null) return;
    await api("/api/freeze", { method: "POST", body: JSON.stringify({ frozen: !isFrozen, reason }) });
    toast(!isFrozen ? "Deployment freeze activated" : "Deployment freeze lifted");
    await refreshHeaderAndPage();
  };

  /* Global Search */
  $("#global-search").addEventListener("input", (e) => {
    state.search = e.target.value.trim().toLowerCase();
    renderCurrentPageOnly();
  });

  /* SPA Navigation */
  function navigate(path) {
    if (path !== window.location.pathname) {
      window.history.pushState({}, "", path);
    }
    state.path = path;
    updateActiveNav();
    renderPage();
  }

  function updateActiveNav() {
    $$(".nav-tab").forEach((a) => {
      a.classList.toggle("active", a.dataset.nav === state.path);
    });
  }

  document.addEventListener("click", (e) => {
    const link = e.target.closest("[data-nav]");
    if (link) {
      e.preventDefault();
      navigate(link.dataset.nav);
    }
  });
  window.addEventListener("popstate", () => {
    state.path = window.location.pathname || "/";
    updateActiveNav();
    renderPage();
  });

  async function refreshOverview() {
    const ov = await api("/api/overview");
    state.overview = ov;
    $("#header-sub").textContent = `EC2 ${ov.ec2_instance_id} · tag ${ov.active_tag} · ${ov.aws_region}`;
    $("#freeze-btn").textContent = ov.deploy_freeze ? "Lift freeze" : "Freeze deploys";
    $("#freeze-banner-slot").innerHTML = ov.deploy_freeze
      ? `<div class="freeze-banner">
           <div><strong>DEPLOYMENT FREEZE ACTIVE:</strong> ${esc(ov.freeze_reason || "New deploy.yml runs are blocked.")}</div>
           <button class="btn butter sm" id="banner-unfreeze" type="button">Lift freeze</button>
         </div>`
      : "";
    const bu = $("#banner-unfreeze");
    if (bu) {
      bu.onclick = async () => {
        await api("/api/freeze", { method: "POST", body: JSON.stringify({ frozen: false, reason: "" }) });
        toast("Deployment freeze lifted");
        await refreshHeaderAndPage();
      };
    }
  }

  async function refreshHeaderAndPage() {
    await refreshOverview();
    await renderPage();
  }

  function renderCurrentPageOnly() {
    if (state.path === "/") {
      filterBoardDom();
    } else {
      renderPage();
    }
  }

  /* =========================================================================
   * PAGE 1: / (Shipyard Masonry Board)
   * ========================================================================= */
  function filterBoardDom() {
    const q = state.search;
    $$(".board .pin").forEach((pin) => {
      const matchChip = state.boardFilter === "all" || pin.dataset.tag === state.boardFilter;
      const matchQuery = !q || pin.textContent.toLowerCase().includes(q);
      pin.style.display = matchChip && matchQuery ? "" : "none";
    });
  }

  async function renderBoardPage() {
    const ov = state.overview || (await api("/api/overview"));
    const recent = ov.dora?.recent_durations || [];
    const maxDur = Math.max(260, ...recent.map((r) => r.duration || 0));

    const pins = [
      {
        id: "hero",
        cls: "A hero",
        tag: "pipeline",
        html: `<small class="eyebrow">CI/CD pipeline</small>
               <h3>Push to main. Live in under four minutes.</h3>
               <p>GitHub Actions runs ruff + pytest, builds with Buildx cache, pushes <code class="mono">:sha</code> to ECR, and deploys via AWS SSM.</p>
               <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:12px">
                 <button class="btn" type="button" id="hero-run-btn">Run workflow</button>
                 <a class="btn butter" href="/pipelines" data-nav="/pipelines">Inspect runs</a>
               </div>`,
      },
      {
        id: "stages",
        cls: "B",
        tag: "pipeline",
        html: `<small class="eyebrow">Stages</small>
               <h3>Four gates + auto-rollback</h3>
               <ul style="padding-left:18px;margin:8px 0">
                 <li><b>Test</b> · ruff + pytest (${ov.dora?.stage_averages?.test || 28}s avg)</li>
                 <li><b>Build</b> · docker buildx (${ov.dora?.stage_averages?.build || 84}s avg)</li>
                 <li><b>Push</b> · tag :sha + :latest (${ov.dora?.stage_averages?.push || 36}s avg)</li>
                 <li><b>Deploy</b> · SSM + /health gate (${ov.dora?.stage_averages?.deploy || 68}s avg)</li>
               </ul>`,
      },
      {
        id: "chart",
        cls: "X",
        tag: "pipeline",
        html: `<small class="eyebrow">Last ${recent.length} deploy times (s)</small>
               <h3>${ov.dora?.avg_lead_time_seconds || 214} s avg</h3>
               <div class="bars">
                 ${recent
                   .map((r) => {
                     const pct = Math.max(12, Math.round(((r.duration || 30) / maxDur) * 100));
                     return `<div class="bar-col" title="Run #${r.run_number} (${r.sha}): ${r.duration}s · ${r.status}">
                               <div class="bar-fill ${r.status !== "passed" ? "fail" : ""}" style="height:${pct}%"></div>
                               <span class="bar-lbl">#${r.run_number}</span>
                             </div>`;
                   })
                   .join("")}
               </div>`,
      },
      {
        id: "dockerfile",
        cls: "A2",
        tag: "docker",
        html: `<small class="eyebrow">Dockerfile</small>
               <h3>Multi-stage &amp; non-root</h3>
               <pre>FROM python:3.12-slim AS builder
RUN python -m venv /opt/venv
FROM python:3.12-slim AS runtime
USER shipyard
HEALTHCHECK CMD urllib.request...</pre>
               <div style="margin-top:10px"><a class="btn cobalt sm" href="/tools" data-nav="/tools">Customize in Studio</a></div>`,
      },
      {
        id: "history",
        cls: "B2",
        tag: "pipeline",
        html: `<small class="eyebrow">Recent runs</small>
               <h3>Run history</h3>
               ${ov.runs
                 .slice(0, 5)
                 .map(
                   (r) => `<div class="run-row">
                             <span><b>#${r.run_number}</b> ${esc(r.branch)} <code class="mono">${esc(r.commit_sha)}</code></span>
                             ${fmtStatus(r.status, r.failed_stage)}
                           </div>`
                 )
                 .join("")}
               <div style="margin-top:10px"><a class="btn cobalt sm" href="/pipelines" data-nav="/pipelines">All runs &amp; logs</a></div>`,
      },
      {
        id: "aws",
        cls: "B",
        tag: "aws",
        html: `<small class="eyebrow">AWS OIDC + SSM</small>
               <h3>Zero static keys</h3>
               <p>Short-lived OIDC token scoped to <code class="mono">main</code> pushes to ECR and calls <code class="mono">ssm:SendCommand</code> on <code class="mono">${esc(ov.ec2_instance_id)}</code>.</p>
               <div style="margin-top:10px"><a class="btn cobalt sm" href="/infrastructure" data-nav="/infrastructure">Open SSM Console</a></div>`,
      },
      {
        id: "secrets",
        cls: "A",
        tag: "safety",
        html: `<small class="eyebrow">Secrets inventory</small>
               <h3>Nothing sensitive in git</h3>
               <ul style="padding-left:18px;margin:8px 0">
                 ${ov.secrets
                   .slice(0, 5)
                   .map((s) => `<li><code class="mono">${esc(s.name)}</code> (${esc(s.scope)})</li>`)
                   .join("")}
               </ul>
               <a class="btn sm" href="/security" data-nav="/security">Audit OIDC &amp; secrets</a>`,
      },
      {
        id: "rollback",
        cls: "X",
        tag: "safety",
        html: `<small class="eyebrow">Rollback</small>
               <h3>One command back</h3>
               <p>Active: <code class="mono">${esc(ov.active_tag)}</code> · Last good: <code class="mono">${esc(ov.last_good_tag)}</code>. Redeploy any SHA tag in seconds.</p>
               <button class="btn" type="button" id="board-rollback-btn">Roll back</button>`,
      },
      {
        id: "ecr",
        cls: "B2",
        tag: "docker",
        html: `<small class="eyebrow">ECR tags</small>
               <h3>Latest images</h3>
               ${ov.images
                 .slice(0, 4)
                 .map(
                   (img) => `<div class="run-row">
                               <span><code class="mono">${esc(img.tag)}</code> ${img.tag === ov.active_tag ? "<b>(active)</b>" : ""}</span>
                               <span>${img.size_mb} MB · ${esc(img.scan_status)}</span>
                             </div>`
                 )
                 .join("")}
               <div style="margin-top:10px"><a class="btn cobalt sm" href="/images" data-nav="/images">Inspect CVEs &amp; SBOM</a></div>`,
      },
      {
        id: "ml",
        cls: "S",
        tag: "ml-api",
        html: `<small class="eyebrow">Project 1 ML API</small>
               <h3>Live /api/predict scorer</h3>
               <p>Test deployment anomaly risk right inside the containerized FastAPI ML service.</p>
               <button class="btn cobalt sm" type="button" id="quick-predict-btn">Run quick prediction</button>
               <div id="quick-predict-out" style="margin-top:8px;font-size:0.84rem"></div>`,
      },
      {
        id: "dora",
        cls: "A2",
        tag: "pipeline",
        html: `<small class="eyebrow">DORA metrics</small>
               <h3>${ov.dora?.deploy_success_rate_pct || 0}% success · ${ov.dora?.sla_uptime_pct || 99.9}% SLA</h3>
               <p>MTTR: <b>${ov.dora?.mttr_seconds || 68}s</b> · Change failure rate: <b>${ov.dora?.change_failure_rate_pct || 0}%</b></p>
               <a class="btn cobalt sm" href="/analytics" data-nav="/analytics">DORA &amp; cost insights</a>`,
      },
      {
        id: "docs",
        cls: "B",
        tag: "aws",
        html: `<small class="eyebrow">Runbooks</small>
               <h3>Phases 1–8 checklist</h3>
               <p>Interactive architecture diagram, OIDC troubleshooting, and port-conflict fixes.</p>
               <a class="btn cobalt sm" href="/docs-hub" data-nav="/docs-hub">Open Docs Hub</a>`,
      },
    ];

    // Sort pinned items to top
    pins.sort((a, b) => {
      const ap = state.pinnedIds.includes(a.id) ? 0 : 1;
      const bp = state.pinnedIds.includes(b.id) ? 0 : 1;
      return ap - bp;
    });

    const chipNames = ["all", "pipeline", "docker", "aws", "safety", "ml-api"];

    $("#app-root").innerHTML = `
      <div class="page-head">
        <div>
          <h1>Shipyard Release Board</h1>
          <p>Pinterest-style mission control for Docker, GitHub Actions OIDC, Amazon ECR, and EC2 SSM deploys.</p>
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap">
          <button class="btn butter sm" type="button" id="toggle-compact">${state.compactBoard ? "Standard grid" : "Compact pins"}</button>
          <button class="btn ghost sm" type="button" id="board-chaos-btn">Simulate broken deploy</button>
        </div>
      </div>

      <div class="chips" role="tablist" aria-label="Filter pins">
        ${chipNames
          .map(
            (c) =>
              `<button class="chip ${state.boardFilter === c ? "on" : ""}" data-chip="${c}" type="button">${c}</button>`
          )
          .join("")}
      </div>

      <section class="board ${state.compactBoard ? "compact" : ""}" id="masonry-board">
        ${pins
          .map((p) => {
            const isPinned = state.pinnedIds.includes(p.id);
            return `<article class="pin ${p.cls}" data-tag="${p.tag}" data-pin-id="${p.id}">
                      <div class="pin-top-actions" style="margin-bottom:6px">
                        <span class="mono" style="font-size:0.72rem;opacity:0.75">#${p.tag}</span>
                        <button class="pin-btn-icon" type="button" data-pin-toggle="${p.id}">${isPinned ? "Pinned ★" : "Pin"}</button>
                      </div>
                      ${p.html}
                    </article>`;
          })
          .join("")}
      </section>
    `;

    $$("[data-chip]").forEach((btn) => {
      btn.onclick = () => {
        state.boardFilter = btn.dataset.chip;
        $$("[data-chip]").forEach((b) => b.classList.toggle("on", b === btn));
        filterBoardDom();
      };
    });

    $$("[data-pin-toggle]").forEach((btn) => {
      btn.onclick = () => {
        const id = btn.dataset.pinToggle;
        if (state.pinnedIds.includes(id)) {
          state.pinnedIds = state.pinnedIds.filter((x) => x !== id);
        } else {
          state.pinnedIds.push(id);
        }
        localStorage.setItem("shipyard_pins", JSON.stringify(state.pinnedIds));
        renderBoardPage();
      };
    });

    $("#toggle-compact").onclick = () => {
      state.compactBoard = !state.compactBoard;
      renderBoardPage();
    };
    $("#hero-run-btn").onclick = () => openModal("run-modal");
    $("#board-rollback-btn").onclick = () => openRollbackModal();
    $("#board-chaos-btn").onclick = async () => {
      try {
        const res = await api("/api/chaos/drill", { method: "POST" });
        toast(`Chaos drill Run #${res.run.run_number}: ${res.run.status} -> ${res.run.rolled_back_to || "complete"}`);
        await refreshHeaderAndPage();
      } catch (err) {
        toast(err.message);
      }
    };
    $("#quick-predict-btn").onclick = async () => {
      const pred = await api("/api/predict", {
        method: "POST",
        body: JSON.stringify({ cpu_load: 0.34, memory_usage: 0.48, latency_ms: 38, error_rate: 0.002, requests_per_sec: 140 }),
      });
      $("#quick-predict-out").innerHTML = `<span class="pill ok">${esc(pred.prediction)}</span> Risk: <b>${(pred.risk_probability * 100).toFixed(1)}%</b> — ${esc(pred.recommendation)}`;
    };

    filterBoardDom();
  }

  /* =========================================================================
   * PAGE 2: /pipelines (CI/CD Pipelines, Stage Inspector, Diff & GitHub Sync)
   * ========================================================================= */
  async function renderPipelinesPage() {
    const data = await api(`/api/runs?q=${encodeURIComponent(state.search)}`);
    const runs = data.runs;
    if (!state.selectedRunId && runs.length) state.selectedRunId = runs[0].id;
    const selectedDetail = state.selectedRunId ? await api(`/api/runs/${state.selectedRunId}`).catch(() => null) : null;
    const activeRun = selectedDetail?.run || runs[0];
    const logs = selectedDetail?.logs || [];

    const runOptions = runs
      .map((r) => `<option value="${r.id}">#${r.run_number} ${esc(r.commit_sha)} (${esc(r.status)})</option>`)
      .join("");

    const stages = activeRun
      ? [
          { key: "test", label: "1. Lint & Test", dur: activeRun.test_duration, ok: activeRun.failed_stage !== "test" },
          { key: "build", label: "2. Docker Buildx", dur: activeRun.build_duration, ok: activeRun.build_duration > 0 },
          { key: "push", label: "3. ECR Push", dur: activeRun.push_duration, ok: activeRun.push_duration > 0 },
          { key: "deploy", label: "4. SSM Deploy & /health", dur: activeRun.deploy_duration, ok: activeRun.status === "passed" },
        ]
      : [];

    const filteredLogs = logs.filter((l) => {
      const lvlOk = state.logLevelFilter === "ALL" || l.level === state.logLevelFilter;
      const txtOk = !state.logSearch || l.message.toLowerCase().includes(state.logSearch);
      return lvlOk && txtOk;
    });

    $("#app-root").innerHTML = `
      <div class="page-head">
        <div>
          <h1>CI/CD Pipelines &amp; Live Run Inspector</h1>
          <p>Inspect stage execution, compare runs side-by-side, retry failed gates, or sync GitHub Actions.</p>
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap">
          <button class="btn" type="button" id="pl-trigger-btn">New pipeline run</button>
          <button class="btn butter" type="button" id="pl-chaos-btn">Simulate broken commit</button>
        </div>
      </div>

      <div class="grid-2">
        <section class="card">
          <div class="pin-top-actions">
            <h3>Workflow Runs (${runs.length})</h3>
            <span class="pill neutral">Click a run to inspect</span>
          </div>
          <div class="table-wrap" style="margin-top:10px;max-height:430px;overflow-y:auto">
            <table>
              <thead>
                <tr><th>Run</th><th>Workflow / Branch</th><th>Commit</th><th>Status</th><th>Time</th><th></th></tr>
              </thead>
              <tbody>
                ${runs
                  .map(
                    (r) => `<tr style="cursor:pointer;${activeRun && r.id === activeRun.id ? "background:var(--b2)" : ""}" data-select-run="${r.id}">
                              <td><b>#${r.run_number}</b></td>
                              <td><span class="mono">${esc(r.workflow)}</span><br><small>${esc(r.branch)}</small></td>
                              <td><code class="mono">${esc(r.commit_sha)}</code><br><small>${esc(r.commit_message)}</small></td>
                              <td>${fmtStatus(r.status, r.failed_stage)}</td>
                              <td>${r.duration_seconds}s</td>
                              <td>${r.status !== "passed" ? `<button class="btn sm cobalt" type="button" data-retry-run="${r.id}">Retry</button>` : ""}</td>
                            </tr>`
                  )
                  .join("")}
              </tbody>
            </table>
          </div>
        </section>

        <section class="card">
          ${
            activeRun
              ? `<div class="pin-top-actions">
                   <div>
                     <h3>Run #${activeRun.run_number} · <code class="mono">${esc(activeRun.commit_sha)}</code></h3>
                     <p style="margin:4px 0 0;color:var(--muted);font-size:0.86rem">${esc(activeRun.commit_message)} · by ${esc(activeRun.author)}</p>
                   </div>
                   <div style="display:flex;gap:6px">
                     ${fmtStatus(activeRun.status, activeRun.failed_stage)}
                     <a class="btn ghost sm" href="/api/runs/${activeRun.id}/logs/export">Export .txt</a>
                   </div>
                 </div>

                 <div class="stage-flow">
                   ${stages
                     .map((s) => {
                       const cls = activeRun.failed_stage === s.key ? "fail" : s.dur > 0 ? "done" : "";
                       return `<div class="stage-node ${cls}">
                                 <div style="font-weight:700;font-size:0.82rem">${s.label}</div>
                                 <div style="font-size:0.78rem;opacity:0.82">${s.dur}s</div>
                               </div>`;
                     })
                     .join("")}
                 </div>

                 <div style="display:flex;gap:8px;flex-wrap:wrap;margin:10px 0">
                   <select class="f" id="log-lvl" style="width:auto">
                     <option value="ALL" ${state.logLevelFilter === "ALL" ? "selected" : ""}>All levels</option>
                     <option value="INFO" ${state.logLevelFilter === "INFO" ? "selected" : ""}>INFO</option>
                     <option value="WARN" ${state.logLevelFilter === "WARN" ? "selected" : ""}>WARN</option>
                     <option value="ERROR" ${state.logLevelFilter === "ERROR" ? "selected" : ""}>ERROR</option>
                   </select>
                   <input class="f" id="log-q" style="flex:1;min-width:160px" placeholder="Filter stage logs..." value="${esc(state.logSearch)}">
                 </div>

                 <pre style="max-height:240px">${filteredLogs
                   .map((l) => `[${l.stage.toUpperCase()}] [${l.level}] ${esc(l.message)}`)
                   .join("\n") || "No matching log lines."}</pre>`
              : "<p>No runs recorded.</p>"
          }
        </section>
      </div>

      <div class="grid-2" style="margin-top:16px">
        <section class="card periwinkle">
          <h3>Run Comparison Diff</h3>
          <p style="font-size:0.86rem;margin:4px 0 10px">Compare build times, test counts, and image sizes between any two pipeline runs.</p>
          <div style="display:flex;gap:10px;flex-wrap:wrap">
            <select class="f" id="cmp-a" style="flex:1">${runOptions}</select>
            <select class="f" id="cmp-b" style="flex:1">${runOptions}</select>
            <button class="btn cobalt" type="button" id="cmp-btn">Compare</button>
          </div>
          <div id="cmp-out" style="margin-top:12px"></div>
        </section>

        <section class="card butter">
          <h3>Live GitHub Actions API Sync</h3>
          <p style="font-size:0.86rem;margin:4px 0 10px">Fetch recent workflow runs from any public GitHub repository via <code class="mono">/api/github/sync</code>.</p>
          <div style="display:flex;gap:8px;flex-wrap:wrap">
            <input class="f" id="gh-owner" value="actions" placeholder="owner" style="flex:1">
            <input class="f" id="gh-repo" value="checkout" placeholder="repo" style="flex:1">
            <button class="btn cobalt" type="button" id="gh-sync-btn">Sync GitHub</button>
          </div>
          <div id="gh-sync-out" style="margin-top:10px;font-size:0.84rem"></div>
        </section>
      </div>
    `;

    $("#pl-trigger-btn").onclick = () => openModal("run-modal");
    $("#pl-chaos-btn").onclick = async () => {
      try {
        const res = await api("/api/chaos/drill", { method: "POST" });
        state.selectedRunId = res.run.id;
        toast(`Broken deploy #${res.run.run_number} auto-rolled back to ${res.run.rolled_back_to}`);
        await refreshHeaderAndPage();
      } catch (err) {
        toast(err.message);
      }
    };

    $$("[data-select-run]").forEach((tr) => {
      tr.onclick = (e) => {
        if (e.target.closest("[data-retry-run]")) return;
        state.selectedRunId = Number(tr.dataset.selectRun);
        renderPipelinesPage();
      };
    });

    $$("[data-retry-run]").forEach((btn) => {
      btn.onclick = async (e) => {
        e.stopPropagation();
        const res = await api(`/api/runs/${btn.dataset.retryRun}/retry`, { method: "POST" });
        state.selectedRunId = res.run.id;
        toast(`Retried as Run #${res.run.run_number} (${res.run.status})`);
        await refreshHeaderAndPage();
      };
    });

    $("#log-lvl")?.addEventListener("change", (e) => {
      state.logLevelFilter = e.target.value;
      renderPipelinesPage();
    });
    $("#log-q")?.addEventListener("input", (e) => {
      state.logSearch = e.target.value.toLowerCase();
      renderPipelinesPage();
    });

    if (runs.length >= 2) {
      $("#cmp-a").value = String(state.compareRunA || runs[0].id);
      $("#cmp-b").value = String(state.compareRunB || runs[1].id);
    }
    $("#cmp-btn").onclick = () => {
      const a = runs.find((r) => String(r.id) === $("#cmp-a").value);
      const b = runs.find((r) => String(r.id) === $("#cmp-b").value);
      if (!a || !b) return;
      state.compareRunA = a.id;
      state.compareRunB = b.id;
      const diffDur = a.duration_seconds - b.duration_seconds;
      const diffSize = (a.image_size_mb - b.image_size_mb).toFixed(1);
      $("#cmp-out").innerHTML = `
        <table>
          <tr><th>Metric</th><th>#${a.run_number} (${esc(a.commit_sha)})</th><th>#${b.run_number} (${esc(b.commit_sha)})</th><th>Delta</th></tr>
          <tr><td>Status</td><td>${esc(a.status)}</td><td>${esc(b.status)}</td><td>-</td></tr>
          <tr><td>Total Duration</td><td>${a.duration_seconds}s</td><td>${b.duration_seconds}s</td><td><b>${diffDur >= 0 ? "+" : ""}${diffDur}s</b></td></tr>
          <tr><td>Tests Passed</td><td>${a.tests_passed}/${a.tests_total}</td><td>${b.tests_passed}/${b.tests_total}</td><td>${a.tests_passed - b.tests_passed}</td></tr>
          <tr><td>Image Size</td><td>${a.image_size_mb} MB</td><td>${b.image_size_mb} MB</td><td>${diffSize} MB</td></tr>
        </table>`;
    };

    $("#gh-sync-btn").onclick = async () => {
      const owner = $("#gh-owner").value.trim();
      const repo = $("#gh-repo").value.trim();
      const res = await api("/api/github/sync", {
        method: "POST",
        body: JSON.stringify({ owner, repo, limit: 5 }),
      });
      if (!res.ok) {
        $("#gh-sync-out").innerHTML = `<span class="pill neutral">Offline / Rate-limited</span> ${esc(res.note || "")}`;
      } else {
        $("#gh-sync-out").innerHTML = res.runs
          .map(
            (r) => `<div class="run-row"><span><b>#${r.run_number}</b> ${esc(r.name)} (${esc(r.sha)})</span><span class="pill neutral">${esc(r.status)}</span></div>`
          )
          .join("");
      }
    };
  }

  /* =========================================================================
   * PAGE 3: /images (ECR Registry, CVEs, Layers, Prune & SBOM)
   * ========================================================================= */
  async function renderImagesPage() {
    const data = await api("/api/images");
    const images = data.images.filter(
      (i) => !state.search || i.tag.toLowerCase().includes(state.search) || i.digest.toLowerCase().includes(state.search)
    );
    const totalMb = images.reduce((acc, i) => acc + i.size_mb, 0).toFixed(1);

    $("#app-root").innerHTML = `
      <div class="page-head">
        <div>
          <h1>Amazon ECR Registry &amp; Image Security</h1>
          <p>Inspect <code class="mono">:sha</code> and <code class="mono">:latest</code> tags, scan CVEs, inspect layers, export SBOMs, and prune old images.</p>
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap">
          <button class="btn butter" type="button" id="prune-btn">Prune old tags (keep 3)</button>
          <button class="btn" type="button" id="img-rb-btn">Promote / Roll back tag</button>
        </div>
      </div>

      <div class="grid-4" style="margin-bottom:16px">
        <div class="card cobalt"><small>Active Production Tag</small><div class="kpi-val mono">${esc(data.active_tag)}</div><small>Running on EC2</small></div>
        <div class="card butter"><small>Last Good Fallback</small><div class="kpi-val mono">${esc(data.last_good_tag)}</div><small>Ready for rollback.sh</small></div>
        <div class="card periwinkle"><small>Tags Stored</small><div class="kpi-val">${images.length}</div><small>${totalMb} MB total</small></div>
        <div class="card"><small>Scan Policy</small><div class="kpi-val">On Push</div><small>Amazon ECR Enhanced</small></div>
      </div>

      <div class="grid-2">
        ${images
          .map(
            (img) => `<article class="card">
                        <div class="pin-top-actions">
                          <div>
                            <h3><code class="mono">${esc(img.tag)}</code></h3>
                            <small class="mono" style="color:var(--muted)">${esc(img.digest)} · ${img.arch}</small>
                          </div>
                          <div style="display:flex;gap:6px;flex-wrap:wrap">
                            ${img.is_active ? '<span class="pill passed">ACTIVE</span>' : ""}
                            ${img.is_last_good ? '<span class="pill neutral">LAST GOOD</span>' : ""}
                            <span class="pill ${img.scan_status === "clean" ? "clean" : "warning"}">${esc(img.scan_status)}</span>
                          </div>
                        </div>

                        <p style="font-size:0.86rem;margin:10px 0 4px">
                          Size: <b>${img.size_mb} MB</b> · Python ${esc(img.python_version)} · CVEs:
                          <b>${img.crit_cves}C / ${img.high_cves}H / ${img.med_cves}M / ${img.low_cves}L</b>
                        </p>

                        <div class="layer-bar" title="Docker Layer Breakdown">
                          ${img.layers
                            .map((l, idx) => {
                              const pct = Math.max(5, Math.round((l.size_mb / img.size_mb) * 100));
                              const colors = ["#1D3CFF", "#FF3D9A", "#FFE8A3", "#0B1033"];
                              return `<div style="width:${pct}%;background:${colors[idx % colors.length]}" title="${esc(l.name)}: ${l.size_mb} MB"></div>`;
                            })
                            .join("")}
                        </div>

                        <div style="font-size:0.8rem;color:var(--muted);margin-bottom:10px">
                          ${img.layers.map((l) => `${esc(l.name)} (${l.size_mb} MB${l.cached ? ", cached" : ""})`).join(" · ")}
                        </div>

                        ${
                          img.cves.length
                            ? `<div style="background:var(--b2);padding:8px 12px;border-radius:14px;font-size:0.82rem;margin-bottom:10px">
                                 ${img.cves.map((c) => `<div><b>${esc(c.id)}</b> (${esc(c.severity)}) in <code class="mono">${esc(c.pkg)}</code> → fix ${esc(c.fixed_in)}</div>`).join("")}
                               </div>`
                            : ""
                        }

                        <div style="display:flex;gap:8px;flex-wrap:wrap">
                          <button class="btn cobalt sm" type="button" data-rescan="${esc(img.tag)}">Re-scan CVEs</button>
                          <a class="btn butter sm" href="/api/images/${encodeURIComponent(img.tag)}/sbom">Download SBOM</a>
                          ${
                            img.tag !== "latest" && !img.is_active
                              ? `<button class="btn sm" type="button" data-promote="${esc(img.tag)}">Deploy this tag</button>`
                              : ""
                          }
                        </div>
                      </article>`
          )
          .join("")}
      </div>
    `;

    $("#prune-btn").onclick = async () => {
      const res = await api("/api/images/prune", { method: "POST", body: JSON.stringify({ keep_latest: 3 }) });
      toast(`Pruned ${res.pruned_count} tags (${res.reclaimed_mb} MB reclaimed)`);
      renderImagesPage();
    };
    $("#img-rb-btn").onclick = () => openRollbackModal();
    $$("[data-rescan]").forEach((btn) => {
      btn.onclick = async () => {
        await api(`/api/images/${encodeURIComponent(btn.dataset.rescan)}/rescan`, { method: "POST" });
        toast(`Re-scanned ${btn.dataset.rescan}: clean`);
        renderImagesPage();
      };
    });
    $$("[data-promote]").forEach((btn) => {
      btn.onclick = () => openRollbackModal(btn.dataset.promote);
    });
  }

  /* =========================================================================
   * PAGE 4: /infrastructure (EC2, SSM Run Console, Health Probe, ML API)
   * ========================================================================= */
  async function renderInfrastructurePage() {
    const inf = await api("/api/infrastructure");
    const m = inf.host_metrics;
    const p = inf.probe_config;

    $("#app-root").innerHTML = `
      <div class="page-head">
        <div>
          <h1>EC2 Runtime, AWS SSM &amp; ML API Playground</h1>
          <p>Run remote SSM commands without SSH, configure <code class="mono">/health</code> auto-rollback thresholds, and test <code class="mono">/api/predict</code>.</p>
        </div>
        <button class="btn" type="button" id="infra-chaos-btn">Trigger /health Chaos Drill</button>
      </div>

      <div class="grid-4" style="margin-bottom:16px">
        <div class="card cobalt"><small>EC2 Instance</small><div class="kpi-val" style="font-size:1.15rem">${esc(inf.ec2_instance_id)}</div><small>${esc(inf.aws_region)} · ${esc(inf.ec2_ip)}</small></div>
        <div class="card butter"><small>CPU / Memory</small><div class="kpi-val">${m.cpu_pct}% / ${m.memory_pct}%</div><small>Disk ${m.disk_pct}% used</small></div>
        <div class="card periwinkle"><small>Docker Container</small><div class="kpi-val" style="font-size:1.2rem">${esc(inf.active_tag)}</div><small>${esc(m.docker_status)}</small></div>
        <div class="card"><small>/health Latency</small><div class="kpi-val">${m.health_latency_ms} ms</div><small>SSM Agent: ${esc(m.ssm_agent_status)}</small></div>
      </div>

      <div class="grid-2">
        <section class="card">
          <h3>AWS SSM Run Command Console</h3>
          <p style="font-size:0.85rem;color:var(--muted);margin:4px 0 10px">No SSH port 22 open. Commands run via <code class="mono">AWS-RunShellScript</code>.</p>
          <div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:8px">
            <button class="btn butter sm" type="button" data-ssm-preset="docker ps">docker ps</button>
            <button class="btn butter sm" type="button" data-ssm-preset="docker logs --tail 20 shipyard-app">docker logs</button>
            <button class="btn butter sm" type="button" data-ssm-preset="curl -fsS http://127.0.0.1:8000/health">curl /health</button>
            <button class="btn butter sm" type="button" data-ssm-preset="df -h">df -h</button>
            <button class="btn butter sm" type="button" data-ssm-preset="docker image prune -af --filter until=24h">prune images</button>
            <button class="btn sm" type="button" data-ssm-preset="/opt/shipyard/scripts/rollback.sh">rollback.sh</button>
          </div>
          <form id="ssm-form" style="display:flex;gap:8px">
            <input class="f mono" id="ssm-cmd" value="docker ps" required>
            <button class="btn cobalt" type="submit">SendCommand</button>
          </form>
          <div style="margin-top:12px;max-height:280px;overflow-y:auto">
            ${inf.ssm_commands
              .map(
                (c) => `<div style="border-bottom:1px solid var(--border);padding:8px 0">
                          <div class="pin-top-actions">
                            <code class="mono" style="font-size:0.8rem">$ ${esc(c.command)}</code>
                            <span class="pill ${c.status === "Success" ? "passed" : "failed"}">${esc(c.status)} · ${c.duration_ms}ms</span>
                          </div>
                          <pre>${esc(c.stdout || c.stderr)}</pre>
                        </div>`
              )
              .join("")}
          </div>
        </section>

        <section class="card">
          <h3>Live Container Stdout (<code class="mono">uvicorn</code>)</h3>
          <pre style="max-height:220px">${esc(inf.container_logs.join("\n"))}</pre>

          <h3 style="margin-top:18px">Auto-Rollback &amp; Health Probe Policy</h3>
          <form id="probe-form">
            <div class="grid-2">
              <div><label class="fld">Health Path</label><input class="f" id="pr-path" value="${esc(p.health_path || "/health")}"></div>
              <div><label class="fld">Interval (sec)</label><input class="f" id="pr-int" type="number" value="${p.interval_seconds || 2}"></div>
              <div><label class="fld">Max Retries</label><input class="f" id="pr-ret" type="number" value="${p.max_retries || 15}"></div>
              <div><label class="fld">Timeout (sec)</label><input class="f" id="pr-to" type="number" value="${p.timeout_seconds || 3}"></div>
            </div>
            <label style="display:flex;align-items:center;gap:8px;margin-top:10px;font-weight:600">
              <input type="checkbox" id="pr-auto" ${p.auto_rollback ? "checked" : ""}> Automatically run <code class="mono">rollback.sh</code> on probe failure
            </label>
            <button class="btn cobalt sm" style="margin-top:10px" type="submit">Save probe config</button>
          </form>
        </section>
      </div>

      <section class="card butter" style="margin-top:16px">
        <div class="pin-top-actions">
          <div>
            <h3>Project 1 ML Inference Playground (<code class="mono">POST /api/predict</code>)</h3>
            <p style="font-size:0.86rem;margin:4px 0 0">Test the deployed FastAPI ML model directly from Shipyard.</p>
          </div>
          <span class="pill passed">Model: shipyard-logreg-v1</span>
        </div>
        <form id="ml-form" class="grid-4" style="margin-top:12px">
          <div><label class="fld">CPU Load (0-1)</label><input class="f" id="ml-cpu" type="number" step="0.01" value="0.42"></div>
          <div><label class="fld">Memory Usage (0-1)</label><input class="f" id="ml-mem" type="number" step="0.01" value="0.55"></div>
          <div><label class="fld">Latency (ms)</label><input class="f" id="ml-lat" type="number" step="1" value="48"></div>
          <div><label class="fld">Error Rate (0-1)</label><input class="f" id="ml-err" type="number" step="0.001" value="0.005"></div>
          <div style="grid-column:1/-1;display:flex;gap:10px;align-items:center;flex-wrap:wrap">
            <button class="btn" type="submit">Run ML Prediction</button>
            <div id="ml-result"></div>
          </div>
        </form>
      </section>
    `;

    $$("[data-ssm-preset]").forEach((btn) => {
      btn.onclick = () => {
        $("#ssm-cmd").value = btn.dataset.ssmPreset;
      };
    });

    $("#ssm-form").onsubmit = async (e) => {
      e.preventDefault();
      const res = await api("/api/ssm/execute", {
        method: "POST",
        body: JSON.stringify({ command: $("#ssm-cmd").value }),
      });
      toast(`SSM ${res.command_id}: ${res.status}`);
      await refreshHeaderAndPage();
    };

    $("#probe-form").onsubmit = async (e) => {
      e.preventDefault();
      await api("/api/probe-config", {
        method: "PUT",
        body: JSON.stringify({
          health_path: $("#pr-path").value.trim(),
          interval_seconds: Number($("#pr-int").value),
          max_retries: Number($("#pr-ret").value),
          timeout_seconds: Number($("#pr-to").value),
          auto_rollback: $("#pr-auto").checked,
        }),
      });
      toast("Saved health probe & rollback policy");
    };

    $("#infra-chaos-btn").onclick = async () => {
      try {
        const res = await api("/api/chaos/drill", { method: "POST" });
        toast(`Chaos drill Run #${res.run.run_number}: ${res.run.status}`);
        await refreshHeaderAndPage();
      } catch (err) {
        toast(err.message);
      }
    };

    $("#ml-form").onsubmit = async (e) => {
      e.preventDefault();
      const pred = await api("/api/predict", {
        method: "POST",
        body: JSON.stringify({
          cpu_load: Number($("#ml-cpu").value),
          memory_usage: Number($("#ml-mem").value),
          latency_ms: Number($("#ml-lat").value),
          error_rate: Number($("#ml-err").value),
          requests_per_sec: 120,
        }),
      });
      $("#ml-result").innerHTML = `<span class="pill ${pred.prediction === "healthy" ? "passed" : pred.prediction === "elevated" ? "warning" : "failed"}">${esc(pred.prediction)}</span> <b>${(pred.risk_probability * 100).toFixed(2)}% risk</b> — ${esc(pred.recommendation)}`;
    };
  }

  /* =========================================================================
   * PAGE 5: /security (Secrets, OIDC Generator, Leak Scanner, Audit)
   * ========================================================================= */
  async function renderSecurityPage() {
    const [secData, auditData, repoAudit] = await Promise.all([
      api("/api/secrets"),
      api("/api/audit"),
      api("/api/audit/repo-files"),
    ]);

    $("#app-root").innerHTML = `
      <div class="page-head">
        <div>
          <h1>Security, GitHub OIDC &amp; IAM Center</h1>
          <p>Zero long-lived AWS keys. Manage secret rotation metadata, generate branch-scoped IAM policies, and scan configs.</p>
        </div>
      </div>

      <div class="grid-2">
        <section class="card">
          <h3>GitHub Secrets &amp; OIDC Inventory</h3>
          <div class="table-wrap" style="margin-top:8px">
            <table>
              <thead><tr><th>Name</th><th>Scope</th><th>Last Rotated</th><th></th></tr></thead>
              <tbody>
                ${secData.secrets
                  .map(
                    (s) => `<tr>
                              <td><code class="mono">${esc(s.name)}</code><br><small style="color:var(--muted)">${esc(s.description)}</small></td>
                              <td><span class="pill neutral">${esc(s.scope)}</span></td>
                              <td><small>${esc(s.last_rotated_at.slice(0, 10))}</small></td>
                              <td><button class="btn cobalt sm" type="button" data-rotate="${esc(s.name)}">Rotate</button></td>
                            </tr>`
                  )
                  .join("")}
              </tbody>
            </table>
          </div>
          <form id="add-secret-form" style="display:flex;gap:8px;flex-wrap:wrap;margin-top:12px">
            <input class="f" id="sec-name" placeholder="NEW_SECRET_NAME" style="flex:1;min-width:140px" required>
            <select class="f" id="sec-scope" style="width:auto">
              <option>GitHub Secret</option><option>GitHub Variable</option><option>EC2 Env</option>
            </select>
            <input class="f" id="sec-desc" placeholder="Purpose..." style="flex:1;min-width:140px">
            <button class="btn sm" type="submit">Add metadata</button>
          </form>
        </section>

        <section class="card periwinkle">
          <h3>GitHub OIDC &amp; Least-Privilege IAM Generator</h3>
          <form id="oidc-form" class="grid-2">
            <div><label class="fld">AWS Account ID</label><input class="f" id="oi-acc" value="123456789012" pattern="\\d{12}" required></div>
            <div><label class="fld">Region</label><input class="f" id="oi-reg" value="us-east-1" required></div>
            <div><label class="fld">GitHub Owner</label><input class="f" id="oi-own" value="acme-org" required></div>
            <div><label class="fld">GitHub Repo</label><input class="f" id="oi-rep" value="p2_docker_github_actions_pipeline" required></div>
            <div><label class="fld">Allowed Branch</label><input class="f" id="oi-br" value="main" required></div>
            <div><label class="fld">EC2 Instance ID</label><input class="f" id="oi-ec2" value="i-0a1b2c3d4e5f67890" required></div>
            <div style="grid-column:1/-1"><button class="btn cobalt" type="submit">Generate Trust Policy + CLI</button></div>
          </form>
          <div id="oidc-out" style="margin-top:10px"></div>
        </section>
      </div>

      <div class="grid-2" style="margin-top:16px">
        <section class="card">
          <h3>Secret Leak &amp; Pinned-Action Scanner</h3>
          <p style="font-size:0.85rem;color:var(--muted);margin:4px 0 8px">Paste YAML, Dockerfile, or <code class="mono">.env</code> text to scan for static AWS keys, floating actions, or root users.</p>
          <textarea class="f" id="leak-input">uses: actions/checkout@main
AWS_ACCESS_KEY_ID=AKIAIOSFODNN7EXAMPLE</textarea>
          <div style="display:flex;gap:8px;margin-top:8px">
            <button class="btn" type="button" id="leak-scan-btn">Scan snippet</button>
          </div>
          <div id="leak-out" style="margin-top:10px"></div>

          <h4 style="margin-top:16px">Live Repo File Security Audit</h4>
          ${repoAudit.files
            .map(
              (f) => `<div class="run-row">
                        <span><code class="mono">${esc(f.file)}</code></span>
                        <span class="pill ${f.passed ? "passed" : "warning"}">Score ${f.score}/100 (${f.findings.length} notes)</span>
                      </div>`
            )
            .join("")}
        </section>

        <section class="card">
          <h3>Immutable Audit Trail</h3>
          <div style="max-height:360px;overflow-y:auto;margin-top:8px">
            ${auditData.audit
              .filter((a) => !state.search || JSON.stringify(a).toLowerCase().includes(state.search))
              .map(
                (a) => `<div class="run-row">
                          <div><b>${esc(a.action)}</b> · <code class="mono">${esc(a.target)}</code><br><small style="color:var(--muted)">${esc(a.actor)} — ${esc(a.detail)}</small></div>
                          <small>${esc(a.created_at.slice(11, 19))}</small>
                        </div>`
              )
              .join("")}
          </div>
        </section>
      </div>
    `;

    $$("[data-rotate]").forEach((btn) => {
      btn.onclick = async () => {
        await api(`/api/secrets/${encodeURIComponent(btn.dataset.rotate)}/rotate`, { method: "POST" });
        toast(`Rotated ${btn.dataset.rotate}`);
        renderSecurityPage();
      };
    });

    $("#add-secret-form").onsubmit = async (e) => {
      e.preventDefault();
      await api("/api/secrets", {
        method: "POST",
        body: JSON.stringify({
          name: $("#sec-name").value.trim(),
          scope: $("#sec-scope").value,
          description: $("#sec-desc").value.trim(),
          required: true,
          configured: true,
        }),
      });
      toast("Added secret metadata");
      renderSecurityPage();
    };

    $("#oidc-form").onsubmit = async (e) => {
      e.preventDefault();
      const res = await api("/api/generators/oidc", {
        method: "POST",
        body: JSON.stringify({
          aws_account_id: $("#oi-acc").value.trim(),
          aws_region: $("#oi-reg").value.trim(),
          github_owner: $("#oi-own").value.trim(),
          github_repo: $("#oi-rep").value.trim(),
          branch: $("#oi-br").value.trim(),
          ecr_repo: "shipyard-app",
          ec2_instance_id: $("#oi-ec2").value.trim(),
        }),
      });
      $("#oidc-out").innerHTML = `
        <div style="display:flex;justify-content:space-between;align-items:center">
          <b>Role ARN: <code class="mono">${esc(res.role_arn)}</code></b>
          <button class="btn butter sm" type="button" id="copy-oidc-cli">Copy CLI</button>
        </div>
        <pre style="max-height:170px">${esc(JSON.stringify(res.trust_policy, null, 2))}</pre>
        <pre style="max-height:170px">${esc(res.cli_commands)}</pre>`;
      $("#copy-oidc-cli").onclick = () => copyText(res.cli_commands, "Copied AWS CLI commands");
    };

    $("#leak-scan-btn").onclick = async () => {
      const res = await api("/api/lint/scan", {
        method: "POST",
        body: JSON.stringify({ content: $("#leak-input").value, kind: "auto" }),
      });
      $("#leak-out").innerHTML = `
        <span class="pill ${res.passed ? "passed" : "failed"}">Score ${res.score}/100 · ${res.detected_kind}</span>
        ${
          res.findings.length
            ? res.findings.map((f) => `<div style="margin-top:6px;font-size:0.84rem"><b>[${esc(f.severity)}]</b> ${esc(f.message)}</div>`).join("")
            : '<div style="margin-top:6px;font-size:0.84rem">No leaks or policy violations detected.</div>'
        }`;
    };
  }

  /* =========================================================================
   * PAGE 6: /analytics (DORA Metrics, Stage Bottlenecks, Cost Estimator)
   * ========================================================================= */
  async function renderAnalyticsPage() {
    const data = await api("/api/analytics");
    const d = data.dora;
    const st = d.stage_averages || { test: 0, build: 0, push: 0, deploy: 0 };
    const totalStage = Math.max(1, st.test + st.build + st.push + st.deploy);

    $("#app-root").innerHTML = `
      <div class="page-head">
        <div>
          <h1>DORA Metrics, SLA &amp; AWS Cost Analytics</h1>
          <p>Measure the PRD <code class="mono">&lt; 5 minute</code> pipeline goal, stage bottlenecks, MTTR, and monthly AWS spend.</p>
        </div>
        <div style="display:flex;gap:8px">
          <a class="btn butter sm" href="/api/analytics/export?fmt=csv">Export CSV</a>
          <a class="btn cobalt sm" href="/api/analytics/export?fmt=json">Export JSON</a>
        </div>
      </div>

      <div class="grid-4" style="margin-bottom:16px">
        <div class="card cobalt"><small>Avg Lead Time</small><div class="kpi-val">${d.avg_lead_time_seconds}s</div><small>${d.under_5_min_goal ? "Meets < 300s PRD goal" : "Above 300s goal"}</small></div>
        <div class="card butter"><small>Deploy Success Rate</small><div class="kpi-val">${d.deploy_success_rate_pct}%</div><small>${d.total_deploys} deploys total</small></div>
        <div class="card magenta"><small>Mean Time to Recovery</small><div class="kpi-val">${d.mttr_seconds}s</div><small>Auto-rollback via SSM</small></div>
        <div class="card periwinkle"><small>SLA Uptime</small><div class="kpi-val">${d.sla_uptime_pct}%</div><small>CFR: ${d.change_failure_rate_pct}%</small></div>
      </div>

      <div class="grid-2">
        <section class="card">
          <h3>Stage Bottleneck Breakdown</h3>
          <p style="font-size:0.85rem;color:var(--muted)">Average seconds spent per pipeline gate</p>
          <div class="layer-bar" style="height:20px;margin:14px 0">
            <div style="width:${Math.round((st.test / totalStage) * 100)}%;background:#FFE8A3" title="Test ${st.test}s"></div>
            <div style="width:${Math.round((st.build / totalStage) * 100)}%;background:#1D3CFF" title="Build ${st.build}s"></div>
            <div style="width:${Math.round((st.push / totalStage) * 100)}%;background:#D6DDFF" title="Push ${st.push}s"></div>
            <div style="width:${Math.round((st.deploy / totalStage) * 100)}%;background:#FF3D9A" title="Deploy ${st.deploy}s"></div>
          </div>
          <div class="run-row"><span>1. Lint &amp; Pytest</span><b>${st.test}s</b></div>
          <div class="run-row"><span>2. Docker Buildx (cached)</span><b>${st.build}s</b></div>
          <div class="run-row"><span>3. Amazon ECR Push</span><b>${st.push}s</b></div>
          <div class="run-row"><span>4. SSM Deploy &amp; /health</span><b>${st.deploy}s</b></div>

          <h4 style="margin-top:16px">Incident &amp; Recovery Timeline</h4>
          ${data.incidents
            .map(
              (inc) => `<div class="run-row">
                          <span><b>#${inc.run_number}</b> ${esc(inc.branch)} (<code class="mono">${esc(inc.commit_sha)}</code>)</span>
                          ${fmtStatus(inc.status, inc.failed_stage)}
                        </div>`
            )
            .join("") || "<p>Zero incidents recorded.</p>"}
        </section>

        <section class="card butter">
          <h3>Monthly AWS + GitHub Actions Cost Estimator</h3>
          <form id="cost-form" class="grid-2">
            <div><label class="fld">Deploys / day</label><input class="f" id="c-dep" type="number" value="6" min="1"></div>
            <div><label class="fld">Avg Build (mins)</label><input class="f" id="c-min" type="number" step="0.5" value="3.5"></div>
            <div><label class="fld">Image Size (MB)</label><input class="f" id="c-mb" type="number" value="182"></div>
            <div><label class="fld">EC2 Instance</label>
              <select class="f" id="c-ec2">
                <option value="t3.micro">t3.micro</option>
                <option value="t3.small" selected>t3.small</option>
                <option value="t3.medium">t3.medium</option>
                <option value="c6i.large">c6i.large</option>
              </select>
            </div>
            <div style="grid-column:1/-1"><button class="btn cobalt" type="submit">Calculate monthly cost</button></div>
          </form>
          <div id="cost-out" style="margin-top:12px"></div>
        </section>
      </div>
    `;

    async function calcCost() {
      const res = await api("/api/analytics/cost", {
        method: "POST",
        body: JSON.stringify({
          deploys_per_day: Number($("#c-dep").value),
          avg_build_minutes: Number($("#c-min").value),
          image_size_mb: Number($("#c-mb").value),
          ec2_instance: $("#c-ec2").value,
          retained_images: 20,
        }),
      });
      $("#cost-out").innerHTML = `
        <div class="kpi-val">$${res.total_monthly_usd.toFixed(2)} / mo</div>
        <div class="run-row"><span>EC2 Compute</span><b>$${res.ec2_compute_usd.toFixed(2)}</b></div>
        <div class="run-row"><span>EBS Volume (30 GB gp3)</span><b>$${res.ebs_storage_usd.toFixed(2)}</b></div>
        <div class="run-row"><span>ECR Storage (${res.ecr_gb_stored} GB)</span><b>$${res.ecr_storage_usd.toFixed(2)}</b></div>
        <div class="run-row"><span>GHA Minutes (${res.github_actions_minutes} min)</span><b>$${res.github_actions_overage_usd.toFixed(2)}</b></div>
      `;
    }
    $("#cost-form").onsubmit = (e) => {
      e.preventDefault();
      calcCost();
    };
    calcCost();
  }

  /* =========================================================================
   * PAGE 7: /tools (Config Studio, YAML Linter & Slack/Email Alerts)
   * ========================================================================= */
  async function renderToolsPage() {
    const notifs = await api("/api/notifications");

    $("#app-root").innerHTML = `
      <div class="page-head">
        <div>
          <h1>Config Studio, Linter &amp; Failure Notifications</h1>
          <p>Generate tailored <code class="mono">Dockerfile</code>, <code class="mono">ci.yml</code>, and <code class="mono">deploy.yml</code> manifests, lint YAML, and test Slack/Email alerts.</p>
        </div>
      </div>

      <section class="card">
        <h3>Interactive Pipeline Config Studio</h3>
        <form id="studio-form" class="grid-4" style="margin-top:10px">
          <div><label class="fld">Python Version</label>
            <select class="f" id="st-py"><option value="3.11">3.11</option><option value="3.12" selected>3.12</option><option value="3.13">3.13</option></select>
          </div>
          <div><label class="fld">App Port</label><input class="f" id="st-port" type="number" value="8000"></div>
          <div><label class="fld">AWS Region</label><input class="f" id="st-reg" value="us-east-1"></div>
          <div><label class="fld">ECR Repo</label><input class="f" id="st-ecr" value="shipyard-app"></div>
          <label style="display:flex;align-items:center;gap:8px;font-weight:600"><input type="checkbox" id="st-nonroot" checked> Non-root USER</label>
          <label style="display:flex;align-items:center;gap:8px;font-weight:600"><input type="checkbox" id="st-cache" checked> Buildx GHA cache</label>
          <label style="display:flex;align-items:center;gap:8px;font-weight:600"><input type="checkbox" id="st-rb" checked> Auto-rollback</label>
          <label style="display:flex;align-items:center;gap:8px;font-weight:600"><input type="checkbox" id="st-slack" checked> Slack failure alert</label>
          <div style="grid-column:1/-1"><button class="btn cobalt" type="submit">Generate manifests</button></div>
        </form>
        <div class="grid-3" id="studio-out" style="margin-top:14px"></div>
      </section>

      <div class="grid-2" style="margin-top:16px">
        <section class="card periwinkle">
          <h3>Slack &amp; Email Alert Designer</h3>
          <form id="notif-form">
            <div class="grid-2">
              <div><label class="fld">Channel</label>
                <select class="f" id="nf-ch"><option value="slack">Slack Webhook</option><option value="email">Email On-Call</option></select>
              </div>
              <div><label class="fld">Severity</label>
                <select class="f" id="nf-sev"><option value="critical">critical</option><option value="warning">warning</option><option value="info">info</option></select>
              </div>
            </div>
            <label class="fld">Target</label><input class="f" id="nf-tgt" value="#ops-deploys" required>
            <label class="fld">Message</label><input class="f" id="nf-msg" value="Health check failed on /health; auto-rollback restored previous tag." required>
            <button class="btn" style="margin-top:10px" type="submit">Send test alert</button>
          </form>
          <div id="notif-list" style="margin-top:14px;max-height:220px;overflow-y:auto">
            ${renderNotifRows(notifs.notifications)}
          </div>
        </section>

        <section class="card">
          <h3>Workflow YAML &amp; Dockerfile Linter</h3>
          <textarea class="f" id="lint-txt">name: Test
on: [push]
jobs:
  build:
    runs-on: ubuntu-22.04
    steps:
      - uses: actions/checkout@v4.2.2</textarea>
          <button class="btn cobalt sm" style="margin-top:8px" type="button" id="lint-run-btn">Validate syntax &amp; rules</button>
          <div id="lint-res" style="margin-top:10px"></div>
        </section>
      </div>
    `;

    function renderNotifRows(list) {
      return list
        .map(
          (n) => `<div class="run-row">
                    <div><b>${esc(n.title)}</b> (${esc(n.channel)} → ${esc(n.target)})<br><small>${esc(n.message)}</small></div>
                    <span class="pill ${n.severity === "critical" ? "failed" : n.severity === "warning" ? "warning" : "passed"}">${esc(n.severity)}</span>
                  </div>`
        )
        .join("");
    }

    async function runStudio() {
      const res = await api("/api/generators/config-studio", {
        method: "POST",
        body: JSON.stringify({
          python_version: $("#st-py").value,
          app_port: Number($("#st-port").value),
          aws_region: $("#st-reg").value.trim(),
          ecr_repo: $("#st-ecr").value.trim(),
          non_root: $("#st-nonroot").checked,
          use_buildx_cache: $("#st-cache").checked,
          enable_ruff: true,
          min_coverage: 80,
          auto_rollback: $("#st-rb").checked,
          slack_alerts: $("#st-slack").checked,
        }),
      });
      $("#studio-out").innerHTML = [
        ["Dockerfile", res.dockerfile],
        ["ci.yml", res.ci_yml],
        ["deploy.yml", res.deploy_yml],
      ]
        .map(
          ([title, code]) => `<div class="card butter">
                                <div class="pin-top-actions"><b>${title}</b><button class="btn cobalt sm" type="button" data-copy-code="${esc(title)}">Copy</button></div>
                                <pre style="max-height:240px">${esc(code)}</pre>
                              </div>`
        )
        .join("");
      const map = { Dockerfile: res.dockerfile, "ci.yml": res.ci_yml, "deploy.yml": res.deploy_yml };
      $$("[data-copy-code]").forEach((b) => {
        b.onclick = () => copyText(map[b.dataset.copyCode], `Copied ${b.dataset.copyCode}`);
      });
    }

    $("#studio-form").onsubmit = (e) => {
      e.preventDefault();
      runStudio();
    };
    runStudio();

    $("#notif-form").onsubmit = async (e) => {
      e.preventDefault();
      const res = await api("/api/notifications/test", {
        method: "POST",
        body: JSON.stringify({
          channel: $("#nf-ch").value,
          severity: $("#nf-sev").value,
          webhook_or_email: $("#nf-tgt").value.trim(),
          message: $("#nf-msg").value.trim(),
        }),
      });
      $("#notif-list").innerHTML = renderNotifRows(res.notifications);
      toast("Test alert recorded");
    };

    $("#lint-run-btn").onclick = async () => {
      const res = await api("/api/lint/scan", {
        method: "POST",
        body: JSON.stringify({ content: $("#lint-txt").value, kind: "auto" }),
      });
      $("#lint-res").innerHTML = `<span class="pill ${res.passed ? "passed" : "failed"}">Valid: ${res.passed} · Score ${res.score}/100</span>` +
        res.findings.map((f) => `<div style="margin-top:6px;font-size:0.84rem"><b>${esc(f.severity)}</b>: ${esc(f.message)}</div>`).join("");
    };
  }

  /* =========================================================================
   * PAGE 8: /docs-hub (Architecture Explorer, Checklist, Runbooks, Repo Files)
   * ========================================================================= */
  async function renderDocsHubPage() {
    const checklist = await api("/api/checklist");
    const completedCount = checklist.items.filter((i) => i.completed).length;

    const archNodes = {
      github: {
        title: "GitHub (main + PRs)",
        detail: "Pull requests trigger ci.yml (ruff + pytest). Merges to main trigger deploy.yml with OIDC id-token: write.",
        iam: "No AWS credentials needed for PR CI.",
      },
      actions: {
        title: "GitHub Actions Runner (ubuntu-22.04)",
        detail: "Runs lint/tests, assumes AWS IAM role via OIDC, builds multi-stage image with Buildx GHA cache.",
        iam: "sts:AssumeRoleWithWebIdentity scoped to repo:owner/repo:ref:refs/heads/main",
      },
      ecr: {
        title: "Amazon ECR",
        detail: "Private container registry with AES256 encryption and scanOnPush=true. Stores :sha and :latest tags.",
        iam: "ecr:GetAuthorizationToken, PutImage, UploadLayerPart, InitiateLayerUpload",
      },
      ssm: {
        title: "AWS SSM Run Command",
        detail: "Executes deploy.sh <sha> on EC2 without opening SSH port 22. Polls /health and auto-runs rollback.sh on failure.",
        iam: "ssm:SendCommand scoped to target EC2 instance ARN & AWS-RunShellScript",
      },
      ec2: {
        title: "EC2 Docker Runtime",
        detail: "Ubuntu 22.04 host with EC2 instance profile (ECR ReadOnly + SSM Core). Loads out-of-image /etc/shipyard/app.env.",
        iam: "AmazonEC2ContainerRegistryReadOnly + AmazonSSMManagedInstanceCore",
      },
    };

    const runbooks = [
      {
        title: "OIDC Error: Not authorized to perform sts:AssumeRoleWithWebIdentity",
        cause: "Trust policy `sub` condition does not match repository owner/name or branch (`refs/heads/main`), or `permissions: id-token: write` is missing.",
        fix: "Verify `token.actions.githubusercontent.com:sub` matches `repo:OWNER/REPO:ref:refs/heads/main` and add `id-token: write` to deploy.yml.",
      },
      {
        title: "SSM Error: TargetNotConnected / Instance not reachable",
        cause: "EC2 lacks `AmazonSSMManagedInstanceCore` IAM profile or `amazon-ssm-agent` is stopped.",
        fix: "sudo systemctl enable --now amazon-ssm-agent && aws ssm describe-instance-information",
      },
      {
        title: "Docker Error: Bind for 0.0.0.0:8000 failed: port is already allocated",
        cause: "Previous container wasn't stopped or another process holds port 8000.",
        fix: "docker rm -f shipyard-app || sudo fuser -k 8000/tcp",
      },
      {
        title: "EC2 Disk Full from unpruned ECR images",
        cause: "Repeated deploys accumulate dangling layers on the 30 GB root volume.",
        fix: "docker image prune -af --filter 'until=24h' && df -h",
      },
    ];

    const sel = archNodes[state.selectedArchNode] || archNodes.github;

    $("#app-root").innerHTML = `
      <div class="page-head">
        <div>
          <h1>Architecture, Setup Checklist &amp; Troubleshooting Runbooks</h1>
          <p>Interactive pipeline explorer, Phases 1–8 checklist (${completedCount}/${checklist.items.length} done), and live repo viewer.</p>
        </div>
      </div>

      <section class="card cobalt" style="margin-bottom:16px">
        <small style="opacity:0.8">CLICK ANY PIPELINE NODE TO INSPECT IAM &amp; FAILURE MODES</small>
        <div class="stage-flow" style="margin-top:12px">
          ${Object.entries(archNodes)
            .map(
              ([k, v]) => `<button type="button" class="stage-node ${state.selectedArchNode === k ? "selected" : ""}" data-arch="${k}">
                             <b>${esc(v.title)}</b>
                           </button>`
            )
            .join("")}
        </div>
        <div style="background:rgba(255,255,255,0.14);padding:14px;border-radius:18px;margin-top:10px">
          <h3 style="font-size:1.05rem">${esc(sel.title)}</h3>
          <p style="margin:6px 0">${esc(sel.detail)}</p>
          <div class="mono" style="font-size:0.82rem">IAM Scope: ${esc(sel.iam)}</div>
        </div>
      </section>

      <div class="grid-2">
        <section class="card">
          <h3>Phases 1–8 Setup Checklist (${completedCount}/${checklist.items.length})</h3>
          <div style="margin-top:8px">
            ${checklist.items
              .map(
                (item) => `<label class="checklist-item">
                             <input type="checkbox" data-chk="${esc(item.id)}" ${item.completed ? "checked" : ""}>
                             <div>
                               <div style="font-size:0.74rem;font-weight:700;color:var(--a)">${esc(item.phase)}</div>
                               <div style="font-size:0.9rem">${esc(item.title)}</div>
                             </div>
                           </label>`
              )
              .join("")}
          </div>
        </section>

        <section class="card butter">
          <h3>Troubleshooting Runbooks</h3>
          ${runbooks
            .filter((r) => !state.search || (r.title + r.cause + r.fix).toLowerCase().includes(state.search))
            .map(
              (r) => `<div style="border-bottom:1px solid var(--border);padding:10px 0">
                        <b>${esc(r.title)}</b>
                        <p style="margin:4px 0;font-size:0.85rem">${esc(r.cause)}</p>
                        <pre>${esc(r.fix)}</pre>
                      </div>`
            )
            .join("")}
        </section>
      </div>

      <section class="card" style="margin-top:16px">
        <div class="pin-top-actions">
          <h3>Live Repository Files</h3>
          <div style="display:flex;gap:6px;flex-wrap:wrap">
            <button class="btn butter sm" type="button" data-repo-file="dockerfile">Dockerfile</button>
            <button class="btn butter sm" type="button" data-repo-file="ci">ci.yml</button>
            <button class="btn butter sm" type="button" data-repo-file="deploy">deploy.yml</button>
            <button class="btn butter sm" type="button" data-repo-file="deploy_sh">deploy.sh</button>
            <button class="btn butter sm" type="button" data-repo-file="rollback_sh">rollback.sh</button>
          </div>
        </div>
        <pre id="repo-file-pre" style="max-height:320px;margin-top:12px">Select a repository file above to inspect its contents.</pre>
      </section>
    `;

    $$("[data-arch]").forEach((b) => {
      b.onclick = () => {
        state.selectedArchNode = b.dataset.arch;
        renderDocsHubPage();
      };
    });

    $$("[data-chk]").forEach((cb) => {
      cb.onchange = async () => {
        await api("/api/checklist/toggle", {
          method: "POST",
          body: JSON.stringify({ item_id: cb.dataset.chk, completed: cb.checked }),
        });
        toast("Checklist updated");
        renderDocsHubPage();
      };
    });

    $$("[data-repo-file]").forEach((btn) => {
      btn.onclick = async () => {
        const res = await fetch(`/api/repo-file/${btn.dataset.repoFile}`);
        $("#repo-file-pre").textContent = await res.text();
      };
    });
  }

  async function renderPage() {
    const routes = {
      "/": renderBoardPage,
      "/pipelines": renderPipelinesPage,
      "/images": renderImagesPage,
      "/infrastructure": renderInfrastructurePage,
      "/security": renderSecurityPage,
      "/analytics": renderAnalyticsPage,
      "/tools": renderToolsPage,
      "/docs-hub": renderDocsHubPage,
    };
    const fn = routes[state.path] || renderBoardPage;
    try {
      await fn();
    } catch (err) {
      $("#app-root").innerHTML = `<div class="card"><h3>Error loading page</h3><p>${esc(err.message)}</p></div>`;
    }
  }

  // Boot
  updateActiveNav();
  refreshHeaderAndPage();
})();
