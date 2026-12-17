// Keystone web app. Plain JS, no build step. Every value from customer metadata goes through esc().
"use strict";

const $ = (sel, root = document) => root.querySelector(sel);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const pct = (a, b) => (b ? Math.round((100 * a) / b) : 0);
const state = { project: null, view: "overview", config: { allow_paths: true, targets: [] }, selected: null };

async function api(path, options = {}) {
  const res = await fetch(path, { headers: options.body && !(options.body instanceof FormData) ? { "Content-Type": "application/json" } : {}, ...options });
  if (!res.ok) {
    let detail = res.statusText;
    try { detail = (await res.json()).detail || detail; } catch (_) { /* not JSON */ }
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return res.headers.get("content-type")?.includes("json") ? res.json() : res;
}
const P = (suffix = "") => `/api/projects/${encodeURIComponent(state.project)}${suffix}`;
const post = (path, body) => api(path, { method: "POST", body: JSON.stringify(body) });
const reviewer = () => $("#reviewer").value.trim() || "anonymous";

function toast(msg, err = false) {
  const d = document.createElement("div");
  d.textContent = msg;
  if (err) d.className = "err";
  $("#toast").append(d);
  setTimeout(() => d.remove(), err ? 7000 : 3500);
}
const badge = (text, cls = text) => `<span class="badge ${esc(cls)}">${esc(text)}</span>`;
const conf = (c) => (c == null ? "" : `<div class="row small"><div class="bar" style="width:70px"><i style="width:${Math.round(c * 100)}%"></i></div>${Math.round(c * 100)}%</div>`);
const loading = () => { $("#view").innerHTML = `<p class="muted spinner">Loading</p>`; };

// --- shell ---------------------------------------------------------------------------------------

async function loadProjects(select) {
  const projects = await api("/api/projects");
  const sel = $("#project");
  sel.innerHTML = projects.map((p) => `<option value="${esc(p.name)}">${esc(p.name)}</option>`).join("");
  // ?project=name in the URL (shareable links) wins, then the last project opened here.
  const wanted = select || new URLSearchParams(location.search).get("project") || localStorage.getItem("ks.project");
  state.project = (projects.find((p) => p.name === wanted) || projects[0] || {}).name || null;
  if (state.project) sel.value = state.project;
  sel.hidden = !projects.length;
  const current = projects.find((p) => p.name === state.project);
  $("#project-meta").textContent = current ? `${current.source || ""} · discovered ${(current.discovered_at || "").replace("T", " ").slice(0, 16)}` : "";
  $("#project-meta").title = $("#project-meta").textContent;
  return projects;
}

function setView(view) {
  state.view = view;
  location.hash = view;
  document.querySelectorAll("#tabs button").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.view === view)));
  render();
}

async function render() {
  if (!state.project) return renderEmpty();
  loading();
  try {
    await VIEWS[state.view]();
  } catch (e) {
    $("#view").innerHTML = `<div class="panel"><p class="error">${esc(e.message)}</p></div>`;
  }
}

function renderEmpty() {
  $("#view").innerHTML = `<div class="panel empty"><h2>No project yet</h2>
    <p class="muted">Connect a data project: Keystone reads its metadata (never data rows), builds the metadata graph,
    drafts the ontology and the governance report.</p>
    <button class="btn primary" id="empty-connect">Connect a project</button></div>`;
  $("#empty-connect").onclick = openConnect;
}

// --- overview ------------------------------------------------------------------------------------

async function overview() {
  const o = await api(P("/overview"));
  const c = o.counts;
  const subs = Object.entries(o.subdomains).sort((a, b) => b[1] - a[1]);
  const max = Math.max(1, ...subs.map((s) => s[1]));
  $("#view").innerHTML = `
    <div class="row"><h2>${esc(o.domain)}</h2><span class="muted">v${esc(o.version)} · owner ${esc(o.owner || "unassigned")}</span>
      <div class="grow"></div><button class="btn" id="rediscover">Run discovery again</button></div>
    <div class="cards">
      <div class="card"><div class="n">${c.concepts}</div><div class="l">concepts</div></div>
      <div class="card"><div class="n">${c.relationships}</div><div class="l">relationships</div></div>
      <div class="card"><div class="n">${c.metrics}</div><div class="l">metrics</div></div>
      <div class="card"><div class="n" style="color:var(--bad)">${c.conflicts}</div><div class="l">conflicting definitions</div></div>
      <div class="card"><div class="n">${pct(c.certified, c.items)}%</div><div class="l">certified (${c.certified}/${c.items})</div><div class="bar"><i style="width:${pct(c.certified, c.items)}%"></i></div></div>
      <div class="card"><div class="n">${c.golden_pass}/${c.golden_total}</div><div class="l">golden questions passing</div></div>
      <div class="card"><div class="n">${o.severity.high}</div><div class="l">high governance findings</div></div>
      <div class="card"><div class="n">${c.gaps}</div><div class="l">open knowledge gaps</div></div>
    </div>
    <div class="grid2">
      <div class="panel"><h3>What discovery read</h3><ul class="list small">${o.log.map((l) => `<li>${esc(l.replace(/^> /, ""))}</li>`).join("")}</ul></div>
      <div>
        ${subs.length > 1 ? `<div class="panel"><h3>Subdomains</h3>${subs.map(([k, v]) => `<div class="row small"><span style="width:180px">${esc(k)}</span><div class="bar grow"><i style="width:${(100 * v) / max}%"></i></div><span>${v}</span></div>`).join("")}</div>` : ""}
        <div class="panel"><h3>Governance</h3><table>${Object.entries(o.governance).map(([k, v]) => `<tr><td>${esc(k)}</td><td>${esc(v)}</td></tr>`).join("")}</table></div>
      </div>
    </div>
    <div class="panel"><h3>Drafting notes</h3><ul class="list small">${[...o.findings, ...o.lint].slice(0, 40).map((f) => `<li>${esc(f)}</li>`).join("") || '<li class="muted">None.</li>'}</ul></div>`;
  $("#rediscover").onclick = async () => {
    toast("Running discovery…");
    try { await post(P("/rediscover"), {}); toast("Discovery complete"); render(); } catch (e) { toast(e.message, true); }
  };
}

