"""Query history reader: which tables people query and which columns they join on.

Input is an export of `system.query.history` (Databricks), `SYS_QUERY_HISTORY` (Redshift),
`QUERY_HISTORY` (Snowflake) or Query Store (SQL Server / Synapse), in any format `tabular.py`
reads (CSV, Excel, JSON, JSON Lines, YAML), with a statement column and an optional count.
Joins are read from `a.x = b.y` equalities with aliases resolved.
"""
from __future__ import annotations

import re

from ..catalog import Catalog, EdgeKind
from ..models import Evidence
from .tabular import RecordSet, mapping

_KEYWORDS = {"on", "where", "join", "left", "right", "inner", "full", "outer", "cross", "group", "order",
             "limit", "using", "union", "having", "qualify", "lateral", "natural", "as", "select"}
_TABLE = re.compile(r"\b(?:from|join)\s+([\w.`\"\[\]]+)(?:\s+(?:as\s+)?([a-z_]\w*))?", re.I)
_EQ = re.compile(r"\b([a-z_]\w*)\.([a-z_]\w*)\s*=\s*([a-z_]\w*)\.([a-z_]\w*)\b", re.I)


def read_query_rows(rs: RecordSet, rel: str, catalog: Catalog) -> tuple[int, int]:
    """Returns (queries read, distinct joins found)."""
    m = mapping(rs.headers)
    queries, joins = 0, set()
    for row in rs.rows:
        text = str(row.get(m.get("statement_text", ""), "") or "")
        if not text.strip():
            continue
        try:
            n = int(float(row.get(m.get("count", ""), 1) or 1))
        except (TypeError, ValueError):
            n = 1
        queries += n
        aliases: dict[str, str] = {}
        for name, alias in _TABLE.findall(text):
            tid = catalog.resolve_table(re.sub(r"[`\"\[\]]", "", name))
            if tid is None:
                continue
            table = catalog.assets[tid]
            table.properties["query_count"] = table.properties.get("query_count", 0) + n
            aliases[table.name] = tid
            if alias and alias.lower() not in _KEYWORDS:
                aliases[alias.lower()] = tid
        for a, ca, b, cb in _EQ.findall(text):
            ta, tb = aliases.get(a.lower()), aliases.get(b.lower())
            if not (ta and tb) or ta == tb:
                continue
            col_a, col_b = catalog.column(ta, ca), catalog.column(tb, cb)
            if not (col_a and col_b):
                continue
            src, dst = sorted((col_a.id, col_b.id))
            catalog.link(src, dst, EdgeKind.joins_with, Evidence(source=rel, detail="query history"), count=n)
            joins.add((src, dst))
    return queries, len(joins)
