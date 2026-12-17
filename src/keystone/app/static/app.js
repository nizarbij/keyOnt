// Keystone web app. Plain JS, no build step. Every value from customer metadata goes through esc().
"use strict";

const $ = (sel, root = document) => root.querySelector(sel);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const pct = (a, b) => (b ? Math.round((100 * a) / b) : 0);
const icon = (name, cls = "ic") => `<svg class="${cls}" aria-hidden="true"><use href="#i-${name}"/></svg>`;
const state = {
  project: null, view: "overview",
  lang: new URLSearchParams(location.search).get("lang") || localStorage.getItem("ks.lang") || (navigator.language || "en").slice(0, 2),
  config: { allow_paths: true, targets: [] }, selected: null, metric: null, editing: false,
  graph: { layout: "fcose", group: false, verbs: false, whole: false }, lineageAsset: "",
};
if (!I18N[state.lang]) state.lang = "en";

// --- language ------------------------------------------------------------------------------------

function t(key, vars = {}) {
  const s = (I18N[state.lang] && I18N[state.lang][key]) ?? I18N.en[key] ?? key;
  return s.replace(/\{(\w+)\}/g, (_, k) => vars[k] ?? "");
}
const st = (status) => t(`st_${status}`);
const otherLang = () => (state.lang === "fr" ? "en" : "fr");
const LANG_NAME = { en: { en: "English", fr: "French" }, fr: { en: "anglais", fr: "français" } };
const langName = (code) => LANG_NAME[state.lang][code] || code;
/** A label in the current language, falling back to English, then to the given name. */
const L = (label, fallback = "") => (label && (label[state.lang] || label.en || Object.values(label)[0])) || fallback;

function applyStaticText() {
  document.documentElement.lang = state.lang;
  document.querySelectorAll("[data-i18n]").forEach((el) => { el.textContent = t(el.dataset.i18n); });
  $("#reviewer").placeholder = t("reviewerPh");
  document.querySelectorAll("[data-lang]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.lang === state.lang)));
  const stage = state.stage || {};
  const step = ([view, ic], i) => `<button type="button" data-view="${view}" ${view === state.view ? 'aria-current="page"' : ""}>
    <span class="stepno ${stage[STAGE_OF[view]] ? "done" : ""}">${stage[STAGE_OF[view]] ? icon("check") : i + 1}</span><span>${esc(t(`nav_${view}`))}</span></button>`;
  $("#nav").innerHTML = `<div class="navgroup">${esc(t("build"))}</div>${BUILD.map(step).join("")}
    <div class="navgroup">${esc(t("use"))}</div>${USE.map(([view, ic]) => `<button type="button" data-view="${view}" ${view === state.view ? 'aria-current="page"' : ""}>${icon(ic)}<span>${esc(t(`nav_${view}`))}</span></button>`).join("")}`;
}

// --- plumbing ------------------------------------------------------------------------------------

async function api(path, options = {}) {
  const res = await fetch(path, { headers: options.body && !(options.body instanceof FormData) ? { "Content-Type": "application/json" } : {}, ...options });
  if (!res.ok) {
    let detail = res.statusText;
    try { detail = (await res.json()).detail || detail; } catch (_) { /* not JSON */ }
    const err = new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
    err.status = res.status;
    throw err;
  }
  return res.headers.get("content-type")?.includes("json") ? res.json() : res;
}
const P = (suffix = "") => `/api/projects/${encodeURIComponent(state.project)}${suffix}`;
const post = (path, body) => api(path, { method: "POST", body: JSON.stringify(body) });
const patch = (path, body) => api(path, { method: "PATCH", body: JSON.stringify(body) });
const reviewer = () => $("#reviewer").value.trim() || "anonymous";

function toast(msg, err = false) {
  const d = document.createElement("div");
  d.textContent = msg;
  if (err) d.className = "err";
  $("#toast").append(d);
  setTimeout(() => d.remove(), err ? 7000 : 3200);
}
const badge = (status, cls = status) => `<span class="badge ${esc(cls)}">${status === "certified" ? icon("badge-check") : ""}${esc(st(status) === `st_${status}` ? status : st(status))}</span>`;
const tag = (text, cls = "") => `<span class="badge ${esc(cls)}">${esc(text)}</span>`;
const conf = (c) => (c == null ? "" : `<div class="row small"><div class="bar" style="width:80px"><i style="width:${Math.round(c * 100)}%"></i></div>${Math.round(c * 100)}%</div>`);
const card = (ic, n, label, color = "") => `<div class="card"><div class="ico">${icon(ic)}</div><div><div class="n" ${color ? `style="color:${color}"` : ""}>${esc(n)}</div><div class="l">${esc(label)}</div></div></div>`;
const head = (title, help = "", extra = "") => `<div class="head"><div><h1>${esc(title)}</h1>${help ? `<p>${esc(help)}</p>` : ""}</div>${extra}</div>`;
const statusColor = () => {
  const css = getComputedStyle(document.documentElement);
  const v = (name) => css.getPropertyValue(name).trim();
  return { certified: v("--ok"), draft: v("--accent"), conflict: v("--warn"), rejected: v("--bad"), deprecated: v("--bad"),
           ink: v("--ink"), muted: v("--muted"), line: v("--line"), panel: v("--panel"), soft: v("--soft"), accent2: v("--accent-2") };
};

// --- shell ---------------------------------------------------------------------------------------

// The journey of the prototype: from the business need to a published, certified ontology.
const BUILD = [["needs", "target"], ["plugin", "plug"], ["discover", "search"], ["infer", "sparkles"],
  ["ontology", "network"], ["editor", "file-code"], ["review", "list-checks"], ["publish", "send"]];
const USE = [["ask", "message-circle"], ["health", "activity"], ["insights", "lightbulb"], ["governance", "shield-check"],
  ["lineage", "git-branch"], ["activity", "history"]];
const STAGE_OF = { needs: "needs", plugin: "plugin", discover: "discover", infer: "infer", ontology: "infer", editor: "infer", review: "review", publish: "publish" };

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
  state.stage = current ? current.stage : {};
  applyStaticText();
  const meta = $("#project-meta");
  meta.textContent = current ? `${current.source || ""} · ${t("discovered")} ${(current.discovered_at || "").replace("T", " ").slice(0, 16)}` : "";
  meta.title = meta.textContent;
  return projects;
}

function go(view, opts = {}) {
  Object.assign(state, opts);
  state.view = view;
  history.replaceState(null, "", `${location.pathname}${location.search}#${view}`);
  document.querySelectorAll("#nav button").forEach((b) => b.toggleAttribute("aria-current", b.dataset.view === view));
  document.querySelectorAll("#nav button[aria-current]").forEach((b) => b.setAttribute("aria-current", "page"));
  render();
}

async function render() {
  $("#view").onclick = null;  // views attach their own handlers; never let one leak into the next
  if (!state.project) return renderEmpty();
  $("#view").innerHTML = `<p class="muted spinner">${esc(t("loading"))}</p>`;
  try {
    await VIEWS[state.view]();
  } catch (e) {
    if (e.status === 409) {
      $("#view").innerHTML = `<div class="panel empty"><h2>${esc(t("notDiscovered"))}</h2>
        <button class="btn primary" id="go-discover">${icon("search")}${esc(t("goDiscover"))}</button></div>`;
      $("#go-discover").onclick = () => go("discover");
    } else {
      $("#view").innerHTML = `<div class="panel"><p class="error">${esc(e.message)}</p></div>`;
    }
  }
}

function renderEmpty() {
  $("#view").innerHTML = `<div class="panel empty"><h1>${esc(t("noProject"))}</h1><p class="muted">${esc(t("noProjectHelp"))}</p>
    <button class="btn primary" id="empty-connect">${icon("plus")}${esc(t("connect"))}</button></div>`;
  $("#empty-connect").onclick = openConnect;
}

// --- step 1: business needs -------------------------------------------------------------------------

