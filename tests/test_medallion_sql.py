"""A SQL Server warehouse kept as scripts, as in DataWithBaraa/sql-data-warehouse-project: bronze and
silver tables without keys, load procedures, a gold star schema made of views, a Markdown data
catalog, and the source CSV extracts next to the code."""
from keystone import discovery_agent
from keystone.catalog import AssetKind, EdgeKind
from keystone.discovery import discover
from keystone.inference import infer

SILVER = """
CREATE TABLE silver.crm_cust_info (cst_id INT, cst_key NVARCHAR(50), cst_firstname NVARCHAR(50));
GO
CREATE TABLE silver.erp_px_cat_g1v2 (id NVARCHAR(50), cat NVARCHAR(50), subcat NVARCHAR(50));
GO
CREATE TABLE silver.crm_sales_details (sls_ord_num NVARCHAR(50), sls_cust_id INT, sls_sales INT);
GO
CREATE TABLE bronze.crm_cust_info (cst_id INT, cst_key NVARCHAR(50), cst_firstname NVARCHAR(50));
GO
CREATE TABLE bronze.erp_px_cat_g1v2 (id NVARCHAR(50), cat NVARCHAR(50), subcat NVARCHAR(50));
GO
"""
LOAD = """
CREATE OR ALTER PROCEDURE silver.load_silver AS
BEGIN
    TRUNCATE TABLE silver.crm_cust_info;
    INSERT INTO silver.crm_cust_info (cst_id, cst_key, cst_firstname)
    SELECT cst_id, cst_key, TRIM(cst_firstname) FROM bronze.crm_cust_info WHERE cst_id IS NOT NULL;
    TRUNCATE TABLE silver.erp_px_cat_g1v2;
    INSERT INTO silver.erp_px_cat_g1v2 (id, cat, subcat) SELECT id, cat, subcat FROM bronze.erp_px_cat_g1v2;
END
GO
"""
GOLD = """
IF OBJECT_ID('gold.dim_customers', 'V') IS NOT NULL DROP VIEW gold.dim_customers;
GO
CREATE VIEW gold.dim_customers AS
SELECT
    ROW_NUMBER() OVER (ORDER BY cst_id) AS customer_key, -- surrogate key
    ci.cst_id AS customer_id,
    ci.cst_firstname AS first_name
FROM silver.crm_cust_info ci;
GO
CREATE VIEW gold.fact_sales AS
SELECT sd.sls_ord_num AS order_number, cu.customer_key, sd.sls_sales AS sales_amount
FROM silver.crm_sales_details sd
LEFT JOIN gold.dim_customers cu ON sd.sls_cust_id = cu.customer_id;
GO
"""
CATALOG = """# Data Catalog for Gold Layer

### 1. **gold.dim_customers**
- **Purpose:** Stores customer details enriched with demographic data.
- **Columns:**

| Column Name  | Data Type    | Description                                      |
|--------------|--------------|--------------------------------------------------|
| customer_key | INT          | Surrogate key uniquely identifying each customer. |
| first_name   | NVARCHAR(50) | The customer's first name.                        |

### 2. **gold.fact_sales**
- **Purpose:** Stores transactional sales data.

| Column Name  | Data Type | Description                    |
|--------------|-----------|--------------------------------|
| sales_amount | INT       | Total value of the sale line.  |

## Naming conventions

| Prefix | Meaning   |
|--------|-----------|
| dim_   | dimension |
"""


def project(tmp_path):
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "ddl_silver.sql").write_text(SILVER, encoding="utf-8")
    (tmp_path / "scripts" / "proc_load_silver.sql").write_text(LOAD, encoding="utf-8")
    (tmp_path / "scripts" / "ddl_gold.sql").write_text(GOLD, encoding="utf-8")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "data_catalog.md").write_text(CATALOG, encoding="utf-8")
    (tmp_path / "datasets").mkdir()
    (tmp_path / "datasets" / "cust_info.csv").write_text("cst_id,cst_key,cst_firstname\n11000,AW00011000,Jon\n",
                                                          encoding="utf-8")
    return tmp_path


def test_views_procedures_and_layers(tmp_path):
    cat = discover(project(tmp_path)).catalog
    view = cat.assets[cat.resolve_table("gold.dim_customers")]
    assert view.layer == "gold" and view.properties["table_type"] == "VIEW"
    assert [c.name for c in cat.columns_of(view.id)] == ["customer_key", "customer_id", "first_name"]
    ups = lambda t: {e.dst.split(".", 1)[1] for e in cat.edges_from(cat.resolve_table(t), EdgeKind.derives_from)}  # noqa: E731
    assert ups("gold.dim_customers") == {"silver.crm_cust_info"}
    assert ups("gold.fact_sales") == {"silver.crm_sales_details", "gold.dim_customers"}
    # Each INSERT reads its own statement's tables, not every table of the procedure.
    assert ups("silver.crm_cust_info") == {"bronze.crm_cust_info"}
    assert ups("silver.erp_px_cat_g1v2") == {"bronze.erp_px_cat_g1v2"}
    assert cat.assets[cat.resolve_table("bronze.crm_cust_info")].layer == "bronze"


def test_gold_star_schema_is_the_ontology(tmp_path):
    r = infer(discover(project(tmp_path)))
    o = r.ontology
    assert set(o.concepts) == {"Customer", "Sale"}  # not PxCatG1v2, the silver copy of an ERP table
    assert o.concepts["Customer"].identity_key == "customer_key"  # the key facts join on
    assert ("Sale", "Customer") in [(x.from_, x.to) for x in o.relationships]
    assert any("kept as lineage" in f for f in r.findings)


def test_markdown_data_catalog_describes_tables_and_columns(tmp_path):
    o = infer(discover(project(tmp_path))).ontology
    customer = o.concepts["Customer"]
    assert customer.definition == "Stores customer details enriched with demographic data."
    assert customer.properties["customer_key"].description.startswith("Surrogate key")
    assert customer.properties["customer_key"].type.value == "int"  # type from the catalog
    assert o.concepts["Sale"].properties["sales_amount"].description == "Total value of the sale line."


def test_source_extracts_are_data_not_metadata(tmp_path):
    d = discover(project(tmp_path))
    assert any(line.startswith("Data files: 1 hold rows") for line in d.log)
    found = discovery_agent.inspect(tmp_path)["unrecognised"]
    assert not any("cust_info.csv" in f for u in found for f in u["files"])  # never sampled for the agent
