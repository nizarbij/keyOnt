"""Unity Catalog over its REST API: Databricks workspaces and the open-source server alike.

`export_rest("https://<workspace>", token=...)` walks catalogs, schemas, tables (with columns,
comments, owners, formats, storage locations, properties, primary and foreign keys) and volumes
through `GET /api/2.1/unity-catalog/...` only, and returns the same export shape as the
information_schema queries, so `read_export` loads either. View lineage comes from
`view_dependencies` when the server reports it, else from the view's SQL (marked as parsed).
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable

API = "/api/2.1/unity-catalog"
_FROM = re.compile(r"\b(?:FROM|JOIN)\s+`?([\w]+)`?\s*\.\s*`?([\w]+)`?\s*\.\s*`?([\w]+)`?", re.I)

Fetch = Callable[[str, dict], dict]


def http_fetch(base_url: str, token: str | None = None, timeout: int = 30) -> Fetch:
    root = base_url.rstrip("/")
    if not root.endswith(API):
        root += API

    def fetch(path: str, params: dict) -> dict:
        url = f"{root}/{path}?{urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})}"
        req = urllib.request.Request(url, headers={"Accept": "application/json",
                                                   **({"Authorization": f"Bearer {token}"} if token else {})})
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # read-only: GET requests only
            return json.loads(resp.read().decode("utf-8") or "{}")
    return fetch


def _pages(fetch: Fetch, path: str, key: str, params: dict) -> list[dict]:
    out, token = [], None
    while True:
        data = fetch(path, {**params, "max_results": 1000, "page_token": token})
        out += data.get(key) or []
        token = data.get("next_page_token")
        if not token:
            return out


def export_rest(base_url: str | None = None, catalogs: list[str] | None = None, token: str | None = None,
                fetch: Fetch | None = None) -> dict[str, Any]:
    """Metadata export over REST. Calls that fail (missing grants) are recorded and skipped."""
    fetch = fetch or http_fetch(base_url or "", token)
    out: dict[str, Any] = {"source": "rest", "tables": [], "columns": [], "keys": [], "table_lineage": [],
                           "volumes": [], "errors": []}

    def safe(label: str, fn: Callable[[], list[dict]]) -> list[dict]:
        try:
            return fn()
        except (urllib.error.URLError, OSError, ValueError) as exc:
            out["errors"].append({"call": label, "error": str(exc)[:300]})
            return []

    names = catalogs or [c["name"] for c in safe("catalogs", lambda: _pages(fetch, "catalogs", "catalogs", {}))]
    for cat in names:
        schemas = safe(f"schemas {cat}", lambda: _pages(fetch, "schemas", "schemas", {"catalog_name": cat}))
        for sch in schemas:
            schema = sch["name"]
            if schema == "information_schema":
                continue
            params = {"catalog_name": cat, "schema_name": schema}
            for t in safe(f"tables {cat}.{schema}", lambda: _pages(fetch, "tables", "tables", params)):
                _table(out, cat, schema, t)
            for v in safe(f"volumes {cat}.{schema}", lambda: _pages(fetch, "volumes", "volumes", params)):
                out["volumes"].append({k: v.get(k) for k in ("catalog_name", "schema_name", "name", "volume_type",
                                                              "storage_location", "comment")})
    return out


def _table(out: dict, cat: str, schema: str, t: dict) -> None:
    name, full = t["name"], f"{cat}.{schema}.{t['name']}"
    out["tables"].append({
        "table_catalog": cat, "table_schema": schema, "table_name": name, "table_type": t.get("table_type"),
        "table_owner": t.get("owner"), "comment": t.get("comment"), "data_source_format": t.get("data_source_format"),
        "storage_location": t.get("storage_location"), "properties": t.get("properties") or None,
        "view_definition": t.get("view_definition")})
    for i, c in enumerate(t.get("columns") or []):
        out["columns"].append({
            "table_catalog": cat, "table_schema": schema, "table_name": name, "column_name": c["name"],
            "data_type": c.get("type_text") or c.get("type_name"), "is_nullable": "NO" if c.get("nullable") is False else "YES",
            "comment": c.get("comment"), "ordinal_position": c.get("position", i), "partition_index": c.get("partition_index")})
    for constraint in t.get("table_constraints") or []:
        pk, fk = constraint.get("primary_key_constraint"), constraint.get("foreign_key_constraint")
        if pk:
            for col in pk.get("child_columns") or []:
                out["keys"].append({"table_catalog": cat, "table_schema": schema, "table_name": name,
                                    "column_name": col, "constraint_type": "PRIMARY KEY"})
        if fk and fk.get("parent_table"):
            parent = fk["parent_table"].split(".")
            for col, ref in zip(fk.get("child_columns") or [], fk.get("parent_columns") or []):
                out["keys"].append({"table_catalog": cat, "table_schema": schema, "table_name": name,
                                    "column_name": col, "constraint_type": "FOREIGN KEY", "ref_catalog": parent[0],
                                    "ref_schema": parent[1], "ref_table": parent[2], "ref_column": ref})
    deps = [d["table"]["table_full_name"] for d in (t.get("view_dependencies") or {}).get("dependencies") or []
            if isinstance(d.get("table"), dict) and d["table"].get("table_full_name")]
    origin = "view_dependencies"
    if not deps and t.get("view_definition"):
        deps, origin = [".".join(m) for m in _FROM.findall(t["view_definition"])], "view definition (parsed)"
    for dep in dict.fromkeys(deps):
        out["table_lineage"].append({"source_table_full_name": dep, "target_table_full_name": full,
                                     "events": 1, "origin": origin})
