"""ONTOGEN web app: connect a project, review the ontology, govern, trace lineage, ask, publish.

A thin HTTP layer over the same functions as the CLI and the MCP server, so all three agree.
Run: `keystone app` (http://127.0.0.1:8765). Needs `pip install "keystone-ontology[app]"`.
"""
from __future__ import annotations

import io
import json
import os
import zipfile
from dataclasses import asdict
from pathlib import Path
from collections import Counter
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .. import architecture, compilers, editing, governance, lineage_view, review, serving, usage
from ..catalog import AssetKind, EdgeKind
from ..compilers import databricks, lineage
from ..models import Status
from ..semantic import dimensions, metric_view_name
from . import agent
from .workspace import NotDiscovered, Project, Workspace
from .workspace import now as workspace_now

STATIC = Path(__file__).parent / "static"
GUIDES = Path(__file__).parent / "guide"


class NewProject(BaseModel):
    """Step 1 creates a project from its needs; `path` or `git` also plugs in and discovers at once."""
    name: str
    needs: dict[str, Any] | None = None
    path: str | None = None
    git: str | None = None
    branch: str | None = None


class Needs(BaseModel):
    domain: str | None = None
    team: str | None = None
    owner: str | None = None
    questions: list[dict[str, Any]] = []
    by: str | None = None


class PlugPath(BaseModel):
    path: str
    by: str | None = None


class PlugGit(BaseModel):
    url: str
    branch: str | None = None
    token: str | None = None  # used for this clone only, never stored
    by: str | None = None


class ReviewAction(BaseModel):
    item: str
    action: str  # certify | reject | draft
    by: str | None = None


class BulkCertify(BaseModel):
    threshold: float
    by: str | None = None


class Resolve(BaseModel):
    metric: str
    pick: int
    by: str | None = None
    description: str | None = None


class Ask(BaseModel):
    question: str
    log_gap: bool = True


class MetricEdit(BaseModel):
    label: dict[str, str] | None = None
    description: str | None = None
    synonyms: list[str] | None = None
    owner: str | None = None
    by: str | None = None


class PageEdit(BaseModel):
    """Edits to a concept page. Fields left out are unchanged; an empty string clears a language."""
    label: dict[str, str] | None = None
    definitions: dict[str, str] | None = None
    synonyms: list[str] | None = None
    owner: str | None = None
    subdomain: str | None = None
    by: str | None = None


class ItemEdit(BaseModel):
    """Any item in YAML: `id` unset creates it, `new_id` renames it (references follow)."""
    section: str
    id: str | None = None
    new_id: str | None = None
    yaml: str
    by: str | None = None


class Faq(BaseModel):
    """A FAQ entry: `id` replaces an existing one; `gap` is the knowledge gap it answers (closed on save)."""
    id: str | None = None
    question: dict[str, str]
    answer: dict[str, str]
    about: list[str] = []
    certify: bool = False
    gap: str | None = None
    by: str | None = None


class Description(BaseModel):
    description: str
    by: str | None = None


# Assets a domain draws on besides its concepts and metrics (the hub's "other assets").
LAYER_ORDER = {"gold": 0, "silver": 1, "bronze": 2}
OTHER_ASSETS = (AssetKind.table, AssetKind.dashboard, AssetKind.semantic_model, AssetKind.measure, AssetKind.term,
                AssetKind.policy, AssetKind.question)


class AgentTurn(BaseModel):
    message: str = ""
    action: str | None = None      # discover, platform, security, layouts
    argument: str | None = None    # the Git URL or folder, for discover
    project: str | None = None
    session_id: str | None = None
    lang: str = "en"
    agent: str = "claude"          # claude, copilot, codex, gemini: the user's choice
    model: str | None = None       # within that agent (Copilot: auto, gpt-5, claude-sonnet-4.5...)


class SourceEdit(BaseModel):
    yaml: str
    by: str | None = None


def _item(kind: str, item_id: str, obj: Any) -> dict[str, Any]:
    return {"kind": kind, "id": item_id, "status": obj.status.value, "confidence": obj.confidence}