// --- ontology ------------------------------------------------------------------------------------

async function ontology() {
  const [ont, graph] = await Promise.all([api(P("/ontology")), api(P("/graph"))]);
  const subdomains = [...new Set(ont.concepts.map((c) => c.subdomain).filter(Boolean))].sort();
  $("#view").innerHTML = `
    <div class="grid3">
      <div class="panel">
        <div class="row"><input id="q" placeholder="Search" class="grow" style="width:100%"></div>
        ${subdomains.length ? `<select id="sub" style="width:100%;margin-top:8px"><option value="">All subdomains</option>${subdomains.map((s) => `<option>${esc(s)}</option>`).join("")}</select>` : ""}
        <div class="row" style="margin-top:8px"><button class="btn small" id="tab-c" aria-pressed="true">Concepts (${ont.concepts.length})</button>
          <button class="btn small" id="tab-m">Metrics (${ont.metrics.length})</button></div>
        <ul class="list scroll" id="items" style="margin-top:8px"></ul>
      </div>
      <div><svg class="graph" id="graph" role="img" aria-label="Concept graph"></svg>
        <div class="row small muted"><span id="graph-note" class="grow"></span>
          <label class="row" id="whole-wrap" hidden><input type="checkbox" id="whole"> whole model</label></div>
        <p class="small muted">Green: certified · blue: draft · dashed: link inferred from names. Drag to pan, scroll to zoom, click a concept.</p></div>
      <div class="panel scroll" id="detail"><p class="muted">Select a concept or a metric.</p></div>
    </div>`;
  let mode = "c";
  const list = () => {
    const q = $("#q").value.toLowerCase();
    const sub = $("#sub")?.value || "";
    const rows = mode === "c"
      ? ont.concepts.filter((c) => (!sub || c.subdomain === sub) && (c.name.toLowerCase().includes(q) || (c.definition || "").toLowerCase().includes(q)))
          .map((c) => `<li class="clickable" data-c="${esc(c.name)}"><div class="row"><b>${esc(c.name)}</b>${badge(c.status)}</div><div class="small muted">${esc(c.identity_key ? "identified by " + c.identity_key : "no single key")} · ${c.properties} properties</div></li>`)
      : ont.metrics.filter((m) => m.id.includes(q) || m.label.toLowerCase().includes(q))
          .map((m) => `<li class="clickable" data-m="${esc(m.id)}"><div class="row"><b>${esc(m.label)}</b>${badge(m.status)}${m.language !== "sql" ? badge(m.language, "draft") : ""}</div><div class="small muted">${esc(m.id)} · on ${esc(m.base)}</div></li>`);
    $("#items").innerHTML = rows.join("") || '<li class="muted">Nothing matches.</li>';
    state.redraw = () => drawGraph(graph, $("#sub")?.value || "", (name) => showConcept(name));
    state.redraw();
  };
  $("#q").oninput = list;
  if ($("#sub")) $("#sub").onchange = list;
  $("#tab-c").onclick = () => { mode = "c"; list(); };
  $("#tab-m").onclick = () => { mode = "m"; list(); };
  $("#items").onclick = (ev) => {
    const li = ev.target.closest("li");
    if (li?.dataset.c) showConcept(li.dataset.c);
    if (li?.dataset.m) showMetric(li.dataset.m);
  };
  list();
  if (!state.selected || !ont.concepts.some((c) => c.name === state.selected)) {
    // Open on the most connected concept: the best first view of the model.
    const degree = (n) => ont.relationships.filter((r) => r.from === n || r.to === n).length;
    state.selected = [...ont.concepts].sort((a, b) => degree(b.name) - degree(a.name))[0]?.name || null;
  }
  if (state.selected) showConcept(state.selected);
}