async function needs() {
  const s = await api(P("/state"));
  const n = s.needs || {};
  const questions = (n.questions || []).map((q) => ({ ...q }));
  $("#view").innerHTML = head(t("needsTitle"), t("needsHelp")) + `
    <div class="grid2">
      <div class="panel"><h3>${icon("message-circle")} ${esc(t("goldenQuestions"))}</h3>
        <ul class="list" id="qs"></ul>
        <div class="row" style="margin-top:8px"><input id="q-new" class="grow" placeholder="${esc(t("questionPh"))}">
          <input id="q-metric" style="width:190px" placeholder="${esc(t("expectedMetric"))}">
          <button class="btn" id="q-add">${icon("plus")}${esc(t("add"))}</button></div>
        <p class="small muted" style="margin-top:10px">${esc(t("target90"))}</p></div>
      <div class="panel form"><h3>${icon("target")} ${esc(t("scope"))}</h3>
        <label>${esc(t("domainLabel"))}<input id="n-domain" value="${esc(n.domain || "")}" placeholder="Retail lending"></label>
        <label>${esc(t("teamLabel"))}<input id="n-team" value="${esc(n.team || "")}" placeholder="Credit risk analytics"></label>
        <label>${esc(t("ownerLabel"))}<input id="n-owner" value="${esc(n.owner || "")}" placeholder="Head of credit risk analytics"></label>
        <div class="row end"><button class="btn primary" id="n-save">${icon("save")}${esc(t("saveContinue"))}</button></div></div>
    </div>`;
  const draw = () => {
    $("#qs").innerHTML = questions.map((q, i) => `<li class="row"><span class="grow">${esc(q.ask)}</span>${q.expect_metric ? tag(q.expect_metric) : ""}
      <button class="btn sm ghost" data-del="${i}" aria-label="remove">${icon("x")}</button></li>`).join("") || `<li class="muted small">${esc(t("none"))}</li>`;
  };
  const add = () => {
    const ask = $("#q-new").value.trim();
    if (!ask) return;
    questions.push({ ask, expect_metric: $("#q-metric").value.trim() || null });
    $("#q-new").value = ""; $("#q-metric").value = "";
    draw();
  };
  $("#q-add").onclick = add;
  $("#q-new").onkeydown = (ev) => { if (ev.key === "Enter") add(); };
  $("#qs").onclick = (ev) => { const b = ev.target.closest("[data-del]"); if (b) { questions.splice(Number(b.dataset.del), 1); draw(); } };
  $("#n-save").onclick = async () => {
    try {
      await api(P("/needs"), { method: "PUT", body: JSON.stringify({ domain: $("#n-domain").value, team: $("#n-team").value,
        owner: $("#n-owner").value, questions, by: reviewer() }) });
      toast(t("saved"));
      await loadProjects(state.project);
      go(state.stage.plugin ? (state.stage.discover ? "infer" : "discover") : "plugin");
    } catch (e) { toast(e.message, true); }
  };
  draw();
}

// --- step 2: plug in ------------------------------------------------------------------------------------

async function plugin() {
  const s = await api(P("/state"));
  const allow = state.config.allow_paths;
  $("#view").innerHTML = head(t("pluginTitle"), t("pluginHelp")) + `
    ${s.source ? `<div class="panel row" style="border-left:4px solid var(--ok)">${icon("circle-check")}<b class="grow">${esc(t("connectedTo", { source: s.source }))}</b>
      <button class="btn primary" id="p-next">${icon("chevron-right")}${esc(t("continueTo", { step: t("nav_discover") }))}</button></div>` : ""}
    <div class="cards" style="grid-template-columns:repeat(3,minmax(0,1fr))">
      <div class="panel form"><h3>${icon("folder-git-2")} ${esc(t("gitRepo"))}</h3><p class="small muted">${esc(t("gitHelp"))}</p>
        <label>${esc(t("repoUrl"))}<input id="g-url" placeholder="https://github.com/acme/lending-data.git" value="${esc(s.git?.url || "")}"></label>
        <label>${esc(t("branch"))}<input id="g-branch" placeholder="main" value="${esc(s.git?.branch || "")}"></label>
        <label>${esc(t("token"))}<input id="g-token" type="password" autocomplete="off"></label>
        <div class="row end"><button class="btn primary" id="g-go">${icon("download")}${esc(t("cloneRead"))}</button></div></div>
      <div class="panel form"><h3>${icon("folder")} ${esc(t("localFolder"))}</h3><p class="small muted">${esc(t("folderHelp"))}</p>
        <label>${esc(t("serverFolder"))}<input id="f-path" placeholder="C:\\data\\lending" ${allow ? "" : "disabled"}></label>
        <div class="row end"><button class="btn primary" id="f-go" ${allow ? "" : "disabled"}>${icon("check")}${esc(t("useFolder"))}</button></div></div>
      <div class="panel form"><h3>${icon("upload")} ${esc(t("uploadTitle"))}</h3><p class="small muted">${esc(t("uploadHelp"))}</p>
        <input id="u-files" type="file" multiple style="width:100%">
        <div class="row end" style="margin-top:10px"><button class="btn primary" id="u-go">${icon("upload")}${esc(t("uploadBtn"))}</button></div></div>
    </div>
    <div class="panel"><h3>${icon("book-open")} ${esc(t("whatWeRead"))}</h3><ul class="list small">
      ${["read_sql", "read_files", "read_bi", "read_catalog", "read_semantic"].map((k) => `<li class="row">${icon("check")}${esc(t(k))}</li>`).join("")}</ul></div>`;
  const done = async () => { await loadProjects(state.project); go("discover"); };
  const run = async (btn, label, fn) => {
    btn.disabled = true;
    const old = btn.innerHTML;
    btn.textContent = label;
    try { await fn(); await done(); } catch (e) { toast(e.message, true); } finally { btn.disabled = false; btn.innerHTML = old; }
  };
  if ($("#p-next")) $("#p-next").onclick = () => go("discover");
  $("#g-go").onclick = () => run($("#g-go"), t("cloning"), () => post(P("/plugin/git"), { url: $("#g-url").value, branch: $("#g-branch").value || null, token: $("#g-token").value || null, by: reviewer() }));
  $("#f-go").onclick = () => run($("#f-go"), "…", () => post(P("/plugin/path"), { path: $("#f-path").value, by: reviewer() }));
  $("#u-go").onclick = () => run($("#u-go"), "…", () => {
    const body = new FormData();
    for (const f of $("#u-files").files) body.append("files", f);
    body.append("by", reviewer());
    return api(P("/plugin/upload"), { method: "POST", body });
  });
}

// --- step 3: discover ---------------------------------------------------------------------------------

async function discoverView() {
  const s = await api(P("/state"));
  if (!s.stage.plugin) {
    $("#view").innerHTML = `<div class="panel empty"><h2>${esc(t("notPlugged"))}</h2><button class="btn primary" id="go-plug">${icon("plug")}${esc(t("goPlugin"))}</button></div>`;
    $("#go-plug").onclick = () => go("plugin");
    return;
  }
  const typeIcon = { SQL: "file-code", YAML: "file-code", JSON: "file-json", CSV: "file-spreadsheet", Excel: "file-spreadsheet", "Power BI": "layout-dashboard", Docs: "book-open", Python: "file-code", Notebooks: "book-open" };
  $("#view").innerHTML = head(t("discoverTitle"), t("discoverHelp"),
      `<div class="row"><button class="btn primary" id="d-run">${icon("play")}${esc(t("runDiscovery"))}</button>
       ${s.stage.discover ? `<button class="btn" id="d-next">${icon("chevron-right")}${esc(t("continueTo", { step: t("nav_infer") }))}</button>` : ""}</div>`) + `
    <p class="small muted">${icon("plug")} ${esc(s.source || "")}</p>
    <h3>${esc(t("filesFound"))}</h3>
    <div class="cards">${Object.entries(s.files || {}).map(([k, v]) => card(typeIcon[k] || "folder", v, `${k} ${t("files")}`)).join("")}</div>
    <div class="panel"><h3>${icon("sparkles")} ${esc(t("recognised"))}</h3>
      <ul class="list small">${(s.log || []).map((l) => `<li class="row">${l.startsWith("!") ? icon("triangle-alert") : icon("check")}<span>${esc(l.replace(/^[>!] ?/, ""))}</span></li>`).join("") || `<li class="muted">${esc(t("notDiscovered"))}</li>`}</ul></div>`;
  $("#d-run").onclick = async () => {
    const b = $("#d-run");
    b.disabled = true;
    b.textContent = t("discovering");
    try { await post(P("/discover"), {}); await loadProjects(state.project); render(); }
    catch (e) { toast(e.message, true); b.disabled = false; b.textContent = t("runDiscovery"); }
  };
  if ($("#d-next")) $("#d-next").onclick = () => go("infer");
}

// --- step 4: infer (the draft ontology) ---------------------------------------------------------------

async function infer() {
  const o = await api(P("/overview"));
  const c = o.counts;
  const subs = Object.entries(o.subdomains).filter(([k]) => k !== "(none)").sort((a, b) => b[1] - a[1]);
  const max = Math.max(1, ...subs.map((s) => s[1]));
  $("#view").innerHTML = head(`${t("inferTitle")} · ${o.domain}`, `v${o.version} · ${t("owner")} ${o.owner || t("unassigned")}`,
      `<div class="row"><button class="btn" id="rediscover">${icon("refresh-cw")}${esc(t("rediscover"))}</button>
       <button class="btn primary" id="i-next">${icon("chevron-right")}${esc(t("continueTo", { step: t("nav_ontology") }))}</button></div>`) + `
    <div class="cards">
      ${card("folder-tree", c.concepts, t("concepts"))}${card("link", c.relationships, t("relationships"))}
      ${card("sigma", c.metrics, t("metrics"))}${card("triangle-alert", c.conflicts, t("conflicts"), c.conflicts ? "var(--bad)" : "")}
      ${card("badge-check", `${pct(c.certified, c.items)}%`, `${t("certifiedPct")} (${c.certified}/${c.items})`)}
      ${card("check", `${c.golden_pass}/${c.golden_total}`, t("goldenPassing"))}
      ${card("shield-check", o.severity.high, t("highFindings"), o.severity.high ? "var(--bad)" : "")}
      ${card("circle-help", c.gaps, t("openGaps"))}
    </div>
    <div class="grid2">
      <div class="panel"><h3>${icon("database")} ${esc(t("whatRead"))}</h3><ul class="list small">${o.log.map((l) => `<li>${esc(l.replace(/^> /, ""))}</li>`).join("")}</ul></div>
      <div>
        ${subs.length ? `<div class="panel"><h3>${icon("folder-tree")} ${esc(t("subdomains"))}</h3>${subs.map(([k, v]) => `<div class="row small"><span style="width:180px">${esc(k)}</span><div class="bar grow"><i style="width:${(100 * v) / max}%"></i></div><span>${v}</span></div>`).join("")}</div>` : ""}
        <div class="panel"><h3>${icon("shield-check")} ${esc(t("governance"))}</h3><table>${Object.entries(o.governance).map(([k, v]) => `<tr><td>${esc(k)}</td><td>${esc(v)}</td></tr>`).join("")}</table></div>
      </div>
    </div>
    <div class="panel"><h3>${esc(t("draftingNotes"))}</h3><ul class="list small">${[...o.findings, ...o.lint].slice(0, 40).map((f) => `<li>${esc(f)}</li>`).join("") || `<li class="muted">${esc(t("none"))}</li>`}</ul></div>`;
  $("#i-next").onclick = () => go("ontology");
  $("#rediscover").onclick = async () => {
    toast(t("discovering"));
    try { await post(P("/rediscover"), {}); render(); } catch (e) { toast(e.message, true); }
  };
}

