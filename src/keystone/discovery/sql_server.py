"""SQL Server family catalog export: Azure Synapse dedicated SQL pools, Azure SQL, SQL Server.

Read-only queries on the `sys` catalog views, each run on its own so that one unsupported view
(Synapse has no extended properties in some tiers; SQL Server has no `pdw_` views) or one missing
grant never stops the export:

- tables and views, columns and types, MS_Description descriptions;
- primary keys, unique keys, foreign keys (composite keys kept as a grain);
- Synapse distribution (HASH column, ROUND_ROBIN, REPLICATE);
- dynamic data masking and row-level security policies;
- lineage: views from `sys.sql_expression_dependencies`; stored procedures, which do the loads
  in Synapse ELT, from their definitions: tables written (INSERT, UPDATE, MERGE, SELECT INTO,
  CTAS, TRUNCATE) derive from the tables they read.

The result has the same shape as the Unity Catalog export, so discovery loads it the same way.
"""
from __future__ import annotations

import re
from typing import Any

_OBJ = """FROM sys.objects o JOIN sys.schemas s ON s.schema_id = o.schema_id"""
EXPORT_QUERIES: dict[str, str] = {
    "tables": f"""
SELECT DB_NAME() AS table_catalog, s.name AS table_schema, o.name AS table_name,
       CASE o.type WHEN 'V' THEN 'VIEW' ELSE 'TABLE' END AS table_type
{_OBJ}
WHERE o.type IN ('U', 'V') AND o.is_ms_shipped = 0""",
    "columns": f"""
SELECT DB_NAME() AS table_catalog, s.name AS table_schema, o.name AS table_name, c.name AS column_name,
       t.name AS data_type, CASE WHEN c.is_nullable = 1 THEN 'YES' ELSE 'NO' END AS is_nullable,
       c.column_id AS ordinal_position
FROM sys.columns c JOIN sys.objects o ON o.object_id = c.object_id
JOIN sys.schemas s ON s.schema_id = o.schema_id JOIN sys.types t ON t.user_type_id = c.user_type_id
WHERE o.type IN ('U', 'V') AND o.is_ms_shipped = 0""",
    "descriptions": """
SELECT DB_NAME() AS table_catalog, s.name AS table_schema, o.name AS table_name, c.name AS column_name,
       CAST(ep.value AS NVARCHAR(4000)) AS comment
FROM sys.extended_properties ep JOIN sys.objects o ON o.object_id = ep.major_id
JOIN sys.schemas s ON s.schema_id = o.schema_id
LEFT JOIN sys.columns c ON c.object_id = ep.major_id AND c.column_id = ep.minor_id
WHERE ep.class = 1 AND ep.name = 'MS_Description'""",
    "keys": """
SELECT DB_NAME() AS table_catalog, s.name AS table_schema, o.name AS table_name, c.name AS column_name,
       CASE kc.type WHEN 'PK' THEN 'PRIMARY KEY' ELSE 'UNIQUE' END AS constraint_type,
       NULL AS ref_catalog, NULL AS ref_schema, NULL AS ref_table, NULL AS ref_column
FROM sys.key_constraints kc
JOIN sys.index_columns ic ON ic.object_id = kc.parent_object_id AND ic.index_id = kc.unique_index_id
JOIN sys.columns c ON c.object_id = ic.object_id AND c.column_id = ic.column_id
JOIN sys.objects o ON o.object_id = kc.parent_object_id JOIN sys.schemas s ON s.schema_id = o.schema_id
UNION ALL
SELECT DB_NAME(), s.name, o.name, pc.name, 'FOREIGN KEY', DB_NAME(), rs.name, ro.name, rc.name
FROM sys.foreign_key_columns f
JOIN sys.objects o ON o.object_id = f.parent_object_id JOIN sys.schemas s ON s.schema_id = o.schema_id
JOIN sys.columns pc ON pc.object_id = f.parent_object_id AND pc.column_id = f.parent_column_id
JOIN sys.objects ro ON ro.object_id = f.referenced_object_id JOIN sys.schemas rs ON rs.schema_id = ro.schema_id
JOIN sys.columns rc ON rc.object_id = f.referenced_object_id AND rc.column_id = f.referenced_column_id""",
    "distribution": """
SELECT DB_NAME() AS table_catalog, s.name AS table_schema, t.name AS table_name,
       dp.distribution_policy_desc AS distribution, c.name AS distribution_column
FROM sys.pdw_table_distribution_properties dp
JOIN sys.tables t ON t.object_id = dp.object_id JOIN sys.schemas s ON s.schema_id = t.schema_id
LEFT JOIN sys.pdw_column_distribution_properties cd ON cd.object_id = t.object_id AND cd.distribution_ordinal = 1
LEFT JOIN sys.columns c ON c.object_id = cd.object_id AND c.column_id = cd.column_id""",
    "sensitivity": """
SELECT DB_NAME() AS table_catalog, s.name AS table_schema, o.name AS table_name, c.name AS column_name,
       CAST(sc.label AS NVARCHAR(128)) AS label, CAST(sc.information_type AS NVARCHAR(128)) AS information_type
FROM sys.sensitivity_classifications sc JOIN sys.objects o ON o.object_id = sc.major_id
JOIN sys.schemas s ON s.schema_id = o.schema_id
JOIN sys.columns c ON c.object_id = sc.major_id AND c.column_id = sc.minor_id""",
    "masking": """
SELECT DB_NAME() AS table_catalog, s.name AS table_schema, o.name AS table_name, mc.name AS column_name,
       mc.masking_function
FROM sys.masked_columns mc JOIN sys.objects o ON o.object_id = mc.object_id
JOIN sys.schemas s ON s.schema_id = o.schema_id WHERE mc.is_masked = 1""",
    "security_policies": """
SELECT DB_NAME() AS table_catalog, s.name AS table_schema, o.name AS table_name, sp.name AS policy_name,
       pr.predicate_type_desc AS predicate_type, pr.predicate_definition
FROM sys.security_policies sp JOIN sys.security_predicates pr ON pr.object_id = sp.object_id
JOIN sys.objects o ON o.object_id = pr.target_object_id JOIN sys.schemas s ON s.schema_id = o.schema_id""",
    "dependencies": """
SELECT s.name AS referencing_schema, o.name AS referencing_name, o.type AS referencing_type,
       COALESCE(d.referenced_schema_name, 'dbo') AS referenced_schema, d.referenced_entity_name AS referenced_name
FROM sys.sql_expression_dependencies d JOIN sys.objects o ON o.object_id = d.referencing_id
JOIN sys.schemas s ON s.schema_id = o.schema_id
WHERE d.referenced_entity_name IS NOT NULL AND o.type IN ('V', 'P')""",
    "modules": """
SELECT s.name AS schema_name, o.name AS object_name, o.type AS object_type, m.definition
FROM sys.sql_modules m JOIN sys.objects o ON o.object_id = m.object_id
JOIN sys.schemas s ON s.schema_id = o.schema_id WHERE o.type = 'P'""",
}

