// Keystone architecture in 3D: the platform, the data layers, BI, how Keystone builds the ontology,
// the ontology and who uses it, as stacked levels. Orbit, zoom, fly to a level, click a node to trace
// it end to end. The scene refreshes itself when discovery or a review changes the project.
import * as THREE from "three";
import { OrbitControls } from "/static/vendor/three/OrbitControls.js";
import { CSS2DRenderer, CSS2DObject } from "/static/vendor/three/CSS2DRenderer.js";

const LEVEL_GAP = 16;
const POLL_MS = 10000;
const PALETTE = {
  level: { platform: "#14b8a6", data: "#f59e0b", semantic: "#a78bfa", keystone: "#7c93ff", ontology: "#22c55e", consumers: "#f472b6" },
  category: { cicd: "#8b5cf6", compute: "#06b6d4", kubernetes: "#3b82f6", network: "#10b981", security: "#ef4444",
              data: "#f59e0b", observability: "#ec4899", other: "#94a3b8" },
  layer: { sources: "#94a3b8", bronze: "#cd7f32", silver: "#b8c2d4", gold: "#f5c542" },
  semantic: { semantic_model: "#a78bfa", measure: "#c4b5fd", dashboard: "#f472b6" },
  status: { certified: "#22c55e", draft: "#60a5fa", conflict: "#f59e0b", rejected: "#ef4444", deprecated: "#9ca3af" },
  consumer: { app: "#38bdf8", agent: "#f472b6", output: "#fbbf24" },
  access: { principal: "#f43f5e", policy: "#fda4af" },
  link: { validates: "#a1a1aa", deploys: "#8b5cf6", depends_on: "#64748b", secures: "#ef4444", contains: "#475569", uses: "#f59e0b",
          feeds: "#fb923c", binds: "#22c55e", relates: "#60a5fa", measures: "#c084fc", builds: "#7c93ff",
          read_by: "#7c93ff", publishes: "#22c55e", serves: "#38bdf8", answers: "#f472b6", compiles_to: "#fbbf24",
          embedded_in: "#38bdf8" },
};
// Kinds of link that carry something along them (drawn with moving particles).
const FLOWING = new Set(["deploys", "feeds", "uses", "binds", "measures", "builds", "read_by", "publishes", "serves", "answers", "compiles_to"]);
const SHAPE_OF = (n) => n.kind === "principal" ? "cone" : n.kind === "policy" ? "hex" : n.kind === "platform" ? { cicd: "octa", compute: "box", kubernetes: "dodeca", network: "torus", security: "hex",
  data: "cyl", observability: "ico", other: "box" }[n.zone] || "box"
  : { table: "cyl", semantic_model: "box", measure: "octa", dashboard: "panel", engine: "engine", concept: "sphere",
      metric: "octa", app: "box", agent: "ico", output: "cone" }[n.kind] || "box";

function colorOf(n) {
  if (PALETTE.access[n.kind]) return PALETTE.access[n.kind];
  if (n.kind === "platform") return PALETTE.category[n.zone] || PALETTE.category.other;
  if (n.kind === "table") return PALETTE.layer[n.zone] || PALETTE.layer.sources;
  if (PALETTE.semantic[n.kind]) return PALETTE.semantic[n.kind];
  if (n.kind === "engine") return PALETTE.level.keystone;
  if (n.kind === "concept") return PALETTE.status[n.status] || PALETTE.status.draft;
  if (n.kind === "metric") return n.status === "certified" ? "#22c55e" : "#c084fc";
  return PALETTE.consumer[n.kind] || "#94a3b8";
}

function geometries() {
  return {
    box: new THREE.BoxGeometry(1, 1, 1),
    panel: new THREE.BoxGeometry(1.4, 0.9, 0.18),
    cyl: new THREE.CylinderGeometry(0.5, 0.5, 0.9, 20),
    hex: new THREE.CylinderGeometry(0.6, 0.6, 0.7, 6),
    octa: new THREE.OctahedronGeometry(0.6),
    dodeca: new THREE.DodecahedronGeometry(0.6),
    ico: new THREE.IcosahedronGeometry(0.6),
    torus: new THREE.TorusGeometry(0.45, 0.16, 10, 24).rotateX(Math.PI / 2),
    sphere: new THREE.SphereGeometry(0.6, 24, 16),
    cone: new THREE.ConeGeometry(0.55, 1, 20),
    engine: new THREE.CylinderGeometry(1.4, 1.4, 0.8, 6),
  };
}

function roundedRect(w, d, r) {
  const s = new THREE.Shape();
  const x = -w / 2, y = -d / 2;
  s.moveTo(x + r, y); s.lineTo(x + w - r, y); s.quadraticCurveTo(x + w, y, x + w, y + r);
  s.lineTo(x + w, y + d - r); s.quadraticCurveTo(x + w, y + d, x + w - r, y + d);
  s.lineTo(x + r, y + d); s.quadraticCurveTo(x, y + d, x, y + d - r);
  s.lineTo(x, y + r); s.quadraticCurveTo(x, y, x + r, y);
  return s;
}

function dotTexture() {
  const c = document.createElement("canvas");
  c.width = c.height = 64;
  const g = c.getContext("2d");
  const grad = g.createRadialGradient(32, 32, 0, 32, 32, 32);
  grad.addColorStop(0, "rgba(255,255,255,1)");
  grad.addColorStop(0.35, "rgba(255,255,255,.75)");
  grad.addColorStop(1, "rgba(255,255,255,0)");
  g.fillStyle = grad;
  g.fillRect(0, 0, 64, 64);
  return new THREE.CanvasTexture(c);
}