async function showConcept(name) {
  const moved = state.selected !== name;
  state.selected = name;
  if (moved && state.ego && state.redraw) state.redraw();  // large model: re-centre the neighbourhood
  document.querySelectorAll("#graph .node").forEach((n) => n.classList.toggle("sel", n.dataset.id === name));
  const c = await api(P(`/concepts/${encodeURIComponent(name)}`));
  const label = c.label || {};
  $("#detail").innerHTML = `
    <div class="row"><h2>${esc(name)}</h2>${badge(c.status)}${label.fr ? `<span class="muted">${esc(label.fr)}</span>` : ""}</div>
    ${conf(c.confidence)}
    <p>${esc(c.definition || "No definition yet: add one before certifying.")}</p>
    <div class="row">${c.status !== "certified" ? `<button class="btn ok" data-act="certify" data-item="concept:${esc(name)}">Certify</button>` : ""}
      ${c.status !== "rejected" ? `<button class="btn bad" data-act="reject" data-item="concept:${esc(name)}">Reject</button>` : ""}</div>
    <h3 style="margin-top:12px">Identity</h3>
    <p class="small">${c.identity_key ? `Key <code>${esc(c.identity_key)}</code>` : "No single key"}${(c.identity_match || []).length ? ` · matched across systems on ${c.identity_match.map((m) => `<code>${esc(m)}</code>`).join(", ")}` : ""}</p>
    <ul class="list small">${(c.bindings || []).map((b) => { b = typeof b === "string" ? { table: b } : b; return `<li><code>${esc(b.table)}</code> ${b.layer ? badge(b.layer) : ""} ${b.grain ? `<span class="muted">one row per ${esc(b.grain.join(", "))}</span>` : ""}</li>`; }).join("")}</ul>
    <h3>Properties</h3>
    <table><tr><th>Name</th><th>Type</th><th>Notes</th></tr>${Object.entries(c.properties || {}).map(([k, p]) => `<tr><td><code>${esc(k)}</code></td><td>${esc(p.type || "string")}${p.values ? `<div class="small muted">${esc(p.values.join(", "))}</div>` : ""}</td><td>${p.classification ? badge(p.classification) : ""} ${p.unit ? badge(p.unit, "") : ""} <span class="small">${esc(p.description || "")}</span></td></tr>`).join("")}</table>
    <h3 style="margin-top:12px">Relationships</h3>
    <ul class="list small">${c.relationships.map((r) => `<li>${esc(r.id)} <span class="muted">(${esc(r.cardinality)})</span> ${badge(r.status)}<div class="muted">${esc(r.evidence.join(" · "))}</div></li>`).join("") || '<li class="muted">None.</li>'}</ul>
    <h3>Metrics</h3>
    <ul class="list small">${c.metrics.map((m) => `<li class="clickable" data-m="${esc(m.id)}"><b>${esc(m.label)}</b> ${badge(m.status)}<div><code>${esc(m.expr || "")}</code></div></li>`).join("") || '<li class="muted">None.</li>'}</ul>
    <h3>Constraints</h3>
    <ul class="list small">${c.constraints.map((k) => `<li>${esc(k.rule)} ${badge(k.status)}</li>`).join("") || '<li class="muted">None.</li>'}</ul>
    <h3>Evidence</h3>
    <ul class="list small">${(c.evidence || []).map((e) => `<li><code>${esc(e.source)}${e.line ? ":" + e.line : ""}</code> <span class="muted">${esc(e.detail || "")}</span></li>`).join("")}</ul>`;
  bindDetail();
}

async function showMetric(id) {
  const m = await api(P(`/metrics/${encodeURIComponent(id)}`));
  const label = (m.label || {}).en || id;
  $("#detail").innerHTML = `
    <div class="row"><h2>${esc(label)}</h2>${badge(m.status)}${m.language !== "sql" ? badge(m.language, "draft") : ""}</div>
    ${conf(m.confidence)}
    <p class="small muted"><code>${esc(id)}</code> on ${esc(m.base)}${m.owner ? " · owner " + esc(m.owner) : ""}</p>
    <p>${esc(m.description || "")}</p>
    ${m.expr ? `<pre>${esc(m.expr)}</pre>` : ""}
    ${m.status === "conflict" ? `<p class="error">Definitions disagree: resolve in the Review tab.</p>` + (m.alternatives || []).map((a) => `<div class="alt"><pre>${esc(a.expr)}</pre><div class="small">${esc(a.description || "")}</div></div>`).join("") : ""}
    <div class="row">${m.status === "draft" ? `<button class="btn ok" data-act="certify" data-item="metric:${esc(id)}">Certify</button><button class="btn bad" data-act="reject" data-item="metric:${esc(id)}">Reject</button>` : ""}</div>
    ${m.synonyms?.length ? `<p class="small">Also called: ${esc(m.synonyms.join(", "))}</p>` : ""}
    <h3>Dimensions</h3><p class="small">${esc(m.dimensions.join(", ") || "none")}</p>
    ${m.notes.length ? `<h3>Notes</h3><ul class="list small">${m.notes.map((n) => `<li>${esc(n.text)}</li>`).join("")}</ul>` : ""}
    <h3>Evidence</h3><ul class="list small">${(m.evidence || []).map((e) => `<li><code>${esc(e.source)}${e.line ? ":" + e.line : ""}</code> <span class="muted">${esc(e.detail || "")}</span></li>`).join("")}</ul>`;
  bindDetail();
}

