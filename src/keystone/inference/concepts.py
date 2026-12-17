"""Cluster tables into concepts; infer identity, bindings, properties, labels and definitions."""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass

from ..catalog import Asset, AssetKind, Catalog, EdgeKind, fqn
from ..discovery.config import ProjectConfig
from ..i18n import detect_language
from ..models import Binding, Concept, Evidence, Property, PropertyType
from ..naming import (DEFAULT_SYNONYMS, LAYER_RANK, TEMPORAL_SUFFIXES, concept_base, concept_name, singular,
                      slug, strip_affixes, words)

PII_NAMES = {
    "email", "e_mail", "email_address", "phone", "phone_number", "mobile", "sin", "ssn", "nas", "birth_date",
    "date_of_birth", "dob", "first_name", "last_name", "full_name", "address", "street", "postal_code",
    "zip", "zip_code", "passport", "passport_number", "iban", "card_number", "pan", "ip_address",
}
MATCH_NAMES = {"email", "email_address", "phone", "phone_number", "mobile", "sin", "ssn", "nas", "passport",
               "passport_number", "date_of_birth", "birth_date"}
TIME_GRAIN_COLUMNS = ("snapshot_month", "snapshot_date", "as_of_date", "business_date", "report_date",
                      "period", "month")
_TYPES = [
    (("string", "varchar", "char", "text", "nvarchar"), PropertyType.string),
    (("bigint", "int", "integer", "smallint", "tinyint", "long", "int64"), PropertyType.int),
    (("decimal", "numeric", "number", "money"), PropertyType.decimal),
    (("double", "float", "real"), PropertyType.float),
    (("boolean", "bool", "bit"), PropertyType.boolean),
    (("timestamp", "datetime"), PropertyType.timestamp),
    (("date",), PropertyType.date),
]


def is_pii(col: Asset) -> bool:
    if any(c.upper() in ("PII", "PERSONAL", "SENSITIVE") for c in col.classification):
        return True
    name = col.name.lower()
    return name in PII_NAMES or name.removesuffix("_hash") in PII_NAMES


def guess_type(col: Asset, catalog: Catalog) -> tuple[PropertyType, list[str] | None]:
    for test_edge in catalog.edges_to(col.id, EdgeKind.tests):
        test = catalog.assets.get(test_edge.src)
        if test and test.properties.get("test_name") == "accepted_values":
            values = (test.properties.get("args") or {}).get("values")
            if values:
                return PropertyType.enum, [str(v) for v in values]
    dt = (col.data_type or "").lower()
    for prefixes, ptype in _TYPES:
        if dt.startswith(prefixes):
            return ptype, None
    n = col.name.lower()
    if n.endswith(("_date", "_month", "_day")) or n == "date":
        return PropertyType.date, None
    if n.endswith(("_at", "_ts", "_timestamp")):
        return PropertyType.timestamp, None
    if n.startswith(("is_", "has_")) or n.endswith("_flag"):
        return PropertyType.boolean, None
    if n.startswith(("days_", "num_", "nb_", "count_")) or n.endswith(("_count", "_days", "_qty")):
        return PropertyType.int, None
    if any(w in n for w in ("amount", "balance", "amt", "price", "rate", "principal", "value")):
        return PropertyType.decimal, None
    return PropertyType.string, None


def build_property(col: Asset, catalog: Catalog, binding: str | None) -> Property:
    ptype, values = guess_type(col, catalog)
    labels = {k: col.properties[f"label_{k}"] for k in ("en", "fr") if col.properties.get(f"label_{k}")}
    classification = "PII" if is_pii(col) else (col.classification[0] if col.classification else None)
    # Column-level evidence stays in the catalog; the ontology stays reviewable.
    return Property(type=ptype, values=values, description=col.description, label=labels or None,
                    unit=col.properties.get("unit"), classification=classification, binding=binding)


def best_evidence(asset: Asset) -> Evidence:
    """File-and-line evidence first: it is what a reviewer can open."""
    return sorted(asset.evidence, key=lambda e: (e.line is None, e.source))[0]


def _terms_for(catalog: Catalog, asset_id: str) -> list[Asset]:
    return [catalog.assets[e.src] for e in catalog.edges_to(asset_id, EdgeKind.describes) if e.src in catalog.assets]


@dataclass
class Identity:
    key: str | None = None
    grain: list[str] | None = None
    evidence: Evidence | None = None
    tested: bool = False


