"""Power BI reader: PBIP / Analysis Services semantic models in TMDL or model.bim (TMSL JSON):
tables, columns, measures, relationships and row-level security roles.

Measures can be one line, multi-line (continuation lines indented deeper than the
properties), or fenced with three backticks. `///` lines document the next object.
Names may be quoted with single quotes, where '' escapes a quote.
"""
from __future__ import annotations

import json
import re
import textwrap
from dataclasses import dataclass, field
from pathlib import Path

from ..catalog import Asset, AssetKind, Catalog, EdgeKind, column_id, fqn
from ..models import Evidence

SOURCE = "powerbi"
_NAME = r"'(?:[^']|'')+'|[^\s=]+"
_TABLE = re.compile(rf"^table\s+({_NAME})\s*$")
_MEASURE = re.compile(rf"^(\s*)measure\s+({_NAME})\s*=\s*(.*)$")
_COLUMN = re.compile(rf"^(\s*)column\s+({_NAME})(?:\s*=\s*(.*))?$")
_PARTITION = re.compile(rf"^(\s*)partition\s+({_NAME})\s*=\s*(\w+)")
_PARAMETER = re.compile(r'^expression\s+(\w+)\s*=\s*"([^"]*)"')
# Power Query navigation to a table: Source{[Name="GOLD", Kind="Schema"]}, Source{[Schema="dbo", Item="Sales"]}
_NAV = re.compile(r'\[\s*Name\s*=\s*("[^"]*"|\w+)\s*,\s*Kind\s*=\s*"(Database|Schema|Table|View)"\s*\]', re.I)
_NAV_ITEM = re.compile(r'\[\s*Schema\s*=\s*"([^"]*)"\s*,\s*Item\s*=\s*"([^"]*)"\s*\]', re.I)
_RELATIONSHIP = re.compile(r"^relationship\s+(\S+)")
_ROLE = re.compile(rf"^role\s+({_NAME})\s*$")
_TABLE_PERMISSION = re.compile(rf"^(\s*)tablePermission\s+({_NAME})\s*=\s*(.*)$")
# Measures that build text, colours or SVG for a visual: catalogued, never treated as metrics.
_PRESENTATION = re.compile(r'(?i)\b(?:FORMAT|RGBA?|UNICHAR|CONCATENATEX|HSL)\s*\(|data:image/svg|<svg|"#[0-9a-f]{3,8}"')
_PRESENTATION_FOLDER = re.compile(r"(?i)format|colou?r|svg|title|label|tooltip|\bui\b|visual")
_PROP = re.compile(r"^\s*(\w+)\s*:\s*(.*)$")
_OBJECT = re.compile(r"^\s*(measure|column|partition|hierarchy|annotation|changedProperty|calculationGroup)\b")
_COLREF = re.compile(r"('(?:[^']|'')+'|[A-Za-z_][\w.]*)\s*\[([^\]]+)\]")
_MEASUREREF = re.compile(r"(?<![\w'\]])\[([^\]]+)\]")
_QUALIFIED = re.compile(r"^('(?:[^']|'')+'|[^.]+)\.('(?:[^']|'')+'|.+)$")


@dataclass
class TmdlMeasure:
    table: str
    name: str
    expression: str
    line: int
    file: Path
    properties: dict[str, str] = field(default_factory=dict)
    description: str | None = None


@dataclass
class TmdlColumn:
    table: str
    name: str
    line: int
    file: Path
    properties: dict[str, str] = field(default_factory=dict)
    description: str | None = None


@dataclass
class TmdlRelationship:
    name: str
    line: int
    file: Path
    properties: dict[str, str] = field(default_factory=dict)


@dataclass
class TmdlRole:
    name: str
    line: int | None
    file: Path
    permissions: dict[str, str] = field(default_factory=dict)  # table -> DAX row filter
    model_permission: str | None = None


@dataclass
class TmdlModel:
    name: str
    path: Path
    measures: list[TmdlMeasure] = field(default_factory=list)
    columns: list[TmdlColumn] = field(default_factory=list)
    relationships: list[TmdlRelationship] = field(default_factory=list)
    roles: list[TmdlRole] = field(default_factory=list)
    partitions: list[tuple[str, str, int, Path]] = field(default_factory=list)  # table, source text, line, file
    parameters: dict[str, str] = field(default_factory=dict)  # expression Name = "literal"


def measure_purpose(expression: str, display_folder: str | None = None) -> str:
    """'presentation' for measures that format text, colours or SVG for a visual; else 'metric'."""
    text = expression.strip()
    if display_folder and _PRESENTATION_FOLDER.search(display_folder):
        return "presentation"
    if _PRESENTATION.search(text) or (text.startswith('"') and text.endswith('"')):
        return "presentation"
    return "metric"


