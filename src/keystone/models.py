"""Pydantic models of the Keystone ontology: the source of truth in code.

The eight layers map to fields of `Ontology`:
1 concepts/properties, 2 identity + bindings, 3 metrics, 4 constraints + rules,
5 events + actions, 6 notes (knowledge), 7 governance (status, owner, version, evidence),
8 golden questions + knowledge gaps (serving and observability), and the FAQ people write about the data.
"""
from __future__ import annotations

from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_serializer, model_validator

Label = dict[str, str]
Cardinality = Literal["1..1", "1..n", "n..1", "n..n"]


class Status(str, Enum):
    draft = "draft"
    certified = "certified"
    rejected = "rejected"
    conflict = "conflict"
    deprecated = "deprecated"


class PropertyType(str, Enum):
    string = "string"
    int = "int"
    decimal = "decimal"
    float = "float"
    boolean = "boolean"
    date = "date"
    timestamp = "timestamp"
    enum = "enum"


class Evidence(BaseModel):
    """Where an inferred item came from: a file and line, or a catalog object."""
    model_config = ConfigDict(extra="forbid")
    source: str
    line: int | None = None
    detail: str | None = None

    def __str__(self) -> str:
        loc = f"{self.source}:{self.line}" if self.line else self.source
        return f"{loc} ({self.detail})" if self.detail else loc


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class _Governed(_Strict):
    status: Status = Status.draft
    confidence: float | None = Field(None, ge=0, le=1)
    evidence: list[Evidence] = []


# --- Layer 1-2: concepts, properties, identity, bindings -------------------------------

class Property(_Strict):
    type: PropertyType = PropertyType.string
    label: Label | None = None
    description: str | None = None
    values: list[str] | None = None
    unit: str | None = None
    classification: str | None = None
    column: str | None = Field(None, description="Physical column, when it differs from the property name")
    binding: str | None = Field(None, description="Table holding the column, when not the primary binding")
    vocabulary: str | None = None
    evidence: list[Evidence] = []

    @model_validator(mode="after")
    def _enum_has_values(self) -> Property:
        if self.type == PropertyType.enum and not self.values and not self.vocabulary:
            raise ValueError("enum property needs 'values' or a 'vocabulary'")
        return self


class Binding(_Strict):
    """Where a concept lives physically (R2RML-style). A plain string is shorthand for `table`."""
    table: str
    platform: str | None = None
    layer: str | None = None
    grain: list[str] | None = None
    filter: str | None = None

    @model_serializer(mode="wrap")
    def _short(self, handler):
        data = handler(self)
        return self.table if set(k for k, v in data.items() if v is not None) == {"table"} else data


class Concept(_Governed):
    label: Label | None = None
    definition: str | None = None
    definitions: Label = Field({}, description="Definition per language, e.g. {en: ..., fr: ...}; "
                                                "`definition` is the default (English when known)")
    parent: str | None = None
    identity_key: str | None = None
    identity_match: list[str] = Field([], description="Attributes used to match records across systems")
    bindings: list[Binding | str] = []
    properties: dict[str, Property] = {}
    synonyms: list[str] = []
    owner: str | None = None
    subdomain: str | None = Field(None, description="Area within the domain, e.g. payments; scopes review")

    @field_validator("bindings", mode="after")
    @classmethod
    def _bindings(cls, v: list[Binding | str]) -> list[Binding]:
        return [Binding(table=b) if isinstance(b, str) else b for b in v]

    @property
    def primary_table(self) -> str | None:
        return self.bindings[0].table if self.bindings else None  # type: ignore[union-attr]


class Join(_Strict):
    from_: str = Field(alias="from")
    to: str


class Relationship(_Governed):
    from_: str = Field(alias="from")
    verb: str
    to: str
    cardinality: Cardinality = "n..1"
    join: Join | None = None
    via: str | None = Field(None, description="Associative (bridge) table of a many-to-many relationship")

    @property
    def id(self) -> str:
        return f"{self.from_} {self.verb} {self.to}"


# --- Layer 3: metrics -------------------------------------------------------------------

MetricLanguage = Literal["sql", "dax", "metricflow", "metricview"]


class MetricAlternative(_Strict):
    expr: str
    language: MetricLanguage = "sql"
    description: str | None = None
    source: str | None = None
    evidence: list[Evidence] = []


class Metric(_Governed):
    label: Label | None = None
    description: str | None = None
    base: str
    expr: str | None = None
    language: MetricLanguage = "sql"
    grain: list[str] = []
    filters: list[str] = []
    format: str | None = None
    unit: str | None = None
    owner: str | None = None
    version: str | None = None
    synonyms: list[str] = []
    alternatives: list[MetricAlternative] = []

    @model_validator(mode="after")
    def _expr_or_conflict(self) -> Metric:
        if self.status == Status.conflict:
            if len(self.alternatives) < 2:
                raise ValueError("a metric in conflict needs at least two alternatives")
        elif not self.expr and self.status != Status.rejected:
            raise ValueError("metric needs 'expr' (or status 'conflict' with alternatives)")
        return self


# --- Layer 4: rules and constraints -------------------------------------------------------

class Constraint(_Governed):
    concept: str
    kind: Literal["unique", "not_null", "accepted_values", "relationship", "range", "expression",
                  "unique_combination"]
    target: str | None = None
    rule: str
    values: list[Any] | None = None
    min: float | str | None = Field(None, description="Lower bound; a number or a literal such as DATE'2021-04-16'")
    max: float | str | None = None
    severity: Literal["error", "warn"] = "error"
    binding: str | None = None

    @property
    def id(self) -> str:
        return f"{self.concept}.{self.kind}" + (f".{self.target}" if self.target else "")