function bindDetail() {
  $("#detail").onclick = async (ev) => {
    const b = ev.target.closest("[data-act]");
    const li = ev.target.closest("[data-m]");
    if (b) {
      try {
        await post(P("/review"), { item: b.dataset.item, action: b.dataset.act, by: reviewer() });
        toast(`${b.dataset.act === "certify" ? "Certified" : "Rejected"} ${b.dataset.item}`);
        render();
      } catch (e) { toast(e.message, true); }
    } else if (li) showMetric(li.dataset.m);
  };
}

// Force-directed layout in SVG: enough for a few hundred concepts, no dependency.
function drawGraph(graph, subdomain, onSelect) {
  const svg = $("#graph");
  let pool = graph.nodes.filter((n) => !subdomain || n.subdomain === subdomain);
  // Large models are unreadable as one picture: show the selected concept's neighbourhood (2 hops).
  const whole = $("#whole");
  state.ego = pool.length > 60 && !(whole && whole.checked);
  $("#whole-wrap").hidden = pool.length <= 60;
  if (whole) whole.onchange = () => state.redraw();
  if (state.ego && !pool.some((n) => n.id === state.selected)) {
    const degree = (id) => graph.edges.filter((e) => e.from === id || e.to === id).length;
    state.selected = [...pool].sort((a, b) => degree(b.id) - degree(a.id))[0]?.id || null;
  }
  if (state.ego && state.selected) {
    const expand = (set) => {
      const out = new Set(set);
      for (const e of graph.edges) if (set.has(e.from) || set.has(e.to)) { out.add(e.from); out.add(e.to); }
      return out;
    };
    const one = expand(new Set([state.selected]));
    const two = expand(one);
    const near = two.size > 40 ? one : two;  // around a hub, one hop is already plenty
    const total = pool.length;
    pool = pool.filter((n) => near.has(n.id));
    $("#graph-note").textContent = `Neighbourhood of ${state.selected}: ${pool.length} of ${total} concepts. Select another concept to move.`;
  } else {
    $("#graph-note").textContent = `${pool.length} concepts`;
  }
  const nodes = pool.map((n) => ({ ...n }));
  const ids = new Map(nodes.map((n, i) => [n.id, i]));
  const edges = graph.edges.filter((e) => ids.has(e.from) && ids.has(e.to));
  const W = 1000, H = 700;
  nodes.forEach((n, i) => { const a = (2 * Math.PI * i) / nodes.length; n.x = W / 2 + 280 * Math.cos(a); n.y = H / 2 + 220 * Math.sin(a); n.vx = 0; n.vy = 0; });
  // Edge length grows with the graph, within readable bounds; the view is fitted afterwards.
  const k = Math.max(90, Math.min(170, Math.sqrt((W * H) / Math.max(nodes.length, 1)) * 0.5));
  for (let it = 0; it < 260; it++) {
    for (let i = 0; i < nodes.length; i++) {
      for (let j = i + 1; j < nodes.length; j++) {
        const a = nodes[i], b = nodes[j];
        let dx = a.x - b.x, dy = a.y - b.y, d2 = dx * dx + dy * dy || 0.01;
        const f = (k * k) / d2;
        a.vx += dx * f * 0.02; a.vy += dy * f * 0.02; b.vx -= dx * f * 0.02; b.vy -= dy * f * 0.02;
      }
    }
    for (const e of edges) {
      const a = nodes[ids.get(e.from)], b = nodes[ids.get(e.to)];
      const dx = b.x - a.x, dy = b.y - a.y, d = Math.sqrt(dx * dx + dy * dy) || 1;
      const f = (d - k) * 0.02;
      a.vx += (dx / d) * f; a.vy += (dy / d) * f; b.vx -= (dx / d) * f; b.vy -= (dy / d) * f;
    }
    const cool = 1 - it / 260;
    for (const n of nodes) {
      n.vx += (W / 2 - n.x) * 0.002; n.vy += (H / 2 - n.y) * 0.002;
      n.x += Math.max(-20, Math.min(20, n.vx)) * cool; n.y += Math.max(-20, Math.min(20, n.vy)) * cool;
      n.vx *= 0.5; n.vy *= 0.5;
    }
  }
  const r = (n) => 10 + Math.min(8, n.metrics * 2);
  const showVerbs = edges.length <= 40;
  const edgeSvg = (e) => {
    const a = nodes[ids.get(e.from)], b = nodes[ids.get(e.to)];
    const d = Math.hypot(b.x - a.x, b.y - a.y) || 1, rb = r(b) + 3;
    const x2 = b.x - ((b.x - a.x) / d) * rb, y2 = b.y - ((b.y - a.y) / d) * rb;  // stop at the target's edge
    const label = showVerbs ? `<text class="verb" x="${(a.x + b.x) / 2}" y="${(a.y + b.y) / 2 - 4}" text-anchor="middle">${esc(e.verb)}</text>` : "";
    return `<line class="edge ${e.inferred ? "inferred" : ""}" x1="${a.x}" y1="${a.y}" x2="${x2}" y2="${y2}" marker-end="url(#arrow)"><title>${esc(`${e.from} ${e.verb} ${e.to} (${e.cardinality})`)}</title></line>${label}`;
  };
  svg.innerHTML = `<defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" class="arrowhead"/></marker></defs>
    <g id="vp">${edges.map(edgeSvg).join("")}
    ${nodes.map((n) => `<g class="node ${esc(n.status)} ${n.id === state.selected ? "sel" : ""}" data-id="${esc(n.id)}" transform="translate(${n.x},${n.y})"><circle r="${r(n)}"><title>${esc(n.label)}</title></circle><text x="${r(n) + 4}" y="4">${esc(n.id)}</text></g>`).join("")}</g>`;
  // Fit the view to the laid-out graph, with room for labels.
  const xs = nodes.map((n) => n.x), ys = nodes.map((n) => n.y);
  const pad = 90, minX = Math.min(...xs, W / 2) - pad, minY = Math.min(...ys, H / 2) - pad;
  const w = Math.max(Math.max(...xs, W / 2) + pad + 80 - minX, 400), h = Math.max(Math.max(...ys, H / 2) + pad - minY, 300);
  let view = { x: minX, y: minY, w, h };
  const apply = () => svg.setAttribute("viewBox", `${view.x} ${view.y} ${view.w} ${view.h}`);
  apply();
  svg.onclick = (ev) => { const g = ev.target.closest(".node"); if (g) onSelect(g.dataset.id); };
  svg.onwheel = (ev) => {
    ev.preventDefault();
    const s = ev.deltaY > 0 ? 1.15 : 0.87;
    const rect = svg.getBoundingClientRect();
    const mx = view.x + ((ev.clientX - rect.left) / rect.width) * view.w, my = view.y + ((ev.clientY - rect.top) / rect.height) * view.h;
    view = { x: mx - (mx - view.x) * s, y: my - (my - view.y) * s, w: view.w * s, h: view.h * s };
    apply();
  };
  let drag = null;
  svg.onpointerdown = (ev) => { if (!ev.target.closest(".node")) drag = { x: ev.clientX, y: ev.clientY, v: { ...view } }; };
  svg.onpointermove = (ev) => {
    if (!drag) return;
    const rect = svg.getBoundingClientRect();
    view.x = drag.v.x - ((ev.clientX - drag.x) / rect.width) * view.w;
    view.y = drag.v.y - ((ev.clientY - drag.y) / rect.height) * view.h;
    apply();
  };
  svg.onpointerup = svg.onpointerleave = () => { drag = null; };
}

