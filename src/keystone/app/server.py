"""Keystone web app: connect a project, review the ontology, govern, trace lineage, ask, publish.

A thin HTTP layer over the same functions as the CLI and the MCP server, so all three agree.
Run: `keystone app` (http://127.0.0.1:8765). Needs `pip install "keystone-ontology[app]"`.
"""
from __future__ import annotations

import io
import zipfile
from dataclasses import asdict
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .. import compilers, governance, review, serving
from ..catalog import AssetKind, EdgeKind
from ..compilers import databricks, lineage
from ..models import Status
from ..semantic import dimensions
from .workspace import Project, Workspace

STATIC = Path(__file__).parent / "static"


class NewProject(BaseModel):
    name: str
    path: str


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


def _item(kind: str, item_id: str, obj: Any) -> dict[str, Any]:
    return {"kind": kind, "id": item_id, "status": obj.status.value, "confidence": obj.confidence}


def create_app(workspace: str | Path = "keystone-workspace", allow_roots: list[Path] | None = None,
               allow_paths: bool = True) -> FastAPI:
    ws = Workspace(workspace, allow_roots, allow_paths)
    app = FastAPI(title="Keystone", version="0.1.0")
    app.state.workspace = ws

    @app.exception_handler(KeyError)
    async def not_found(_: Request, exc: KeyError):
        return JSONResponse({"detail": str(exc).strip("'\"")}, status_code=404)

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
    def create_from_path(body: NewProject) -> dict[str, Any]:
        return ws.create(body.name, source=body.path)

    @app.post("/api/projects/upload")
    async def create_from_upload(name: str = Form(...), files: list[UploadFile] = File(...)) -> dict[str, Any]:
        return ws.create(name, files=[(f.filename or "file", await f.read()) for f in files])

    @app.post("/api/projects/{name}/rediscover")
    def rediscover(name: str) -> dict[str, Any]:
        return ws.rediscover(name)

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
            "concepts": [{"name": n, "label": c.label, "status": c.status.value, "confidence": c.confidence,
                          "subdomain": c.subdomain, "identity_key": c.identity_key, "definition": c.definition,
                          "bindings": len(c.bindings), "properties": len(c.properties)}
                         for n, c in ont.concepts.items()],
            "relationships": [{"id": r.id, "from": r.from_, "to": r.to, "verb": r.verb, "cardinality": r.cardinality,
                               "status": r.status.value, "confidence": r.confidence, "via": r.via}
                              for r in ont.relationships],
            "metrics": [{"id": k, "label": (m.label or {}).get("en", k), "base": m.base, "status": m.status.value,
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
        return {"nodes": [{"id": n, "label": (c.label or {}).get("en", n), "status": c.status.value,
                           "subdomain": c.subdomain, "metrics": sum(m.base == n for m in ont.metrics.values())}
                          for n, c in ont.concepts.items()],
                "edges": [{"from": r.from_, "to": r.to, "verb": r.verb, "cardinality": r.cardinality,
                           "status": r.status.value, "inferred": bool(r.confidence and r.confidence < 0.5)}
                          for r in ont.relationships]}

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
        status = {"certify": Status.certified, "reject": Status.rejected, "draft": Status.draft}.get(body.action)
        if status is None:
            raise ValueError("action must be certify, reject or draft")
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
    def assets(name: str, q: str = "", limit: int = 20) -> list[dict[str, Any]]:
        cat = project(name).catalog()
        q = q.lower().strip()
        kinds = (AssetKind.table, AssetKind.column, AssetKind.measure, AssetKind.dashboard, AssetKind.semantic_model)
        hits = [a for a in cat.assets.values() if a.kind in kinds and q in a.id.lower()]
        hits.sort(key=lambda a: (a.kind != AssetKind.table, len(a.id)))
        return [{"id": a.id, "kind": a.kind.value, "name": a.name} for a in hits[:limit]]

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
        if answer.status == "gap" and body.log_gap:
            p.save(ont, {"action": "knowledge gap", "item": body.question, "by": "agent"})
        return asdict(answer)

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