_NAME = r"(?:\[[^\]]+\]|\"[^\"]+\"|[A-Za-z_#][\w$#]*)(?:\s*\.\s*(?:\[[^\]]+\]|\"[^\"]+\"|[A-Za-z_#][\w$#]*)){0,2}"
_WRITES = re.compile(rf"\b(?:INSERT\s+(?:INTO\s+)?|UPDATE\s+|MERGE\s+(?:INTO\s+)?|"
                     rf"(?<!TRUNCATE\sTABLE\s)INTO\s+|CREATE\s+TABLE\s+)({_NAME})", re.I)
_TRUNCATE = re.compile(rf"\bTRUNCATE\s+TABLE\s+({_NAME})", re.I)
_READS = re.compile(rf"\b(?:FROM|JOIN|USING)\s+({_NAME})", re.I)


def export_sql(database: str = "<database>") -> str:
    parts = [f"-- Keystone read-only metadata export for {database} (Synapse dedicated pool, Azure SQL, SQL Server).",
             "-- Run each query in the database; save results as JSON: {\"tables\": [...], \"columns\": [...], ...}.",
             "-- Catalog views only: no data rows are read. Queries a platform does not support can be skipped."]
    parts += [f"\n-- {name}{sql};" for name, sql in EXPORT_QUERIES.items()]
    return "\n".join(parts) + "\n"


def _name(raw: str, schema: str = "dbo") -> tuple[str, str]:
    parts = [p.strip().strip('[]"') for p in re.split(r"\s*\.\s*", raw.strip())]
    return (parts[-2], parts[-1]) if len(parts) >= 2 else (schema, parts[-1])


