"""OWL + SKOS + SHACL in Turtle, written without dependencies.

Concepts -> owl:Class; properties -> owl:DatatypeProperty; relationships -> owl:ObjectProperty
(functional when many-to-one); enum values -> SKOS concept schemes; constraints -> SHACL node
shapes (unique -> dash:uniqueValueForClass); bindings and evidence -> ks: annotations, so
the graph keeps its lineage to physical tables.
"""
from __future__ import annotations

from typing import Any

from ..models import Ontology, PropertyType
from ..naming import slug
from . import Output, header, publishable

_XSD = {PropertyType.string: "xsd:string", PropertyType.int: "xsd:integer", PropertyType.decimal: "xsd:decimal",
        PropertyType.float: "xsd:double", PropertyType.boolean: "xsd:boolean", PropertyType.date: "xsd:date",
        PropertyType.timestamp: "xsd:dateTime", PropertyType.enum: "xsd:string"}


def lit(text: Any, lang: str | None = None) -> str:
    s = str(text).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "")
    return f'"{s}"' + (f"@{lang}" if lang else "")


def _block(subject: str, pairs: list[tuple[str, str]]) -> str:
    body = " ;\n    ".join(f"{p} {o}" for p, o in pairs)
    return f"{subject}\n    {body} .\n"


def _prop_iri(concept: str, prop: str) -> str:
    return f":{slug(concept)}_{slug(prop)}"


