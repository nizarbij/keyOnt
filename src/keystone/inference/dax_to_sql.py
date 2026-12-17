"""Translate the business-metric subset of DAX to SQL (Databricks dialect).

Supported: SUM, AVERAGE, MIN, MAX, COUNT, COUNTA, COUNTROWS, DISTINCTCOUNT, SUMX / AVERAGEX /
MINX / MAXX over a table, CALCULATE with boolean filters, DIVIDE, IF, SWITCH, NOT, ISBLANK,
COALESCE, BLANK, TODAY, NOW, EDATE, DATE, YEAR, MONTH, DAY, ABS, ROUND, INT, two-argument
MIN / MAX, arithmetic, comparisons (=, ==, <>), IN {...}, && and ||, VAR ... RETURN, and
references to other measures.

Filters inside CALCULATE become CASE WHEN inside the aggregates, including the aggregates of
referenced measures: CALCULATE([Sales], t[color] = "Red") re-translates [Sales] under the filter.

Time intelligence (SAMEPERIODLASTYEAR, DATESINPERIOD...) and filter-context functions
(SELECTEDVALUE, ALL, RANKX...) raise `UnsupportedDax` with that reason; the metric keeps
`language: dax` for a human to model (for example as a time-offset metric).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable

from ..discovery.powerbi import unquote


class UnsupportedDax(ValueError):
    pass


_TOKEN = re.compile(r"""
    (?P<ws>\s+|//[^\n]*|--[^\n]*|/\*.*?\*/)
  | (?P<num>\d+(?:\.\d+)?)
  | (?P<str>"(?:[^"]|"")*")
  | (?P<colref>(?:'(?:[^']|'')+'|[A-Za-z_][\w]*)?\[[^\]]+\])
  | (?P<qtable>'(?:[^']|'')+')
  | (?P<name>[A-Za-z_][\w.]*)
  | (?P<op>==|&&|\|\||<>|>=|<=|[-+*/=<>&(),{}])