// --- technology icons: cloud service icons and brand logos (static/vendor/tech, see its index.json) ---
let TECH = null;
async function techIndex() {
  if (!TECH) {
    try { TECH = await (await fetch("/static/vendor/tech/index.json")).json(); } catch (_) { TECH = {}; }
  }
  return TECH;
}
const initials = (text) => (text || "?").replace(/[^\p{L}\p{N} ]/gu, " ").split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]).join("").toUpperCase();
const iconTextures = new Map();
/** A square tile with the icon drawn unchanged inside it, or the service's initials when there is no icon. */
function iconTexture(key, service) {
  const id = `${key}|${service}`;
  if (iconTextures.has(id)) return iconTextures.get(id);
  const size = 128, c = document.createElement("canvas");
  c.width = c.height = size;
  const g = c.getContext("2d");
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  const tile = () => {
    g.clearRect(0, 0, size, size);
    g.fillStyle = "rgba(255,255,255,0.96)";
    g.strokeStyle = "rgba(15,23,42,0.18)";
    g.lineWidth = 3;
    g.beginPath();
    g.roundRect(4, 4, size - 8, size - 8, 26);
    g.fill();
    g.stroke();
  };
  tile();
  const entry = TECH && TECH[key];
  if (entry) {
    const img = new Image();
    img.onload = () => {
      const box = 84, ratio = Math.min(box / img.width, box / img.height);  // keep the icon's proportions
      const w = img.width * ratio, h = img.height * ratio;
      tile();
      g.drawImage(img, (size - w) / 2, (size - h) / 2, w, h);
      tex.needsUpdate = true;
    };
    img.src = `/static/vendor/tech/${entry.file}`;
  } else {
    g.fillStyle = "#334155";
    g.font = "700 46px Segoe UI, system-ui, sans-serif";
    g.textAlign = "center";
    g.textBaseline = "middle";
    g.fillText(initials(service), size / 2, size / 2 + 2);
  }
  iconTextures.set(id, tex);
  return tex;
}
function iconHtml(n, cls = "a3-ico") {
  if (!n || !n.icon) return "";
  const entry = TECH && TECH[n.icon];
  const esc2 = (v) => String(v ?? "").replace(/[&<>"']/g, (ch) => `&#${ch.charCodeAt(0)};`);
  return `<span class="${cls}" title="${esc2(n.service)}">${entry ? `<img src="/static/vendor/tech/${esc2(entry.file)}" alt="">` : `<b>${esc2(initials(n.service))}</b>`}</span>`;
}

/** Positions: zones side by side on each level, nodes in a grid filled from the zone's centre out. */
function layout(data) {
  const pos = new Map();
  const plates = [];
  const degree = new Map();
  for (const l of data.links) for (const k of [l.from, l.to]) degree.set(k, (degree.get(k) || 0) + 1);
  data.levels.forEach((lv, i) => {
    const y = 0;  // floors are lifted into place once every footprint is known
    const big = lv.id === "keystone";
    const step = big ? 10 : lv.count > 300 ? 1.8 : lv.count > 60 ? 2.2 : 3;
    const zones = lv.zones.map((z) => {
      const ns = data.nodes.filter((n) => n.level === lv.id && n.zone === z)
        .sort((a, b) => (a.step || 0) - (b.step || 0) || (degree.get(b.id) || 0) - (degree.get(a.id) || 0) || a.label.localeCompare(b.label));
      const cols = big ? ns.length : Math.max(1, Math.ceil(Math.sqrt(ns.length * 1.4)));
      const rows = Math.max(1, Math.ceil(ns.length / cols));
      return { id: z, nodes: ns, cols, rows, w: cols * step + 2.4, d: rows * step + 2.4 };
    });
    // zones wrap into rows, so a level stays close to square however many zones it has
    const gap = 3;
    const area = zones.reduce((a, z) => a + z.w * z.d, 0);
    const target = lv.id === "data" || big ? Infinity : Math.max(...zones.map((z) => z.w), Math.sqrt(area) * 1.5);
    const rows = [[]];
    let used = 0;
    for (const z of zones) {
      if (rows.at(-1).length && used + z.w > target) { rows.push([]); used = 0; }
      rows.at(-1).push(z);
      used += z.w + gap;
    }
    const rowW = rows.map((r) => r.reduce((a, z) => a + z.w, 0) + gap * (r.length - 1));
    const rowD = rows.map((r) => Math.max(...r.map((z) => z.d)));
    const depth = rowD.reduce((a, d) => a + d, 0) + gap * (rows.length - 1);
    const zoneBoxes = [];
    let zc = -depth / 2;
    rows.forEach((row, ri) => {
      let x = -rowW[ri] / 2;
      const cz = zc + rowD[ri] / 2;
      for (const z of row) {
        const cx = x + z.w / 2;
        // cells nearest the centre first, so the most connected nodes sit in the middle
        const cells = [];
        for (let r = 0; r < z.rows; r++) for (let c = 0; c < z.cols; c++) {
          cells.push([(c - (z.cols - 1) / 2) * step, (r - (z.rows - 1) / 2) * step]);
        }
        if (!big) cells.sort((a, b) => Math.hypot(a[0], a[1] * 1.3) - Math.hypot(b[0], b[1] * 1.3));
        z.nodes.forEach((n, k) => pos.set(n.id, new THREE.Vector3(cx + cells[k][0], y + (big ? 1 : 0.75), cz + cells[k][1])));
        zoneBoxes.push({ id: z.id, x: cx, z: cz, w: z.w, d: z.d, count: z.nodes.length });
        x += z.w + gap;
      }
      zc += rowD[ri] + gap;
    });
    plates.push({ id: lv.id, index: i, y, width: Math.max(...rowW) + 4, depth: depth + 4, zones: zoneBoxes, count: lv.count });
  });
  // Every floor of the building has the same footprint, and the floors are spaced to its size.
  const W = Math.max(36, ...plates.map((p) => p.width)), D = Math.max(26, ...plates.map((p) => p.depth));
  const gapY = Math.max(LEVEL_GAP, Math.min(W, D) * 0.32);
  const levelOf = new Map(data.nodes.map((n) => [n.id, n.level]));
  for (const p of plates) { p.width = W; p.depth = D; p.y = p.index * gapY; }
  const yOf = new Map(plates.map((p) => [p.id, p.y]));
  for (const [id, v] of pos) v.y += yOf.get(levelOf.get(id)) || 0;
  for (const p of plates) pos.set(`level:${p.id}`, new THREE.Vector3(0, p.y + 0.3, 0));
  return { pos, plates, degree, gapY };
}

export function mount(root, ctx) {
  const { t, esc, api, P, go, state, toast } = ctx;
  const host = root.querySelector(".a3-stage");
  let disposed = false;
  let data = null, scene, camera, renderer, labels, controls, frame = 0, timer = null;
  let world = null;          // everything built from the data, rebuilt on refresh
  let selected = null, hovered = null, focusLevel = null, traced = null;
  const opts = { flows: true, labels: true, icons: true, rotate: false, hidden: new Set() };
  let techFilter = null;  // the technology picked in the side panel: its nodes stay lit

  // --- renderer, camera, controls --------------------------------------------------------------
  try {
    renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
  } catch (_) {
    host.innerHTML = `<div class="a3-nowebgl">${esc(t("a3NoWebgl"))}</div>`;
    return () => {};
  }
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  host.append(renderer.domElement);
  labels = new CSS2DRenderer();
  labels.domElement.className = "a3-labels";
  host.append(labels.domElement);
  scene = new THREE.Scene();
  camera = new THREE.PerspectiveCamera(38, 1, 0.1, 5000);
  camera.position.set(260, 220, 320);  // the first overview flies in from here
  controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;
  controls.dampingFactor = 0.08;
  controls.screenSpacePanning = true;
  controls.maxPolarAngle = Math.PI * 0.495;
  controls.autoRotateSpeed = 0.6;
  scene.add(new THREE.HemisphereLight(0xdfe6ff, 0x1a1f33, 1.1));
  const sun = new THREE.DirectionalLight(0xffffff, 1.6);
  sun.position.set(40, 120, 60);
  scene.add(sun);
  const rim = new THREE.DirectionalLight(0x7c93ff, 0.7);
  rim.position.set(-80, 30, -60);
  scene.add(rim);
  const dot = dotTexture();

  const dark = () => matchMedia("(prefers-color-scheme: dark)").matches;
  const resize = () => {
    const { clientWidth: w, clientHeight: h } = host;
    if (!w || !h) return;
    renderer.setSize(w, h);
    labels.setSize(w, h);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
  };
  const ro = new ResizeObserver(resize);
  ro.observe(host);

  // --- building the scene from the data ----------------------------------------------------------
  function clearWorld() {
    if (!world) return;
    world.group.traverse((o) => {
      if (o.isCSS2DObject) o.element.remove();
      if (o.geometry && !world.sharedGeo.has(o.geometry)) o.geometry.dispose();
      if (o.material) (Array.isArray(o.material) ? o.material : [o.material]).forEach((m) => m.dispose());
    });
    scene.remove(world.group);
    world = null;
  }

  function label(text, cls, pos, parent) {
    const el = document.createElement("div");
    el.className = cls;
    el.innerHTML = text;
    const o = new CSS2DObject(el);
    o.position.copy(pos);
    parent.add(o);
    return o;
  }

  function build() {
    clearWorld();
    const group = new THREE.Group();
    const { pos, plates, degree, gapY } = layout(data);
    const geo = geometries();
    const sharedGeo = new Set(Object.values(geo));
    const isDark = dark();
    world = { group, pos, plates, degree, gapY, sharedGeo, meshes: [], index: new Map(), nodeLabels: new Map(),
              plateObjs: new Map(), linkSegs: [], adj: new Map() };

    // levels: glass plates with a glowing edge, zone tiles, titles
    for (const p of plates) {
      const color = new THREE.Color(PALETTE.level[p.id]);
      const lg = new THREE.Group();
      const shape = roundedRect(p.width, p.depth, 2.2);
      const plate = new THREE.Mesh(new THREE.ExtrudeGeometry(shape, { depth: 0.35, bevelEnabled: false }).rotateX(-Math.PI / 2),
        new THREE.MeshPhysicalMaterial({ color: isDark ? 0x182039 : 0xf4f6fb, transparent: true, opacity: isDark ? 0.55 : 0.62,
          roughness: 0.6, metalness: 0.02, clearcoat: 0.25, side: THREE.DoubleSide, depthWrite: false }));
      plate.position.y = p.y - 0.35;
      plate.renderOrder = -1;
      lg.add(plate);
      const edge = new THREE.LineLoop(new THREE.BufferGeometry().setFromPoints(shape.getPoints(48).map((v) => new THREE.Vector3(v.x, p.y + 0.02, -v.y))),
        new THREE.LineBasicMaterial({ color, transparent: true, opacity: 0.95 }));
      lg.add(edge);
      for (const z of p.zones) {
        const zs = roundedRect(z.w, z.d, 1.2);
        const tile = new THREE.Mesh(new THREE.ShapeGeometry(zs).rotateX(-Math.PI / 2),
          new THREE.MeshBasicMaterial({ color: zoneColor(p.id, z.id), transparent: true, opacity: isDark ? 0.10 : 0.13, depthWrite: false }));
        tile.position.set(z.x, p.y + 0.04, z.z);
        lg.add(tile);
        const zedge = new THREE.LineLoop(new THREE.BufferGeometry().setFromPoints(zs.getPoints(32).map((v) => new THREE.Vector3(z.x + v.x, p.y + 0.05, z.z - v.y))),
          new THREE.LineBasicMaterial({ color: zoneColor(p.id, z.id), transparent: true, opacity: 0.35 }));
        lg.add(zedge);
        label(`${esc(zoneName(p.id, z.id))} <b>${z.count}</b>`, "a3-zone", new THREE.Vector3(z.x, p.y + 0.1, z.z + z.d / 2 + 0.6), lg);
      }
      // the title hangs off the floor's left edge (a zero-size anchor; the pill extends to its left)
      const title = label(`<div class="a3-pill"><span class="a3-no">${String(p.index + 1).padStart(2, "0")}</span>${esc(t(`a3L_${p.id}`))}<b>${p.count}</b></div>`,
        "a3-level", new THREE.Vector3(-p.width / 2 - 0.5, p.y, 0), lg);
      title.element.style.setProperty("--c", PALETTE.level[p.id]);
      title.element.firstChild.onclick = () => flyToLevel(p.id);
      group.add(lg);
      world.plateObjs.set(p.id, lg);
    }

    // nodes: one instanced mesh per shape
    const byShape = new Map();
    for (const n of data.nodes) {
      if (!pos.has(n.id)) continue;
      const s = SHAPE_OF(n);
      if (!byShape.has(s)) byShape.set(s, []);
      byShape.get(s).push(n);
    }
    const m4 = new THREE.Matrix4(), q = new THREE.Quaternion(), sc = new THREE.Vector3();
    for (const [s, ns] of byShape) {
      const mat = new THREE.MeshStandardMaterial({ roughness: 0.35, metalness: 0.15, emissive: 0x000000 });
      if (s === "engine") { mat.emissive = new THREE.Color(PALETTE.level.keystone); mat.emissiveIntensity = 0.35; }
      const mesh = new THREE.InstancedMesh(geo[s], mat, ns.length);
      mesh.userData.nodes = ns;
      ns.forEach((n, i) => {
        const size = nodeSize(n, degree.get(n.id) || 0);
        sc.setScalar(size);
        m4.compose(pos.get(n.id), q, sc);
        mesh.setMatrixAt(i, m4);
        mesh.setColorAt(i, new THREE.Color(colorOf(n)));
        world.index.set(n.id, { mesh, i, n, size });
      });
      mesh.instanceMatrix.needsUpdate = true;
      mesh.instanceColor.needsUpdate = true;
      group.add(mesh);
      world.meshes.push(mesh);
    }

    // node labels: built for all, shown by focus, selection and size
    for (const n of data.nodes) {
      const p = pos.get(n.id);
      if (!p) continue;
      const lift = 1.1 * nodeSize(n, degree.get(n.id) || 0) + 0.2 + (n.icon ? iconScale(n) * 1.05 : 0);
      const o = label(esc(nameOf(n)), `a3-node k-${n.kind}`, p.clone().add(new THREE.Vector3(0, lift, 0)), group);
      o.visible = false;
      world.nodeLabels.set(n.id, o);
    }

    // technology icons above the nodes, always facing the camera
    world.sprites = new Map();
    const icons = new THREE.Group();
    for (const n of data.nodes) {
      if (!n.icon || !pos.has(n.id)) continue;
      const sp = new THREE.Sprite(new THREE.SpriteMaterial({ map: iconTexture(n.icon, n.service), transparent: true, depthWrite: false }));
      const s = iconScale(n);
      sp.scale.set(s, s, 1);
      sp.position.copy(pos.get(n.id)).add(new THREE.Vector3(0, 0.9 * nodeSize(n, degree.get(n.id) || 0) + s * 0.55, 0));
      sp.userData.id = n.id;
      icons.add(sp);
      world.sprites.set(n.id, sp);
    }
    icons.visible = opts.icons;
    group.add(icons);
    world.icons = icons;

    // links: arcs, one line-segments geometry; particles flow along the arcs that carry something
    const segs = [], cols = [], curves = [];
    const linkColor = (k) => {
      const c = new THREE.Color(PALETTE.link[k] || "#64748b");
      return isDark ? c : c.multiplyScalar(0.8);
    };
    data.links.forEach((l, li) => {
      const a = endpoint(l.from), b = endpoint(l.to);
      if (!a || !b) return;
      const same = Math.abs(a.y - b.y) < 1;
      const mid = a.clone().add(b).multiplyScalar(0.5);
      if (same) mid.y += Math.min(8, 1 + a.distanceTo(b) * 0.25);
      else mid.add(new THREE.Vector3((a.x + b.x) * 0.08, 0, 4));
      const curve = new THREE.QuadraticBezierCurve3(a, mid, b);
      const pts = curve.getPoints(same ? 10 : 16);
      const c = linkColor(l.kind);
      const start = segs.length / 6;
      for (let k = 0; k < pts.length - 1; k++) {
        segs.push(pts[k].x, pts[k].y, pts[k].z, pts[k + 1].x, pts[k + 1].y, pts[k + 1].z);
        cols.push(c.r, c.g, c.b, c.r, c.g, c.b);
      }
      world.linkSegs.push({ link: l, start, count: pts.length - 1, color: c });
      curves.push({ curve, link: l, li, color: c });
      for (const [x, y] of [[l.from, l.to], [l.to, l.from]]) {
        if (!world.adj.has(x)) world.adj.set(x, []);
        world.adj.get(x).push({ id: y, link: l, out: x === l.from });
      }
    });
    const lg = new THREE.BufferGeometry();
    lg.setAttribute("position", new THREE.Float32BufferAttribute(segs, 3));
    lg.setAttribute("color", new THREE.Float32BufferAttribute(cols, 3));
    world.baseColors = Float32Array.from(cols);
    const lines = new THREE.LineSegments(lg, new THREE.LineBasicMaterial({ vertexColors: true, transparent: true, opacity: isDark ? 0.55 : 0.6, depthWrite: false }));
    group.add(lines);
    world.lines = lines;

    const flowing = curves.filter((c) => FLOWING.has(c.link.kind));
    const perLink = flowing.length > 900 ? 1 : 2;
    const parts = [];
    for (const c of flowing.slice(0, 1600)) for (let k = 0; k < perLink; k++) parts.push({ ...c, t: Math.random(), speed: 0.08 + Math.random() * 0.06 });
    const pg = new THREE.BufferGeometry();
    pg.setAttribute("position", new THREE.Float32BufferAttribute(new Float32Array(parts.length * 3), 3));
    pg.setAttribute("color", new THREE.Float32BufferAttribute(parts.flatMap((p) => [p.color.r, p.color.g, p.color.b]), 3));
    const points = new THREE.Points(pg, new THREE.PointsMaterial({ size: 0.9, map: dot, vertexColors: true, transparent: true,
      depthWrite: false, blending: isDark ? THREE.AdditiveBlending : THREE.NormalBlending, sizeAttenuation: true }));
    group.add(points);
    world.particles = { points, parts, baseColors: Float32Array.from(pg.attributes.color.array) };

    // selection halo
    const halo = new THREE.Mesh(new THREE.TorusGeometry(1, 0.06, 8, 48).rotateX(Math.PI / 2),
      new THREE.MeshBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.9 }));
    halo.visible = false;
    group.add(halo);
    world.halo = halo;

    scene.add(group);
    applyVisibility();
    refreshLabels();
    if (selected && world.index.has(selected)) select(selected, false);
    else selected = null;
  }

  function endpoint(id) {
    if (id.startsWith("level:")) {
      const p = world.plates.find((x) => `level:${x.id}` === id);
      return p ? new THREE.Vector3(0, p.y + 0.3, p.depth / 2 - 2) : null;
    }
    return world.pos.get(id)?.clone() || null;
  }

  function iconScale(n) {
    return n.kind === "table" || n.kind === "measure" ? 0.95 : n.kind === "app" || n.kind === "agent" ? 1.9 : 1.55;
  }

  function nameOf(n) {
    if (n.kind === "engine" || n.kind === "app") {
      const key = `a3E_${n.id.split(":")[1]}`;
      return t(key) === key ? n.label : t(key);
    }
    return (n.labels && (n.labels[state.lang] || n.labels.en)) || n.label;
  }

  function nodeSize(n, deg) {
    if (n.kind === "engine") return 1;
    if (n.kind === "app") return 1.5;
    const base = { principal: 1.1, policy: 0.9, concept: 1.1, semantic_model: 1.4, table: 1, platform: 1, measure: 0.6, metric: 0.7, agent: 1.2, output: 1, dashboard: 1.2 }[n.kind] || 1;
    return base * Math.min(1.9, 1 + Math.log2(1 + deg) * 0.12);
  }

  function zoneColor(level, zone) {
    if (level === "platform") return PALETTE.category[zone] || PALETTE.category.other;
    if (level === "data") return PALETTE.layer[zone] || PALETTE.layer.sources;
    return PALETTE.level[level];
  }

  function zoneName(level, zone) {
    const key = `a3Z_${zone}`;
    const s = t(key);
    return s === key ? zone.replace(/_/g, " ") : s;
  }

  // --- visibility, labels, highlighting -----------------------------------------------------------
  function setInstanceScale(id, s) {
    const e = world.index.get(id);
    if (!e) return;
    const m4 = new THREE.Matrix4();
    m4.compose(world.pos.get(id), new THREE.Quaternion(), new THREE.Vector3().setScalar(s));
    e.mesh.setMatrixAt(e.i, m4);
    e.mesh.instanceMatrix.needsUpdate = true;
  }

  function nodeVisible(n) { return !opts.hidden.has(n.level); }
  function endVisible(id) {
    if (id.startsWith("level:")) return !opts.hidden.has(id.slice(6));
    const e = world.index.get(id);
    return e ? nodeVisible(e.n) : false;
  }

  function applyVisibility() {
    for (const [id, lg] of world.plateObjs) lg.visible = !opts.hidden.has(id);
    for (const [id, e] of world.index) setInstanceScale(id, nodeVisible(e.n) ? e.size : 0);
    recolor();
  }

  function recolor() {
    const col = world.lines.geometry.attributes.color;
    const on = traced ? traced.links : null;
    const bg = new THREE.Color(dark() ? "#0d1222" : "#eef2fb");
    for (const s of world.linkSegs) {
      const show = endVisible(s.link.from) && endVisible(s.link.to);
      const lit = !on || on.has(s.link);
      for (let k = 0; k < s.count * 2; k++) {
        const o = (s.start * 2 + k) * 3;
        const c = !show ? bg : lit ? s.color : s.color.clone().lerp(bg, 0.88);
        col.array[o] = c.r; col.array[o + 1] = c.g; col.array[o + 2] = c.b;
      }
    }
    col.needsUpdate = true;
    for (const [id, e] of world.index) {
      const base = new THREE.Color(colorOf(e.n));
      const lit = !traced || traced.nodes.has(id);
      e.mesh.setColorAt(e.i, lit ? base : base.lerp(bg, 0.82));
      e.mesh.instanceColor.needsUpdate = true;
      const sp = world.sprites.get(id);
      if (sp) { sp.visible = nodeVisible(e.n); sp.material.opacity = lit ? 1 : 0.15; }
    }
    const pc = world.particles.points.geometry.attributes.color;
    world.particles.parts.forEach((p, i) => {
      const show = endVisible(p.link.from) && endVisible(p.link.to) && (!on || on.has(p.link));
      const c = show ? p.color : bg;
      pc.array[i * 3] = c.r; pc.array[i * 3 + 1] = c.g; pc.array[i * 3 + 2] = c.b;
      p.hidden = !show;
    });
    pc.needsUpdate = true;
  }

  function refreshLabels() {
    if (!world) return;
    const camPos = camera.position;
    for (const [id, o] of world.nodeLabels) {
      const e = world.index.get(id);
      const n = e.n;
      let show = false;
      if (nodeVisible(n)) {
        if (id === selected || id === hovered) show = true;
        else if (opts.labels) {
          const lvCount = data.levels.find((l) => l.id === n.level)?.count || 0;
          const near = world.pos.get(id).distanceTo(camPos) < (lvCount > 120 ? 34 : 48);
          show = traced ? traced.nodes.has(id) && (traced.nodes.size <= 40 || near)
            : focusLevel ? n.level === focusLevel && (lvCount <= 60 || near)
            : near || n.kind === "engine";
        }
      }
      o.visible = show;
      o.element.classList.toggle("sel", id === selected);
    }
  }

  function trace(id) {
    // Everything upstream and downstream of the node, across levels. A node also reaches what its
    // whole level is linked to (Keystone reads the data level, pipelines deploy it, agents use the ontology).
    const nodes = new Set([id]), links = new Set();
    for (const out of [true, false]) {
      const queue = [id], seen = new Set([id]);
      while (queue.length) {
        const cur = queue.shift();
        const level = world.index.get(cur)?.n.level;
        const next = [...(world.adj.get(cur) || []), ...(level ? world.adj.get(`level:${level}`) || [] : [])];
        for (const e of next) {
          // a schema or catalog grant reaches the tables inside: follow "contains" out of Unity Catalog containers
          const container = e.link.kind === "contains" && out && cur.startsWith("platform:uc/");
          if (e.out !== out || (cur !== id && !container && (e.link.kind === "contains" || e.link.kind === "secures"))) continue;
          links.add(e.link);
          if (seen.has(e.id)) continue;
          seen.add(e.id);
          if (!e.id.startsWith("level:")) nodes.add(e.id);
          queue.push(e.id);
        }
      }
    }
    return { nodes, links };
  }

  // --- selection and the side panel ------------------------------------------------------------------
  const drawer = root.querySelector(".a3-drawer");
  function select(id, fly = true) {
    selected = id;
    if (techFilter !== null) { techFilter = null; drawLevelList(); }
    const e = world.index.get(id);
    if (!e) return;
    traced = root.querySelector("#a3-trace").checked ? trace(id) : null;
    world.halo.visible = true;
    world.halo.position.copy(world.pos.get(id)).add(new THREE.Vector3(0, -0.4, 0));
    world.halo.scale.setScalar(1.2 * e.size + 0.4);
    world.halo.material.color.set(colorOf(e.n));
    recolor();
    refreshLabels();
    showDrawer(e.n);
    if (fly) flyTo(world.pos.get(id), Math.max(36, world.plates[0].width * 0.45));
  }

  function clearSelection() {
    selected = null;
    traced = null;
    if (world) { world.halo.visible = false; recolor(); refreshLabels(); }
    drawer.hidden = true;
  }

  function info(n) {
    const skip = new Set(["id", "label", "level", "zone", "kind", "labels", "icon", "service"]);
    return Object.entries(n).filter(([k, v]) => !skip.has(k) && v != null && v !== "")
      .map(([k, v]) => `<dt>${esc(t(`a3F_${k}`) === `a3F_${k}` ? k.replace(/_/g, " ") : t(`a3F_${k}`))}</dt><dd>${Array.isArray(v) ? v.map((x) => `<span class="chip">${esc(x)}</span>`).join(" ") : typeof v === "number" && v <= 1 && k === "confidence" ? `${Math.round(v * 100)}%` : esc(v)}</dd>`).join("");
  }

  function showDrawer(n) {
    const conns = (world.adj.get(n.id) || []).filter((e) => !e.id.startsWith("level:"));
    const groups = new Map();
    for (const c of conns) {
      const key = `${c.out ? "→" : "←"} ${t(`a3K_${c.link.kind}`)}`;
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(c.id);
    }
    const name = nameOf(n);
    const open = { concept: t("a3OpenConcept"), metric: t("a3OpenMetric"), table: t("a3OpenLineage") }[n.kind];
    drawer.innerHTML = `
      <div class="row between"><span class="a3-kind" style="--c:${colorOf(n)}">${esc(t(`a3N_${n.kind}`))} · ${esc(zoneName(n.level, n.zone))}</span>
        <button class="a3-x" type="button" aria-label="${esc(t("close"))}">×</button></div>
      <h3>${esc(name)}</h3>
      ${n.icon ? `<p class="a3-svc big">${iconHtml(n)}${esc(n.service)}</p>` : ""}
      <p class="small muted">${esc(t(`a3L_${n.level}`))}</p>
      <dl class="a3-dl">${info(n)}</dl>
      ${open ? `<button class="btn primary a3-open" type="button">${esc(open)}</button>` : ""}
      <h4>${esc(t("a3Connections"))} (${conns.length})</h4>
      ${[...groups].map(([g, ids]) => `<div class="a3-group"><div class="small muted">${esc(g)} · ${ids.length}</div>
        ${ids.slice(0, 40).map((x) => { const m = world.index.get(x)?.n; return m ? `<button type="button" class="a3-link" data-id="${esc(x)}">${iconHtml(m, "a3-ico sm") || `<i style="background:${colorOf(m)}"></i>`}${esc(nameOf(m))}</button>` : ""; }).join("")}
        ${ids.length > 40 ? `<span class="small muted">+${ids.length - 40}</span>` : ""}</div>`).join("") || `<p class="small muted">${esc(t("none"))}</p>`}`;
    drawer.hidden = false;
    drawer.querySelector(".a3-x").onclick = clearSelection;
    drawer.querySelectorAll(".a3-link").forEach((b) => { b.onclick = () => select(b.dataset.id); });
    const ob = drawer.querySelector(".a3-open");
    if (ob) ob.onclick = () => {
      if (n.kind === "concept") { state.selected = n.id.slice(8); state.metric = null; go("ontology"); }
      else if (n.kind === "metric") { state.metric = n.id.slice(7); go("ontology"); }
      else { state.lineageAsset = n.id; go("lineage"); }
    };
  }

  // --- camera moves ------------------------------------------------------------------------------------
  let tween = null;
  function flyTo(target, dist, dirOverride) {
    const dir = dirOverride || camera.position.clone().sub(controls.target).normalize();
    if (dir.y < 0.25) dir.y = 0.35;
    dir.normalize();
    tween = { t0: performance.now(), dur: 900, fromPos: camera.position.clone(), fromTarget: controls.target.clone(),
              toTarget: target.clone(), toPos: target.clone().add(dir.multiplyScalar(dist)) };
  }
  function flyToLevel(id) {
    const p = world.plates.find((x) => x.id === id);
    if (!p) return;
    focusLevel = id;
    markLevels();
    const fit = fitDistance(p.width / 2, 2, p.depth / 2);
    flyTo(new THREE.Vector3(0, p.y, 0), fit * 0.9, new THREE.Vector3(0.15, 0.95, 1));
    refreshLabels();
  }
  function overview() {
    focusLevel = null;
    markLevels();
    const p = world.plates[0];
    const h = (world.plates.length - 1) * world.gapY;
    flyTo(new THREE.Vector3(0, h / 2, 0), fitDistance(p.width / 2, h / 2 + 4, p.depth / 2) * 1.02, new THREE.Vector3(1, 0.62, 1.35));
    refreshLabels();
  }
  /** How far the camera must be for a box of these half sizes to fill the view. */
  function fitDistance(hx, hy, hz) {
    const r = Math.hypot(hx, hy, hz);
    const vfov = (camera.fov * Math.PI) / 360;
    const hfov = Math.atan(Math.tan(vfov) * camera.aspect);
    return r / Math.sin(Math.min(vfov, hfov));
  }

  // --- the side controls --------------------------------------------------------------------------------
  function markLevels() {
    root.querySelectorAll(".a3-levels [data-level]").forEach((b) => b.classList.toggle("on", b.dataset.level === focusLevel));
  }
  function drawLevelList() {
    root.querySelector(".a3-levels").innerHTML = data.levels.map((l, i) => `
      <div class="a3-lv" style="--c:${PALETTE.level[l.id]}">
        <button type="button" data-level="${l.id}" class="${l.id === focusLevel ? "on" : ""}"><span class="a3-no">${i + 1}</span>${esc(t(`a3L_${l.id}`))}<b>${l.count}</b></button>
        <label class="a3-eye" title="${esc(t("a3Show"))}"><input type="checkbox" data-hide="${l.id}" ${opts.hidden.has(l.id) ? "" : "checked"}><span></span></label>
      </div>`).reverse().join("");
    root.querySelectorAll(".a3-levels [data-level]").forEach((b) => { b.onclick = () => flyToLevel(b.dataset.level); });
    root.querySelectorAll(".a3-levels [data-hide]").forEach((c) => {
      c.onchange = () => { c.checked ? opts.hidden.delete(c.dataset.hide) : opts.hidden.add(c.dataset.hide); applyVisibility(); refreshLabels(); };
    });
    const tech = data.technologies || [];
    root.querySelector(".a3-tech").innerHTML = tech.length ? `<div class="a3-tech-h">${esc(t("a3Tech"))} <b>${tech.length}</b></div>
      <div class="a3-tech-list">${tech.map((x, i) => `<button type="button" data-tech="${i}" class="${techFilter === i ? "on" : ""}" title="${esc(x.service)}">
        ${iconHtml(x)}<span>${esc(x.service)}</span><b>${x.count}</b></button>`).join("")}</div>` : "";
    root.querySelectorAll(".a3-tech [data-tech]").forEach((b) => { b.onclick = () => pickTech(+b.dataset.tech); });
    const kinds = [...new Set(data.links.map((l) => l.kind))];
    root.querySelector(".a3-legend").innerHTML = kinds.map((k) => `<span><i style="background:${PALETTE.link[k] || "#64748b"}"></i>${esc(t(`a3K_${k}`))}</span>`).join("")
      + (Object.keys(data.truncated || {}).length ? `<span class="muted">${esc(t("a3Truncated", { list: Object.entries(data.truncated).map(([k, v]) => `${v} ${k}`).join(", ") }))}</span>` : "");
  }

  /** Light up every node of one technology, and fly to them. */
  function pickTech(i) {
    const x = (data.technologies || [])[i];
    techFilter = techFilter === i || !x ? null : i;
    selected = null;
    drawer.hidden = true;
    world.halo.visible = false;
    if (techFilter === null) { traced = null; recolor(); refreshLabels(); drawLevelList(); return; }
    const nodes = new Set(data.nodes.filter((n) => n.icon === x.icon && n.service === x.service).map((n) => n.id));
    for (const n of data.nodes) if (nodes.has(n.id) && opts.hidden.has(n.level)) opts.hidden.delete(n.level);
    const links = new Set(data.links.filter((l) => nodes.has(l.from) || nodes.has(l.to)));
    traced = { nodes, links };
    applyVisibility();
    refreshLabels();
    drawLevelList();
    const pts = [...nodes].map((id) => world.pos.get(id)).filter(Boolean);
    if (pts.length) {
      const box = new THREE.Box3().setFromPoints(pts);
      const c = box.getCenter(new THREE.Vector3()), sz = box.getSize(new THREE.Vector3());
      flyTo(c, Math.max(30, fitDistance(sz.x / 2 + 6, sz.y / 2 + 6, sz.z / 2 + 6)));
    }
  }

  const search = root.querySelector("#a3-search");
  const results = root.querySelector(".a3-results");
  search.oninput = () => {
    const q = search.value.trim().toLowerCase();
    if (!q) { results.hidden = true; return; }
    const hits = data.nodes.filter((n) => n.label.toLowerCase().includes(q) || n.id.toLowerCase().includes(q)).slice(0, 12);
    results.innerHTML = hits.map((n) => `<button type="button" data-id="${esc(n.id)}">${iconHtml(n, "a3-ico sm") || `<i style="background:${colorOf(n)}"></i>`}${esc(nameOf(n))}<span class="muted small">${esc(t(`a3N_${n.kind}`))}</span></button>`).join("")
      || `<div class="small muted" style="padding:6px 10px">${esc(t("nothingFound"))}</div>`;
    results.hidden = false;
  };
  results.onclick = (ev) => {
    const b = ev.target.closest("[data-id]");
    if (!b) return;
    results.hidden = true;
    search.value = "";
    const n = world.index.get(b.dataset.id)?.n;
    if (n && opts.hidden.has(n.level)) { opts.hidden.delete(n.level); drawLevelList(); applyVisibility(); }
    select(b.dataset.id);
  };
  root.querySelector("#a3-flows").onchange = (e) => { opts.flows = e.target.checked; if (world) world.particles.points.visible = opts.flows; };
  root.querySelector("#a3-labels").onchange = (e) => { opts.labels = e.target.checked; refreshLabels(); };
  root.querySelector("#a3-icons").onchange = (e) => { opts.icons = e.target.checked; if (world) world.icons.visible = opts.icons; };
  root.querySelector("#a3-rotate").onchange = (e) => { opts.rotate = e.target.checked; controls.autoRotate = opts.rotate; };
  root.querySelector("#a3-trace").onchange = () => { if (selected) select(selected, false); };
  root.querySelector("#a3-home").onclick = overview;
  root.querySelector("#a3-full").onclick = () => {
    if (document.fullscreenElement) document.exitFullscreen();
    else root.querySelector(".a3").requestFullscreen?.();
  };

  // --- pointer: hover tooltip, click to select -------------------------------------------------------------
  const ray = new THREE.Raycaster();
  const mouse = new THREE.Vector2();
  const tip = root.querySelector(".a3-tip");
  let down = null;
  function pick(ev) {
    const r = renderer.domElement.getBoundingClientRect();
    mouse.set(((ev.clientX - r.left) / r.width) * 2 - 1, -((ev.clientY - r.top) / r.height) * 2 + 1);
    ray.setFromCamera(mouse, camera);
    const hit = ray.intersectObjects(world ? world.meshes : [], false).find((h) => {
      const n = h.object.userData.nodes[h.instanceId];
      return n && nodeVisible(n);
    });
    return hit ? hit.object.userData.nodes[hit.instanceId] : null;
  }
  renderer.domElement.addEventListener("pointermove", (ev) => {
    if (!world) return;
    const n = pick(ev);
    const id = n ? n.id : null;
    if (id !== hovered) { hovered = id; refreshLabels(); }
    renderer.domElement.style.cursor = n ? "pointer" : "grab";
    if (n) {
      const r = host.getBoundingClientRect();
      tip.innerHTML = `${n.icon ? `<span class="a3-svc">${iconHtml(n)}${esc(n.service)}</span>` : ""}<b>${esc(nameOf(n))}</b><span>${esc(t(`a3N_${n.kind}`))} · ${esc(zoneName(n.level, n.zone))}</span>${n.technology ? `<span>${esc(n.technology)} · ${esc(n.type || "")}</span>` : ""}${n.fqn ? `<span>${esc(n.fqn)}</span>` : ""}`;
      tip.style.left = `${ev.clientX - r.left + 14}px`;
      tip.style.top = `${ev.clientY - r.top + 14}px`;
      tip.hidden = false;
    } else tip.hidden = true;
  });
  renderer.domElement.addEventListener("pointerleave", () => { tip.hidden = true; hovered = null; refreshLabels(); });
  renderer.domElement.addEventListener("pointerdown", (ev) => { down = [ev.clientX, ev.clientY]; tween = null; });
  renderer.domElement.addEventListener("pointerup", (ev) => {
    if (!down || Math.hypot(ev.clientX - down[0], ev.clientY - down[1]) > 5) return;
    const n = pick(ev);
    if (n) select(n.id); else clearSelection();
  });
  renderer.domElement.addEventListener("dblclick", (ev) => { if (!pick(ev)) overview(); });
  const keys = (ev) => {
    if (ev.target.matches("input, textarea, select")) { if (ev.key === "Escape") ev.target.blur(); return; }
    if (ev.key === "Escape") clearSelection();
    else if (ev.key === "/") { ev.preventDefault(); search.focus(); }
    else if (ev.key === "0" || ev.key.toLowerCase() === "f") overview();
    else if (/^[1-9]$/.test(ev.key) && data.levels[+ev.key - 1]) flyToLevel(data.levels[+ev.key - 1].id);
    else if (ev.key.toLowerCase() === "l") root.querySelector("#a3-labels").click();
    else if (ev.key.toLowerCase() === "p") root.querySelector("#a3-flows").click();
    else if (ev.key.toLowerCase() === "r") root.querySelector("#a3-rotate").click();
    else if (ev.key.toLowerCase() === "t") root.querySelector("#a3-trace").click();
  };
  document.addEventListener("keydown", keys);
  controls.addEventListener("end", refreshLabels);

  // --- the loop -----------------------------------------------------------------------------------------
  const clock = new THREE.Clock();
  let lastLabels = 0;
  function loop(now) {
    if (disposed) return;
    frame = requestAnimationFrame(loop);
    const dt = Math.min(0.05, clock.getDelta());
    if (tween) {
      const k = Math.min(1, (now - tween.t0) / tween.dur);
      const e = k < 0.5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2;
      camera.position.lerpVectors(tween.fromPos, tween.toPos, e);
      controls.target.lerpVectors(tween.fromTarget, tween.toTarget, e);
      if (k === 1) { tween = null; refreshLabels(); }
    }
    controls.update();
    if (world) {
      if (opts.flows) {
        const attr = world.particles.points.geometry.attributes.position;
        const v = new THREE.Vector3();
        world.particles.parts.forEach((p, i) => {
          p.t = (p.t + dt * p.speed * (traced ? 1.8 : 1)) % 1;
          p.curve.getPoint(p.hidden ? 0 : p.t, v);
          attr.array[i * 3] = v.x; attr.array[i * 3 + 1] = p.hidden ? -9999 : v.y; attr.array[i * 3 + 2] = v.z;
        });
        attr.needsUpdate = true;
      }
      if (world.halo.visible) {
        world.halo.rotation.y += dt * 1.2;
        world.halo.material.opacity = 0.55 + 0.35 * Math.sin(now / 300);
      }
      if (now - lastLabels > 400 && !tween) { lastLabels = now; refreshLabels(); }
    }
    renderer.render(scene, camera);
    labels.render(scene, camera);
  }

  // --- live data ------------------------------------------------------------------------------------------
  const live = root.querySelector(".a3-live");
  async function load(first = false) {
    try {
      const next = await api(P("/architecture"));
      if (disposed) return;
      live.classList.remove("off");
      live.querySelector("span").textContent = t("a3Live", { time: new Date().toLocaleTimeString(state.lang, { hour: "2-digit", minute: "2-digit", second: "2-digit" }) });
      if (!first && data && next.version === data.version) return;
      const changed = !first && data;
      data = next;
      await techIndex();
      drawLevelList();
      build();
      if (first) {
        resize();
        overview();
        tween.dur = 1600;
        // ?node=<id> in the URL opens the view on that node, traced (links shared from SharePoint or Teams)
        const wanted = new URLSearchParams(location.search).get("node");
        if (wanted && world.index.has(wanted)) setTimeout(() => select(wanted), 1700);
      }
      if (changed) toast(t("a3Updated"));
    } catch (e) {
      live.classList.add("off");
      live.querySelector("span").textContent = e.status === 409 ? t("notDiscovered") : t("a3Offline");
      if (first) throw e;
    }
  }

  const ready = load(true).then(() => {
    resize();
    frame = requestAnimationFrame(loop);
    timer = setInterval(() => { if (!document.hidden) load(); }, POLL_MS);
  });

  const dispose = () => {
    disposed = true;
    cancelAnimationFrame(frame);
    clearInterval(timer);
    document.removeEventListener("keydown", keys);
    ro.disconnect();
    clearWorld();
    controls.dispose();
    renderer.dispose();
    dot.dispose();
  };
  dispose.ready = ready;
  return dispose;
}
