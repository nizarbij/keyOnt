"""Regenerate tests/fixtures/formats: business metadata in every file format a customer hands over.

Run: python tests/fixtures/make_formats.py (needs openpyxl for the Excel workbook).
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent / "formats"

TEXT = {
    # Schema export, semicolon-delimited, with an inverted 'required' flag.
    "exports/inventory.csv": (
        "table;column;data_type;required\n"
        "lending.gold.dim_client;client_id;string;yes\n"
        "lending.gold.dim_client;segment;string;no\n"
        "lending.gold.dim_client;birth_date;date;no\n"
        "lending.gold.dim_account;account_id;string;yes\n"
        "lending.gold.dim_account;client_id;string;yes\n"
        "lending.gold.dim_account;balance;decimal(18,2);no\n"
        "lending.bronze.core_accounts;acct_no;string;yes\n"
        "lending.bronze.core_accounts;bal;decimal(18,2);no\n"),
    # ETL specification, tab-separated.
    "specs/lineage.tsv": (
        "source_table\tsource_column\ttarget_table\ttarget_column\ttransformation\n"
        "lending.bronze.core_accounts\tacct_no\tlending.gold.dim_account\taccount_id\ttrim + upper\n"
        "lending.bronze.core_accounts\tbal\tlending.gold.dim_account\tbalance\tcast to decimal\n"),
    # Glossary as YAML, keyed by term.
    "glossary/terms.yaml": (
        "Customer:\n  definition: A person or business holding a product.\n  synonyms: [client, membre]\n"
        "  owner: Head of retail\n  table: dim_client\n"
        "Account:\n  definition: A contract under which the bank holds funds.\n  table: dim_account\n"),
    # Glossary as nested JSON.
    "glossary/columns.json": json.dumps({"glossary": {"version": 3, "terms": [
        {"table": "dim_client", "column": "birth_date", "description": "Date of birth", "pii": "Yes"},
        {"table": "dim_account", "column": "balance", "description": "Current balance", "unit": "CAD",
         "label_fr": "Solde"}]}}, indent=1),
    # Query log as JSON Lines.
    "logs/queries.jsonl": "\n".join(json.dumps(r) for r in [
        {"query_text": "SELECT * FROM lending.gold.dim_account a JOIN lending.gold.dim_client c "
                       "ON a.client_id = c.client_id", "executions": 40},
        {"query_text": "SELECT count(*) FROM lending.gold.dim_client", "executions": 7}]),
    # Must be ignored: a dbt YAML, tooling JSON, invalid JSON.
    "dbt/models/schema.yml": "version: 2\nmodels:\n  - name: other\n    description: not a glossary\n",
    "package.json": json.dumps({"name": "x", "dependencies": {"a": "1"}}),
    "broken/bad.json": "{not json",
    # A CI workflow whose inputs look like a glossary (table + description): must be ignored.
    ".github/workflows/ci.yml": ("on:\n  workflow_dispatch:\n    inputs:\n      env:\n        table: prod\n"
                                 "        description: Target environment\n      region:\n        table: x\n"
                                 "        description: Region\n"),
}


def main() -> None:
    for rel, text in TEXT.items():
        path = ROOT / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    (ROOT / "broken" / "corrupt.xlsx").write_bytes(b"not a zip file at all")

    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Dictionnaire"
    ws.append(["Dictionnaire de données - Prêts"])          # title row above the table
    ws.append([])
    ws.append(["Nom de la table", "Colonne", "Terme métier", "Définition", "Libellé FR", "Sensibilité",
               "Propriétaire"])
    ws.append(["dim_client", None, "Client", "Personne ou entreprise détenant un produit.", "Client", None,
               "Direction crédit"])
    ws.append(["dim_client", "segment", None, "Segment de marché", "Segment", "Interne", None])
    ws.append(["dim_account", "client_id", None, "Titulaire principal", "Titulaire", "Confidentiel", None])
    lineage = wb.create_sheet("Lineage")
    lineage.append(["Source table", "Target table", "Rule"])
    lineage.append(["lending.gold.dim_account", "lending.gold.dim_client", "derive client from owner"])
    notes = wb.create_sheet("Notes")
    notes.append(["Free text, not a table"])
    wb.save(ROOT / "glossary" / "dictionnaire.xlsx")


if __name__ == "__main__":
    main()