""", re.X | re.S)

_PREC = {"||": 1, "&&": 2, "=": 3, "==": 3, "<>": 3, ">": 3, "<": 3, ">=": 3, "<=": 3, "IN": 3,
         "+": 4, "-": 4, "&": 4, "*": 5, "/": 5}
_SQL_OP = {"&&": "AND", "||": "OR", "&": "||", "==": "="}
_AGG = {"SUM": "SUM", "AVERAGE": "AVG", "MIN": "MIN", "MAX": "MAX", "COUNT": "COUNT", "COUNTA": "COUNT"}
_ITER = {"SUMX": "SUM", "AVERAGEX": "AVG", "MINX": "MIN", "MAXX": "MAX"}
_SCALAR = {"ABS": "abs", "YEAR": "year", "MONTH": "month", "DAY": "day", "ROUND": "round",
           "DATE": "make_date", "EDATE": "add_months", "INT": "floor", "COALESCE": "coalesce",
           "UPPER": "upper", "LOWER": "lower", "LEN": "length", "CONCATENATE": "concat"}
_TIME_INTELLIGENCE = {
    "SAMEPERIODLASTYEAR", "DATESINPERIOD", "DATESYTD", "DATESQTD", "DATESMTD", "DATEADD", "PARALLELPERIOD",
    "TOTALYTD", "TOTALQTD", "TOTALMTD", "PREVIOUSMONTH", "PREVIOUSYEAR", "PREVIOUSQUARTER", "PREVIOUSDAY",
    "NEXTMONTH", "NEXTYEAR", "DATESBETWEEN", "OPENINGBALANCEMONTH", "CLOSINGBALANCEMONTH", "ENDOFMONTH",
    "STARTOFMONTH", "STARTOFYEAR", "ENDOFYEAR", "LASTDATE", "FIRSTDATE",
}
_FILTER_CONTEXT = {
    "SELECTEDVALUE", "ALL", "ALLSELECTED", "ALLEXCEPT", "REMOVEFILTERS", "KEEPFILTERS", "VALUES", "FILTER",
    "HASONEVALUE", "ISINSCOPE", "ISFILTERED", "ISCROSSFILTERED", "RANKX", "TOPN", "SUMMARIZE",
    "ADDCOLUMNS", "CALCULATETABLE", "USERELATIONSHIP", "CROSSFILTER", "TREATAS", "EARLIER", "LOOKUPVALUE",
    "RELATED", "RELATEDTABLE", "USERPRINCIPALNAME", "USERNAME",
}


@dataclass
class Node:
    kind: str  # num, str, col, measure, table, call, bin, neg, list
    value: str = ""
    args: list[Node] = field(default_factory=list)
    table: str | None = None


def tokenize(expr: str) -> list[tuple[str, str]]:
    pos, out = 0, []
    while pos < len(expr):
        m = _TOKEN.match(expr, pos)
        if not m:
            raise UnsupportedDax(f"cannot read DAX near: {expr[pos:pos + 20]!r}")
        pos = m.end()
        if m.lastgroup != "ws":
            out.append((m.lastgroup, m.group()))
    return out


class _Parser:
    def __init__(self, toks: list[tuple[str, str]]):
        self.toks, self.i = toks, 0
        self.scopes: list[dict[str, Node]] = []

    def peek(self) -> tuple[str, str] | None:
        return self.toks[self.i] if self.i < len(self.toks) else None

    def peek_word(self) -> str | None:
        tok = self.peek()
        return tok[1].upper() if tok and tok[0] == "name" else None

    def take(self, value: str | None = None) -> tuple[str, str]:
        tok = self.peek()
        if tok is None or (value is not None and tok[1].upper() != value.upper()):
            raise UnsupportedDax(f"expected {value!r}, got {tok and tok[1]!r}")
        self.i += 1
        return tok

    def parse(self) -> Node:
        node = self.expr(0)
        if self.peek() is not None:
            raise UnsupportedDax(f"unexpected {self.peek()[1]!r}")  # type: ignore[index]
        return node

    def expr(self, min_prec: int) -> Node:
        if self.peek_word() == "VAR":
            return self.var_block()
        left = self.unary()
        while True:
            tok = self.peek()
            if tok is None:
                break
            op = tok[1].upper() if tok[0] == "name" and tok[1].upper() == "IN" else tok[1] if tok[0] == "op" else None
            if op not in _PREC or _PREC[op] < min_prec:
                break
            self.take()
            right = self.expr(_PREC[op] + 1)
            left = Node("bin", op, [left, right])
        return left

    def var_block(self) -> Node:
        """VAR a = ... VAR b = ... RETURN expr: scalar variables are inlined where used."""
        scope: dict[str, Node] = {}
        self.scopes.append(scope)
        try:
            while self.peek_word() == "VAR":
                self.take("VAR")
                name = self.take()[1]
                self.take("=")
                scope[name.lower()] = self.expr(0)
            self.take("RETURN")
            return self.expr(0)
        finally:
            self.scopes.pop()

    def unary(self) -> Node:
        tok = self.peek()
        if tok and tok[1] == "-":
            self.take()
            return Node("neg", args=[self.unary()])
        if tok and tok[1] == "+":
            self.take()
            return self.unary()
        if self.peek_word() == "NOT" and not (self.i + 1 < len(self.toks) and self.toks[self.i + 1][1] == "("):
            self.take()
            return Node("call", "NOT", [self.expr(3)])
        return self.primary()

    def primary(self) -> Node:
        kind, text = self.take()
        if kind == "num":
            return Node("num", text)
        if kind == "str":
            return Node("str", text[1:-1].replace('""', '"'))
        if kind == "colref":
            table, col = text[: text.index("[")], text[text.index("[") + 1: -1]
            return Node("col", col, table=unquote(table)) if table else Node("measure", col)
        if kind == "qtable":
            return Node("table", unquote(text))
        if kind == "op" and text == "(":
            node = self.expr(0)
            self.take(")")
            return node
        if kind == "op" and text == "{":
            items = [self.expr(0)]
            while self.peek() and self.peek()[1] == ",":  # type: ignore[index]
                self.take(",")
                items.append(self.expr(0))
            self.take("}")
            return Node("list", args=items)
        if kind == "name":
            if self.peek() and self.peek()[1] == "(":  # type: ignore[index]
                self.take("(")
                args = []
                if self.peek() and self.peek()[1] != ")":  # type: ignore[index]
                    args.append(self.expr(0))
                    while self.peek() and self.peek()[1] == ",":  # type: ignore[index]
                        self.take(",")
                        args.append(self.expr(0))
                self.take(")")
                return Node("call", text.upper(), args)
            for scope in reversed(self.scopes):
                if text.lower() in scope:
                    return scope[text.lower()]
            return Node("table", text)
        raise UnsupportedDax(f"unexpected {text!r}")


def parse(expr: str) -> Node:
    return _Parser(tokenize(expr)).parse()


@dataclass
class Translation:
    sql: str
    tables: list[str]
    columns: list[tuple[str, str]]
    base: str | None = None


class _Emitter:
    def __init__(self, base: str | None, measures: Callable[[str], str | None] | None):
        self.base, self.measures = base, measures
        self.tables: list[str] = []
        self.columns: list[tuple[str, str]] = []
        self.depth = 0

    def col(self, n: Node) -> str:
        if self.base is None:
            self.base = n.table
        if n.table not in self.tables:
            self.tables.append(n.table)  # type: ignore[arg-type]
        if (n.table, n.value) not in self.columns:
            self.columns.append((n.table, n.value))  # type: ignore[arg-type]
        name = n.value if re.fullmatch(r"[A-Za-z_]\w*", n.value) else f"`{n.value}`"
        return name if n.table == self.base else f"{n.table}.{name}"

    def emit(self, n: Node, filters: list[str], prec: int = 0) -> str:
        if n.kind == "num":
            return n.value
        if n.kind == "str":
            return "'" + n.value.replace("'", "''") + "'"
        if n.kind == "col":
            return self.col(n)
        if n.kind == "neg":
            return "-" + self.emit(n.args[0], filters, 6)
        if n.kind == "list":
            return "(" + ", ".join(self.emit(a, filters) for a in n.args) + ")"
        if n.kind == "measure":
            # Re-translate the referenced measure's DAX under the current filters.
            dax = self.measures(n.value) if self.measures else None
            if dax is None or self.depth >= 10:
                raise UnsupportedDax(f"reference to unknown measure [{n.value}]")
            self.depth += 1
            try:
                return f"({self.emit(parse(dax), filters)})"
            finally:
                self.depth -= 1
        if n.kind == "bin":
            p = _PREC[n.value]
            left = self.emit(n.args[0], filters, p)
            right = self.emit(n.args[1], filters, p + 1)
            text = f"{left} {_SQL_OP.get(n.value, n.value)} {right}"
            return f"({text})" if p < prec else text
        if n.kind == "call":
            return self.call(n, filters, prec)
        raise UnsupportedDax(f"cannot use table {n.value!r} as a value")

    def call(self, n: Node, filters: list[str], prec: int) -> str:
        f, a = n.value, n.args
        cond = lambda: " AND ".join(filters)  # noqa: E731
        if f in _TIME_INTELLIGENCE:
            raise UnsupportedDax(f"time intelligence ({f}): keep in DAX, or model it as a time-offset metric")
        if f in _FILTER_CONTEXT:
            raise UnsupportedDax(f"{f} depends on the report's filter context")
        if f in ("MIN", "MAX") and len(a) == 2:
            return f"{'LEAST' if f == 'MIN' else 'GREATEST'}({self.emit(a[0], filters)}, {self.emit(a[1], filters)})"
        if f in _AGG:
            inner = self.emit(_one(a, f), [])
            inner = f"CASE WHEN {cond()} THEN {inner} END" if filters else inner
            return f"{_AGG[f]}({inner})"
        if f == "DISTINCTCOUNT":
            inner = self.emit(_one(a, f), [])
            inner = f"CASE WHEN {cond()} THEN {inner} END" if filters else inner
            return f"COUNT(DISTINCT {inner})"
        if f == "COUNTROWS":
            if not a or a[0].kind != "table":
                raise UnsupportedDax("COUNTROWS needs a plain table")
            self.base = self.base or a[0].value
            return f"COUNT(CASE WHEN {cond()} THEN 1 END)" if filters else "COUNT(*)"
        if f in _ITER:
            if len(a) != 2 or a[0].kind != "table":
                raise UnsupportedDax(f"{f} needs a plain table and an expression")
            self.base = self.base or a[0].value
            inner = self.emit(a[1], [])
            inner = f"CASE WHEN {cond()} THEN {inner} END" if filters else inner
            return f"{_ITER[f]}({inner})"
        if f == "CALCULATE":
            if not a:
                raise UnsupportedDax("empty CALCULATE")
            extra = []
            for arg in a[1:]:
                if arg.kind == "call" and arg.value in (_TIME_INTELLIGENCE | _FILTER_CONTEXT):
                    self.call(arg, [], 0)  # raises with the precise reason
                if arg.kind != "bin" or arg.value not in ("=", "==", "<>", ">", "<", ">=", "<=", "&&", "||", "IN"):
                    raise UnsupportedDax("CALCULATE filter is not a simple boolean condition")
                extra.append(self.emit(arg, [], 3 if arg.value in ("&&", "||") else 0))
            return self.emit(a[0], [*filters, *extra], prec)
        if f == "DIVIDE":
            if len(a) not in (2, 3):
                raise UnsupportedDax("DIVIDE takes 2 or 3 arguments")
            num, den = self.emit(a[0], filters, 5), self.emit(a[1], filters, 0)
            text = f"{num} / NULLIF({den}, 0)"
            if len(a) == 3:
                return f"COALESCE({text}, {self.emit(a[2], filters)})"
            return f"({text})" if prec > 5 else text
        if f == "IF":
            if len(a) not in (2, 3):
                raise UnsupportedDax("IF takes 2 or 3 arguments")
            other = f" ELSE {self.emit(a[2], filters)}" if len(a) == 3 else ""
            return f"CASE WHEN {self.emit(a[0], filters)} THEN {self.emit(a[1], filters)}{other} END"
        if f == "SWITCH":
            if len(a) < 3:
                raise UnsupportedDax("SWITCH needs a value and at least one pair")
            subject, rest = a[0], a[1:]
            default = rest.pop() if len(rest) % 2 else None
            is_true = subject.kind == "call" and subject.value == "TRUE"
            head = "CASE" if is_true else f"CASE {self.emit(subject, filters)}"
            whens = " ".join(f"WHEN {self.emit(rest[i], filters)} THEN {self.emit(rest[i + 1], filters)}"
                             for i in range(0, len(rest), 2))
            other = f" ELSE {self.emit(default, filters)}" if default is not None else ""
            return f"{head} {whens}{other} END"
        if f == "NOT":
            return f"NOT ({self.emit(_one(a, f), filters)})"
        if f == "ISBLANK":
            return f"({self.emit(_one(a, f), filters)} IS NULL)"
        if f == "BLANK":
            return "NULL"
        if f in ("TRUE", "FALSE"):
            return f
        if f == "TODAY":
            return "current_date()"
        if f == "NOW":
            return "current_timestamp()"
        if f in _SCALAR:
            return f"{_SCALAR[f]}({', '.join(self.emit(x, filters) for x in a)})"
        raise UnsupportedDax(f"DAX function {f} is not supported yet")


def _one(args: list[Node], f: str) -> Node:
    if len(args) != 1:
        raise UnsupportedDax(f"{f} takes one argument")
    return args[0]


def _first_table(n: Node) -> str | None:
    """The table being aggregated: CALCULATE's expression is searched before its filters."""
    if n.kind == "col":
        return n.table
    if n.kind == "table":
        return n.value
    for arg in n.args:
        if (t := _first_table(arg)) is not None:
            return t
    return None


def translate(expr: str, base_table: str | None = None,
              measures: Callable[[str], str | None] | None = None) -> Translation:
    """DAX -> SQL. Columns of the base table (default: the aggregated one) are unqualified.

    `measures(name)` returns the DAX expression of a referenced measure, or None.
    """
    ast = parse(expr)
    em = _Emitter(base_table or _first_table(ast), measures)
    sql = em.emit(ast, [])
    return Translation(sql, em.tables, em.columns, em.base)
