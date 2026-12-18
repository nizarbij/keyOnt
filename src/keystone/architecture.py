"""The architecture end to end, as one graph in levels, for the 3D view of the web app.

  platform   CI/CD, compute and VMs, Kubernetes, network, security, data services, observability
  data       the tables, by medallion layer: bronze, silver, gold (and tables without a layer)
  semantic   BI models, measures, dashboards
  keystone   discovery -> catalog -> inference -> review: how the ontology is made
  ontology   concepts (by subdomain) and metrics
  consumers  Copilot agents through MCP, the web app, SharePoint and Teams, compiled outputs

Every node and link comes from the catalog or the ontology; nothing is drawn that discovery did not
find. Links between levels: pipelines deploy code and infrastructure, tables feed BI models, concepts
are bound to tables, metrics are defined on concepts, agents query the ontology.
"""
from __future__ import annotations

from typing import Any

from .catalog import AssetKind, Catalog, EdgeKind, fqn
from .models import Ontology
from .discovery.platform import CATEGORIES
from .tech import icon_of, icon_of_source

LEVELS = ("platform", "data", "semantic", "keystone", "ontology", "consumers")
LIMITS = {"platform": 700, "table": 900, "measure": 400, "concept": 600, "metric": 500}
_LAYERS = ("sources", "bronze", "silver", "gold")


def _zone_of_table(layer: str | None) -> str:
    return layer if layer in ("bronze", "silver", "gold") else "sources"


