"""How agents use the ontology: resolve terms, describe, compile queries, answer, log gaps.

These functions are the implementation behind the MCP tools (see `keystone.mcp`). Every
answer states the metric and its status, the compiled query, and its sources. When no
governed definition matches, the answer is a knowledge gap, never a guess; the one exception
is a plain count of a concept, answered as `derived` from its identity key and labelled so.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .models import KnowledgeGap, Ontology, Status
from .naming import DEFAULT_SYNONYMS, fold, singular, slug, tokens
from .semantic import Dimension, dimensions, join_tree, metric_view_name

STOPWORDS = {
    "what", "which", "who", "how", "many", "much", "is", "are", "was", "were", "the", "a", "an", "of", "on", "in",
    "for", "to", "do", "does", "did", "we", "our", "us", "have", "has", "by", "per", "and", "or", "with", "this",
    "that", "these", "last", "current", "quarter", "month", "year", "week", "today", "ytd", "show", "me", "give",
    "list", "total", "number", "there", "at", "as", "it", "its", "be", "from", "all",
    "quel", "quelle", "quels", "quelles", "combien", "de", "du", "des", "le", "la", "les", "un", "une", "est",
    "sont", "par", "pour", "sur", "dans", "et", "ou", "nous", "avons", "notre", "nos", "ce", "cette", "ces",
    "mois", "trimestre", "année", "an", "total", "nombre", "en",
}
_BY = {"by", "per", "par"}


# Time comparisons change the metric ("sales last year" is not "sales"): they become tokens.
_COMPARISONS = [
    (r"\b(last|previous|prior) year\b|\byear before\b|\bly\b|\bpy\b", " ly "),
    (r"\byear over year\b|\byoy\b", " yoy "),
    (r"\bmonth over month\b|\bm/m\b|\bmom\b", " mom "),
    (r"\byear to date\b|\bytd\b", " ytd "),
    (r"\b(rolling|moving|trailing) (\d+)\s*(m|months?)\b|\b(\d+)\s*m(onths?)? average\b", " rolling "),
]
# Period filters ("this quarter") are not applied by compile_query yet: they are reported.
_PERIOD = re.compile(r"\b(this|last|previous|current|next) (year|quarter|month|week)\b|\bin (19|20)\d\d\b"
                     r"|\bq[1-4]\b|\b(today|yesterday)\b", re.I)
# Analytical intents a plain metric does not compute: flagged unless the metric's own name says so.
_INTENT = re.compile(r"\b(lowest|highest|minimum|maximum|min|max|top|bottom|best|worst|cumulative|running"
                     r"|rank(?:ing)?|median|percentile|share of|distribution|trend)\b", re.I)


def _comparisons(text: str) -> str:
    text = text.lower()
    for pattern, token in _COMPARISONS:
        text = re.sub(pattern, token, text)
    return text


def _words(text: str, synonyms: dict[str, str]) -> list[str]:
    out = []
    for t in tokens(_comparisons(text)):
        if t in STOPWORDS:
            continue
        s = singular(t)
        out.append(synonyms.get(s, s))
    return out


@dataclass
class Resolution:
    metrics: list[tuple[str, float]] = field(default_factory=list)
    concepts: list[str] = field(default_factory=list)
    filters: dict[str, str] = field(default_factory=dict)
    dimensions: list[str] = field(default_factory=list)
    unknown: list[str] = field(default_factory=list)
    ambiguities: list[str] = field(default_factory=list)


def _synonyms(ont: Ontology) -> dict[str, str]:
    syn = dict(DEFAULT_SYNONYMS) | {"percent": "pct", "percentage": "pct", "pourcentage": "pct"}
    for name, c in ont.concepts.items():
        target = singular(slug(name).split("_")[-1])
        for s in c.synonyms + list((c.label or {}).values()):
            for t in tokens(s):
                if singular(t) != target and len(tokens(s)) == 1:
                    syn.setdefault(singular(t), target)
    return syn


def resolve_term(ont: Ontology, text: str) -> Resolution:
    """Map a phrase (EN or FR, synonyms) to metrics, concepts, filter values and dimensions."""
    syn = _synonyms(ont)
    q = _words(text, syn)
    qset = set(q)
    res = Resolution()
    explained: set[str] = set()

    # A concept named by the question ("agencies" -> Agency) wins over those that only share a word
    # with it (EmployeesByAgency); partial matches are kept only when nothing matches fully.
    full: dict[str, set[str]] = {}
    partial: dict[str, set[str]] = {}
    for name, c in ont.concepts.items():
        phrases = [set(_words(p, syn)) for p in [name, *c.synonyms, *(c.label or {}).values()]]
        hits = {w for p in phrases for w in p} & qset
        if hits:
            (full if any(p and p <= qset for p in phrases) else partial)[name] = hits
    kept = full or partial
    res.concepts = list(kept)
    explained |= {w for hits in kept.values() for w in hits}

    # Rank metrics by how much of the question they cover, then by how fully their name matches.
    # A partial name match counts only when it covers at least two words of the question.
    scored = []
    for mid, m in ont.metrics.items():
        best: tuple[int, float, set[str]] = (0, 0.0, set())
        for phrase in [mid.replace("_", " "), *(m.label or {}).values(), *m.synonyms]:
            words = set(_words(phrase, syn))
            if words:
                hits = len(words & qset)
                score = hits / len(words)
                if (score == 1.0 or (score >= 0.6 and hits >= 2)) and (hits, score) > best[:2]:
                    best = (hits, score, words)
        if best[0]:
            scored.append((mid, best[0], best[1], best[2]))
    scored.sort(key=lambda x: (-x[1], -x[2]))

    all_dims = {d for c in ont.concepts for d in ont.concepts[c].properties}
    for i, w in enumerate(q):
        for c in ont.concepts.values():
            for pname, prop in c.properties.items():
                for v in prop.values or []:
                    if singular(v.lower()) == w and pname not in res.filters:
                        res.filters[pname] = v
                        explained.add(w)
    # "by region", "by branch region" (qualified), "par segment".
    concept_words = {singular(t): n for n in ont.concepts
                     for phrase in [n, *ont.concepts[n].synonyms, *(ont.concepts[n].label or {}).values()]
                     for t in tokens(phrase)}
    raw = [singular(t) for t in tokens(text)]
    for i, t in enumerate(raw):
        if t not in _BY or i + 1 >= len(raw):
            continue
        w = syn.get(raw[i + 1], raw[i + 1])
        qualifier = concept_words.get(w) or concept_words.get(raw[i + 1])
        # French order: "par région de succursale" = by <property> of <concept>.
        french = (i + 3 < len(raw) and raw[i + 2] in ("de", "du", "des", "d")
                  and (concept_words.get(syn.get(raw[i + 3], raw[i + 3])) or concept_words.get(raw[i + 3])))
        if french and raw[i + 1] in ont.concepts[french].properties:
            res.dimensions.append(f"{french}.{raw[i + 1]}")
            explained.update({raw[i + 1], raw[i + 3]})
        elif qualifier and i + 2 < len(raw) and raw[i + 2] in ont.concepts[qualifier].properties:
            res.dimensions.append(f"{qualifier}.{raw[i + 2]}")
            explained.add(raw[i + 2])
        elif qualifier and raw[i + 1] not in all_dims:
            # "by location": group by the concept's name attribute.
            props = ont.concepts[qualifier].properties
            label = next((p for p in (f"{slug(qualifier)}_name", "name", "label", "title") if p in props), None)
            if label:
                res.dimensions.append(f"{qualifier}.{label}")
            else:
                res.ambiguities.append(f"'by {raw[i + 1]}': {qualifier} has no name attribute to group by")
        elif raw[i + 1] in all_dims:
            res.dimensions.append(raw[i + 1])
            explained.add(raw[i + 1])
    explained |= {w for w in q if w in all_dims}
    explained |= {w for w in q if _INTENT.fullmatch(w)}  # flagged by answer(), not a missing metric

    chosen: dict[str, set[str]] = {}
    for mid, n, score, words in scored:
        unexplained = [w for w in q if w not in explained and w not in words and not w.isdigit()]
        concept_words = {w for c in res.concepts for w in _words(c, syn)}
        # A metric whose name is only a concept ("customers") does not answer
        # "customer churn rate": extra content words mean a different, missing metric.
        if words <= concept_words and unexplained:
            res.unknown = unexplained
            continue
        res.metrics.append((mid, n))
        chosen[mid] = words
        explained |= words
    res.unknown = res.unknown or [w for w in q if w not in explained and not w.isdigit()]
    if res.metrics:
        # "new customer orders": the metric already means "new"; do not filter on it again.
        top = chosen[res.metrics[0][0]]
        res.filters = {k: v for k, v in res.filters.items() if singular(v.lower()) not in top}
    ties = [m for m, n, s, _ in scored if m in chosen and (n, s) == next((x[1], x[2]) for x in scored
                                                                          if x[0] == res.metrics[0][0])]         if res.metrics else []
    if len(ties) > 1:
        res.ambiguities.append("metric: " + " or ".join(ties[:3]))
    return res


def describe(ont: Ontology, concept: str) -> dict[str, Any]:
    c = ont.concepts[concept]
    return {
        "concept": concept, "label": c.label, "definition": c.definition, "status": c.status.value,
        "owner": c.owner or ont.owner, "identity_key": c.identity_key,
        "bindings": [b.table for b in c.bindings],  # type: ignore[union-attr]
        "properties": {n: {"type": p.type.value, "classification": p.classification, "values": p.values}
                       for n, p in c.properties.items()},
        "relationships": [r.id for r in ont.relationships if concept in (r.from_, r.to)],
        "metrics": [m for m, x in ont.metrics.items() if x.base == concept],
        "notes": [{"text": n.text, "source": n.source} for n in ont.notes if n.about == f"concept:{concept}"],
        "faq": [{"question": f.question, "answer": f.answer, "status": f.status.value}
                for f in ont.faq if f"concept:{concept}" in f.about],
    }


def search(ont: Ontology, text: str, limit: int = 8) -> list[dict[str, Any]]:
    """Knowledge that mentions these words: definitions, then notes and document snippets, best first."""
    syn = _synonyms(ont)
    q = set(_words(text, syn))
    if not q:
        return []
    found = []
    for name, c in ont.concepts.items():
        for lang, d in ({**c.definitions} or ({"en": c.definition} if c.definition else {})).items():
            found.append((f"concept:{name}", "definition", d, None, lang))
    for mid, m in ont.metrics.items():
        if m.description:
            found.append((f"metric:{mid}", "definition", m.description, None, None))
    found += [(n.about, "note", n.text, n.source, None) for n in ont.notes]
    # FAQ answers people wrote: the question counts as much as the answer when matching.
    for f in ont.faq:
        for lang, a in f.answer.items():
            ask = f.question.get(lang) or f.id
            found.append((", ".join(f.about) or "faq:", "faq", f"{ask} — {a}", f"FAQ ({f.status.value})", lang))
    order = {"faq": 0, "definition": 1, "note": 2}
    scored = []
    for about, kind, body, source, lang in found:
        words = set(_words(f"{about.split(':', 1)[-1]} {body}", syn))
        hits = len(q & words)
        if hits:
            scored.append((-hits, order[kind], about, kind, body, source, lang))
    scored.sort(key=lambda x: x[:3])
    return [{"about": a, "kind": k, "text": b, "source": s, **({"lang": lg} if lg else {})}
            for _, _, a, k, b, s, lg in scored[:limit]]


def traverse(ont: Ontology, concept: str, max_depth: int = 3) -> list[dict[str, Any]]:
    return [{"concept": h.concept, "via": h.parent, "on": f"{h.on_from} = {h.on_to}", "depth": h.depth}
            for h in join_tree(ont, concept, max_depth)]


def get_metric(ont: Ontology, metric_id: str, certified_only: bool = False) -> dict[str, Any]:
    m = ont.metrics[metric_id]
    if certified_only and m.status != Status.certified:
        raise PermissionError(f"metric {metric_id} is {m.status.value}, not certified")
    return {"metric": metric_id, "label": m.label, "status": m.status.value, "base": m.base,
            "expr": m.expr, "description": m.description, "owner": m.owner or ont.owner,
            "dimensions": [d.name for d in dimensions(ont, m.base)],
            "alternatives": [a.model_dump(exclude_none=True, exclude={"evidence"}) for a in m.alternatives]}


def compile_query(ont: Ontology, metric_id: str, dims: list[str] | None = None,
                  filters: dict[str, Any] | None = None, schema: str = "semantic") -> tuple[str, list[str]]:
    """SQL against the metric's published Metric View. Returns (sql, ambiguities)."""
    m = ont.metrics[metric_id]
    available = dimensions(ont, m.base)
    ambiguities: list[str] = []

    def pick(word: str) -> Dimension | None:
        original = word
        if "." in word:
            concept, prop = word.split(".", 1)
            qualified = [d for d in available if d.concept == concept and d.prop == prop]
            if qualified:
                return qualified[0]
            word = prop
        exact = [d for d in available if d.name == word]
        if exact:
            return exact[0]
        by_prop = [d for d in available if d.prop == word]
        if len(by_prop) > 1:
            ambiguities.append(f"'{word}' could be " + " or ".join(f"{d.concept}.{d.prop}" for d in by_prop))
            return None
        if not by_prop:
            # Never drop a requested grouping or filter silently: that answers another question.
            ambiguities.append(f"'{original}' is not reachable from {m.base}; the result is not broken down by it")
            return None
        return by_prop[0]

    group = [d.name for w in dims or [] if (d := pick(w))]
    where = []
    for k, v in (filters or {}).items():
        if d := pick(k):
            val = str(v).replace("'", "''")
            where.append(f"{d.name} = '{val}'")
    select = [*group, f"MEASURE({metric_id}) AS {metric_id}"]
    sql = f"SELECT {', '.join(select)}\nFROM {metric_view_name(ont, m.base, schema)}"
    if where:
        sql += "\nWHERE " + " AND ".join(where)
    if group:
        sql += "\nGROUP BY " + ", ".join(group)
    return sql, ambiguities


