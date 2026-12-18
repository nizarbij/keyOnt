// ONTOGEN web app. Plain JS, no build step. Every value from customer metadata goes through esc().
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
  const plain = ([view, ic]) => `<button type="button" data-view="${view}" ${view === state.view ? 'aria-current="page"' : ""}>${icon(ic)}<span>${esc(t(`nav_${view}`))}</span></button>`;
  $("#nav").innerHTML = `${plain(["home", "layout-dashboard"])}<div class="navgroup">${esc(t("build"))}</div>${BUILD.map(step).join("")}
    <div class="navgroup">${esc(t("use"))}</div>${USE.map(plain).join("")}
    <div class="navgroup">${esc(t("help"))}</div>${plain(["guide", "circle-help"])}`;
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
const USE = [["domain", "network"], ["architecture", "layers"], ["ask", "message-circle"], ["faq", "book-open"], ["health", "activity"], ["insights", "lightbulb"], ["governance", "shield-check"],
  ["lineage", "git-branch"], ["sources", "database"], ["activity", "history"]];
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
  if (state.cleanup) { state.cleanup(); state.cleanup = null; }  // a view that runs a loop (the 3D architecture) stops it
  $("#view").onclick = null;  // views attach their own handlers; never let one leak into the next
  if (!state.project && !NO_PROJECT.has(state.view)) return renderEmpty();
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
  const done = async () => { await loadProjects(state.project); go("discover", { autoDiscover: true }); };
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
  const claude = agentReady();
  const running = agent.live && agent.live.project === state.project;
  const typeIcon = { SQL: "file-code", YAML: "file-code", JSON: "file-json", CSV: "file-spreadsheet", Excel: "file-spreadsheet", "Power BI": "layout-dashboard", Docs: "book-open", Python: "file-code", Notebooks: "book-open" };
  const report = s.agent_report;
  $("#view").innerHTML = head(t("discoverTitle"), claude ? t("discoverHelpClaude", { agent: agentName() }) : t("discoverHelp"),
      `<div class="row">${agentPicker()}${claude ? `<button class="btn primary" id="d-claude" ${running ? "disabled" : ""}>${icon("sparkles")}${esc(t("discoverClaude", { agent: agentName() }))}</button>` : ""}
       <button class="btn ${claude ? "" : "primary"}" id="d-run" ${running ? "disabled" : ""} title="${esc(t("discoverCodeHelp"))}">${icon("play")}${esc(claude ? t("discoverCode") : t("runDiscovery"))}</button>
       ${s.stage.discover ? `<button class="btn" id="d-next">${icon("chevron-right")}${esc(t("continueTo", { step: t("nav_infer") }))}</button>` : ""}</div>`) + `
    <p class="small muted">${icon("plug")} ${esc(s.source || "")}</p>
    <div class="panel agent-run" id="d-agent" ${running || report ? "" : "hidden"}>
      <div class="row between"><h3>${icon("sparkles")} ${esc(t("discoveryAgent", { agent: report && !running ? (report.by || "").replace(/ \(.*$/, "") || agentName() : agentName() }))}</h3>
        <button class="btn sm" id="d-stop" ${running ? "" : "hidden"}>${esc(t("agentStop"))}</button></div>
      <div id="d-log" class="agent-log-inline"></div>
      ${!running && report ? `<p class="small muted">${esc(t("agentReportAt", { at: (report.at || "").replace("T", " ").slice(0, 16), n: (report.steps || []).length }))}</p>
        <div class="agent-msg-a">${markdown(report.text || "")}</div>` : ""}
    </div>
    <h3>${esc(t("filesFound"))}</h3>
    <div class="cards">${Object.entries(s.files || {}).map(([k, v]) => card(typeIcon[k] || "folder", v, `${k} ${t("files")}`)).join("")}</div>
    <div class="panel"><h3>${icon("search")} ${esc(t("recognised"))}</h3>
      <ul class="list small">${(s.log || []).map((l) => `<li class="row">${l.startsWith("!") ? icon("triangle-alert") : icon("check")}<span>${esc(l.replace(/^[>!] ?/, ""))}</span></li>`).join("") || `<li class="muted">${esc(t("notDiscovered"))}</li>`}</ul></div>`;
  if (running) {  // Claude is still at work from an earlier visit: show its live log here again
    $("#d-log").replaceWith(agent.live.box);
    $("#d-stop").onclick = () => agent.live?.stop();
  }
  // Claude runs the whole discovery: ONTOGEN's readers, the house layouts, the platform, the accesses, a report.
  const startClaude = async () => {
    const box = document.createElement("div");
    box.id = "d-log";
    box.className = "agent-log-inline";
    $("#d-agent").hidden = false;
    $("#d-agent .agent-msg-a")?.remove();
    $("#d-agent p.muted")?.remove();
    $("#d-log").replaceWith(box);
    const project = state.project;
    const run = runAgent({ action: "discover", argument: project, project }, box);
    agent.live = { project, box, stop: run.stop };
    $("#d-claude").disabled = $("#d-run").disabled = true;
    $("#d-stop").hidden = false;
    $("#d-stop").onclick = run.stop;
    const res = await run.promise;
    agent.live = null;
    await loadProjects(project);
    const here = state.view === "discover" && state.project === project;
    if (res.error) {  // keep Claude's log and its error on screen; let the user retry or use the code alone
      if (here) { $("#d-claude").disabled = $("#d-run").disabled = false; $("#d-stop").hidden = true; }
      else toast(res.error, true);
    } else if (here) render();
    else toast(t("agentDiscoveryDone", { project }));
  };
  bindAgentPicker();
  if (claude) $("#d-claude").onclick = startClaude;
  $("#d-run").onclick = async () => {
    const b = $("#d-run");
    b.disabled = true;
    b.textContent = t("discovering");
    try { await post(P("/discover"), {}); await loadProjects(state.project); render(); }
    catch (e) { toast(e.message, true); b.disabled = false; b.textContent = claude ? t("discoverCode") : t("runDiscovery"); }
  };
  if ($("#d-next")) $("#d-next").onclick = () => go("infer");
  if (state.autoDiscover && claude && !running) {  // just plugged in: Claude starts on its own
    state.autoDiscover = false;
    startClaude();
  }
  state.autoDiscover = false;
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
  // The tree is redrawn on every selection: keep the folders the user opened or closed, and the scroll.
  const tree = $("#tree");
  const was = new Map([...tree.querySelectorAll("details[data-key]")].map((d) => [d.dataset.key, d.open]));
  const scroll = tree.scrollTop;
  const open = (key, byDefault) => ((was.has(key) && !q ? was.get(key) : byDefault) ? "open" : "");
  tree.innerHTML = `<details data-key="domain" ${open("domain", true)}><summary>${icon("database")} ${esc(ont.domain)}<span class="cnt">${ont.concepts.length}</span></summary>
    ${names.length === 1 && names[0] === "" ? groups[""].map(leaf).join("") : names.map((n) => `<details data-key="sub:${esc(n)}" ${open(`sub:${n}`, names.length <= 6 || groups[n].some((c) => c.name === state.selected) || q)}>
      <summary>${icon("folder")} ${esc(n || t("unassignedSub"))}<span class="cnt">${groups[n].length}</span></summary>${groups[n].map(leaf).join("")}</details>`).join("")}
    </details>
    ${metrics.length ? `<details data-key="metrics" ${open("metrics", q || !!state.metric) || (state.metric ? "open" : "")}><summary>${icon("sigma")} ${esc(t("metrics"))}<span class="cnt">${metrics.length}</span></summary>
      ${metrics.map((m) => `<div class="leaf ${m.id === state.metric ? "sel" : ""}" data-m="${esc(m.id)}"><i class="dot ${esc(m.status)}"></i>${esc(L(m.label, m.id))}</div>`).join("")}</details>` : ""}`;
  tree.scrollTop = scroll;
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
    ${(c.notes || []).length ? `<h4>${esc(t("snippets"))}</h4><ul class="list small">${c.notes.map((n) => `<li><div>${esc(n.text)}</div>${n.source ? `<code class="muted">${esc(n.source)}</code>` : ""}</li>`).join("")}</ul>` : ""}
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
  $("#view").innerHTML = head(t("nav_lineage"), t("lgHelp")) + `
    <div class="panel"><div class="row">
      <div class="combo grow">${icon("search")}<input id="asset" role="combobox" aria-expanded="false" aria-controls="asset-list" autocomplete="off"
        placeholder="${esc(t("lineageSearch"))}" value="${esc(state.lineageAsset)}"><div class="combo-list" id="asset-list" role="listbox" hidden></div></div>
      <label class="row small">${esc(t("lgDepth"))} <select id="lg-depth">${[2, 4, 6, 8, 12].map((d) => `<option ${d === (state.lineageDepth || 8) ? "selected" : ""}>${d}</option>`).join("")}</select></label>
      <label class="row small"><input type="checkbox" id="lg-cols" ${state.lineageColumns ? "checked" : ""}> ${esc(t("lgColumns"))}</label>
    </div></div>
    <div class="lg"><div class="panel lg-graph"><div id="lg-cy"></div><p class="lg-empty muted">${esc(t("lgPick"))}</p></div>
      <div class="panel lg-side" id="lg-side"></div></div>`;
  let all = null, cy = null, active = -1;
  const input = $("#asset"), list = $("#asset-list");
  const ORDER = ["concept", "metric", "table", "semantic_model", "dashboard", "measure", "column"];

  // --- the search: everything at once on focus, grouped by kind, filtered as you type ---
  const load = async () => (all ||= await api(P("/assets?q=&limit=5000&columns=false&ontology=true")));
  const renderList = async () => {
    const q = input.value.trim().toLowerCase();
    let hits = (await load()).filter((h) => !q || h.name.toLowerCase().includes(q) || h.id.toLowerCase().includes(q));
    if (q.length >= 2) hits = hits.concat((await api(P(`/assets?q=${encodeURIComponent(q)}&limit=60`))).filter((h) => h.kind === "column"));
    const groups = ORDER.map((k) => [k, hits.filter((h) => h.kind === k)]).filter(([, hs]) => hs.length);
    list.innerHTML = groups.map(([k, hs]) => `<div class="combo-h">${esc(t(`lk_${k}`))} <b>${hs.length}</b></div>
      ${hs.slice(0, q ? 80 : 40).map((h) => `<div class="combo-i" role="option" data-id="${esc(h.id)}"><span>${esc(h.name)}</span>
        ${h.layer ? tag(h.layer, `layer-${h.layer}`) : ""}<code>${esc(h.id.split(":").slice(1).join(":"))}</code></div>`).join("")}
      ${hs.length > (q ? 80 : 40) ? `<div class="combo-more muted small">${esc(t("lgMore", { n: hs.length - (q ? 80 : 40) }))}</div>` : ""}`).join("")
      || `<div class="combo-more muted small">${esc(t("nothingFound"))}</div>`;
    active = -1;
    list.hidden = false;
    input.setAttribute("aria-expanded", "true");
  };
  const close = () => { list.hidden = true; input.setAttribute("aria-expanded", "false"); };
  const pick = (id) => { input.value = id; close(); state.lineageAsset = id; draw(); };
  let timer;
  input.onfocus = renderList;
  input.onclick = renderList;
  input.oninput = () => { clearTimeout(timer); timer = setTimeout(renderList, 120); };
  input.onblur = () => setTimeout(close, 150);
  list.onmousedown = (ev) => ev.preventDefault();  // keep the focus while clicking an option
  list.onclick = (ev) => { const o = ev.target.closest("[data-id]"); if (o) pick(o.dataset.id); };
  input.onkeydown = (ev) => {
    const opts = [...list.querySelectorAll("[data-id]")];
    if (ev.key === "ArrowDown" || ev.key === "ArrowUp") {
      ev.preventDefault();
      if (list.hidden) { renderList(); return; }
      active = Math.max(0, Math.min(opts.length - 1, active + (ev.key === "ArrowDown" ? 1 : -1)));
      opts.forEach((o, i) => o.classList.toggle("on", i === active));
      opts[active]?.scrollIntoView({ block: "nearest" });
    } else if (ev.key === "Enter") {
      ev.preventDefault();
      if (opts[active]) pick(opts[active].dataset.id);
      else if (opts.length === 1) pick(opts[0].dataset.id);
      else if (input.value.includes(":")) pick(input.value.trim());
    } else if (ev.key === "Escape") close();
  };
  $("#lg-depth").onchange = (ev) => { state.lineageDepth = +ev.target.value; draw(); };
  $("#lg-cols").onchange = (ev) => { state.lineageColumns = ev.target.checked; draw(); };

  // --- the graph: sources on the left, consumers on the right ---
  const css = getComputedStyle(document.documentElement);
  const v = (n) => css.getPropertyValue(n).trim();
  const COLOR = { bronze: "#cd7f32", silver: "#94a3b8", gold: "#e0a91b", concept: v("--ok"), metric: "#a855f7", measure: "#c084fc",
                  semantic_model: "#8b5cf6", dashboard: "#ec4899", column: "#64748b", table: "#0ea5e9" };
  const colorOf = (n) => COLOR[n.layer] || COLOR[n.kind] || "#64748b";
  const side = (n, g) => {
    if (!n) return;
    const up = g.nodes.filter((x) => x.level < 0).length, down = g.nodes.filter((x) => x.level > 0).length;
    const open = n.kind === "concept" ? t("a3OpenConcept") : n.kind === "metric" ? t("a3OpenMetric") : null;
    $("#lg-side").innerHTML = `<div class="small muted">${esc(t(`lk_${n.kind}`))}${n.layer ? ` · ${esc(n.layer)}` : ""}${n.service ? ` · ${esc(n.service)}` : ""}</div>
      <h3>${esc(n.label)}</h3>${n.fqn ? `<code class="small">${esc(n.fqn)}</code>` : ""}
      ${n.description ? `<p class="small">${esc(n.description)}</p>` : ""}
      ${n.owner ? `<p class="small">${esc(t("owner"))} ${esc(n.owner)}</p>` : ""}
      ${(n.classification || []).map((c) => tag(c, c)).join(" ")}
      ${n.id === g.asset ? `<p class="small muted">${esc(t("lgCounts", { up, down }))}</p>` : ""}
      <div class="row" style="margin-top:10px">${open ? `<button class="btn primary" id="lg-open">${esc(open)}</button>` : ""}
        <a class="btn" href="?project=${encodeURIComponent(state.project)}&lang=${state.lang}&node=${encodeURIComponent(n.id)}#architecture">${icon("network")}${esc(t("lgOpen3d"))}</a></div>
      <h4>${esc(t("lgLegend"))}</h4><div class="lg-legend">${["bronze", "silver", "gold", "table", "semantic_model", "measure", "concept", "metric"]
        .map((k) => `<span><i style="background:${COLOR[k]}"></i>${esc(["bronze", "silver", "gold"].includes(k) ? k : t(`lk_${k}`))}</span>`).join("")}</div>
      <p class="small muted">${esc(t("lgHint"))}</p>`;
    const ob = $("#lg-open");
    if (ob) ob.onclick = () => (n.kind === "concept" ? (state.selected = n.id.slice(8), state.metric = null) : (state.metric = n.id.slice(7)), go("ontology"));
  };

  async function draw() {
    if (!state.lineageAsset) return;
    let g;
    try {
      g = await api(P(`/lineage/graph?asset=${encodeURIComponent(state.lineageAsset)}&depth=${state.lineageDepth || 8}&columns=${!!state.lineageColumns}`));
    } catch (e) { toast(e.message, true); return; }
    $(".lg-empty").hidden = true;
    const byLevel = new Map();
    const rank = (n) => [n.layer ? ["bronze", "silver", "gold"].indexOf(n.layer) : 9, ORDER.indexOf(n.kind), n.label];
    for (const n of g.nodes) (byLevel.get(n.level) || byLevel.set(n.level, []).get(n.level)).push(n);
    const pos = {};
    for (const [lv, ns] of byLevel) {
      ns.sort((a, b) => { const x = rank(a), y = rank(b); return x[0] - y[0] || x[1] - y[1] || String(x[2]).localeCompare(y[2]); });
      ns.forEach((n, i) => { pos[n.id] = { x: lv * 250, y: (i - (ns.length - 1) / 2) * 62 }; });
    }
    if (cy) cy.destroy();
    cy = cytoscape({
      container: $("#lg-cy"), minZoom: 0.15, maxZoom: 2.5, wheelSensitivity: 0.25,
      elements: [...g.nodes.map((n) => ({ data: { ...n, color: colorOf(n), text: n.label }, position: pos[n.id] })),
                 ...g.edges.map((e, i) => ({ data: { id: `e${i}`, source: e.from, target: e.to } }))],
      layout: { name: "preset" },
      style: [
        { selector: "node", style: { shape: "round-rectangle", width: "label", height: 30, padding: "10px", label: "data(text)", "text-valign": "center",
          "font-size": 12, color: "#fff", "background-color": "data(color)", "text-max-width": "200px", "text-wrap": "ellipsis",
          "border-width": 0, "font-family": "Segoe UI, system-ui, sans-serif" } },
        { selector: 'node[kind = "concept"]', style: { shape: "ellipse", "font-weight": 600 } },
        { selector: 'node[kind = "metric"], node[kind = "measure"]', style: { shape: "diamond", height: 34, padding: "14px" } },
        { selector: `node[id = "${g.asset.replace(/"/g, '\\"')}"]`, style: { "border-width": 4, "border-color": v("--accent"), "font-weight": 700 } },
        { selector: "edge", style: { width: 1.6, "line-color": v("--line") || "#cbd5e1", "target-arrow-color": v("--muted"), "target-arrow-shape": "triangle",
          "curve-style": "taxi", "taxi-direction": "rightward", "taxi-turn": "50%", "arrow-scale": 0.9 } },
        { selector: ".dim", style: { opacity: 0.18 } },
        { selector: "edge.hot", style: { "line-color": v("--accent"), "target-arrow-color": v("--accent"), width: 2.4 } },
      ],
    });
    cy.fit(undefined, 30);
    const asset = g.nodes.find((n) => n.id === g.asset);
    side(asset, g);
    cy.on("mouseover", "node", (ev) => {
      const n = ev.target;
      const path = n.predecessors().union(n.successors()).union(n);
      cy.elements().not(path).addClass("dim");
      path.edges().addClass("hot");
      side(n.data(), g);
    });
    cy.on("mouseout", "node", () => { cy.elements().removeClass("dim hot"); side(asset, g); });
    cy.on("tap", "node", (ev) => { const id = ev.target.id(); if (id !== g.asset) { input.value = id; state.lineageAsset = id; draw(); } });
    cy.on("dbltap", 'node[kind = "concept"], node[kind = "metric"]', (ev) => {
      const id = ev.target.id();
      if (id.startsWith("concept:")) { state.selected = id.slice(8); state.metric = null; } else state.metric = id.slice(7);
      go("ontology");
    });
  }
  state.cleanup = () => { if (cy) cy.destroy(); };
  if (state.lineageAsset) draw();
  else input.focus();
}