def unquote(name: str) -> str:
    name = name.strip()
    if len(name) >= 2 and name[0] == name[-1] == "'":
        return name[1:-1].replace("''", "'")
    return name


def _level(line: str) -> int:
    ws = line[: len(line) - len(line.lstrip())]
    return ws.count("\t") + ws.count(" ") // 4


def parse_tmdl(path: Path, model: TmdlModel) -> None:
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    table: str | None = None
    doc: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if stripped.startswith("///"):
            doc.append(stripped[3:].strip())
            i += 1
            continue
        description = " ".join(doc) or None
        if m := _TABLE.match(line):
            table, doc, i = unquote(m.group(1)), [], i + 1
            continue
        if (m := _MEASURE.match(line)) and table:
            level = _level(line)
            expr, j = _expression(lines, i, m.group(3).strip(), level)
            props, j = _properties(lines, j, level)
            model.measures.append(TmdlMeasure(table, unquote(m.group(2)), expr, i + 1, path, props, description))
            doc, i = [], j
            continue
        if (m := _PARTITION.match(line)) and table:
            level = _level(line)
            j = i + 1
            body = []
            while j < len(lines) and (not lines[j].strip() or _level(lines[j]) > level):
                body.append(lines[j])
                j += 1
            model.partitions.append((table, "\n".join(body), i + 1, path))
            doc, i = [], j
            continue
        if m := _PARAMETER.match(line):
            model.parameters[m.group(1)] = m.group(2)
        if (m := _COLUMN.match(line)) and table:
            level = _level(line)
            props, j = _properties(lines, i + 1, level)
            if m.group(3):
                props.setdefault("expression", m.group(3).strip())
            model.columns.append(TmdlColumn(table, unquote(m.group(2)), i + 1, path, props, description))
            doc, i = [], j
            continue
        if m := _ROLE.match(line):
            role = TmdlRole(unquote(m.group(1)), i + 1, path)
            j = i + 1
            while j < len(lines) and (not lines[j].strip() or _level(lines[j]) > 0):
                if tp := _TABLE_PERMISSION.match(lines[j]):
                    expr, j = _expression(lines, j, tp.group(3).strip(), _level(lines[j]))
                    role.permissions[unquote(tp.group(2))] = expr
                    continue
                if (pm := _PROP.match(lines[j])) and pm.group(1) == "modelPermission":
                    role.model_permission = pm.group(2).strip()
                j += 1
            model.roles.append(role)
            doc, i, table = [], j, None
            continue
        if m := _RELATIONSHIP.match(line):
            props, j = _properties(lines, i + 1, 0)
            model.relationships.append(TmdlRelationship(m.group(1), i + 1, path, props))
            doc, i = [], j
            continue
        if stripped:
            doc = []
        i += 1


def _expression(lines: list[str], i: int, rest: str, level: int) -> tuple[str, int]:
    j = i + 1
    if rest.startswith("```"):
        body = [rest[3:]] if rest[3:].strip() else []
        while j < len(lines) and "```" not in lines[j]:
            body.append(lines[j])
            j += 1
        if j < len(lines):
            before = lines[j].split("```")[0]
            if before.strip():
                body.append(before)
            j += 1
        return textwrap.dedent("\n".join(body)).strip(), j
    if rest:
        return rest, j
    body = []
    while j < len(lines):
        line = lines[j]
        if not line.strip():
            nxt = next((k for k in range(j + 1, len(lines)) if lines[k].strip()), None)
            if nxt is not None and _level(lines[nxt]) > level + 1:
                body.append("")
                j += 1
                continue
            break
        lvl = _level(line)
        if lvl > level + 1 or (lvl == level + 1 and not _PROP.match(line) and not _OBJECT.match(line)):
            body.append(line.expandtabs(4))
            j += 1
        else:
            break
    return textwrap.dedent("\n".join(body)).strip(), j


def _properties(lines: list[str], j: int, level: int) -> tuple[dict[str, str], int]:
    props: dict[str, str] = {}
    while j < len(lines):
        line = lines[j]
        if not line.strip():
            j += 1
            continue
        if _level(line) <= level:
            break
        if _level(line) == level + 1 and (m := _PROP.match(line)):
            props[m.group(1)] = m.group(2).strip()
        elif _level(line) == level + 1 and re.fullmatch(r"\s*(is[A-Z]\w*)\s*", line):
            props[line.strip()] = "true"
        j += 1
    return props, j


