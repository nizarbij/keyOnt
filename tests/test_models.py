import pytest
from pydantic import ValidationError

from keystone import loader
from keystone.models import Binding, Ontology, Status

from .conftest import REFERENCE


def test_reference_example_loads_and_round_trips():
    o = loader.load(REFERENCE)
    assert set(o.concepts) == {"Customer", "Account", "Product", "Branch", "Loan"}
    assert o.metrics["active_customers"].status == Status.conflict
    assert o.concepts["Customer"].properties["birth_date"].classification == "PII"
    text = loader.dumps(o)
    assert loader.dumps(loader.loads(text)) == text


def test_binding_shorthand():
    o = loader.load(REFERENCE)
    b = o.concepts["Account"].bindings[0]
    assert isinstance(b, Binding) and b.table == "lending.gold.dim_account"
    assert "lending.gold.dim_account" in loader.dumps(o)


def _base():
    return {"domain": "d", "concepts": {"A": {"identity_key": "id", "properties": {"id": {"type": "string"}}}}}


def test_unknown_references_rejected():
    data = _base() | {"relationships": [{"from": "A", "verb": "has", "to": "Nope"}],
                      "metrics": {"m": {"base": "Ghost", "expr": "COUNT(*)"}}}
    with pytest.raises(ValidationError) as err:
        Ontology.model_validate(data)
    assert "unknown concept Nope" in str(err.value) and "unknown base concept Ghost" in str(err.value)


def test_identity_key_must_be_a_property():
    data = _base()
    data["concepts"]["A"]["identity_key"] = "missing"
    with pytest.raises(ValidationError, match="identity_key missing"):
        Ontology.model_validate(data)


def test_metric_without_expr_rejected():
    with pytest.raises(ValidationError, match="needs 'expr'"):
        Ontology.model_validate(_base() | {"metrics": {"m": {"base": "A"}}})


def test_conflict_needs_two_alternatives():
    bad = {"m": {"base": "A", "status": "conflict", "alternatives": [{"expr": "1"}]}}
    with pytest.raises(ValidationError, match="at least two alternatives"):
        Ontology.model_validate(_base() | {"metrics": bad})


def test_enum_needs_values():
    data = _base()
    data["concepts"]["A"]["properties"]["kind"] = {"type": "enum"}
    with pytest.raises(ValidationError, match="enum property"):
        Ontology.model_validate(data)


def test_unknown_field_rejected():
    with pytest.raises(ValidationError):
        Ontology.model_validate(_base() | {"concpets": {}})


def test_lint_flags_missing_golden_metric():
    data = _base() | {"golden_questions": [{"ask": "How many?", "expect_metric": "nope"}]}
    assert any("does not exist" in w for w in Ontology.model_validate(data).lint())


def test_yaml_12_booleans_keep_on_as_a_key():
    o = loader.loads("domain: d\nconcepts: {Card: {}}\nactions:\n  freeze: {on: Card, sensitive: yes}\n")
    assert o.actions["freeze"].on == "Card"
    text = loader.dumps(o)
    assert loader.loads(text).actions["freeze"].on == "Card"
