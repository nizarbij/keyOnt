"""Projects on disk for the web app, following the Keystone journey:
needs -> plug in (Git repository, folder or upload) -> discover -> infer -> review -> publish.

<workspace>/<project>/
  meta.json     needs (domain, team, owner, golden questions), source, discovery log, file inventory,
                counts, audit trail of every decision, items people edited or deleted (kept on rediscovery)
  draft.yaml    the ontology under review (the Git-ready source of truth), once discovered
  catalog.json  the metadata graph, once discovered
  repo/         read-only shallow clone of a Git repository
  inputs/       files uploaded through the app
"""
from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import threading
import zipfile
from collections import Counter
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from typing import Any

from .. import discovery_agent, editing, loader, serving
from ..catalog import Catalog
from ..discovery import discover
from ..discovery.config import ProjectConfig
from ..inference import infer
from ..models import GoldenQuestion, Ontology, Status

MAX_UPLOAD_BYTES = 200_000_000
_GIT_URL = re.compile(r"^(https://[\w.@:/~+-]+|ssh://[\w.@:/~+-]+|git@[\w.-]+:[\w./~+-]+)$")
_SKIP = {".git", ".venv", "node_modules", "target", "dbt_packages", "__pycache__"}
FILE_TYPES = {
    ".sql": "SQL", ".yml": "YAML", ".yaml": "YAML", ".json": "JSON", ".jsonl": "JSON", ".csv": "CSV", ".tsv": "CSV",
    ".xlsx": "Excel", ".xlsm": "Excel", ".tmdl": "Power BI", ".bim": "Power BI", ".md": "Docs", ".py": "Python",
    ".ipynb": "Notebooks",
}


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def safe_name(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "-", name.strip()).strip("-").lower()
    if not cleaned:
        raise ValueError("project name must contain letters or digits")
    return cleaned[:60]


def inventory(root: Path) -> dict[str, int]:
    """Files by type, for the Discover step ("what did the team give us?")."""
    out: Counter = Counter()
    for p in root.rglob("*"):
        if p.is_file() and not any(part in _SKIP for part in p.relative_to(root).parts):
            out[FILE_TYPES.get(p.suffix.lower(), "Other")] += 1
    return dict(out.most_common())