def procedure_lineage(definition: str, schema: str = "dbo") -> list[tuple[tuple[str, str], tuple[str, str]]]:
    """(source, target) table pairs of a stored procedure: written tables derive from read ones."""
    body = re.sub(r"--[^\n]*|/\*.*?\*/", " ", definition, flags=re.S)
    body = re.sub(r"(?is)^.*?\bAS\b", "", body, count=1)  # drop the CREATE PROCEDURE header
    body = _TRUNCATE.sub(" ", body)  # cleanup, not data movement
    writes = [m for m in _WRITES.finditer(body) if not m.group(1).startswith(("@", "#"))]
    pairs: set[tuple[tuple[str, str], tuple[str, str]]] = set()
    # Each write reads what its own statement reads: up to the next write.
    for i, w in enumerate(writes):
        target = _name(w.group(1), schema)
        statement = body[w.end(): writes[i + 1].start() if i + 1 < len(writes) else len(body)]
        pairs |= {(_name(s, schema), target) for s in _READS.findall(statement)
                  if not s.startswith(("@", "#")) and _name(s, schema) != target}
    return sorted(pairs, key=lambda p: (p[1], p[0]))


def export(cursor: Any) -> dict[str, Any]:
    """Run the export through a DB-API cursor (pytds, pyodbc, pymssql)."""
    raw: dict[str, list[dict]] = {}
    errors: list[dict] = []
    for name, sql in EXPORT_QUERIES.items():
        try:
            cursor.execute(sql)
            cols = [d[0] for d in cursor.description]
            raw[name] = [dict(zip(cols, row)) for row in cursor.fetchall()]
        except Exception as exc:  # unsupported on this platform, or no grant: keep going
            raw[name] = []
            errors.append({"query": name, "error": str(exc).splitlines()[0][:300]})
            try:
                cursor.connection.rollback()
            except Exception:
                pass
    return assemble(raw, errors)


def assemble(raw: dict[str, list[dict]], errors: list[dict] | None = None) -> dict[str, Any]:
    """Shape raw query results like the Unity Catalog export (plus policies)."""
    key = lambda r: (r["table_schema"], r["table_name"])  # noqa: E731
    desc = {(key(r), r.get("column_name")): r["comment"] for r in raw.get("descriptions", []) if r.get("comment")}
    dist = {key(r): r for r in raw.get("distribution", [])}
    tables = []
    db = next((r["table_catalog"] for r in raw.get("tables", [])), None)
    for r in raw.get("tables", []):
        d = dist.get(key(r), {})
        tables.append({**r, "comment": desc.get((key(r), None)),
                       "distribution": d.get("distribution"), "distribution_column": d.get("distribution_column")})
    sens = {(key(r), r["column_name"]): r for r in raw.get("sensitivity", [])}
    columns = []
    for r in raw.get("columns", []):
        c = sens.get((key(r), r["column_name"]), {})
        columns.append({**r, "comment": desc.get((key(r), r["column_name"])),
                        "classification": [x for x in (c.get("label"), c.get("information_type")) if x]})
    policies = [{**r, "policy_name": f"{r['table_schema']}.{r['table_name']}.{r['column_name']}.mask",
                 "type": "dynamic_data_masking", "definition": r.get("masking_function")} for r in raw.get("masking", [])]
    policies += [{**r, "column_name": None, "type": "row_level_security", "definition": r.get("predicate_definition")}
                 for r in raw.get("security_policies", [])]
    lineage = []
    for r in raw.get("dependencies", []):
        if r["referencing_type"].strip() == "V":
            lineage.append({"source_table_full_name": f"{db}.{r['referenced_schema']}.{r['referenced_name']}",
                            "target_table_full_name": f"{db}.{r['referencing_schema']}.{r['referencing_name']}",
                            "events": 1, "origin": "sys.sql_expression_dependencies (view)"})
    for r in raw.get("modules", []):
        for (ss, sn), (ts, tn) in procedure_lineage(r.get("definition") or "", r["schema_name"]):
            lineage.append({"source_table_full_name": f"{db}.{ss}.{sn}", "target_table_full_name": f"{db}.{ts}.{tn}",
                            "events": 1, "origin": f"stored procedure {r['schema_name']}.{r['object_name']}"})
    return {"source": "sqlserver", "tables": tables, "columns": columns, "keys": raw.get("keys", []),
            "table_lineage": lineage, "policies": policies, "errors": errors or []}
