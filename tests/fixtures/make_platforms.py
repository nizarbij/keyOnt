"""Regenerate tests/fixtures/platforms: patterns met in public Power BI, Databricks, Snowflake and
Synapse projects (see docs/real-world-tests.md). Small hand-written equivalents, not copies.

Run: python tests/fixtures/make_platforms.py
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent / "platforms"

BIM = {
    "name": "Sales",
    "compatibilityLevel": 1550,
    "model": {
        "tables": [
            {"name": "Product", "columns": [
                {"name": "ProductKey", "dataType": "int64", "sourceColumn": "ProductKey", "isKey": True},
                {"name": "Category", "dataType": "string", "sourceColumn": "Category"}]},
            {"name": "Sales", "columns": [
                {"name": "ProductKey", "dataType": "int64", "sourceColumn": "ProductKey"},
                {"name": "Amount", "dataType": "decimal", "sourceColumn": "Amount"}],
             "measures": [
                 {"name": "Total Sales", "expression": ["SUM ( Sales[Amount] )"], "formatString": "#,0"},
                 {"name": "Sales Title", "expression": "\"Sales for \" & FORMAT(TODAY(), \"yyyy\")"},
                 {"name": "Bar Colour", "expression": "IF([Total Sales] > 0, \"#2E7D32\", \"#C62828\")"},
                 {"name": "Sales LY", "expression": "CALCULATE([Total Sales], SAMEPERIODLASTYEAR('Date'[Date]))"}]},
        ],
        "relationships": [{"name": "r1", "fromTable": "Sales", "fromColumn": "ProductKey",
                           "toTable": "Product", "toColumn": "ProductKey"}],
        "roles": [{"name": "Bikes only", "modelPermission": "read",
                   "tablePermissions": [{"name": "Product", "filterExpression": "[Category] == \"Bikes\""}]}],
    },
}

FILES = {
    "powerbi_bim/Sales.Dataset/model.bim": json.dumps(BIM, indent=2),
    "powerbi_tmdl/.resources/pbip-sample/Contoso.SemanticModel/definition/model.tmdl": "model Model\n\tculture: en-US\n",
    "powerbi_tmdl/.resources/pbip-sample/Contoso.SemanticModel/definition/tables/Store.tmdl": (
        "table Store\n\n\tcolumn StoreKey\n\t\tdataType: int64\n\t\tisKey\n\t\tsourceColumn: StoreKey\n\n"
        "\tcolumn Country\n\t\tdataType: string\n\t\tsourceColumn: Country\n"),
    "powerbi_tmdl/.resources/pbip-sample/Contoso.SemanticModel/definition/tables/Sales.tmdl": (
        "table Sales\n\n\tmeasure 'Sales Amount' = SUMX('Sales', 'Sales'[Quantity] * 'Sales'[Net Price])\n\n"
        "\tmeasure 'Web Sales' =\n\t\t\tVAR web = CALCULATE([Sales Amount], 'Sales'[Channel] = \"Web\")\n"
        "\t\t\tRETURN web\n\n"
        "\tcolumn StoreKey\n\t\tdataType: int64\n\n\tcolumn Quantity\n\t\tdataType: int64\n\n"
        "\tcolumn 'Net Price'\n\t\tdataType: decimal\n\n\tcolumn Channel\n\t\tdataType: string\n"),
    "powerbi_tmdl/.resources/pbip-sample/Contoso.SemanticModel/definition/relationships.tmdl": (
        "relationship a1\n\tfromColumn: Sales.StoreKey\n\ttoColumn: Store.StoreKey\n"),
    "powerbi_tmdl/.resources/pbip-sample/Contoso.SemanticModel/definition/roles/Store - Canada.tmdl": (
        "role 'Store - Canada'\n\tmodelPermission: read\n\n\ttablePermission Store = [Country] == \"Canada\"\n"),
    "powerbi_tmdl/.resources/tmdl/Calendar snippet.tmdl": "createOrReplace\n\ttable Calendar\n\t\tcolumn Date\n",

    "synapse/SQL/databases/taxi/tables/dbo.trip.sql": """CREATE TABLE [dbo].[Trip]
(
    [DateID] int NOT NULL,
    [PickupGeographyID] int NULL,
    [DropoffGeographyID] int NULL,
    [FareAmount] [money] NULL,
    [PassengerEmail] [nvarchar](200) MASKED WITH (FUNCTION = 'email()') NULL
)
WITH
(
    DISTRIBUTION = HASH ( [DateID] ),
    CLUSTERED COLUMNSTORE INDEX
);
""",
    "synapse/SQL/databases/taxi/tables/dbo.geography.sql": """CREATE TABLE [dbo].[Geography]
(
    [GeographyID] [int] NOT NULL,
    [City] [varchar](50) NULL
)
WITH (DISTRIBUTION = REPLICATE);
GO
EXEC sp_addextendedproperty @name = N'MS_Description', @value = N'Cities served by the fleet.',
    @level0type = N'SCHEMA', @level0name = N'dbo', @level1type = N'TABLE', @level1name = N'Geography';
GO
""",
    "synapse/SQL/databases/taxi/tables/dbo.date.sql": """-- date dimension