class NotDiscovered(LookupError):
    """The project exists (needs, source) but discovery has not run yet."""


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
    repo = property(lambda self: self.dir / "repo")
    discovered = property(lambda self: self.draft.exists())

    def meta(self) -> dict[str, Any]:
        return json.loads(self.meta_file.read_text(encoding="utf-8")) if self.meta_file.exists() else {}

    def save_meta(self, meta: dict[str, Any]) -> None:
        self.meta_file.write_text(json.dumps(meta, indent=1, default=str), encoding="utf-8")

    def _cached(self, path: Path, load):
        if not path.exists():
            raise NotDiscovered(f"project {self.name} has not been discovered yet")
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

    def audit(self, action: dict[str, Any]) -> None:
        meta = self.meta()
        meta.setdefault("audit", []).append({"at": now(), **action})
        self.save_meta(meta)

    def save(self, ont: Ontology, action: dict[str, Any]) -> None:
        """Persist a person's decision or edit, append it to the audit trail, and remember what changed."""
        with self._lock:
            changed, removed = editing.diff(self.ontology(), ont)
            loader.save(ont, self.draft, header="")
            meta = self.meta()
            edited, deleted = set(meta.get("edited", [])), set(meta.get("deleted", []))
            meta["edited"] = sorted((edited | changed) - removed)
            meta["deleted"] = sorted((deleted | removed) - changed)
            meta.setdefault("audit", []).append({"at": now(), **action})
            meta["counts"] = counts(ont)
            self.save_meta(meta)

    def summary(self) -> dict[str, Any]:
        meta = self.meta()
        return {"name": self.name, "source": meta.get("source"), "discovered_at": meta.get("discovered_at"),
                "counts": meta.get("counts", {}), "stage": self.stage(meta)}

    def stage(self, meta: dict[str, Any] | None = None) -> dict[str, bool]:
        meta = meta if meta is not None else self.meta()
        counts_ = meta.get("counts", {})
        return {"needs": bool((meta.get("needs") or {}).get("questions") or (meta.get("needs") or {}).get("domain")),
                "plugin": bool(meta.get("source")), "discover": self.discovered, "infer": self.discovered,
                "review": bool(counts_.get("certified")), "publish": any(a.get("action") == "publish"
                                                                          for a in meta.get("audit", []))}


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
                if p.is_dir() and ((p / "meta.json").exists() or (p / "draft.yaml").exists())]

    def get(self, name: str) -> Project:
        path = self.root / safe_name(name)
        if not ((path / "meta.json").exists() or (path / "draft.yaml").exists()):
            raise KeyError(f"no project {name}")
        return self._projects.setdefault(path.name, Project(path))

    # --- step 1: needs --------------------------------------------------------------------------

    def new_project(self, name: str, needs: dict[str, Any] | None = None, by: str = "keystone") -> dict[str, Any]:
        pdir = self.root / safe_name(name)
        if (pdir / "meta.json").exists():
            raise ValueError(f"a project named {pdir.name} already exists")
        pdir.mkdir(parents=True)
        meta = {"name": pdir.name, "created_at": now(), "needs": needs or {},
                "audit": [{"at": now(), "action": "create project", "by": by, "item": pdir.name}]}
        (pdir / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
        return self.get(pdir.name).summary()

    def set_needs(self, name: str, needs: dict[str, Any], by: str) -> dict[str, Any]:
        """Save the business needs; once discovered, the ontology's domain, owner and golden questions follow."""
        project = self.get(name)
        questions = [q for q in needs.get("questions", []) if (q.get("ask") or "").strip()]
        needs = {**needs, "questions": questions}
        meta = project.meta()
        previous = meta.get("needs") or {}
        meta["needs"] = needs
        project.save_meta(meta)
        if project.discovered:
            ont = project.ontology()
            _apply_needs(ont, needs, previous)
            project.save(ont, {"action": "edit needs", "item": f"{len(questions)} golden questions", "by": by})
        else:
            project.audit({"action": "edit needs", "item": f"{len(questions)} golden questions", "by": by})
        return project.summary()

    # --- step 2: plug in -------------------------------------------------------------------------

    def check_path(self, source: str) -> Path:
        if not self.allow_paths:
            raise PermissionError("reading server paths is disabled here: use a Git repository or upload files")
        path = Path(source).expanduser().resolve()
        if not path.is_dir():
            raise ValueError(f"{source} is not a folder on the server")
        if self.allow_roots and not any(path == r or r in path.parents for r in self.allow_roots):
            raise PermissionError(f"{source} is outside the folders this server may read")
        return path

    def connect_path(self, name: str, source: str, by: str) -> dict[str, Any]:
        project = self.get(name)
        path = self.check_path(source)
        meta = project.meta()
        meta.update(source=str(path), source_kind="folder", source_path=str(path), files=inventory(path))
        project.save_meta(meta)
        project.audit({"action": "plug in", "item": str(path), "by": by})
        return project.summary()

    def connect_git(self, name: str, url: str, branch: str | None, token: str | None, by: str) -> dict[str, Any]:
        """Read-only shallow clone. A token is used for this clone only: never stored, never in the URL."""
        project = self.get(name)
        url = url.strip()
        if not _GIT_URL.match(url) or url.startswith("-"):
            raise ValueError("give an https:// or ssh Git URL")
        if branch and not re.fullmatch(r"[\w./-]+", branch):
            raise ValueError("invalid branch name")
        target = project.repo
        # Layout mappings the discovery agent saved in the clone survive a new clone of the repository.
        mapped = (target / "keystone.layouts.yml").read_text(encoding="utf-8") if (target / "keystone.layouts.yml").exists() else None
        if target.exists():
            shutil.rmtree(target, onerror=_force_remove)
        cmd = ["git"]
        if token:
            basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
            cmd += ["-c", f"http.extraHeader=Authorization: Basic {basic}"]
        cmd += ["clone", "--depth", "1", "--single-branch", "--no-tags", "-c", "core.longpaths=true"]
        if branch:
            cmd += ["--branch", branch]
        cmd += ["--", url, str(target)]
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
        try:
            done = subprocess.run(cmd, capture_output=True, text=True, timeout=600, env=env)
        except FileNotFoundError as exc:
            raise ValueError("git is not installed on this server") from exc
        except subprocess.TimeoutExpired as exc:
            raise ValueError("cloning took more than 10 minutes") from exc
        if done.returncode != 0:
            message = (done.stderr or done.stdout).strip().splitlines()
            raise ValueError(f"git clone failed: {message[-1] if message else done.returncode}".replace(token or "\0", "***"))
        if mapped and not (target / "keystone.layouts.yml").exists():
            (target / "keystone.layouts.yml").write_text(mapped, encoding="utf-8")
        meta = project.meta()
        meta.update(source=f"{url}" + (f" ({branch})" if branch else ""), source_kind="git", source_path=None,
                    git={"url": url, "branch": branch}, files=inventory(target))
        project.save_meta(meta)
        project.audit({"action": "plug in", "item": meta["source"], "by": by})
        return project.summary()

    def connect_upload(self, name: str, files: list[tuple[str, bytes]], by: str) -> dict[str, Any]:
        project = self.get(name)
        target = project.inputs
        if target.exists():
            shutil.rmtree(target)
        target.mkdir()
        total = 0
        for filename, data in files:
            total += len(data)
            if total > MAX_UPLOAD_BYTES:
                raise ValueError("upload larger than 200 MB")
            base = Path(filename).name
            if base.lower().endswith(".zip"):
                _extract(data, target)
            elif base:
                (target / base).write_bytes(data)
        if not any(target.rglob("*")):
            raise ValueError("upload at least one file")
        meta = project.meta()
        meta.update(source=f"upload ({len(files)} files)", source_kind="upload", source_path=None,
                    files=inventory(target))
        project.save_meta(meta)
        project.audit({"action": "plug in", "item": meta["source"], "by": by})
        return project.summary()

    # --- steps 3-4: discover and infer -------------------------------------------------------------

    def source_dir(self, project: Project) -> Path:
        meta = project.meta()
        kind = meta.get("source_kind")
        if kind == "git":
            return project.repo
        if kind == "upload":
            return project.inputs
        if meta.get("source_path"):
            return self.check_path(meta["source_path"])
        raise ValueError("plug in a source first: a Git repository, a folder or uploaded files")

    def discover(self, name: str, by: str = "keystone") -> dict[str, Any]:
        project = self.get(name)
        target = self.source_dir(project)
        meta = project.meta()
        # The app's own folders (a clone, uploads) are named after their role: use the project's name.
        config = ProjectConfig.load(target, project.name if target in (project.repo, project.inputs) else None)
        d = discover(target, config)
        result = infer(d, config)
        ont = result.ontology
        if project.discovered:  # rediscovery: what people decided or edited wins over the new draft
            ont, kept = editing.carry_over(ont, project.ontology(), set(meta.get("edited", [])),
                                           set(meta.get("deleted", [])))
            d.log += kept
        _apply_needs(ont, meta.get("needs") or {})
        loader.save(ont, project.draft)
        d.catalog.save(project.catalog_file)
        meta.update(unrecognised=discovery_agent.report(d),
                    layouts={sig: lay.model_dump(exclude_none=True) for sig, lay in config.layouts.items()})
        meta.update(discovered_at=now(), log=d.log, findings=result.findings, counts=counts(ont),
                    files=inventory(target))
        meta.setdefault("audit", []).append({"at": now(), "action": "discover", "by": by, "item": meta.get("source")})
        project.save_meta(meta)
        self._projects.pop(project.name, None)
        return self.get(project.name).summary()

    rediscover = discover

    # --- one call: the CLI and tests connect and discover in a single step -------------------------

    def create(self, name: str, source: str | None = None, files: list[tuple[str, bytes]] | None = None,
               git: str | None = None, branch: str | None = None, by: str = "keystone") -> dict[str, Any]:
        pname = safe_name(name)
        if not (self.root / pname / "meta.json").exists():
            self.new_project(pname, by=by)
        if git:
            self.connect_git(pname, git, branch, None, by)
        elif source:
            self.connect_path(pname, source, by)
        else:
            self.connect_upload(pname, files or [], by)
        return self.discover(pname, by)


def _apply_needs(ont: Ontology, needs: dict[str, Any], previous: dict[str, Any] | None = None) -> None:
    """Business needs drive the ontology: domain, owner and the golden questions it must answer.

    Only questions that came from the needs step can be removed here: questions from the
    project's keystone.yml or from Snowflake verified queries are never touched.
    """
    if needs.get("domain"):
        ont.domain = re.sub(r"\W+", "_", needs["domain"].strip().lower()).strip("_") or ont.domain
    if needs.get("owner"):
        ont.owner = needs["owner"].strip()
    asks = lambda n: {(q.get("ask") or "").strip().lower() for q in (n or {}).get("questions") or []} - {""}  # noqa: E731
    removed = asks(previous) - asks(needs)
    ont.golden_questions = [q for q in ont.golden_questions if q.ask.lower() not in removed]
    asked = {q.ask.lower() for q in ont.golden_questions}
    for q in needs.get("questions") or []:
        ask = (q.get("ask") or "").strip()
        if ask and ask.lower() not in asked:
            ont.golden_questions.append(GoldenQuestion(ask=ask, expect_metric=q.get("expect_metric") or None))
            asked.add(ask.lower())


def _force_remove(func, path, _exc) -> None:
    """Git marks pack files read-only on Windows: make them writable, then remove."""
    os.chmod(path, 0o700)
    func(path)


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
