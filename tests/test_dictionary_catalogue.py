"""A lakehouse whose SQL holds no real columns: the model is in the data dictionary (a table catalogue with
layers and primary keys, a lineage sheet, a wide access matrix), in French, as in the
enterprise_lakehouse_dw_v2 example."""
from keystone.catalog import AssetKind, EdgeKind
from keystone.discovery import discover
from keystone.discovery.config import ProjectConfig
from keystone.inference import infer
from keystone import security

CATALOGUE = """Table,Couche,Lakehouse,Type,Clé Primaire,Fréquence,Owner,Description
raw_crm_customers,Bronze,lh_bronze,Source Brute (Delta),customer_id,Quotidienne,Data Eng,Référentiel clients brut CRM.
raw_erp_sales_lines,Bronze,lh_bronze,Source Brute (Delta),order_id + line_id,Horaire,Data Eng,Lignes de commandes ERP.
slv_customers_scd2,Silver,lh_silver,Historisée (SCD2),customer_sk,Quotidienne,Data Eng,Clients historisés.
slv_sales_orders,Silver,lh_silver,Nettoyée (Delta),order_id + line_id,Horaire,Data Eng,Commandes nettoyées.
dim_customer,Gold,lh_gold,Dimension (Star),customer_sk,Quotidienne,Analytics Eng,Dimension client sans PII.
fact_sales,Gold,lh_gold,Fait (Star),sales_sk,Horaire,Analytics Eng,Ventes ligne à ligne.
"""
LINEAGE = """source_entity,target_entity,pipeline_job,transformation_logic,lineage_category
raw_crm_customers,slv_customers_scd2,silver_customers_scd2.py,SCD2,Medallion Pipeline
raw_erp_sales_lines,slv_sales_orders,silver_sales_orders.py,Dédup,Medallion Pipeline
slv_customers_scd2,dim_customer,dim_customer.sql,Projection,Medallion Pipeline
slv_sales_orders,fact_sales,fact_sales.sql,Agrégation,Medallion Pipeline
"""
RBAC = """Role_Metier,Entra_ID_Group_Or_MI,ADLS_Bronze,ADLS_Silver,ADLS_Gold,PowerBI_Workspace,Notes_Securite_RLS
Data Engineer,grp-data-eng,Contributor / Read+Write,Contributor / Read+Write,Contributor / Read+Write,Member,Aucun accès PII en clair
BI Developer,grp-bi-devs,Deny,Deny,Reader (SQL Endpoint),Contributor,Consommation Direct Lake
Consumer API,mi-consumer-api,Deny,Deny,Reader (Vues SQL Gold),Deny,Managed Identity sans mot de passe
"""
GOLD_SQL = """CREATE OR REPLACE TABLE lh_gold.dim_customer USING DELTA AS SELECT 1 AS placeholder_sk;
CREATE OR REPLACE VIEW lh_gold.vw_sales AS SELECT customer_sk, SUM(revenue) AS revenue FROM lh_gold.fact_sales GROUP BY customer_sk;
"""


def project(tmp_path):
    (tmp_path / "governance").mkdir()
    (tmp_path / "governance" / "catalogue_tables.csv").write_text(CATALOGUE, encoding="utf-8")
    (tmp_path / "governance" / "lineage.csv").write_text(LINEAGE, encoding="utf-8")
    (tmp_path / "governance" / "security_rbac_matrix.csv").write_text(RBAC, encoding="utf-8")
    (tmp_path / "gold.sql").write_text(GOLD_SQL, encoding="utf-8")
    return tmp_path


def test_the_table_catalogue_gives_tables_layers_and_keys(tmp_path):
    d = discover(project(tmp_path), ProjectConfig.load(tmp_path, "entreprise"))
    cat = d.catalog
    assert any(l.startswith("Table catalogue") for l in d.log)
    customer = cat.assets[cat.resolve_table("lh_gold.dim_customer")]
    assert customer.layer == "gold" and customer.owner == "Analytics Eng" and customer.properties["table_role"].startswith("Dimension")
    assert cat.column(customer.id, "customer_sk").properties["primary_key"] is True
    orders = cat.assets["table:entreprise.lh_silver.slv_sales_orders"]  # created by the catalogue: no code declares it
    assert orders.layer == "silver" and orders.properties["primary_key_columns"] == ["order_id", "line_id"]
    ups = {e.dst for e in cat.edges_from(customer.id, EdgeKind.derives_from)}
    assert ups == {"table:entreprise.lh_silver.slv_customers_scd2"}  # the lineage sheet finds the catalogue's tables


def test_the_dictionary_makes_the_ontology(tmp_path):
    o = infer(discover(project(tmp_path), ProjectConfig.load(tmp_path, "entreprise"))).ontology
    assert o.concepts["Customer"].identity_key == "customer_sk"  # dim_customer and slv_customers_scd2: one concept
    assert o.concepts["Sale"].identity_key == "sales_sk"
    assert not any(n.startswith("Slv") for n in o.concepts)


def test_a_wide_access_matrix_gives_grants(tmp_path):
    cat = discover(project(tmp_path), ProjectConfig.load(tmp_path, "entreprise")).catalog
    bi = security.access_of(cat, "grp-bi-devs")["matches"][0]
    on = {r["on"]: r["privileges"] for r in bi["rights"]}
    assert on["ADLS Gold (storage)"] == ["Reader (SQL Endpoint)"] and "ADLS Bronze (storage)" not in on  # Deny grants nothing
    assert bi["rights"][0]["reaches_tables"] or any(r["reaches_tables"] for r in bi["rights"])
    who = security.who_can_access(cat, "lh_gold.dim_customer")
    assert {"grp-data-eng", "grp-bi-devs", "mi-consumer-api"} <= set(who["principals"])
    mi = [a for a in cat.of_kind(AssetKind.policy) if a.name == "mi-consumer-api"][0]
    assert mi.properties["principal_type"] == "managed identity" and mi.properties["business_role"] == "Consumer API"
