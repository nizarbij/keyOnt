"""Layouts of a company's own files, mapped once onto Keystone fields, then read by code.

Readers know the standard formats (dbt, SQL, Power BI, catalogs, dictionaries with usual headers).
Every company also has its own: ingestion configs, access matrices, classification sheets with house
headers. Discovery groups such record sets by layout (the same field names) and reports the ones it
does not recognise. An agent (GitHub Copilot in VS Code, through Keystone's MCP tools) or a person maps
each layout onto Keystone fields; the mapping is saved in `keystone.layouts.yml` at the root of the
project, and from then on code applies it to every file with that layout.

So the model sees field names and a few example values, never whole files and never code; cost grows
with the number of layouts, not with the size of the repository; and the result is reproducible and
reviewable, like any other configuration.
"""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .tabular import RecordSet, norm

FILE = "keystone.layouts.yml"
Kind = Literal["inventory", "glossary", "lineage", "access", "query_history", "ignore"]

# What each kind of file says, and the Keystone fields it can fill (required ones first).
KINDS: dict[str, dict[str, Any]] = {
    "inventory": {"means": "a schema export: one row per column, with its table and data type",
                  "required": ["table", "column", "data_type"],
                  "optional": ["nullable", "definition", "classification", "owner"]},
    "glossary": {"means": "a data dictionary, glossary or classification sheet: business meaning of terms, "
                          "tables or columns (definitions, labels, sensitivity, owners)",
                 "required": [], "one_of": ["term", "table"],
                 "optional": ["column", "kind", "definition", "label_en", "label_fr", "synonyms",
                              "classification", "unit", "owner", "steward"]},
    "lineage": {"means": "data movement: a source feeds a target (ingestion configs, ETL mappings, pipelines)",
                "required": ["source_table", "target_table"],
                "optional": ["source_column", "target_column", "transformation"]},
    "access": {"means": "access rights (RBAC): a role or group may read or write a table, schema or column",
               "required": ["role", "table"], "optional": ["column", "privilege"]},
    "query_history": {"means": "a log of SQL queries that were run", "required": ["statement_text"],
                      "optional": ["count"]},
    "ignore": {"means": "configuration that says nothing about data meaning, lineage or access "
                        "(technical settings, credentials, scheduling)", "required": [], "optional": []},
}


class Layout(BaseModel):
    """One layout: what kind of file it is and which of its fields fill which Keystone field."""
    model_config = ConfigDict(extra="forbid")
    kind: Kind
    fields: dict[str, str] = Field({}, description="Keystone field -> field name in the file")
    headers: list[str] = []
    files: list[str] = []
    note: str | None = None
    by: str | None = None

    @model_validator(mode="after")
    def _valid(self) -> Layout:
        spec = KINDS[self.kind]
        allowed = set(spec["required"]) | set(spec.get("one_of", [])) | set(spec["optional"])
        unknown = set(self.fields) - allowed
        if unknown:
            raise ValueError(f"{self.kind}: unknown Keystone field(s) {sorted(unknown)}; allowed: {sorted(allowed)}")
        missing = [f for f in spec["required"] if f not in self.fields]
        if missing:
            raise ValueError(f"{self.kind}: map the required field(s) {missing}")
        if spec.get("one_of") and not set(spec["one_of"]) & set(self.fields):
            raise ValueError(f"{self.kind}: map at least one of {spec['one_of']}")
        if self.headers:
            absent = [h for h in self.fields.values() if h not in self.headers]
            if absent:
                raise ValueError(f"{absent} are not fields of this layout; its fields are {self.headers}")
        return self


def signature(rs: RecordSet) -> str:
    """Same field names (whatever their order or case) = same layout."""
    key = "|".join(sorted({norm(h) for h in rs.headers}))
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:10]


def sample(rs: RecordSet, rows: int = 3, width: int = 40) -> list[dict[str, str]]:
    """A few example values, shortened: enough to recognise a table name or a role, not to copy data."""
    def short(v: Any) -> str:
        s = str(v)
        return s if len(s) <= width else s[: width - 1] + "…"
    return [{k: short(v) for k, v in r.items() if v not in ("", None)} for r in rs.rows[:rows]]


def apply(rs: RecordSet, layout: Layout) -> RecordSet:
    """The same rows under Keystone's field names, so the standard readers read them."""
    rows = [{key: row.get(header, "") for key, header in layout.fields.items()} for row in rs.rows]
    return RecordSet(rs.name, rows, rs.lines)


def load(root: Path) -> dict[str, Layout]:
    path = root / FILE
    if not path.exists():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return {sig: Layout.model_validate(v) for sig, v in (data.get("layouts") or {}).items()}


def save(root: Path, layouts: dict[str, Layout]) -> Path:
    path = root / FILE
    header = ("# Layouts of this project's own files, mapped onto Keystone fields.\n"
              "# Written by the discovery agent (GitHub Copilot through Keystone's MCP tools) or by hand;\n"
              "# review it like any configuration. Discovery applies each mapping to every file with that layout.\n")
    body = {"layouts": {sig: l.model_dump(exclude_none=True, exclude_defaults=True) | {"kind": l.kind}
                        for sig, l in sorted(layouts.items())}}
    path.write_text(header + yaml.safe_dump(body, sort_keys=False, allow_unicode=True, width=110), encoding="utf-8")
    return path


def guide() -> dict[str, Any]:
    """The kinds and Keystone fields an agent maps onto, with what each means."""
    return KINDS
