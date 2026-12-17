import pytest

from keystone import loader, review, serving
from keystone.models import Status

from .conftest import REFERENCE


def test_queue_puts_conflicts_first(draft):
    q = review.queue(draft)
    assert q[0].id == "active_customers" and "2 definitions disagree" in q[0].reasons
    branch = next(i for i in q if i.id == "Branch")
    assert "no definition" in branch.reasons


def test_certify_blockers(draft):
    with pytest.raises(ValueError, match="resolve the conflict"):
        review.set_status(draft, "metric:active_customers", Status.certified)
    with pytest.raises(ValueError, match="add a definition"):
        review.set_status(draft, "Branch", Status.certified)
    review.set_status(draft, "Customer", Status.certified)
    assert draft.concepts["Customer"].status == Status.certified


def test_resolve_conflict_documents_the_loser(draft):
    review.resolve_conflict(draft, "active_customers", 0, by="owner", description="Txn in 90 days.")
    m = draft.metrics["active_customers"]
    assert m.status == Status.certified and "90" in m.expr and m.alternatives == []
    note = next(n for n in draft.notes if n.about == "metric:active_customers")
    assert "last_login_date" in note.text
    loader.loads(loader.dumps(draft))


def test_bulk_certify_respects_threshold_and_blockers(draft):
    done = review.certify_above(draft, 0.8)
    assert "concept:Customer" in done and "concept:Branch" not in done          # Branch: no definition
    assert "metric:active_customers" not in done                                # a conflict is never bulk-certified
    assert "metric:delinquency_30_plus" in done          # documented in the French glossary: 0.85
    assert not review.certify_above(draft, 0.99)         # nothing reaches 0.99 a second time


def test_answers_follow_status(draft):
    a = serving.answer(draft, "What is the 30+ day delinquency rate on mortgages by region this quarter?")
    assert a.status == "draft" and a.metric == "delinquency_30_plus"
    assert a.filters == {"product_type": "mortgage"}
    assert any("Branch.region or Customer.region" in x for x in a.ambiguities)
    assert "WHERE product_type = 'mortgage'" in a.sql
    assert serving.answer(draft, "How many active customers do we have?").status == "conflict"


def test_gap_is_logged_not_guessed(draft):
    a = serving.answer(draft, "What is the customer churn rate by segment?")
    assert a.status == "gap" and a.metric is None and "Customer" in a.concepts
    serving.answer(draft, "What is the customer churn rate by segment?")
    assert len(draft.gaps) == 1 and draft.gaps[0].count == 2
    assert draft.gaps[0].assignee == "Head of credit risk analytics"


def test_french_question(draft):
    a = serving.answer(draft, "Combien de clients avons-nous par segment ?")
    assert a.metric == "customers" and a.dimensions == ["segment"]
    assert "GROUP BY segment" in a.sql


def test_golden_questions_before_and_after_review(draft):
    before = {r.ask: r.outcome for r in serving.run_golden(draft)}
    assert list(before.values()) == ["draft", "conflict", "draft", "pass"]
    review.resolve_conflict(draft, "active_customers", 0)
    review.certify_above(draft, 0.75)
    assert all(r.outcome == "pass" for r in serving.run_golden(draft))


def test_describe_traverse_get_metric(draft):
    d = serving.describe(draft, "Customer")
    assert d["identity_key"] == "client_golden_id" and "customers" in d["metrics"]
    hops = serving.traverse(draft, "Loan")
    assert [h["concept"] for h in hops] == ["Account", "Branch", "Customer", "Product"]
    with pytest.raises(PermissionError):
        serving.get_metric(draft, "customers", certified_only=True)
    assert "segment" in serving.get_metric(draft, "customers")["dimensions"]


def test_pii_is_never_a_dimension(draft):
    dims = serving.get_metric(draft, "customers")["dimensions"]
    assert "birth_date" not in dims and "email" not in dims and "client_golden_id" not in dims


def test_reference_example_answers():
    o = loader.load(REFERENCE)
    a = serving.answer(o, "What was the 30+ day delinquency rate on mortgages by region this quarter?")
    assert a.metric == "delinquency_rate_30" and a.status == "certified"


def test_qualified_dimension_resolves_ambiguity(draft):
    a = serving.answer(draft, "What is the 30+ day delinquency rate on mortgages by branch region?")
    assert a.dimensions == ["Branch.region"] and a.ambiguities == []
    assert "GROUP BY branch_region" in a.sql
    b = serving.answer(draft, "What is the 30+ day delinquency rate by customer segment?")
    assert "GROUP BY segment" in b.sql


def test_count_of_a_concept_is_derived_not_refused():
    ont = loader.load(REFERENCE)
    a = serving.answer(ont, "How many branches by region?", log_gap=False)
    assert a.status == "derived" and a.metric is None and "not a governed metric" in a.message
    assert "COUNT(DISTINCT branch_id)" in a.sql and "GROUP BY region" in a.sql
    assert serving.answer(ont, "combien de succursales", log_gap=False).status == "derived"
    # a word the ontology does not define changes the meaning: still a gap, never a guess
    assert serving.answer(ont, "how many profitable branches", log_gap=False).status == "gap"
    assert serving.answer(ont, "branches", log_gap=False).status == "gap"  # not a count question


def test_exact_concept_wins_over_partial_names():
    ont = loader.load(REFERENCE)
    ont.concepts["BranchOpeningHours"] = ont.concepts["Branch"].model_copy(update={"label": None, "synonyms": []})
    assert serving.resolve_term(ont, "how many branches").concepts == ["Branch"]
