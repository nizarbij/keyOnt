"""Regressions from public Power BI, Databricks, Snowflake and Synapse projects (docs/real-world-tests.md)."""
import pytest

from keystone import serving
from keystone.catalog import AssetKind, EdgeKind
from keystone.compilers import databricks
from keystone.discovery import discover
from keystone.discovery.powerbi import measure_purpose, read_models
from keystone.inference import infer

from .conftest import FIXTURES

P = FIXTURES / "platforms"


def run(name: str):
    d = discover(P / name)
    return d, infer(d)


# --- Power BI ---------------------------------------------------------------------------

def test_model_bim_is_read():
    models = read_models(P / "powerbi_bim")
    assert [m.name for m in models] == ["Sales"]
    m = models[0]
    assert {x.name for x in m.measures} == {"Total Sales", "Sales Title", "Bar Colour", "Sales LY"}
    assert m.roles[0].permissions == {"Product": '[Category] == "Bikes"'}


def test_snippets_skipped_and_hidden_model_found():
    models = read_models(P / "powerbi_tmdl")
    assert [m.name for m in models] == ["Contoso"]                       # not the loose snippet
    assert models[0].roles[0].permissions == {"Store": '[Country] == "Canada"'}


@pytest.mark.parametrize("expr,purpose", [
    ("SUM ( Sales[Amount] )", "metric"),
    ('"Sales for " & FORMAT(TODAY(), "yyyy")', "presentation"),
    ('IF([Total Sales] > 0, "#2E7D32", "#C62828")', "presentation"),
    ('"data:image/svg+xml;utf8,<svg></svg>"', "presentation"),
])
def test_measure_purpose(expr, purpose):
    assert measure_purpose(expr) == purpose


def test_powerbi_only_model_gets_concepts_and_policies():
    d, r = run("powerbi_bim")
    o = r.ontology
    assert set(o.concepts) == {"Product", "Sale"}
    assert o.concepts["Product"].identity_key == "productkey"            # isKey
    assert o.concepts["Sale"].identity_key is None                       # fact concept
    assert [(x.from_, x.verb, x.to) for x in o.relationships] == [("Sale", "has product", "Product")]
    assert set(o.metrics) == {"total_sales", "sales_ly"}                 # presentation measures left out
    assert o.metrics["sales_ly"].language == "dax"
    assert any("2 presentation measures" in f for f in r.findings)
    policy = d.catalog.assets["policy:Sales.Bikes only"]
    assert policy.properties["type"] == "row_level_security"
    assert any(e.dst == "table:powerbi.sales.product" for e in d.catalog.edges_from(policy.id, EdgeKind.secures))


def test_filters_reach_referenced_measures_end_to_end():
    _, r = run("powerbi_tmdl")
    assert r.ontology.metrics["web_sales"].expr == \
        "(SUM(CASE WHEN Channel = 'Web' THEN Quantity * `Net Price` END))"


def test_time_comparison_and_period_are_never_dropped():
    _, r = run("powerbi_bim")
    o = r.ontology
    ly = serving.answer(o, "What were total sales last year?", log_gap=False)
    assert ly.metric == "sales_ly" and ly.status == "uncompiled"
    q = serving.answer(o, "What are total sales this quarter?", log_gap=False)
    assert q.metric == "total_sales" and any("this quarter" in a for a in q.ambiguities)
    top = serving.answer(o, "What are the highest total sales by category?", log_gap=False)
    assert any("'highest'" in a for a in top.ambiguities)


# --- Synapse / T-SQL ----------------------------------------------------------------------