// --- review --------------------------------------------------------------------------------------

async function reviewView() {
  const ont = await api(P("/ontology"));
  const subdomains = [...new Set(ont.concepts.map((c) => c.subdomain).filter(Boolean))].sort();
  $("#view").innerHTML = `
    <div class="panel"><div class="row">
      <h2 class="grow">Review queue</h2>
      <select id="kind"><option value="">All kinds</option><option>concept</option><option>metric</option><option>relationship</option><option>constraint</option></select>
      ${subdomains.length ? `<select id="sub"><option value="">All subdomains</option>${subdomains.map((s) => `<option>${esc(s)}</option>`).join("")}</select>` : ""}
      <label class="small">Bulk certify at confidence ≥ <input id="thr" type="number" min="0" max="1" step="0.05" value="0.8" style="width:70px"></label>
      <button class="btn" id="bulk">Certify all above</button></div>
      <p class="small muted">Conflicts first, then by impact (golden questions and metrics that depend on the item), then lowest confidence.
        Decisions are recorded in the Activity log with the reviewer's name.</p></div>
    <div id="queue"></div>`;
  const load = async () => {
    const q = new URLSearchParams({ kind: $("#kind").value, subdomain: $("#sub")?.value || "" });
    const data = await api(P(`/queue?${q}`));
    $("#queue").innerHTML = `<p class="small muted">${data.total} open items${data.total > data.items.length ? `, showing ${data.items.length}` : ""}.</p>` +
      data.items.map((i) => `<div class="panel">
        <div class="row">${badge(i.kind, "")}<b>${esc(i.id)}</b>${badge(i.status)}${conf(i.confidence)}<span class="small muted">impact ${i.impact}</span>
          ${i.reasons.map((r) => badge(r, "draft")).join("")}<div class="grow"></div>
          ${i.status !== "conflict" ? `<button class="btn ok" data-act="certify" data-item="${esc(i.kind)}:${esc(i.id)}">Certify</button>
          <button class="btn bad" data-act="reject" data-item="${esc(i.kind)}:${esc(i.id)}">Reject</button>` : ""}</div>
        ${i.alternatives ? `<div class="alts">${i.alternatives.map((a, n) => `<div class="alt"><pre>${esc(a.expr)}</pre><div class="small">${esc(a.description || "")}</div>
            <button class="btn primary" data-resolve="${esc(i.id)}" data-pick="${n}">Keep this definition</button></div>`).join("")}</div>
          <label class="small">Business definition of the kept metric (optional) <input class="desc" data-for="${esc(i.id)}" style="width:100%"></label>` : ""}
      </div>`).join("");
  };
  $("#kind").onchange = load;
  if ($("#sub")) $("#sub").onchange = load;
  $("#queue").onclick = async (ev) => {
    const b = ev.target.closest("button");
    if (!b) return;
    try {
      if (b.dataset.resolve) {
        const description = $(`.desc[data-for="${CSS.escape(b.dataset.resolve)}"]`)?.value || null;
        await post(P("/review/resolve"), { metric: b.dataset.resolve, pick: Number(b.dataset.pick), by: reviewer(), description });
        toast(`Resolved ${b.dataset.resolve}`);
      } else {
        await post(P("/review"), { item: b.dataset.item, action: b.dataset.act, by: reviewer() });
        toast(`${b.dataset.act === "certify" ? "Certified" : "Rejected"} ${b.dataset.item}`);
      }
      load();
    } catch (e) { toast(e.message, true); }
  };
  $("#bulk").onclick = async () => {
    try {
      const r = await post(P("/review/bulk"), { threshold: Number($("#thr").value), by: reviewer() });
      toast(`Certified ${r.certified.length} items`);
      load();
    } catch (e) { toast(e.message, true); }
  };
  load();
}

