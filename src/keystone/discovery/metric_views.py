"""Databricks Unity Catalog metric views: the customer's existing governed metrics.

Reads metric view definitions kept in Git, either as YAML files (`version`, `source`, `joins`,
`fields` or `dimensions`, `measures`) or as SQL (`CREATE VIEW ... WITH METRICS LANGUAGE YAML AS $$...$$`).

- measures become metric candidates; `AGG(Other)` / `MEASURE(Other)` references are inlined;
  measures with a `window:` (trailing, offset, semi-additive) keep `language: metricview`;
- joins become foreign-key references, many-to-one when `rely.at_most_one_match` is set;
- fields become dimension columns with their display names.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from ..catalog import Asset, AssetKind, Catalog, EdgeKind, table_id
from ..models import Evidence

SOURCE = "metric_view"
_SQL_VIEW = re.compile(r"CREATE\s+(?:OR\s+REPLACE\s+)?VIEW\s+([\w.`]+).*?WITH\s+METRICS.*?AS\s*\$\$(.*?)\$\$", re.I | re.S)
_ON = re.compile(r"(\w+)\.(\w+)\s*=\s*(\w+)\.(\w+)")
_REF = re.compile(r"\b(?:AGG|MEASURE)\s*\(\s*`?(\w+)`?\s*\)", re.I)
_PLAIN_COLUMN = re.compile(r"^(?:(\w+(?:\.\w+)*)\.)?(\w+)$")


def looks_like_metric_view(data: Any) -> bool:
    return isinstance(data, dict) and "source" in data and "measures" in data and \
        ("fields" in data or "dimensions" in data or "version" in data)


def definitions(path: Path) -> list[tuple[str, dict]]:
    """(view name, parsed YAML) for every metric view in a .yml/.yaml or .sql file."""
    text = path.read_text(encoding="utf-8", errors="replace")
    if path.suffix.lower() == ".sql":
        out = []
        for name, body in _SQL_VIEW.findall(text):
            try:
                data = yaml.safe_load(body)
            except yaml.YAMLError:
                continue
            if looks_like_metric_view(data):
                out.append((name.replace("`", ""), data))
        return out
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError:
        return []
    return [(path.stem, data)] if looks_like_metric_view(data) else []


def _qualify(source: str, catalog: Catalog, default: str | None) -> str | None:
    source = str(source).strip().strip("`")
    if not re.fullmatch(r"[\w.]+", source):
        return None  # a SQL query as source: no single table to bind
    found = catalog.resolve_table(source)
    if found:
        return found.split(":", 1)[1]
    parts = source.lower().split(".")
    if len(parts) == 1 and default:
        parts = [*default.split("."), *parts][-3:]
    return ".".join(parts)


def read_metric_view(name: str, view: dict, rel: str, catalog: Catalog, default_schema: str | None = None) -> int:
    """Load one metric view. Returns the number of measures."""
    base = _qualify(view["source"], catalog, default_schema)
    if base is None:
        return 0
    catalog.add_table(base, SOURCE, description=view.get("comment"),
                      evidence=[Evidence(source=rel, detail=f"metric view {name} source")])
    aliases = {"source": base}

    def walk(joins: list, parent: str) -> None:
        for j in joins or []:
            target = _qualify(j.get("source", ""), catalog, default_schema)
            if not target:
                continue
            aliases[j["name"]] = target
            catalog.add_table(target, SOURCE, evidence=[Evidence(source=rel, detail=f"metric view {name} join")])
            one = bool((j.get("rely") or {}).get("at_most_one_match"))
            for a, ca, b, cb in _ON.findall(str(j.get("on", ""))):
                left, right = aliases.get(a, aliases.get(parent)), aliases.get(b)
                if left and right:
                    src = catalog.add_column(left, ca, SOURCE)
                    dst = catalog.add_column(right, cb, SOURCE)
                    catalog.link(src.id, dst.id, EdgeKind.references,
                                 Evidence(source=rel, detail=f"metric view {name} join {j['name']}"),
                                 to_cardinality="one" if one else "unknown")
            walk(j.get("joins"), j["name"])
    walk(view.get("joins"), "source")

    for f in view.get("fields") or view.get("dimensions") or []:
        m = _PLAIN_COLUMN.match(str(f.get("expr", "")).strip())
        if not m:
            continue
        path, column = m.group(1), m.group(2)
        table = aliases.get(path.split(".")[-1]) if path else base
        if table:
            catalog.add_column(table, column, SOURCE, properties={k: v for k, v in {
                "dimension_name": f.get("name"), "label_en": f.get("display_name")}.items() if v},
                description=f.get("comment"))

    measures = {m["name"]: m for m in view.get("measures") or [] if isinstance(m, dict) and m.get("name")}
    # Measures may name a field of this view; that name means nothing elsewhere, so inline it.
    # A field reaching through a join alias cannot be carried over: the measure stays native.
    fields = {f["name"]: str(f.get("expr", "")) for f in view.get("fields") or view.get("dimensions") or []
              if isinstance(f, dict) and f.get("name")}

    def expand(expr: str, depth: int = 0) -> str | None:
        """Inline AGG(x) / MEASURE(x) and field names; None when that is not possible."""
        def sub(match: re.Match) -> str:
            ref = measures.get(match.group(1))
            if ref is None or ref.get("window") or depth > 8:
                raise KeyError(match.group(1))
            inner = expand(str(ref.get("expr", "")), depth + 1)
            if inner is None:
                raise KeyError(match.group(1))
            return f"({inner})"

        names = "|".join(re.escape(n) for n in sorted(fields, key=len, reverse=True))

        def inline_fields(text: str, level: int = 0) -> str:
            """Fields may use other fields: inline recursively, down to columns of the source."""
            def field(match: re.Match) -> str:
                fexpr = fields[match.group(1)]
                if level > 8 or re.search(r"\b[A-Za-z_]\w*\.[A-Za-z_]\w*", fexpr.replace("'", " ")):
                    raise KeyError(match.group(1))
                fexpr = inline_fields(fexpr, level + 1)
                return fexpr if _PLAIN_COLUMN.match(fexpr) else f"({fexpr})"
            return re.sub(rf"`?\b({names})\b`?", field, text) if names else text
        try:
            return inline_fields(_REF.sub(sub, expr))
        except KeyError:
            return None

    for mname, m in measures.items():
        expr = str(m.get("expr", "")).strip()
        sql = None if m.get("window") or view.get("parameters") and ":" in expr else expand(expr)
        reason = None
        if m.get("window"):
            reason = "window measure (trailing, offset or semi-additive)"
        elif sql is None:
            reason = "uses a windowed or unknown measure"
        mid = f"measure:{name}.{mname}"
        catalog.add(Asset(
            id=mid, kind=AssetKind.measure, name=mname, description=m.get("comment"),
            properties={k: v for k, v in {
                "expression": sql or expr, "language": "sql" if sql else "metricview", "table": base,
                "model": name, "label": m.get("display_name"), "source_kind": "metric view",
                "window": m.get("window"), "untranslated_reason": reason}.items() if v},
            evidence=[Evidence(source=rel, detail=f"metric view {name} measure {mname}")]), SOURCE)
        catalog.link(mid, table_id(base), EdgeKind.uses)
    return len(measures)


def read_metric_views(root: Path, catalog: Catalog, exclude: tuple[str, ...] = ()) -> tuple[int, int]:
    """Returns (views, measures)."""
    views = measures = 0
    for path in sorted(root.rglob("*")):
        if path.suffix.lower() not in (".yml", ".yaml", ".sql") or not path.is_file():
            continue
        if any(p in exclude for p in path.relative_to(root).parts):
            continue
        for name, view in definitions(path):
            views += 1
            measures += read_metric_view(name, view, path.relative_to(root).as_posix(), catalog)
    return views, measures
