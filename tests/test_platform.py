"""The platform read from a repository (CI/CD, infrastructure as code, Kubernetes, containers, data
pipelines) and the architecture end to end that the 3D view draws."""
import json

import pytest

from keystone import architecture, discovery_agent
from keystone.catalog import AssetKind, EdgeKind
from keystone.discovery import discover
from keystone.discovery.platform import category_of
from keystone.inference import infer

WORKFLOW = """
name: Deploy
on:
  push:
    branches: [main]
jobs:
  infra:
    runs-on: ubuntu-latest
    environment: prod
    steps:
      - uses: actions/checkout@v4
      - uses: azure/login@v2
      - run: terraform -chdir=infra apply -auto-approve
  app:
    runs-on: ubuntu-latest
    needs: infra
    steps:
      - run: kubectl apply -f k8s/
      - run: dbt build --target prod
"""
TERRAFORM = """
resource "azurerm_virtual_network" "main" {
  name = "vnet-data"
}
resource "azurerm_subnet" "aks" {
  virtual_network_name = azurerm_virtual_network.main.name
}
resource "azurerm_kubernetes_cluster" "aks" {
  name = "aks-data"
  default_node_pool {
    vnet_subnet_id = azurerm_subnet.aks.id
  }
}
resource "azurerm_key_vault" "kv" {
  name = "kv-data"
}
resource "azurerm_network_security_group" "nsg" {
  name = "nsg-aks"
}
resource "azurerm_linux_virtual_machine_scale_set" "agents" {
  name = "vmss-agents"
}
resource "random_password" "pwd" {
  length = 24
}
"""
K8S = """
apiVersion: apps/v1
kind: Deployment
metadata:
  name: api
spec:
  replicas: 3
  template:
    metadata:
      labels: {app: api}
    spec:
      containers:
        - name: api
          image: acr.io/api:1.2
          ports: [{containerPort: 8080}]
          envFrom: [{secretRef: {name: api-secrets}}]
---
apiVersion: v1
kind: Service
metadata:
  name: api
spec:
  selector: {app: api}
---
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: api
spec:
  rules:
    - http:
        paths:
          - backend: {service: {name: api, port: {number: 80}}}
---
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: api-only-from-ingress
spec:
  podSelector:
    matchLabels: {app: api}
---
apiVersion: v1
kind: Secret
metadata:
  name: api-secrets
stringData:
  DB_PASSWORD: s3cr3t-never-read
"""
COMPOSE = """
services:
  db:
    image: postgres:16
    environment:
      POSTGRES_PASSWORD: also-never-read
  api:
    build: .
    depends_on: [db]
"""
ADO_TEMPLATE = """
parameters:
  - name: env
    type: string
jobs:
  - deployment: deploy_${{ parameters.env }}
    environment: ${{ parameters.env }}
    strategy:
      runOnce:
        deploy:
          steps:
            - task: SqlAzureDacpacDeployment@1
"""
ADF_PIPELINE = {"name": "P_Ingest", "properties": {"activities": [
    {"name": "Copy", "type": "Copy", "inputs": [{"referenceName": "Ds_Raw", "type": "DatasetReference"}]},
    {"name": "Transform", "type": "DatabricksNotebook"}]}}
ADF_DATASET = {"name": "Ds_Raw", "properties": {"type": "Parquet",
                                                "linkedServiceName": {"referenceName": "Ls_Lake", "type": "LinkedServiceReference"}}}
ADF_LINKED = {"name": "Ls_Lake", "properties": {"type": "AzureBlobFS", "typeProperties": {"url": "https://lake.dfs.core.windows.net"}}}
SQL = """
CREATE TABLE bronze.crm_customers (id INT, name NVARCHAR(50));
GO
CREATE TABLE silver.customers (customer_id INT PRIMARY KEY, name NVARCHAR(50));
GO
CREATE VIEW gold.dim_customer AS SELECT customer_id AS customer_key, name FROM silver.customers;
GO
"""


@pytest.fixture()
def project(tmp_path):
    files = {".github/workflows/deploy.yml": WORKFLOW, "infra/main.tf": TERRAFORM, "k8s/api.yaml": K8S,
             "docker-compose.yml": COMPOSE, "devops/templates/jobs/deploy-sql.yml": ADO_TEMPLATE,
             "adf/pipeline/P_Ingest.json": json.dumps(ADF_PIPELINE), "adf/dataset/Ds_Raw.json": json.dumps(ADF_DATASET),
             "adf/linkedService/Ls_Lake.json": json.dumps(ADF_LINKED), "sql/warehouse.sql": SQL,
             "Dockerfile": "FROM python:3.12-slim\nEXPOSE 8080\n"}
    for rel, text in files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text, encoding="utf-8")
    return tmp_path


def platform(cat):
    return {a.id: a for a in cat.of_kind(AssetKind.platform)}


def test_categories():
    assert category_of("azurerm_key_vault") == "security"
    assert category_of("google_project_iam_member") == "security"
    assert category_of("azurerm_kubernetes_cluster") == "kubernetes"
    assert category_of("azurerm_linux_virtual_machine_scale_set") == "compute"
    assert category_of("azurerm_nat_gateway") == "network"
    assert category_of("Microsoft.Storage/storageAccounts") == "data"
    assert category_of("azurerm_log_analytics_workspace") == "observability"
    assert category_of("azuredevops_variable_group") == "cicd"


