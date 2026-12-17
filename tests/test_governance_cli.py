from keystone import governance, loader
from keystone.catalog import Catalog, EdgeKind
from keystone.cli import main

from .conftest import REFERENCE, SAMPLE


def test_assessment_on_sample(catalog, draft):
    a = governance.assess(catalog, draft)
    assert a.stats["Tables"] == "13 (bronze 6, silver 2, gold 5)"
    found = {(f.category, f.asset) for f in a.findings}
    assert ("classification", "lending.silver.crm_customer.email") in found
    assert ("binding health", "LendingKPIs.Active Customers") in found
    assert ("ownership", "lending.silver.crm_customer") in found
    assert ("definitions", "metric active_customers") in found
    assert a.findings[0].severity == "high"
    assert "| high |" in governance.to_markdown(a)


def test_pii_classification_follows_lineage():
    c = Catalog()
    c.add_column("db.raw.people", "national_id", "uc", classification=["PII"], tags=["pii"])
    c.add_column("db.gold.people", "nid_token", "uc")
    c.link("column:db.gold.people.nid_token", "column:db.raw.people.national_id", EdgeKind.derives_from)
    msgs = [(f.asset, f.message) for f in governance.assess(c).findings if f.category == "classification"]
    assert ("db.gold.people.nid_token", "derived from personal data db.raw.people.national_id but not classified") in msgs


def test_cli_end_to_end(tmp_path, capsys):
    draft, cat, rep = tmp_path / "draft.yaml", tmp_path / "catalog.json", tmp_path / "gov.md"
    assert main(["discover", str(SAMPLE), "-o", str(draft), "--catalog", str(cat), "--report", str(rep)]) == 0
    out = capsys.readouterr().out
    assert "5 concepts, 4 relationships, 3 metrics (1 in conflict)" in out
    assert main(["validate", str(draft)]) == 0
    assert main(["golden", str(draft)]) == 1                     # drafts and a conflict: CI fails
    assert main(["review", str(draft), "--resolve", "active_customers", "--pick", "0"]) == 0
    assert main(["review", str(draft), "--certify-above", "0.75"]) == 0
    assert main(["golden", str(draft)]) == 0
    assert main(["compile", str(draft), "--target", "databricks", "-o", str(tmp_path / "out")]) == 0
    assert (tmp_path / "out" / "metric_views" / "retail_lending_loan_metrics.sql").exists()
    capsys.readouterr()
    assert main(["lineage", str(cat), "core_loans", "--down"]) == 0
    assert "measure:LendingKPIs.Delinquency 30+" in capsys.readouterr().out
    assert main(["ask", str(draft), "What is the customer churn rate?", "--log-gap"]) == 0
    assert loader.load(draft).gaps[0].question == "What is the customer churn rate?"


def test_cli_validate_rejects_bad_file(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text(REFERENCE.read_text(encoding="utf-8").replace("base: Loan", "base: Ghost"), encoding="utf-8")
    assert main(["validate", str(bad)]) == 1


def test_systemic_findings_are_collapsed():
    findings = [governance.Finding("medium", "ownership", f"db.s.t{i}", "no business owner") for i in range(40)]
    findings.append(governance.Finding("high", "classification", "db.s.t.email", "untagged"))
    out = governance.summarized(findings)
    assert len(out) == 2 and out[1].asset == "40 assets" and "systemic" in out[1].message
