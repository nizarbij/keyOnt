"""Discovery agent: house file layouts are reported, mapped once (by Copilot through MCP, or by hand),
then read by code."""
import json

import pytest

from keystone import discovery_agent
from keystone.catalog import AssetKind, EdgeKind
from keystone.discovery import discover
from keystone.discovery import layouts as L

GOLD_SQL = """
CREATE TABLE lake.gold.dim_client (client_id INT NOT NULL PRIMARY KEY, nom VARCHAR(100), courriel VARCHAR(200));
CREATE TABLE lake.gold.fct_pret (pret_id INT NOT NULL PRIMARY KEY, client_id INT, solde DECIMAL(18,2));
"""
INGESTION = {"pipelines": [
    {"name": "crm_clients", "source_system": "CRM", "source_object": "crm.dbo.clients",
     "landing": "lake.gold.dim_client", "schedule": "0 2 * * *"},
    {"name": "core_loans", "source_system": "Core banking", "source_object": "core.dbo.loans",
     "landing": "lake.gold.fct_pret", "schedule": "0 3 * * *"},
]}
RBAC = "groupe_securite;objet_donnees;niveau\nGRP-RISQUE-LECTURE;lake.gold;SELECT\nGRP-CRM;lake.gold.dim_client;SELECT\n"
CLASSIFICATION = ("Table physique;Champ physique;Niveau de sensibilité\n"
                  "lake.gold.dim_client;courriel;Personnel\nlake.gold.dim_client;nom;Personnel\n")
CONFIG = "settings:\n  - {key: retries, value: 3}\n  - {key: timeout_s, value: 30}\n"


@pytest.fixture()
def project(tmp_path):
    (tmp_path / "sql").mkdir()
    (tmp_path / "sql" / "gold.sql").write_text(GOLD_SQL, encoding="utf-8")
    (tmp_path / "ingestion").mkdir()
    (tmp_path / "ingestion" / "sources.json").write_text(json.dumps(INGESTION), encoding="utf-8")
    (tmp_path / "security").mkdir()
    (tmp_path / "security" / "rbac.csv").write_text(RBAC, encoding="utf-8")
    (tmp_path / "classification.csv").write_text(CLASSIFICATION, encoding="utf-8")
    (tmp_path / "config.yaml").write_text(CONFIG, encoding="utf-8")
    return tmp_path


def layout_of(found, file):
    return next(u for u in found["unrecognised"] if any(f.startswith(file) for f in u["files"]))


def test_house_layouts_are_reported_with_names_and_short_samples_not_code(project):
    found = discovery_agent.inspect(project)
    files = sorted(f for u in found["unrecognised"] for f in u["files"])
    assert files == ["classification.csv", "config.yaml#settings", "ingestion/sources.json#pipelines",
                     "security/rbac.csv"]
    assert "CREATE TABLE" not in json.dumps(found["unrecognised"])  # the agent never gets code
    assert layout_of(found, "ingestion")["samples"][0]["source_object"] == "crm.dbo.clients"
    assert "samples" not in discovery_agent.inspect(project, include_values=False)["unrecognised"][0]
    assert any("not recognised" in line for line in found["discovery_log"])


def test_map_layouts_then_discovery_reads_them_by_code(project):
    found = discovery_agent.inspect(project)
    sig = {f: layout_of(found, f)["signature"] for f in ("ingestion", "security", "classification", "config")}

    r = discovery_agent.map_layout(project, sig["ingestion"], "lineage",
                                   {"source_table": "source_object", "target_table": "landing",
                                    "transformation": "name"}, note="ingestion pipelines")
    assert r["saved"] and r["yield"] == 2
    r = discovery_agent.map_layout(project, sig["security"], "access",
                                   {"role": "groupe_securite", "table": "objet_donnees", "privilege": "niveau"})
    assert r["saved"] and r["yield"] == 2
    r = discovery_agent.map_layout(project, sig["classification"], "glossary",
                                   {"table": "Table physique", "column": "Champ physique",
                                    "classification": "Niveau de sensibilité"})
    assert r["saved"] and r["yield"] >= 1
    assert discovery_agent.map_layout(project, sig["config"], "ignore", {})["saved"]
    assert set(L.load(project)) == set(sig.values())

    d = discover(project)  # from now on: code only, no agent
    assert d.unrecognised == {} and any("Project layouts" in line for line in d.log)
    cat = d.catalog
    assert {e.src for e in cat.edges_of(EdgeKind.derives_from)} >= {"table:lake.gold.dim_client", "table:lake.gold.fct_pret"}
    risk = cat.assets["policy:role:grp_risque_lecture"]
    assert {e.dst for e in cat.edges_from(risk.id, EdgeKind.secures)} == {"table:lake.gold.dim_client",
                                                                           "table:lake.gold.fct_pret"}
    assert risk.properties["privileges"] == ["SELECT"] and len(cat.of_kind(AssetKind.policy)) == 2
    assert "PII" in cat.assets["column:lake.gold.dim_client.courriel"].classification


def test_wrong_or_invalid_mappings_are_not_saved(project):
    found = discovery_agent.inspect(project)
    sig = layout_of(found, "ingestion")["signature"]
    wrong = discovery_agent.map_layout(project, sig, "lineage", {"source_table": "schedule", "target_table": "name"})
    assert not wrong["saved"] and wrong["yield"] == 0 and "fully qualified" in wrong["why"]
    with pytest.raises(ValueError, match="not fields of this layout"):
        discovery_agent.map_layout(project, sig, "lineage", {"source_table": "src", "target_table": "landing"})
    with pytest.raises(ValueError, match="required field"):
        discovery_agent.map_layout(project, sig, "lineage", {"source_table": "source_object"})
    with pytest.raises(ValueError, match="no unrecognised layout"):
        discovery_agent.map_layout(project, "0000000000", "ignore", {})
    assert not (project / L.FILE).exists()


def test_standard_access_headers_need_no_mapping(tmp_path):
    (tmp_path / "gold.sql").write_text(GOLD_SQL, encoding="utf-8")
    (tmp_path / "grants.csv").write_text("role,table,privilege\nanalysts,lake.gold.fct_pret,SELECT\n", encoding="utf-8")
    d = discover(tmp_path)
    assert d.unrecognised == {} and "policy:role:analysts" in d.catalog.assets


def test_excel_csv_in_windows_encoding_keeps_accents(tmp_path):
    (tmp_path / "classification.csv").write_bytes(CLASSIFICATION.encode("cp1252"))
    [u] = discovery_agent.inspect(tmp_path)["unrecognised"]
    assert "Niveau de sensibilité" in u["headers"]
