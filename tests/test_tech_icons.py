"""Every icon the technology rules name exists in the vendored set, and services map as expected."""
import json
from pathlib import Path

from keystone.tech import RULES, SOURCES, icon_of, icon_of_source

INDEX = json.loads((Path(__file__).parents[1] / "src/keystone/app/static/vendor/tech/index.json").read_text(encoding="utf-8"))


def test_every_rule_points_to_a_vendored_icon():
    keys = [k for _, k, _ in RULES] + [k for k, _ in SOURCES.values()]
    assert [k for k in keys if ":" in k and k not in INDEX] == []
    for entry in INDEX.values():
        assert (Path(__file__).parents[1] / "src/keystone/app/static/vendor/tech" / entry["file"]).exists()


def test_services():
    assert icon_of("Terraform", "azurerm_databricks_workspace", "this") == ("azure:azure-databricks", "Azure Databricks")
    assert icon_of("Terraform", "azurerm_key_vault", "kv")[1] == "Azure Key Vault"
    assert icon_of("Bicep", "Microsoft.DataFactory/factories", "adf")[1] == "Azure Data Factory"
    assert icon_of("Terraform", "aws_s3_bucket", "lake")[0] == "aws:amazon-simple-storage-service"
    assert icon_of("Terraform", "google_bigquery_dataset", "dw")[0] == "gcp:bigquery"
    assert icon_of("Kubernetes", "Deployment", "db", "postgres:16")[1] == "PostgreSQL"
    assert icon_of("Kubernetes", "Deployment", "api", "acr.io/api:1")[1] == "Kubernetes"
    assert icon_of("GitHub Actions", "pipeline", "ci")[1] == "GitHub Actions"
    assert icon_of(None, None, "GitHub Copilot")[0] == "brand:githubcopilot"
    assert icon_of_source(["dbt"]) == ("dbt", "dbt")  # no vendored logo: drawn as a lettered tile
    assert icon_of_source([], "table:powerbi.sales.orders")[1] == "Power BI"