def partition_source(text: str, parameters: dict[str, str]) -> list[str] | None:
    """The warehouse table a partition reads: [database?, schema, table]. Power Query navigation steps
    (Snowflake, Databricks, SQL Server...) or Direct Lake's schemaName / entityName; parameters resolved."""
    value = lambda v: v.strip('"') if v.startswith('"') else parameters.get(v, v)  # noqa: E731
    steps = {kind.lower(): value(name) for name, kind in _NAV.findall(text)}
    table = steps.get("table") or steps.get("view")
    if table:
        return [p for p in (steps.get("database"), steps.get("schema"), table) if p]
    if item := _NAV_ITEM.findall(text):
        return [item[-1][0], item[-1][1]]
    entity = re.search(r"^\s*entityName\s*:\s*(.+)$", text, re.M)
    if entity:
        schema = re.search(r"^\s*schemaName\s*:\s*(.+)$", text, re.M)
        return [p.strip().strip("'\"") for p in ((schema.group(1),) if schema else ()) + (entity.group(1),)]
    return None


def split_column_ref(ref: str) -> tuple[str, str] | None:
    m = _QUALIFIED.match(ref.strip())
    return (unquote(m.group(1)), unquote(m.group(2))) if m else None


def dax_references(expr: str) -> tuple[list[tuple[str, str]], list[str]]:
    """Column references `table[column]` and measure references `[Measure]` in a DAX expression."""
    no_strings = re.sub(r'"(?:[^"]|"")*"', '""', expr)
    cols = [(unquote(t), c) for t, c in _COLREF.findall(no_strings)]
    measures = _MEASUREREF.findall(_COLREF.sub("", no_strings))
    return cols, measures


def parse_bim(path: Path) -> TmdlModel:
    """model.bim (TMSL JSON), used by older PBIP projects and Analysis Services."""
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    model = TmdlModel(path.parent.name.removesuffix(".Dataset").removesuffix(".SemanticModel"), path.parent)
    body = data.get("model", data)
    text = lambda v: "\n".join(v) if isinstance(v, list) else str(v or "")  # noqa: E731
    for t in body.get("tables", []):
        for c in t.get("columns", []):
            props = {k: str(c[k]) for k in ("dataType", "sourceColumn") if c.get(k)}
            if c.get("isKey"):
                props["isKey"] = "true"
            if c.get("expression"):
                props["expression"] = text(c["expression"])
            model.columns.append(TmdlColumn(t["name"], c["name"], None, path, props, c.get("description")))
        for m in t.get("measures", []):
            props = {k: str(m[k]) for k in ("formatString", "displayFolder") if m.get(k)}
            model.measures.append(TmdlMeasure(t["name"], m["name"], text(m.get("expression")).strip(), None, path,
                                              props, text(m.get("description")) or None))
    q = lambda name: "'" + name.replace("'", "''") + "'"  # noqa: E731
    for r in body.get("relationships", []):
        props = {"fromColumn": f"{q(r['fromTable'])}.{q(r['fromColumn'])}",
                 "toColumn": f"{q(r['toTable'])}.{q(r['toColumn'])}"}
        if r.get("isActive") is False:
            props["isActive"] = "false"
        if r.get("fromCardinality"):
            props["fromCardinality"] = r["fromCardinality"]
        model.relationships.append(TmdlRelationship(r.get("name", ""), None, path, props))
    for role in body.get("roles", []):
        model.roles.append(TmdlRole(role["name"], None, path,
                                    {tp["name"]: text(tp.get("filterExpression")) for tp in role.get("tablePermissions", [])
                                     if tp.get("filterExpression")}, role.get("modelPermission")))
    return model


def _skip(path: Path, root: Path, exclude: tuple[str, ...]) -> bool:
    return any(p in exclude for p in path.relative_to(root).parts[:-1])


def read_models(root: Path, exclude: tuple[str, ...] = ()) -> list[TmdlModel]:
    models: dict[Path, TmdlModel] = {}
    bims = [parse_bim(b) for b in sorted(root.rglob("model.bim")) if not _skip(b, root, exclude)]
    for tmdl in sorted(root.rglob("*.tmdl")):
        if _skip(tmdl, root, exclude):
            continue
        # A model root is a *.SemanticModel folder or a folder holding model.tmdl / database.tmdl;
        # loose .tmdl files elsewhere are snippets or templates.
        home = next((p for p in tmdl.parents if p.name.endswith(".SemanticModel")
                     or (p / "model.tmdl").exists() or (p / "database.tmdl").exists()), None)
        if home is None:
            continue
        if home.name == "definition":
            home = home.parent
        model = models.setdefault(home, TmdlModel(home.name.removesuffix(".SemanticModel"), home))
        parse_tmdl(tmdl, model)
    return [*models.values(), *bims]


