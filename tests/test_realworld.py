"""Regressions from running Keystone on public dbt projects (dbt-labs/jaffle-shop, cal-itp/data-infra)."""
import pytest

from keystone import loader, review, serving
from keystone.cli import main
from keystone.compilers import databricks
from keystone.discovery import discover
from keystone.inference import infer
from keystone.naming import singular

from .conftest import FIXTURES

REAL = FIXTURES / "realworld"


@pytest.fixture(scope="module")
def shop():
    d = discover(REAL / "semantic_new")
    return d, infer(d)


@pytest.fixture(scope="module")
def transit():
    d = discover(REAL / "warehouse")
    return d, infer(d)


# --- dbt Semantic Layer, current spec (jaffle-shop) ---------------------------------------

def test_semantic_metrics_compile_to_sql(shop):
    _, r = shop
    m = r.ontology.metrics
    assert m["order_total"].expr == "SUM(order_total)" and m["order_total"].base == "Order"
    assert m["large_orders"].expr == "SUM(CASE WHEN order_total >= 20 THEN 1 END)"   # renamed dimension
    assert m["new_customer_orders"].expr == "SUM(CASE WHEN customer_order_number = 1 THEN 1 END)"
    assert m["food_revenue_pct"].expr.endswith("/ NULLIF(SUM(product_price), 0)")
    assert m["revenue_doubled"].expr == "(SUM(product_price)) * 2"
    assert m["median_revenue"].expr == "MEDIAN(product_price)"
    assert m["food_revenue_pct"].label == {"en": "Food Revenue %"}


def test_untranslatable_metrics_are_kept_not_faked(shop):
    _, r = shop
    m = r.ontology.metrics
    assert m["revenue_growth_mom"].language == "metricflow"        # time offset
    assert m["cumulative_revenue"].language == "metricflow" and m["cumulative_revenue"].base == "OrderItem"
    files = databricks.compile(r.ontology)
    assert not any("revenue_growth_mom" in v for k, v in files.items() if k.startswith("metric_views/"))
    assert "revenue_growth_mom** (`revenue_growth_mom`, draft): defined in metricflow" in files["pages/OrderItem.md"]


def test_entities_give_identity_and_relationships(shop):
    _, r = shop
    o = r.ontology
    assert o.concepts["Order"].identity_key == "order_id"
    assert [(x.from_, x.to) for x in o.relationships] == [("Order", "Location"), ("OrderItem", "Order")]
    assert "MetricflowTimeSpine" not in o.concepts


def test_answers_on_semantic_metrics(shop):
    _, r = shop
    o = r.ontology
    a = serving.answer(o, "What is the food revenue % by location?", log_gap=False)
    assert a.metric == "food_revenue_pct" and "GROUP BY location_name" in a.sql
    b = serving.answer(o, "How many new customer orders do we have?", log_gap=False)
    assert b.metric == "new_customer_orders" and b.filters == {}
    c = serving.answer(o, "What is the revenue growth month over month?", log_gap=False)
    assert c.metric == "revenue_growth_mom" and c.status == "uncompiled" and c.sql is None
    assert serving.answer(o, "What is our customer churn?", log_gap=False).status == "gap"


def test_unreachable_dimension_is_reported_not_dropped(shop):
    _, r = shop
    sql, amb = serving.compile_query(r.ontology, "order_total", ["Location.location_name", "nonexistent"])
    assert "GROUP BY location_name" in sql
    assert amb == ["'nonexistent' is not reachable from Order; the result is not broken down by it"]


def test_domain_defaults_to_a_valid_identifier(shop):
    d, r = shop
    assert d.config.domain == "semantic_new"
    assert all("-" not in name for name in databricks.compile(r.ontology))


# --- dbt Semantic Layer, legacy spec ------------------------------------------------------

def test_legacy_semantic_models():
    o = infer(discover(REAL / "semantic_legacy")).ontology
    m = o.metrics
    assert m["total_amount"].expr == "SUM(amount)"
    assert m["card_payments"].expr == "SUM(CASE WHEN is_card THEN 1 ELSE 0 END)"
    assert m["avg_payment"].expr == "SUM(amount) / NULLIF(COUNT(payment_id), 0)"
    assert m["gift_amount"].expr == "SUM(CASE WHEN payment_method = 'gift' THEN amount END)"
    assert o.concepts["Payment"].identity_key == "payment_id"


# --- warehouse patterns (cal-itp) ---------------------------------------------------------

def test_bridge_tables_become_many_to_many(transit):
    _, r = transit
    o = r.ontology
    assert "BridgeContractsXService" not in o.concepts
    rel = next(x for x in o.relationships if x.cardinality == "n..n")
    assert (rel.from_, rel.to) == ("Contract", "Service")
    assert rel.via == "transit.mart_transit_database.bridge_contracts_x_services"


def test_identity_variants(transit):
    _, r = transit
    c = r.ontology.concepts
    assert c["Route"].identity_key == "key"                         # unique test alone
    assert c["Contract"].identity_key == "key"
    ridership = c["RidershipByMode"]
    assert ridership.identity_key is None and ridership.bindings[0].grain == ["mode", "period"]
    assert "Trip" in c and c["Trip"].identity_key == "trip_key"   # named after the concept


def test_keyless_tables_reported_not_modelled(transit):
    _, r = transit
    assert "DailyServiceSummary" not in r.ontology.concepts
    assert any("fct_daily_service_summary" in f for f in r.findings)


def test_relationship_to_staging_table_lands_on_the_mart(transit):
    _, r = transit
    rel = next(x for x in r.ontology.relationships if x.from_ == "Trip")
    assert rel.to == "Route" and rel.join.to == "route_id"


def test_date_bounds_and_malformed_yaml_do_not_stop_the_run(transit):
    d, r = transit
    rng = next(k for k in r.ontology.constraints if k.kind == "range")
    assert rng.min == "DATE'2021-04-16'"
    assert any("malformed models" in line for line in d.log)
    assert any("skipped model broken" in line for line in d.log)


def test_subdomains_and_scoped_review(transit, capsys, tmp_path):
    _, r = transit
    o = r.ontology
    assert o.concepts["Route"].subdomain == "gtfs" and o.concepts["Contract"].subdomain == "transit_database"
    assert {i.id for i in review.queue(o, "transit_database") if i.kind == "concept"} == {"Contract", "Service"}
    path = tmp_path / "t.yaml"
    loader.save(o, path)
    assert main(["review", str(path), "--subdomain", "gtfs"]) == 0
    assert "in gtfs" in capsys.readouterr().out


def test_invariant_plurals():
    assert singular("series") == "series" and singular("time_series".split("_")[-1]) == "series"


def test_jinja_source_database_resolved_from_vars(transit):
    d, _ = transit
    tables = {a.id for a in d.catalog.of_kind("table")}
    assert "table:transit-prod.external_airtable.routes" in tables      # var() resolved
    assert "table:transit.unresolved.things" in tables                  # unresolvable: project default
    assert not any("{{" in t for t in tables)


def test_doc_blocks_resolved(transit):
    d, r = transit
    routes = d.catalog.assets["table:transit-prod.external_airtable.routes"]
    assert routes.description == "Routes as maintained by the transit team in Airtable."
    assert r.ontology.concepts["Route"].properties["key"].description == "Surrogate key of a route."