// --- ontology: domain tree, interactive graph, concept pages (inspired by Ontology Manager) -------

async function ontology() {
  const [ont, graph] = await Promise.all([api(P("/ontology")), api(P("/graph"))]);
  state.ont = ont;
  state.graphData = graph;
  const large = graph.nodes.length > 80;
  $("#view").innerHTML = `
    <div class="onto">
      <div class="panel">
        <h3>${icon("folder-tree")} ${esc(t("domains"))}</h3>
        <input id="tree-q" placeholder="${esc(t("search"))}" style="width:100%">
        <select id="tree-status" style="width:100%;margin-top:6px"><option value="">${esc(t("allStatuses"))}</option>
          ${["certified", "draft", "conflict", "rejected", "deprecated"].map((s) => `<option value="${s}">${esc(st(s))}</option>`).join("")}</select>
        <div class="tree scroll" id="tree" style="margin-top:8px"></div>
      </div>
      <div>
        <div class="toolbar">
          <button class="btn sm" id="g-fit">${icon("maximize")}${esc(t("fit"))}</button>
          <label class="row small">${esc(t("layout"))}
            <select id="g-layout"><option value="fcose">${esc(t("layoutForce"))}</option><option value="concentric">${esc(t("layoutConcentric"))}</option><option value="breadthfirst">${esc(t("layoutTree"))}</option></select></label>
          <button class="btn sm" id="g-group" aria-pressed="${state.graph.group}">${icon("folder")}${esc(t("group"))}</button>
          <button class="btn sm" id="g-verbs" aria-pressed="${state.graph.verbs}">${icon("link")}${esc(t("verbs"))}</button>
          ${large ? `<button class="btn sm" id="g-whole" aria-pressed="${state.graph.whole}">${icon("eye")}${esc(t("wholeModel"))}</button>` : ""}
          <span class="small muted grow" id="g-note"></span>
        </div>
        <div id="cy" class="graph" role="img" aria-label="Concept graph"></div>
        <div class="legend small muted">
          <span><i class="dot certified"></i>${esc(st("certified"))}</span><span><i class="dot"></i>${esc(st("draft"))}</span>
          <span><i class="dot conflict"></i>${esc(st("conflict"))}</span><span><i class="dot deprecated"></i>${esc(st("deprecated"))}</span>
          <span class="grow">${esc(t("graphHelp"))}</span></div>
      </div>
      <div class="panel pagepane scroll" id="page"></div>
    </div>`;
  $("#g-layout").value = state.graph.layout;
  $("#tree-q").oninput = drawTree;
  $("#tree-status").onchange = drawTree;
  $("#g-fit").onclick = () => state.cy && state.cy.fit(undefined, 40);
  $("#g-layout").onchange = (e) => { state.graph.layout = e.target.value; drawGraph(); };
  $("#g-group").onclick = () => { state.graph.group = !state.graph.group; $("#g-group").setAttribute("aria-pressed", state.graph.group); drawGraph(); };
  $("#g-verbs").onclick = () => { state.graph.verbs = !state.graph.verbs; $("#g-verbs").setAttribute("aria-pressed", state.graph.verbs); state.cy && state.cy.edges().toggleClass("labelled", state.graph.verbs); };
  if (large) $("#g-whole").onclick = () => { state.graph.whole = !state.graph.whole; $("#g-whole").setAttribute("aria-pressed", state.graph.whole); drawGraph(); };
  if (!state.selected || !ont.concepts.some((c) => c.name === state.selected)) {
    const degree = (n) => ont.relationships.filter((r) => r.from === n || r.to === n).length;
    state.selected = [...ont.concepts].sort((a, b) => degree(b.name) - degree(a.name))[0]?.name || null;
  }
  const edit = state.editing;
  drawTree();
  drawGraph();
  if (state.metric) openMetric(state.metric);
  else if (state.selected) {
    await openConcept(state.selected);
    if (edit) { state.editing = true; renderConceptPage(); }  // e.g. an insight asking to write a definition
  }
}

function drawTree() {
  const ont = state.ont;
  const q = ($("#tree-q")?.value || "").toLowerCase();
  const status = $("#tree-status")?.value || "";
  const match = (c) => (!status || c.status === status) &&
    (!q || c.name.toLowerCase().includes(q) || L(c.label).toLowerCase().includes(q) || (c.definition || "").toLowerCase().includes(q));
  const groups = {};
  for (const c of ont.concepts.filter(match)) (groups[c.subdomain || ""] ||= []).push(c);
  const names = Object.keys(groups).sort((a, b) => (a === "") - (b === "") || a.localeCompare(b));
  const leaf = (c) => `<div class="leaf ${c.name === state.selected && !state.metric ? "sel" : ""}" data-c="${esc(c.name)}"><i class="dot ${esc(c.status)}"></i>${esc(L(c.label, c.name))}</div>`;
  const metrics = ont.metrics.filter((m) => (!status || m.status === status) && (!q || m.id.includes(q) || L(m.label, m.id).toLowerCase().includes(q)));
  $("#tree").innerHTML = `<details open><summary>${icon("database")} ${esc(ont.domain)}<span class="cnt">${ont.concepts.length}</span></summary>
    ${names.length === 1 && names[0] === "" ? groups[""].map(leaf).join("") : names.map((n) => `<details ${names.length <= 6 || groups[n].some((c) => c.name === state.selected) || q ? "open" : ""}>
      <summary>${icon("folder")} ${esc(n || t("unassignedSub"))}<span class="cnt">${groups[n].length}</span></summary>${groups[n].map(leaf).join("")}</details>`).join("")}
    </details>
    ${metrics.length ? `<details ${q ? "open" : ""}><summary>${icon("sigma")} ${esc(t("metrics"))}<span class="cnt">${metrics.length}</span></summary>
      ${metrics.map((m) => `<div class="leaf ${m.id === state.metric ? "sel" : ""}" data-m="${esc(m.id)}"><i class="dot ${esc(m.status)}"></i>${esc(L(m.label, m.id))}</div>`).join("")}</details>` : ""}`;
  $("#tree").onclick = (ev) => {
    const el = ev.target.closest(".leaf");
    if (el?.dataset.c) openConcept(el.dataset.c, true);
    if (el?.dataset.m) openMetric(el.dataset.m);
  };
}

function neighbourhood(id, edges) {
  const expand = (set) => {
    const out = new Set(set);
    for (const e of edges) if (set.has(e.from) || set.has(e.to)) { out.add(e.from); out.add(e.to); }
    return out;
  };
  const one = expand(new Set([id]));
  const two = expand(one);
  return two.size > 45 ? one : two;  // around a hub, one hop is already plenty
}