def build(catalog: Catalog, ont: Ontology, events: list[dict[str, Any]] | None = None,
          targets: list[str] | None = None, discovered_at: str | None = None) -> dict[str, Any]:
    nodes: dict[str, dict[str, Any]] = {}
    links: list[dict[str, Any]] = []
    more: dict[str, int] = {}

    def node(nid: str, label: str, level: str, zone: str, kind: str, icon: tuple[str, str] | None = None,
             **info: Any) -> None:
        nodes[nid] = {"id": nid, "label": label, "level": level, "zone": zone, "kind": kind,
                      **({"icon": icon[0], "service": icon[1]} if icon else {}),
                      **{k: v for k, v in info.items() if v not in (None, [], {}, "")}}

    def link(src: str, dst: str, kind: str, **info: Any) -> None:
        links.append({"from": src, "to": dst, "kind": kind, **info})

    def capped(items: list, key: str) -> list:
        if len(items) > LIMITS[key]:
            more[key] = len(items) - LIMITS[key]
        return items[: LIMITS[key]]

    # --- platform ---------------------------------------------------------------------------------
    platform = sorted(catalog.of_kind(AssetKind.platform),
                      key=lambda a: (a.properties.get("category") != "cicd", a.properties.get("technology", ""), a.name))
    for a in capped(platform, "platform"):
        p = a.properties
        node(a.id, a.name, "platform", p.get("category", "other"), "platform",
             icon=icon_of(p.get("technology"), p.get("type"), a.name,
                          " ".join([*(p.get("images") or []), p.get("image") or "", *(p.get("base_images") or [])])),
             technology=p.get("technology"),
             type=p.get("type"), file=p.get("file"), tools=p.get("tools"), triggers=p.get("triggers"),
             deploys_to=p.get("deploys_to"), images=p.get("images"), namespace=p.get("namespace"))

    # who may access what: principals (groups, identities) and masks / row filters, in the security zone
    for a in catalog.of_kind(AssetKind.policy)[:300]:
        p = a.properties
        role = p.get("type") == "access_role"
        kind_icon = (("azure:managed-identities", "Managed identity") if p.get("principal_type") == "managed identity"
                     else icon_of(p.get("engine"), p.get("type"), None) if not role else None)
        node(a.id, a.name, "platform", "security", "principal" if role else "policy", icon=kind_icon,
             principal_type=p.get("principal_type"), privileges=p.get("privileges"), type=None if role else p.get("type"),
             engine=p.get("engine"), groups=p.get("groups"), rule=(p.get("rule") or "")[:200] or None)

    # --- data: tables by medallion layer ----------------------------------------------------------
    tables = capped(catalog.tables()[::-1], "table")  # bronze first, so gold survives the cap
    # A table inside a catalog or schema that grants are given on runs on that container's engine:
    # Unity Catalog on Databricks, Snowflake... (they share one container type so access nests the same way).
    engine = {"Unity Catalog": ("brand:databricks", "Unity Catalog"), "Snowflake": ("brand:snowflake", "Snowflake")}
    in_uc = {e.dst: engine.get(catalog.assets[e.src].properties.get("technology"), engine["Unity Catalog"])
             for e in catalog.edges_of(EdgeKind.contains) if e.src.startswith("platform:uc/") and e.src in catalog.assets}
    for a in tables:
        bi = a.id.startswith("table:powerbi.")
        node(a.id, a.properties.get("original_name") or a.name, "semantic" if bi else "data",
             "tables" if bi else _zone_of_table(a.layer), "table",
             icon=in_uc.get(a.id) or icon_of_source(a.sources, a.id),
             fqn=fqn(a.id), layer=a.layer, description=a.description, owner=a.owner,
             columns=len(catalog.columns_of(a.id)), table_type=a.properties.get("table_type"),
             sources=a.sources[:4], classification=a.classification)

    # --- semantic: BI models, measures, dashboards ------------------------------------------------
    for a in catalog.of_kind(AssetKind.semantic_model):
        node(a.id, a.name, "semantic", "models", "semantic_model", icon=icon_of_source(a.sources, a.id),
             description=a.description)
    for a in catalog.of_kind(AssetKind.dashboard):
        node(a.id, a.name, "semantic", "dashboards", "dashboard", icon=icon_of_source(a.sources, a.id),
             description=a.description)
    for a in capped(catalog.of_kind(AssetKind.measure), "measure"):
        node(a.id, a.name, "semantic", "measures", "measure", icon=icon_of_source(a.sources, a.id), description=a.description,
             expression=(a.properties.get("expression") or "")[:300] or None)

    # --- keystone: how the ontology is made ---------------------------------------------------------
    certified = sum(c.status.value == "certified" for c in ont.concepts.values()) + \
        sum(m.status.value == "certified" for m in ont.metrics.values())
    files = {s.rsplit(":", 1)[0] for a in catalog.assets.values() for s in a.sources if ":" in s or "/" in s}
    node("ks:discovery", "Discovery", "keystone", "engine", "engine", step=1, files=len(files),
         at=discovered_at)
    node("ks:catalog", "Catalog", "keystone", "engine", "engine", step=2, assets=len(catalog.assets),
         edges=len(catalog.edges))
    node("ks:inference", "Inference", "keystone", "engine", "engine", step=3,
         concepts=len(ont.concepts), metrics=len(ont.metrics), relationships=len(ont.relationships))
    node("ks:review", "Review", "keystone", "engine", "engine", step=4, certified=certified,
         to_review=sum(c.status.value in ("draft", "conflict") for c in ont.concepts.values())
         + sum(m.status.value in ("draft", "conflict") for m in ont.metrics.values()))
    for a, b in (("ks:discovery", "ks:catalog"), ("ks:catalog", "ks:inference"), ("ks:inference", "ks:review")):
        link(a, b, "builds")
    for level in ("platform", "data", "semantic"):
        link(f"level:{level}", "ks:discovery", "read_by")
    link("ks:review", "level:ontology", "publishes")

    # --- ontology: concepts and metrics -------------------------------------------------------------
    for name, c in capped(list(ont.concepts.items()), "concept"):
        node(f"concept:{name}", (c.label or {}).get("en", name) if isinstance(c.label, dict) else name, "ontology",
             c.subdomain or "concepts", "concept", status=c.status.value, confidence=c.confidence,
             definition=c.definition, identity_key=c.identity_key, properties=len(c.properties),
             owner=c.owner, labels=c.label if isinstance(c.label, dict) else None)
    for key, m in capped(list(ont.metrics.items()), "metric"):
        node(f"metric:{key}", (m.label or {}).get("en", key) if isinstance(m.label, dict) else key, "ontology",
             "metrics", "metric", status=m.status.value, base=m.base, language=m.language,
             expression=(m.expr or "")[:300] or None, labels=m.label if isinstance(m.label, dict) else None)

    # --- consumers ------------------------------------------------------------------------------------
    node("app:web", "ONTOGEN web app", "consumers", "apps", "app")
    node("app:mcp", "MCP server", "consumers", "agents", "app", icon=("brand:modelcontextprotocol", "Model Context Protocol"))
    node("app:sharepoint", "SharePoint / Teams", "consumers", "apps", "app")
    link("level:ontology", "app:web", "serves")
    link("level:ontology", "app:mcp", "serves")
    link("app:web", "app:sharepoint", "embedded_in")
    clients: dict[str, int] = {}
    for e in events or []:
        clients[e.get("client") or "unknown"] = clients.get(e.get("client") or "unknown", 0) + 1
    if not clients:
        clients = {"GitHub Copilot": 0}
    for client, n in sorted(clients.items(), key=lambda kv: -kv[1])[:12]:
        node(f"agent:{client}", client, "consumers", "agents", "agent", icon=icon_of(None, None, client), questions=n)
        link("app:mcp", f"agent:{client}", "answers")
    for t in targets or []:  # what ONTOGEN can export the ontology to: not services the project uses
        node(f"output:{t}", t, "consumers", "outputs", "output",
             icon=("brand:databricks", "Databricks metric views (export)") if t == "databricks" else None)
        link("level:ontology", f"output:{t}", "compiles_to")

    # --- links from the catalog and the ontology ---------------------------------------------------
    kinds = {EdgeKind.depends_on: "depends_on", EdgeKind.deploys: "deploys", EdgeKind.secures: "secures",
             EdgeKind.contains: "contains", EdgeKind.uses: "uses", EdgeKind.derives_from: "feeds"}
    def drawn(aid: str) -> str | None:
        """The node an asset is drawn as: itself, or the table of a column."""
        if aid in nodes:
            return aid
        a = catalog.assets.get(aid)
        return a.parent if a is not None and a.kind == AssetKind.column and a.parent in nodes else None

    seen: set[tuple[str, str, str]] = set()
    for e in catalog.edges:
        if e.kind not in kinds or (e.kind == EdgeKind.contains and not e.src.startswith(("platform:", "semantic_model:"))):
            continue
        src, dst = drawn(e.src), drawn(e.dst)
        if not src or not dst or src == dst:
            continue
        if e.kind == EdgeKind.derives_from or (e.kind == EdgeKind.uses and nodes[src]["level"] == "semantic"
                                               and nodes[dst]["level"] == "data"):
            src, dst = dst, src  # draw data flowing downstream: from the source to what is built on it
        kind = "validates" if e.properties.get("action") == "validates" else kinds[e.kind]
        if (src, dst, kind) not in seen:
            seen.add((src, dst, kind))
            link(src, dst, kind)
    for name, c in ont.concepts.items():
        for b in c.bindings:
            tid = catalog.resolve_table(b if isinstance(b, str) else b.table)
            if tid in nodes and f"concept:{name}" in nodes:
                link(tid, f"concept:{name}", "binds")
    for r in ont.relationships:
        if f"concept:{r.from_}" in nodes and f"concept:{r.to}" in nodes:
            link(f"concept:{r.from_}", f"concept:{r.to}", "relates", verb=r.verb, status=r.status.value)
    for key, m in ont.metrics.items():
        if f"metric:{key}" in nodes and f"concept:{m.base}" in nodes:
            link(f"concept:{m.base}", f"metric:{key}", "measures")
    # Pipelines that deploy data code (dbt, SQL, Databricks...) or BI reach those levels.
    for a in platform:
        for target in a.properties.get("deploys_to", []):
            if a.id in nodes and target in ("data", "semantic"):
                link(a.id, f"level:{target}", "validates" if a.properties.get("action") == "validates" else "deploys")

    used = {n["level"] for n in nodes.values()}
    zones: dict[str, list[str]] = {
        "platform": [c for c in CATEGORIES if any(n["zone"] == c for n in nodes.values() if n["level"] == "platform")],
        "data": [z for z in _LAYERS if any(n["zone"] == z for n in nodes.values() if n["level"] == "data")],
        "semantic": [z for z in ("models", "tables", "measures", "dashboards")
                     if any(n["zone"] == z for n in nodes.values() if n["level"] == "semantic")],
        "keystone": ["engine"],
        "ontology": sorted({n["zone"] for n in nodes.values() if n["level"] == "ontology" and n["zone"] != "metrics"})
                    + (["metrics"] if any(n["zone"] == "metrics" for n in nodes.values()) else []),
        "consumers": [z for z in ("agents", "apps", "outputs") if any(n["zone"] == z for n in nodes.values()
                                                                       if n["level"] == "consumers")],
    }
    tech: dict[str, dict[str, Any]] = {}
    for n in nodes.values():
        if n.get("icon") and n["kind"] != "output":  # the technologies of the project, not ONTOGEN's exports
            t = tech.setdefault(f'{n["icon"]}|{n["service"]}', {"icon": n["icon"], "service": n["service"], "count": 0, "levels": []})
            t["count"] += 1
            if n["level"] not in t["levels"]:
                t["levels"].append(n["level"])
    return {
        "technologies": sorted(tech.values(), key=lambda t: (LEVELS.index(t["levels"][0]), -t["count"], t["service"])),
        "levels": [{"id": lv, "zones": zones[lv], "count": sum(n["level"] == lv for n in nodes.values())}
                   for lv in LEVELS if lv in used],
        "nodes": list(nodes.values()),
        "links": links,
        "truncated": more,
        "version": f"{discovered_at}|{len(catalog.assets)}|{len(catalog.edges)}|{len(ont.concepts)}|{len(ont.metrics)}|"
                   f"{certified}|{sum(clients.values())}",
    }
