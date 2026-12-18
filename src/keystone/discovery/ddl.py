"""SQL DDL reader for warehouses kept as code: Synapse / SQL Server (T-SQL, SSDT), Snowflake,
Databricks and ANSI dialects.

Reads CREATE TABLE (columns, types, NOT NULL, inline and table constraints, comments), Synapse
CTAS (`CREATE TABLE x WITH (...) AS SELECT ...`) and CREATE VIEW (columns from the SELECT list, read
as lineage), stored procedures (each written table derives from what its statement reads), ALTER TABLE ... ADD
PRIMARY KEY / FOREIGN KEY, COMMENT ON, T-SQL `sp_addextendedproperty` MS_Description,
Synapse DISTRIBUTION = HASH(col), and access: dynamic data masking (`MASKED WITH`), Snowflake masking
and row access policies, SQL Server security policies, Databricks column masks, row filters and tags, and
GRANT / DENY on tables, schemas, catalogs, external locations and storage credentials (Unity Catalog,
Snowflake, SQL Server, PostgreSQL). `USE CATALOG x` sets the catalog of the file's short names.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from ..catalog import Asset, AssetKind, Catalog, EdgeKind, column_id, table_id
from ..models import Evidence
from ..naming import infer_layer
from . import access
from .sql_server import procedure_lineage

SOURCE = "ddl"
_IDENT = r'(?:\[[^\]]+\]|"[^"]+"|`[^`]+`|[A-Za-z_#@$][\w$#@]*)'
_NAME = rf"{_IDENT}(?:\s*\.\s*{_IDENT}){{0,2}}"
_CREATE = re.compile(rf"\bCREATE\s+(?:OR\s+REPLACE\s+)?(?:(?:GLOBAL|LOCAL)\s+)?(?:TEMP(?:ORARY)?\s+|TRANSIENT\s+|"
                     rf"VOLATILE\s+|EXTERNAL\s+)?TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?({_NAME})", re.I)
_ALTER_KEY = re.compile(rf"\bALTER\s+TABLE\s+({_NAME})\s+ADD\s+(?:CONSTRAINT\s+{_IDENT}\s+)?"
                        rf"(PRIMARY\s+KEY|FOREIGN\s+KEY|UNIQUE)(?:\s+(?:NON)?CLUSTERED)?\s*\(([^)]*)\)"
                        rf"(?:\s*REFERENCES\s+({_NAME})\s*\(([^)]*)\))?", re.I)
_COLUMN_NAME = rf"{_IDENT}(?:\s*\.\s*{_IDENT}){{0,3}}"  # database.schema.table.column
_COMMENT_ON = re.compile(rf"\bCOMMENT\s+ON\s+(TABLE|COLUMN|VIEW)\s+({_COLUMN_NAME})\s+IS\s+'((?:[^']|'')*)'", re.I)
_EXT_PROP = re.compile(r"sp_addextendedproperty\s+(.*?)(?:;|\n\s*GO\b|$)", re.I | re.S)
_ARG = re.compile(r"@(\w+)\s*=\s*N?'((?:[^']|'')*)'", re.I)
_MASKING = re.compile(rf"\bALTER\s+TABLE\s+(?:IF\s+EXISTS\s+)?({_NAME})\s+(?:MODIFY|ALTER)\s+COLUMN\s+({_IDENT})\s+"
                      rf"SET\s+MASKING\s+POLICY\s+({_NAME})", re.I)
_ROW_ACCESS = re.compile(rf"\bALTER\s+TABLE\s+({_NAME})\s+ADD\s+ROW\s+ACCESS\s+POLICY\s+({_NAME})\s+ON\s*\(([^)]*)\)", re.I)
_SECURITY_POLICY = re.compile(rf"\bCREATE\s+SECURITY\s+POLICY\s+({_NAME}).*?\bADD\s+(?:FILTER|BLOCK)\s+PREDICATE\s+"
                              rf"{_NAME}\s*\(([^)]*)\)\s+ON\s+({_NAME})", re.I | re.S)
_SECURABLE_KINDS = (r"CATALOG|SCHEMA|DATABASE|TABLE|VIEW|EXTERNAL\s+LOCATION|STORAGE\s+CREDENTIAL|VOLUME|FUNCTION|"
                    r"WAREHOUSE|SHARE|METASTORE|CONNECTION")
_GRANT = re.compile(rf"\b(GRANT|DENY)\s+(.+?)\s+ON\s+(?:(?:ALL|FUTURE)\s+(?:TABLES|VIEWS)\s+IN\s+(SCHEMA|DATABASE)\s+|"
                    rf"({_SECURABLE_KINDS})\s+|(\w+)::)?({_NAME})\s+TO\s+([^;\n]+)", re.I | re.S)
_CREATE_SECURABLE = re.compile(rf"\bCREATE\s+(?:OR\s+REPLACE\s+)?(CATALOG|SCHEMA|EXTERNAL\s+LOCATION|STORAGE\s+CREDENTIAL|VOLUME)"
                               rf"\s+(?:IF\s+NOT\s+EXISTS\s+)?({_NAME})", re.I)
_USE_CATALOG = re.compile(rf"\bUSE\s+CATALOG\s+({_IDENT})", re.I)
_CREATE_FUNCTION = re.compile(rf"\bCREATE\s+(?:OR\s+REPLACE\s+)?FUNCTION\s+(?:IF\s+NOT\s+EXISTS\s+)?({_NAME})", re.I)
_DBX_MASK = re.compile(rf"\bALTER\s+TABLE\s+({_NAME})\s+ALTER\s+COLUMN\s+({_IDENT})\s+SET\s+MASK\s+({_NAME})", re.I)
_DBX_ROW_FILTER = re.compile(rf"\bALTER\s+TABLE\s+({_NAME})\s+SET\s+ROW\s+FILTER\s+({_NAME})\s+ON\s*\(([^)]*)\)", re.I)
_SET_TAGS = re.compile(rf"\bALTER\s+TABLE\s+({_NAME})\s+(?:ALTER\s+COLUMN\s+({_IDENT})\s+)?SET\s+TAGS\s*\(([^)]*)\)", re.I)
_SENSITIVE = re.compile(r"pii|personal|sensitive|confidential|gdpr|rgpd|secret", re.I)
_FROM = re.compile(rf"\b(?:FROM|JOIN)\s+({_NAME})", re.I)
_CREATE_VIEW = re.compile(rf"\bCREATE\s+(?:OR\s+(?:REPLACE|ALTER)\s+)?(?:(?:SECURE|MATERIALIZED|TEMP(?:ORARY)?)\s+)*"
                          rf"VIEW\s+(?:IF\s+NOT\s+EXISTS\s+)?({_NAME})\s*(\([^)]*\))?\s*"
                          rf"(?:WITH\s+\w+(?:\s*,\s*\w+)*\s+)?AS\b", re.I)
_CREATE_PROC = re.compile(rf"\bCREATE\s+(?:OR\s+(?:ALTER|REPLACE)\s+)?PROC(?:EDURE)?\s+({_NAME})", re.I)
_STATEMENT_END = re.compile(r";|^\s*GO\b|\bCREATE\s+(?:OR\s+\w+\s+)?(?:VIEW|TABLE|PROC)", re.I | re.M)
_BATCH_END = re.compile(r"^\s*GO\b|\bCREATE\s+(?:OR\s+\w+\s+)?(?:VIEW|TABLE|PROC)", re.I | re.M)


def unquote(name: str, lower: bool = True) -> str:
    text = ".".join(p.strip().strip('[]"`') for p in re.split(r"\s*\.\s*", name.strip()))
    return text.lower() if lower else text


def _strip_comments(sql: str) -> str:
    sql = re.sub(r"/\*.*?\*/", " ", sql, flags=re.S)
    return re.sub(r"--[^\n]*", "", sql)


def _balanced(text: str, start: int) -> tuple[str, int] | None:
    """Content of the parenthesis opening at text[start], and the index after it."""
    if start >= len(text) or text[start] != "(":
        return None
    depth, quote = 0, None
    for i in range(start, len(text)):
        ch = text[i]
        if quote:
            if ch == quote:
                quote = None
            continue
        if ch in "'\"":
            quote = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return text[start + 1:i], i + 1
    return None


def split_top(text: str, sep: str = ",") -> list[str]:
    parts, depth, quote, cur = [], 0, None, []
    for ch in text:
        if quote:
            cur.append(ch)
            if ch == quote:
                quote = None
            continue
        if ch in "'\"":
            quote = ch
        elif ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        if ch == sep and depth == 0:
            parts.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
    if "".join(cur).strip():
        parts.append("".join(cur).strip())
    return parts


_CTE = re.compile(rf"(?:\bWITH(?:\s+RECURSIVE)?|,)\s*({_IDENT})\s*(?:\([^)]*\)\s*)?AS\s*(?:NOT\s+)?(?:MATERIALIZED\s*)?\(", re.I)


def _ctes(query: str) -> set[str]:
    return {unquote(n) for n in _CTE.findall(query)}


def _top_level(text: str, keyword: str) -> int:
    """Index of `keyword` outside parentheses and quotes, or -1."""
    depth, quote = 0, None
    for i, ch in enumerate(text):
        if quote:
            quote = None if ch == quote else quote
        elif ch in "'\"":
            quote = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif depth == 0 and re.match(rf"\b{keyword}\b", text[i:i + len(keyword) + 1], re.I) \
                and (i == 0 or not (text[i - 1].isalnum() or text[i - 1] == "_")):
            return i
    return -1


def _select_columns(query: str) -> list[str]:
    """Output columns of `[WITH ...] SELECT a, f(x) AS b, t.c FROM ...`; `*` gives none."""
    query = query.strip()
    while query.startswith("("):
        query = query[1:].lstrip()
    if re.match(r"WITH\b", query, re.I):  # skip the CTEs: the outer SELECT names the columns
        pos = 0
        while m := _CTE.match(query, pos):
            inner = _balanced(query, m.end() - 1)
            if not inner:
                return []
            pos = inner[1]
            if not re.match(r"\s*,", query[pos:]):
                break
            pos = query.index(",", pos)
        query = query[pos:].lstrip()
    s = re.match(r"SELECT\s+(?:DISTINCT\s+|ALL\s+)?(?:TOP\s*\(?\s*\d+\s*\)?\s*(?:PERCENT\s+)?)?", query, re.I)
    if not s:
        return []
    rest = query[s.end():]
    end = _top_level(rest, "FROM")
    cols = []
    for item in split_top(rest if end == -1 else rest[:end]):
        item = item.strip()
        if a := re.search(rf"\bAS\s+({_IDENT})$", item, re.I) or re.match(rf"({_IDENT})\s*=(?!=)", item):
            cols.append(unquote(a.group(1)))
        elif re.fullmatch(_NAME, item) and not item.endswith("*"):
            cols.append(unquote(item).split(".")[-1])
        elif a := re.search(rf"[\w)\]\"'`]\s+({_IDENT})$", item):  # expression alias without AS
            if a.group(1).upper() not in ("END", "AND", "OR", "NULL", "ASC", "DESC"):
                cols.append(unquote(a.group(1)))
    return list(dict.fromkeys(c for c in cols if c))


def _cols(text: str) -> list[str]:
    return [unquote(re.sub(r"\s+(ASC|DESC)\b", "", c, flags=re.I)) for c in split_top(text) if c.strip()]


class _Reader:
    def __init__(self, catalog: Catalog, default_db: str, default_schema: str, rel: str):
        self.catalog, self.default_db, self.default_schema, self.rel = catalog, default_db, default_schema, rel

    def fqn(self, name: str) -> str:
        parts = unquote(name).split(".")
        if len(parts) == 1:
            parts = [self.default_schema, *parts]
        if len(parts) == 2:
            parts = [self.default_db, *parts]
        return ".".join(parts[-3:])

    def ev(self, sql: str, pos: int, detail: str) -> Evidence:
        return Evidence(source=self.rel, line=sql.count("\n", 0, pos) + 1, detail=detail)

    def read(self, sql: str) -> int:
        if use := _USE_CATALOG.search(sql):  # Databricks: short names of the file live in this catalog
            self.default_db = unquote(use.group(1))
        tables = 0
        for m in _CREATE.finditer(sql):
            name = self.fqn(m.group(1))
            ev = self.ev(sql, m.start(), "CREATE TABLE")
            after = sql[m.end():].lstrip()
            offset = m.end() + (len(sql[m.end():]) - len(after))
            body = _balanced(sql, offset) if after.startswith("(") else None
            stmt_end = sql.find(";", offset)
            tail = sql[body[1] if body else offset: stmt_end if stmt_end != -1 else len(sql)]
            table = self.table(name, m.group(1), ev)
            tables += 1
            if body:
                self.columns(name, body[0], sql, offset)
            if c := re.search(r"\bCOMMENT\s*=?\s*'((?:[^']|'')*)'", tail[:400], re.I):
                self.catalog.add_table(name, SOURCE, description=c.group(1).replace("''", "'"))
            for key in ("LOCATION", "DATA_SOURCE"):  # external tables: where the files live
                if loc := re.search(rf"\b{key}\s*=\s*'?([^',)\s]+)", tail, re.I):
                    table.properties.setdefault(key.lower(), loc.group(1))
            if d := re.search(r"DISTRIBUTION\s*=\s*(HASH\s*\(([^)]*)\)|ROUND_ROBIN|REPLICATE)", tail, re.I):
                table.properties.setdefault("distribution", d.group(1).split("(")[0].strip().upper())
                if d.group(2):
                    table.properties.setdefault("distribution_column", unquote(d.group(2)))
            if q := re.match(r"\s*(?:WITH\s*\(.*?\)\s*)?AS\s*(?=\(|SELECT\b|WITH\b)", tail, re.I | re.S):
                self.derived(name, tail[q.end():], None if body else "", sql, offset, ev)
        for m in _CREATE_VIEW.finditer(sql):
            name = self.fqn(m.group(1))
            ev = self.ev(sql, m.start(), "CREATE VIEW")
            end = _STATEMENT_END.search(sql, m.end())
            self.table(name, m.group(1), ev, table_type="VIEW")
            tables += 1
            self.derived(name, sql[m.end(): end.start() if end else len(sql)], (m.group(2) or "").strip("()"), sql, m.end(), ev)
        for m in _CREATE_PROC.finditer(sql):  # loads: each written table derives from what its statement reads
            end = _BATCH_END.search(sql, m.end())
            ev = self.ev(sql, m.start(), f"procedure {unquote(m.group(1))}")
            for (s_schema, s_table), (t_schema, t_table) in procedure_lineage(sql[m.start(): end.start() if end else len(sql)],
                                                                              self.default_schema):
                src, dst = self.fqn(f"{s_schema}.{s_table}"), self.fqn(f"{t_schema}.{t_table}")
                self.table(src, s_table, None)
                self.table(dst, t_table, None)
                self.catalog.link(table_id(dst), table_id(src), EdgeKind.derives_from, ev,
                                  procedure=unquote(m.group(1), lower=False))
        for m in _ALTER_KEY.finditer(sql):
            self.constraint(self.fqn(m.group(1)), m.group(2), _cols(m.group(3)), m.group(4), m.group(5),
                            self.ev(sql, m.start(), f"ALTER TABLE {m.group(2).upper()}"))
        for m in _COMMENT_ON.finditer(sql):
            text = m.group(3).replace("''", "'")
            if m.group(1).upper() == "COLUMN":
                parts = unquote(m.group(2)).split(".")
                self.catalog.add_column(self.fqn(".".join(parts[:-1])), parts[-1], SOURCE, description=text)
            else:
                self.catalog.add_table(self.fqn(m.group(2)), SOURCE, description=text)
        for m in _EXT_PROP.finditer(sql):
            args = {k.lower(): v.replace("''", "'") for k, v in _ARG.findall(m.group(1))}
            if args.get("name", "").lower() != "ms_description" or not args.get("level1name"):
                continue
            table = self.fqn(f"{args.get('level0name', self.default_schema)}.{args['level1name']}")
            if args.get("level2name"):
                self.catalog.add_column(table, args["level2name"], SOURCE, description=args.get("value"))
            else:
                self.catalog.add_table(table, SOURCE, description=args.get("value"))
        for m in _MASKING.finditer(sql):
            self.policy(m.group(3), "masking", self.fqn(m.group(1)), [unquote(m.group(2))], sql, m.start())
        for m in _ROW_ACCESS.finditer(sql):
            self.policy(m.group(2), "row_access", self.fqn(m.group(1)), _cols(m.group(3)), sql, m.start())
        for m in _SECURITY_POLICY.finditer(sql):
            self.policy(m.group(1), "row_level_security", self.fqn(m.group(3)), _cols(m.group(2)), sql, m.start())
        self.access(sql)
        return tables

    # --- access: securables, grants, Databricks masks, row filters and tags ----------------------

    def container(self, kind: str, raw: str) -> str:
        name = unquote(raw)
        if kind == "schema" and "." not in name:
            return f"{self.default_db}.{name}"
        return name

    def statement(self, sql: str, pos: int) -> str:
        end = sql.find(";", pos)
        return sql[pos: end if end != -1 else len(sql)]

    def access(self, sql: str) -> None:
        functions = {}
        for m in _CREATE_FUNCTION.finditer(sql):
            body = self.statement(sql, m.end())
            functions[unquote(m.group(1))] = functions[unquote(m.group(1)).split(".")[-1]] = body
        for m in _CREATE_SECURABLE.finditer(sql):
            kind = re.sub(r"\s+", " ", m.group(1).lower())
            rest = self.statement(sql, m.end())
            comment = re.search(r"\bCOMMENT\s+'((?:[^']|'')*)'", rest, re.I)
            url = re.search(r"\b(?:URL|MANAGED\s+LOCATION|LOCATION)\s+'([^']*)'", rest, re.I)
            identity = re.search(r"\b(AZURE_MANAGED_IDENTITY|AWS_IAM_ROLE|GCP_SERVICE_ACCOUNT|AZURE_SERVICE_PRINCIPAL)\b", rest, re.I)
            credential = re.search(rf"\bSTORAGE\s+CREDENTIAL\s+({_IDENT})", rest, re.I)
            sid = access.securable(self.catalog, kind, self.container(kind, m.group(2)), self.ev(sql, m.start(), f"CREATE {kind.upper()}"),
                                   description=comment.group(1).replace("''", "'") if comment else None,
                                   location=url.group(1) if url else None,
                                   identity=identity.group(1).upper() if identity else None)
            if credential and kind == "external location":
                cid = access.securable(self.catalog, "storage credential", unquote(credential.group(1)), None)
                self.catalog.link(sid, cid, EdgeKind.depends_on, self.ev(sql, m.start(), "uses storage credential"))
        for m in _GRANT.finditer(sql):
            verb, privileges, all_in, kind, tsql, name, to = m.groups()
            ev = self.ev(sql, m.start(), f"{verb.upper()} {re.sub(chr(10), ' ', privileges.strip())[:60]}")
            kind = (all_in or kind or {"OBJECT": "TABLE"}.get((tsql or "").upper(), tsql) or "TABLE").lower()
            kind = re.sub(r"\s+", " ", kind)
            if kind in ("table", "view"):
                table = self.fqn(name)
                self.table(table, name, None)
                target = table_id(table)
            else:
                kind = "catalog" if kind == "database" and not all_in else "schema" if kind == "database" else kind
                target = access.securable(self.catalog, kind, self.container(kind, name), None)
            privs = [p for p in re.split(r"\s*,\s*", re.sub(r"\s+", " ", privileges.strip())) if p]
            if verb.upper() == "DENY":
                privs = [f"DENY {p}" for p in privs]
            for who in re.split(r"\s*,\s*", to.strip()):
                who = re.sub(r"^(?:ROLE|GROUP|USER|APPLICATION\s+ROLE|DATABASE\s+ROLE)\s+", "", who.strip(), flags=re.I)
                who = who.strip("`\"[]' ")
                if not who or who.upper().startswith("WITH "):
                    continue
                pid = access.principal(self.catalog, who, "user" if "@" in who else "group", ev)
                access.grant(self.catalog, pid, target, privs, ev, scope=kind, all_tables=bool(all_in) or None)
        for m in _DBX_MASK.finditer(sql):
            fn = unquote(m.group(3))
            body = functions.get(fn) or functions.get(fn.split(".")[-1], "")
            self.policy(m.group(3), "masking", self.fqn(m.group(1)), [unquote(m.group(2))], sql, m.start(),
                        {"engine": "Databricks column mask", "groups": access.groups_in(body) or None,
                         "rule": re.sub(r"\s+", " ", body).strip()[:300] or None})
        for m in _DBX_ROW_FILTER.finditer(sql):
            fn = unquote(m.group(2))
            body = functions.get(fn) or functions.get(fn.split(".")[-1], "")
            self.policy(m.group(2), "row_access", self.fqn(m.group(1)), _cols(m.group(3)), sql, m.start(),
                        {"engine": "Databricks row filter", "groups": access.groups_in(body) or None,
                         "rule": re.sub(r"\s+", " ", body).strip()[:300] or None})
        for m in _SET_TAGS.finditer(sql):
            tags = [f"{k}={v}" if v else k for k, v in re.findall(r"'([^']+)'\s*(?:=\s*'([^']*)')?", m.group(3))]
            table = self.fqn(m.group(1))
            asset = self.catalog.add_column(table, unquote(m.group(2)), SOURCE) if m.group(2) else self.table(table, m.group(1), None)
            for tag in tags:
                if tag not in asset.tags:
                    asset.tags.append(tag)
            if m.group(2) and any(_SENSITIVE.search(t) for t in tags) and "PII" not in asset.classification:
                asset.classification.append("PII")

    def table(self, name: str, raw: str, ev: Evidence | None, **properties: Any) -> Asset:
        """A table or view; its layer from the schema (bronze / silver / gold) or its name."""
        original = unquote(raw, lower=False).split(".")[-1]
        return self.catalog.add_table(name, SOURCE, evidence=[ev] if ev else [],
                                      layer=infer_layer((), name.split(".")[1], original),
                                      properties={"original_name": original, **properties})

    def derived(self, name: str, query: str, column_list: str | None, sql: str, offset: int, ev: Evidence) -> None:
        """`AS SELECT ...` of a view or CTAS: its columns (unless declared) and the tables it reads.
        `column_list` None: columns already declared; "": take them from the SELECT list."""
        if column_list is not None:
            cols = _cols(column_list) if column_list.strip() else _select_columns(query)
            for col in cols:
                self.catalog.add_column(name, col, SOURCE, evidence=[self.ev(sql, offset, "column (AS SELECT)")])
        ctes = _ctes(query)
        for f in _FROM.finditer(query):
            if re.match(r"\s*\(", query[f.end():]) or unquote(f.group(1)) in ctes:
                continue  # a table function (read_csv, generate_series) or a CTE, not a table
            up = self.fqn(f.group(1))
            if up != name:
                self.table(up, f.group(1), None)
                self.catalog.link(table_id(name), table_id(up), EdgeKind.derives_from, ev)

    def columns(self, table: str, body: str, sql: str, offset: int) -> None:
        for item in split_top(body):
            head = item.split(None, 1)[0].upper() if item.split() else ""
            if head in ("CONSTRAINT", "PRIMARY", "FOREIGN", "UNIQUE", "INDEX", "KEY", "CHECK", "PERIOD"):
                m = re.search(r"(PRIMARY\s+KEY|FOREIGN\s+KEY|UNIQUE)(?:\s+(?:NON)?CLUSTERED)?\s*\(([^)]*)\)"
                              rf"(?:\s*REFERENCES\s+({_NAME})\s*\(([^)]*)\))?", item, re.I)
                if m:
                    self.constraint(table, m.group(1), _cols(m.group(2)), m.group(3), m.group(4),
                                    self.ev(sql, offset, f"{m.group(1).upper()} constraint"))
                continue
            # Types may be bracketed in T-SQL scripts: [nvarchar](100).
            m = re.match(rf"\s*({_IDENT})\s+(\[?[A-Za-z_][\w ]*?\]?(?:\s*\([^)]*\))?)(?=\s|$)(.*)$", item, re.S)
            if not m:
                continue
            col, rest = unquote(m.group(1)), m.group(3)
            dtype = m.group(2).replace("[", "").replace("]", "").strip().lower()
            comment = re.search(r"\bCOMMENT\s+'((?:[^']|'')*)'", rest, re.I)
            masked = re.search(r"\bMASKED\s+WITH\s*\(\s*FUNCTION\s*=\s*'([^']*)'", rest, re.I)
            c = self.catalog.add_column(
                table, col, SOURCE, data_type=dtype.split("(")[0].strip(),
                description=comment.group(1).replace("''", "'") if comment else None,
                classification=["MASKED"] if masked else [],
                properties={"nullable": not re.search(r"\bNOT\s+NULL\b", rest, re.I)},
                evidence=[self.ev(sql, offset, "column")])
            if masked:
                self.policy(f"{table}.{col}.mask", "dynamic_data_masking", table, [col], sql, offset,
                            {"function": masked.group(1)})
            if re.search(r"\bPRIMARY\s+KEY\b", rest, re.I):
                c.properties["primary_key"] = True
            if r := re.search(rf"\bREFERENCES\s+({_NAME})\s*\(([^)]*)\)", rest, re.I):
                self.constraint(table, "FOREIGN KEY", [col], r.group(1), r.group(2),
                                self.ev(sql, offset, "REFERENCES"))

    def constraint(self, table: str, kind: str, cols: list[str], ref: str | None, ref_cols: str | None,
                   ev: Evidence) -> None:
        kind = re.sub(r"\s+", " ", kind.upper())
        if kind == "PRIMARY KEY" or kind == "UNIQUE":
            if len(cols) == 1:
                col = self.catalog.add_column(table, cols[0], SOURCE)
                col.properties["primary_key" if kind == "PRIMARY KEY" else "unique"] = True
            elif cols:
                self.catalog.add_table(table, SOURCE).properties.setdefault("primary_key_columns", cols)
        elif kind == "FOREIGN KEY" and ref:
            target = self.fqn(ref)
            for a, b in zip(cols, _cols(ref_cols or "") or cols):
                src = self.catalog.add_column(table, a, SOURCE)
                self.catalog.add_column(target, b, SOURCE)
                self.catalog.link(src.id, column_id(target, b), EdgeKind.references, ev)

    def policy(self, name: str, kind: str, table: str, cols: list[str], sql: str, pos: int,
               extra: dict | None = None) -> None:
        pid = f"policy:{unquote(name)}"
        self.table(table, table, None)
        self.catalog.add(Asset(id=pid, kind=AssetKind.policy, name=unquote(name).split(".")[-1],
                               properties={"type": kind, **{k: v for k, v in (extra or {}).items() if v is not None}},
                               evidence=[self.ev(sql, pos, f"{kind} policy")]), SOURCE)
        self.catalog.link(pid, table_id(table), EdgeKind.secures)
        for c in cols:
            col = self.catalog.add_column(table, c, SOURCE)
            self.catalog.link(pid, col.id, EdgeKind.secures)
            if kind in ("masking", "dynamic_data_masking") and "MASKED" not in col.classification:
                col.classification.append("MASKED")


def looks_like_ddl(sql: str) -> bool:
    return bool(_CREATE.search(sql) or _CREATE_VIEW.search(sql) or _CREATE_PROC.search(sql) or _ALTER_KEY.search(sql)
                or _EXT_PROP.search(sql) or _COMMENT_ON.search(sql) or _GRANT.search(sql) or _CREATE_SECURABLE.search(sql)
                or _DBX_MASK.search(sql) or _DBX_ROW_FILTER.search(sql))


def read_ddl(root: Path, catalog: Catalog, default_db: str | None = None,
             exclude: tuple[str, ...] = ()) -> tuple[int, int]:
    """Returns (files read, tables). dbt models (Jinja) are skipped: the dbt reader owns them."""
    files = tables = 0
    for path in sorted(root.rglob("*.sql")):
        rel = path.relative_to(root)
        if any(p in exclude for p in rel.parts):
            continue
        sql = path.read_text(encoding="utf-8-sig", errors="replace")
        if "{{" in sql or "{%" in sql:
            continue
        sql = _strip_comments(sql)
        if not looks_like_ddl(sql):
            continue
        parts = [p.lower() for p in rel.parts]
        db = default_db or (parts[parts.index("databases") + 1] if "databases" in parts[:-1] else root.resolve().name)
        schema = "dbo" if re.search(r"\[dbo\]|\bdbo\.", sql, re.I) else "public"
        files += 1
        tables += _Reader(catalog, re.sub(r"\W+", "_", db.lower()), schema, rel.as_posix()).read(sql)
    return files, tables
