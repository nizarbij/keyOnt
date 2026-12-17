"""Business metadata in spreadsheets and documents: glossaries, data dictionaries, column
inventories and lineage mapping sheets, from CSV, Excel, JSON or YAML (see `tabular.py`).

- glossary / dictionary: a row describes a table (concept), a column (attribute) or a metric
  (no table): labels in English and French, definition, synonyms, classification, unit, owner;
- inventory: table, column, data type, nullability (an exported schema);
- lineage mapping: source table (and column) -> target table (and column), with the rule;
- access (RBAC): a role or group may read or write a table, a whole schema, or a column.
"""
from __future__ import annotations

import re
from typing import Any

from ..catalog import Asset, AssetKind, Catalog, EdgeKind, column_id, table_id
from ..models import Evidence
from ..naming import slug
from .tabular import RecordSet, mapping

SOURCE = "dictionary"
_YES = {"y", "yes", "true", "1", "x", "oui", "o", "vrai"}
# Only explicit personal-data values mean PII; "Confidential" is a sensitivity level, kept as given.
_PII_WORDS = {"pii", "personal", "personal data", "personnel", "personnelle", "donnees personnelles",
              "renseignements personnels", "spi", "phi"}


def _getter(row: dict, m: dict[str, str]):
    return lambda key: str(row.get(m.get(key, ""), "") or "").strip()


def _classification(raw: str, header: str | None) -> list[str]:
    """'PII', 'Confidential', or a yes/no column named PII / Privacy."""
    if not raw:
        return []
    if raw.lower() in _YES:
        return ["PII"] if header and re.search(r"(?i)pii|priva|personal|sensib|sensit", header) else []
    if raw.lower() in ("n", "no", "false", "0", "non", "faux", "public"):
        return []
    return ["PII"] if raw.lower() in _PII_WORDS else [raw]


def _table(catalog: Catalog, name: str, default_db: str | None) -> str | None:
    """A known table id, or a new one for a qualified name from the sheet."""
    if not name:
        return None
    if tid := catalog.resolve_table(name):
        return tid
    parts = name.lower().replace("[", "").replace("]", "").split(".")
    if len(parts) == 3:
        return table_id(".".join(parts))
    return None


def read_glossary(rs: RecordSet, rel: str, catalog: Catalog) -> int:
    """Terms and their links to tables and columns. Returns the number of terms."""
    m = mapping(rs.headers)
    count = 0
    for row, line in zip(rs.rows, rs.lines or [None] * len(rs.rows)):
        get = _getter(row, m)
        table, column, term = get("table"), get("column"), get("term")
        if not (table or term):
            continue
        kind = get("kind").lower() or ("attribute" if column else "concept" if table else "metric")
        name = term or (f"{table}.{column}" if column else table)
        ev = Evidence(source=f"{rel}#{rs.name.split('#', 1)[1]}" if "#" in rs.name else rel, line=line,
                      detail="data dictionary")
        classes = _classification(get("classification"), m.get("classification"))
        props = {k: v for k, v in {
            "kind": kind, "label_en": get("label_en"), "label_fr": get("label_fr"), "definition": get("definition"),
            "synonyms": [s.strip() for s in re.split(r"[;,|]", get("synonyms")) if s.strip()],
            "unit": get("unit"), "steward": get("steward"),
        }.items() if v}
        tid = catalog.resolve_table(table) if table else None
        target = catalog.column(tid, column) if tid and column else catalog.assets.get(tid) if tid else None
        term_asset = catalog.add(Asset(
            id=f"term:{slug(name)}", kind=AssetKind.term, name=name, description=get("definition") or None,
            owner=get("owner") or None, classification=classes,
            properties=props | ({"table": table} if table and not tid else {}), evidence=[ev]), SOURCE)
        if target is not None:
            catalog.link(term_asset.id, target.id, EdgeKind.describes, ev)
            catalog.add(Asset(id=target.id, kind=target.kind, name=target.name,
                              data_type=(get("data_type").lower() or None) if target.kind == AssetKind.column else None,
                              description=get("definition") or None, owner=get("owner") or None,
                              classification=classes,
                              properties={k: props[k] for k in ("unit", "label_fr", "label_en") if k in props},
                              evidence=[ev]), SOURCE)
        count += 1
    return count