def _identity(tables: list[Asset], catalog: Catalog) -> Identity:
    """Identity criteria, strongest first: primary key, unique + not_null, declared dbt entity,
    unique alone, a composite unique test (grain), then a column named after the concept."""
    def found(col: Asset, why: str, tested: bool = True) -> Identity:
        return Identity(col.name, None, Evidence(source=fqn(col.id), detail=f"identity key: {why}"), tested)

    for rule in ("strong", "unique"):
        for t in tables:
            for col in catalog.columns_of(t.id):
                tests = catalog.tests_on(col.id)
                if rule == "strong":
                    if col.properties.get("primary_key"):
                        return found(col, "primary key")
                    if {"unique", "not_null"} <= tests:
                        return found(col, "unique and not_null tests")
                    if col.properties.get("entity_type") == "primary":
                        return found(col, "dbt semantic primary entity")
                elif "unique" in tests or col.properties.get("unique"):
                    return found(col, "unique test")
                elif any(e.properties.get("to_cardinality", "one") == "one"
                         for e in catalog.edges_to(col.id, EdgeKind.references)):
                    return found(col, "target of a relationship (the one side)")
    for t in tables:
        if combo := t.properties.get("primary_key_columns"):
            return Identity(None, list(combo), Evidence(source=fqn(t.id), detail="grain: composite primary key"), True)
        for e in catalog.edges_to(t.id, EdgeKind.tests):
            test = catalog.assets.get(e.src)
            if test and test.properties.get("test_name") == "unique_combination_of_columns":
                combo = (test.properties.get("args") or {}).get("combination_of_columns") or []
                if combo:
                    return Identity(None, [str(c) for c in combo], Evidence(
                        source=fqn(t.id), detail="grain: unique_combination_of_columns test"), True)
    for t in tables:
        raw = singular(strip_affixes(slug(t.properties.get("original_name") or t.name)))
        names = {c.name: c for c in catalog.columns_of(t.id)}
        flat = raw.replace("_", "")
        # A dimension with both: facts join on the warehouse key (customer_key), not the source id.
        for candidate in (f"{raw}_key", f"{raw}_id", f"{flat}key", f"{flat}id", "id", "key"):
            if candidate in names:
                return found(names[candidate], "named after the concept", tested=False)
    # Catalogs without constraints: a non-nullable column documented as the key or identifier.
    for t in tables:
        for col in catalog.columns_of(t.id):
            if col.properties.get("nullable") is False and _KEY_WORDS.search(col.description or ""):
                return found(col, f"non-nullable, described as '{col.description}'", tested=False)
    return Identity()


_KEY_WORDS = re.compile(r"(?i)\b(primary key|unique (?:key|id|identifier)|golden (?:id|identifier)|identifier)\b")


GENERIC_KEYS = {"id", "key", "code", "uuid", "sk"}  # too generic to match across tables by name
def generic_key(name: str) -> bool:
    """Too generic to match across tables by name: id, key, _key, _payments_key..."""
    return name in GENERIC_KEYS or name.startswith("_")


def link_by_name(catalog: Catalog, config: ProjectConfig) -> bool:
    """Name-based links are a fallback for warehouses that declare no relationships at all."""
    if config.link_by_name != "auto":
        return config.link_by_name == "always"
    return not catalog.edges_of(EdgeKind.references)


_BRIDGE_NAME = re.compile(r"^(bridge|brg|xref|link|map)_|_x_")
_DEFAULT_EXCLUDE = (r"(^|_)(time|date)_spine(_|$)", r"^metricflow_",
                    r"^(localdatetable|datetabletemplate)_",  # Power BI auto date/time tables
                    r"^[\W_]*(key[ _]?)?measures?([ _]?table)?$")  # a Power BI table that only holds measures


def is_bridge(table: Asset, catalog: Catalog) -> bool:
    """An associative table: named like one (bridge_a_x_b) or made of foreign keys only."""
    cols = catalog.columns_of(table.id)
    fk_cols = [c for c in cols if catalog.edges_from(c.id, EdgeKind.references)]
    targets = {catalog.assets[e.dst].parent for c in fk_cols for e in catalog.edges_from(c.id, EdgeKind.references)
               if e.dst in catalog.assets}
    if len(targets) < 2:
        return False
    if _BRIDGE_NAME.search(table.name):
        return True
    others = [c for c in cols if c not in fk_cols]
    # Amounts make it a fact (Balances: month, series, value), not an associative table.
    if any(_is_amount(c, catalog) for c in others):
        return False
    own_key = any("unique" in catalog.tests_on(c.id) for c in others)
    return not own_key and len(cols) <= len(fk_cols) + 2


def _is_amount(col: Asset, catalog: Catalog) -> bool:
    """A column a measure aggregates, or a decimal / floating-point one."""
    if any(catalog.assets[e.src].kind == AssetKind.measure for e in catalog.edges_to(col.id, EdgeKind.uses)
           if e.src in catalog.assets):
        return True
    return (col.data_type or "").lower().startswith(("decimal", "numeric", "number", "money", "double", "float", "real"))