@dataclass
class Answer:
    question: str
    status: str  # certified | draft | conflict | uncompiled | derived | gap
    message: str
    metric: str | None = None
    sql: str | None = None
    concepts: list[str] = field(default_factory=list)
    filters: dict[str, str] = field(default_factory=dict)
    dimensions: list[str] = field(default_factory=list)
    ambiguities: list[str] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)


def answer(ont: Ontology, question: str, log_gap: bool = True) -> Answer:
    r = resolve_term(ont, question)
    period = _PERIOD.search(_comparisons(question).replace(" ly ", " last year "))
    base = Answer(question, "gap", "", concepts=r.concepts, filters=r.filters, dimensions=r.dimensions,
                  ambiguities=list(r.ambiguities))
    if not r.metrics and (derived := _count_of(ont, question, r)):
        base.status, base.sql, base.message, base.sources = derived
        if log_gap:
            report_gap(ont, question, r.concepts, "answered by a derived count; no governed metric")
        return base
    if not r.metrics:
        found = f"found concept {', '.join(r.concepts)}, but no metric" if r.concepts else "no matching concept"
        owner = ont.owner or "the domain owner"
        base.message = (f"No governed definition matches this question ({found}). Keystone does not guess. "
                        f"Logged as a knowledge gap for {owner}.")
        if log_gap:
            report_gap(ont, question, r.concepts, found)
        return base
    mid = r.metrics[0][0]
    m = ont.metrics[mid]
    base.metric = mid
    base.sources = [str(e) for e in m.evidence[:3]]
    if m.language != "sql" and m.status != Status.conflict:
        base.status = "uncompiled"
        base.message = (f"'{mid}' is defined in {m.language} and not compiled to SQL yet; "
                        f"Keystone will not approximate it.")
        return base
    if m.status == Status.conflict:
        base.status = "conflict"
        base.message = (f"'{mid}' has {len(m.alternatives)} conflicting definitions; "
                        f"{m.owner or ont.owner or 'the domain owner'} must pick one before agents use it.")
        return base
    sql, amb = compile_query(ont, mid, r.dimensions, r.filters)
    if period:
        amb.append(f"time filter '{period.group(0)}' is not applied yet: the figure covers all periods")
    metric_words = " ".join([mid, *(m.label or {}).values(), m.expr or ""]).lower()
    for intent in dict.fromkeys(x.lower() for x in _INTENT.findall(question)):
        if intent not in metric_words:
            amb.append(f"the question asks for '{intent}', which {mid} does not compute: it returns the plain total")
    base.sql, base.ambiguities = sql, base.ambiguities + amb
    base.status = "certified" if m.status == Status.certified else "draft"
    base.message = ("Certified metric." if base.status == "certified"
                    else "Uncertified draft: verify before use.")
    if amb:
        base.message += " Ambiguous: " + "; ".join(amb) + "."
    return base