def create_app(workspace: str | Path = "keystone-workspace", allow_roots: list[Path] | None = None,
               allow_paths: bool = True) -> FastAPI:
    ws = Workspace(workspace, allow_roots, allow_paths)
    app = FastAPI(title="ONTOGEN", version="0.1.0")
    app.state.workspace = ws

    @app.exception_handler(KeyError)
    async def not_found(_: Request, exc: KeyError):
        return JSONResponse({"detail": str(exc).strip("'\"")}, status_code=404)

    @app.exception_handler(NotDiscovered)
    async def not_discovered(_: Request, exc: NotDiscovered):
        return JSONResponse({"detail": str(exc), "code": "not_discovered"}, status_code=409)

    @app.exception_handler(PermissionError)
    async def forbidden(_: Request, exc: PermissionError):
        return JSONResponse({"detail": str(exc)}, status_code=403)

    @app.exception_handler(ValueError)
    async def bad_request(_: Request, exc: ValueError):
        return JSONResponse({"detail": str(exc).splitlines()[0]}, status_code=400)

    def project(name: str) -> Project:
        return ws.get(name)

    # --- projects ------------------------------------------------------------------------

    @app.get("/api/config")
    def config() -> dict[str, Any]:
        return {"allow_paths": ws.allow_paths, "targets": [*sorted(compilers.targets()), "lineage"]}

    @app.get("/api/projects")
    def projects() -> list[dict[str, Any]]:
        return ws.projects()

    @app.post("/api/projects")
    def create_project(body: NewProject) -> dict[str, Any]:
        if body.path or body.git:
            return ws.create(body.name, source=body.path, git=body.git, branch=body.branch)
        return ws.new_project(body.name, body.needs)

    @app.post("/api/projects/upload")
    async def create_from_upload(name: str = Form(...), files: list[UploadFile] = File(...)) -> dict[str, Any]:
        return ws.create(name, files=[(f.filename or "file", await f.read()) for f in files])

    @app.get("/api/projects/{name}/state")
    def project_state(name: str) -> dict[str, Any]:
        p = project(name)
        meta = p.meta()
        return {**p.summary(), "needs": meta.get("needs") or {}, "source_kind": meta.get("source_kind"),
                "git": meta.get("git"), "files": meta.get("files") or {}, "log": meta.get("log") or [],
                "findings": meta.get("findings") or [], "agent_report": meta.get("agent_report")}

    @app.put("/api/projects/{name}/needs")
    def set_needs(name: str, body: Needs) -> dict[str, Any]:
        return ws.set_needs(name, body.model_dump(exclude={"by"}), body.by or "anonymous")

    @app.post("/api/projects/{name}/plugin/path")
    def plug_path(name: str, body: PlugPath) -> dict[str, Any]:
        return ws.connect_path(name, body.path, body.by or "anonymous")

    @app.post("/api/projects/{name}/plugin/git")
    def plug_git(name: str, body: PlugGit) -> dict[str, Any]:
        return ws.connect_git(name, body.url, body.branch, body.token, body.by or "anonymous")

    @app.post("/api/projects/{name}/plugin/upload")
    async def plug_upload(name: str, files: list[UploadFile] = File(...), by: str = Form("anonymous")) -> dict[str, Any]:
        return ws.connect_upload(name, [(f.filename or "file", await f.read()) for f in files], by)

    @app.post("/api/projects/{name}/discover")
    def run_discovery(name: str, by: str = "anonymous") -> dict[str, Any]:
        return ws.discover(name, by)

    @app.post("/api/projects/{name}/rediscover")
    def rediscover(name: str) -> dict[str, Any]:
        return ws.discover(name)

    @app.get("/api/projects/{name}/overview")
    def overview(name: str) -> dict[str, Any]:
        p = project(name)
        meta, ont = p.meta(), p.ontology()
        subdomains: dict[str, int] = {}
        for c in ont.concepts.values():
            subdomains[c.subdomain or "(none)"] = subdomains.get(c.subdomain or "(none)", 0) + 1
        a = governance.assess(p.catalog(), ont)
        return {**p.summary(), "domain": ont.domain, "owner": ont.owner, "version": ont.version,
                "log": meta.get("log", []), "findings": meta.get("findings", []), "lint": ont.lint()[:50],
                "subdomains": subdomains, "governance": a.stats,
                "severity": {s: sum(f.severity == s for f in a.findings) for s in ("high", "medium", "low")}}

    # --- ontology --------------------------------------------------------------------------

    @app.get("/api/projects/{name}/ontology")
    def ontology(name: str) -> dict[str, Any]:
        ont = project(name).ontology()
        return {
            "domain": ont.domain, "owner": ont.owner,
            "concepts": [{"name": n, "label": c.label, "status": c.status.value, "confidence": c.confidence,
                          "subdomain": c.subdomain, "identity_key": c.identity_key, "definition": c.definition,
                          "definitions": c.definitions, "owner": c.owner,
                          "bindings": len(c.bindings), "properties": len(c.properties)}
                         for n, c in ont.concepts.items()],
            "relationships": [{"id": r.id, "from": r.from_, "to": r.to, "verb": r.verb, "cardinality": r.cardinality,
                               "status": r.status.value, "confidence": r.confidence, "via": r.via}
                              for r in ont.relationships],
            "metrics": [{"id": k, "label": m.label or {"en": k}, "base": m.base, "status": m.status.value,
                         "language": m.language, "expr": m.expr, "confidence": m.confidence}
                        for k, m in ont.metrics.items()],
        }

    @app.get("/api/projects/{name}/concepts/{concept}")
    def concept(name: str, concept: str) -> dict[str, Any]:
        ont = project(name).ontology()
        if concept not in ont.concepts:
            raise KeyError(f"no concept {concept}")
        c = ont.concepts[concept]
        return {
            "name": concept, **c.model_dump(mode="json", by_alias=True, exclude_none=True),
            "relationships": [{"id": r.id, "from": r.from_, "to": r.to, "verb": r.verb, "cardinality": r.cardinality,
                               "status": r.status.value, "evidence": [str(e) for e in r.evidence]}
                              for r in ont.relationships if concept in (r.from_, r.to)],
            "metrics": [{"id": k, "label": (m.label or {}).get("en", k), "status": m.status.value,
                         "language": m.language, "expr": m.expr} for k, m in ont.metrics.items() if m.base == concept],
            "constraints": [{"id": k.id, "rule": k.rule, "status": k.status.value}
                            for k in ont.constraints if k.concept == concept],
            "dimensions": [d.name for d in dimensions(ont, concept)],
            "notes": [n.model_dump(exclude_none=True) for n in ont.notes if n.about == f"concept:{concept}"],
            "page": databricks.page(ont, concept),
        }

    @app.get("/api/projects/{name}/metrics/{metric}")
    def metric(name: str, metric: str) -> dict[str, Any]:
        ont = project(name).ontology()
        if metric not in ont.metrics:
            raise KeyError(f"no metric {metric}")
        m = ont.metrics[metric]
        notes = [n.model_dump() for n in ont.notes if n.about == f"metric:{metric}"]
        return {"id": metric, **m.model_dump(mode="json", exclude_none=True), "notes": notes,
                "dimensions": [d.name for d in dimensions(ont, m.base)] if m.base in ont.concepts else []}

    @app.get("/api/projects/{name}/graph")
    def graph(name: str) -> dict[str, Any]:
        ont = project(name).ontology()
        return {"nodes": [{"id": n, "label": c.label or {"en": n}, "status": c.status.value,
                           "subdomain": c.subdomain, "metrics": sum(m.base == n for m in ont.metrics.values())}
                          for n, c in ont.concepts.items()],
                "edges": [{"from": r.from_, "to": r.to, "verb": r.verb, "cardinality": r.cardinality,
                           "status": r.status.value, "inferred": bool(r.confidence and r.confidence < 0.5)}
                          for r in ont.relationships]}

    @app.get("/api/projects/{name}/architecture")
    def architecture_view(name: str) -> dict[str, Any]:
        """The architecture in levels, platform to consumers, for the 3D view."""
        p = project(name)
        return architecture.build(p.catalog(), p.ontology(), usage.load(p.draft),
                                  [*sorted(compilers.targets()), "lineage"], p.meta().get("discovered_at"))

    # --- review ----------------------------------------------------------------------------

    @app.get("/api/projects/{name}/queue")
    def queue(name: str, subdomain: str | None = None, kind: str | None = None, limit: int = 300) -> dict[str, Any]:
        ont = project(name).ontology()
        items = [i for i in review.queue(ont, subdomain or None) if not kind or i.kind == kind]
        out = []
        for i in items[:limit]:
            entry = {"kind": i.kind, "id": i.id, "status": i.status.value, "confidence": i.confidence,
                     "impact": i.impact, "reasons": i.reasons}
            if i.kind == "metric" and i.status == Status.conflict:
                entry["alternatives"] = [a.model_dump(exclude={"evidence"}, exclude_none=True)
                                         for a in ont.metrics[i.id].alternatives]
            out.append(entry)
        return {"total": len(items), "items": out}

    @app.post("/api/projects/{name}/review")
    def review_item(name: str, body: ReviewAction) -> dict[str, Any]:
        p = project(name)
        ont = p.ontology()
        status = {"certify": Status.certified, "reject": Status.rejected, "draft": Status.draft,
                  "deprecate": Status.deprecated}.get(body.action)
        if status is None:
            raise ValueError("action must be certify, reject, deprecate or draft")
        obj = review.set_status(ont, body.item, status)
        p.save(ont, {"action": body.action, "item": body.item, "by": body.by or "anonymous"})
        return {"status": obj.status.value, "counts": p.meta().get("counts")}

    @app.post("/api/projects/{name}/review/bulk")
    def bulk(name: str, body: BulkCertify) -> dict[str, Any]:
        p = project(name)
        ont = p.ontology()
        done = review.certify_above(ont, body.threshold)
        if done:
            p.save(ont, {"action": "bulk certify", "item": f"{len(done)} items >= {body.threshold}",
                         "by": body.by or "anonymous"})
        return {"certified": done, "counts": p.meta().get("counts")}

    @app.post("/api/projects/{name}/review/resolve")
    def resolve(name: str, body: Resolve) -> dict[str, Any]:
        p = project(name)
        ont = p.ontology()
        review.resolve_conflict(ont, body.metric, body.pick, body.by, body.description)
        p.save(ont, {"action": "resolve conflict", "item": f"metric:{body.metric}", "pick": body.pick,
                     "by": body.by or "anonymous"})
        return {"metric": body.metric, "status": ont.metrics[body.metric].status.value}

    @app.get("/api/projects/{name}/audit")
    def audit(name: str) -> list[dict[str, Any]]:
        return list(reversed(project(name).meta().get("audit", [])))

    # --- governance and lineage ---------------------------------------------------------------

    @app.get("/api/projects/{name}/governance")
    def governance_report(name: str) -> dict[str, Any]:
        p = project(name)
        a = governance.assess(p.catalog(), p.ontology())
        return {"stats": a.stats, "findings": [asdict(f) for f in governance.summarized(a.findings)],
                "total": len(a.findings)}

    @app.get("/api/projects/{name}/assets")
    def assets(name: str, q: str = "", limit: int = 20, columns: bool = True, ontology: bool = False) -> list[dict[str, Any]]:
        """Assets to pick for lineage: tables, columns, BI measures, models, dashboards, and with `ontology`
        the concepts and metrics. An empty `q` lists them all (up to `limit`)."""
        p = project(name)
        cat = p.catalog()
        q = q.lower().strip()
        kinds = (AssetKind.table, AssetKind.measure, AssetKind.dashboard, AssetKind.semantic_model) +             ((AssetKind.column,) if columns else ())
        hits = [{"id": a.id, "kind": a.kind.value, "name": a.properties.get("original_name") or a.name, "layer": a.layer}
                for a in cat.assets.values() if a.kind in kinds and (q in a.id.lower() or q in a.name.lower())]
        if ontology:
            ont = p.ontology()
            hits += [{"id": f"concept:{n}", "kind": "concept", "name": n, "layer": None}
                     for n in ont.concepts if q in n.lower()]
            hits += [{"id": f"metric:{k}", "kind": "metric", "name": (m.label or {}).get("en", k), "layer": None}
                     for k, m in ont.metrics.items() if q in k.lower() or q in str((m.label or {}).get("en", "")).lower()]
        order = {"concept": 0, "metric": 1, "table": 2, "semantic_model": 3, "dashboard": 4, "measure": 5, "column": 6}
        hits.sort(key=lambda h: (order.get(h["kind"], 9), LAYER_ORDER.get(h["layer"], 3), h["id"]))
        return hits[:limit]

    @app.get("/api/projects/{name}/lineage/graph")
    def lineage_graph(name: str, asset: str, depth: int = 8, columns: bool = False) -> dict[str, Any]:
        """The lineage of an asset both ways, end to end: sources -> bronze -> silver -> gold -> BI -> concept
        -> metrics. Columns fold into their tables unless `columns`. Levels: negative upstream, positive down."""
        p = project(name)
        return lineage_view.graph(p.catalog(), p.ontology(), asset, depth, columns)

    @app.get("/api/projects/{name}/lineage")
    def lineage_walk(name: str, asset: str, direction: str = "up", depth: int = 10) -> dict[str, Any]:
        cat = project(name).catalog()
        if asset not in cat.assets:
            raise KeyError(f"no asset {asset}")
        walk = cat.upstream(asset, depth) if direction == "up" else cat.downstream(asset, depth)
        a = cat.assets[asset]

        def card(node: str, level: int) -> dict[str, Any]:
            x = cat.assets.get(node)
            return {"id": node, "level": level, "kind": x.kind.value if x else node.split(":")[0],
                    "owner": x.owner if x else None, "classification": x.classification if x else [],
                    "layer": x.layer if x else None, "description": x.description if x else None}
        edges = [{"from": e.src, "to": e.dst, "evidence": [str(v) for v in e.evidence]}
                 for e in cat.edges if e.kind in (EdgeKind.derives_from, EdgeKind.uses)
                 and (e.src == asset or e.dst == asset)]
        return {"asset": card(asset, 0) | {"sources": a.sources, "tags": a.tags, "properties": a.properties},
                "direction": direction, "nodes": [card(n, lvl) for lvl, n in walk], "edges": edges}

    # --- serving ------------------------------------------------------------------------------

    @app.post("/api/projects/{name}/ask")
    def ask(name: str, body: Ask) -> dict[str, Any]:
        p = project(name)
        ont = p.ontology()
        answer = serving.answer(ont, body.question, log_gap=body.log_gap)
        usage.record(p.draft, answer, "web app")
        if answer.status == "gap" and body.log_gap:
            p.save(ont, {"action": "knowledge gap", "item": body.question, "by": "agent"})
        return asdict(answer)

    @app.get("/api/projects/{name}/health")
    def health(name: str) -> dict[str, Any]:
        p = project(name)
        return usage.health(p.ontology(), usage.load(p.draft))

    @app.get("/api/projects/{name}/insights")
    def insights(name: str) -> list[dict[str, Any]]:
        p = project(name)
        ont, cat = p.ontology(), p.catalog()
        bound = {b.table.lower() for c in ont.concepts.values() for b in c.bindings}  # type: ignore[union-attr]
        unmodelled = sorted(((a.id.split(":", 1)[1], a.properties.get("query_count", 0))
                             for a in cat.of_kind(AssetKind.table)
                             if a.layer != "bronze" and a.id.split(":", 1)[1] not in bound and cat.columns_of(a.id)),
                            key=lambda x: -x[1])
        return usage.insights(ont, usage.load(p.draft), unmodelled)

    @app.patch("/api/projects/{name}/metrics/{metric}")
    def edit_metric(name: str, metric: str, body: MetricEdit) -> dict[str, Any]:
        p = project(name)
        ont = p.ontology()
        if metric not in ont.metrics:
            raise KeyError(f"no metric {metric}")
        m = ont.metrics[metric]
        changed = []
        if body.label is not None:
            m.label = {k: v for k, v in {**(m.label or {}), **body.label}.items() if v and v.strip()} or None
            changed.append("label")
        if body.description is not None:
            m.description = body.description.strip() or None
            changed.append("description")
        if body.synonyms is not None:
            m.synonyms = [s.strip() for s in body.synonyms if s.strip()]
            changed.append("synonyms")
        if body.owner is not None:
            m.owner = body.owner.strip() or None
            changed.append("owner")
        recertify = m.status == Status.certified and "description" in changed
        if recertify:
            m.status = Status.draft
        p.save(ont, {"action": "edit page", "item": f"metric:{metric}", "fields": changed, "by": body.by or "anonymous"})
        return {"metric": metric, "changed": changed, "status": m.status.value, "recertify": recertify}

    @app.patch("/api/projects/{name}/concepts/{concept}")
    def edit_page(name: str, concept: str, body: PageEdit) -> dict[str, Any]:
        p = project(name)
        ont = p.ontology()
        if concept not in ont.concepts:
            raise KeyError(f"no concept {concept}")
        c = ont.concepts[concept]
        changed = []
        if body.label is not None:
            c.label = {k: v for k, v in {**(c.label or {}), **body.label}.items() if v and v.strip()} or None
            changed.append("label")
        if body.definitions is not None:
            c.definitions = {k: v for k, v in {**c.definitions, **body.definitions}.items() if v and v.strip()}
            c.definition = c.definitions.get("en") or next(iter(c.definitions.values()), None)
            changed.append("definition")
        if body.synonyms is not None:
            c.synonyms = [s.strip() for s in body.synonyms if s.strip()]
            changed.append("synonyms")
        if body.owner is not None:
            c.owner = body.owner.strip() or None
            changed.append("owner")
        if body.subdomain is not None:
            c.subdomain = body.subdomain.strip() or None
            changed.append("subdomain")
        # A certified meaning that changes must be certified again.
        recertify = c.status == Status.certified and "definition" in changed
        if recertify:
            c.status = Status.draft
        p.save(ont, {"action": "edit page", "item": f"concept:{concept}", "fields": changed,
                     "by": body.by or "anonymous"})
        return {"concept": concept, "changed": changed, "status": c.status.value, "recertify": recertify}

    # --- edit anything: one item in YAML, or the whole file -----------------------------------

    @app.get("/api/projects/{name}/items")
    def list_items(name: str) -> dict[str, Any]:
        ont = project(name).ontology()
        return {s: editing.listing(ont, s) for s in editing.SECTIONS}

    @app.get("/api/projects/{name}/item")
    def get_item(name: str, section: str, id: str = "") -> dict[str, Any]:
        ont = project(name).ontology()
        data = editing.get(ont, section, id)
        return {"section": section, "id": id, "yaml": editing.to_yaml(data),
                "dependents": editing.dependents(ont, section, id)}

    @app.put("/api/projects/{name}/item")
    def put_item(name: str, body: ItemEdit) -> dict[str, Any]:
        p = project(name)
        edit = editing.put(p.ontology(), body.section, body.id, editing.parse_yaml(body.yaml), body.new_id, body.by)
        action = "create" if body.id is None else "rename" if body.new_id and body.new_id != body.id else "edit"
        p.save(edit.ontology, {"action": f"{action} {body.section}", "item": edit.key, "by": body.by or "anonymous",
                               **({"from": f"{body.section}/{body.id}"} if action == "rename" else {})})
        section, _, item_id = edit.key.partition("/")
        return {"section": section, "id": item_id, "recertify": edit.recertify, "counts": p.meta().get("counts")}

    @app.delete("/api/projects/{name}/item")
    def delete_item(name: str, section: str, id: str, cascade: bool = False, by: str = "anonymous") -> dict[str, Any]:
        p = project(name)
        ont, also = editing.delete(p.ontology(), section, id, cascade)
        p.save(ont, {"action": f"delete {section}", "item": f"{section}/{id}", "by": by,
                     **({"also": also} if also else {})})
        return {"deleted": [f"{section}/{id}", *also], "counts": p.meta().get("counts")}

    @app.get("/api/projects/{name}/source")
    def get_source(name: str) -> dict[str, Any]:
        p = project(name)
        p.ontology()  # 409 before discovery
        return {"yaml": p.draft.read_text(encoding="utf-8")}

    @app.put("/api/projects/{name}/source")
    def put_source(name: str, body: SourceEdit) -> dict[str, Any]:
        p = project(name)
        before = p.ontology()
        ont = editing.replace_all(body.yaml)
        changed, removed = editing.diff(before, ont)
        p.save(ont, {"action": "edit source", "item": f"{len(changed)} changed, {len(removed)} removed",
                     "by": body.by or "anonymous"})
        return {"changed": sorted(changed), "removed": sorted(removed), "counts": p.meta().get("counts")}

    # --- company home, domain hub, knowledge sources -------------------------------------------

    @app.get("/api/home")
    def home() -> dict[str, Any]:
        """Every project as a business domain, sized by use; company-wide coverage and contributors."""
        domains, everything, owners = [], [], Counter()
        for summary in ws.projects():
            p = project(summary["name"])
            row = {"name": p.name, "discovered": p.discovered, "published": summary["stage"].get("publish", False),
                   "counts": summary["counts"], "domain": p.name, "questions": 0, "retrieved": 0, "cited": 0}
            if p.discovered:
                ont = p.ontology()
                events = usage.recent(usage.load(p.draft))
                everything += events
                owners.update(dict(usage.contributors(ont, events, top=50)["owners"]))
                row.update(domain=ont.domain, description=ont.description, owner=ont.owner, questions=len(events),
                           retrieved=sum(map(usage.needed, events)), cited=sum(map(usage.used, events)))
            domains.append(row)
        return {"domains": domains, "coverage": usage.coverage(everything), "contributors": owners.most_common(5)}

    @app.get("/api/projects/{name}/hub")
    def hub(name: str) -> dict[str, Any]:
        p = project(name)
        ont, cat = p.ontology(), p.catalog()
        events = usage.load(p.draft)
        spokes = {k: len(v) for k, v in _spokes(p, ont, cat, events).items()}
        return {"domain": ont.domain, "description": ont.description, "owner": ont.owner, "spokes": spokes,
                "coverage": usage.coverage(events), "contributors": usage.contributors(ont, usage.recent(events)),
                "queue": [{"kind": i.kind, "id": i.id, "status": i.status.value, "impact": i.impact}
                          for i in review.queue(ont)[:8]]}

    @app.get("/api/projects/{name}/hub/{spoke}")
    def hub_list(name: str, spoke: str) -> list[dict[str, Any]]:
        p = project(name)
        lists = _spokes(p, p.ontology(), p.catalog(), usage.load(p.draft))
        if spoke not in lists:
            raise KeyError(f"no list '{spoke}'; one of {', '.join(lists)}")
        return lists[spoke]

    @app.patch("/api/projects/{name}/description")
    def set_description(name: str, body: Description) -> dict[str, Any]:
        p = project(name)
        ont = p.ontology()
        ont.description = body.description.strip() or None
        p.save(ont, {"action": "edit description", "item": "header/", "by": body.by or "anonymous"})
        return {"description": ont.description}

    @app.get("/api/projects/{name}/sources")
    def sources(name: str) -> dict[str, Any]:
        """What feeds the ontology: assets by kind and where they come from, files, the last discovery."""
        p = project(name)
        cat, meta = p.catalog(), p.meta()
        kinds = []
        for kind in AssetKind:
            assets = cat.of_kind(kind)
            if assets:
                files = {s.rsplit(":", 1)[0] if s[-1:].isdigit() else s for a in assets for s in a.sources}
                kinds.append({"kind": kind.value, "assets": len(assets), "files": len(files)})
        try:
            folder = str(ws.source_dir(p))
        except (ValueError, PermissionError):
            folder = None
        return {"source": meta.get("source"), "discovered_at": meta.get("discovered_at"), "folder": folder,
                "unrecognised": meta.get("unrecognised") or [], "layouts": meta.get("layouts") or {},
                "files": meta.get("files") or {}, "kinds": kinds, "log": meta.get("log") or [],
                "documents": sorted({a.properties.get("file") for a in cat.of_kind(AssetKind.document)} - {None})}

    def _spokes(p: Project, ont: Any, cat: Any, events: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
        """The lists around a domain, as in the ontology manager's hub."""
        def concept_row(n: str, c: Any) -> dict[str, Any]:
            return {"kind": "concept", "id": n, "label": c.label, "status": c.status.value,
                    "description": c.definition, "subdomain": c.subdomain}

        def metric_row(k: str, m: Any) -> dict[str, Any]:
            return {"kind": "metric", "id": k, "label": m.label, "status": m.status.value,
                    "description": m.description or m.expr, "base": m.base}

        bases: dict[str, list[str]] = {}
        for k, m in ont.metrics.items():
            if m.language == "sql" and m.status not in (Status.rejected, Status.conflict):
                bases.setdefault(m.base, []).append(k)
        clients: dict[str, dict[str, Any]] = {}
        for e in events:
            c = clients.setdefault(e.get("client") or "unknown", {"kind": "agent", "id": e.get("client") or "unknown",
                                                                  "questions": 0, "cited": 0})
            c["questions"] += 1
            c["cited"] += usage.used(e)
            c["last"] = e.get("at")
        return {
            "concepts": [concept_row(n, c) for n, c in ont.concepts.items()],
            "metrics": [metric_row(k, m) for k, m in ont.metrics.items()],
            "metric_views": [{"kind": "metric_view", "id": metric_view_name(ont, b), "base": b, "metrics": ms,
                              "description": f"{len(ms)} metric(s) on {b}"} for b, ms in bases.items()],
            "snippets": [{"kind": "snippet", "id": f"{n.about} {i}", "about": n.about, "description": n.text,
                          "source": n.source} for i, n in enumerate(ont.notes)],
            "agents": sorted(clients.values(), key=lambda c: -c["questions"]),
            "certified": [*(concept_row(n, c) for n, c in ont.concepts.items() if c.status == Status.certified),
                          *(metric_row(k, m) for k, m in ont.metrics.items() if m.status == Status.certified)],
            "assets": [{"kind": a.kind.value, "id": a.id, "label": None, "description": a.description,
                        "layer": a.layer} for kind in OTHER_ASSETS for a in cat.of_kind(kind)],
        }

    # --- FAQ: questions people ask about the data, answered by people who know -------------------

    @app.get("/api/projects/{name}/faq")
    def faq(name: str) -> dict[str, Any]:
        ont = project(name).ontology()
        ids = [i["id"] for i in editing.listing(ont, "faq")]
        return {"entries": [{"id": i, **f.model_dump(mode="json", exclude_none=True, exclude={"evidence"})}
                            for i, f in zip(ids, ont.faq)],
                "gaps": [{"question": g.question, "count": g.count} for g in ont.gaps if g.status == "open"],
                "items": [*(f"concept:{c}" for c in ont.concepts), *(f"metric:{m}" for m in ont.metrics)]}

    @app.post("/api/projects/{name}/faq")
    def save_faq(name: str, body: Faq) -> dict[str, Any]:
        p = project(name)
        ont = p.ontology()
        text = lambda d: {k: v.strip() for k, v in d.items() if v and v.strip()}  # noqa: E731
        data: dict[str, Any] = {"question": text(body.question), "answer": text(body.answer), "about": body.about,
                                "author": body.by or "anonymous"}
        if not data["question"] or not data["answer"]:
            raise ValueError("a FAQ entry needs a question and an answer, in at least one language")
        if body.id:  # keep who first wrote it
            data["author"] = editing.get(ont, "faq", body.id).get("author") or data["author"]
        edit = editing.put(ont, "faq", body.id, data, by=body.by)
        new = edit.ontology
        entry = new.faq[[i["id"] for i in editing.listing(new, "faq")].index(edit.key.partition("/")[2])]
        entry.status = Status.certified if body.certify else Status.draft
        if body.gap:
            for g in new.gaps:
                if g.question == body.gap:
                    g.status = "closed"
        p.save(new, {"action": "certify FAQ" if body.certify else "write FAQ", "item": edit.key,
                     "by": body.by or "anonymous"})
        return {"id": edit.key.partition("/")[2], "status": entry.status.value}

    @app.get("/api/guide")
    def guide(lang: str = "en") -> dict[str, Any]:
        path = GUIDES / f"{'fr' if lang == 'fr' else 'en'}.md"
        return {"lang": lang, "markdown": path.read_text(encoding="utf-8")}

    @app.get("/api/projects/{name}/golden")
    def golden(name: str) -> list[dict[str, Any]]:
        return [asdict(r) for r in serving.run_golden(project(name).ontology())]

    @app.get("/api/projects/{name}/gaps")
    def gaps(name: str) -> list[dict[str, Any]]:
        return [g.model_dump() for g in project(name).ontology().gaps]

    # --- publish ------------------------------------------------------------------------------

    def _compile(p: Project, target: str) -> dict[str, str]:
        if target == "lineage":
            return lineage.compile(p.catalog())
        fns = compilers.targets()
        if target not in fns:
            raise KeyError(f"no target {target}")
        return fns[target](p.ontology())

    @app.get("/api/projects/{name}/compile/{target}")
    def compile_target(name: str, target: str) -> dict[str, Any]:
        files = _compile(project(name), target)
        return {"target": target, "files": [{"path": k, "content": v, "size": len(v)} for k, v in files.items()]}

    @app.get("/api/projects/{name}/download/{target}")
    def download(name: str, target: str) -> Response:
        p = project(name)
        p.audit({"action": "publish", "item": target, "by": "download"})
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            if target == "ontology":
                zf.write(p.draft, "ontology.yaml")
                zf.write(p.catalog_file, "catalog.json")
            else:
                for path, content in _compile(p, target).items():
                    zf.writestr(path, content)
        return Response(buf.getvalue(), media_type="application/zip",
                        headers={"Content-Disposition": f'attachment; filename="{p.name}-{target}.zip"'})

    # --- the agent: Claude Code on the server, with ONTOGEN's tools ------------------------------

    def agent_allowed() -> bool:
        # The agent can clone repositories and read folders: same rule as plugging in a folder.
        return ws.allow_paths and os.environ.get("KEYSTONE_AGENT", "on").lower() not in ("off", "0", "false")

    @app.get("/api/agent")
    def agent_status() -> dict[str, Any]:
        agents = agent.agents_status()
        return {"enabled": agent_allowed(), "available": any(a["available"] for a in agents), "version": agent.version(),
                "agents": agents, "actions": list(agent.ACTIONS)}

    @app.get("/api/agent/models")
    def agent_models(agent_id: str = "claude", refresh: bool = False) -> dict[str, Any]:
        """The models the chosen agent offers on the user's plan (asked to the agent, cached)."""
        return agent.models_of(agent_id, refresh)

    @app.post("/api/agent/run")
    def agent_run(body: AgentTurn, request: Request) -> StreamingResponse:
        if not agent_allowed():
            raise PermissionError("the agent is off on this server (it runs only when the app is local, or KEYSTONE_AGENT is off)")
        if body.action and body.action not in agent.ACTIONS:
            raise ValueError(f"unknown action {body.action}")
        message = agent.instructions(body.action, body.argument or "") if body.action else body.message.strip()
        if not message:
            raise ValueError("say what the agent should do")
        app_url = str(request.base_url).rstrip("/")

        def stream():
            texts: list[str] = []
            steps: list[str] = []
            for event in agent.run(ws.root, message, app_url, body.project or None, body.session_id, body.lang,
                                   body.agent, body.model or None):
                if event["type"] == "text":
                    texts.append(event["text"])
                elif event["type"] == "tool":
                    steps.append(event["name"])
                elif event["type"] == "done" and body.action == "discover" and not event.get("is_error") and texts:
                    _save_report(body.project or body.argument or "", texts[-1], steps,
                                 f"{agent.LABELS.get(body.agent, body.agent)} (discovery agent)")
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

        return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})

    def _save_report(name: str, text: str, steps: list[str], by: str = "Claude (discovery agent)") -> None:
        """Claude's discovery report stays with the project: the Discover page shows the last one."""
        try:
            p = project(name)
        except (KeyError, ValueError):
            return
        meta = p.meta()
        meta["agent_report"] = {"at": workspace_now(), "text": text, "steps": steps, "by": by}
        p.save_meta(meta)

    # --- the page -----------------------------------------------------------------------------

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    return app


def run(workspace: str, host: str = "127.0.0.1", port: int = 8765, allow_roots: list[Path] | None = None) -> None:
    import uvicorn
    local = host in ("127.0.0.1", "localhost", "::1")
    # Reading folders on the server is only allowed locally, or inside explicitly allowed roots.
    app = create_app(workspace, allow_roots, allow_paths=local or bool(allow_roots))
    uvicorn.run(app, host=host, port=port, log_level="warning")


__all__ = ["create_app", "run"]
