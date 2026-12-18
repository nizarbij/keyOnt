"""Power BI on top of a SQL star schema, as public repos ship them (amirator/ksa-banking-kpi-powerbi,
marwan290/retail-basket-powerbi-analytics): CTAS with CTEs, keyless facts, 'schema table' names,
a dedicated measures table, auto date tables."""
from keystone.catalog import AssetKind
from keystone.discovery import discover
from keystone.inference import infer

STAR_SQL = """
CREATE OR REPLACE TABLE dim_date AS
WITH bounds AS (SELECT min(month_start) AS d0, max(month_start) AS d1 FROM stg_monthly)
SELECT CAST(d AS DATE) AS date, year(d) AS year
FROM bounds, generate_series(d0, d1, INTERVAL 1 DAY) AS t(d);

CREATE OR REPLACE TABLE stg_monthly AS
SELECT * FROM read_csv('data/raw/*.csv', header = true);

CREATE OR REPLACE TABLE dim_series AS
SELECT series_code, series_name, statement, source AS source_dataset FROM series_map;

CREATE TABLE fact_balances AS
WITH s AS (SELECT * FROM stg_monthly), t AS (SELECT * FROM s)
SELECT month_start, series_code, round(value, 3) AS value_sar_mn FROM t;
"""

TABLES = {
    "Balances": """table Balances
\tmeasure 'Balance SAR bn' = CALCULATE ( SUM ( Balances[Value SAR mn] ), REMOVEFILTERS ( 'Date' ) ) / 1000
\tcolumn 'Month Start'
\t\tdataType: dateTime
\tcolumn 'Series Code'
\t\tdataType: string
\tcolumn 'Value SAR mn'
\t\tdataType: double
""",
    "Date": "table Date\n\tcolumn Date\n\t\tdataType: dateTime\n\t\tisKey\n",
    "Series": "table Series\n\tcolumn 'Series Code'\n\t\tdataType: string\n\tcolumn 'Series Name'\n\t\tdataType: string\n",
    "dw Fact_Order_Products": "table 'dw Fact_Order_Products'\n\tcolumn order_id\n\t\tdataType: int64\n"
                              "\tcolumn product_id\n\t\tdataType: int64\n",
    "dw Dim_Products": "table 'dw Dim_Products'\n\tcolumn product_id\n\t\tdataType: int64\n"
                       "\tcolumn unit_price\n\t\tdataType: decimal\n",
    "_Measures": """table _Measures
\tmeasure 'Total Revenue' = SUMX ( 'dw Fact_Order_Products', RELATED ( 'dw Dim_Products'[unit_price] ) )
\tmeasure 'Revenue LY' = CALCULATE ( [Total Revenue], SAMEPERIODLASTYEAR ( 'Date'[Date] ) )
\tcolumn MeasureKey
\t\tdataType: int64
""",
    "LocalDateTable_ba8e200b": "table LocalDateTable_ba8e200b\n\tcolumn Date\n\t\tdataType: dateTime\n\t\tisKey\n",
}
RELATIONSHIPS = """relationship r1
\tfromColumn: Balances.'Month Start'
\ttoColumn: Date.Date

relationship r2
\tfromColumn: Balances.'Series Code'
\ttoColumn: Series.'Series Code'

relationship r3
\tfromColumn: 'dw Fact_Order_Products'.product_id
\ttoColumn: 'dw Dim_Products'.product_id
"""


def project(tmp_path):
    (tmp_path / "sql").mkdir()
    (tmp_path / "sql" / "01_star_schema.sql").write_text(STAR_SQL, encoding="utf-8")
    model = tmp_path / "powerbi" / "KPI.SemanticModel" / "definition"
    (model / "tables").mkdir(parents=True)
    for name, text in TABLES.items():
        (model / "tables" / f"{name}.tmdl").write_text(text, encoding="utf-8")
    (model / "relationships.tmdl").write_text(RELATIONSHIPS, encoding="utf-8")
    (tmp_path / "dim_series.csv").write_text("series_code,statement,unit\nA_CASH,Assets,SAR mn\n", encoding="utf-8")
    return discover(tmp_path)


