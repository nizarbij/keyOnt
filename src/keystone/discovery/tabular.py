"""Read any metadata file a customer hands over, in whatever layout, as record sets.

Formats: CSV / TSV / TXT (delimiter sniffed: , ; tab |), Excel (.xlsx / .xlsm, every sheet,
title rows above the header skipped), Markdown data catalogs (pipe tables under a heading naming
the table), JSON (list of objects, object of lists, object of
objects), JSON Lines, and YAML (same shapes). Each record set keeps its rows and the line
(or sheet row) where each row starts, for evidence.

What a record set *means* (glossary, column inventory, lineage mapping, query log) is decided
by `classify` from its headers, in English or French. Files in a structured format another
reader owns (dbt, metric views, Snowflake semantic models, Unity Catalog exports, keystone.yml)
are left to that reader.
"""
from __future__ import annotations

import csv
import io
import json
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

import yaml

TABULAR = (".csv", ".tsv", ".txt", ".xlsx", ".xlsm", ".json", ".jsonl", ".ndjson", ".yaml", ".yml", ".md", ".markdown")
_STRUCTURED_KEYS = {"models", "sources", "seeds", "snapshots", "exposures", "semantic_models", "saved_queries",
                    "unit_tests", "macros", "version", "tables", "measures", "joins", "fields", "source",
                    "base_table", "verified_queries", "domain", "concepts", "name", "on", "jobs", "steps"}


@dataclass
class RecordSet:
    name: str                       # file, or file#sheet / file#key
    rows: list[dict[str, Any]]
    lines: list[int | None] = field(default_factory=list)

    @property
    def headers(self) -> list[str]:
        seen: dict[str, None] = {}
        for r in self.rows[:50]:
            seen.update(dict.fromkeys(r))
        return list(seen)


class MissingDependency(RuntimeError):
    pass


def norm(header: Any) -> str:
    """'Nom de la table ' -> 'nom_de_la_table'; accents removed."""
    text = unicodedata.normalize("NFKD", str(header)).encode("ascii", "ignore").decode()
    return "_".join(text.strip().lower().replace("-", " ").replace("/", " ").split())


def read_text(path: Path) -> str:
    """UTF-8, or Windows-1252: what Excel writes for "CSV (semicolon)" on French and English Windows."""
    data = path.read_bytes()
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def _csv(path: Path) -> Iterator[RecordSet]:
    text = read_text(path)
    if not text.strip():
        return
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel_tab if path.suffix.lower() == ".tsv" else csv.excel
    reader = csv.reader(io.StringIO(text), dialect)
    rows = list(reader)
    yield _from_grid(path.name, rows, first_line=1)


def _from_grid(name: str, grid: list[list[Any]], first_line: int) -> RecordSet:
    """Header = the first row with at least two non-empty cells (skips titles above a table)."""
    start = next((i for i, row in enumerate(grid) if sum(1 for c in row if str(c or "").strip()) >= 2), None)
    if start is None:
        return RecordSet(name, [])
    headers = [str(h or "").strip() for h in grid[start]]
    rows, lines = [], []
    for i, row in enumerate(grid[start + 1:], start=start + 1):
        values = {h: ("" if v is None else str(v).strip()) for h, v in zip(headers, row) if h}
        if any(values.values()):
            rows.append(values)
            lines.append(first_line + i)
    return RecordSet(name, rows, lines)


def _excel(path: Path) -> Iterator[RecordSet]:
    try:
        import openpyxl  # pip install keystone-ontology[xlsx]
    except ImportError as exc:
        raise MissingDependency(f"{path.name}: Excel needs openpyxl (pip install \"keystone-ontology[xlsx]\")") from exc
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        for ws in wb.worksheets:
            grid = [list(r) for r in ws.iter_rows(values_only=True)]
            rs = _from_grid(f"{path.name}#{ws.title}", grid, first_line=1)
            if rs.rows:
                yield rs
    finally:
        wb.close()


def _records_in(data: Any, name: str) -> Iterator[RecordSet]:
    """Lists of objects anywhere near the top, or an object of objects keyed by term."""
    if isinstance(data, list):
        rows = [r for r in data if isinstance(r, dict)]
        if rows and len(rows) >= len(data) / 2:
            yield RecordSet(name, [_flat(r) for r in rows], [None] * len(rows))
        return
    if not isinstance(data, dict):
        return
    values = list(data.values())
    if values and all(isinstance(v, dict) for v in values) and len(values) >= 2:
        # {Customer: {definition: ...}, Account: {...}}: the key is the term
        yield RecordSet(name, [{"term": k, **_flat(v)} for k, v in data.items()], [None] * len(values))
        return
    for key, value in data.items():
        if isinstance(value, (list, dict)):
            yield from _records_in(value, f"{name}#{key}")


def _flat(row: dict) -> dict:
    """Nested values become text; lists of scalars become '; '-joined text (synonyms)."""
    out = {}
    for k, v in row.items():
        if isinstance(v, list) and all(not isinstance(x, (dict, list)) for x in v):
            out[k] = "; ".join(str(x) for x in v)
        elif isinstance(v, dict):
            out[k] = json.dumps(v, ensure_ascii=False)
        else:
            out[k] = "" if v is None else v
    return out