def subdomain_of(table: Asset) -> str | None:
    """mart_payments.x -> payments; models/marts/finance/x -> finance."""
    parts = fqn(table.id).split(".")
    if len(parts) == 3:
        m = re.match(r"^(?:mart|marts|gold|dm|dwh)_(.+?)(?:_latest)?$", parts[1])
        if m:
            return m.group(1)
    folder = table.properties.get("dbt_folder", "").split("/")
    if len(folder) > 1 and folder[0] in ("mart", "marts", "gold", "staging", "intermediate", "silver"):
        return folder[1]
    return None


def cluster(catalog: Catalog, config: ProjectConfig) -> dict[str, list[Asset]]:
    """Group silver and gold tables that describe the same thing. Gold-layer tables rank first.
    Bridges and excluded tables (time spines, `exclude_tables`) are left out."""
    exclude = [re.compile(x) for x in (*_DEFAULT_EXCLUDE, *config.exclude_tables)]
    groups: dict[str, list[Asset]] = defaultdict(list)
    for t in catalog.tables():
        if t.layer == "bronze" or not catalog.columns_of(t.id):
            continue
        if any(x.search(t.name) for x in exclude) or is_bridge(t, catalog):
            continue
        name = t.properties.get("original_name") or t.name
        if str(t.properties.get("table_type", "")).upper() == "VIEW":
            name = re.sub(r"(?i)^(v|vw|view)_", "", name)  # only views: v_ can start a real table name
        groups[concept_name(name, config.synonyms)].append(t)
    for tables in groups.values():
        tables.sort(key=lambda a: (LAYER_RANK.get(a.layer, 3), a.id))
    return dict(groups)


def build_concepts(catalog: Catalog, config: ProjectConfig,
                   findings: list[str] | None = None) -> tuple[dict[str, Concept], dict[str, str]]:
    """Returns concepts and a map table id -> concept name.

    A concept needs identity criteria: tables with no key, unique test or grain are not
    modelled (an aggregate or a report, usually) and are reported in `findings` instead.
    """
    findings = findings if findings is not None else []
    concepts: dict[str, Concept] = {}
    table_concept: dict[str, str] = {}
    synonyms = DEFAULT_SYNONYMS | config.synonyms
    joins = catalog.edges_of(EdgeKind.joins_with)
    unkeyed: list[str] = []
    groups = sorted(cluster(catalog, config).items())
    # With a gold layer, the business model is there: silver tables named after source systems
    # (erp_px_cat_g1v2, keyed only by a column called 'id') feed it and stay in the lineage. Silver
    # tables with real identity evidence (a declared key, dbt unique tests) remain concepts.
    if any(t.layer == "gold" for _, ts in groups for t in ts):
        def upstream_only(ts: list[Asset]) -> bool:
            return all(t.layer in ("bronze", "silver") for t in ts) and not _identity(ts, catalog).tested
        upstream = [fqn(t.id) for _, ts in groups if upstream_only(ts) for t in ts]
        groups = [(n, ts) for n, ts in groups if not upstream_only(ts)]
        if upstream:
            findings.append(f"{len(upstream)} silver tables kept as lineage, not concepts (the gold layer defines "
                            "the business model): " + ", ".join(upstream[:10]) + (" ..." if len(upstream) > 10 else ""))
    # Keys of every keyed group, so a keyless fact table can be recognised by columns named like
    # them even when the warehouse declares no foreign keys (Synapse dedicated pools).
    other_keys = {i.key for _, ts in groups if (i := _identity(ts, catalog)).key and not generic_key(i.key)}         if link_by_name(catalog, config) else set()
    for name, tables in groups:
        try:
            concept = _build_one(name, tables, catalog, config, synonyms, joins, other_keys)
        except Exception as exc:  # one bad item never stops the run
            findings.append(f"concept {name}: skipped ({type(exc).__name__}: {str(exc).splitlines()[0] if str(exc) else ''})")
            continue
        if concept is None:
            unkeyed += [fqn(t.id) for t in tables]
            continue
        concepts[name] = concept
        for t in tables:
            table_concept[t.id] = name
    if unkeyed:
        findings.append(f"{len(unkeyed)} tables not modelled as concepts (no key, unique test or grain): "
                        + ", ".join(unkeyed[:10]) + (" ..." if len(unkeyed) > 10 else ""))
    return concepts, table_concept


