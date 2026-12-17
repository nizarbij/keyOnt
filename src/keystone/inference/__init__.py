"""From the metadata graph to a draft ontology. Every item carries evidence and a confidence."""
from __future__ import annotations

from dataclasses import dataclass, field

from ..catalog import AssetKind, Catalog
from ..discovery import Discovery
from ..discovery.config import ProjectConfig
from ..models import GoldenQuestion, Ontology
from ..naming import metric_id
from .concepts import build_concepts
from .constraints import build_constraints
from .metrics import build_metrics
from .relationships import build_relationships
from .snippets import attach as attach_snippets

__all__ = ["Inference", "infer"]


@dataclass
class Inference:
    ontology: Ontology
    table_concept: dict[str, str]
    findings: list[str] = field(default_factory=list)


def infer(source: Discovery | Catalog, config: ProjectConfig | None = None) -> Inference:
    if isinstance(source, Discovery):
        catalog, config = source.catalog, config or source.config
    else:
        catalog, config = source, config or ProjectConfig()
    findings: list[str] = []
    concepts, table_concept = build_concepts(catalog, config, findings)
    relationships = build_relationships(catalog, concepts, table_concept, config, findings)
    metrics, metric_findings = build_metrics(catalog, concepts, table_concept, config)
    findings += metric_findings
    constraints = build_constraints(catalog, concepts, table_concept, findings)
    golden = list(config.golden_questions)
    asked = {q.ask.lower() for q in golden}
    # Questions the customer already verified (Snowflake verified queries) become golden questions.
    for q in catalog.of_kind(AssetKind.question):
        if q.name.lower() in asked:
            continue
        used = [metric_id(m, config.synonyms) for m in q.properties.get("metrics", [])]
        expect = next((m for m in used if m in metrics), None)
        golden.append(GoldenQuestion(ask=q.name, expect_metric=expect))
        asked.add(q.name.lower())
    ontology = Ontology(domain=config.domain, owner=config.owner, description=config.description,
                        concepts=concepts, relationships=relationships, metrics=metrics,
                        constraints=constraints, golden_questions=golden)
    if n := attach_snippets(catalog, ontology):
        findings.append(f"{n} knowledge snippets from business documents attached to concepts and metrics")
    return Inference(ontology, table_concept, findings)