def test_tsql_ddl():
    d, _ = run("synapse")
    c = d.catalog
    trip = c.assets["table:taxi.dbo.trip"]
    assert trip.properties["distribution"] == "HASH" and trip.properties["distribution_column"] == "dateid"
    assert c.assets["column:taxi.dbo.trip.fareamount"].data_type == "money"          # bracketed type
    assert c.assets["table:taxi.dbo.geography"].description == "Cities served by the fleet."
    weather = c.assets["table:taxi.ext.weather"]
    assert weather.properties["location"] == "/weather/" and len(c.columns_of(weather.id)) == 2
    assert {e.dst for e in c.edges_from("table:taxi.dbo.dailyfares", EdgeKind.derives_from)} == \
        {"table:taxi.dbo.trip", "table:taxi.dbo.date"}                                 # CTAS lineage
    assert "MASKED" in c.assets["column:taxi.dbo.trip.passengeremail"].classification
    kinds = {p.properties["type"] for p in c.of_kind(AssetKind.policy)}
    assert kinds == {"dynamic_data_masking", "row_level_security"}


def test_star_schema_without_foreign_keys():
    _, r = run("synapse")
    o = r.ontology
    assert "Trip" in o.concepts and o.concepts["Trip"].identity_key is None
    rels = {(x.from_, x.verb, x.to): x for x in o.relationships}
    assert ("Trip", "has pickup geography", "Geography") in rels
    assert ("Trip", "has dropoff geography", "Geography") in rels
    assert ("Trip", "has date", "Date") in rels
    assert all(x.confidence < 0.5 and "name match" in x.evidence[0].detail for x in rels.values())


# --- Snowflake -----------------------------------------------------------------------------

def test_snowflake_semantic_model_and_ddl():
    d, r = run("snowflake")
    o, c = r.ontology, d.catalog
    assert o.metrics["revenue"].expr == "SUM(amount)" and {"sales", "turnover"} <= set(o.metrics["revenue"].synonyms)
    assert "margin_amount" not in o.metrics                             # a row-level fact, not a metric
    assert c.assets["column:shop.core.orders.margin_amount"].properties["derived"] is True
    assert o.metrics["order_count"].expr == "COUNT(order_id)"           # from the semantic view
    assert ("Order", "Customer") in {(x.from_, x.to) for x in o.relationships}
    assert c.assets["table:shop.core.customers"].description == "One row per customer"
    assert c.assets["column:shop.core.orders.amount"].description == "Order amount in CAD"
    assert "MASKED" in c.assets["column:shop.core.customers.email"].classification
    assert {p.properties["type"] for p in c.of_kind(AssetKind.policy)} == {"masking", "row_access"}


def test_verified_queries_become_golden_questions():
    _, r = run("snowflake")
    golden = {q.ask: q.expect_metric for q in r.ontology.golden_questions}
    assert golden == {"What is the revenue by region?": "revenue"}
    result = serving.run_golden(r.ontology)[0]
    assert result.got == "revenue"


# --- Databricks metric views -----------------------------------------------------------------

def test_metric_views_are_imported():
    d, r = run("databricks")
    m = r.ontology.metrics
    assert m["total_price"].expr == "SUM(o_totalprice)"
    assert m["avg_price"].expr == "(SUM(o_totalprice)) / (COUNT(o_orderkey))"           # AGG() inlined
    assert m["years"].expr == "COUNT(DISTINCT (DATE_TRUNC('year', o_orderdate)))"     # nested field inlined
    assert m["segment_count"].language == "metricview"                               # field through a join
    assert m["total_price7_day"].language == "metricview"                            # window measure
    assert m["customers"].expr == "COUNT(DISTINCT c_custkey)"                        # from CREATE VIEW ... WITH METRICS
    assert [(x.from_, x.to) for x in r.ontology.relationships] == [("Order", "Customer")]
    assert r.ontology.concepts["Customer"].identity_key == "c_custkey"


def test_compiled_metric_view_uses_official_keys():
    _, r = run("databricks")
    body = databricks.compile(r.ontology)["metric_views/databricks_order_metrics.sql"]
    assert "\nfields:" in body and "\ndimensions:" not in body
    assert "at_most_one_match: true" in body and "synonyms" not in body


