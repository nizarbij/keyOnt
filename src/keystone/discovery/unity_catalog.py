"""Unity Catalog reader: tables, columns, comments, owners, tags, keys and lineage.

Two ways in, both read-only:
- live: `export(cursor, "lending")` runs `EXPORT_QUERIES` through any DB-API cursor
  (for example `databricks.sql.connect(...).cursor()`);
- offline: the customer runs `keystone uc-export-sql` themselves and hands over the JSON,
  which suits security reviews where no third party may connect.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from ..catalog import Asset, AssetKind, Catalog, EdgeKind, column_id, table_id
from ..models import Evidence
from ..naming import infer_layer

SOURCE = "unity_catalog"
_CLASS_TAGS = {"pii", "class", "classification", "sensitivity", "data_classification", "confidentiality"}

EXPORT_QUERIES: dict[str, str] = {
    "tables": """
SELECT table_catalog, table_schema, table_name, table_type, table_owner, comment
FROM {catalog}.information_schema.tables
WHERE table_schema <> 'information_schema'""",
    "columns": """
SELECT table_catalog, table_schema, table_name, column_name, data_type, is_nullable, comment, ordinal_position
FROM {catalog}.information_schema.columns
WHERE table_schema <> 'information_schema'""",
    "table_tags": """
SELECT catalog_name, schema_name, table_name, tag_name, tag_value
FROM {catalog}.information_schema.table_tags""",
    "column_tags": """
SELECT catalog_name, schema_name, table_name, column_name, tag_name, tag_value
FROM {catalog}.information_schema.column_tags""",
    "keys": """
SELECT k.table_catalog, k.table_schema, k.table_name, k.column_name, tc.constraint_type,
       pk.table_catalog AS ref_catalog, pk.table_schema AS ref_schema,
       pk.table_name AS ref_table, pk.column_name AS ref_column
FROM {catalog}.information_schema.table_constraints tc
JOIN {catalog}.information_schema.key_column_usage k
  ON k.constraint_catalog = tc.constraint_catalog AND k.constraint_schema = tc.constraint_schema
 AND k.constraint_name = tc.constraint_name
LEFT JOIN {catalog}.information_schema.referential_constraints rc
  ON rc.constraint_catalog = tc.constraint_catalog AND rc.constraint_schema = tc.constraint_schema
 AND rc.constraint_name = tc.constraint_name
LEFT JOIN {catalog}.information_schema.key_column_usage pk
  ON pk.constraint_catalog = rc.unique_constraint_catalog AND pk.constraint_schema = rc.unique_constraint_schema
 AND pk.constraint_name = rc.unique_constraint_name AND pk.ordinal_position = k.position_in_unique_constraint
WHERE tc.constraint_type IN ('PRIMARY KEY', 'FOREIGN KEY')""",
    "table_lineage": """
SELECT source_table_full_name, target_table_full_name, COUNT(*) AS events
FROM system.access.table_lineage
WHERE target_table_catalog = '{catalog}' AND source_table_full_name IS NOT NULL
  AND event_time >= current_date() - INTERVAL 90 DAYS
GROUP BY ALL""",
    "column_lineage": """
SELECT source_table_full_name, source_column_name, target_table_full_name, target_column_name, COUNT(*) AS events
FROM system.access.column_lineage
WHERE target_table_catalog = '{catalog}' AND source_table_full_name IS NOT NULL
  AND event_time >= current_date() - INTERVAL 90 DAYS
