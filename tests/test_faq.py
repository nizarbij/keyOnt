"""FAQ: questions people ask about the data, answered by people who know."""
import pytest

from keystone import editing, loader, serving

from .conftest import ROOT, SAMPLE

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

from keystone.app.server import create_app  # noqa: E402

BASE = "/api/projects/retail-lending"
CHURN = "How do we measure customer churn?"


@pytest.fixture()
def client(tmp_path):
    c = TestClient(create_app(tmp_path / "ws"))
    assert c.post("/api/projects", json={"name": "Retail Lending", "path": str(SAMPLE)}).status_code == 200
    return c


def test_answer_a_gap_certify_and_find_it(client):
    assert client.post(f"{BASE}/ask", json={"question": CHURN}).json()["status"] == "gap"
    assert [g["question"] for g in client.get(f"{BASE}/faq").json()["gaps"]] == [CHURN]
    r = client.post(f"{BASE}/faq", json={
        "question": {"en": CHURN, "fr": "Comment mesure-t-on l'attrition des clients ?"},
        "answer": {"en": "Not governed yet: the retention team counts closed accounts over 12 months.",
                   "fr": "Pas encore gouverné : l'équipe rétention compte les comptes fermés sur 12 mois."},
        "about": ["concept:Customer"], "gap": CHURN, "by": "ana"})
    assert r.status_code == 200 and r.json()["status"] == "draft"
    faq = client.get(f"{BASE}/faq").json()
    assert faq["gaps"] == [] and faq["entries"][0]["author"] == "ana"
    r = client.post(f"{BASE}/faq", json={**{k: faq["entries"][0][k] for k in ("id", "question", "answer", "about")},
                                         "certify": True, "by": "head of credit"})
    assert r.json()["status"] == "certified"
    assert client.get(f"{BASE}/faq").json()["entries"][0]["author"] == "ana"  # the first author stays
    actions = [a["action"] for a in client.get(f"{BASE}/audit").json()]
    assert "write FAQ" in actions and "certify FAQ" in actions


def test_faq_needs_question_and_answer(client):
    r = client.post(f"{BASE}/faq", json={"question": {"en": "Why?"}, "answer": {"en": "  "}})
    assert r.status_code == 400 and "question and an answer" in r.json()["detail"]


def test_faq_in_search_describe_and_rename():
    ont = loader.load(ROOT / "examples" / "retail_lending.yaml")
    edit = editing.put(ont, "faq", None, {"question": {"fr": "Qu'est-ce qu'une succursale fermée ?"},
                                          "answer": {"fr": "Une succursale dont les comptes ont été transférés."},
                                          "about": ["concept:Branch"]})
    ont = edit.ontology
    assert edit.key == "faq/Qu'est-ce qu'une succursale fermée ?"
    found = serving.search(ont, "succursale fermée")
    assert found[0]["kind"] == "faq" and found[0]["lang"] == "fr"
    assert serving.describe(ont, "Branch")["faq"][0]["answer"]["fr"].startswith("Une succursale")
    renamed = editing.put(ont, "concepts", "Branch", editing.get(ont, "concepts", "Branch"), new_id="Agency").ontology
    assert renamed.faq[0].about == ["concept:Agency"] and not [w for w in renamed.lint() if "FAQ" in w]


def test_rediscovery_keeps_the_faq(client):
    client.post(f"{BASE}/faq", json={"question": {"en": "Who owns branch data?"}, "answer": {"en": "Retail operations."}})
    assert client.post(f"{BASE}/rediscover").status_code == 200
    assert [f["question"]["en"] for f in client.get(f"{BASE}/faq").json()["entries"]] == ["Who owns branch data?"]
    r = client.delete(f"{BASE}/item", params={"section": "faq", "id": "Who owns branch data?"})
    assert r.status_code == 200 and client.get(f"{BASE}/faq").json()["entries"] == []
