"""Company home, domain hub, knowledge sources, document snippets, coverage, the guide."""
import io
import zipfile
from datetime import datetime, timezone

import pytest

from keystone import serving, usage
from keystone.discovery.documents import passages

from .conftest import SAMPLE

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

from keystone.app.server import create_app  # noqa: E402

BASE = "/api/projects/retail-lending"


@pytest.fixture()
def client(tmp_path):
    c = TestClient(create_app(tmp_path / "ws"))
    assert c.post("/api/projects", json={"name": "Retail Lending", "path": str(SAMPLE)}).status_code == 200
    return c


def test_markdown_passages_skip_code_tables_and_chores(tmp_path):
    doc = tmp_path / "wiki.md"
    doc.write_text("# Loans\n\nA loan is delinquent after 30 days past due, measured on the outstanding balance.\n\n"
                   "```sql\nselect 1 -- not knowledge\n```\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\nshort\n", encoding="utf-8")
    assert passages(doc) == [(3, "Loans", "A loan is delinquent after 30 days past due, measured on the outstanding balance.")]


def test_word_document_passages(tmp_path):
    w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    body = (f'<w:document xmlns:w="{w}"><w:body>'
            '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Succursales</w:t></w:r></w:p>'
            '<w:p><w:r><w:t>Chaque compte est géré par une seule succursale, même après une fermeture.</w:t></w:r></w:p>'
            '</w:body></w:document>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", body)
    path = tmp_path / "politique.docx"
    path.write_bytes(buf.getvalue())
    [(_, heading, text)] = passages(path)
    assert heading == "Succursales" and text.startswith("Chaque compte")


def test_snippets_reach_concepts_and_search(client):
    page = client.get(f"{BASE}/concepts/Loan").json()
    assert any(n["source"].startswith("docs/credit_risk_handbook.md") for n in page["notes"])
    snippets = client.get(f"{BASE}/hub/snippets").json()
    assert snippets and all(s["source"] for s in snippets)
    # a second discovery refreshes document snippets instead of piling them up
    assert client.post(f"{BASE}/rediscover").status_code == 200
    assert len(client.get(f"{BASE}/hub/snippets").json()) == len(snippets)


def test_search_knowledge_finds_document_passages():
    from keystone.discovery import discover
    from keystone.inference import infer
    ont = infer(discover(SAMPLE)).ontology
    found = serving.search(ont, "when is a loan delinquent")
    assert found[0]["kind"] == "note" and "30 days" in found[0]["text"]


def test_coverage_counts_needed_and_used():
    now = datetime(2026, 12, 17, 12, tzinfo=timezone.utc)
    events = [{"at": "2026-12-17T09:00:00+00:00", "status": "certified", "metric": "m", "concepts": ["A"]},
              {"at": "2026-12-17T10:00:00+00:00", "status": "gap", "concepts": ["A"]},
              {"at": "2026-12-16T10:00:00+00:00", "status": "derived", "concepts": ["B"]},
              {"at": "2026-12-16T11:00:00+00:00", "status": "gap", "concepts": []},
              {"at": "2026-10-01T10:00:00+00:00", "status": "certified", "metric": "m"}]  # outside 30 days
    cov = usage.coverage(events, 30, now)
    assert (cov["asked"], cov["needed"], cov["used"]) == (4, 3, 2)
    assert cov["series"][-1] == {"day": "2026-12-17", "asked": 2, "needed": 2, "used": 1} and len(cov["series"]) == 30


def test_home_hub_sources_and_description(client):
    client.post(f"{BASE}/ask", json={"question": "delinquency 30+ by product", "log_gap": False})
    client.post(f"{BASE}/ask", json={"question": "how many branches", "log_gap": False})
    home = client.get("/api/home").json()
    [d] = home["domains"]
    assert d["domain"] == "retail_lending" and d["questions"] == 2 and d["cited"] == 2 and not d["published"]
    assert home["coverage"]["used"] == 2 and home["contributors"]
    hub = client.get(f"{BASE}/hub").json()
    assert hub["spokes"]["concepts"] == 5 and hub["spokes"]["snippets"] >= 1 and hub["spokes"]["agents"] == 1
    assert hub["spokes"]["metric_views"] >= 1 and hub["coverage"]["asked"] == 2
    assert client.get(f"{BASE}/hub/nope").status_code == 404
    kinds = {k["kind"] for k in client.get(f"{BASE}/sources").json()["kinds"]}
    assert {"table", "column", "document"} <= kinds
    r = client.patch(f"{BASE}/description", json={"description": "Retail lending at Caisse Horizon.", "by": "ana"})
    assert r.json()["description"] == "Retail lending at Caisse Horizon."
    assert client.get(f"{BASE}/hub").json()["description"] == "Retail lending at Caisse Horizon."


def test_guide_in_both_languages(client):
    en, fr = client.get("/api/guide?lang=en").json()["markdown"], client.get("/api/guide?lang=fr").json()["markdown"]
    assert en.startswith("# How to use Keystone") and fr.startswith("# Guide d'utilisation")
    assert en.count("\n## ") == fr.count("\n## ")  # same sections
