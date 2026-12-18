"""Just enough of Terraform's language to read names from code written with loops and locals.

`snowflake_account_role.r[each.value.role].name` with `for_each = local.schema_grants`, a schema named
`"${local.db}"."${each.value.schema}"`: the values come from `locals` blocks and `for_each`, which this
module evaluates when they are literal (strings, lists, maps, objects). Anything else (a variable, a data
source, a function it does not know) becomes a placeholder such as `<env>`, kept visible rather than
guessed; `plain()` drops it from a name, so `RIDENEST_<env>` reads as the `ridenest` of every environment.
"""
from __future__ import annotations

import re
from typing import Any


class Unknown(str):
    """An expression Keystone does not evaluate (a variable, a data source...): shown as <...>."""


def _skip(text: str, i: int) -> int:
    while i < len(text):
        if text[i] in " \t\r\n,":
            i += 1
        elif text[i] == "#" or text.startswith("//", i):
            nl = text.find("\n", i)
            i = len(text) if nl < 0 else nl
        elif text.startswith("/*", i):
            end = text.find("*/", i)
            i = len(text) if end < 0 else end + 2
        else:
            break
    return i


def _string(text: str, i: int) -> tuple[str, int]:
    """A quoted string starting at text[i] == '"', returned raw (escapes and ${...} kept)."""
    j, depth = i + 1, 0
    while j < len(text):
        c = text[j]
        if c == "\\":
            j += 2
            continue
        if depth == 0 and c == '"':
            return text[i + 1: j], j + 1
        if text.startswith("${", j):
            depth += 1
            j += 2
            continue
        if depth and c == "}":
            depth -= 1
        elif depth and c == '"':  # a string inside ${...}
            _, j = _string(text, j)
            continue
        j += 1
    return text[i + 1:], len(text)


def _expr(text: str, i: int) -> tuple[str, int]:
    """An expression up to the end of its line, a comma or the bracket closing its container."""
    j, depth = i, 0
    while j < len(text):
        c = text[j]
        if c == '"':
            _, j = _string(text, j)
            continue
        if c in "([{":
            depth += 1
        elif c in ")]}":
            if depth == 0:
                break
            depth -= 1
        elif depth == 0 and c in ",\n":
            break
        j += 1
    return text[i:j].strip(), j


def parse_value(text: str, i: int) -> tuple[Any, int]:
    i = _skip(text, i)
    if i >= len(text):
        return None, i
    c = text[i]
    if c == '"':
        raw, j = _string(text, i)
        return ("tpl", raw), j
    if c == "[":
        items, j = [], i + 1
        while True:
            j = _skip(text, j)
            if j >= len(text) or text[j] == "]":
                return ("list", items), j + 1
            v, j = parse_value(text, j)
            items.append(v)
    if c == "{":
        obj, j = parse_object(text, i + 1)
        return ("obj", obj), j
    raw, j = _expr(text, i)
    return ("expr", raw), j


def parse_object(text: str, i: int) -> tuple[dict[str, Any], int]:
    """`key = value` entries until the closing brace (or the end of the text)."""
    out: dict[str, Any] = {}
    j = i
    while True:
        j = _skip(text, j)
        if j >= len(text) or text[j] == "}":
            return out, j + 1
        if text[j] == '"':
            key, j = _string(text, j)
        else:
            m = re.compile(r"[\w.-]+").match(text, j)
            if not m:  # not an attribute: skip the line
                nl = text.find("\n", j)
                j = len(text) if nl < 0 else nl
                continue
            key, j = m.group(0), m.end()
        j = _skip(text, j)
        if j < len(text) and text[j] in "=:":
            value, j = parse_value(text, j + 1)
            out[key] = value
        elif j < len(text) and text[j] == "{":  # a nested block: name { ... }
            value, j = parse_object(text, j + 1)
            out.setdefault(key, ("obj", value))
        else:
            nl = text.find("\n", j)
            j = len(text) if nl < 0 else nl


def locals_of(texts: list[str]) -> dict[str, Any]:
    """Every `locals { ... }` entry of a module's files (parsed, not evaluated)."""
    out: dict[str, Any] = {}
    for text in texts:
        for m in re.finditer(r"^\s*locals\s*\{", text, re.M):
            obj, _ = parse_object(text, m.end())
            out.update(obj)
    return out