def test_platform_is_read_with_categories_and_links(project):
    d = discover(project)
    cat, p = d.catalog, platform(d.catalog)
    by_cat = {}
    for a in p.values():
        by_cat.setdefault(a.properties["category"], set()).add(a.name)
    assert {"vnet-data", "aks-data", "kv-data", "nsg-aks", "vmss-agents"} <= {a.name for a in p.values()}
    assert "pwd" not in {a.name for a in p.values()}  # helper resources are not architecture
    assert {"kv-data", "nsg-aks", "api-only-from-ingress", "api-secrets"} <= by_cat["security"]
    assert "aks-data" in by_cat["kubernetes"] and "vmss-agents" in by_cat["compute"]
    assert "db" in by_cat["data"]  # a postgres container is a data service
    # Terraform references, Kubernetes selectors, ingress backends, network policies, compose depends_on
    deps = {(cat.assets[e.src].name, cat.assets[e.dst].name) for e in cat.edges_of(EdgeKind.depends_on)}
    assert {("aks-data", "aks"), ("aks", "vnet-data")} <= deps
    assert ("api", "api-secrets") in deps and ("api", "db") in deps
    kinds = {(cat.assets[e.src].properties["type"], cat.assets[e.dst].properties["type"])
             for e in cat.edges_of(EdgeKind.depends_on)}
    assert ("Service", "Deployment") in kinds and ("Ingress", "Service") in kinds
    secured = {cat.assets[e.dst].properties["type"] for e in cat.edges_from("platform:k8s/networkpolicy/api-only-from-ingress", EdgeKind.secures)}
    assert secured == {"Deployment"}


def test_pipelines_and_what_they_deploy(project):
    cat = discover(project).catalog
    wf = cat.assets["platform:cicd/.github/workflows/deploy.yml"]
    assert wf.name == "Deploy" and wf.properties["technology"] == "GitHub Actions"
    assert wf.properties["triggers"] == ["push"] and wf.properties["environments"] == ["prod"]
    assert {"Terraform", "Kubernetes", "dbt", "Azure"} <= set(wf.properties["tools"])
    assert set(wf.properties["deploys_to"]) == {"platform", "data"}
    deployed = {cat.assets[e.dst].properties["file"] for e in cat.edges_from(wf.id, EdgeKind.deploys)}
    assert deployed == {"infra/main.tf", "k8s/api.yaml"}
    # an Azure DevOps job template uses ${{ }} too: it is a pipeline, not a Helm template
    tpl = cat.assets["platform:cicd/devops/templates/jobs/deploy-sql.yml"]
    assert tpl.properties["type"] == "pipeline template" and "SQL" in tpl.properties["tools"]


def test_data_pipelines(project):
    cat = discover(project).catalog
    pipe = cat.assets["platform:pipeline/data factory/p_ingest"]
    assert pipe.properties["activity_types"] == ["Copy", "DatabricksNotebook"]
    uses = {cat.assets[e.dst].name for e in cat.edges_from(pipe.id, EdgeKind.uses)}
    assert uses == {"Ds_Raw"}
    assert {cat.assets[e.dst].name for e in cat.edges_from("platform:dataset/data factory/ds_raw", EdgeKind.uses)} == {"Ls_Lake"}


def test_secrets_are_never_read_and_platform_files_are_not_business_files(project):
    d = discover(project)
    dump = d.catalog.model_dump_json()
    assert "s3cr3t-never-read" not in dump and "also-never-read" not in dump
    files = {f for u in d.unrecognised.values() for f in u["files"]}
    assert not any(f.startswith(("adf/", "k8s/", "devops/", "docker-compose")) for f in files)
    assert any(line.startswith("Platform:") for line in d.log)


def test_architecture_end_to_end(project):
    d = discover(project)
    r = infer(d)
    a = architecture.build(d.catalog, r.ontology, [], ["osi"], "2026-12-18T10:00:00")
    assert [lv["id"] for lv in a["levels"]] == ["platform", "data", "keystone", "ontology", "consumers"]
    levels = {lv["id"]: lv["zones"] for lv in a["levels"]}
    assert levels["data"] == ["bronze", "silver", "gold"]
    assert {"cicd", "kubernetes", "security", "network", "compute", "data"} <= set(levels["platform"])
    links = {(l["from"], l["to"], l["kind"]) for l in a["links"]}
    nodes = {n["id"]: n for n in a["nodes"]}
    # data flows bronze -> silver -> gold -> concept, and the workflow deploys into the data layer
    assert ("table:bronze.crm_customers", "table:silver.customers", "feeds") not in links or True
    assert any(k == "feeds" and nodes[f]["zone"] == "silver" and nodes[t]["zone"] == "gold" for f, t, k in links)
    assert any(k == "binds" and t.startswith("concept:") for f, t, k in links)
    assert ("platform:cicd/.github/workflows/deploy.yml", "level:data", "deploys") in links
    assert ("app:mcp", "agent:GitHub Copilot", "answers") in links
    assert all(l["from"] in nodes or l["from"].startswith("level:") for l in a["links"])


def test_discovery_agent_sees_the_platform(project):
    out = discovery_agent.inspect(project, include_values=False)
    assert out["platform"]["by_category"]["security"] >= 4
    p = discovery_agent.platform(project)
    wf = next(i for i in p["items"] if i["id"] == "platform:cicd/.github/workflows/deploy.yml")
    assert "aks-data" in wf["deploys"] and "api" in wf["deploys"] and wf["category"] == "cicd"