function drawGraph() {
  const data = state.graphData;
  const container = $("#cy");
  if (!container || typeof cytoscape === "undefined") return;
  if (typeof cytoscapeFcose !== "undefined" && !drawGraph.registered) { cytoscape.use(cytoscapeFcose); drawGraph.registered = true; }
  let nodes = data.nodes;
  const total = nodes.length;
  const focus = total > 80 && !state.graph.whole && state.selected;
  if (focus) {
    const near = neighbourhood(state.selected, data.edges);
    nodes = nodes.filter((n) => near.has(n.id));
  }
  const ids = new Set(nodes.map((n) => n.id));
  $("#g-note").textContent = focus ? t("neighbourhood", { name: state.selected, n: nodes.length, total }) : t("conceptsN", { n: total });
  const c = statusColor();
  const elements = [];
  if (state.graph.group) {
    for (const sub of new Set(nodes.map((n) => n.subdomain || ""))) elements.push({ data: { id: `sub:${sub}`, label: sub || t("unassignedSub"), group: 1 } });
  }
  for (const n of nodes) {
    elements.push({ data: { id: n.id, label: L(n.label, n.id), status: n.status, size: 26 + Math.min(22, n.metrics * 6),
                            parent: state.graph.group ? `sub:${n.subdomain || ""}` : undefined } });
  }
  data.edges.forEach((e, i) => {
    if (ids.has(e.from) && ids.has(e.to)) elements.push({ data: { id: `e${i}`, source: e.from, target: e.to, verb: e.verb, card: e.cardinality, inferred: e.inferred ? 1 : 0 } });
  });
  if (state.cy) state.cy.destroy();
  const cy = cytoscape({
    container, elements, minZoom: 0.15, maxZoom: 3, wheelSensitivity: 0.25,
    style: [
      { selector: "node", style: { "background-color": (n) => c[n.data("status")] || c.draft, width: "data(size)", height: "data(size)",
          label: "data(label)", color: c.ink, "font-size": 11, "text-valign": "bottom", "text-margin-y": 5, "text-wrap": "wrap", "text-max-width": 110,
          "border-width": 3, "border-color": c.panel, "transition-property": "opacity, border-color", "transition-duration": "0.15s" } },
      { selector: "node[group]", style: { "background-color": c.soft, "background-opacity": 0.6, "border-color": c.line, "border-width": 1,
          "border-style": "dashed", shape: "round-rectangle", label: "data(label)", "text-valign": "top", "text-halign": "center",
          "font-size": 12, "font-weight": 600, color: c.muted, padding: 18 } },
      { selector: "node:selected", style: { "border-color": c.accent2, "border-width": 4 } },
      { selector: "edge", style: { width: 1.6, "line-color": c.muted, "target-arrow-color": c.muted, "target-arrow-shape": "triangle",
          "arrow-scale": 0.9, "curve-style": "bezier", opacity: 0.55, label: "", "font-size": 9.5, color: c.muted,
          "text-rotation": "autorotate", "text-background-color": c.panel, "text-background-opacity": 0.9, "text-background-padding": 2 } },
      { selector: "edge[inferred = 1]", style: { "line-style": "dashed" } },
      { selector: "edge.labelled, edge.hl", style: { label: "data(verb)", opacity: 0.95 } },
      { selector: ".faded", style: { opacity: 0.12 } },
      { selector: "node.hl", style: { "border-color": c.accent2 } },
    ],
    layout: layoutOptions(nodes.length),
  });
  state.cy = cy;
  if (state.graph.verbs) cy.edges().addClass("labelled");
  cy.on("tap", "node[!group]", (e) => openConcept(e.target.id()));
  cy.on("dbltap", "node[!group]", (e) => { state.selected = e.target.id(); drawGraph(); });
  cy.on("mouseover", "node[!group]", (e) => {
    const hood = e.target.closedNeighborhood();
    cy.elements().not(hood).not("node[group]").addClass("faded");
    hood.addClass("hl");
  });
  cy.on("mouseout", "node", () => cy.elements().removeClass("faded hl"));
  cy.on("mouseover", "edge", (e) => e.target.addClass("hl"));
  cy.on("mouseout", "edge", (e) => e.target.removeClass("hl"));
  // Fit when the layout settles; small models should not be zoomed in to giant circles.
  cy.one("layoutstop", () => {
    cy.fit(undefined, 50);
    if (cy.zoom() > 1.4) { cy.zoom(1.4); cy.center(); }
    markSelected(false);
  });
}

function layoutOptions(n) {
  if (state.graph.layout === "concentric") return { name: "concentric", concentric: (node) => node.degree(), levelWidth: () => 2, minNodeSpacing: 30, animate: false };
  if (state.graph.layout === "breadthfirst") return { name: "breadthfirst", directed: true, spacingFactor: 1.15, animate: false };
  if (typeof cytoscapeFcose === "undefined") return { name: "cose", animate: false };
  return { name: "fcose", quality: n > 150 ? "default" : "proof", animate: false, randomize: true, fit: true,
           nodeRepulsion: 9000, idealEdgeLength: 95, nodeSeparation: 90, packComponents: true, padding: 30 };
}

function markSelected(center = true) {
  const cy = state.cy;
  if (!cy) return;
  cy.nodes().unselect();
  const node = state.selected && cy.getElementById(state.selected);
  if (node && node.length) {
    node.select();
    if (center) cy.animate({ center: { eles: node }, duration: 300 });
  }
}

async function openConcept(name, fromTree = false) {
  const moved = state.selected !== name;
  state.selected = name;
  state.metric = null;
  state.editing = false;
  if (moved && state.cy && !state.cy.getElementById(name).length) drawGraph();  // outside the neighbourhood
  else markSelected(fromTree);
  drawTree();
  const c = await api(P(`/concepts/${encodeURIComponent(name)}`));
  state.concept = c;
  renderConceptPage();
}

function renderConceptPage() {
  const c = state.concept;
  const other = otherLang();
  const label = c.label || {};
  const defs = { ...(c.definitions || {}) };
  if (!Object.keys(defs).length && c.definition) defs.en = c.definition;
  const domain = state.ont.domain;
  const actions = `
    <button class="btn sm" id="p-edit">${icon("pencil")}${esc(t("edit"))}</button>
    <button class="btn sm" data-yaml="concepts|${esc(c.name)}">${icon("file-code")}${esc(t("allFields"))}</button>
    ${c.status !== "certified" ? `<button class="btn sm ok" data-act="certify">${icon("badge-check")}${esc(t("certify"))}</button>` : ""}
    ${c.status === "certified" ? `<button class="btn sm" data-act="deprecate">${icon("archive")}${esc(t("deprecate"))}</button>` : ""}
    ${c.status === "draft" ? `<button class="btn sm bad" data-act="reject">${icon("circle-x")}${esc(t("reject"))}</button>` : ""}`;
  if (state.editing) return renderEditor(c);
  $("#page").innerHTML = `
    <div class="small muted">${icon("book-open")} ${esc(t("page"))} · ${esc(domain)}${c.subdomain ? " › " + esc(c.subdomain) : ""}</div>
    <div class="pagehead" style="margin-top:4px"><div class="grow"><h1>${esc(L(label, c.name))}</h1>
      <div class="small muted">${label[other] ? `<span class="lang">${other.toUpperCase()}</span> ${esc(label[other])} · ` : ""}<code>${esc(c.name)}</code></div></div>${badge(c.status)}</div>
    <div class="row" style="margin-top:10px">${actions}</div>
    <dl class="meta">
      <dt>${esc(t("owner"))}</dt><dd>${esc(c.owner || state.ont.owner || t("unassigned"))}</dd>
      <dt>${esc(t("confidence"))}</dt><dd>${conf(c.confidence)}</dd>
      ${c.synonyms?.length ? `<dt>${esc(t("synonyms"))}</dt><dd class="chips">${c.synonyms.map((s) => `<span class="chip">${esc(s)}</span>`).join("")}</dd>` : ""}
    </dl>
    <h4>${esc(t("definition"))}</h4>
    ${defs[state.lang] ? `<div class="deflang"><span class="lang">${state.lang.toUpperCase()}</span><div>${esc(defs[state.lang])}</div></div>`
      : `<p class="small muted">${esc(t("missingTranslation", { lang: langName(state.lang) }))}</p>`}
    ${defs[other] ? `<div class="deflang other"><span class="lang">${other.toUpperCase()}</span><div>${esc(defs[other])}</div></div>` : ""}
    ${!Object.keys(defs).length ? `<p class="error small">${esc(t("noDefinition"))}</p>` : ""}
    <h4>${esc(t("related"))}</h4>
    <div class="chips">${c.relationships.map((r) => { const target = r.from === c.name ? r.to : r.from; const dir = r.from === c.name ? "→" : "←";
      return `<button class="chip" data-goto="${esc(target)}" title="${esc(r.id)} (${esc(r.cardinality)})">${dir} ${esc(r.verb)} <b>${esc(L(conceptLabel(target), target))}</b></button>`; }).join("") || `<span class="muted small">${esc(t("none"))}</span>`}</div>
    <h4>${esc(t("metrics"))}</h4>
    <ul class="list small">${c.metrics.map((m) => `<li class="clickable" data-m="${esc(m.id)}"><div class="row"><b>${esc(L(metricLabel(m.id), m.label))}</b>${badge(m.status)}</div><code>${esc(m.expr || "")}</code></li>`).join("") || `<li class="muted">${esc(t("none"))}</li>`}</ul>
    <h4>${esc(t("identity"))}</h4>
    <p class="small">${c.identity_key ? `${esc(t("identifiedBy"))} <code>${esc(c.identity_key)}</code>` : esc(t("noKey"))}${(c.identity_match || []).length ? ` · ${esc(t("matchedOn"))} ${c.identity_match.map((m) => `<code>${esc(m)}</code>`).join(", ")}` : ""}</p>
    <h4>${esc(t("properties"))}</h4>
    <table><tr><th>${esc(t("name"))}</th><th>${esc(t("type"))}</th><th>${esc(t("notes"))}</th></tr>${Object.entries(c.properties || {}).map(([k, p]) => `<tr><td><code>${esc(k)}</code>${p.label ? `<div class="small muted">${esc(L(p.label))}</div>` : ""}</td><td>${esc(p.type || "string")}${p.values ? `<div class="small muted">${esc(p.values.join(", "))}</div>` : ""}</td><td>${p.classification ? tag(p.classification, p.classification) : ""} ${p.unit ? tag(p.unit) : ""} <span class="small">${esc(p.description || "")}</span></td></tr>`).join("")}</table>
    <h4>${esc(t("relatedAssets"))}</h4>
    <ul class="list small">${(c.bindings || []).map((b) => { b = typeof b === "string" ? { table: b } : b; return `<li class="row"><span class="grow"><code>${esc(b.table)}</code> ${b.layer ? tag(b.layer) : ""} ${b.grain ? `<span class="muted">${esc(t("oneRowPer"))} ${esc(b.grain.join(", "))}</span>` : ""}</span><button class="btn sm ghost" data-lineage="table:${esc(b.table)}">${icon("git-branch")}</button></li>`; }).join("")}</ul>
    ${c.constraints.length ? `<h4>${esc(t("constraints"))}</h4><ul class="list small">${c.constraints.map((k) => `<li>${esc(k.rule)} ${badge(k.status)}</li>`).join("")}</ul>` : ""}
    <h4>${esc(t("sources"))}</h4>
    <ul class="list small">${(c.evidence || []).map((e) => `<li><code>${esc(e.source)}${e.line ? ":" + e.line : ""}</code> <span class="muted">${esc(e.detail || "")}</span></li>`).join("")}</ul>`;
  bindPage();
}