class Scope:
    """Evaluates parsed values: locals, each.key / each.value, a few functions, resource names."""

    def __init__(self, local: dict[str, Any], resources: dict[str, str]):
        self.local, self.resources = local, resources  # resources: "type.name" -> body

    def value(self, v: Any, each: tuple[Any, Any] | None = None, depth: int = 0) -> Any:
        if depth > 12:
            return Unknown("<...>")
        if not isinstance(v, tuple):
            return v
        kind, data = v
        if kind == "list":
            return [self.value(x, each, depth + 1) for x in data]
        if kind == "obj":
            return {k: self.value(x, each, depth + 1) for k, x in data.items()}
        if kind == "tpl":
            return self.template(data, each, depth)
        return self.expr(data, each, depth)

    def template(self, raw: str, each, depth: int) -> str:
        out, i = [], 0
        while i < len(raw):
            if raw.startswith("${", i):
                j, d = i + 2, 1
                while j < len(raw) and d:
                    d += {"{": 1, "}": -1}.get(raw[j], 0)
                    j += 1
                v = self.expr(raw[i + 2: j - 1], each, depth + 1)
                out.append(v if isinstance(v, str) else Unknown("<...>"))
                i = j
            elif raw[i] == "\\" and i + 1 < len(raw):
                out.append(raw[i + 1])
                i += 2
            else:
                out.append(raw[i])
                i += 1
        text = "".join(out)
        return Unknown(text) if "<" in text else text

    def expr(self, e: str, each, depth: int) -> Any:
        e = e.strip()
        if not e:
            return Unknown("<...>")
        if e.startswith(("[", "{", '"')):
            return self.value(parse_value(e, 0)[0], each, depth + 1)
        if re.fullmatch(r"-?\d+(\.\d+)?", e):
            return e
        if e in ("true", "false", "null"):
            return e
        cond = _top_level_ternary(e)
        if cond:  # a feature flag: read what the code does when it is on
            return self.expr(cond[0], each, depth + 1)
        if m := re.fullmatch(r"(toset|tolist|upper|lower|nonsensitive|keys|values)\((.*)\)", e, re.S):
            inner = self.expr(m.group(2), each, depth + 1)
            fn = m.group(1)
            if fn in ("upper", "lower"):
                return getattr(inner, fn)() if isinstance(inner, str) and not isinstance(inner, Unknown) else inner
            if fn == "keys" and isinstance(inner, dict):
                return list(inner)
            if fn == "values" and isinstance(inner, dict):
                return list(inner.values())
            return inner
        path = _path(e)
        if not path:
            return Unknown(f"<{e[:30]}>")
        head = path[0]
        if head == "each" and each is not None:
            base = each[0] if path[1:2] == ["key"] else each[1] if path[1:2] == ["value"] else None
            return _walk(base, path[2:]) if base is not None else Unknown("<each>")
        if head == "local" and len(path) > 1 and path[1] in self.local:
            return _walk(self.value(self.local[path[1]], None, depth + 1), path[2:])
        if head == "var" and len(path) > 1:
            return Unknown(f"<{path[1]}>")
        if len(path) >= 3 and f"{path[0]}.{path[1]}" in self.resources:
            body = self.resources[f"{path[0]}.{path[1]}"]
            rest = path[2:]
            index = None
            if rest and rest[0].startswith("["):  # r[each.key].name: the instance of a for_each
                index = self.expr(rest[0][1:-1], each, depth + 1)
                rest = rest[1:]
            if path[0].endswith(("_role", "_user")) and index is not None and rest == ["name"] and not str(index).isdigit():
                return index  # the role's key: READER, LOADER...
            if path[0].endswith(("_role", "_user")) and rest == ["name"]:  # a count, or no index: its name, else its label
                attrs, _ = parse_object(body, 0)
                named = self.value(attrs["name"], None, depth + 1) if "name" in attrs else None
                return named if named and not isinstance(named, Unknown) else path[1]
            attrs, _ = parse_object(body, 0)
            if rest and rest[0] in attrs:
                return self.value(attrs[rest[0]], (index, index) if index is not None else None, depth + 1)
        return Unknown(f"<{'.'.join(p for p in path if not p.startswith('['))[:30]}>")

    def instances(self, body: str) -> list[tuple[Any, Any] | None]:
        """One (each.key, each.value) per for_each item, or [None] without for_each (or when unknown)."""
        attrs, _ = parse_object(body, 0)
        if "for_each" not in attrs:
            return [None]
        items = self.value(attrs["for_each"])
        if isinstance(items, dict):
            return list(items.items()) or [None]
        if isinstance(items, list):
            return [(x, x) for x in items] or [None]
        return [None]


def _top_level_ternary(e: str) -> tuple[str, str] | None:
    depth, q, colon = 0, None, None
    for i, c in enumerate(e):
        if c == '"':
            q = None if q else c
        if q:
            continue
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
        elif depth == 0 and c == "?":
            colon = e.find(":", i)
            if colon > 0:
                return e[i + 1: colon].strip(), e[colon + 1:].strip()
    return None


def _path(e: str) -> list[str] | None:
    """`a.b["c"].d` -> ["a", "b", '["c"]', "d"]; None when it is not a plain reference."""
    parts = re.findall(r"[A-Za-z_][\w-]*|\[[^\]]*\]", e)
    rebuilt = "".join(("." + p if not p.startswith("[") else p) for p in parts).lstrip(".")
    if not parts or rebuilt.replace(" ", "") != e.replace(" ", ""):
        return None
    return parts


def _walk(base: Any, rest: list[str]) -> Any:
    for p in rest:
        key = p[1:-1].strip('"') if p.startswith("[") else p
        if isinstance(base, dict) and key in base:
            base = base[key]
        else:
            return Unknown(f"<{key}>")
    return base


def plain(name: str) -> str:
    """A name without its placeholders and quotes: "RIDENEST_<env>"."GOLD" -> ridenest.gold."""
    name = re.sub(r"[_-]?<[^>]*>[_-]?", "", str(name))
    return ".".join(p.strip('"` ') for p in name.split(".")).strip(".").lower()