def test_ctas_gives_columns_and_lineage_without_ctes_or_table_functions(tmp_path):
    cat = project(tmp_path).catalog
    tables = {t.name for t in cat.of_kind(AssetKind.table)}
    assert not tables & {"bounds", "s", "t", "read_csv", "generate_series"}
    cols = lambda t: [c.name for c in cat.columns_of(cat.resolve_table(t))]  # noqa: E731
    assert cols("fact_balances") == ["month_start", "series_code", "value_sar_mn"]
    assert cols("dim_series") == ["series_code", "series_name", "statement", "source_dataset"]
    assert cols("dim_date") == ["date", "year"]
    assert cols("stg_monthly") == []  # SELECT *: no names to read


def test_finance_statement_column_is_not_a_query_log(tmp_path):
    assert not any("Query history" in line for line in project(tmp_path).log)


def test_fact_with_amounts_measures_tables_and_schema_prefixed_names(tmp_path):
    o = infer(project(tmp_path)).ontology
    # A keyless fact (month, series, value) is a concept, not a many-to-many link table.
    assert ("Balance", "Date") in [(r.from_, r.to) for r in o.relationships]
    assert o.metrics["balance_sar_bn"].base == "Balance"
    # 'dw Dim_Products' -> Product; the auto date table is not a concept.
    assert {"Product", "OrderProduct"} <= set(o.concepts) and not any("Local" in c for c in o.concepts)
    # Measures on '_Measures' live where they iterate, or with the measure they build on.
    assert o.metrics["total_revenue"].base == "OrderProduct"
    assert o.metrics["revenue_ly"].base == "OrderProduct"


def test_power_bi_partitions_read_from_the_warehouse(tmp_path):
    """A report table's partition says which warehouse table it reads: Power Query navigation (Snowflake,
    SQL Server), with the model's parameters, or Direct Lake's schemaName / entityName."""
    from keystone.discovery.powerbi import partition_source
    params = {"SnowflakeDatabase": "RIDENEST_DEV"}
    snowflake = '''
        source =
            let
                Source = Snowflake.Databases(SnowflakeServer, SnowflakeWarehouse),
                Db = Source{[Name = SnowflakeDatabase, Kind = "Database"]}[Data],
                Gold = Db{[Name = "GOLD", Kind = "Schema"]}[Data],
                Tbl = Gold{[Name = "MART_REVENUE_DAILY", Kind = "Table"]}[Data]
            in Tbl'''
    assert partition_source(snowflake, params) == ["RIDENEST_DEV", "GOLD", "MART_REVENUE_DAILY"]
    assert partition_source('Source = Sql.Database("srv", "dw"), T = Source{[Schema="sales",Item="FactOrders"]}[Data]', {}) == ["sales", "FactOrders"]
    assert partition_source("mode: directLake\n  entityName: fact_sales\n  schemaName: gold", {}) == ["gold", "fact_sales"]
    assert partition_source('Source = Csv.Document(File.Contents("x.csv"))', {}) is None

    from keystone.catalog import EdgeKind
    from keystone.discovery import discover
    model = tmp_path / "Sales.SemanticModel" / "definition"
    (model / "tables").mkdir(parents=True)
    (model / "expressions.tmdl").write_text('expression Db = "SHOP_PROD" meta [IsParameterQuery = true]\n', encoding="utf-8")
    (model / "tables" / "Revenue.tmdl").write_text(
        "table Revenue\n\tcolumn amount\n\t\tdataType: decimal\n\n\tpartition Revenue = m\n\t\tmode: import\n\t\tsource =\n"
        '\t\t\t\tlet\n\t\t\t\t    S = Snowflake.Databases("x", "y"),\n\t\t\t\t    D = S{[Name = Db, Kind = "Database"]}[Data],\n'
        '\t\t\t\t    G = D{[Name = "GOLD", Kind = "Schema"]}[Data],\n\t\t\t\t    T = G{[Name = "FCT_REVENUE", Kind = "Table"]}[Data]\n'
        "\t\t\t\tin\n\t\t\t\t    T\n", encoding="utf-8")
    (tmp_path / "gold.sql").write_text("CREATE TABLE shop.gold.fct_revenue (amount DECIMAL(10,2));", encoding="utf-8")
    cat = discover(tmp_path).catalog
    edges = cat.edges_from("table:powerbi.sales.revenue", EdgeKind.derives_from)
    assert [e.dst for e in edges] == ["table:shop.gold.fct_revenue"]
    assert "Revenue.tmdl:5" in str(edges[0].evidence[0])