function renderEditor(c) {
  const label = c.label || {};
  const defs = { ...(c.definitions || {}) };
  if (!Object.keys(defs).length && c.definition) defs.en = c.definition;
  $("#page").innerHTML = `
    <div class="small muted">${icon("pencil")} ${esc(t("edit"))} · <code>${esc(c.name)}</code></div>
    <form class="form" id="edit-form">
      <div class="two"><label>${esc(t("labelIn", { lang: "EN" }))}<input name="label_en" value="${esc(label.en || "")}"></label>
        <label>${esc(t("labelIn", { lang: "FR" }))}<input name="label_fr" value="${esc(label.fr || "")}"></label></div>
      <label>${esc(t("definitionIn", { lang: "EN" }))}<textarea name="def_en" rows="4">${esc(defs.en || "")}</textarea></label>
      <label>${esc(t("definitionIn", { lang: "FR" }))}<textarea name="def_fr" rows="4">${esc(defs.fr || "")}</textarea></label>
      <label>${esc(t("synonyms"))} <span class="muted">(${esc(t("synonymsHelp"))})</span><input name="synonyms" value="${esc((c.synonyms || []).join(", "))}"></label>
      <div class="two"><label>${esc(t("owner"))}<input name="owner" value="${esc(c.owner || "")}"></label>
        <label>${esc(t("subdomain"))}<input name="subdomain" value="${esc(c.subdomain || "")}"></label></div>
      <div class="row end">
        <button class="btn" type="button" id="e-cancel">${esc(t("cancel"))}</button>
        <button class="btn" type="submit" value="draft">${icon("save")}${esc(t("saveDraft"))}</button>
        <button class="btn primary" type="submit" value="publish">${icon("badge-check")}${esc(t("publish"))}</button>
      </div>
    </form>`;
  $("#e-cancel").onclick = () => { state.editing = false; renderConceptPage(); };
  $("#edit-form").onsubmit = async (ev) => {
    ev.preventDefault();
    const f = new FormData(ev.target);
    const publish = ev.submitter?.value === "publish";
    try {
      const r = await patch(P(`/concepts/${encodeURIComponent(c.name)}`), {
        label: { en: f.get("label_en"), fr: f.get("label_fr") }, definitions: { en: f.get("def_en"), fr: f.get("def_fr") },
        synonyms: String(f.get("synonyms")).split(","), owner: f.get("owner"), subdomain: f.get("subdomain"), by: reviewer() });
      if (publish) await post(P("/review"), { item: `concept:${c.name}`, action: "certify", by: reviewer() });
      toast(publish ? `${t("certify")}: ${c.name}` : (r.recertify ? t("recertify") : t("saved")));
      state.editing = false;
      await refreshOntology();
      openConcept(c.name);
    } catch (e) { toast(e.message, true); }
  };
}

async function openMetric(id) {
  state.metric = id;
  drawTree();
  const m = await api(P(`/metrics/${encodeURIComponent(id)}`));
  const label = m.label || {};
  $("#page").innerHTML = `
    <div class="small muted">${icon("sigma")} ${esc(t("metrics"))} · ${esc(t("metricOn", { base: m.base }))}</div>
    <div class="pagehead" style="margin-top:4px"><div class="grow"><h1>${esc(L(label, id))}</h1>
      <div class="small muted">${label[otherLang()] ? `<span class="lang">${otherLang().toUpperCase()}</span> ${esc(label[otherLang()])} · ` : ""}<code>${esc(id)}</code></div></div>
      ${badge(m.status)}${m.language !== "sql" ? tag(m.language, "draft") : ""}</div>
    <div class="row" style="margin-top:10px">
      ${m.status === "draft" ? `<button class="btn sm ok" data-act="certify">${icon("badge-check")}${esc(t("certify"))}</button><button class="btn sm bad" data-act="reject">${icon("circle-x")}${esc(t("reject"))}</button>` : ""}
      ${m.status === "certified" ? `<button class="btn sm" data-act="deprecate">${icon("archive")}${esc(t("deprecate"))}</button>` : ""}
      <button class="btn sm" data-yaml="metrics|${esc(id)}">${icon("file-code")}${esc(t("allFields"))}</button>
      <button class="btn sm" data-goto="${esc(m.base)}">${icon("network")}${esc(m.base)}</button></div>
    <dl class="meta"><dt>${esc(t("owner"))}</dt><dd>${esc(m.owner || state.ont.owner || t("unassigned"))}</dd>
      <dt>${esc(t("confidence"))}</dt><dd>${conf(m.confidence)}</dd>
      ${m.synonyms?.length ? `<dt>${esc(t("synonyms"))}</dt><dd class="chips">${m.synonyms.map((s) => `<span class="chip">${esc(s)}</span>`).join("")}</dd>` : ""}</dl>
    ${m.description ? `<h4>${esc(t("definition"))}</h4><p>${esc(m.description)}</p>` : ""}
    ${m.expr ? `<pre>${esc(m.expr)}</pre>` : ""}
    ${m.status === "conflict" ? `<p class="error small">${esc(t("resolveInReview"))}</p>` + (m.alternatives || []).map((a) => `<div class="alt"><pre>${esc(a.expr)}</pre><div class="small">${esc(a.description || "")}</div></div>`).join("") : ""}
    <h4>${esc(t("dimensions"))}</h4><div class="chips">${m.dimensions.map((d) => `<span class="chip">${esc(d)}</span>`).join("") || `<span class="muted small">${esc(t("none"))}</span>`}</div>
    ${m.notes.length ? `<h4>${esc(t("notes"))}</h4><ul class="list small">${m.notes.map((n) => `<li>${esc(n.text)}</li>`).join("")}</ul>` : ""}
    <h4>${esc(t("sources"))}</h4><ul class="list small">${(m.evidence || []).map((e) => `<li><code>${esc(e.source)}${e.line ? ":" + e.line : ""}</code> <span class="muted">${esc(e.detail || "")}</span></li>`).join("")}</ul>`;
  bindPage(`metric:${id}`);
}

const conceptLabel = (name) => (state.ont.concepts.find((c) => c.name === name) || {}).label;
const metricLabel = (id) => (state.ont.metrics.find((m) => m.id === id) || {}).label;

function bindPage(item) {
  $("#page").onclick = async (ev) => {
    const el = ev.target.closest("[data-act],[data-goto],[data-m],[data-lineage],[data-yaml],#p-edit");
    if (!el) return;
    if (el.dataset.yaml) { const [section, id] = el.dataset.yaml.split("|"); go("editor", { editor: { section, id } }); return; }
    if (el.id === "p-edit") { state.editing = true; renderConceptPage(); return; }
    if (el.dataset.goto) { openConcept(el.dataset.goto, true); return; }
    if (el.dataset.m) { openMetric(el.dataset.m); return; }
    if (el.dataset.lineage) { go("lineage", { lineageAsset: el.dataset.lineage }); return; }
    const target = item || `concept:${state.selected}`;
    try {
      await post(P("/review"), { item: target, action: el.dataset.act, by: reviewer() });
      toast(t("done", { action: t(el.dataset.act), item: target }));
      await refreshOntology();
      if (target.startsWith("metric:")) openMetric(target.slice(7)); else openConcept(state.selected);
    } catch (e) { toast(e.message, true); }
  };
}

async function refreshOntology() {
  const [ont, graph] = await Promise.all([api(P("/ontology")), api(P("/graph"))]);
  state.ont = ont;
  state.graphData = graph;
  if (state.cy) state.cy.nodes().forEach((n) => { const g = graph.nodes.find((x) => x.id === n.id()); if (g) n.data({ status: g.status, label: L(g.label, g.id) }); });
  drawTree();
}

// --- review --------------------------------------------------------------------------------------

