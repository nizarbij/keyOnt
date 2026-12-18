"""Read-only discovery: turn a customer project into a metadata graph (`Catalog`).

Inputs are recognised by content, not by name, so the plug-in works on any repository
layout. Order matters: catalogs first (they own fully qualified names), then code, then
BI models, then business files (CSV, Excel, JSON, YAML: inventories, lineage mappings,
glossaries, query logs), which resolve their short names against what came before.
A reader that fails on one file is logged and skipped; it never stops discovery.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from ..catalog import AssetKind, Catalog, EdgeKind, fqn
from ..models import Evidence
from ..naming import LAYER_RANK
from .config import ProjectConfig
from .dbt import read_dbt
from .ddl import read_ddl
from .dictionary import read_access, read_access_matrix, read_glossary, read_inventory, read_lineage_mapping, read_tables
from .metric_views import read_metric_views
from .platform import read_platform
from .powerbi import read_powerbi
from .query_history import read_query_rows
from .snowflake import read_snowflake
from .tabular import TABULAR, MissingDependency, RecordSet, classify, norm, records
from . import access
from . import layouts as _layouts
from .documents import DOCUMENTS, is_document, read_documents
from .unity_catalog import looks_like_export, read_export_file

__all__ = ["Discovery", "ProjectConfig", "discover"]

_MAX_BYTES = 50_000_000
# Folders of BI report layouts, not metadata: thousands of visual JSON files.
_SKIP_DIRS = (".Report", "StaticResources", ".pbi", "node_modules")
_SKIP_FILES = {"model.bim", "definition.pbir", "report.json", ".platform", "package.json", "package-lock.json",
               "tsconfig.json", "keystone.yml", "keystone.yaml", "keystone.layouts.yml", "dbt_project.yml", "profiles.yml", "packages.yml"}


@dataclass
class Discovery:
    root: Path
    config: ProjectConfig
    catalog: Catalog
    log: list[str] = field(default_factory=list)
    # Layouts no reader recognised and no saved mapping covers: signature -> files, headers, samples
    unrecognised: dict[str, dict[str, Any]] = field(default_factory=dict)


def _files(root: Path, suffixes: tuple[str, ...], exclude: tuple[str, ...]) -> list[Path]:
    return sorted(p for p in root.rglob("*") if p.suffix.lower() in suffixes and p.is_file()
                  and not any(part in exclude for part in p.relative_to(root).parts))


def _safe(log: Callable[[str], None], label: str, fn: Callable[[], Any], default: Any = None) -> Any:
    try:
        return fn()
    except Exception as exc:  # a malformed customer file must not stop discovery
        log(f"! {label}: skipped ({type(exc).__name__}: {str(exc)[:160]})")
        return default


def discover(root: str | Path, config: ProjectConfig | None = None) -> Discovery:
    root = Path(root)
    config = config or ProjectConfig.load(root)
    exclude = tuple(config.exclude)
    cat = Catalog()
    out = Discovery(root, config, cat)
    log = out.log.append

    for path in _files(root, (".json",), exclude):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError, OSError):
            continue
        if looks_like_export(data):
            n = _safe(log, path.name, lambda: read_export_file(path, root, cat), 0)
            log(f"Unity Catalog / SQL catalog export {path.name}: {n} tables, "
                f"{len(data.get('table_lineage', []))} lineage links, {len(data.get('column_tags', []))} column tags")

    n = _safe(log, "dbt", lambda: read_dbt(root, cat, config.catalog, exclude, out.log), 0)
    if n:
        tests = len(cat.of_kind(AssetKind.test))
        log(f"dbt: {n} models, {tests} tests, {len(cat.edges_of(EdgeKind.derives_from))} lineage links")

    default_db = config.catalog or (re.sub(r"\W+", "_", config.name.lower()) if config.name else None)
    files, n = _safe(log, "SQL DDL", lambda: read_ddl(root, cat, default_db, exclude), (0, 0))
    if files:
        log(f"SQL DDL: {files} files, {n} tables")

    found, n, q = _safe(log, "Snowflake", lambda: read_snowflake(root, cat, default_db, exclude), (0, 0, 0))
    if found:
        log(f"Snowflake semantic models and views: {found}, {n} metrics, {q} verified questions")

    views, n = _safe(log, "metric views", lambda: read_metric_views(root, cat, exclude), (0, 0))
    if views:
        log(f"Databricks metric views: {views} views, {n} measures")

    n = _safe(log, "Power BI", lambda: read_powerbi(root, cat, exclude), 0)
    if n:
        rels = sum(1 for e in cat.edges_of(EdgeKind.references) for ev in e.evidence if "Power BI" in (ev.detail or ""))
        log(f"Power BI: {len(cat.of_kind(AssetKind.semantic_model))} model(s), {n} measures, {rels} relationships")

    counts, platform_files = _safe(log, "platform", lambda: read_platform(root, cat, exclude), ({}, set()))
    if counts:
        cats: dict[str, int] = {}
        for a in cat.of_kind(AssetKind.platform):
            cats[a.properties["category"]] = cats.get(a.properties["category"], 0) + 1
        log(f"Platform: {sum(counts.values())} items from {len(platform_files)} files ("
            + ", ".join(f"{k} {v}" for k, v in counts.most_common()) + "); by category: "
            + ", ".join(f"{k} {v}" for k, v in sorted(cats.items(), key=lambda kv: -kv[1])))

    _business_files(root, cat, config, exclude, log, out.unrecognised, platform_files)

    docs = [(p, p.relative_to(root).as_posix()) for p in _files(root, DOCUMENTS, exclude)
            if is_document(p) and _visible(p.relative_to(root)) and p.stat().st_size <= 5_000_000
            and not (p.suffix.lower() == ".txt" and _tabular_text(p))]
    d, n = _safe(log, "documents", lambda: read_documents(docs, cat), (0, 0))
    if d:
        log(f"Documents: {d} files, {n} passages kept as knowledge snippets")

    if n := _match_bi_tables(cat):
        log(f"Power BI: {n} tables matched by name to warehouse tables (lineage by name, not by query)")
    access.link_containers(cat)
    roles = [a for a in cat.of_kind(AssetKind.policy) if a.properties.get("type") == "access_role"]
    if roles:
        grants = sum(len(cat.edges_from(r.id, EdgeKind.secures)) for r in roles)
        rules = sum(a.properties.get("type") != "access_role" for a in cat.of_kind(AssetKind.policy))
        log(f"Access: {len(roles)} principals (groups, users, identities), {grants} grants, {rules} masks and row filters")

    for name in config.pii_columns:
        for asset in cat.of_kind(AssetKind.column):
            if asset.name == name.lower() and "PII" not in asset.classification:
                asset.classification.append("PII")

    tables = cat.of_kind(AssetKind.table)
    cols = cat.of_kind(AssetKind.column)
    log(f"Metadata graph: {len(cat.assets)} assets ({len(tables)} tables, {len(cols)} columns), "
        f"{len(cat.edges)} edges")
    return out


def _flat(name: str) -> str:
    return "".join(ch for ch in name.lower() if ch.isalnum())


def _match_bi_tables(cat: Catalog) -> int:
    """A Power BI table with no known source (imported from files, or a query ONTOGEN cannot follow)
    derives from the warehouse table with the same name: DimCustomer from gold.dim_customer."""
    tables = cat.of_kind(AssetKind.table)
    warehouse: dict[str, list] = {}
    for t in tables:
        if not t.id.startswith("table:powerbi."):
            warehouse.setdefault(_flat(t.name), []).append(t)
    n = 0
    for t in tables:
        if not t.id.startswith("table:powerbi.") or cat.edges_from(t.id, EdgeKind.derives_from):
            continue
        candidates = sorted(warehouse.get(_flat(t.name), []), key=lambda a: (LAYER_RANK.get(a.layer, 3), a.id))
        if candidates:
            cat.link(t.id, candidates[0].id, EdgeKind.derives_from,
                     Evidence(source="keystone", detail=f"same table name as {fqn(candidates[0].id)}"), matched_by="name")
            n += 1
    return n


def _visible(rel: Path) -> bool:
    """Hidden folders hold tooling (.github workflows, .vscode), and report folders hold layouts."""
    return not any(p.endswith(_SKIP_DIRS) or p.startswith(".") for p in rel.parts[:-1])


def _tabular_text(path: Path) -> bool:
    """A .txt that is really a delimited export (read as tabular data, not as a document)."""
    with path.open(encoding="utf-8", errors="replace") as f:
        first = f.readline()
    return "\t" in first or first.count(";") >= 2 or first.count(",") >= 3


def _extract_of(rs: RecordSet, tables_of: dict[str, set[str]]) -> str | None:
    """The table whose rows these are: most of the file's headers are that table's columns."""
    headers = {norm(h) for h in rs.headers if str(h).strip()}
    hits: dict[str, int] = {}
    for h in headers:
        for t in tables_of.get(h, ()):
            hits[t] = hits.get(t, 0) + 1
    best = max(hits.items(), key=lambda kv: kv[1], default=None)
    return best[0] if best and best[1] >= max(2, 0.8 * len(headers)) else None


def _business_files(root: Path, cat: Catalog, config: ProjectConfig, exclude: tuple[str, ...],
                    log: Callable[[str], None], unrecognised: dict[str, dict[str, Any]] | None = None,
                    platform_files: set[str] = frozenset()) -> None:
    """CSV, TSV, Excel, JSON, JSON Lines and YAML: inventories, lineage mappings, glossaries, query logs."""
    found: dict[str, list[tuple[str, RecordSet]]] = {}
    unknown: list[tuple[str, RecordSet]] = []
    extracts: list[str] = []
    tables_of: dict[str, set[str]] = {}  # column name -> tables, to recognise data extracts
    for col in cat.of_kind(AssetKind.column):
        tables_of.setdefault(col.name, set()).add(col.parent or "")
    for path in _files(root, TABULAR, exclude):
        rel = path.relative_to(root)
        # Hidden folders hold tooling (.github workflows, .vscode), not business metadata.
        if path.name in _SKIP_FILES or rel.as_posix() in platform_files or any(p.endswith(_SKIP_DIRS) or p.startswith(".") for p in rel.parts[:-1]):
            continue
        if path.stat().st_size > _MAX_BYTES:
            log(f"! {rel.as_posix()}: larger than {_MAX_BYTES // 1_000_000} MB, skipped")
            continue
        try:
            for rs in records(path):
                kind = classify(rs) if rs.rows else None
                if kind:
                    found.setdefault(kind, []).append((rel.as_posix(), rs))
                elif rs.rows and len(rs.headers) >= 2:
                    if table := _extract_of(rs, tables_of):  # rows of a known table: data, not metadata
                        extracts.append(f"{rel.as_posix()} ({fqn(table)})")
                    else:
                        unknown.append((rel.as_posix(), rs))
        except MissingDependency as exc:
            log(f"! {exc}")
        except Exception as exc:  # unreadable file: report and go on
            log(f"! {rel.as_posix()}: unreadable ({type(exc).__name__}: {str(exc)[:120]})")

    # The project's own layouts: a saved mapping turns them into a standard kind; the rest is reported.
    applied: dict[str, int] = {}
    for rel, rs in unknown:
        sig = _layouts.signature(rs)
        layout = config.layouts.get(sig)
        if layout is None:
            if unrecognised is not None:
                entry = unrecognised.setdefault(sig, {"headers": rs.headers, "files": [], "samples": _layouts.sample(rs),
                                                      "record_sets": []})
                entry["files"].append(rel + (rs.name[rs.name.index("#"):] if "#" in rs.name else ""))
                entry["record_sets"].append((rel, rs))
            continue
        applied[sig] = applied.get(sig, 0) + 1
        if layout.kind != "ignore":
            found.setdefault(layout.kind, []).append((rel, _layouts.apply(rs, layout)))
    if extracts:
        log(f"Data files: {len(extracts)} hold rows of known tables, skipped (ONTOGEN reads metadata, "
            f"never data): " + ", ".join(extracts[:5]) + (" ..." if len(extracts) > 5 else ""))
    if applied:
        log(f"Project layouts (keystone.layouts.yml): {len(applied)} applied to {sum(applied.values())} record sets")
    if unrecognised:
        log(f"! {len(unrecognised)} layout(s) in {sum(len(u['files']) for u in unrecognised.values())} file(s) "
            f"not recognised: map them with the discovery agent (Claude in the app, or Copilot) or in keystone.layouts.yml")

    # Only files that actually yield metadata are reported: headers alone can look alike.
    # Table catalogues first: lineage sheets and access matrices then find the tables they name.
    db = config.catalog or (re.sub(r"\W+", "_", config.name.lower()) if config.name else None)
    for rel, rs in found.get("tables", []):
        if n := _safe(log, rs.name, lambda: read_tables(rs, rel, cat, db), 0):
            log(f"Table catalogue {rs.name}: {n} tables (layers, keys, owners, descriptions)")
    for rel, rs in found.get("inventory", []):
        if n := _safe(log, rs.name, lambda: read_inventory(rs, rel, cat, db), 0):
            log(f"Column inventory {rs.name}: {n} columns")
    for rel, rs in found.get("lineage", []):
        if n := _safe(log, rs.name, lambda: read_lineage_mapping(rs, rel, cat, db), 0):
            log(f"Lineage mapping {rs.name}: {n} links")
    for rel, rs in found.get("glossary", []):
        if n := _safe(log, rs.name, lambda: read_glossary(rs, rel, cat), 0):
            log(f"Data dictionary {rs.name}: {n} terms")
    for rel, rs in found.get("access", []):
        if n := _safe(log, rs.name, lambda: read_access(rs, rel, cat, db), 0):
            log(f"Access rights {rs.name}: {n} grants")
    for rel, rs in found.get("access_matrix", []):
        if n := _safe(log, rs.name, lambda: read_access_matrix(rs, rel, cat, db), 0):
            log(f"Access matrix {rs.name}: {n} grants (one column per target)")
    for rel, rs in found.get("query_history", []):
        q, j = _safe(log, rs.name, lambda: read_query_rows(rs, rel, cat), (0, 0))
        if q:
            log(f"Query history {rs.name}: {q} queries, {j} distinct joins")
