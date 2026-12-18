"""The discovery agent's tools: what an AI agent (GitHub Copilot in VS Code, through the MCP server)
calls to teach Keystone the layouts of a company's own files.

1. `inspect(folder)` runs discovery (code only, read-only, no AI) and lists the layouts it did not
   recognise: field names, a few example values, the files that share the layout.
2. The agent decides what each layout is (lineage, access, glossary...) and which field means what.
3. `map_layout(...)` checks the mapping against the real files, reports what it yields, and saves it in
   `keystone.layouts.yml`. A mapping that yields nothing is not saved, so a wrong guess cannot slip in.

The agent never sees code or whole files: SQL, dbt and Power BI are parsed by Keystone itself.
"""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

from .discovery import Discovery, discover
from .discovery import layouts as L
from .discovery import platform as _platform
from .discovery.dictionary import read_access, read_glossary, read_inventory, read_lineage_mapping
from .discovery.query_history import read_query_rows

_CACHE: dict[str, Discovery] = {}


def _folder(folder: str | Path) -> Path:
    path = Path(folder).expanduser().resolve()
    if not path.is_dir():
        raise ValueError(f"{folder} is not a folder")
    return path


def report(d: Discovery, include_values: bool = True) -> list[dict[str, Any]]:
    """The unrecognised layouts, without the record sets: what an agent or a person needs to map them."""
    return [{"signature": sig, "headers": u["headers"], "files": u["files"],
             **({"samples": u["samples"]} if include_values else {})}
            for sig, u in sorted(d.unrecognised.items(), key=lambda kv: -len(kv[1]["files"]))]


def inspect(folder: str | Path, include_values: bool = True) -> dict[str, Any]:
    root = _folder(folder)
    d = discover(root)
    _CACHE[str(root)] = d
    return {"folder": str(root), "discovery_log": d.log, "unrecognised": report(d, include_values),
            "platform": _platform.summary(d.catalog),
            "saved_layouts": {sig: l.model_dump(exclude_none=True) for sig, l in d.config.layouts.items()},
            "kinds": L.guide(),
            "how": "For each unrecognised layout, choose its kind and map Keystone fields to the layout's own "
                   "field names with map_layout. Use kind 'ignore' for technical configuration. 'platform' lists the CI/CD "
                   "pipelines, infrastructure, Kubernetes and containers Keystone read itself: check it covers the "
                   "project's platform and report what is missing."}


def platform(folder: str | Path) -> dict[str, Any]:
    """The platform read from a project: every CI/CD pipeline, cloud resource, Kubernetes object and
    container, with its category, technology, file, and what it depends on, deploys or secures."""
    root = _folder(folder)
    d = _CACHE.get(str(root)) or discover(root)
    _CACHE[str(root)] = d
    from .catalog import AssetKind
    cat = d.catalog
    items = []
    for a in cat.of_kind(AssetKind.platform):
        links = {}
        for e in cat.edges_from(a.id):
            if e.dst in cat.assets:
                links.setdefault(e.kind.value, []).append(cat.assets[e.dst].name)
        items.append({"id": a.id, "name": a.name, **a.properties, **links})
    from . import security
    return {"folder": str(root), **_platform.summary(cat), "items": items, "access": security.security_overview(cat)}


def _trial(d: Discovery, sig: str, layout: L.Layout) -> dict[str, Any]:
    """Apply the mapping to every file of the layout, on a copy of the catalog: what would it add?"""
    if layout.kind == "ignore":
        return {"yield": 0, "examples": []}
    cat = copy.deepcopy(d.catalog)
    db = d.config.catalog
    readers = {"inventory": lambda rs, rel: read_inventory(rs, rel, cat, db),
               "glossary": lambda rs, rel: read_glossary(rs, rel, cat),
               "lineage": lambda rs, rel: read_lineage_mapping(rs, rel, cat, db),
               "access": lambda rs, rel: read_access(rs, rel, cat, db),
               "query_history": lambda rs, rel: read_query_rows(rs, rel, cat)[0]}
    total, examples = 0, []
    for rel, rs in d.unrecognised[sig]["record_sets"]:
        mapped = L.apply(rs, layout)
        total += readers[layout.kind](mapped, rel)
        examples += mapped.rows[: 3 - len(examples)]
    return {"yield": total, "examples": L.sample(L.RecordSet("", examples))}


def map_layout(folder: str | Path, signature: str, kind: str, fields: dict[str, str], note: str | None = None,
               by: str | None = None) -> dict[str, Any]:
    """Check a mapping against the real files and save it when it yields something (or is 'ignore')."""
    root = _folder(folder)
    d = _CACHE.get(str(root)) or discover(root)
    _CACHE[str(root)] = d
    if signature not in d.unrecognised:
        known = ", ".join(d.unrecognised) or "none"
        raise ValueError(f"no unrecognised layout {signature} in {root}; unrecognised layouts: {known}")
    u = d.unrecognised[signature]
    layout = L.Layout(kind=kind, fields=fields, headers=u["headers"], files=u["files"], note=note, by=by)  # type: ignore[arg-type]
    result = _trial(d, signature, layout)
    if kind != "ignore" and not result["yield"]:
        return {"saved": False, **result,
                "why": "the mapping read nothing: check the fields, and that table names are fully qualified "
                       "(catalog.schema.table) or known from the SQL code"}
    saved = {**L.load(root), signature: layout}
    path = L.save(root, saved)
    _CACHE.pop(str(root), None)  # the next inspect sees the new layout as recognised
    return {"saved": True, "file": str(path), **result}