def compile(ont: Ontology, base_iri: str | None = None, **_: Any) -> Output:
    base = (base_iri or f"https://keystone.example/ontology/{ont.domain}").rstrip("#/")
    out = [header(ont, "OWL, SKOS and SHACL", "#", sketch=False)]
    out.append("\n".join(f"@prefix {p}: <{u}> ." for p, u in [
        ("", base + "#"), ("owl", "http://www.w3.org/2002/07/owl#"),
        ("rdf", "http://www.w3.org/1999/02/22-rdf-syntax-ns#"), ("rdfs", "http://www.w3.org/2000/01/rdf-schema#"),
        ("xsd", "http://www.w3.org/2001/XMLSchema#"), ("skos", "http://www.w3.org/2004/02/skos/core#"),
        ("sh", "http://www.w3.org/ns/shacl#"), ("dash", "http://datashapes.org/dash#"),
        ("dcterms", "http://purl.org/dc/terms/"), ("ks", "https://keystone.dev/ns#")]) + "\n")
    meta = [("a", "owl:Ontology"), ("dcterms:title", lit(ont.domain)), ("owl:versionInfo", lit(ont.version))]
    if ont.owner:
        meta.append(("dcterms:creator", lit(ont.owner)))
    if ont.description:
        meta.append(("dcterms:description", lit(ont.description, "en")))
    out.append(_block(f"<{base}>", meta))

    concepts = {n: c for n, c in ont.concepts.items() if publishable(c.status)}
    out.append("# --- Classes and datatype properties ---\n")
    for name, c in concepts.items():
        pairs = [("a", "owl:Class")]
        pairs += [("rdfs:label", lit(v, k)) for k, v in (c.label or {"en": name}).items()]
        if c.definition:
            pairs.append(("skos:definition", lit(c.definition, "en")))
        pairs += [("skos:altLabel", lit(s)) for s in c.synonyms]
        if c.parent and c.parent in concepts:
            pairs.append(("rdfs:subClassOf", f":{c.parent}"))
        pairs.append(("ks:status", lit(c.status.value)))
        if c.owner:
            pairs.append(("ks:owner", lit(c.owner)))
        if c.identity_key:
            pairs.append(("ks:identityKey", _prop_iri(name, c.identity_key)))
        pairs += [("ks:boundTo", lit(b.table)) for b in c.bindings]  # type: ignore[union-attr]
        pairs += [("ks:evidence", lit(str(e))) for e in c.evidence]
        out.append(_block(f":{name}", pairs))
        for pname, p in c.properties.items():
            pp = [("a", "owl:DatatypeProperty"), ("rdfs:domain", f":{name}"), ("rdfs:range", _XSD[p.type])]
            pp += [("rdfs:label", lit(v, k)) for k, v in (p.label or {"en": pname}).items()]
            if p.description:
                pp.append(("skos:definition", lit(p.description, "en")))
            if p.unit:
                pp.append(("ks:unit", lit(p.unit)))
            if p.classification:
                pp.append(("ks:classification", lit(p.classification)))
            pp.append(("ks:column", lit(f"{p.binding or c.primary_table}.{p.column or pname}")))
            if p.values:
                pp.append(("ks:vocabulary", f"{_prop_iri(name, pname)}_scheme"))
            out.append(_block(_prop_iri(name, pname), pp))

    out.append("# --- Relationships ---\n")
    rels = [r for r in ont.relationships if publishable(r.status) and r.from_ in concepts and r.to in concepts]
    for r in rels:
        rp = [("a", "owl:ObjectProperty" + (", owl:FunctionalProperty" if r.cardinality in ("n..1", "1..1") else "")),
              ("rdfs:domain", f":{r.from_}"), ("rdfs:range", f":{r.to}"), ("rdfs:label", lit(r.verb, "en")),
              ("ks:cardinality", lit(r.cardinality)), ("ks:status", lit(r.status.value))]
        if r.join:
            rp.append(("ks:join", lit(f"{r.join.from_} = {r.join.to}")))
        out.append(_block(f":{slug(r.from_)}_{slug(r.verb)}_{slug(r.to)}", rp))

    out.append("# --- Vocabularies (SKOS) ---\n")
    for name, c in concepts.items():
        for pname, p in c.properties.items():
            if not p.values:
                continue
            scheme = f"{_prop_iri(name, pname)}_scheme"
            out.append(_block(scheme, [("a", "skos:ConceptScheme"), ("rdfs:label", lit(f"{name}.{pname}"))]))
            for v in p.values:
                out.append(_block(f"{_prop_iri(name, pname)}_{slug(v)}",
                                  [("a", "skos:Concept"), ("skos:prefLabel", lit(v)), ("skos:inScheme", scheme),
                                   ("skos:notation", lit(v))]))

    out.append("# --- Shapes (SHACL) ---\n")
    for name, c in concepts.items():
        props: list[str] = []
        cons = {(k.kind, k.target) for k in ont.constraints if k.concept == name and publishable(k.status)
                and not k.binding}
        for pname, p in c.properties.items():
            if p.binding:
                continue
            parts = [f"sh:path {_prop_iri(name, pname)}", f"sh:datatype {_XSD[p.type]}", "sh:maxCount 1"]
            if ("not_null", pname) in cons or pname == c.identity_key:
                parts.append("sh:minCount 1")
            if ("unique", pname) in cons:
                parts.append("dash:uniqueValueForClass true")
            if p.values:
                parts.append("sh:in ( " + " ".join(lit(v) for v in p.values) + " )")
            props.append("[ " + " ; ".join(parts) + " ]")
        for r in rels:
            if r.from_ == name:
                parts = [f"sh:path :{slug(r.from_)}_{slug(r.verb)}_{slug(r.to)}", f"sh:class :{r.to}"]
                if r.cardinality in ("n..1", "1..1"):
                    parts.append("sh:maxCount 1")
                if r.join and ("not_null", r.join.from_) in cons:
                    parts.append("sh:minCount 1")
                props.append("[ " + " ; ".join(parts) + " ]")
        pairs = [("a", "sh:NodeShape"), ("sh:targetClass", f":{name}")] + [("sh:property", p) for p in props]
        out.append(_block(f":{name}Shape", pairs))

    out.append("# --- Metrics ---\n")
    for mid, m in ont.metrics.items():
        if publishable(m.status) and m.base in concepts and m.expr:
            mp = [("a", "ks:Metric"), ("ks:base", f":{m.base}"), ("ks:expression", lit(m.expr)),
                  ("ks:language", lit(m.language)), ("ks:status", lit(m.status.value))]
            mp += [("rdfs:label", lit(v, k)) for k, v in (m.label or {}).items()]
            if m.description:
                mp.append(("skos:definition", lit(m.description, "en")))
            out.append(_block(f":metric_{mid}", mp))
    return {f"{ont.domain}.ttl": "\n".join(out)}
