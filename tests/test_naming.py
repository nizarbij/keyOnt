import pytest

from keystone.naming import concept_name, infer_layer, metric_id, singular, slug


@pytest.mark.parametrize("table,expected", [
    ("dim_client", "Customer"),
    ("crm_customer", "Customer"),
    ("core_client_master", "Customer"),
    ("fct_loan_monthly", "Loan"),
    ("lending.gold.dim_branch", "Branch"),
    ("fct_loan_application", "LoanApplication"),
    ("stg_transactions", "Transaction"),
    ("dim_addresses", "Address"),
])
def test_concept_name(table, expected):
    assert concept_name(table) == expected


def test_custom_synonyms():
    assert concept_name("dim_member", {"member": "customer"}) == "Customer"


@pytest.mark.parametrize("name,expected", [
    ("Active Clients", "active_customers"),
    ("Active Customers", "active_customers"),
    ("Clients", "customers"),
    ("Delinquency 30+", "delinquency_30_plus"),
])
def test_metric_id(name, expected):
    assert metric_id(name) == expected


def test_singular_and_slug():
    assert [singular(w) for w in ("branches", "categories", "status", "class", "loans")] == \
        ["branch", "category", "status", "class", "loan"]
    assert slug("NetInterestMargin %") == "net_interest_margin_pct"


def test_infer_layer():
    assert infer_layer(("models", "marts")) == "gold"
    assert infer_layer((), "silver") == "silver"
    assert infer_layer((), None, "stg_orders") == "silver"
    assert infer_layer((), "bronze") == "bronze"
    assert infer_layer((), "finance") is None