async function reviewView() {
  const ont = await api(P("/ontology"));
  const subdomains = [...new Set(ont.concepts.map((c) => c.subdomain).filter(Boolean))].sort();
  $("#view").innerHTML = head(t("reviewQueue"), t("reviewHelp")) + `
    <div class="panel"><div class="row">
      <select id="kind"><option value="">${esc(t("allKinds"))}</option>${["concept", "metric", "relationship", "constraint"].map((k) => `<option value="${k}">${esc(t(`kind_${k}`))}</option>`).join("")}</select>
      ${subdomains.length ? `<select id="sub"><option value="">${esc(t("allSubdomains"))}</option>${subdomains.map((s) => `<option>${esc(s)}</option>`).join("")}</select>` : ""}
      <span class="grow"></span>
      <label class="row small">${esc(t("bulkAt"))} <input id="thr" type="number" min="0" max="1" step="0.05" value="0.8" style="width:72px"></label>
      <button class="btn primary" id="bulk">${icon("badge-check")}${esc(t("certifyAbove"))}</button></div></div>
    <div id="queue"></div>`;
  const load = async () => {
    const q = new URLSearchParams({ kind: $("#kind").value, subdomain: $("#sub")?.value || "" });
    const data = await api(P(`/queue?${q}`));
    $("#queue").innerHTML = `<p class="small muted">${esc(t("openItems", { n: data.total }))}</p>` +
      data.items.map((i) => `<div class="panel">
        <div class="row">${tag(t(`kind_${i.kind}`))}<b>${esc(i.id)}</b>${badge(i.status)}${conf(i.confidence)}<span class="small muted">${esc(t("impact"))} ${i.impact}</span>
          ${i.reasons.map((r) => tag(r, "draft")).join("")}<div class="grow"></div>
          ${i.status !== "conflict" ? `<button class="btn sm ok" data-act="certify" data-item="${esc(i.kind)}:${esc(i.id)}">${icon("badge-check")}${esc(t("certify"))}</button>
          <button class="btn sm bad" data-act="reject" data-item="${esc(i.kind)}:${esc(i.id)}">${icon("circle-x")}${esc(t("reject"))}</button>` : ""}</div>
        ${i.alternatives ? `<div class="alts">${i.alternatives.map((a, n) => `<div class="alt"><pre>${esc(a.expr)}</pre><div class="small">${esc(a.description || "")}</div>
            <button class="btn primary sm" data-resolve="${esc(i.id)}" data-pick="${n}">${icon("check")}${esc(t("keepThis"))}</button></div>`).join("")}</div>
          <label class="small">${esc(t("keptDefinition"))} <input class="desc" data-for="${esc(i.id)}" style="width:100%"></label>` : ""}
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
        toast(t("resolved", { item: b.dataset.resolve }));
      } else {
        await post(P("/review"), { item: b.dataset.item, action: b.dataset.act, by: reviewer() });
        toast(t("done", { action: t(b.dataset.act), item: b.dataset.item }));
      }
      load();
    } catch (e) { toast(e.message, true); }
  };
  $("#bulk").onclick = async () => {
    try {
      const r = await post(P("/review/bulk"), { threshold: Number($("#thr").value), by: reviewer() });
      toast(t("certifiedN", { n: r.certified.length }));
      load();
    } catch (e) { toast(e.message, true); }
  };
  load();
}

// --- health (retrieval vs citation, like Ontology Manager) ----------------------------------------

async function health() {
  const h = await api(P("/health"));
  const subs = Object.entries(h.subdomains);
  const max = Math.max(1, ...subs.map(([, v]) => v.retrieved || 0));
  $("#view").innerHTML = head(t("healthTitle"), t("healthHelp")) + `
    <div class="cards">
      ${card("message-circle", h.questions, t("questions"))}
      ${card("check", `${pct(h.answered, h.questions)}%`, t("answeredPct"))}
      ${card("badge-check", h.certified_answers, t("certifiedAnswers"))}
      ${card("circle-help", h.gaps, t("gaps"), h.gaps ? "var(--bad)" : "")}
    </div>
    ${!h.questions ? `<div class="panel empty"><p class="muted">${esc(t("noUsage"))}</p></div>` : `
    <div class="grid2">
      <div class="panel"><h3>${esc(t("bySubdomain"))}</h3>
        ${subs.map(([k, v]) => `<div style="margin:8px 0"><div class="row small between"><b>${esc(k === "(none)" ? state.project : k)}</b>
          <span class="muted">${v.retrieved || 0} ${esc(t("retrieved"))} · ${v.cited || 0} ${esc(t("cited"))}</span></div>
          <div class="bar"><i style="width:${(100 * (v.retrieved || 0)) / max}%"></i></div>
          <div class="bar cited" style="margin-top:3px"><i style="width:${(100 * (v.cited || 0)) / max}%"></i></div></div>`).join("")}
        <div class="legend small muted"><span><span class="bar" style="width:24px;min-width:24px"><i style="width:100%"></i></span>${esc(t("retrieved"))}</span>
          <span><span class="bar cited" style="width:24px;min-width:24px"><i style="width:100%"></i></span>${esc(t("cited"))}</span>
          <span>${Object.entries(h.clients).map(([k, v]) => `${esc(k)}: ${v}`).join(" · ")}</span></div></div>
      <div>
        <div class="panel"><h3>${icon("sigma")} ${esc(t("topMetrics"))}</h3><ul class="list small">${h.top_metrics.map(([m, n]) => `<li class="row between"><span>${esc(m)}</span><b>${n}</b></li>`).join("") || `<li class="muted">${esc(t("none"))}</li>`}</ul></div>
        <div class="panel"><h3>${icon("folder-tree")} ${esc(t("topConcepts"))}</h3><ul class="list small">${h.top_concepts.map(([c, n]) => `<li class="row between"><span>${esc(c)}</span><b>${n}</b></li>`).join("") || `<li class="muted">${esc(t("none"))}</li>`}</ul></div>
      </div>
    </div>
    <div class="panel"><h3>${esc(t("recentQuestions"))}</h3><table>
      <tr><th>${esc(t("when"))}</th><th>${esc(t("client"))}</th><th>${esc(t("status"))}</th><th>${esc(t("question"))}</th></tr>
      ${h.recent.map((e) => `<tr><td class="small">${esc((e.at || "").replace("T", " ").slice(0, 16))}</td><td>${tag(e.client || "")}</td><td>${badge(e.status)}</td><td>${esc(e.question)}${e.metric ? ` <code class="muted">${esc(e.metric)}</code>` : ""}</td></tr>`).join("")}</table></div>`}`;
}

// --- insights ------------------------------------------------------------------------------------

async function insights() {
  const [rows, ont] = await Promise.all([api(P("/insights")), api(P("/ontology"))]);
  // Show names in the reader's language, not identifiers: concept:Customer -> "Client" in French.
  const display = (item) => {
    const id = item.replace(/^(concept|metric):/, "");
    const c = ont.concepts.find((x) => x.name === id);
    const m = ont.metrics.find((x) => x.id === id);
    return c ? L(c.label, id) : m ? L(m.label, id) : id;
  };
  const ic = { write_definition: "pencil", translate: "languages", certify: "badge-check", resolve_conflict: "triangle-alert",
               translate_metric: "sigma", knowledge_gap: "circle-help", add_asset: "table" };
  $("#view").innerHTML = head(t("insightsTitle"), t("insightsHelp")) +
    (rows.length ? rows.slice(0, 80).map((r, i) => `<div class="panel insight"><div class="ico">${icon(ic[r.type] || "sparkles")}</div>
      <div class="grow"><b>${esc(t(`ins_${r.type}`, { item: display(r.item) }))}</b>
        <div class="small muted">${r.impact ? esc(t("affects", { n: r.impact })) : r.queries ? `${r.queries} ${esc(t("questions"))} (SQL)` : ""}</div></div>
      <button class="btn sm" data-i="${i}">${icon("chevron-right")}${esc(t("open"))}</button></div>`).join("")
      : `<div class="panel empty"><p class="muted">${esc(t("noInsights"))}</p></div>`);
  $("#view").onclick = (ev) => {
    const b = ev.target.closest("[data-i]");
    if (!b) return;
    const r = rows[Number(b.dataset.i)];
    if (r.type === "resolve_conflict") go("review");
    else if (r.type === "knowledge_gap") go("ask");
    else if (r.type === "add_asset") go("lineage", { lineageAsset: `table:${r.item}` });
    else if (r.type === "translate_metric" || r.item.startsWith("metric:")) go("ontology", { metric: r.item.replace(/^metric:/, "") });
    else go("ontology", { selected: r.item.replace(/^concept:/, ""), metric: null, editing: r.type !== "certify" });
  };
}

// --- governance ----------------------------------------------------------------------------------

async function governanceView() {
  const g = await api(P("/governance"));
  $("#view").innerHTML = head(t("governance")) + `
    <div class="grid2">
      <div class="panel"><h3>${icon("shield-check")} ${esc(t("coverage"))}</h3><table>${Object.entries(g.stats).map(([k, v]) => `<tr><td>${esc(k)}</td><td><b>${esc(v)}</b></td></tr>`).join("")}</table></div>
      <div class="panel"><div class="row"><h3 class="grow">${icon("triangle-alert")} ${esc(t("findings"))}</h3>
        <select id="sev"><option value="">${esc(t("allSeverities"))}</option><option>high</option><option>medium</option><option>low</option></select></div>
        <p class="small muted">${esc(t("findingsHelp", { n: g.total }))}</p><div class="scroll"><table id="findings"></table></div></div>
    </div>`;
  const draw = () => {
    const sev = $("#sev").value;
    $("#findings").innerHTML = `<tr><th>${esc(t("severity"))}</th><th>${esc(t("category"))}</th><th>${esc(t("asset"))}</th><th>${esc(t("finding"))}</th></tr>` +
      g.findings.filter((f) => !sev || f.severity === sev).map((f) => `<tr><td>${tag(f.severity, f.severity)}</td><td>${esc(f.category)}</td><td><code>${esc(f.asset)}</code></td><td>${esc(f.message)}</td></tr>`).join("");
  };
  $("#sev").onchange = draw;
  draw();
}

// --- lineage -------------------------------------------------------------------------------------

async function lineageView() {
  $("#view").innerHTML = head(t("nav_lineage")) + `
    <div class="panel"><div class="row">
      <input id="asset" list="asset-list" placeholder="${esc(t("lineageSearch"))}" class="grow" style="min-width:320px" value="${esc(state.lineageAsset)}">
      <datalist id="asset-list"></datalist>
      <select id="dir"><option value="up">${esc(t("upstream"))}</option><option value="down">${esc(t("downstream"))}</option></select>
      <button class="btn primary" id="trace">${icon("git-branch")}${esc(t("trace"))}</button></div></div>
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
    state.lineageAsset = $("#asset").value;
    try {
      const l = await api(P(`/lineage?asset=${encodeURIComponent($("#asset").value)}&direction=${$("#dir").value}`));
      const a = l.asset;
      $("#lineage").innerHTML = `<div class="grid2">
        <div class="panel"><h3>${esc(a.id)}</h3><p>${esc(a.description || "")}</p>
          <p class="small">${a.owner ? `${esc(t("owner"))} ${esc(a.owner)} · ` : ""}${a.layer ? tag(a.layer) : ""} ${(a.classification || []).map((c) => tag(c, c)).join(" ")}</p>
          <p class="small muted">${esc(t("seenIn"))}: ${esc((a.sources || []).join(", "))}${a.tags?.length ? ` · ${esc(t("tags"))} ${esc(a.tags.join(", "))}` : ""}</p>
          <pre>${esc(JSON.stringify(a.properties, null, 1))}</pre></div>
        <div class="panel"><h3>${esc(l.direction === "up" ? t("upstream") : t("downstream"))} (${l.nodes.length})</h3>
          <ul class="list ltree">${l.nodes.map((n) => `<li style="padding-left:${(n.level - 1) * 18}px" class="clickable" data-id="${esc(n.id)}">
            ${tag(n.kind)} <code>${esc(n.id.split(":").slice(1).join(":"))}</code> ${(n.classification || []).map((c) => tag(c, c)).join(" ")}
            ${n.owner ? `<span class="small muted">· ${esc(n.owner)}</span>` : ""}</li>`).join("") || `<li class="muted">${esc(t("nothingFound"))}</li>`}</ul></div></div>`;
      $("#lineage .ltree").onclick = (ev) => { const li = ev.target.closest("[data-id]"); if (li) { $("#asset").value = li.dataset.id; trace(); } };
    } catch (e) { toast(e.message, true); }
  };
  $("#trace").onclick = trace;
  $("#asset").onkeydown = (ev) => { if (ev.key === "Enter") trace(); };
  if (state.lineageAsset) trace();
}

// --- ask -----------------------------------------------------------------------------------------

async function askView() {
  $("#view").innerHTML = head(t("askTitle"), t("askHelp")) + `
    <div class="grid2">
      <div>
        <div class="panel"><textarea id="question" rows="3" placeholder="${esc(t("askPh"))}"></textarea>
          <div class="row end" style="margin-top:8px"><button class="btn primary" id="ask">${icon("send")}${esc(t("ask"))}</button></div></div>
        <div id="answer"></div>
      </div>
      <div>
        <div class="panel"><div class="row"><h3 class="grow">${esc(t("goldenQuestions"))}</h3><button class="btn sm" id="golden">${icon("refresh-cw")}${esc(t("run"))}</button></div><div id="golden-out"></div></div>
        <div class="panel"><h3>${esc(t("knowledgeGaps"))}</h3><div id="gaps"></div></div>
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
        ${a.ambiguities.map((x) => `<p class="small" style="color:var(--warn)">${icon("triangle-alert")} ${esc(x)}</p>`).join("")}
        ${a.sql ? `<pre>${esc(a.sql)}</pre>` : ""}
        ${a.concepts.length ? `<p class="small">${esc(t("concept"))}: ${esc(a.concepts.join(", "))}</p>` : ""}
        ${a.sources.length ? `<p class="small muted">${esc(t("sources"))}: ${esc(a.sources.join(" · "))}</p>` : ""}</div>`;
      loadGaps();
    } catch (e) { toast(e.message, true); }
  };
  const loadGolden = async () => {
    const rows = await api(P("/golden"));
    const pass = rows.filter((r) => r.outcome === "pass").length;
    $("#golden-out").innerHTML = rows.length ? `<p><b>${pass}/${rows.length}</b> ${esc(t("passing"))}</p><ul class="list small">${rows.map((r) => `<li>${badge(r.outcome)} ${esc(r.ask)}${r.detail ? `<div class="muted">${esc(r.detail)}</div>` : ""}</li>`).join("")}</ul>`
      : `<p class="muted small">${esc(t("noGolden"))}</p>`;
  };
  const loadGaps = async () => {
    const gaps = await api(P("/gaps"));
    $("#gaps").innerHTML = gaps.length ? `<ul class="list small">${gaps.map((g) => `<li><b>${esc(g.question)}</b> <span class="muted">${esc(t("asked", { n: g.count }))} · ${esc(g.reason)} · ${esc(t("forWhom", { who: g.assignee || t("owner") }))}</span></li>`).join("")}</ul>` : `<p class="muted small">${esc(t("noneYet"))}</p>`;
  };
  $("#ask").onclick = ask;
  $("#question").onkeydown = (ev) => { if (ev.key === "Enter" && !ev.shiftKey) { ev.preventDefault(); ask(); } };
  $("#golden").onclick = loadGolden;
  loadGolden();
  loadGaps();
}