CREATE TABLE [dbo].[Date] ([DateID] int NOT NULL, [Date] datetime NULL) WITH (DISTRIBUTION = REPLICATE);
""",
    "synapse/SQL/databases/taxi/external.sql": """CREATE EXTERNAL TABLE [ext].[Weather]
(
    [DateID] [int],
    [Rain] [float]
)
WITH (LOCATION = '/weather/', DATA_SOURCE = AzureStorage, FILE_FORMAT = TextFileFormat);

CREATE TABLE dbo.DailyFares WITH (DISTRIBUTION = ROUND_ROBIN) AS
SELECT t.DateID, SUM(t.FareAmount) AS fares FROM dbo.Trip t JOIN dbo.[Date] d ON d.DateID = t.DateID GROUP BY t.DateID;

CREATE SECURITY POLICY dbo.CityFilter
ADD FILTER PREDICATE dbo.fn_city(City) ON dbo.Geography WITH (STATE = ON);
""",

    "snowflake/ddl.sql": """CREATE OR REPLACE TABLE shop.core.customers (
    customer_id NUMBER NOT NULL PRIMARY KEY,
    email VARCHAR COMMENT 'Contact email',
    region VARCHAR
) COMMENT = 'One row per customer';
CREATE OR REPLACE TABLE shop.core.orders (
    order_id NUMBER NOT NULL,
    customer_id NUMBER REFERENCES shop.core.customers (customer_id),
    amount NUMBER(12,2),
    CONSTRAINT pk_orders PRIMARY KEY (order_id)
);
COMMENT ON COLUMN shop.core.orders.amount IS 'Order amount in CAD';
ALTER TABLE shop.core.customers MODIFY COLUMN email SET MASKING POLICY governance.policies.mask_email;
ALTER TABLE shop.core.orders ADD ROW ACCESS POLICY governance.policies.by_region ON (customer_id);
""",
    "snowflake/revenue.yaml": """name: Revenue
tables:
  - name: orders
    base_table: {database: shop, schema: core, table: orders}
    primary_key: {columns: [order_id]}
    dimensions:
      - {name: status, expr: status, data_type: varchar, sample_values: [open, shipped]}
    time_dimensions:
      - {name: order_date, expr: order_date, data_type: date}
    measures:
      - {name: revenue, expr: amount, default_aggregation: sum, synonyms: [sales, turnover]}
      - {name: margin_amount, expr: amount - cost}
  - name: customers
    base_table: {database: shop, schema: core, table: customers}
    primary_key: {columns: [customer_id]}
    dimensions:
      - {name: region, expr: region}
relationships:
  - name: orders_to_customers
    left_table: orders
    right_table: customers
    relationship_columns: [{left_column: customer_id, right_column: customer_id}]
    relationship_type: many_to_one
verified_queries:
  - name: revenue by region
    question: What is the revenue by region?
    verified_by: analyst
    sql: SELECT region, SUM(revenue) FROM __orders JOIN __customers USING (customer_id) GROUP BY region
""",
    "snowflake/semantic_view.sql": """CREATE OR REPLACE SEMANTIC VIEW shop.core.sales_sv
  TABLES (
    o AS shop.core.orders PRIMARY KEY (order_id) WITH SYNONYMS ('sales orders') COMMENT = 'orders',
    c AS shop.core.customers PRIMARY KEY (customer_id)
  )
  RELATIONSHIPS (orders_customers AS o (customer_id) REFERENCES c)
  FACTS (o.net AS o.amount - o.discount)
  DIMENSIONS (c.customer_region AS c.region)
  METRICS (o.order_count AS COUNT(o.order_id) COMMENT = 'Number of orders')
  COMMENT = 'sales semantic view';
""",

    "databricks/metric_views/orders.yml": """version: 1.1
comment: Orders metrics
source: main.tpch.orders
joins:
  - name: customer
    source: main.tpch.customer
    'on': source.o_custkey = customer.c_custkey
    rely:
      at_most_one_match: true
fields:
  - {name: OrderDate, display_name: Order Date, expr: o_orderdate}
  - {name: Year, expr: "DATE_TRUNC('year', OrderDate)"}
  - {name: Segment, display_name: Market Segment, expr: customer.c_mktsegment}
measures:
  - {name: TotalPrice, display_name: Total Price, expr: SUM(o_totalprice)}
  - {name: Orders, expr: COUNT(o_orderkey)}
  - {name: AvgPrice, expr: AGG(TotalPrice) / AGG(Orders)}
  - {name: Years, expr: COUNT(DISTINCT Year)}
  - {name: SegmentCount, expr: COUNT(DISTINCT Segment)}
  - name: TotalPrice7Day
    expr: AGG(TotalPrice)
    window:
      - {order: OrderDate, semiadditive: last, range: trailing 7 day}
""",
    "databricks/views.sql": """CREATE OR REPLACE VIEW main.sem.customer_metrics
WITH METRICS
LANGUAGE YAML
AS $$
version: 1.1
source: main.tpch.customer
fields:
  - {name: Segment, expr: c_mktsegment}
measures:
  - {name: Customers, expr: COUNT(DISTINCT c_custkey)}
$$;
""",
}


def main() -> None:
    for rel, text in FILES.items():
        path = ROOT / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
