"""Real accesses read from the repository (Unity Catalog SQL, Terraform, Bicep, Databricks bundles) and
the questions agents ask about them, as in SykamVenkata/azure-banking-risk-lakehouse."""
import pytest

from keystone import security
from keystone.catalog import AssetKind, EdgeKind
from keystone.discovery import discover
from keystone.naming import slug

UC_SQL = """
CREATE STORAGE CREDENTIAL IF NOT EXISTS lake_cred WITH (AZURE_MANAGED_IDENTITY (ACCESS_CONNECTOR_ID = '${connector}'));
CREATE EXTERNAL LOCATION IF NOT EXISTS lake URL '${root}' WITH (STORAGE CREDENTIAL lake_cred);
CREATE CATALOG IF NOT EXISTS banking MANAGED LOCATION '${root}/managed';
USE CATALOG banking;
CREATE SCHEMA IF NOT EXISTS silver COMMENT 'Validated';
CREATE SCHEMA IF NOT EXISTS gold COMMENT 'Certified star schema';
CREATE TABLE IF NOT EXISTS governance.region_access (group_name STRING, Region STRING);
GRANT USE CATALOG ON CATALOG banking TO `data-engineers`, `bi-analysts`;
GRANT ALL PRIVILEGES ON SCHEMA silver TO `data-engineers`;
GRANT USE SCHEMA, SELECT ON SCHEMA gold TO `bi-analysts`;
GRANT SELECT ON TABLE gold.fact_loan TO `risk-analysts`;
GRANT READ FILES ON EXTERNAL LOCATION lake TO `data-engineers`;
CREATE OR REPLACE FUNCTION governance.mask_pii(value STRING)
  RETURNS STRING
  RETURN CASE WHEN is_account_group_member('pii-readers') THEN value ELSE '***' END;
ALTER TABLE gold.dim_customer ALTER COLUMN FirstName SET MASK governance.mask_pii;
CREATE OR REPLACE FUNCTION governance.branch_filter(branch_key INT)
  RETURNS BOOLEAN
  RETURN is_account_group_member('risk-analysts') OR branch_key = 1;
ALTER TABLE gold.fact_loan SET ROW FILTER governance.branch_filter ON (BranchKey);
ALTER TABLE gold.dim_customer ALTER COLUMN LastName SET TAGS ('pii' = 'name');
"""
TERRAFORM = """
resource "azurerm_storage_account" "lake" {
  name = "stlake"
}
resource "azurerm_key_vault" "this" {
  access_policy {
    object_id          = data.azuread_group.ops.object_id
    secret_permissions = ["Get", "List"]
  }
}
resource "azurerm_data_factory" "this" {
  identity { type = "SystemAssigned" }
}
resource "azurerm_role_assignment" "adf_lake" {
  scope                = azurerm_storage_account.lake.id
  role_definition_name = "Storage Blob Data Contributor"
  principal_id         = azurerm_data_factory.this.identity[0].principal_id
}
resource "azurerm_role_assignment" "owners" {
  scope                = data.azurerm_subscription.current.id
  role_definition_name = "Owner"
  principal_id         = var.platform_admins_object_id
}
resource "databricks_grants" "gold" {
  schema = "banking.gold"
  grant {
    principal  = "finance-readers"
    privileges = ["USE_SCHEMA", "SELECT"]
  }
}
resource "databricks_cluster" "shared" {
  cluster_name = "shared"
}
resource "databricks_permissions" "shared" {
  cluster_id = databricks_cluster.shared.id
  access_control {
    group_name       = "data-engineers"
    permission_level = "CAN_RESTART"
  }
}
"""
BICEP = """
resource storage 'Microsoft.Storage/storageAccounts@2023-01-01' = {
  name: 'stbicep'
}
resource synapse 'Microsoft.Synapse/workspaces@2021-06-01' = {
  name: 'syn'
}
resource synapseOnStorage 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(storage.id, synapse.id)
  scope: storage
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', 'ba92f5b4-2d11-453d-a403-e96b0029c9fe')
    principalId: synapse.identity.principalId
  }
}
"""
BUNDLE = """
bundle:
  name: lakehouse
permissions:
  - level: CAN_MANAGE
    group_name: platform-admins
targets:
  dev: {mode: development}
  prod: {mode: production}
resources:
  jobs:
    nightly:
      name: nightly-${bundle.target}
      job_clusters:
        - job_cluster_key: etl
          new_cluster: {spark_version: 15.4.x-scala2.12, node_type_id: Standard_D4ds_v5, data_security_mode: USER_ISOLATION}
        - job_cluster_key: legacy
          new_cluster: {spark_version: 13.3.x-scala2.12, node_type_id: Standard_D4ds_v5}
      tasks:
        - task_key: gold
          job_cluster_key: etl
          notebook_task: {notebook_path: ./pipelines/gold.py}
      permissions:
        - level: CAN_VIEW
          group_name: bi-analysts
"""