// --- governance ----------------------------------------------------------------------------------

async function governanceView() {
  const g = await api(P("/governance"));
  $("#view").innerHTML = `
    <div class="grid2">
      <div class="panel"><h2>Coverage</h2><table>${Object.entries(g.stats).map(([k, v]) => `<tr><td>${esc(k)}</td><td><b>${esc(v)}</b></td></tr>`).join("")}</table></div>
      <div class="panel"><div class="row"><h2 class="grow">Findings</h2>
        <select id="sev"><option value="">All severities</option><option>high</option><option>medium</option><option>low</option></select></div>
        <p class="small muted">${g.total} findings. Categories with many findings are summarised as one systemic issue.</p>
        <div class="scroll"><table id="findings"></table></div></div>
    </div>`;
  const draw = () => {
    const sev = $("#sev").value;
    $("#findings").innerHTML = `<tr><th>Severity</th><th>Category</th><th>Asset</th><th>Finding</th></tr>` +
      g.findings.filter((f) => !sev || f.severity === sev).map((f) => `<tr><td>${badge(f.severity)}</td><td>${esc(f.category)}</td><td><code>${esc(f.asset)}</code></td><td>${esc(f.message)}</td></tr>`).join("");
  };
  $("#sev").onchange = draw;
  draw();
}

// --- lineage -------------------------------------------------------------------------------------