_COUNT = re.compile(r"\b(how many|number of|count of|count|combien|nombre d[e'u]?s?)\b", re.I)


def _count_of(ont: Ontology, question: str, r: Resolution) -> tuple[str, str, str, list[str]] | None:
    """'How many agencies': no metric, but the concept's identity is defined, so the count is too.

    Only when the question is a plain count of one concept: any other content word ("active",
    "churned") is a meaning the ontology does not define, and the question stays a gap.
    """
    if not _COUNT.search(fold(question)) or len(r.concepts) != 1 or r.unknown or r.ambiguities:
        return None
    name = r.concepts[0]
    c = ont.concepts[name]
    table = c.primary_table
    key = c.identity_key or next((g for b in c.bindings if b.grain and len(b.grain) == 1 for g in b.grain), None)  # type: ignore[union-attr]
    if not table or not key:
        return None
    column = (c.properties[key].column if key in c.properties else None) or key
    binding = c.bindings[0]
    where = [binding.filter] if binding.filter else []  # type: ignore[union-attr]
    group: list[str] = []
    for prop, value in r.filters.items():
        if prop not in c.properties:
            return None  # a filter on another concept needs a join: that is a metric's job
        val = str(value).replace("'", "''")
        where.append(f"{c.properties[prop].column or prop} = '{val}'")
    for d in r.dimensions:
        concept, _, prop = d.rpartition(".")
        if (concept and concept != name) or prop not in c.properties:
            return None
        group.append(c.properties[prop].column or prop)
    alias = f"{slug(name)}_count"
    sql = f"SELECT {''.join(g + ', ' for g in group)}COUNT(DISTINCT {column}) AS {alias}\nFROM {table}"
    if where:
        sql += "\nWHERE " + " AND ".join(where)
    if group:
        sql += "\nGROUP BY " + ", ".join(group)
    status = c.status.value if c.status == Status.certified else "draft"
    message = (f"Derived count, not a governed metric: distinct {name}.{key} in {table}"
               f" ({'certified' if status == 'certified' else 'draft'} concept). If '{name}' should mean something "
               f"narrower (active, reporting this year…), {c.owner or ont.owner or 'the domain owner'} should "
               f"certify a metric for it.")
    return "derived", sql, message, [str(e) for e in c.evidence[:3]]


