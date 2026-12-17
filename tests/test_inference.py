from keystone import loader
from keystone.models import Status


def test_expected_discovery_result(draft):
    """examples/README.md: 5 concepts (Customer merges 3 tables), 4 relationships, 3 metrics, 1 conflict."""
    assert set(draft.concepts) == {"Customer", "Account", "Product", "Branch", "Loan"}
    assert len(draft.relationships) == 4
    assert set(draft.metrics) == {"active_customers", "customers", "delinquency_30_plus"}
    assert [m for m, x in draft.metrics.items() if x.status == Status.conflict] == ["active_customers"]


def test_customer_merges_three_tables_with_identity(draft):
    c = draft.concepts["Customer"]
    assert [b.table for b in c.bindings] == [
        "lending.gold.dim_client", "lending.silver.core_client_master", "lending.silver.crm_customer"]
    assert c.identity_key == "client_golden_id"
    assert set(c.identity_match) == {"sin_hash", "email"}
    assert c.label == {"en": "Customer", "fr": "Client"}
    assert "client" in c.synonyms
    assert c.properties["email"].binding == "lending.silver.crm_customer"
    assert any("queries join bindings" in (e.detail or "") for e in c.evidence)


def test_pii_and_types(draft):
    props = draft.concepts["Customer"].properties
    assert props["birth_date"].classification == "PII" and props["birth_date"].type.value == "date"
    assert props["email"].classification == "PII" and props["sin_hash"].classification == "PII"
    assert props["segment"].type.value == "enum" and props["segment"].values == ["retail", "private", "business"]
    assert draft.concepts["Account"].properties["balance"].unit == "CAD"


def test_snapshot_table_grain(draft):
    loan = draft.concepts["Loan"]
    assert loan.identity_key == "loan_id"
    assert loan.bindings[0].grain == ["loan_id", "snapshot_month"]


def test_relationships_merge_evidence(draft):
    rels = {(r.from_, r.to): r for r in draft.relationships}
    owner = rels[("Account", "Customer")]
    assert owner.verb == "has primary owner" and owner.cardinality == "n..1"
    assert owner.join.from_ == "primary_owner_id" and owner.join.to == "client_golden_id"
    details = " | ".join(e.detail or "" for e in owner.evidence)
    assert "dbt relationships test" in details and "Power BI relationship" in details and "412 queries" in details
    assert owner.confidence > rels[("Account", "Branch")].confidence - 0.11
    assert rels[("Account", "Product")].verb == "has product"


def test_metrics_translated_and_conflict_kept(draft, inference):
    d = draft.metrics["delinquency_30_plus"]
    assert d.base == "Loan" and d.language == "sql" and "NULLIF" in d.expr
    conflict = draft.metrics["active_customers"]
    assert conflict.expr is None and len(conflict.alternatives) == 2
    assert {"Active Clients", "Active Customers"} == set(conflict.synonyms)
    assert conflict.label == {"en": "Active customer", "fr": "Client actif"}
    assert any("last_login_date" in a.description for a in conflict.alternatives)
    assert any(f.startswith("binding health") for f in inference.findings)


def test_constraints_from_tests_and_keys(draft):
    ids = {k.id for k in draft.constraints}
    assert {"Customer.unique.client_golden_id", "Account.not_null.primary_owner_id",
            "Product.accepted_values.product_type", "Loan.relationship.account_id"} <= ids
    unique = next(k for k in draft.constraints if k.id == "Customer.unique.client_golden_id")
    assert any("primary key" in (e.detail or "") for e in unique.evidence)


def test_every_item_has_evidence_and_confidence(draft):
    items = [*draft.concepts.values(), *draft.relationships, *draft.metrics.values(), *draft.constraints]
    assert all(i.evidence and i.confidence is not None for i in items)


def test_draft_round_trips(draft):
    text = loader.dumps(draft)
    assert loader.dumps(loader.loads(text)) == text
    assert "status: draft" in text