_MD_TABLE_NAME = re.compile(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+|[A-Za-z]\w*_\w+")
_MD_PURPOSE = re.compile(r"^\W*(?:purpose|description|definition|d[ée]finition|objet|objectif)\W*\s*:?\s*\**\s*(.+)$", re.I)


def _markdown(path: Path) -> Iterator[RecordSet]:
    """Data catalogs written in Markdown: a heading names the table (`### gold.dim_customers`),
    a 'Purpose:' line describes it, a pipe table describes its columns. Only tables that read as
    metadata (a dictionary, an inventory) are kept: other Markdown tables are documentation."""
    lines = read_text(path).splitlines()
    table, described, i = None, RecordSet(f"{path.name}#tables", []), 0
    while i < len(lines):
        line = lines[i].strip()
        if line.startswith("#"):
            m = _MD_TABLE_NAME.search(line.replace("*", "").replace("`", ""))
            table = m.group(0) if m else None
        elif table and (p := _MD_PURPOSE.match(line.lstrip("-* "))):
            described.rows.append({"table": table, "description": p.group(1).strip()})
            described.lines.append(i + 1)
        elif line.startswith("|") and i + 1 < len(lines) and re.fullmatch(r"\|?[\s:|-]+\|?", lines[i + 1].strip()):
            grid, first = [], i
            while i < len(lines) and lines[i].strip().startswith("|"):
                if i != first + 1:  # the |---| separator
                    grid.append([c.strip().strip("`*") for c in lines[i].strip().strip("|").split("|")])
                i += 1
            rs = _from_grid(f"{path.name}#{table or first + 1}", grid, first_line=first + 1)
            if table and "table" not in mapping(rs.headers):
                rs.rows = [{"table": table, **r} for r in rs.rows]
            if rs.rows and classify(rs):
                yield rs
            continue
        i += 1
    if described.rows:
        yield described


def _structured(data: Any) -> bool:
    """A format another reader owns (dbt, metric view, semantic model, export, ONTOGEN YAML)."""
    if isinstance(data, dict):
        keys = {str(k) for k in data}
        if {"tables", "columns"} <= keys or keys & {"models", "sources", "semantic_models", "exposures",
                                                     "concepts", "measures", "base_table"}:
            return True
        if "version" in keys and keys & {"metrics", "source", "joins", "fields"}:
            return True
        tables = data.get("tables")
        if isinstance(tables, list) and any(isinstance(t, dict) and "base_table" in t for t in tables):
            return True  # Snowflake semantic model
    return False


def records(path: Path) -> Iterator[RecordSet]:
    """Every record set in a file. Raises MissingDependency for Excel without openpyxl."""
    suffix = path.suffix.lower()
    if suffix in (".csv", ".tsv", ".txt"):
        yield from _csv(path)
    elif suffix in (".xlsx", ".xlsm"):
        yield from _excel(path)
    elif suffix in (".md", ".markdown"):
        yield from _markdown(path)
    elif suffix in (".jsonl", ".ndjson"):
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
        yield RecordSet(path.name, [_flat(r) for r in rows if isinstance(r, dict)], list(range(1, len(rows) + 1)))
    elif suffix in (".json", ".yaml", ".yml"):
        text = path.read_text(encoding="utf-8-sig", errors="replace")
        try:
            data = json.loads(text) if suffix == ".json" else yaml.safe_load(text)
        except (json.JSONDecodeError, yaml.YAMLError):
            return
        if not _structured(data):
            yield from _records_in(data, path.name)


# --- classification ------------------------------------------------------------------------

ALIASES = {
    "table": ("table", "table_name", "physical_table", "entity_table", "nom_de_la_table", "nom_table", "dataset",
              "object", "objet", "tablename"),
    "column": ("column", "column_name", "field", "field_name", "physical_column", "colonne", "nom_de_la_colonne",
               "champ", "attribute_name", "columnname"),
    "term": ("term", "business_term", "concept", "terme", "terme_metier", "glossary_term", "entity", "entite"),
    "kind": ("kind", "term_type", "type_of_term", "type_de_terme"),
    "label_en": ("label_en", "english", "label", "name_en", "english_label", "libelle_en"),
    "label_fr": ("label_fr", "french", "libelle", "libelle_fr", "name_fr", "french_label", "nom_fr"),
    "definition": ("definition", "business_definition", "description", "desc", "meaning", "description_metier",
                   "definition_metier"),
    "synonyms": ("synonyms", "aliases", "synonymes", "also_known_as", "alias"),
    "classification": ("classification", "sensitivity", "data_classification", "sensibilite", "confidentiality",
                       "confidentialite", "pii", "privacy"),
    "unit": ("unit", "unit_of_measure", "unite", "uom"),
    "owner": ("owner", "data_owner", "proprietaire", "business_owner", "responsable", "owned_by"),
    "steward": ("steward", "data_steward", "intendant", "gestionnaire"),
    "data_type": ("data_type", "datatype", "type", "type_de_donnees", "column_type", "sql_type"),
    "nullable": ("nullable", "is_nullable", "null", "obligatoire", "mandatory", "required"),
    "source_table": ("source_table", "from_table", "upstream", "upstream_table", "table_source", "source",
                     "source_entity", "entite_source", "source_dataset"),
    "target_table": ("target_table", "to_table", "downstream", "downstream_table", "table_cible", "target",
                     "destination", "destination_table", "target_entity", "entite_cible", "target_dataset"),
    "source_column": ("source_column", "from_column", "colonne_source", "upstream_column"),
    "target_column": ("target_column", "to_column", "colonne_cible", "downstream_column"),
    "transformation": ("transformation", "rule", "regle", "logic", "mapping_rule", "job", "pipeline", "process",
                       "transformation_logic", "pipeline_job", "logique", "notebook"),
    "layer": ("layer", "couche", "tier", "medallion_layer", "medallion", "zone", "niveau"),
    "primary_key": ("primary_key", "cle_primaire", "pk", "primary_keys", "cles_primaires", "business_key",
                    "cle_metier", "unique_key", "cle_unique", "grain", "identifiant", "key", "cle"),
    "foreign_key": ("foreign_key", "foreign_keys", "fk", "cle_etrangere", "cles_etrangeres", "references", "reference"),
    "schema": ("schema", "schema_name", "lakehouse", "database", "base_de_donnees", "base", "catalog", "catalogue"),
    "group": ("group", "entra_id_group_or_mi", "entra_id_group", "groupe_entra_id_mi", "groupe_entra_id",
              "aad_group", "azure_ad_group", "groupe_securite", "managed_identity", "identity", "identite"),
    "statement_text": ("statement_text", "query_text", "sql", "statement", "query", "requete"),
    "count": ("count", "executions", "runs", "nb"),
    "role": ("role", "role_name", "ad_group", "security_group", "groupe_ad", "groupe", "grantee", "principal",
             "role_metier", "business_role", "persona"),
    "privilege": ("privilege", "privileges", "permission", "permissions", "access_level", "droit", "droits",
                  "niveau_acces", "grant"),
}


def mapping(headers: list[str]) -> dict[str, str]:
    normed = {norm(h): h for h in headers if str(h).strip()}
    out: dict[str, str] = {}
    for key, aliases in ALIASES.items():
        for a in aliases:
            if a in normed and normed[a] not in out.values():
                out[key] = normed[a]
                break
    return out


_SQL_START = re.compile(r"\s*\(?\s*(SELECT|WITH|INSERT|UPDATE|DELETE|MERGE|CREATE|EXEC|CALL)\b", re.I)


def _holds_sql(rs: RecordSet, column: str) -> bool:
    values = [str(r.get(column) or "") for r in rs.rows[:50]]
    values = [v for v in values if v.strip()]
    return bool(values) and sum(1 for v in values if _SQL_START.match(v)) >= len(values) / 2


_PRIVILEGE = re.compile(r"(?i)^\s*(owner|contributor|reader|read|write|admin|administrator|member|viewer|deny|denied|"
                        r"select|usage|modify|manage|all|full|none|aucun|aucune|lecture|ecriture|écriture|propri|"
                        r"key vault|storage blob|secrets?|officer|user|r/w|rw|ro)\b")


def _privilege_columns(rs: RecordSet, m: dict[str, str]) -> list[str]:
    """Columns whose values are privileges (Owner, Reader, Deny...): the targets of a wide access matrix."""
    taken = {m.get("role"), m.get("group")}
    out = []
    for h in rs.headers:
        if h in taken or not str(h).strip():
            continue
        values = [str(r.get(h) or "").strip() for r in rs.rows[:50]]
        values = [v for v in values if v]
        if values and sum(1 for v in values if _PRIVILEGE.match(v)) >= 0.7 * len(values):
            out.append(h)
    return out


def classify(rs: RecordSet) -> str | None:
    """'query_history' | 'lineage' | 'tables' | 'access_matrix' | 'glossary' | 'inventory' | 'access' | None."""
    m = mapping(rs.headers)
    if "statement_text" in m and _holds_sql(rs, m["statement_text"]):
        return "query_history"
    m.pop("statement_text", None)  # 'statement' can be a financial statement (Assets, Liabilities)
    if "source_table" in m and "target_table" in m:
        return "lineage"
    if "table" in m and "column" not in m and ("primary_key" in m or "layer" in m):
        return "tables"  # a catalogue of tables: layer, keys, owner, description
    if ("role" in m or "group" in m) and "table" not in m and len(_privilege_columns(rs, m)) >= 2:
        return "access_matrix"  # one row per role, one column per target holding its privileges
    describing = {"definition", "owner", "classification", "label_fr", "label_en", "synonyms", "steward", "unit"}
    if ("term" in m or "table" in m) and describing & set(m):
        return "glossary"
    if "table" in m and "column" in m and "data_type" in m:
        return "inventory"
    if "role" in m and "table" in m:
        return "access"
    return None