// --- publish -------------------------------------------------------------------------------------

async function publishView() {
  const labels = { databricks: "Databricks", osi: "Open Semantic Interchange", owl: "OWL + SKOS + SHACL", lineage: "OpenLineage" };
  $("#view").innerHTML = head(t("publishTitle"), t("publishHelp")) + `
    <div class="panel"><div class="row" id="targets">${state.config.targets.map((tg) => `<button class="btn" data-t="${esc(tg)}">${icon("send")}${esc(labels[tg] || tg)}</button>`).join("")}
      <a class="btn" href="${P("/download/ontology")}">${icon("download")}${esc(t("downloadOntology"))}</a></div></div>
    <div class="grid2" style="grid-template-columns:340px 1fr;margin-top:14px"><div class="panel"><ul class="list" id="files"><li class="muted">${esc(t("chooseTarget"))}</li></ul></div>
      <div class="panel"><pre id="file" style="max-height:65vh">${esc(t("selectFile"))}</pre></div></div>`;
  $("#targets").onclick = async (ev) => {
    const tg = ev.target.closest("[data-t]")?.dataset.t;
    if (!tg) return;
    const out = await api(P(`/compile/${tg}`));
    $("#files").innerHTML = `<li><a class="btn primary sm" href="${P(`/download/${tg}`)}">${icon("download")}${esc(t("downloadAll"))}</a></li>` +
      out.files.map((f, i) => `<li class="clickable" data-i="${i}"><code>${esc(f.path)}</code> <span class="small muted">${f.size}</span></li>`).join("");
    $("#files").onclick = (e2) => { const li = e2.target.closest("[data-i]"); if (li) $("#file").textContent = out.files[Number(li.dataset.i)].content; };
    if (out.files[0]) $("#file").textContent = out.files[0].content;
  };
}

// --- activity ------------------------------------------------------------------------------------

async function activityView() {
  const rows = await api(P("/audit"));
  $("#view").innerHTML = head(t("nav_activity"), t("activityHelp")) + `<div class="panel"><table>
    <tr><th>${esc(t("when"))}</th><th>${esc(t("who"))}</th><th>${esc(t("action"))}</th><th>${esc(t("item"))}</th></tr>
    ${rows.map((r) => `<tr><td class="small">${esc((r.at || "").replace("T", " ").slice(0, 19))}</td><td>${esc(r.by || "")}</td><td>${esc(r.action)}${r.fields ? ` <span class="muted small">(${esc(r.fields.join(", "))})</span>` : ""}</td><td><code>${esc(r.item || "")}</code></td></tr>`).join("")}</table></div>`;
}

// --- edit the model: any item in YAML, or the whole file ------------------------------------------

const SECTIONS = ["header", "concepts", "relationships", "metrics", "constraints", "rules", "events", "actions",
  "golden_questions", "notes", "gaps"];
const NAMED = new Set(["concepts", "metrics", "rules", "actions", "events"]);
const TEMPLATES = {
  concepts: "label: {en: , fr: }\ndefinition: \ndefinitions: {en: , fr: }\nidentity_key: \nbindings: []\nproperties: {}\nsynonyms: []\nowner: \nsubdomain: \n",
  relationships: "from: \nverb: \nto: \ncardinality: n..1\njoin: {from: , to: }\n",
  metrics: "label: {en: , fr: }\ndescription: \nbase: \nexpr: \ngrain: []\nfilters: []\nsynonyms: []\n",
  constraints: "concept: \nkind: not_null\ntarget: \nrule: \nseverity: error\n",
  rules: "applies_to: \ndefinition: \nexpr: \n",
  events: "- created\n- closed\n",
  actions: "on: \ninputs: []\nprecondition: \napproval: \nsensitive: false\n",
  golden_questions: "ask: \nexpect_metric: \nexpect_dimensions: []\n",
  notes: "about: concept:\ntext: \nauthor: \n",
  gaps: "question: \nreason: \n",
};