GROUP BY ALL""",
}


def export_sql(catalog_name: str) -> str:
    """The export as one SQL script a customer can review and run themselves."""
    parts = [f"-- Keystone read-only metadata export for catalog {catalog_name}.",
             "-- Run each query and save the results as JSON: {\"tables\": [...], \"columns\": [...], ...}.",
             "-- No data rows are read: information_schema and system lineage tables only."]
    for name, sql in EXPORT_QUERIES.items():
        parts.append(f"\n-- {name}{sql.format(catalog=catalog_name)};")
    return "\n".join(parts) + "\n"


def export(cursor: Any, catalog_name: str) -> dict[str, list[dict]]:
    """Run the export through a DB-API cursor. Queries the caller may not run come back empty."""
    out: dict[str, list[dict]] = {"errors": []}
    for name, sql in EXPORT_QUERIES.items():
        try:
            cursor.execute(sql.format(catalog=catalog_name))
            cols = [d[0] for d in cursor.description]
            out[name] = [dict(zip(cols, row)) for row in cursor.fetchall()]
        except Exception as exc:  # missing grant on system tables is common; keep going
            out[name] = []
            out["errors"].append({"query": name, "error": str(exc)[:300]})
    return out


def looks_like_export(data: Any) -> bool:
    return isinstance(data, dict) and "tables" in data and "columns" in data


def read_export(data: dict, catalog: Catalog, source_label: str) -> int:
    """Load an export (from `export` or a JSON file) into the catalog. Returns the table count."""
    def ev(detail: str) -> Evidence:
        return Evidence(source=source_label, detail=detail)

    def full(row: dict, c="table_catalog", s="table_schema", t="table_name") -> str:
        return f"{row[c]}.{row[s]}.{row[t]}".lower()

    # The same export format serves Unity Catalog and the SQL Server family: label the platform.
    source = "sql_server" if data.get("source") == "sqlserver" else SOURCE
    for row in data.get("tables", []):
        name = full(row)
        # table_owner is the principal owning the securable (technical), not the business owner.
        props = {"table_type": row.get("table_type"), "platform_owner": row.get("table_owner"),
                 "data_source_format": row.get("data_source_format"), "storage_location": row.get("storage_location"),
                 "table_properties": row.get("properties") or None, "view_definition": row.get("view_definition"),
                 "distribution": row.get("distribution"), "distribution_column": (row.get("distribution_column") or "").lower() or None}
        origin = {"rest": "REST API", "sqlserver": "sys catalog views"}.get(data.get("source"), "information_schema.tables")
        catalog.add_table(name, source, layer=infer_layer((), row["table_schema"], row["table_name"]),
                          description=row.get("comment") or None,
                          properties={k: v for k, v in props.items() if v},
                          evidence=[ev(f"{origin} {name}")])
    for row in data.get("columns", []):
        props = {"nullable": row.get("is_nullable") == "YES"} if row.get("is_nullable") else {}
        classes = list(row.get("classification") or [])
        if classes:  # classified by the platform itself (SQL Server sensitivity classification)
            props["catalog_classification"] = list(classes)  # a copy: "PII" below is Keystone's inference
        if any(re.search(r"(?i)contact|personal|national|birth|name|credential|financial|health", c) for c in classes):
            classes.append("PII")  # SQL Server information types that are personal data
        if row.get("partition_index") is not None:
            props["partition_index"] = row["partition_index"]
        catalog.add_column(full(row), row["column_name"], source, description=row.get("comment") or None,
                           data_type=(row.get("data_type") or "").lower() or None, properties=props,
                           classification=classes,
                           evidence=[ev("information_schema.columns" if data.get("source") != "rest" else "REST API")])
    for row in data.get("volumes", []):
        catalog.add_table(f"{row['catalog_name']}.{row['schema_name']}.{row['name']}".lower(), SOURCE,
                          description=row.get("comment") or None,
                          properties={k: v for k, v in {"table_type": "VOLUME", "volume_type": row.get("volume_type"),
                                                        "storage_location": row.get("storage_location")}.items() if v},
                          evidence=[ev("volume")])
    for row in data.get("table_tags", []):
        asset = catalog.add_table(full(row, "catalog_name", "schema_name"), SOURCE)
        _tag(asset, row)
    for row in data.get("column_tags", []):
        asset = catalog.add_column(full(row, "catalog_name", "schema_name"), row["column_name"], SOURCE)
        _tag(asset, row)
    pk_columns: dict[str, list[str]] = {}
    for row in data.get("keys", []):
        if row["constraint_type"] == "PRIMARY KEY":
            pk_columns.setdefault(full(row), []).append(row["column_name"].lower())
    for table, cols in pk_columns.items():  # a composite key is a grain, not several keys
        if len(cols) == 1:
            catalog.add_column(table, cols[0], SOURCE).properties["primary_key"] = True
        else:
            catalog.add_table(table, SOURCE).properties.setdefault("primary_key_columns", cols)
    for row in data.get("keys", []):
        col = catalog.add_column(full(row), row["column_name"], SOURCE)
        if row["constraint_type"] == "UNIQUE":
            col.properties["unique"] = True
        elif row.get("ref_table") and row.get("ref_column"):
            ref = catalog.add_column(full(row, "ref_catalog", "ref_schema", "ref_table"), row["ref_column"], SOURCE)
            catalog.link(col.id, ref.id, EdgeKind.references, ev("foreign key constraint"))
    for row in data.get("policies", []):  # masking and row-level security (SQL Server family)
        table = full(row)
        pid = f"policy:{table}.{row['policy_name']}".lower()
        catalog.add(Asset(id=pid, kind=AssetKind.policy, name=row["policy_name"],
                          properties={k: v for k, v in {"type": row.get("type"), "definition": row.get("definition"),
                                                        "predicate_type": row.get("predicate_type")}.items() if v},
                          evidence=[ev(f"{row.get('type')} policy")]), SOURCE)
        catalog.link(pid, table_id(table), EdgeKind.secures)
        if row.get("column_name"):
            col = catalog.add_column(table, row["column_name"], SOURCE)
            catalog.link(pid, col.id, EdgeKind.secures)
            if row.get("type") == "dynamic_data_masking" and "MASKED" not in col.classification:
                col.classification.append("MASKED")
    for row in data.get("table_lineage", []):
        src, dst = row["source_table_full_name"].lower(), row["target_table_full_name"].lower()
        catalog.add_table(src, SOURCE)
        catalog.add_table(dst, SOURCE)
        catalog.link(table_id(dst), table_id(src), EdgeKind.derives_from,
                     ev(row.get("origin") or "system.access.table_lineage"), events=row.get("events", 1))
    for row in data.get("column_lineage", []):
        src_t, dst_t = row["source_table_full_name"].lower(), row["target_table_full_name"].lower()
        catalog.add_column(src_t, row["source_column_name"], SOURCE)
        catalog.add_column(dst_t, row["target_column_name"], SOURCE)
        catalog.link(column_id(dst_t, row["target_column_name"]), column_id(src_t, row["source_column_name"]),
                     EdgeKind.derives_from, ev("system.access.column_lineage"))
    return len(data.get("tables", []))


def _tag(asset, row: dict) -> None:
    name, value = row["tag_name"], row.get("tag_value") or ""
    tag = f"{name}={value}" if value else name
    if tag not in asset.tags:
        asset.tags.append(tag)
    if name.lower() in _CLASS_TAGS or name.lower().startswith("class."):
        label = name.split(".")[-1].upper() if value.lower() in ("", "true", "yes") else value.upper()
        if label not in asset.classification:
            asset.classification.append(label)


def read_export_file(path: Path, root: Path, catalog: Catalog) -> int:
    return read_export(json.loads(path.read_text(encoding="utf-8")), catalog, path.relative_to(root).as_posix())
