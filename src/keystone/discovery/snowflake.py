"""Snowflake semantic layer: Cortex Analyst semantic models (YAML) and semantic views (DDL).

- semantic model YAML: `tables` (base_table, primary_key, dimensions, time_dimensions,
  measures / facts with default_aggregation, metrics, synonyms, sample_values),
  `relationships` (left/right table and columns, relationship_type) and `verified_queries`,
  which become golden questions: business questions the customer already verified;
- `CREATE SEMANTIC VIEW ... TABLES(...) RELATIONSHIPS(...) FACTS(...) DIMENSIONS(...) METRICS(...)`,
  in SQL files or as the body of a dbt model materialized as `semantic_view`.
Measures without an aggregation are row-level facts: kept as derived columns, not metrics.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from ..catalog import Asset, AssetKind, Catalog, EdgeKind, table_id
from ..models import Evidence
from ..naming import slug
from .ddl import _balanced, split_top, unquote

SOURCE = "snowflake"
_AGG = {"sum": "SUM({})", "avg": "AVG({})", "average": "AVG({})", "min": "MIN({})", "max": "MAX({})",
        "count": "COUNT({})", "count_distinct": "COUNT(DISTINCT {})", "median": "MEDIAN({})"}
_SEMANTIC_VIEW = re.compile(r"\bCREATE\s+(?:OR\s+REPLACE\s+)?SEMANTIC\s+VIEW\s+(?:IF\s+NOT\s+EXISTS\s+)?([\w.\"]+)", re.I)
_DBT_SEMANTIC = re.compile(r"materialized\s*=\s*['\"]semantic_view['\"]", re.I)
_CLAUSES = ("TABLES", "RELATIONSHIPS", "FACTS", "DIMENSIONS", "METRICS")
_PLAIN = re.compile(r"^\w+$")


def looks_like_semantic_model(data: Any) -> bool:
    return isinstance(data, dict) and isinstance(data.get("tables"), list) and \
        any(isinstance(t, dict) and isinstance(t.get("base_table"), dict) for t in data["tables"])


def _base(bt: dict) -> str:
    return ".".join(str(bt[k]) for k in ("database", "schema", "table") if bt.get(k)).lower()


def read_semantic_model(data: dict, rel: str, catalog: Catalog) -> tuple[int, int]:
    """Returns (metrics, verified questions)."""
    model = data.get("name") or Path(rel).stem
    tables: dict[str, str] = {}
    metrics = 0
    for t in data["tables"]:
        if not isinstance(t, dict) or not isinstance(t.get("base_table"), dict):
            continue
        fqn = _base(t["base_table"])
        tables[t["name"]] = fqn
        ev = Evidence(source=rel, detail=f"Snowflake semantic model {model} table {t['name']}")
        table = catalog.add_table(fqn, SOURCE, description=t.get("description"), evidence=[ev],
                                  properties={"synonyms": t["synonyms"]} if t.get("synonyms") else {})
        pk = (t.get("primary_key") or {}).get("columns") or []
        if len(pk) == 1:
            catalog.add_column(fqn, pk[0], SOURCE).properties["primary_key"] = True
        elif pk:
            table.properties.setdefault("primary_key_columns", [str(c).lower() for c in pk])
        for kind in ("dimensions", "time_dimensions"):
            for d in t.get(kind) or []:
                expr = str(d.get("expr", d.get("name", "")))
                if _PLAIN.match(expr):
                    catalog.add_column(fqn, expr, SOURCE, description=d.get("description"),
                                       data_type=(d.get("data_type") or "").lower() or None,
                                       properties={k: v for k, v in {
                                           "dimension_name": d.get("name"), "synonyms": d.get("synonyms"),
                                           "sample_values": d.get("sample_values"),
                                           "time_dimension": kind == "time_dimensions" or None}.items() if v})
        for m in [*(t.get("measures") or []), *(t.get("facts") or [])]:
            expr, agg = str(m.get("expr", m.get("name"))), (m.get("default_aggregation") or "").lower()
            if agg in _AGG:
                metrics += _metric(catalog, model, m, _AGG[agg].format(expr), fqn, rel)
            else:  # a row-level fact: a derived column, not a metric
                catalog.add_column(fqn, m["name"], SOURCE, description=m.get("description"),
                                   properties={"expression": expr, "derived": True})
        for m in t.get("metrics") or []:
            metrics += _metric(catalog, model, m, str(m.get("expr", "")), fqn, rel)
    for r in data.get("relationships") or []:
        left, right = tables.get(r.get("left_table")), tables.get(r.get("right_table"))
        if not (left and right):
            continue
        one = r.get("relationship_type", "many_to_one") in ("many_to_one", "one_to_one")
        for c in r.get("relationship_columns") or []:
            src = catalog.add_column(left, c["left_column"], SOURCE)
            dst = catalog.add_column(right, c["right_column"], SOURCE)
            catalog.link(src.id, dst.id, EdgeKind.references,
                         Evidence(source=rel, detail=f"Snowflake relationship {r.get('name', '')}".strip()),
                         to_cardinality="one" if one else "many")
    measure_names = {m["name"].lower() for t in data["tables"] if isinstance(t, dict)
                     for m in [*(t.get("measures") or []), *(t.get("facts") or []), *(t.get("metrics") or [])]
                     if isinstance(m, dict) and m.get("name")}
    questions = 0
    for q in data.get("verified_queries") or []:
        if not isinstance(q, dict) or not q.get("question"):
            continue
        used = [n for n in re.findall(r"\w+", str(q.get("sql", "")).lower()) if n in measure_names]
        catalog.add(Asset(
            id=f"question:{model}.{slug(q['question'])[:60]}", kind=AssetKind.question, name=q["question"],
            properties={k: v for k, v in {"sql": q.get("sql"), "verified_by": q.get("verified_by"),
                                          "verified_at": q.get("verified_at"),
                                          "metrics": list(dict.fromkeys(used))}.items() if v},
            evidence=[Evidence(source=rel, detail="Snowflake verified query")]), SOURCE)
        questions += 1
    return metrics, questions


def _metric(catalog: Catalog, model: str, m: dict, sql: str, table: str, rel: str) -> int:
    mid = f"measure:{model}.{m['name']}"
    catalog.add(Asset(
        id=mid, kind=AssetKind.measure, name=m["name"], description=m.get("description"),
        properties={k: v for k, v in {
            "expression": sql, "language": "sql", "table": table, "model": model, "source_kind": "snowflake",
            "synonyms": m.get("synonyms")}.items() if v},
        evidence=[Evidence(source=rel, detail=f"Snowflake semantic model {model} measure {m['name']}")]), SOURCE)
    catalog.link(mid, table_id(table), EdgeKind.uses)
    return 1


def _clauses(body: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for kw in _CLAUSES:
        m = re.search(rf"\b{kw}\s*\(", body, re.I)
        if m and (inner := _balanced(body, m.end() - 1)):
            out[kw] = split_top(inner[0])
    return out


def read_semantic_view(name: str, body: str, rel: str, catalog: Catalog, default_db: str) -> int:
    """Parse the clauses of a semantic view. Returns the number of metrics."""
    body = re.sub(r"\{\{\s*ref\(\s*['\"]([^'\"]+)['\"]\s*\)\s*\}\}", r"\1", body)
    body = re.sub(r"\{\{\s*source\(\s*['\"]([^'\"]+)['\"]\s*,\s*['\"]([^'\"]+)['\"]\s*\)\s*\}\}", r"\1.\2", body)
    clauses = _clauses(body)
    aliases: dict[str, str] = {}
    for entry in clauses.get("TABLES", []):
        m = re.match(r"\s*(?:(\w+)\s+AS\s+)?([\w.\"]+)(.*)$", entry, re.I | re.S)
        if not m:
            continue
        parts = unquote(m.group(2)).split(".")
        known = catalog.resolve_table(".".join(parts))  # a dbt model or source already read
        fqn = known.split(":", 1)[1] if known else ".".join(([default_db, "public"] + parts)[-3:])
        aliases[(m.group(1) or parts[-1]).lower()] = fqn
        catalog.add_table(fqn, SOURCE, evidence=[Evidence(source=rel, detail=f"semantic view {name} table")])
        if pk := re.search(r"PRIMARY\s+KEY\s*\(([^)]*)\)", m.group(3), re.I):
            cols = [c.strip().lower() for c in pk.group(1).split(",")]
            if len(cols) == 1:
                catalog.add_column(fqn, cols[0], SOURCE).properties["primary_key"] = True
            else:
                catalog.add_table(fqn, SOURCE).properties.setdefault("primary_key_columns", cols)
    for entry in clauses.get("RELATIONSHIPS", []):
        m = re.match(r"\s*(?:\w+\s+AS\s+)?(\w+)\s*\(([^)]*)\)\s*REFERENCES\s+(\w+)(?:\s*\(([^)]*)\))?", entry, re.I)
        if not m or m.group(1).lower() not in aliases or m.group(3).lower() not in aliases:
            continue
        left, right = aliases[m.group(1).lower()], aliases[m.group(3).lower()]
        cols = [c.strip().lower() for c in m.group(2).split(",")]
        refs = [c.strip().lower() for c in (m.group(4) or "").split(",") if c.strip()] or cols
        for a, b in zip(cols, refs):
            src = catalog.add_column(left, a, SOURCE)
            dst = catalog.add_column(right, b, SOURCE)
            catalog.link(src.id, dst.id, EdgeKind.references,
                         Evidence(source=rel, detail=f"semantic view {name} relationship"), to_cardinality="one")
    metrics = 0
    for kw in ("FACTS", "DIMENSIONS", "METRICS"):
        for entry in clauses.get(kw, []):
            m = re.match(r"\s*(?:PRIVATE\s+|PUBLIC\s+)?(\w+)\.(\w+)\s+AS\s+(.+?)"
                         r"(?:\s+WITH\s+SYNONYMS.*|\s+COMMENT\s*=.*)?$", entry, re.I | re.S)
            if not m or m.group(1).lower() not in aliases:
                continue
            table, item, expr = aliases[m.group(1).lower()], m.group(2), m.group(3).strip()
            expr = re.sub(rf"\b{re.escape(m.group(1))}\.", "", expr)  # columns of its own table
            comment = re.search(r"COMMENT\s*=\s*'((?:[^']|'')*)'", entry, re.I)
            if kw == "METRICS":
                metrics += _metric(catalog, name, {"name": item, "description": comment and comment.group(1)},
                                   expr, table, rel)
            elif _PLAIN.match(expr):
                catalog.add_column(table, expr, SOURCE, properties={"dimension_name": item},
                                   description=comment.group(1) if comment else None)
            else:
                catalog.add_column(table, item, SOURCE, properties={"expression": expr, "derived": True})
    return metrics


def read_snowflake(root: Path, catalog: Catalog, default_db: str | None = None,
                   exclude: tuple[str, ...] = ()) -> tuple[int, int, int]:
    """Returns (semantic models and views, metrics, verified questions)."""
    found = metrics = questions = 0
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in (".yml", ".yaml", ".sql"):
            continue
        rel = path.relative_to(root)
        if any(p in exclude for p in rel.parts):
            continue
        text = path.read_text(encoding="utf-8-sig", errors="replace")
        if path.suffix.lower() == ".sql":
            db = default_db or slug(root.resolve().name)
            if m := _SEMANTIC_VIEW.search(text):
                found += 1
                metrics += read_semantic_view(unquote(m.group(1)), text[m.end():], rel.as_posix(), catalog, db)
            elif _DBT_SEMANTIC.search(text):
                found += 1
                metrics += read_semantic_view(path.stem, text, rel.as_posix(), catalog, db)
            continue
        if "base_table" not in text:
            continue
        try:
            data = yaml.safe_load(text)
        except yaml.YAMLError:
            continue
        if looks_like_semantic_model(data):
            found += 1
            n, q = read_semantic_model(data, rel.as_posix(), catalog)
            metrics, questions = metrics + n, questions + q
    return found, metrics, questions