// --- architecture in 3D --------------------------------------------------------------------------

async function architectureView() {
  const toggle = (id, key, on = true) => `<label class="a3-tog"><input type="checkbox" id="${id}" ${on ? "checked" : ""}><span>${esc(t(key))}</span></label>`;
  $("#view").innerHTML = head(t("nav_architecture"), t("a3Help"), `<span class="a3-live off"><i></i><span>${esc(t("loading"))}</span></span>`) + `
    <div class="a3">
      <div class="a3-stage"></div>
      <div class="a3-side"><nav class="a3-levels" aria-label="${esc(t("a3Levels"))}"></nav><div class="a3-tech"></div></div>
      <div class="a3-tools">
        <div class="a3-search">${icon("search")}<input id="a3-search" placeholder="${esc(t("a3Search"))}" autocomplete="off"><div class="a3-results" hidden></div></div>
        ${toggle("a3-trace", "a3Trace")}${toggle("a3-flows", "a3Flows")}${toggle("a3-labels", "a3Labels")}${toggle("a3-icons", "a3Icons")}${toggle("a3-rotate", "a3Rotate", false)}
        <button class="btn" type="button" id="a3-home" title="0">${icon("crosshair")}${esc(t("a3Overview"))}</button>
        <button class="btn" type="button" id="a3-full" title="${esc(t("a3Fullscreen"))}" aria-label="${esc(t("a3Fullscreen"))}">${icon("maximize")}</button>
      </div>
      <aside class="a3-drawer" hidden></aside>
      <div class="a3-tip" hidden></div>
      <div class="a3-foot"><div class="a3-legend"></div><div class="a3-hint">${esc(t("a3Hint"))}</div></div>
    </div>`;
  const { mount } = await import("/static/architecture.js");
  const dispose = mount($("#view"), { t, esc, api, P, go, state, toast });
  state.cleanup = dispose;
  await dispose.ready;
}