def read_inventory(rs: RecordSet, rel: str, catalog: Catalog, default_db: str | None = None) -> int:
    """An exported schema: columns with types. Tables must be known or fully qualified."""
    m = mapping(rs.headers)
    required = bool(m.get("nullable")) and re.search(r"(?i)mandatory|required|obligatoire", m["nullable"] or "")
    count = 0
    for row, line in zip(rs.rows, rs.lines or [None] * len(rs.rows)):
        get = _getter(row, m)
        tid = _table(catalog, get("table"), default_db)
        if not tid or not get("column"):
            continue
        props: dict[str, Any] = {}
        if get("nullable"):
            yes = get("nullable").lower() in _YES
            props["nullable"] = not yes if required else yes
        catalog.add_table(tid.split(":", 1)[1], SOURCE)
        catalog.add_column(tid.split(":", 1)[1], get("column"), SOURCE, data_type=get("data_type").lower() or None,
                           description=get("definition") or None, properties=props,
                           classification=_classification(get("classification"), m.get("classification")),
                           evidence=[Evidence(source=rel, line=line, detail="column inventory")])
        count += 1
    return count


def read_lineage_mapping(rs: RecordSet, rel: str, catalog: Catalog, default_db: str | None = None) -> int:
    """Source-to-target mapping sheets (the classic ETL specification). Returns links added."""
    m = mapping(rs.headers)
    count = 0
    for row, line in zip(rs.rows, rs.lines or [None] * len(rs.rows)):
        get = _getter(row, m)
        src, dst = _table(catalog, get("source_table"), default_db), _table(catalog, get("target_table"), default_db)
        if not (src and dst) or src == dst:
            continue
        rule = get("transformation")
        ev = Evidence(source=rel, line=line, detail="lineage mapping" + (f": {rule[:80]}" if rule else ""))
        s_fqn, d_fqn = src.split(":", 1)[1], dst.split(":", 1)[1]
        catalog.add_table(s_fqn, SOURCE)
        catalog.add_table(d_fqn, SOURCE)
        catalog.link(dst, src, EdgeKind.derives_from, ev)
        if get("source_column") and get("target_column"):
            catalog.add_column(s_fqn, get("source_column"), SOURCE)
            catalog.add_column(d_fqn, get("target_column"), SOURCE)
            catalog.link(column_id(d_fqn, get("target_column")), column_id(s_fqn, get("source_column")),
                         EdgeKind.derives_from, ev)
        count += 1
    return count


def read_access(rs: RecordSet, rel: str, catalog: Catalog, default_db: str | None = None) -> int:
    """Access rights: each role becomes an access policy that secures the tables (or columns) it may use.

    A schema name grants every known table of that schema. Returns the number of grants read."""
    m = mapping(rs.headers)
    count = 0
    for row, line in zip(rs.rows, rs.lines or [None] * len(rs.rows)):
        get = _getter(row, m)
        role, target = get("role"), get("table")
        if not role or not target:
            continue
        tid = _table(catalog, target, default_db)
        prefix = target.lower().replace("[", "").replace("]", "") + "."
        tables = [tid] if tid else [a.id for a in catalog.of_kind(AssetKind.table)
                                    if a.id.split(":", 1)[1].startswith(prefix) or
                                    a.id.split(":", 1)[1].split(".", 1)[-1].startswith(prefix)]
        if not tables:
            continue
        privilege = get("privilege")
        ev = Evidence(source=rel, line=line, detail=f"access: {role}" + (f" {privilege}" if privilege else ""))
        pid = f"policy:role:{slug(role)}"
        policy = catalog.add(Asset(id=pid, kind=AssetKind.policy, name=role, properties={"type": "access_role"},
                                   evidence=[ev]), SOURCE)
        privileges = set(policy.properties.get("privileges", [])) | ({privilege} if privilege else set())
        policy.properties["privileges"] = sorted(privileges)
        for t in tables:
            column = get("column")
            if column:
                col = catalog.add_column(t.split(":", 1)[1], column, SOURCE)
                catalog.link(pid, col.id, EdgeKind.secures, ev)
            else:
                catalog.link(pid, t, EdgeKind.secures, ev)
        count += 1
    return count