@pytest.fixture()
def cat(tmp_path):
    for rel, text in {"sql/uc_setup.sql": UC_SQL, "infra/main.tf": TERRAFORM, "infra/rbac.bicep": BICEP,
                      "databricks.yml": BUNDLE}.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text, encoding="utf-8")
    d = discover(tmp_path)
    assert any(line.startswith("Access:") for line in d.log)
    return d.catalog


def grants(cat, principal):
    pid = f"policy:role:{slug(principal)}"
    return {e.dst: e.properties["privileges"] for e in cat.edges_from(pid, EdgeKind.secures)}


def test_unity_catalog_sql(cat):
    assert grants(cat, "bi-analysts") == {"platform:uc/catalog/banking": ["USE CATALOG"],
                                          "platform:uc/schema/banking.gold": ["SELECT", "USE SCHEMA"],
                                          "platform:databricks-job/nightly": ["CAN VIEW"]}
    assert grants(cat, "risk-analysts") == {"table:banking.gold.fact_loan": ["SELECT"]}
    assert grants(cat, "data-engineers")["platform:uc/external-location/lake"] == ["READ FILES"]
    loc = cat.assets["platform:uc/external-location/lake"]
    assert [e.dst for e in cat.edges_from(loc.id, EdgeKind.depends_on)] == ["platform:uc/storage-credential/lake_cred"]
    assert cat.assets["platform:uc/storage-credential/lake_cred"].properties["identity"] == "AZURE_MANAGED_IDENTITY"
    mask = cat.assets["policy:governance.mask_pii"]
    assert mask.properties["groups"] == ["pii-readers"] and mask.properties["type"] == "masking"
    first = cat.assets["column:banking.gold.dim_customer.firstname"]
    assert "MASKED" in first.classification
    last = cat.assets["column:banking.gold.dim_customer.lastname"]
    assert "pii=name" in last.tags and "PII" in last.classification
    assert cat.assets["policy:governance.branch_filter"].properties["groups"] == ["risk-analysts"]
    # the schema contains its tables, the catalog its schemas: access is inherited
    assert "table:banking.gold.fact_loan" in {e.dst for e in cat.edges_from("platform:uc/schema/banking.gold", EdgeKind.contains)}


def test_infrastructure_as_code(cat):
    adf = cat.assets["policy:role:data_factory_managed_identity"]
    assert adf.name == "Data Factory (managed identity)" and adf.properties["principal_type"] == "managed identity"
    assert grants(cat, "Data Factory (managed identity)") == {"platform:tf/infra/azurerm_storage_account.lake": ["Storage Blob Data Contributor"]}
    assert grants(cat, "ops") == {"platform:tf/infra/azurerm_key_vault.this": ["secret Get", "secret List"]}
    owners = [r for r in cat.of_kind(AssetKind.policy) if r.name == "platform_admins_object_id (variable)"]
    assert owners and list(grants(cat, owners[0].name).values()) == [["Owner"]]
    assert grants(cat, "finance-readers") == {"platform:uc/schema/banking.gold": ["SELECT", "USE SCHEMA"]}
    assert grants(cat, "data-engineers")["platform:tf/infra/databricks_cluster.shared"] == ["CAN RESTART"]
    # Bicep: a built-in role given by id
    assert list(grants(cat, "synapse (managed identity)").values()) == [["Storage Blob Data Contributor"]]


def test_bundle(cat):
    job = cat.assets["platform:databricks-job/nightly"]
    assert job.properties["tasks"] == ["gold"] and job.properties["category"] == "data"
    etl = cat.assets["platform:databricks-cluster/nightly/etl"]
    assert etl.properties["data_security_mode"] == "USER_ISOLATION"
    assert grants(cat, "platform-admins") == {"platform:bundle/lakehouse": ["CAN MANAGE"]}
    assert cat.assets["platform:bundle/lakehouse"].properties["targets"] == ["dev", "prod"]


def test_who_can_access_a_table_with_inheritance_masks_and_filters(cat):
    a = security.who_can_access(cat, "gold.dim_customer")
    assert set(a["principals"]) == {"bi-analysts", "data-engineers", "finance-readers"}
    o = a["objects"][0]
    hows = {(g["principal"], g["how"]) for g in o["grants"]}
    assert ("bi-analysts", "inherited from schema") in hows and ("bi-analysts", "inherited from catalog") in hows
    assert all(g["evidence"] for g in o["grants"])
    mask = next(x for x in o["limits"] if x["policy"] == "mask_pii")
    assert mask["columns"] == ["firstname"] and mask["exempt_or_allowed_groups"] == ["pii-readers"]
    assert set(o["personal_data_columns"]) == {"firstname", "lastname"}


def test_access_of_a_principal(cat):
    bi = security.access_of(cat, "bi-analysts")["matches"][0]
    gold = next(r for r in bi["rights"] if r["on"].startswith("banking.gold"))
    assert "banking.gold.dim_customer" in gold["reaches_tables"]
    catalog_only = next(r for r in bi["rights"] if r["on"].startswith("banking (catalog)"))
    assert catalog_only["reaches_tables"] == []  # USE CATALOG alone reads nothing
    adf = security.access_of(cat, "Data Factory")["matches"][0]
    assert adf["identity_of"].startswith("Data Factory")
    pii = security.access_of(cat, "pii-readers")["matches"][0]
    assert pii["rights"] == [] and pii["named_in_policies"][0]["effect"] == "sees the masked columns in clear"
    assert not security.access_of(cat, "nobody")["found"]