def _build_one(name: str, tables: list[Asset], catalog: Catalog, config: ProjectConfig,
               synonyms: dict[str, str], joins: list, other_keys: set[str] | None = None) -> Concept | None:
    primary = tables[0]
    ident = _identity(tables, catalog)
    key, tested = ident.key, ident.tested
    if key is None and ident.grain is None:
        # A fact table has no key of its own but points at other concepts (Sales -> Product,
        # Store): it is an event concept. A keyless table that references nothing is a report.
        fks = [c for t in tables for c in catalog.columns_of(t.id) if catalog.edges_from(c.id, EdgeKind.references)
               or any(c.name == k or (c.name.endswith(k) and len(c.name) > len(k)) for k in other_keys or ())]
        if not fks:
            return None
        ident = Identity(None, None, Evidence(source=fqn(primary.id),
                                             detail=f"fact table: no own key, references {len(fks)} concept keys"))
    evidence = [best_evidence(t) for t in tables if t.evidence]
    if ident.evidence:
        evidence.append(ident.evidence)

    bindings = []
    for t in tables:
        cols = {c.name for c in catalog.columns_of(t.id)}
        grain = ident.grain if ident.grain and set(ident.grain) <= cols else None
        time_col = next((c for c in TIME_GRAIN_COLUMNS if c in cols), None)
        if key in cols and t.name.endswith(TEMPORAL_SUFFIXES) and time_col:
            grain = [key, time_col]
        bindings.append(Binding(table=fqn(t.id), layer=t.layer, grain=grain))

    properties: dict[str, Property] = {}
    match: list[str] = []
    for t in tables:
        for col in catalog.columns_of(t.id):
            if col.name in properties:
                continue
            properties[col.name] = build_property(col, catalog, None if t is primary else fqn(t.id))
            if t is not primary and col.name.removesuffix("_hash") in MATCH_NAMES:
                match.append(col.name)

    terms = [term for t in tables for term in _terms_for(catalog, t.id)]
    concept_terms = [x for x in terms if x.properties.get("kind") == "concept"]
    # Several glossaries may describe one table (an English YAML, a French workbook): the term
    # named like the concept gives the definition; labels come from whichever term has them.
    term = next((x for x in concept_terms if slug(x.name) == slug(name)), concept_terms[0] if concept_terms else None)
    definition, def_ev = None, None
    if term and term.description:
        definition, def_ev = term.description, term.evidence[0] if term.evidence else None
    else:
        described = next((t for t in tables if t.description), None)
        if described:
            definition = described.description
            def_ev = Evidence(source=fqn(described.id), detail="table description")
    if def_ev:
        evidence.append(def_ev)
    # Every glossary definition is kept in its language; English is the default definition.
    definitions: dict[str, str] = {}
    for x in [term, *concept_terms] if term else concept_terms:
        if x.description:
            definitions.setdefault(detect_language(x.description), x.description)
    if definition and not definitions:
        definitions[detect_language(definition)] = definition
    definition = definitions.get("en") or definition

    label = {"en": (term.properties.get("label_en") if term else None) or words(name)}
    label_fr = next((x.properties["label_fr"] for x in [term, *concept_terms] if x and x.properties.get("label_fr")), None)
    if label_fr:
        label["fr"] = label_fr
    own = concept_base(primary.name, config.synonyms).replace("_", " ")
    # Synonyms from every glossary describing the concept (an English CSV and a French YAML, say).
    syn = list(dict.fromkeys(s for x in concept_terms for s in x.properties.get("synonyms", []) if s.lower() != own))
    for t in tables:
        raw = singular(strip_affixes(t.name)).replace("_", " ")
        if raw != own and raw not in syn and raw in synonyms:
            syn.append(raw)

    # Queries joining two bindings on the identity key corroborate the merge.
    ids = {f"column:{fqn(t.id)}.{key}" for t in tables} if key else set()
    for e in joins:
        if e.src in ids and e.dst in ids:
            evidence.append(Evidence(source=e.evidence[0].source if e.evidence else "query history",
                                     detail=f"{e.properties.get('count', 1)} queries join bindings on {key}"))

    confidence = 0.5
    confidence += 0.15 if primary.layer == "gold" else 0.0
    confidence += 0.15 if tested else 0.0
    confidence += 0.1 if term else 0.05 if definition else 0.0
    confidence += 0.05 * min(2, len(primary.sources) - 1)
    return Concept(
        label=label, definition=definition, definitions=definitions, identity_key=key, identity_match=match,
        bindings=bindings, properties=properties, synonyms=syn, subdomain=subdomain_of(primary),
        owner=(term.owner if term else None) or primary.owner,
        confidence=round(min(confidence, 0.97), 2), evidence=evidence)


def concept_of_table(catalog: Catalog, table_concept: dict[str, str], table: str) -> str | None:
    tid = table if table.startswith("table:") else catalog.resolve_table(table)
    return table_concept.get(tid) if tid else None


__all__ = ["build_concepts", "cluster", "concept_of_table", "is_bridge", "is_pii", "PII_NAMES"]