async function lineageView() {
  $("#view").innerHTML = `
    <div class="panel"><div class="row">
      <input id="asset" list="asset-list" placeholder="Search a table, column, measure or dashboard" class="grow" style="min-width:320px">
      <datalist id="asset-list"></datalist>
      <select id="dir"><option value="up">Upstream (where it comes from)</option><option value="down">Downstream (impact of a change)</option></select>
      <button class="btn primary" id="trace">Trace</button></div></div>
    <div id="lineage"></div>`;
  let timer;
  $("#asset").oninput = () => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const hits = await api(P(`/assets?q=${encodeURIComponent($("#asset").value)}`));
      $("#asset-list").innerHTML = hits.map((h) => `<option value="${esc(h.id)}">${esc(h.kind)}</option>`).join("");
    }, 200);
  };
  const trace = async () => {
    try {
      const l = await api(P(`/lineage?asset=${encodeURIComponent($("#asset").value)}&direction=${$("#dir").value}`));
      const a = l.asset;
      $("#lineage").innerHTML = `<div class="grid2">
        <div class="panel"><h3>${esc(a.id)}</h3><p>${esc(a.description || "")}</p>
          <p class="small">${a.owner ? "Owner " + esc(a.owner) + " · " : ""}${a.layer ? badge(a.layer, "") : ""} ${(a.classification || []).map((c) => badge(c)).join(" ")}</p>
          <p class="small muted">Seen in: ${esc((a.sources || []).join(", "))}${a.tags?.length ? " · tags " + esc(a.tags.join(", ")) : ""}</p>
          <pre>${esc(JSON.stringify(a.properties, null, 1))}</pre></div>
        <div class="panel"><h3>${l.direction === "up" ? "Upstream" : "Downstream impact"} (${l.nodes.length})</h3>
          <ul class="list tree">${l.nodes.map((n) => `<li style="padding-left:${(n.level - 1) * 18}px" class="clickable" data-id="${esc(n.id)}">
            ${badge(n.kind, "")} <code>${esc(n.id.split(":").slice(1).join(":"))}</code> ${(n.classification || []).map((c) => badge(c)).join(" ")}
            ${n.owner ? `<span class="small muted">· ${esc(n.owner)}</span>` : ""}</li>`).join("") || '<li class="muted">Nothing found.</li>'}</ul></div></div>`;
      $("#lineage .tree").onclick = (ev) => { const li = ev.target.closest("[data-id]"); if (li) { $("#asset").value = li.dataset.id; trace(); } };
    } catch (e) { toast(e.message, true); }
  };
  $("#trace").onclick = trace;
  $("#asset").onkeydown = (ev) => { if (ev.key === "Enter") trace(); };
}

// --- ask -----------------------------------------------------------------------------------------

async function askView() {
  $("#view").innerHTML = `
    <div class="grid2">
      <div>
        <div class="panel"><h2>Ask like an agent would</h2>
          <p class="small muted">Answers come only from governed definitions. No definition, no guess: the question becomes a knowledge gap.</p>
          <textarea id="question" rows="3" style="width:100%" placeholder="What is the 30+ day delinquency rate on mortgages by branch region?"></textarea>
          <div class="row end"><button class="btn primary" id="ask">Ask</button></div></div>
        <div id="answer"></div>
      </div>
      <div>
        <div class="panel"><div class="row"><h2 class="grow">Golden questions</h2><button class="btn" id="golden">Run</button></div><div id="golden-out"></div></div>
        <div class="panel"><h2>Knowledge gaps</h2><div id="gaps"></div></div>
      </div>
    </div>`;
  const ask = async () => {
    const question = $("#question").value.trim();
    if (!question) return;
    try {
      const a = await post(P("/ask"), { question });
      $("#answer").innerHTML = `<div class="panel answer ${esc(a.status)}">
        <div class="row">${badge(a.status)}${a.metric ? `<b>${esc(a.metric)}</b>` : ""}</div>
        <p>${esc(a.message)}</p>
        ${a.ambiguities.map((x) => `<p class="small" style="color:var(--warn)">⚠ ${esc(x)}</p>`).join("")}
        ${a.sql ? `<pre>${esc(a.sql)}</pre>` : ""}
        ${a.concepts.length ? `<p class="small">Concepts: ${esc(a.concepts.join(", "))}</p>` : ""}
        ${a.sources.length ? `<p class="small muted">Sources: ${esc(a.sources.join(" · "))}</p>` : ""}</div>`;
      loadGaps();
    } catch (e) { toast(e.message, true); }
  };
  const loadGolden = async () => {
    const rows = await api(P("/golden"));
    const pass = rows.filter((r) => r.outcome === "pass").length;
    $("#golden-out").innerHTML = rows.length ? `<p><b>${pass}/${rows.length}</b> passing</p><ul class="list small">${rows.map((r) => `<li>${badge(r.outcome)} ${esc(r.ask)}${r.detail ? `<div class="muted">${esc(r.detail)}</div>` : ""}</li>`).join("")}</ul>`
      : `<p class="muted small">No golden questions. Add them to keystone.yml, or connect Snowflake verified queries.</p>`;
  };
  const loadGaps = async () => {
    const gaps = await api(P("/gaps"));
    $("#gaps").innerHTML = gaps.length ? `<ul class="list small">${gaps.map((g) => `<li><b>${esc(g.question)}</b> <span class="muted">asked ${g.count}× · ${esc(g.reason)} · for ${esc(g.assignee || "owner")}</span></li>`).join("")}</ul>` : '<p class="muted small">None yet.</p>';
  };
  $("#ask").onclick = ask;
  $("#question").onkeydown = (ev) => { if (ev.key === "Enter" && !ev.shiftKey) { ev.preventDefault(); ask(); } };
  $("#golden").onclick = loadGolden;
  loadGolden();
  loadGaps();
}