def test_name_links_only_when_no_relationships_are_declared():
    """cal-itp: name matching on a project with declared tests produced 283 false links (_key, ntd_id)."""
    from keystone.discovery.config import ProjectConfig
    d = discover(FIXTURES / "realworld" / "warehouse")
    assert d.catalog.edges_of(EdgeKind.references)                     # it declares relationship tests
    by_name = lambda o: [r for r in o.relationships if "name match" in (r.evidence[0].detail or "")]  # noqa: E731
    assert not by_name(infer(d).ontology)                               # declared links: no guessing
    synapse = discover(P / "synapse")                                   # no foreign keys at all
    assert by_name(infer(synapse).ontology)
    assert not by_name(infer(synapse.catalog, ProjectConfig(domain="t", link_by_name="never")).ontology)


# --- Unity Catalog REST API (tested live against unitycatalog/unitycatalog:v0.8.0) ------------

def _uc_server():
    """A fake UC REST server shaped like the real responses, with two pages of tables."""
    col = lambda n, nullable=True, comment=None: {"name": n, "type_text": "string", "type_name": "STRING",  # noqa: E731
                                                  "nullable": nullable, "comment": comment, "position": 0}
    pages = {
        None: {"tables": [{"name": "dim_client", "table_type": "EXTERNAL", "data_source_format": "DELTA",
                           "storage_location": "s3://b/dim_client", "comment": "Customers", "owner": "eng",
                           "columns": [col("client_golden_id", False, "Golden identifier"), col("email")]}],
               "next_page_token": "p2"},
        "p2": {"tables": [
            {"name": "dim_account", "table_type": "MANAGED", "columns": [col("account_id", False), col("client_golden_id")],
             "table_constraints": [
                 {"primary_key_constraint": {"name": "pk", "child_columns": ["account_id"]}},
                 {"foreign_key_constraint": {"name": "fk", "child_columns": ["client_golden_id"],
                                             "parent_table": "main.lending.dim_client",
                                             "parent_columns": ["client_golden_id"]}}]},
            {"name": "v_bal", "table_type": "VIEW", "columns": [col("client_golden_id")],
             "view_definition": "SELECT * FROM main.lending.dim_account a JOIN main.lending.dim_client c USING (x)",
             "view_dependencies": {"dependencies": []}}], "next_page_token": None},
    }
    calls = []

    def fetch(path, params):
        calls.append((path, params.get("page_token")))
        if path == "catalogs":
            return {"catalogs": [{"name": "main"}]}
        if path == "schemas":
            return {"schemas": [{"name": "lending"}, {"name": "information_schema"}]}
        if path == "tables":
            return pages[params.get("page_token")]
        if path == "volumes":
            raise OSError("403 PERMISSION_DENIED")
        return {}
    return fetch, calls


def test_uc_rest_export_and_load(tmp_path):
    from keystone.discovery.unity_catalog_rest import export_rest
    fetch, calls = _uc_server()
    data = export_rest(fetch=fetch)
    assert ("tables", "p2") in calls and not any(p == "information_schema" for p, _ in calls)
    assert [t["table_name"] for t in data["tables"]] == ["dim_client", "dim_account", "v_bal"]
    assert {(k["column_name"], k["constraint_type"]) for k in data["keys"]} == \
        {("account_id", "PRIMARY KEY"), ("client_golden_id", "FOREIGN KEY")}
    assert {r["origin"] for r in data["table_lineage"]} == {"view definition (parsed)"}
    assert data["errors"] == [{"call": "volumes main.lending", "error": "403 PERMISSION_DENIED"}]
    (tmp_path / "uc.json").write_text(__import__("json").dumps(data), encoding="utf-8")
    d = discover(tmp_path)
    c = d.catalog
    assert c.assets["table:main.lending.dim_client"].properties["storage_location"] == "s3://b/dim_client"
    assert c.assets["column:main.lending.dim_account.account_id"].properties["primary_key"] is True
    assert {e.dst for e in c.edges_from("table:main.lending.v_bal", EdgeKind.derives_from)} == \
        {"table:main.lending.dim_account", "table:main.lending.dim_client"}
    r = infer(d)
    o = r.ontology
    assert o.concepts["Customer"].identity_key == "client_golden_id"          # documented identifier
    assert ("Account", "has customer", "Customer") in {(x.from_, x.verb, x.to) for x in o.relationships}
    # The project declares an FK, so names are not used to link: the keyless view is reported.
    assert any("main.lending.v_bal" in f for f in r.findings)


