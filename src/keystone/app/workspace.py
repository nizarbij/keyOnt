"""Projects on disk for the web app: one folder per connected customer project.

<workspace>/<project>/
  meta.json     source, discovery log and findings, counts, audit trail of review decisions
  draft.yaml    the ontology under review (the Git-ready source of truth)
  catalog.json  the metadata graph
  inputs/       files uploaded through the app (exports, dictionaries, models)
"""
from __future__ import annotations

import json
import re
import shutil
import threading
import zipfile
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from typing import Any

from .. import loader, serving
from ..catalog import Catalog
from ..discovery import discover
from ..inference import infer
from ..models import Ontology, Status

MAX_UPLOAD_BYTES = 200_000_000


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def safe_name(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "-", name.strip()).strip("-").lower()
    if not cleaned:
        raise ValueError("project name must contain letters or digits")
    return cleaned[:60]


class Project:
    def __init__(self, path: Path):
        self.dir = path
        self.name = path.name
        self._lock = threading.Lock()
        self._cache: dict[str, tuple[float, Any]] = {}

    draft = property(lambda self: self.dir / "draft.yaml")
    catalog_file = property(lambda self: self.dir / "catalog.json")
    meta_file = property(lambda self: self.dir / "meta.json")
    inputs = property(lambda self: self.dir / "inputs")

    def meta(self) -> dict[str, Any]:
        return json.loads(self.meta_file.read_text(encoding="utf-8")) if self.meta_file.exists() else {}

    def save_meta(self, meta: dict[str, Any]) -> None:
        self.meta_file.write_text(json.dumps(meta, indent=1, default=str), encoding="utf-8")

    def _cached(self, path: Path, load):
        mtime = path.stat().st_mtime
        hit = self._cache.get(str(path))
        if hit and hit[0] == mtime:
            return hit[1]
        value = load(path)
        self._cache[str(path)] = (mtime, value)
        return value

    def ontology(self) -> Ontology:
        # Parsed once per file version; a deep copy each time, since review actions mutate it.
        return self._cached(self.draft, loader.load).model_copy(deep=True)

    def catalog(self) -> Catalog:
        return self._cached(self.catalog_file, Catalog.load)

    def save(self, ont: Ontology, action: dict[str, Any]) -> None:
        """Persist a review decision and append it to the audit trail."""
        with self._lock:
            loader.save(ont, self.draft, header="")
            meta = self.meta()
            meta.setdefault("audit", []).append({"at": now(), **action})
            meta["counts"] = counts(ont)
            self.save_meta(meta)

    def summary(self) -> dict[str, Any]:
        meta = self.meta()
        return {"name": self.name, "source": meta.get("source"), "discovered_at": meta.get("discovered_at"),
                "counts": meta.get("counts", {})}


def counts(ont: Ontology) -> dict[str, Any]:
    items = [*ont.concepts.values(), *ont.relationships, *ont.metrics.values(), *ont.constraints]
    certified = sum(i.status == Status.certified for i in items)
    golden = serving.run_golden(ont)
    return {
        "concepts": len(ont.concepts), "relationships": len(ont.relationships), "metrics": len(ont.metrics),
        "constraints": len(ont.constraints),
        "conflicts": sum(m.status == Status.conflict for m in ont.metrics.values()),
        "certified": certified, "items": len(items),
        "golden_pass": sum(r.outcome == "pass" for r in golden), "golden_total": len(golden),
        "gaps": sum(g.status == "open" for g in ont.gaps),
    }


class Workspace:
    def __init__(self, root: str | Path, allow_roots: list[Path] | None = None, allow_paths: bool = True):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.allow_roots = [Path(r).resolve() for r in allow_roots or []]
        self.allow_paths = allow_paths
        self._projects: dict[str, Project] = {}

    def projects(self) -> list[dict[str, Any]]:
        return [self.get(p.name).summary() for p in sorted(self.root.iterdir())
                if p.is_dir() and (p / "draft.yaml").exists()]

    def get(self, name: str) -> Project:
        path = self.root / safe_name(name)
        if not (path / "draft.yaml").exists():
            raise KeyError(f"no project {name}")
        return self._projects.setdefault(path.name, Project(path))

    def check_path(self, source: str) -> Path:
        if not self.allow_paths:
            raise PermissionError("reading server paths is disabled here: upload the files instead")
        path = Path(source).expanduser().resolve()
        if not path.is_dir():
            raise ValueError(f"{source} is not a folder on the server")
        if self.allow_roots and not any(path == r or r in path.parents for r in self.allow_roots):
            raise PermissionError(f"{source} is outside the folders this server may read")
        return path

    def create(self, name: str, source: str | None = None,
               files: list[tuple[str, bytes]] | None = None) -> dict[str, Any]:
        """Connect a project: discover a server folder, or uploaded files (zip archives are extracted)."""
        pdir = self.root / safe_name(name)
        pdir.mkdir(parents=True, exist_ok=True)
        if source:
            target = self.check_path(source)
            origin = str(target)
        else:
            target = pdir / "inputs"
            if target.exists():
                shutil.rmtree(target)
            target.mkdir()
            total = 0
            for filename, data in files or []:
                total += len(data)
                if total > MAX_UPLOAD_BYTES:
                    raise ValueError("upload larger than 200 MB")
                base = Path(filename).name
                if base.lower().endswith(".zip"):
                    _extract(data, target)
                elif base:
                    (target / base).write_bytes(data)
            if not any(target.rglob("*")):
                raise ValueError("give a folder path or upload at least one file")
            origin = f"upload ({len(files or [])} files)"
        return self._run(pdir, target, origin)

    def rediscover(self, name: str) -> dict[str, Any]:
        project = self.get(name)
        meta = project.meta()
        source = meta.get("source_path")
        target = self.check_path(source) if source else project.inputs
        return self._run(project.dir, target, meta.get("source", str(target)), keep_audit=meta.get("audit", []))

    def _run(self, pdir: Path, target: Path, origin: str, keep_audit: list | None = None) -> dict[str, Any]:
        d = discover(target)
        result = infer(d)
        loader.save(result.ontology, pdir / "draft.yaml")
        d.catalog.save(pdir / "catalog.json")
        meta = {"name": pdir.name, "source": origin,
                "source_path": str(target) if target.name != "inputs" else None,
                "discovered_at": now(), "log": d.log, "findings": result.findings,
                "counts": counts(result.ontology),
                "audit": [*(keep_audit or []), {"at": now(), "action": "discover", "by": "keystone", "item": origin}]}
        (pdir / "meta.json").write_text(json.dumps(meta, indent=1, default=str), encoding="utf-8")
        self._projects.pop(pdir.name, None)
        return self.get(pdir.name).summary()


def _extract(data: bytes, target: Path) -> None:
    """Extract a zip safely: no absolute paths, no '..'."""
    with zipfile.ZipFile(BytesIO(data)) as zf:
        for info in zf.infolist():
            rel = Path(info.filename)
            if info.is_dir() or rel.is_absolute() or ".." in rel.parts:
                continue
            out = target / rel
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(zf.read(info))