// --- publish -------------------------------------------------------------------------------------

async function publishView() {
  const labels = { databricks: "Databricks (Metric Views, comments and tags, Pages)", osi: "Open Semantic Interchange", owl: "OWL + SKOS + SHACL", lineage: "Lineage (OpenLineage, graph, Mermaid)" };
  $("#view").innerHTML = `
    <div class="panel"><h2>Publish</h2>
      <p class="small muted">Generated from the ontology: conflicts and rejected items are never emitted, drafts are marked uncertified.
        Files are produced for review; nothing is written to a platform from here.</p>
      <div class="row">${state.config.targets.map((t) => `<button class="btn" data-t="${esc(t)}">${esc(labels[t] || t)}</button>`).join("")}
        <a class="btn" href="${P("/download/ontology")}">Download ontology + catalog</a></div></div>
    <div class="grid3" style="grid-template-columns:320px 1fr"><div class="panel"><ul class="list" id="files"><li class="muted">Choose a target.</li></ul></div>
      <div class="panel"><pre id="file" style="max-height:65vh">Select a file.</pre></div></div>`;
  $("#view").querySelector(".row").onclick = async (ev) => {
    const t = ev.target.closest("[data-t]")?.dataset.t;
    if (!t) return;
    const out = await api(P(`/compile/${t}`));
    $("#files").innerHTML = `<li><a class="btn primary" href="${P(`/download/${t}`)}">Download all (.zip)</a></li>` +
      out.files.map((f, i) => `<li class="clickable" data-i="${i}"><code>${esc(f.path)}</code> <span class="small muted">${f.size} chars</span></li>`).join("");
    $("#files").onclick = (e2) => { const li = e2.target.closest("[data-i]"); if (li) $("#file").textContent = out.files[Number(li.dataset.i)].content; };
    if (out.files[0]) $("#file").textContent = out.files[0].content;
  };
}

// --- activity ------------------------------------------------------------------------------------

async function activityView() {
  const rows = await api(P("/audit"));
  $("#view").innerHTML = `<div class="panel"><h2>Activity</h2><p class="small muted">Every discovery run and review decision, newest first.</p>
    <table><tr><th>When</th><th>Who</th><th>Action</th><th>Item</th></tr>${rows.map((r) => `<tr><td class="small">${esc((r.at || "").replace("T", " "))}</td><td>${esc(r.by || "")}</td><td>${esc(r.action)}</td><td><code>${esc(r.item || "")}</code></td></tr>`).join("")}</table></div>`;
}

const VIEWS = { overview, ontology, review: reviewView, governance: governanceView, lineage: lineageView, ask: askView, publish: publishView, activity: activityView };

// --- connect -------------------------------------------------------------------------------------

function openConnect() {
  $("#connect-error").textContent = "";
  const allow = state.config.allow_paths;
  $("#connect-path").disabled = !allow;
  document.querySelector('#connect-form input[value="path"]').disabled = !allow;
  if (!allow) document.querySelector('#connect-form input[value="upload"]').checked = true;
  $("#connect").showModal();
}

$("#connect-cancel").onclick = () => $("#connect").close();
$("#connect-form").onsubmit = async (ev) => {
  ev.preventDefault();
  const form = new FormData(ev.target);
  const name = form.get("name");
  const go = $("#connect-go");
  go.disabled = true;
  go.textContent = "Discovering…";
  try {
    if (form.get("mode") === "path") {
      await post("/api/projects", { name, path: form.get("path") });
    } else {
      const body = new FormData();
      body.append("name", name);
      for (const f of $("#connect-files").files) body.append("files", f);
      await api("/api/projects/upload", { method: "POST", body });
    }
    $("#connect").close();
    await loadProjects(name.toLowerCase().replace(/[^a-z0-9_-]+/g, "-").replace(/^-|-$/g, ""));
    localStorage.setItem("ks.project", state.project);
    setView("overview");
    toast("Discovery complete");
  } catch (e) {
    $("#connect-error").textContent = e.message;
  } finally {
    go.disabled = false;
    go.textContent = "Discover";
  }
};

// --- start ---------------------------------------------------------------------------------------

$("#tabs").onclick = (ev) => { const b = ev.target.closest("button"); if (b) setView(b.dataset.view); };
$("#connect-btn").onclick = openConnect;
$("#project").onchange = (ev) => { state.project = ev.target.value; state.selected = null; localStorage.setItem("ks.project", state.project); loadProjects(state.project).then(render); };
$("#reviewer").value = localStorage.getItem("ks.reviewer") || "";
$("#reviewer").onchange = () => localStorage.setItem("ks.reviewer", $("#reviewer").value.trim());

(async () => {
  try { state.config = await api("/api/config"); } catch (_) { /* defaults */ }
  await loadProjects();
  setView(VIEWS[location.hash.slice(1)] ? location.hash.slice(1) : "overview");
})();
