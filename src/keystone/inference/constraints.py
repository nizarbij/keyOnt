"""dbt tests and catalog keys become constraints (SHACL-style shapes)."""
from __future__ import annotations

from ..catalog import AssetKind, Catalog, EdgeKind, fqn
from ..models import Concept, Constraint, Evidence

_KINDS = {
    "unique": "unique", "not_null": "not_null", "accepted_values": "accepted_values",
    "relationships": "relationship", "accepted_range": "range", "expression_is_true": "expression",
    "unique_combination_of_columns": "unique_combination",
}


def _a(word: str) -> str:
    return ("an " if word[:1].lower() in "aeiou" else "a ") + word


def _rule(kind: str, concept: str, prop: str | None, args: dict, target_concept: str | None) -> str:
    if kind == "unique":
        return f"{concept}.{prop} is unique"
    if kind == "not_null":
        return f"Every {concept} has {_a(prop)}"
    if kind == "accepted_values":
        return f"{concept}.{prop} is one of: {', '.join(map(str, args.get('values', [])))}"
    if kind == "relationship":
        return f"Every {concept}.{prop} matches {_a(target_concept or 'known record')}"
    if kind == "range":
        return f"{concept}.{prop} is between {args.get('min_value', '-inf')} and {args.get('max_value', 'inf')}"
    if kind == "unique_combination":
        return f"{concept} is unique on ({', '.join(args.get('combination_of_columns', []))})"
    return f"{concept}: {args.get('expression', 'expression holds')}"


def build_constraints(catalog: Catalog, concepts: dict[str, Concept], table_concept: dict[str, str],
                      findings: list[str] | None = None) -> list[Constraint]:
    findings = findings if findings is not None else []
    out: dict[tuple, Constraint] = {}

    def add(concept: str, kind: str, prop: str | None, table_id: str, args: dict, ev: list[Evidence],
            target_concept: str | None = None) -> None:
        binding = fqn(table_id)
        key = (concept, kind, prop, binding)
        if key in out:
            out[key].evidence += [e for e in ev if e not in out[key].evidence]
            return
        primary = concepts[concept].primary_table == binding
        try:
            out[key] = _constraint(concept, kind, prop, args, target_concept, primary, binding, ev)
        except Exception as exc:  # one bad item never stops the run
            findings.append(f"constraint {concept}.{kind}.{prop}: skipped ({type(exc).__name__}: {str(exc).splitlines()[0] if str(exc) else ''})")

    def _constraint(concept, kind, prop, args, target_concept, primary, binding, ev) -> Constraint:
        return Constraint(
            concept=concept, kind=kind, target=prop, rule=_rule(kind, concept, prop, args, target_concept),
            values=args.get("values") if kind == "accepted_values" else None,
            min=args.get("min_value"), max=args.get("max_value"),
            severity="warn" if args.get("severity", "").lower() == "warn" else "error",
            binding=None if primary else binding, confidence=0.9, evidence=ev)

    for test in catalog.of_kind(AssetKind.test):
        kind = _KINDS.get(test.properties.get("test_name", ""))
        if not kind:
            continue
        args = test.properties.get("args") or {}
        for e in catalog.edges_from(test.id, EdgeKind.tests):
            if e.dst not in catalog.assets:
                continue
            target = catalog.assets[e.dst]
            table_id = target.parent if target.kind == AssetKind.column else target.id
            concept = table_concept.get(table_id or "")
            if not concept:
                continue
            prop = target.name if target.kind == AssetKind.column else None
            target_concept = None
            if kind == "relationship":
                ref = next(iter(catalog.edges_from(target.id, EdgeKind.references)), None)
                ref_col = catalog.assets.get(ref.dst) if ref else None
                target_concept = table_concept.get(ref_col.parent or "") if ref_col else None
            add(concept, kind, prop, table_id, args, test.evidence, target_concept)

    for col in catalog.of_kind(AssetKind.column):
        if col.properties.get("primary_key") and col.parent in table_concept:
            ev = [Evidence(source=fqn(col.id), detail="primary key constraint")]
            add(table_concept[col.parent], "unique", col.name, col.parent, {}, ev)
    return sorted(out.values(), key=lambda c: (c.concept, c.kind, c.target or ""))