async function editorView() {
  state.items = await api(P("/items"));
  const ed = state.editor || (state.editor = { section: "source" });
  $("#view").innerHTML = head(t("nav_editor"), t("editorHelp")) + `
    <div class="editgrid">
      <div class="panel">
        <input id="ed-q" placeholder="${esc(t("search"))}" style="width:100%">
        <div class="tree scroll" id="ed-tree" style="margin-top:8px"></div>
      </div>
      <div class="panel" id="ed-pane"></div>
    </div>`;
  $("#ed-q").oninput = drawEditTree;
  drawEditTree();
  openEditItem(ed);
}

function drawEditTree() {
  const q = ($("#ed-q")?.value || "").toLowerCase();
  const ed = state.editor;
  const leaf = (s, it) => `<div class="leaf ${ed.section === s && ed.id === it.id && !ed.isNew ? "sel" : ""}" data-s="${esc(s)}" data-id="${esc(it.id)}">
    ${it.status ? `<i class="dot ${esc(it.status)}"></i>` : ""}<span class="ellipsis">${esc(it.label ? L(it.label, it.id) : it.id || t("sec_header"))}</span></div>`;
  $("#ed-tree").innerHTML = `<div class="leaf ${ed.section === "source" ? "sel" : ""}" data-s="source" style="padding-left:6px">${icon("file-code")}<b>${esc(t("wholeFile"))}</b></div>
    ${SECTIONS.map((s) => {
      const rows = (state.items[s] || []).filter((it) => !q || it.id.toLowerCase().includes(q) || L(it.label).toLowerCase().includes(q));
      if (s === "header") return leaf(s, rows[0] || { id: "" });
      return `<details ${q || ed.section === s ? "open" : ""}><summary>${esc(t(`sec_${s}`))}<span class="cnt">${rows.length}</span>
        <button class="btn sm ghost" data-new="${esc(s)}" title="${esc(t("newItem"))}" aria-label="${esc(t("newItem"))}">${icon("plus")}</button></summary>
        ${rows.map((it) => leaf(s, it)).join("")}</details>`;
    }).join("")}`;
  $("#ed-tree").onclick = (ev) => {
    const add = ev.target.closest("[data-new]");
    if (add) { ev.preventDefault(); openEditItem({ section: add.dataset.new, id: null, isNew: true }); return; }
    const el = ev.target.closest(".leaf");
    if (el) openEditItem({ section: el.dataset.s, id: el.dataset.id || "" });
  };
}

async function openEditItem(target) {
  state.editor = target;
  drawEditTree();
  const pane = $("#ed-pane");
  const { section, id, isNew } = target;
  let text = "", deps = [];
  try {
    if (section === "source") text = (await api(P("/source"))).yaml;
    else if (isNew) text = TEMPLATES[section] || "";
    else ({ yaml: text, dependents: deps } = await api(P(`/item?section=${encodeURIComponent(section)}&id=${encodeURIComponent(id)}`)));
  } catch (e) { pane.innerHTML = `<p class="error">${esc(e.message)}</p>`; return; }
  const named = NAMED.has(section);
  const title = section === "source" ? t("wholeFile") : `${t(`sec_${section}`)}${isNew ? " · " + t("newItem") : id ? " › " + id : ""}`;
  pane.innerHTML = `
    <div class="row"><h3 class="grow" style="margin:0">${icon(section === "source" ? "file-code" : "pencil")} ${esc(title)}</h3>
      ${deps.length ? `<span class="small muted" title="${esc(deps.join("\n"))}">${esc(t("usedBy", { n: deps.length }))}</span>` : ""}</div>
    <form class="form" id="ed-form">
      ${named ? `<label>${esc(t("itemName"))}<input name="name" value="${esc(isNew ? "" : id)}" required></label>` : ""}
      <textarea name="yaml" class="code" spellcheck="false" rows="${section === "source" ? 30 : 20}">${esc(text)}</textarea>
      <p class="error small" id="ed-error" role="alert"></p>
      <div class="row end">
        ${!isNew && section !== "source" && section !== "header" ? `<button class="btn bad" type="button" id="ed-delete">${icon("trash-2")}${esc(t("del"))}</button><span class="grow"></span>` : ""}
        <button class="btn" type="button" id="ed-revert">${esc(isNew ? t("cancel") : t("revert"))}</button>
        <button class="btn primary" type="submit">${icon("save")}${esc(t("save"))}</button>
      </div>
      <p class="small muted">${esc(t("yamlHelp"))}</p>
    </form>`;
  const area = pane.querySelector("textarea");
  area.onkeydown = (ev) => {
    if (ev.key === "Tab") { ev.preventDefault(); area.setRangeText("  ", area.selectionStart, area.selectionEnd, "end"); }
    if ((ev.ctrlKey || ev.metaKey) && ev.key === "s") { ev.preventDefault(); $("#ed-form").requestSubmit(); }
  };
  $("#ed-revert").onclick = () => openEditItem(isNew ? { section: "source" } : target);
  if ($("#ed-delete")) $("#ed-delete").onclick = () => deleteItem(section, id);
  $("#ed-form").onsubmit = async (ev) => {
    ev.preventDefault();
    const f = new FormData(ev.target);
    try {
      if (section === "source") {
        const r = await api(P("/source"), { method: "PUT", body: JSON.stringify({ yaml: f.get("yaml"), by: reviewer() }) });
        toast(t("savedChanges", { c: r.changed.length, r: r.removed.length }));
        state.items = await api(P("/items"));
        return openEditItem(target);
      }
      const name = named ? String(f.get("name")).trim() : null;
      const r = await api(P("/item"), { method: "PUT", body: JSON.stringify({
        section, id: isNew ? null : id, new_id: named ? name : null, yaml: f.get("yaml"), by: reviewer() }) });
      toast(r.recertify ? t("recertify") : named && !isNew && name !== id ? t("renamed") : t("saved"));
      state.items = await api(P("/items"));
      openEditItem({ section: r.section, id: r.id });
    } catch (e) { $("#ed-error").textContent = e.message; }
  };
}

async function deleteItem(section, id) {
  if (!confirm(t("deleteConfirm", { item: id }))) return;
  const url = (cascade) => P(`/item?section=${encodeURIComponent(section)}&id=${encodeURIComponent(id)}&cascade=${cascade}&by=${encodeURIComponent(reviewer())}`);
  try {
    let r;
    try { r = await api(url(false), { method: "DELETE" }); } catch (e) {
      if (e.status !== 400 || !e.message.includes("used by") || !confirm(t("deleteCascade", { msg: e.message }))) throw e;
      r = await api(url(true), { method: "DELETE" });
    }
    toast(t("deletedN", { n: r.deleted.length }));
    state.items = await api(P("/items"));
    openEditItem({ section: "source" });
  } catch (e) { $("#ed-error").textContent = e.message; }
}

const VIEWS = { needs, plugin, discover: discoverView, infer, overview: infer, ontology, editor: editorView, review: reviewView, health, insights, governance: governanceView, lineage: lineageView,
                ask: askView, publish: publishView, activity: activityView };

// --- connect -------------------------------------------------------------------------------------

function openConnect() {
  $("#connect-error").textContent = "";
  $("#connect").showModal();
}

$("#connect-cancel").onclick = () => $("#connect").close();
$("#connect-form").onsubmit = async (ev) => {
  ev.preventDefault();
  const name = new FormData(ev.target).get("name");
  try {
    const p = await post("/api/projects", { name });
    $("#connect").close();
    ev.target.reset();
    state.selected = null;
    state.metric = null;
    await loadProjects(p.name);
    localStorage.setItem("ks.project", state.project);
    go("needs");
  } catch (e) {
    $("#connect-error").textContent = e.message;
  }
};

// --- start ---------------------------------------------------------------------------------------

$("#nav").onclick = (ev) => { const b = ev.target.closest("button"); if (b) go(b.dataset.view, { metric: null }); };
// nav buttons are re-rendered on every language or stage change; one delegated handler serves them all
document.querySelectorAll("[data-lang]").forEach((b) => {
  b.onclick = () => { state.lang = b.dataset.lang; localStorage.setItem("ks.lang", state.lang); applyStaticText(); loadProjects(state.project).then(render); };
});
$("#connect-btn").onclick = openConnect;
$("#project").onchange = (ev) => { state.project = ev.target.value; state.selected = null; state.metric = null; localStorage.setItem("ks.project", state.project); loadProjects(state.project).then(render); };
$("#reviewer").value = localStorage.getItem("ks.reviewer") || "";
$("#reviewer").onchange = () => localStorage.setItem("ks.reviewer", $("#reviewer").value.trim());

(async () => {
  try { $("#icons").innerHTML = await (await fetch("/static/vendor/icons.svg")).text(); } catch (_) { /* icons are decorative */ }
  try { state.config = await api("/api/config"); } catch (_) { /* defaults */ }
  const hash = location.hash.slice(1);
  applyStaticText();
  await loadProjects();
  const firstOpen = BUILD.map(([v]) => v).find((v) => !state.stage[STAGE_OF[v]]) || "infer";
  go(VIEWS[hash] ? hash : (state.stage.discover ? "infer" : firstOpen));
})();