// --- ask -----------------------------------------------------------------------------------------

async function askView() {
  const claude = agentReady();
  $("#view").innerHTML = head(t("askTitle"), claude ? t("askHelpClaude", { agent: agentName() }) : t("askHelp"), agentPicker()) + `
    <div class="grid2">
      <div>
        <div class="panel"><textarea id="question" rows="3" placeholder="${esc(claude ? t("askPhClaude") : t("askPh"))}"></textarea>
          <div class="row end" style="margin-top:8px">${claude ? `<span class="small muted grow">${icon("sparkles")} ${esc(t("askByClaude", { agent: agentName() }))}</span>
            <button class="btn sm" id="ask-new">${icon("plus")}${esc(t("agentNew"))}</button>` : ""}
            <button class="btn primary" id="ask">${icon("send")}${esc(t("ask"))}</button></div></div>
        <div id="answer" class="${claude ? "agent-log-inline" : ""}"></div>
      </div>
      <div>
        <div class="panel"><div class="row"><h3 class="grow">${esc(t("goldenQuestions"))}</h3><button class="btn sm" id="golden">${icon("refresh-cw")}${esc(t("run"))}</button></div><div id="golden-out"></div></div>
        <div class="panel"><h3>${esc(t("knowledgeGaps"))}</h3><div id="gaps"></div></div>
      </div>
    </div>`;
  const ask = async () => {
    const question = $("#question").value.trim();
    if (!question) return;
    if (claude) {  // Claude answers through ONTOGEN's tools, and keeps the conversation of this project
      $("#question").value = "";
      $("#ask").disabled = true;
      const box = $("#answer");
      box.insertAdjacentHTML("beforeend", `<div class="agent-msg-u">${esc(question)}</div>`);
      const key = `${state.project}|${currentAgent().id}`;  // a conversation per project and agent
      const res = await runAgent({ message: question, session_id: agent.sessions[key] }, box).promise;
      agent.sessions[key] = res.session || agent.sessions[key];
      $("#ask").disabled = false;
      loadGaps();
      return;
    }
    try {
      const a = await post(P("/ask"), { question });
      $("#answer").innerHTML = `<div class="panel answer ${esc(a.status)}">
        <div class="row">${badge(a.status)}${a.metric ? `<b>${esc(a.metric)}</b>` : ""}</div>
        <p>${esc(a.message)}</p>
        ${a.ambiguities.map((x) => `<p class="small" style="color:var(--warn)">${icon("triangle-alert")} ${esc(x)}</p>`).join("")}
        ${a.sql ? `<pre>${esc(a.sql)}</pre>` : ""}
        ${a.concepts.length ? `<p class="small">${esc(t("concept"))}: ${esc(a.concepts.join(", "))}</p>` : ""}
        ${a.sources.length ? `<p class="small muted">${esc(t("sources"))}: ${esc(a.sources.join(" · "))}</p>` : ""}
        ${a.status === "gap" ? `<button class="btn sm" id="to-faq">${icon("book-open")}${esc(t("faqFromAsk"))}</button>` : ""}</div>`;
      if ($("#to-faq")) $("#to-faq").onclick = () => go("faq", { faqDraft: { question: { [detectLang(question)]: question }, gap: question } });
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
  if ($("#ask-new")) $("#ask-new").onclick = () => { delete agent.sessions[`${state.project}|${currentAgent().id}`]; $("#answer").innerHTML = ""; };
  bindAgentPicker();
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

// --- charts: lines over 30 days, with a crosshair and a tooltip --------------------------------------

// Series colours follow the entity everywhere: asked s1, needed / retrieved s2, used / cited s3.
function lineChart(el, rows, series) {
  const w = Math.max(280, el.clientWidth || 480), h = 190, pad = { l: 32, r: 12, t: 10, b: 24 };
  const max = Math.max(1, ...rows.flatMap((r) => series.map((s) => r[s.key])));
  const nice = max <= 4 ? max : Math.ceil(max / 4) * 4;
  const x = (i) => pad.l + (i * (w - pad.l - pad.r)) / Math.max(1, rows.length - 1);
  const y = (v) => pad.t + (h - pad.t - pad.b) * (1 - v / nice);
  const fmt = (d) => new Date(`${d}T00:00:00`).toLocaleDateString(state.lang, { month: "short", day: "numeric" });
  const ticks = [0, nice / 2, nice].filter((v, i, a) => a.indexOf(v) === i);
  const labels = [0, Math.floor((rows.length - 1) / 2), rows.length - 1];
  el.innerHTML = `<svg class="chart" width="${w}" height="${h}" role="img" aria-label="${esc(series.map((s) => s.label).join(", "))}">
    ${ticks.map((v) => `<line class="grid" x1="${pad.l}" x2="${w - pad.r}" y1="${y(v)}" y2="${y(v)}"/><text class="axis" x="${pad.l - 6}" y="${y(v) + 4}" text-anchor="end">${v}</text>`).join("")}
    ${labels.map((i) => `<text class="axis" x="${x(i)}" y="${h - 6}" text-anchor="${i === 0 ? "start" : i === rows.length - 1 ? "end" : "middle"}">${esc(fmt(rows[i].day))}</text>`).join("")}
    ${series.map((s) => `<path class="line" style="stroke:var(--${s.color})" d="${rows.map((r, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(r[s.key]).toFixed(1)}`).join("")}"/>`).join("")}
    <line class="cross" y1="${pad.t}" y2="${h - pad.b}" visibility="hidden"/>
    ${series.map((s) => `<circle class="dot" r="4" style="fill:var(--${s.color})" visibility="hidden"/>`).join("")}
    <rect x="${pad.l}" y="0" width="${w - pad.l - pad.r}" height="${h}" fill="transparent"/>
  </svg>
  <div class="legend small">${series.map((s) => `<span><i class="swatch" style="background:var(--${s.color})"></i>${esc(s.label)}</span>`).join("")}</div>
  <div class="tip" hidden></div>
  <details class="small"><summary>${esc(t("showTable"))}</summary><table><tr><th>${esc(t("day"))}</th>${series.map((s) => `<th>${esc(s.label)}</th>`).join("")}</tr>
    ${rows.filter((r) => series.some((s) => r[s.key])).map((r) => `<tr><td>${esc(fmt(r.day))}</td>${series.map((s) => `<td>${r[s.key]}</td>`).join("")}</tr>`).join("") || `<tr><td colspan="${series.length + 1}" class="muted">${esc(t("none"))}</td></tr>`}</table></details>`;
  const svg = el.querySelector("svg"), tip = el.querySelector(".tip"), cross = svg.querySelector(".cross"), dots = svg.querySelectorAll(".dot");
  svg.onmousemove = (ev) => {
    const box = svg.getBoundingClientRect();
    const i = Math.max(0, Math.min(rows.length - 1, Math.round(((ev.clientX - box.left - pad.l) / (w - pad.l - pad.r)) * (rows.length - 1))));
    cross.setAttribute("x1", x(i)); cross.setAttribute("x2", x(i)); cross.setAttribute("visibility", "visible");
    dots.forEach((d, k) => { d.setAttribute("cx", x(i)); d.setAttribute("cy", y(rows[i][series[k].key])); d.setAttribute("visibility", "visible"); });
    tip.hidden = false;
    tip.innerHTML = `<b>${esc(fmt(rows[i].day))}</b>${series.map((s) => `<div class="row"><i class="swatch" style="background:var(--${s.color})"></i><span class="grow">${esc(s.label)}</span><b>${rows[i][s.key]}</b></div>`).join("")}`;
    tip.style.left = `${Math.min(x(i) + 12, w - 190)}px`;
    tip.style.top = "8px";
  };
  svg.onmouseleave = () => { tip.hidden = true; cross.setAttribute("visibility", "hidden"); dots.forEach((d) => d.setAttribute("visibility", "hidden")); };
}

const share = (part, whole) => (whole ? Math.round((1000 * part) / whole) / 10 : 0);

// --- home: the company's domains -------------------------------------------------------------------

// Circles packed around the centre, biggest first: each sits at the first free spot on a spiral.
function pack(items) {
  const placed = [];
  for (const it of [...items].sort((a, b) => b.r - a.r)) {
    for (let k = 0; ; k += 1) {
      const a = k * 0.35, d = k === 0 ? 0 : 6 + 4.2 * a;
      const cx = d * Math.cos(a), cy = d * Math.sin(a) * 0.8;
      if (placed.every((p) => Math.hypot(p.cx - cx, p.cy - cy) >= p.r + it.r + 8)) { placed.push({ ...it, cx, cy }); break; }
    }
  }
  return placed;
}

async function homeView() {
  const data = await api("/api/home");
  const ds = data.domains;
  const top = Math.max(1, ...ds.map((d) => d.questions));
  const bubbles = pack(ds.map((d) => ({ ...d, r: 46 + 50 * Math.sqrt(d.questions / top) })));
  const minX = Math.min(...bubbles.map((b) => b.cx - b.r), 0) - 10, maxX = Math.max(...bubbles.map((b) => b.cx + b.r), 0) + 10;
  const minY = Math.min(...bubbles.map((b) => b.cy - b.r), 0) - 10, maxY = Math.max(...bubbles.map((b) => b.cy + b.r), 0) + 10;
  const cov = data.coverage;
  $("#view").innerHTML = head(t("homeTitle"), t("homeHelp"), `<button class="btn primary" id="home-new">${icon("plus")}${esc(t("newProject"))}</button>`) + `
    <div class="hubgrid">
      <div class="panel bubbles">
        ${ds.length ? `<svg viewBox="${minX} ${minY} ${maxX - minX} ${maxY - minY}" role="list" aria-label="${esc(t("domainsN", { n: ds.length }))}">
          ${bubbles.map((b) => {
            // Text sized to the circle, and names shortened to fit inside it.
            const fs = Math.max(10, Math.min(14, b.r / 5.2)), fit = (s, size) => { const n = Math.floor((1.7 * b.r) / (0.58 * size)); return s.length > n ? s.slice(0, n - 1) + "…" : s; };
            return `<g class="bubble ${b.published ? "" : "draft"}" data-p="${esc(b.name)}" role="listitem" tabindex="0"
              aria-label="${esc(`${b.domain}: ${t("perMonth", { n: b.questions })}`)}">
            <circle cx="${b.cx}" cy="${b.cy}" r="${b.r}"/>
            <text x="${b.cx}" y="${b.cy - 2}" class="name" style="font-size:${fs}px">${esc(fit(b.domain, fs))}</text>
            <text x="${b.cx}" y="${b.cy + fs + 2}" class="sub" style="font-size:${fs * 0.8}px">${esc(fit(b.discovered ? t("perMonth", { n: b.questions }) : t("notDiscoveredShort"), fs * 0.8))}</text>
            ${b.published ? "" : `<text x="${b.cx}" y="${b.cy + 2.3 * fs + 4}" class="tag" style="font-size:${fs * 0.72}px">${esc(t("draftDomain"))}</text>`}</g>`;
          }).join("")}
        </svg><div class="tip" id="bubble-tip" hidden></div>` : `<p class="muted">${esc(t("noProjectHelp"))}</p>`}
      </div>
      <div class="panel">
        <h3>${icon("activity")} ${esc(t("coverage"))}</h3>
        <p class="small">${esc(t("coverageLine", { p: share(cov.needed, cov.asked), n: cov.needed, u: share(cov.used, cov.asked), m: cov.used }))}</p>
        <div id="home-chart" class="chartbox"></div>
        <h4>${esc(t("topContributors"))}</h4>
        ${contributorList(data.contributors)}
      </div>
    </div>`;
  if (cov.asked) lineChart($("#home-chart"), cov.series, [
    { key: "asked", label: t("s_asked"), color: "s1" }, { key: "needed", label: t("s_needed"), color: "s2" }, { key: "used", label: t("s_used"), color: "s3" }]);
  else $("#home-chart").innerHTML = `<p class="muted small">${esc(t("noUsage"))}</p>`;
  $("#home-new").onclick = openConnect;
  const tip = $("#bubble-tip");
  const open = (g) => { state.project = g.dataset.p; localStorage.setItem("ks.project", state.project); loadProjects(state.project).then(() => go("domain")); };
  document.querySelectorAll(".bubble").forEach((g) => {
    const d = ds.find((x) => x.name === g.dataset.p);
    g.onclick = () => open(g);
    g.onkeydown = (ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); open(g); } };
    g.onmouseenter = (ev) => {
      if (!tip) return;
      tip.hidden = false;
      const c = d.counts || {};
      tip.innerHTML = `<b>${esc(d.domain)}</b><div class="small muted">${esc(t("perMonth", { n: d.questions }))}</div>
        <div class="row"><i class="swatch" style="background:var(--s2)"></i><span class="grow">${esc(t("s_retrieved"))}</span><b>${d.retrieved}</b></div>
        <div class="row"><i class="swatch" style="background:var(--s3)"></i><span class="grow">${esc(t("s_cited"))}</span><b>${d.cited}</b></div>
        ${c.items ? `<div class="small muted">${pct(c.certified, c.items)}% ${esc(t("st_certified"))} · ${c.concepts} ${esc(t("concepts"))} · ${c.metrics} ${esc(t("metrics"))}</div>` : ""}`;
      const box = g.closest(".bubbles").getBoundingClientRect(), r = g.getBoundingClientRect();
      tip.style.left = `${Math.min(r.right - box.left + 8, box.width - 230)}px`;
      tip.style.top = `${Math.max(8, r.top - box.top)}px`;
    };
    g.onmouseleave = () => { if (tip) tip.hidden = true; };
  });
}

function contributorList(rows) {
  return rows.length ? `<ul class="list small">${rows.map(([name, n]) => `<li class="row"><span class="avatar">${esc(name.slice(0, 1).toUpperCase())}</span>
    <div><b>${esc(name)}</b><div class="muted">${esc(t("ownsContent", { n }))}</div></div></li>`).join("")}</ul>` : `<p class="muted small">${esc(t("noUsage"))}</p>`;
}

// --- domain: the hub of one domain -----------------------------------------------------------------

const SPOKES = [["concepts", "folder-tree"], ["metrics", "sigma"], ["metric_views", "table"], ["snippets", "book-open"],
  ["agents", "message-circle"], ["certified", "badge-check"], ["assets", "database"]];

async function domainView() {
  const hub = await api(P("/hub"));
  state.hub = hub;
  const H = 70 + (SPOKES.length - 1) * 46, cy = H / 2;  // spokes from y=35 to H-35, centred on the domain
  $("#view").innerHTML = `<div class="hubgrid">
      <div class="panel hub">
        <div class="small muted crumbs"><a href="#home" data-home>${esc(t("nav_home"))}</a> › <b>${esc(hub.domain)}</b>${state.spoke ? ` › ${esc(t(`spoke_${state.spoke}`))}` : ""}</div>
        <div class="stage">
          <svg viewBox="0 0 560 ${H}" class="hubsvg" aria-hidden="true">
            <circle cx="150" cy="${cy}" r="118" class="core"/>
            <text x="150" y="${cy - 4}" class="name">${esc(hub.domain.length > 24 ? hub.domain.slice(0, 23) + "…" : hub.domain)}</text>
            <text x="150" y="${cy + 16}" class="sub">${esc(t("perMonth", { n: hub.coverage.asked }))}</text>
            ${SPOKES.map((_, i) => { const yy = 35 + i * 46; return `<path class="spoke" d="M268,${cy} C318,${cy} 318,${yy} 352,${yy}"/>`; }).join("")}
          </svg>
          <div class="spokes">${SPOKES.map(([k, ic], i) => `<button class="spokebtn ${state.spoke === k ? "sel" : ""}" data-spoke="${k}"
            aria-pressed="${state.spoke === k}" style="top:${((35 + i * 46) / H) * 100}%">${icon(ic)}<b>${hub.spokes[k]}</b> ${esc(t(`spoke_${k}`))}</button>`).join("")}</div>
        </div>
      </div>
      <div class="panel" id="hub-side"></div>
    </div>`;
  $("#view").onclick = (ev) => {
    if (ev.target.closest("[data-home]")) { ev.preventDefault(); go("home"); return; }
    const b = ev.target.closest("[data-spoke]");
    if (b) { state.spoke = state.spoke === b.dataset.spoke ? null : b.dataset.spoke; domainView(); }
  };
  if (state.spoke) return spokeList(state.spoke);
  domainSide();
}

function domainSide() {
  const hub = state.hub, cov = hub.coverage;
  $("#hub-side").innerHTML = `
    <div class="row"><h2 class="grow" style="margin:0">${esc(hub.domain)}</h2><button class="btn sm" id="d-edit">${icon("pencil")}${esc(t("edit"))}</button></div>
    <div id="d-desc">${hub.description ? `<p>${esc(hub.description)}</p>` : `<div class="empty small"><b>${esc(t("noDescription"))}</b><p class="muted">${esc(t("descriptionHelp"))}</p>
      <button class="btn sm" id="d-add">${esc(t("addDescription"))}</button></div>`}</div>
    <p class="small">${esc(t("retrievedCited", { r: cov.needed, pct: share(cov.used, cov.needed), c: cov.used }))}</p>
    <div id="d-chart" class="chartbox"></div>
    <div class="tabs" role="tablist"><button role="tab" aria-selected="true" data-tab="detail">${esc(t("detail"))}</button>
      <button role="tab" aria-selected="false" data-tab="queue">${esc(t("reviewQueue"))} <span class="cnt">${hub.queue.length}</span></button></div>
    <div id="d-tab"></div>`;
  if (cov.asked) lineChart($("#d-chart"), cov.series, [{ key: "needed", label: t("s_retrieved"), color: "s2" }, { key: "used", label: t("s_cited"), color: "s3" }]);
  else $("#d-chart").innerHTML = `<p class="muted small">${esc(t("noUsage"))}</p>`;
  const tab = (name) => {
    document.querySelectorAll(".tabs [role=tab]").forEach((b) => b.setAttribute("aria-selected", b.dataset.tab === name));
    $("#d-tab").innerHTML = name === "detail"
      ? `<h4>${esc(t("topContributors"))}</h4>${contributorList(hub.contributors.owners)}
         <h4>${esc(t("mostCited"))}</h4><ul class="list small">${hub.contributors.items.map(([item, k]) => `<li class="row between clickable" data-item="${esc(item)}"><span>${esc(item)}</span><b>${k}</b></li>`).join("") || `<li class="muted">${esc(t("none"))}</li>`}</ul>`
      : `<ul class="list small">${hub.queue.map((i) => `<li class="row between clickable" data-item="${esc(i.kind)}:${esc(i.id)}"><span>${badge(i.status)} ${esc(i.id)}</span><span class="muted">${esc(i.kind)}</span></li>`).join("") || `<li class="muted">${esc(t("none"))}</li>`}</ul>
         <button class="btn sm" id="d-review">${icon("list-checks")}${esc(t("openReview"))}</button>`;
    if ($("#d-review")) $("#d-review").onclick = () => go("review");
  };
  tab("detail");
  $("#hub-side").onclick = async (ev) => {
    const tb = ev.target.closest("[data-tab]");
    if (tb) return tab(tb.dataset.tab);
    const it = ev.target.closest("[data-item]");
    if (it) return openItem(it.dataset.item);
    if (ev.target.closest("#d-edit,#d-add")) {
      $("#d-desc").innerHTML = `<form class="form" id="d-form"><textarea name="d" rows="4">${esc(hub.description || "")}</textarea>
        <div class="row end"><button class="btn" type="button" id="d-cancel">${esc(t("cancel"))}</button><button class="btn primary">${icon("save")}${esc(t("save"))}</button></div></form>`;
      $("#d-cancel").onclick = domainSide;
      $("#d-form").onsubmit = async (e) => {
        e.preventDefault();
        try {
          const r = await patch(P("/description"), { description: new FormData(e.target).get("d"), by: reviewer() });
          hub.description = r.description; toast(t("saved")); domainSide();
        } catch (err) { toast(err.message, true); }
      };
    }
  };
}

function openItem(item) {
  const [kind, id] = [item.slice(0, item.indexOf(":")), item.slice(item.indexOf(":") + 1)];
  if (kind === "concept") go("ontology", { selected: id, metric: null });
  else if (kind === "metric") go("ontology", { metric: id });
  else go("review");
}

async function spokeList(spoke) {
  const rows = await api(P(`/hub/${spoke}`));
  const side = $("#hub-side");
  const draw = (q) => {
    const shown = rows.filter((r) => !q || JSON.stringify(r).toLowerCase().includes(q));
    side.querySelector("#sp-list").innerHTML = shown.slice(0, 300).map((r) => {
      const title = r.label ? L(r.label, r.id) : r.kind === "snippet" ? r.about : r.id;
      const target = r.kind === "concept" || r.kind === "metric" ? `${r.kind}:${r.id}` : r.kind === "snippet" ? r.about
        : r.kind === "metric_view" ? `concept:${r.base}` : "";
      return `<li class="${target || r.kind === "table" ? "clickable" : ""}" ${target ? `data-item="${esc(target)}"` : ""} ${r.kind === "table" ? `data-lineage="${esc(r.id)}"` : ""}>
        <div class="row">${r.kind === "snippet" ? icon("book-open") : r.kind === "agent" ? icon("message-circle") : ""}<b>${esc(title)}</b>
          ${r.status ? badge(r.status) : ""}${r.kind && !["concept", "metric", "snippet", "agent", "metric_view"].includes(r.kind) ? tag(t(`kind_${r.kind}`)) : ""}</div>
        ${r.kind === "agent" ? `<div class="muted">${esc(t("questionsN", { n: r.questions }))} · ${esc(t("citedN", { n: r.cited }))} · ${esc((r.last || "").replace("T", " ").slice(0, 16))}</div>` : ""}
        ${r.description ? `<div class="muted ${r.kind === "snippet" ? "" : "clamp"}">${esc(r.description)}</div>` : ""}
        ${r.source ? `<code class="small">${esc(r.source)}</code>` : ""}
        ${r.metrics ? `<div class="chips">${r.metrics.map((m) => `<span class="chip">${esc(m)}</span>`).join("")}</div>` : ""}</li>`;
    }).join("") || `<li class="muted">${esc(t("none"))}</li>`;
  };
  side.innerHTML = `<button class="btn sm ghost" id="sp-back">← ${esc(t("backToDomain"))}</button>
    <div class="row" style="margin-top:6px"><h3 class="grow" style="margin:0">${esc(t(`spoke_${spoke}`))}</h3><span class="muted small">${rows.length}</span></div>
    <input id="sp-q" placeholder="${esc(t("search"))}" style="width:100%;margin:8px 0">
    <ul class="list small scroll" id="sp-list"></ul>`;
  draw("");
  $("#sp-q").oninput = (e) => draw(e.target.value.toLowerCase());
  $("#sp-back").onclick = () => { state.spoke = null; domainView(); };
  side.onclick = (ev) => {
    const it = ev.target.closest("[data-item]");
    if (it) return openItem(it.dataset.item);
    const ln = ev.target.closest("[data-lineage]");
    if (ln) go("lineage", { lineageAsset: ln.dataset.lineage });
  };
}

// --- knowledge sources (admin) ---------------------------------------------------------------------

async function sourcesView() {
  const s = await api(P("/sources"));
  const files = Object.entries(s.files || {}).sort((a, b) => b[1] - a[1]);
  const total = s.kinds.reduce((a, k) => a + k.assets, 0);
  $("#view").innerHTML = head(t("nav_sources"), t("sourcesHelp"), `<button class="btn primary" id="src-refresh">${icon("refresh-cw")}${esc(t("refresh"))}</button>`) + `
    <div class="cards">
      ${card("database", total, t("assets"))}
      ${card("file-code", files.reduce((a, [, n]) => a + n, 0), t("files"))}
      ${card("book-open", (s.kinds.find((k) => k.kind === "document") || {}).assets || 0, t("snippets"))}
      ${card("history", (s.discovered_at || "").replace("T", " ").slice(0, 16) || "—", t("lastDiscovery"))}
    </div>
    <div class="grid2">
      <div class="panel"><h3>${icon("database")} ${esc(t("assetKinds"))}</h3>
        <p class="small muted">${esc(t("connectedTo", { source: s.source || "—" }))}</p>
        <table><tr><th>${esc(t("type"))}</th><th>${esc(t("assets"))}</th><th>${esc(t("files"))}</th></tr>
        ${s.kinds.map((k) => `<tr><td>${esc(t(`kind_${k.kind}`))}</td><td><b>${k.assets}</b></td><td class="muted">${k.files}</td></tr>`).join("")}</table></div>
      <div>
        <div class="panel"><h3>${icon("file-spreadsheet")} ${esc(t("filesFound"))}</h3>
          <div class="chips">${files.map(([k, n]) => `<span class="chip">${esc(k)} <b>${n}</b></span>`).join("") || `<span class="muted small">${esc(t("none"))}</span>`}</div></div>
        <div class="panel"><h3>${icon("book-open")} ${esc(t("documents"))}</h3>
          <ul class="list small">${s.documents.map((d) => `<li><code>${esc(d)}</code></li>`).join("") || `<li class="muted">${esc(t("noDocuments"))}</li>`}</ul></div>
      </div>
    </div>
    ${layoutPanels(s)}
    <div class="panel"><h3>${icon("history")} ${esc(t("discoveryLog"))}</h3><pre class="small">${esc(s.log.join("\n"))}</pre></div>`;
  if ($("#copy-agent")) $("#copy-agent").onclick = () => navigator.clipboard?.writeText($("#agent-cmd").textContent).then(() => toast(t("copied")));
  $("#src-refresh").onclick = async (ev) => {
    if (agentReady()) { go("discover", { autoDiscover: true }); return; }
    ev.target.closest("button").disabled = true;
    toast(t("refreshing"));
    try { await post(P("/rediscover"), {}); toast(t("saved")); await loadProjects(state.project); render(); }
    catch (e) { toast(e.message, true); ev.target.closest("button").disabled = false; }
  };
}

// The project's own file layouts: the ones not recognised yet (to map with Copilot), and those mapped.
function layoutPanels(s) {
  const mapped = Object.entries(s.layouts || {});
  const waiting = s.unrecognised || [];
  if (!mapped.length && !waiting.length) return "";
  return `<div class="grid2">
    <div class="panel"><h3>${icon("sparkles")} ${esc(t("layoutsWaiting"))} <span class="cnt">${waiting.length}</span></h3>
      ${waiting.length ? `<p class="small">${esc(t("layoutsWaitingHelp"))}</p>
        <div class="agentcmd"><code id="agent-cmd">/keystone-map-layouts ${esc(s.folder || "")}</code>
          <button class="btn sm" id="copy-agent">${icon("check")}${esc(t("copy"))}</button></div>
        <ul class="list small">${waiting.map((u) => `<li><b>${esc(u.files.join(", "))}</b>
          <div class="muted">${u.headers.map((h) => `<code>${esc(h)}</code>`).join(" ")}</div></li>`).join("")}</ul>`
        : `<p class="small muted">${esc(t("layoutsAllMapped"))}</p>`}</div>
    <div class="panel"><h3>${icon("list-checks")} ${esc(t("layoutsMapped"))} <span class="cnt">${mapped.length}</span></h3>
      <p class="small muted">${esc(t("layoutsMappedHelp"))}</p>
      <table><tr><th>${esc(t("files"))}</th><th>${esc(t("type"))}</th><th>${esc(t("layoutFields"))}</th></tr>
      ${mapped.map(([, l]) => `<tr><td class="small">${esc((l.files || []).join(", "))}${l.note ? `<div class="muted">${esc(l.note)}</div>` : ""}</td>
        <td>${tag(t(`lk_${l.kind}`))}</td><td class="small">${Object.entries(l.fields || {}).map(([k, v]) => `<code>${esc(v)}</code> → ${esc(k)}`).join("<br>") || "—"}</td></tr>`).join("")}</table></div>
  </div>`;
}

// --- how to use (EN / FR) --------------------------------------------------------------------------

// Just enough Markdown for the guide: headings, lists, code blocks, tables, bold, inline code, links.
function markdown(md) {
  const inline = (s) => esc(s).replace(/`([^`]+)`/g, "<code>$1</code>").replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>")
    .replace(/\[([^\]]+)\]\((https?:[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>')
    .replace(/(^|[\s(])(https?:\/\/[^\s<)]+)/g, '$1<a href="$2" target="_blank" rel="noopener">$2</a>');  // bare URLs too
  const out = [];
  let list = null, code = null, table = null;
  const close = () => { if (list) { out.push(`</${list}>`); list = null; } if (table) { out.push("</table>"); table = null; } };
  for (const line of md.split(/\r?\n/)) {
    if (line.startsWith("```")) { if (code) { out.push(`<pre>${esc(code.join("\n"))}</pre>`); code = null; } else { close(); code = []; } continue; }
    if (code) { code.push(line); continue; }
    const h = line.match(/^(#{1,4})\s+(.*)$/);
    const li = line.match(/^\s*(?:([-*])|(\d+)\.)\s+(.*)$/);
    if (h) { close(); const n = Math.min(4, h[1].length + 1); out.push(`<h${n} id="${esc(h[2].toLowerCase().replace(/[^a-z0-9à-ÿ]+/g, "-"))}">${inline(h[2])}</h${n}>`); }
    else if (line.startsWith("|")) {
      const cells = line.split("|").slice(1, -1).map((c) => c.trim());
      if (cells.every((c) => /^:?-+:?$/.test(c))) continue;
      if (!table) { close(); out.push("<table>"); table = "th"; } else table = "td";
      out.push(`<tr>${cells.map((c) => `<${table}>${inline(c)}</${table}>`).join("")}</tr>`);
    } else if (li) {
      const tagName = li[1] ? "ul" : "ol";
      if (list !== tagName) { close(); out.push(`<${tagName}>`); list = tagName; }
      out.push(`<li>${inline(li[3])}</li>`);
    } else if (!line.trim()) close();
    else if (line.startsWith(">")) { close(); out.push(`<blockquote>${inline(line.replace(/^>\s?/, ""))}</blockquote>`); }
    else { close(); out.push(`<p>${inline(line)}</p>`); }
  }
  close();
  return out.join("\n");
}

async function guideView() {
  const g = await api(`/api/guide?lang=${state.lang}`);
  $("#view").innerHTML = `<article class="panel guide">${markdown(g.markdown)}</article>`;
}

// --- FAQ: questions people ask about the data, answered by people who know -------------------------

async function faqView() {
  const data = await api(P("/faq"));
  state.faqData = data;
  const items = data.items;
  $("#view").innerHTML = head(t("nav_faq"), t("faqHelp"), `<button class="btn primary" id="faq-add">${icon("plus")}${esc(t("faqAdd"))}</button>`) + `
    <div class="grid2 faqgrid">
      <div>
        <div id="faq-form"></div>
        <div class="panel">
          <div class="row"><input id="faq-q" class="grow" placeholder="${esc(t("search"))}">
            <select id="faq-about"><option value="">${esc(t("faqAllItems"))}</option>${items.map((i) => `<option>${esc(i)}</option>`).join("")}</select>
            <select id="faq-status"><option value="">${esc(t("allStatuses"))}</option><option value="certified">${esc(st("certified"))}</option><option value="draft">${esc(st("draft"))}</option></select></div>
          <div id="faq-list"></div>
        </div>
      </div>
      <div class="panel"><h3>${icon("circle-help")} ${esc(t("faqWaiting"))}</h3><p class="small muted">${esc(t("faqWaitingHelp"))}</p>
        <ul class="list small">${data.gaps.map((g) => `<li class="row"><span class="grow">${esc(g.question)}${g.count > 1 ? ` <span class="muted">×${g.count}</span>` : ""}</span>
          <button class="btn sm" data-answer="${esc(g.question)}">${icon("pencil")}${esc(t("faqAnswer"))}</button></li>`).join("") || `<li class="muted">${esc(t("none"))}</li>`}</ul></div>
    </div>
    <datalist id="faq-items">${items.map((i) => `<option value="${esc(i)}">`).join("")}</datalist>`;
  const draw = () => {
    const q = $("#faq-q").value.toLowerCase(), about = $("#faq-about").value, status = $("#faq-status").value;
    const rows = data.entries.filter((f) => (!about || (f.about || []).includes(about)) && (!status || f.status === status)
      && (!q || JSON.stringify([f.question, f.answer]).toLowerCase().includes(q)));
    $("#faq-list").innerHTML = rows.map((f) => {
      const other = otherLang();
      const ask = f.question[state.lang], ans = f.answer[state.lang];
      return `<details class="faq" ${rows.length <= 6 ? "open" : ""}><summary><b>${esc(ask || f.question[other])}</b>${!ask ? `<span class="lang">${other.toUpperCase()}</span>` : ""}${badge(f.status)}</summary>
        <div class="faqbody">${ans ? `<p>${esc(ans)}</p>` : `<p class="small muted">${esc(t("missingTranslation", { lang: langName(state.lang) }))}</p>`}
          ${f.answer[other] ? `<div class="deflang other"><span class="lang">${other.toUpperCase()}</span><div>${f.question[other] ? `<b>${esc(f.question[other])}</b><br>` : ""}${esc(f.answer[other])}</div></div>` : ""}
          <div class="row small" style="margin-top:8px">${(f.about || []).map((a) => `<button class="chip" data-item="${esc(a)}">${esc(a)}</button>`).join("")}
            <span class="grow muted">${esc(f.author || "")}</span>
            <button class="btn sm" data-edit="${esc(f.id)}">${icon("pencil")}${esc(t("edit"))}</button>
            ${f.status !== "certified" ? `<button class="btn sm ok" data-certify="${esc(f.id)}">${icon("badge-check")}${esc(t("certify"))}</button>` : ""}
            <button class="btn sm bad" data-delete="${esc(f.id)}" aria-label="${esc(t("del"))}">${icon("trash-2")}</button></div></div></details>`;
    }).join("") || `<p class="muted small">${esc(data.entries.length ? t("none") : t("faqEmpty"))}</p>`;
  };
  ["#faq-q", "#faq-about", "#faq-status"].forEach((s) => { $(s).oninput = draw; });
  draw();
  $("#faq-add").onclick = () => faqForm({});
  if (state.faqDraft) { faqForm(state.faqDraft); state.faqDraft = null; }
  $("#view").onclick = async (ev) => {
    const el = ev.target.closest("[data-answer],[data-edit],[data-certify],[data-delete],[data-item]");
    if (!el) return;
    const entry = (id) => data.entries.find((f) => f.id === id);
    if (el.dataset.answer) return faqForm({ question: { [detectLang(el.dataset.answer)]: el.dataset.answer }, gap: el.dataset.answer });
    if (el.dataset.edit) return faqForm(entry(el.dataset.edit));
    if (el.dataset.item) return openItem(el.dataset.item);
    try {
      if (el.dataset.certify) {
        const f = entry(el.dataset.certify);
        await post(P("/faq"), { id: f.id, question: f.question, answer: f.answer, about: f.about || [], certify: true, by: reviewer() });
        toast(t("done", { action: t("certify"), item: f.id }));
      } else if (el.dataset.delete) {
        if (!confirm(t("deleteConfirm", { item: el.dataset.delete }))) return;
        await api(P(`/item?section=faq&id=${encodeURIComponent(el.dataset.delete)}&by=${encodeURIComponent(reviewer())}`), { method: "DELETE" });
        toast(t("deletedN", { n: 1 }));
      }
      faqView();
    } catch (e) { toast(e.message, true); }
  };
}

// A guess good enough to put a question in the right field: French has accents and its own small words.
const detectLang = (text) => (/[éèêàùçôî]|\b(combien|quel|quelle|quels|est-ce|pourquoi|comment|les|des|du)\b/i.test(text) ? "fr" : "en");

function faqForm(f) {
  const q = f.question || {}, a = f.answer || {};
  $("#faq-form").innerHTML = `<div class="panel"><h3>${icon(f.id ? "pencil" : "plus")} ${esc(f.id ? t("edit") : t("faqAdd"))}</h3>
    <form class="form" id="faq-edit">
      <div class="two"><label>${esc(t("faqQuestionIn", { lang: "EN" }))}<input name="q_en" value="${esc(q.en || "")}"></label>
        <label>${esc(t("faqQuestionIn", { lang: "FR" }))}<input name="q_fr" value="${esc(q.fr || "")}"></label></div>
      <label>${esc(t("faqAnswerIn", { lang: "EN" }))}<textarea name="a_en" rows="3">${esc(a.en || "")}</textarea></label>
      <label>${esc(t("faqAnswerIn", { lang: "FR" }))}<textarea name="a_fr" rows="3">${esc(a.fr || "")}</textarea></label>
      <label>${esc(t("faqAbout"))} <span class="muted">(${esc(t("synonymsHelp"))})</span><input name="about" list="faq-items" value="${esc((f.about || []).join(", "))}" placeholder="concept:Loan, metric:delinquency_30_plus"></label>
      <p class="error small" id="faq-error" role="alert"></p>
      <div class="row end"><button class="btn" type="button" id="faq-cancel">${esc(t("cancel"))}</button>
        <button class="btn" type="submit" value="draft">${icon("save")}${esc(t("saveDraft"))}</button>
        <button class="btn primary" type="submit" value="certify">${icon("badge-check")}${esc(t("faqSaveCertify"))}</button></div>
    </form></div>`;
  $("#faq-form").scrollIntoView({ behavior: "smooth", block: "start" });
  $("#faq-cancel").onclick = () => { $("#faq-form").innerHTML = ""; };
  $("#faq-edit").onsubmit = async (ev) => {
    ev.preventDefault();
    const d = new FormData(ev.target);
    try {
      await post(P("/faq"), { id: f.id || null, gap: f.gap || null, certify: ev.submitter?.value === "certify", by: reviewer(),
        question: { en: d.get("q_en"), fr: d.get("q_fr") }, answer: { en: d.get("a_en"), fr: d.get("a_fr") },
        about: String(d.get("about")).split(",").map((s) => s.trim()).filter(Boolean) });
      toast(t("saved"));
      faqView();
    } catch (e) { $("#faq-error").textContent = e.message; }
  };
}

const NO_PROJECT = new Set(["home", "guide"]);
const VIEWS = { faq: faqView, home: homeView, domain: domainView, sources: sourcesView, guide: guideView, needs, plugin, discover: discoverView, infer, overview: infer, ontology, editor: editorView, review: reviewView, health, insights, governance: governanceView, lineage: lineageView, architecture: architectureView,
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

// --- Claude: the discovery and question agent (Claude Code on the server, with ONTOGEN's tools only) ---

const agent = { status: null, sessions: {}, live: null, models: {} };
// Tools that change projects: the app reloads its project list and the page when they ran.
const AGENT_CHANGES = new Set(["add_git_project", "add_folder_project", "run_discovery", "map_layout"]);

async function initAgent() {
  try { agent.status = await api("/api/agent"); } catch (_) { agent.status = null; }
}
// The agent each person prefers (Claude, GitHub Copilot, ChatGPT, Gemini) and its model, kept in this browser.
const agentList = () => (agent.status && agent.status.agents) || [];
const pref = (key, fallback = "") => { try { return localStorage.getItem(key) ?? fallback; } catch (_) { return fallback; } };
const setPref = (key, value) => { try { localStorage.setItem(key, value); } catch (_) { /* private mode */ } };
function currentAgent() {
  const list = agentList();
  return list.find((a) => a.id === pref("ks.agent")) || list.find((a) => a.available) || list[0] || { id: "claude", label: "Claude" };
}
const currentModel = () => pref(`ks.agentModel.${currentAgent().id}`, "");
const agentName = () => currentAgent().label || "Claude";
const agentReady = () => !!(agent.status && agent.status.enabled && currentAgent().available);

/** The agent and model choosers, for the pages where an agent works (Discover, Ask). */
function agentPicker() {
  const list = agentList();
  if (!agent.status?.enabled || !list.length) return "";
  const a = currentAgent();
  return `<div class="agent-pick" title="${esc(t("agentPickHelp"))}">
    <label class="small muted" for="agent-sel">${esc(t("agentLabel"))}</label>
    <select id="agent-sel">${list.map((x) => `<option value="${esc(x.id)}" ${x.id === a.id ? "selected" : ""}>${esc(x.label)}${x.available ? "" : ` (${esc(t("agentMissing"))})`}</option>`).join("")}</select>
    <select id="agent-model" aria-label="${esc(t("agentModel"))}">${modelOptions(a.id)}</select>
    <input id="agent-model-other" placeholder="${esc(t("agentModelOtherPh"))}" aria-label="${esc(t("agentModel"))}" hidden>
    <span class="small muted agent-signin" title="${esc(t("agentSignin", { cmd: a.signin || "" }))}">${icon("circle-help")}</span></div>`;
}
/** The Model chooser: the agent's default, the models it offers (asked to the agent), or another one typed. */
function modelOptions(id) {
  const list = agent.models[id]?.models || [];
  const chosen = pref(`ks.agentModel.${id}`, "");
  const known = list.some((m) => m.id === chosen);
  return `<option value="">${esc(t("agentModelDefault"))}</option>
    ${chosen && !known ? `<option value="${esc(chosen)}" selected>${esc(chosen)}</option>` : ""}
    ${list.map((m) => `<option value="${esc(m.id)}" ${m.id === chosen ? "selected" : ""} title="${esc(m.description || "")}">${esc(m.label || m.id)}</option>`).join("")}
    <option value="__other">${esc(t("agentModelOther"))}</option>`;
}
async function loadModels(id) {
  if (agent.models[id]) return;
  try { agent.models[id] = await api(`/api/agent/models?agent_id=${encodeURIComponent(id)}`); } catch (_) { agent.models[id] = { models: [] }; }
  const sel = $("#agent-model");
  if (sel && currentAgent().id === id) sel.innerHTML = modelOptions(id);
}
function bindAgentPicker() {
  if (!$("#agent-sel")) return;
  const id = currentAgent().id;
  $("#agent-sel").onchange = (ev) => { setPref("ks.agent", ev.target.value); render(); };
  $("#agent-model").onchange = (ev) => {
    if (ev.target.value === "__other") { $("#agent-model-other").hidden = false; $("#agent-model-other").focus(); return; }
    $("#agent-model-other").hidden = true;
    setPref(`ks.agentModel.${id}`, ev.target.value);
  };
  $("#agent-model-other").onchange = (ev) => {
    const value = ev.target.value.trim();
    if (!value) return;
    setPref(`ks.agentModel.${id}`, value);
    ev.target.hidden = true;
    $("#agent-model").innerHTML = modelOptions(id);
  };
  loadModels(id);
}
const toolLabel = (name) => (t(`agentT_${name}`) === `agentT_${name}` ? name.replace(/_/g, " ") : t(`agentT_${name}`));
/** What a step is about, in full: the meaningful arguments of each tool, without ids or the open project's name. */
function toolArgs(name, input = {}) {
  if (name === "map_layout") {
    const fields = Object.entries(input.fields || {}).map(([k, v]) => `${k} ← ${v}`).join(", ");
    return [input.kind, input.note, fields].filter(Boolean).join(" · ");
  }
  return Object.entries(input)
    .filter(([k, v]) => typeof v === "string" && v !== state.project && !["folder", "signature", "project"].includes(k))
    .map(([, v]) => v).join(" · ");
}

const limitHint = (text) => (/limit/i.test(text || "") ? `<div class="small">${esc(t("agentLimit"))}</div>` : "");

/** Run Claude and draw what it does into `box`: each step (✓ when done) and its text.
 *  Returns { promise, stop }; the promise resolves with { texts, steps, changed, project, session, error }. */
function runAgent(body, box) {
  const ctrl = new AbortController();
  const steps = new Map();
  const out = { texts: [], steps: [], changed: false, project: null, session: null, error: null };
  const add = (cls, html) => {
    const d = document.createElement("div");
    d.className = cls;
    d.innerHTML = html;
    box.append(d);
    if (box.isConnected) d.scrollIntoView({ block: "nearest" });
    return d;
  };
  const working = add("agent-working small muted", `<span class="spinner-dot"></span>${esc(t("agentWorking", { agent: agentName() }))}`);
  const handle = (e) => {
    if (e.type === "start") {
      out.session = e.session_id;
      if (e.keystone && !["connected", "unknown"].includes(e.keystone)) add("agent-err", esc(t("agentNoKeystone")));
    } else if (e.type === "text") {
      out.texts.push(e.text);
      const d = add("agent-msg-a", markdown(e.text));
      d.querySelectorAll("a[href]").forEach((a) => { if (a.href.startsWith(location.origin)) a.removeAttribute("target"); });
    } else if (e.type === "tool") {
      steps.set(e.id, { name: e.name, el: add("agent-step", `<span class="spinner-dot"></span><b>${esc(toolLabel(e.name))}</b> <span class="muted">${esc(toolArgs(e.name, e.input))}</span>`) });
      out.steps.push(e.name);
    } else if (e.type === "tool_result") {
      const s = steps.get(e.id);
      if (!s) return;
      s.el.classList.add(e.is_error ? "err" : "ok");
      s.el.querySelector(".spinner-dot")?.replaceWith(Object.assign(document.createElement("span"), { className: "agent-tick", textContent: e.is_error ? "✕" : "✓" }));
      s.el.title = e.summary || "";
      if (!e.is_error && AGENT_CHANGES.has(s.name)) {
        out.changed = true;
        try { out.project = JSON.parse(e.summary).project || out.project; } catch (_) { /* summary is not JSON */ }
      }
    } else if (e.type === "done") {
      out.session = e.session_id || out.session;
      if (e.is_error && e.result) { out.error = e.result; add("agent-err", esc(e.result) + limitHint(e.result)); }
      add("agent-meta small muted", esc([t("agentSteps", { n: steps.size }), e.duration_ms ? `${Math.round(e.duration_ms / 1000)} s` : "", t("agentPlan", { agent: agentName() })].filter(Boolean).join(" · ")));
    } else if (e.type === "error") { out.error = e.message; add("agent-err", esc(e.message) + limitHint(e.message)); }
  };
  const promise = (async () => {
    try {
      const res = await fetch("/api/agent/run", { method: "POST", headers: { "Content-Type": "application/json" }, signal: ctrl.signal,
        body: JSON.stringify({ lang: state.lang, project: state.project, agent: currentAgent().id, model: currentModel() || null, ...body }) });
      if (!res.ok) {
        let detail = res.statusText;
        try { detail = (await res.json()).detail || detail; } catch (_) { /* not JSON */ }
        throw new Error(detail);
      }
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        let cut;
        while ((cut = buffer.indexOf("\n\n")) >= 0) {
          const chunk = buffer.slice(0, cut);
          buffer = buffer.slice(cut + 2);
          if (chunk.startsWith("data: ")) handle(JSON.parse(chunk.slice(6)));
        }
      }
    } catch (e) {
      out.error = e.name === "AbortError" ? t("agentStopped") : e.message;
      add("agent-err", esc(out.error));
    } finally {
      working.remove();
    }
    return out;
  })();
  return { promise, stop: () => ctrl.abort() };
}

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
  await initAgent();  // before the first page: Discover and Ask use Claude when it is there
  const hash = location.hash.slice(1);
  applyStaticText();
  await loadProjects();
  const firstOpen = BUILD.map(([v]) => v).find((v) => !state.stage[STAGE_OF[v]]) || "infer";
  const many = (await api("/api/projects")).length > 1;
  go(VIEWS[hash] ? hash : many ? "home" : state.stage.discover ? "domain" : firstOpen);
})();