def report_gap(ont: Ontology, question: str, concepts: list[str], reason: str) -> KnowledgeGap:
    for g in ont.gaps:
        if g.question.lower() == question.lower():
            g.count += 1
            return g
    gap = KnowledgeGap(question=question, found_concepts=concepts, reason=reason, assignee=ont.owner)
    ont.gaps.append(gap)
    return gap


@dataclass
class GoldenResult:
    ask: str
    outcome: str  # pass | draft | conflict | gap | wrong
    expected: str | None
    got: str | None
    detail: str = ""


def run_golden(ont: Ontology) -> list[GoldenResult]:
    """Pass = the expected metric is chosen, certified, and expected filters are found."""
    out = []
    for q in ont.golden_questions:
        a = answer(ont, q.ask, log_gap=False)
        missing = {k: v for k, v in q.expect_filters.items() if str(a.filters.get(k, "")).lower() != str(v).lower()}
        found = {d.split(".")[-1] for d in a.dimensions} | set(a.dimensions)
        dims_missing = [d for d in q.expect_dimensions
                        if d not in found and not any(d in amb for amb in a.ambiguities)]
        if q.expect_gap:
            outcome = "pass" if a.status == "gap" else "wrong"
            detail = "expected a knowledge gap" if outcome == "wrong" else "correctly refused"
        elif q.expect_metric is None and a.metric is None:
            outcome, detail = "gap", a.message        # any governed metric would do: none matched
        elif q.expect_metric is not None and a.metric != q.expect_metric:
            outcome, detail = ("gap" if a.metric is None else "wrong"), a.message
        elif missing or dims_missing:
            outcome, detail = "wrong", f"missing filters {missing or ''} dimensions {dims_missing or ''}".strip()
        elif a.status == "certified":
            outcome, detail = "pass", ""
        else:
            outcome, detail = a.status, a.message
        out.append(GoldenResult(q.ask, outcome, q.expect_metric, a.metric, detail))
    return out