def test_security_overview(cat):
    o = security.security_overview(cat)
    text = "\n".join(o["findings"])
    assert "ALL PRIVILEGES" in text and "Owner" in text
    assert "banking-lakehouse" not in text and "nightly / legacy: no Unity Catalog security mode" in text
    assert o["personal_data"] == {"columns": 2, "masked": 1, "unmasked": ["banking.gold.dim_customer.lastname"]}


SNOWFLAKE_TF = '''
locals {
  E      = upper(var.env)
  db     = "SHOP_${local.E}"
  roles  = ["LOADER", "READER"]
  schema_grants = {
    "LOADER-BRONZE" = { role = "LOADER", schema = "BRONZE", privs = ["USAGE", "CREATE TABLE"] }
    "READER-GOLD"   = { role = "READER", schema = "GOLD", privs = ["USAGE"] }
  }
}
resource "snowflake_account_role" "r" {
  for_each = toset(local.roles)
  name     = "${local.E}_${each.key}"
}
resource "snowflake_grant_privileges_to_account_role" "db_usage" {
  for_each          = toset(local.roles)
  account_role_name = snowflake_account_role.r[each.key].name
  privileges        = ["USAGE"]
  on_account_object {
    object_type = "DATABASE"
    object_name = local.db
  }
}
resource "snowflake_grant_privileges_to_account_role" "schema" {
  for_each          = local.schema_grants
  account_role_name = snowflake_account_role.r[each.value.role].name
  privileges        = each.value.privs
  on_schema {
    schema_name = "\\"${local.db}\\".\\"${each.value.schema}\\""
  }
}
resource "snowflake_grant_privileges_to_account_role" "future_reads" {
  account_role_name = snowflake_account_role.r["READER"].name
  privileges        = ["SELECT"]
  on_schema_object {
    future {
      object_type_plural = "TABLES"
      in_schema          = "\\"${local.db}\\".\\"GOLD\\""
    }
  }
}
resource "snowflake_grant_account_role" "reader_to_loader" {
  role_name        = snowflake_account_role.r["READER"].name
  parent_role_name = snowflake_account_role.r["LOADER"].name
}
'''


def test_snowflake_grants_written_with_loops_and_locals(tmp_path):
    """Roles and schemas come from locals and for_each; environments (var.env) are one model."""
    (tmp_path / "infra").mkdir()
    (tmp_path / "infra" / "snowflake.tf").write_text(SNOWFLAKE_TF, encoding="utf-8")
    (tmp_path / "models.sql").write_text("CREATE TABLE shop.gold.orders (order_id INT PRIMARY KEY);", encoding="utf-8")
    cat = discover(tmp_path).catalog
    assert grants(cat, "LOADER") == {"platform:uc/catalog/shop": ["USAGE"], "platform:uc/schema/shop.bronze": ["CREATE TABLE", "USAGE"]}
    assert grants(cat, "READER") == {"platform:uc/catalog/shop": ["USAGE"],
                                     "platform:uc/schema/shop.gold": ["SELECT (future tables)", "USAGE"]}
    assert cat.assets["platform:uc/catalog/shop"].properties["technology"] == "Snowflake"
    who = security.who_can_access(cat, "shop.gold.orders")
    hows = {(g["principal"], g["how"]) for g in who["objects"][0]["grants"]}
    assert ("READER", "inherited from schema") in hows
    assert ("LOADER", "inherited from schema, as member of READER") in hows  # LOADER holds READER
    assert security.access_of(cat, "LOADER")["matches"][0]["holds_roles"] == ["READER"]


def test_3d_view_names_the_engine_of_each_table(tmp_path):
    """Tables in Snowflake containers are Snowflake, in Unity Catalog ones Unity Catalog; ONTOGEN's own
    exports (Databricks metric views...) are not counted among the project's technologies."""
    from keystone import architecture
    from keystone.inference import infer
    (tmp_path / "infra").mkdir()
    (tmp_path / "infra" / "snowflake.tf").write_text(SNOWFLAKE_TF, encoding="utf-8")
    (tmp_path / "models.sql").write_text("CREATE TABLE shop.gold.orders (order_id INT PRIMARY KEY);", encoding="utf-8")
    (tmp_path / "uc.sql").write_text(UC_SQL, encoding="utf-8")
    d = discover(tmp_path)
    a = architecture.build(d.catalog, infer(d).ontology, [], ["databricks", "osi"], "x")
    service = {n["id"]: n.get("service") for n in a["nodes"]}
    assert service["table:shop.gold.orders"] == "Snowflake"
    assert service["table:banking.gold.fact_loan"] == "Unity Catalog"
    assert all("export" not in t["service"] for t in a["technologies"])
    assert d.catalog.assets["platform:uc/catalog/shop"].properties["technology"] == "Snowflake"
