"""Discovery reads business metadata in CSV, TSV, Excel, JSON, JSON Lines and YAML."""
import pytest

from keystone.catalog import EdgeKind
from keystone.discovery import discover
from keystone.discovery.tabular import RecordSet, classify, records
from keystone.inference import infer

from .conftest import FIXTURES

F = FIXTURES / "formats"
pytest.importorskip("openpyxl")


@pytest.fixture(scope="module")
def found():
    return discover(F)


def test_every_format_is_read(found):
    log = "\n".join(found.log)
    for expected in ("Column inventory inventory.csv: 8 columns", "Lineage mapping lineage.tsv: 2 links",
                     "Lineage mapping dictionnaire.xlsx#Lineage: 1 links", "dictionnaire.xlsx#Dictionnaire: 3 terms",
                     "terms.yaml: 2 terms", "columns.json#glossary#terms: 2 terms", "queries.jsonl: 47 queries"):
        assert expected in log
    assert "corrupt.xlsx: unreadable" in log                      # reported, not fatal
    assert "package.json" not in log and "bad.json" not in log and "schema.yml" not in log
    assert "ci.yml" not in log and "term:env" not in found.catalog.assets           # tooling folders skipped


def test_inventory_semicolons_and_required_flag(found):
    c = found.catalog
    col = c.assets["column:lending.gold.dim_client.client_id"]
    assert col.data_type == "string" and col.properties["nullable"] is False     # required: yes
    assert c.assets["column:lending.gold.dim_client.segment"].properties["nullable"] is True


def test_lineage_sheets_table_and_column_level(found):
    c = found.catalog
    assert c.edges_from("column:lending.gold.dim_account.balance", EdgeKind.derives_from)[0].dst == \
        "column:lending.bronze.core_accounts.bal"
    detail = c.edges_from("table:lending.gold.dim_account", EdgeKind.derives_from)[0].evidence[0].detail
    assert "trim + upper" in detail


def test_glossaries_in_yaml_json_and_french_excel(found):
    c = found.catalog
    assert c.assets["term:customer"].properties["synonyms"] == ["client", "membre"]        # YAML map
    assert "PII" in c.assets["column:lending.gold.dim_client.birth_date"].classification    # JSON pii: Yes
    assert c.assets["column:lending.gold.dim_account.balance"].properties["unit"] == "CAD"
    seg = c.assets["column:lending.gold.dim_client.segment"]                               # French Excel
    assert seg.properties["label_fr"] == "Segment" and seg.classification == ["Interne"]
    assert c.assets["column:lending.gold.dim_account.client_id"].classification == ["Confidentiel"]
    assert c.assets["term:client"].evidence[0].source.endswith("dictionnaire.xlsx#Dictionnaire")
    assert c.assets["term:client"].evidence[0].line == 4                                   # title rows counted


def test_query_log_jsonl(found):
    joins = found.catalog.edges_of(EdgeKind.joins_with)
    assert joins and joins[0].properties["count"] == 40


def test_ontology_from_business_files_only(found):
    o = infer(found).ontology
    assert set(o.concepts) == {"Customer", "Account"}
    assert o.concepts["Customer"].definition.startswith("A person or business")
    assert [(r.from_, r.to) for r in o.relationships] == [("Account", "Customer")]


@pytest.mark.parametrize("headers,kind", [
    (["Table", "Column", "Description"], "glossary"),
    (["Nom de la table", "Colonne", "Définition"], "glossary"),
    (["term", "owner"], "glossary"),
    (["table_name", "column_name", "data_type"], "inventory"),
    (["Source table", "Target table"], "lineage"),
    (["statement_text", "count"], "query_history"),
    (["name", "version", "dependencies"], None),
])
def test_classify(headers, kind):
    row = {h: "SELECT 1" if h == "statement_text" else "v" for h in headers}
    assert classify(RecordSet("x", [row])) == kind


def test_a_statement_column_without_sql_is_not_a_query_log():
    # A finance dimension: 'statement' is Assets / Liabilities, not a SQL statement.
    rows = [{"series_code": "A_CASH", "statement": "Assets", "unit": "SAR mn"},
            {"series_code": "L_DEP", "statement": "Liabilities", "unit": "SAR mn"}]
    assert classify(RecordSet("dim_series.csv", rows)) is None


def test_csv_delimiters(tmp_path):
    for sep in (",", ";", "\t", "|"):
        p = tmp_path / "d.csv"
        p.write_text(sep.join(["table", "definition"]) + "\n" + sep.join(["t1", "a b"]) + "\n", encoding="utf-8")
        rs = next(records(p))
        assert rs.rows == [{"table": "t1", "definition": "a b"}]
