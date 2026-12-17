"""Knowledge snippets: passages of business documents that name a concept or a metric become its notes.

A passage whose heading names the item ranks first; each item keeps a handful, with file and line,
so a reviewer can check them and an agent can cite them next to the governed definition.
"""
from __future__ import annotations

import re

from ..catalog import AssetKind, Catalog
from ..models import ContextNote, Ontology
from ..naming import fold, slug

PER_ITEM = 5


def _pattern(terms: set[str]) -> re.Pattern[str] | None:
    words = sorted({fold(t).lower().strip() for t in terms if t and len(t.strip()) >= 4}, key=len, reverse=True)
    if not words:
        return None
    # "agency" also finds "agencies"; "loan" finds "loans".
    alts = [re.escape(w[:-1]) + r"(?:y|ies)" if w.endswith("y") else re.escape(w) + r"(?:e?s)?" for w in words]
    return re.compile(r"(?<!\w)(?:" + "|".join(alts) + r")(?!\w)")  # not \b: a term may end in "+"


def attach(catalog: Catalog, ont: Ontology, per_item: int = PER_ITEM) -> int:
    docs = catalog.of_kind(AssetKind.document)
    if not docs:
        return 0
    targets: list[tuple[str, re.Pattern[str]]] = []
    for name, c in ont.concepts.items():
        if rx := _pattern({slug(name).replace("_", " "), *c.synonyms, *(c.label or {}).values()}):
            targets.append((f"concept:{name}", rx))
    for mid, m in ont.metrics.items():
        if rx := _pattern({mid.replace("_", " "), *m.synonyms, *(m.label or {}).values()}):
            targets.append((f"metric:{mid}", rx))
    found: dict[str, list[tuple[int, str, str]]] = {}
    for d in docs:
        heading, text = fold(d.name).lower(), fold(d.description or "").lower()
        for about, rx in targets:
            if rx.search(heading):
                found.setdefault(about, []).append((0, d.id, d.description or ""))
            elif rx.search(text):
                found.setdefault(about, []).append((1, d.id, d.description or ""))
    known = {(n.about, n.text) for n in ont.notes}
    added = 0
    for about, hits in found.items():
        for _, doc_id, text in sorted(hits)[:per_item]:
            if (about, text) in known:
                continue
            ref = catalog.assets[doc_id].properties
            ont.notes.append(ContextNote(about=about, text=text, source=f"{ref['file']}:{ref['line']}"))
            added += 1
    return added