def read_powerbi(root: Path, catalog: Catalog, exclude: tuple[str, ...] = ()) -> int:
    """Read every semantic model (TMDL or model.bim) under `root` into the catalog. Returns the measure count."""
    rel = lambda p: p.relative_to(root).as_posix()  # noqa: E731
    total = 0
    for model in read_models(root, exclude):
        sm = catalog.add(Asset(id=f"semantic_model:{model.name}", kind=AssetKind.semantic_model,
                               name=model.name, evidence=[Evidence(source=rel(model.path), detail="Power BI model")]),
                         SOURCE)
        tables: dict[str, str] = {}

        def resolve(table: str) -> str:
            if table not in tables:
                tid = catalog.resolve_table(table)
                if tid is None:
                    tid = catalog.add_table(f"powerbi.{model.name}.{table}".lower(), SOURCE,
                                            properties={"original_name": table}).id
                tables[table] = fqn(tid)
                catalog.link(sm.id, tid, EdgeKind.uses)
            return tables[table]

        for col in model.columns:
            physical = col.properties.get("sourceColumn", col.name).strip('"')
            catalog.add_column(resolve(col.table), physical, SOURCE, description=col.description,
                               data_type=col.properties.get("dataType"),
                               properties={k: v for k, v in {
                                   "powerbi_name": col.name if physical != col.name else None,
                                   "primary_key": True if col.properties.get("isKey") == "true" else None,
                               }.items() if v},
                               evidence=[Evidence(source=rel(col.file), line=col.line, detail="Power BI column")])
        for m in model.measures:
            mid = f"measure:{model.name}.{m.name}"
            cols, refs = dax_references(m.expression)
            unresolved = []
            for t, c in cols:
                tfqn = resolve(t)
                if catalog.column(f"table:{tfqn}", c) is None:
                    unresolved.append(f"{t}[{c}]")
            catalog.add(Asset(
                id=mid, kind=AssetKind.measure, name=m.name, parent=sm.id, description=m.description,
                properties={k: v for k, v in {
                    "expression": m.expression, "language": "dax", "table": m.table, "model": model.name,
                    "format_string": m.properties.get("formatString"),
                    "display_folder": m.properties.get("displayFolder"),
                    "purpose": measure_purpose(m.expression, m.properties.get("displayFolder")),
                    "unresolved_columns": unresolved or None,
                }.items() if v},
                evidence=[Evidence(source=rel(m.file), line=m.line, detail=f"DAX measure [{m.name}]")]), SOURCE)
            catalog.link(sm.id, mid, EdgeKind.contains)
            for t, c in cols:
                col_id = column_id(resolve(t), c)
                if col_id in catalog.assets:
                    catalog.link(mid, col_id, EdgeKind.uses)
            known = {x.name for x in model.measures}
            for r in refs:
                if r in known:
                    catalog.link(mid, f"measure:{model.name}.{r}", EdgeKind.uses)
            total += 1
        for table, text, line, file in model.partitions:  # where each table's rows come from
            source = partition_source(text, model.parameters)
            if not source:
                continue
            target = catalog.resolve_table(".".join(source[-2:])) or catalog.resolve_table(".".join(source))
            pbi = resolve(table)
            if f"table:{pbi}" in catalog.assets:
                catalog.assets[f"table:{pbi}"].properties.setdefault("source_table", ".".join(source).lower())
            if target and target != f"table:{pbi}":
                catalog.link(f"table:{pbi}", target, EdgeKind.derives_from,
                             Evidence(source=rel(file), line=line, detail=f"Power BI partition reads {'.'.join(source)}"))
        for r in model.relationships:
            a = split_column_ref(r.properties.get("fromColumn", ""))
            b = split_column_ref(r.properties.get("toColumn", ""))
            if not (a and b):
                continue
            src = catalog.add_column(resolve(a[0]), a[1], SOURCE)
            dst = catalog.add_column(resolve(b[0]), b[1], SOURCE)
            catalog.link(src.id, dst.id, EdgeKind.references,
                         Evidence(source=rel(r.file), line=r.line, detail="Power BI relationship"),
                         from_cardinality=r.properties.get("fromCardinality", "many"),
                         to_cardinality=r.properties.get("toCardinality", "one"),
                         active=r.properties.get("isActive", "true") != "false")
        for role in model.roles:
            policy = catalog.add(Asset(
                id=f"policy:{model.name}.{role.name}", kind=AssetKind.policy, name=role.name, parent=sm.id,
                properties={k: v for k, v in {"type": "row_level_security", "filters": role.permissions,
                                              "model_permission": role.model_permission}.items() if v},
                evidence=[Evidence(source=rel(role.file), line=role.line, detail=f"Power BI role '{role.name}'")]),
                SOURCE)
            for table, expr in role.permissions.items():
                tid = f"table:{resolve(table)}"
                catalog.link(policy.id, tid, EdgeKind.secures, filter=expr)
                for col in re.findall(r"(?<![\w'\]])\[([^\]]+)\]", expr):
                    if catalog.column(tid, col):
                        catalog.link(policy.id, catalog.column(tid, col).id, EdgeKind.secures)
    return total