class Rule(_Governed):
    """A derived fact or classification, e.g. 'active customer'."""
    applies_to: str
    definition: str
    expr: str | None = None


# --- Layer 5: events and actions (Phase 3) -------------------------------------------------

class Action(_Governed):
    on: str
    inputs: list[str] = []
    precondition: str | None = None
    approval: str | None = None
    sensitive: bool = False


# --- Layer 6: knowledge ---------------------------------------------------------------------

class ContextNote(_Strict):
    about: str
    text: str
    source: str | None = None
    author: str | None = None


# --- Layer 8: serving and observability -----------------------------------------------------

class FaqEntry(_Governed):
    """A question people ask about the data, answered by someone who knows; in one language or both."""
    question: Label
    answer: Label
    about: list[str] = Field([], description="Items it concerns, e.g. concept:Loan, metric:delinquency_30_plus")
    author: str | None = None

    @model_validator(mode="after")
    def _not_empty(self) -> FaqEntry:
        if not any(v.strip() for v in self.question.values()) or not any(v.strip() for v in self.answer.values()):
            raise ValueError("a FAQ entry needs a question and an answer, in at least one language")
        return self

    @property
    def id(self) -> str:
        return self.question.get("en") or next(iter(self.question.values()))


class GoldenQuestion(_Strict):
    ask: str
    expect_metric: str | None = Field(None, description="The metric that must answer; unset: any certified metric")
    expect_gap: bool = Field(False, description="True: no governed definition exists, the question must be refused")
    expect_concepts: list[str] = []
    expect_filters: dict[str, Any] = {}
    expect_dimensions: list[str] = []


class KnowledgeGap(_Strict):
    question: str
    found_concepts: list[str] = []
    reason: str
    count: int = 1
    assignee: str | None = None
    status: Literal["open", "closed"] = "open"


# --- The ontology ----------------------------------------------------------------------------

class Ontology(_Strict):
    domain: str
    version: str = "0.1.0"
    owner: str | None = None
    description: str | None = None
    stewards: list[str] = []
    concepts: dict[str, Concept] = {}
    relationships: list[Relationship] = []
    metrics: dict[str, Metric] = {}
    constraints: list[Constraint] = []
    rules: dict[str, Rule] = {}
    events: dict[str, list[str]] = {}
    actions: dict[str, Action] = {}
    notes: list[ContextNote] = []
    golden_questions: list[GoldenQuestion] = []
    gaps: list[KnowledgeGap] = []
    faq: list[FaqEntry] = []

    @model_validator(mode="after")
    def _references(self) -> Ontology:
        errors = self.reference_errors()
        if errors:
            raise ValueError("invalid references:\n  " + "\n  ".join(errors))
        return self

    def reference_errors(self) -> list[str]:
        c = self.concepts
        errs: list[str] = []
        for name, concept in c.items():
            if concept.parent and concept.parent not in c:
                errs.append(f"concept {name}: unknown parent {concept.parent}")
            if concept.identity_key and concept.properties and concept.identity_key not in concept.properties:
                errs.append(f"concept {name}: identity_key {concept.identity_key} is not a property")
        for r in self.relationships:
            for end in (r.from_, r.to):
                if end not in c:
                    errs.append(f"relationship '{r.id}': unknown concept {end}")
        for mid, m in self.metrics.items():
            if m.base not in c:
                errs.append(f"metric {mid}: unknown base concept {m.base}")
        for k in self.constraints:
            if k.concept not in c:
                errs.append(f"constraint '{k.rule}': unknown concept {k.concept}")
            elif k.target and c[k.concept].properties and k.target not in c[k.concept].properties:
                errs.append(f"constraint '{k.rule}': {k.concept} has no property {k.target}")
        for rid, rule in self.rules.items():
            if rule.applies_to not in c:
                errs.append(f"rule {rid}: unknown concept {rule.applies_to}")
        for concept in self.events:
            if concept not in c:
                errs.append(f"events: unknown concept {concept}")
        for aid, a in self.actions.items():
            if a.on not in c:
                errs.append(f"action {aid}: unknown concept {a.on}")
        return errs

    def lint(self) -> list[str]:
        """Warnings that do not block loading: gaps a reviewer should look at."""
        out: list[str] = []
        for name, concept in self.concepts.items():
            if not concept.definition:
                out.append(f"concept {name}: no definition")
            if not concept.bindings:
                out.append(f"concept {name}: no binding to a physical table")
            if not concept.identity_key and not any(b.grain for b in concept.bindings):  # type: ignore[union-attr]
                out.append(f"concept {name}: no identity key or grain (a fact or event table?)")
        for mid, m in self.metrics.items():
            if m.status == Status.conflict:
                out.append(f"metric {mid}: {len(m.alternatives)} conflicting definitions to resolve")
            if m.language != "sql" and m.status != Status.conflict:
                out.append(f"metric {mid}: still in {m.language}, not compiled to SQL")
        for q in self.golden_questions:
            if q.expect_metric and q.expect_metric not in self.metrics:
                out.append(f"golden question '{q.ask}': expected metric {q.expect_metric} does not exist")
        for f in self.faq:
            for ref in f.about:
                kind, _, name = ref.partition(":")
                if name not in (self.metrics if kind == "metric" else self.concepts):
                    out.append(f"FAQ '{f.id}': about {ref}, which does not exist")
        for g in self.gaps:
            if g.status == "open":
                out.append(f"knowledge gap: '{g.question}' ({g.reason})")
        return out

    def concept_for_table(self, table: str) -> str | None:
        table = table.lower()
        for name, concept in self.concepts.items():
            for b in concept.bindings:
                if b.table.lower() == table or b.table.lower().split(".")[-1] == table:  # type: ignore[union-attr]
                    return name
        return None
