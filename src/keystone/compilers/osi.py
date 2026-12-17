"""Open Semantic Interchange (OSI) YAML: datasets, relationships, metrics.

Structure follows the OSI core model (semantic model -> datasets with fields, relationships,
metrics). Field names are a sketch: check them against the published OSI spec version.
"""
from __future__ import annotations

from typing import Any

import yaml

from ..models import Ontology, PropertyType, Status
from ..semantic import dimensions
from . import Output, header, publishable


def compile(ont: Ontology, **_: Any) -> Output:
    datasets = []
    for name, c in ont.concepts.items():
        if not publishable(c.status) or not c.primary_table:
            continue
        dims = {d.prop for d in dimensions(ont, name) if d.concept == name}
        fields = []
        for pname, p in c.properties.items():
            if p.binding:
                continue
            f: dict[str, Any] = {"name": pname, "expression": p.column or pname}
            if pname in dims:
                f["dimension"] = {"is_time": p.type in (PropertyType.date, PropertyType.timestamp)}
            if p.description:
                f["description"] = p.description
            if p.label:
                f["label"] = p.label.get("en", pname)
            fields.append(f)
        ds: dict[str, Any] = {"name": name, "source": c.primary_table}
        if c.identity_key:
            ds["primary_key"] = [c.identity_key]
        if c.definition:
            ds["description"] = c.definition
        if c.synonyms:
            ds["ai_context"] = {"synonyms": c.synonyms}
        ds["fields"] = fields
        datasets.append(ds)

    names = {d["name"] for d in datasets}
    relationships = []
    for r in ont.relationships:
        if publishable(r.status) and r.join and r.from_ in names and r.to in names and "." not in r.join.from_:
            relationships.append({"name": f"{r.from_}_{r.verb.replace(' ', '_')}_{r.to}".lower(),
                                  "from": r.from_, "to": r.to,
                                  "from_columns": [r.join.from_], "to_columns": [r.join.to]})
    metrics = []
    for mid, m in ont.metrics.items():
        if publishable(m.status) and m.language == "sql" and m.base in names:
            entry: dict[str, Any] = {"name": mid, "expression": f"{m.expr}", "dataset": m.base}
            if m.description:
                entry["description"] = m.description
            if m.status != Status.certified:
                entry["custom_extensions"] = [{"vendor_name": "keystone", "data": {"status": m.status.value}}]
            metrics.append(entry)

    doc = {"semantic_model": [{"name": ont.domain, "description": ont.description or f"{ont.domain} ontology",
                               "datasets": datasets, "relationships": relationships, "metrics": metrics}]}
    text = yaml.safe_dump(doc, sort_keys=False, allow_unicode=True, width=110)
    return {f"{ont.domain}.osi.yaml": header(ont, "OSI", "#") + text}
