import json
from pathlib import Path

from keystone.catalog import AssetKind, Catalog, EdgeKind
from keystone.discovery import discover
from keystone.discovery.dbt import read_dbt
from keystone.discovery.powerbi import TmdlModel, parse_tmdl, read_powerbi, split_column_ref
from keystone.discovery.unity_catalog import export, export_sql, read_export

from .conftest import FIXTURES


# --- dbt -------------------------------------------------------------------------------

def test_dbt_models_tests_old_and_new_syntax(catalog):
    dim_client = catalog.assets["table:lending.gold.dim_client"]
    assert dim_client.layer == "gold" and dim_client.owner == "Head of credit risk analytics"
    assert catalog.tests_on("column:lending.gold.dim_client.client_golden_id") == {"unique", "not_null"}
    segment = catalog.assets["test:lending.gold.dim_client.segment.accepted_values"]
    assert segment.properties["args"]["values"] == ["retail", "private", "business"]   # 1.8+ arguments:
    refs = {(e.src, e.dst) for e in catalog.edges_of(EdgeKind.references)}
    assert ("column:lending.gold.fct_loan_monthly.account_id",
            "column:lending.gold.dim_account.account_id") in refs                       # old tests: syntax


def test_dbt_lineage_sources_and_exposures(catalog):
    ups = {e.dst for e in catalog.edges_of(EdgeKind.derives_from) if e.src == "table:lending.gold.dim_client"}
    assert {"table:lending.silver.core_client_master", "table:lending.silver.crm_customer",
            "table:lending.bronze.core_clients"} <= ups
    raw = catalog.assets["table:lending.bronze.core_loans"]
    assert raw.properties["freshness"]["warn_after"]["count"] == 24
    assert raw.owner == "Core banking platform team"
    dash = catalog.assets["dashboard:lending_kpis"]
    assert dash.owner == "Head of credit risk analytics"
    assert {e.dst for e in catalog.edges if e.src == dash.id} == {
        "table:lending.gold.dim_client", "table:lending.gold.dim_account", "table:lending.gold.fct_loan_monthly"}


def test_dbt_without_project_file(tmp_path: Path):
    models = tmp_path / "repo" / "models" / "marts"
    models.mkdir(parents=True)
    (models / "schema.yml").write_text(
        "version: 2\nmodels:\n  - name: fct_orders\n    columns:\n      - name: order_id\n"
        "        tests: [unique]\n", encoding="utf-8")
    (models / "fct_orders.sql").write_text("select * from {{ ref('stg_orders') }}", encoding="utf-8")
    cat = Catalog()
    assert read_dbt(tmp_path, cat, "shop") == 1
    t = cat.assets["table:shop.marts.fct_orders"]
    assert t.layer == "gold" and cat.tests_on("column:shop.marts.fct_orders.order_id") == {"unique"}


# --- Power BI --------------------------------------------------------------------------

def test_tmdl_sample_measures_and_relationships(catalog):
    measures = {m.name: m for m in catalog.of_kind(AssetKind.measure)}
    assert set(measures) == {"Delinquency 30+", "Active Clients", "Active Customers", "Clients"}
    assert measures["Active Clients"].properties["expression"].startswith("CALCULATE(")
    assert measures["Delinquency 30+"].properties["format_string"] == "0.00%"
    assert measures["Active Customers"].properties["unresolved_columns"] == ["dim_client[last_login_date]"]
    uses = {e.dst for e in catalog.edges if e.src == measures["Delinquency 30+"].id}
    assert uses == {"column:lending.gold.fct_loan_monthly.balance", "column:lending.gold.fct_loan_monthly.days_past_due"}


def test_tmdl_edge_cases():
    path = FIXTURES / "tmdl_edge" / "Edge.SemanticModel" / "definition" / "tables" / "Sales Lines.tmdl"
    model = TmdlModel("Edge", path.parent)
    parse_tmdl(path, model)
    m = {x.name: x for x in model.measures}
    assert set(m) == {"Net Sales", "Bob's Margin", "Fenced"}
    assert m["Net Sales"].description == "Net sales after returns."
    assert m["Net Sales"].properties["formatString"] == "#,0"
    assert m["Bob's Margin"].expression.splitlines()[0] == "DIVIDE("
    assert "SUM('Sales Lines'[cost])" in m["Bob's Margin"].expression
    assert m["Bob's Margin"].properties["displayFolder"] == "Margins"
    assert m["Fenced"].expression.startswith("CALCULATE(") and m["Fenced"].expression.endswith(")")
    assert m["Fenced"].properties["formatString"] == "0.0"
    cols = {c.name: c.properties for c in model.columns}
    assert cols["amount"]["sourceColumn"] == "amt" and cols["channel"]["dataType"] == "string"