# --- SQL Server family: Synapse dedicated pool, Azure SQL, SQL Server (tested live on SQL Server 2022) ---

def test_stored_procedure_lineage():
    from keystone.discovery.sql_server import procedure_lineage
    proc = """CREATE PROCEDURE stg.LoadTrip AS BEGIN
        -- loads the fact
        INSERT INTO dbo.Trip (a) SELECT s.a FROM stg.Trip s JOIN dbo.[Date] d ON d.k = s.k;
        UPDATE f SET x = 1 FROM dbo.Fact f JOIN dbo.Dim d ON d.k = f.k;
        SELECT * INTO #tmp FROM dbo.Other;
        TRUNCATE TABLE stg.Trip;
    END"""
    pairs = set(procedure_lineage(proc, "stg"))
    assert (("stg", "Trip"), ("dbo", "Trip")) in pairs                 # TRUNCATE is cleanup, not a target
    assert (("dbo", "Date"), ("dbo", "Trip")) in pairs
    assert not any(t[1].startswith("#") or s[1].startswith("#") for s, t in pairs)


def test_sql_server_export_shape_and_load(tmp_path):
    from keystone.discovery.sql_server import assemble
    row = lambda t, **k: {"table_catalog": "taxi", "table_schema": "dbo", "table_name": t, **k}  # noqa: E731
    raw = {
        "tables": [row("Trip", table_type="TABLE"), row("Weather", table_type="TABLE"), row("Date", table_type="TABLE")],
        "columns": [row("Trip", column_name=c, data_type="int", is_nullable="NO") for c in ("TripID", "DateID", "Email")]
        + [row("Weather", column_name=c, data_type="int", is_nullable="NO") for c in ("DateID", "GeoID")]
        + [row("Date", column_name="DateID", data_type="int", is_nullable="NO")],
        "descriptions": [row("Trip", column_name=None, comment="One row per trip.")],
        "keys": [row("Trip", column_name="TripID", constraint_type="PRIMARY KEY"),
                 row("Weather", column_name="DateID", constraint_type="PRIMARY KEY"),
                 row("Weather", column_name="GeoID", constraint_type="PRIMARY KEY"),
                 row("Date", column_name="DateID", constraint_type="PRIMARY KEY"),
                 row("Trip", column_name="DateID", constraint_type="FOREIGN KEY", ref_catalog="taxi",
                     ref_schema="dbo", ref_table="Date", ref_column="DateID")],
        "distribution": [row("Trip", distribution="HASH", distribution_column="DateID")],
        "sensitivity": [row("Trip", column_name="Email", label="Confidential", information_type="Contact Info")],
        "masking": [row("Trip", column_name="Email", masking_function="email()")],
        "dependencies": [{"referencing_schema": "dbo", "referencing_name": "vFares", "referencing_type": "V ",
                          "referenced_schema": "dbo", "referenced_name": "Trip"}],
    }
    data = assemble(raw, [{"query": "security_policies", "error": "denied"}])
    (tmp_path / "export.json").write_text(__import__("json").dumps(data), encoding="utf-8")
    d = discover(tmp_path)
    c = d.catalog
    trip = c.assets["table:taxi.dbo.trip"]
    assert trip.description == "One row per trip." and trip.properties["distribution_column"] == "dateid"
    email = c.assets["column:taxi.dbo.trip.email"]
    assert email.properties["catalog_classification"] == ["Confidential", "Contact Info"]
    assert {"PII", "MASKED"} <= set(email.classification)
    assert c.assets["table:taxi.dbo.weather"].properties["primary_key_columns"] == ["dateid", "geoid"]
    assert {e.src for e in c.edges_to("table:taxi.dbo.trip", EdgeKind.derives_from)} == {"table:taxi.dbo.vfares"}
    o = infer(d).ontology
    assert o.concepts["Weather"].bindings[0].grain == ["dateid", "geoid"]
    assert ("Trip", "has date", "Date") in {(r.from_, r.verb, r.to) for r in o.relationships}