def test_tmdl_unresolved_tables_get_powerbi_ids():
    cat = Catalog()
    read_powerbi(FIXTURES / "tmdl_edge", cat)
    assert "table:powerbi.edge.sales lines" in cat.assets
    assert "column:powerbi.edge.sales lines.amt" in cat.assets


def test_split_column_ref():
    assert split_column_ref("'Dim Client'.'Client ID'") == ("Dim Client", "Client ID")
    assert split_column_ref("dim_account.branch_id") == ("dim_account", "branch_id")


# --- Unity Catalog ---------------------------------------------------------------------

def test_uc_export_tags_keys_and_lineage(catalog):
    birth = catalog.assets["column:lending.gold.dim_client.birth_date"]
    assert "PII" in birth.classification and "class.pii" in birth.tags
    assert catalog.assets["column:lending.gold.dim_client.client_golden_id"].properties["primary_key"] is True
    assert catalog.assets["table:lending.gold.dim_client"].properties["platform_owner"] == "lending-data-eng"
    col_up = [n for _, n in catalog.upstream("column:lending.gold.fct_loan_monthly.balance")]
    assert col_up == ["column:lending.bronze.core_loans.outstanding_principal"]


class FakeCursor:
    def __init__(self):
        self.description, self._rows, self.queries = [], [], []

    def execute(self, sql):
        self.queries.append(sql)
        if "system.access" in sql:
            raise RuntimeError("PERMISSION_DENIED: system.access")
        if "information_schema.tables" in sql and "table_constraints" not in sql:
            self.description = [("table_catalog",), ("table_schema",), ("table_name",), ("table_type",),
                                ("table_owner",), ("comment",)]
            self._rows = [("shop", "gold", "orders", "MANAGED", "eng", "Orders")]
        else:
            self.description, self._rows = [("x",)], []

    def fetchall(self):
        return self._rows


def test_uc_live_export_keeps_going_without_system_tables():
    cur = FakeCursor()
    data = export(cur, "shop")
    assert data["tables"][0]["table_name"] == "orders"
    assert {e["query"] for e in data["errors"]} == {"table_lineage", "column_lineage"}
    assert all("shop." in q or "system.access" in q for q in cur.queries)
    cat = Catalog()
    read_export(data, cat, "live")
    assert cat.assets["table:shop.gold.orders"].description == "Orders"


def test_uc_export_sql_is_read_only():
    sql = export_sql("lending")
    assert "lending.information_schema.columns" in sql
    assert not any(w in sql.upper() for w in ("INSERT ", "UPDATE ", "DELETE ", "DROP ", "ALTER "))


# --- dictionary, query history, orchestration -----------------------------------------

def test_dictionary_terms_enrich_columns(catalog):
    term = catalog.assets["term:customer"]
    assert term.properties["label_fr"] == "Client" and "membre" in term.properties["synonyms"]
    bal = catalog.assets["column:lending.gold.dim_account.balance"]
    assert bal.properties["unit"] == "CAD" and bal.description == "Current balance of the account."


def test_query_history_joins_and_popularity(catalog):
    joins = {(e.src, e.dst): e.properties["count"] for e in catalog.edges_of(EdgeKind.joins_with)}
    assert joins[("column:lending.gold.dim_account.primary_owner_id",
                  "column:lending.gold.dim_client.client_golden_id")] == 412
    assert catalog.assets["table:lending.gold.dim_client"].properties["query_count"] == 412 + 33 + 950


def test_discovery_log_and_config(discovery):
    assert discovery.config.domain == "retail_lending"
    assert any(line.startswith("dbt: 7 models") for line in discovery.log)
    assert len(discovery.config.golden_questions) == 4


def test_discovery_on_empty_folder(tmp_path):
    d = discover(tmp_path)
    assert d.catalog.assets == {} and d.config.domain == tmp_path.name
    json.dumps(d.catalog.model_dump(mode="json"))
