"""Editing any item, the whole file, and keeping people's edits on rediscovery."""
import pytest

from keystone import editing, loader

from .conftest import ROOT, SAMPLE

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

from keystone.app.server import create_app  # noqa: E402

BASE = "/api/projects/retail-lending"


@pytest.fixture()
def ont():
    return loader.load(ROOT / "examples" / "retail_lending.yaml")


@pytest.fixture()
def client(tmp_path):
    c = TestClient(create_app(tmp_path / "ws"))
    assert c.post("/api/projects", json={"name": "Retail Lending", "path": str(SAMPLE)}).status_code == 200
    return c


def test_every_section_round_trips(ont):
    for key, data in editing.items(ont).items():
        section, _, item_id = key.partition("/")
        assert editing.put(ont, section, item_id, editing.parse_yaml(editing.to_yaml(data))).ontology == ont, key


def test_rename_concept_follows_references(ont):
    edit = editing.put(ont, "concepts", "Customer", editing.get(ont, "concepts", "Customer"), new_id="Client")
    new = edit.ontology
    assert "Client" in new.concepts and "Customer" not in new.concepts
    assert list(new.concepts).index("Client") == list(ont.concepts).index("Customer")  # keeps its place
    assert all("Customer" not in (r.from_, r.to) for r in new.relationships)
    assert {m.base for m in new.metrics.values()} >= {"Client"}
    assert not new.reference_errors()


def test_invalid_edit_is_refused_with_a_readable_reason(ont):
    rel = editing.get(ont, "relationships", ont.relationships[0].id)
    with pytest.raises(ValueError, match="unknown concept Nowhere"):
        editing.put(ont, "relationships", ont.relationships[0].id, {**rel, "to": "Nowhere"})
    with pytest.raises(ValueError, match="line 3"):
        editing.parse_yaml("a: 1\nb: [\n")


def test_certified_meaning_change_needs_recertification(ont):
    name = next(n for n, c in ont.concepts.items() if c.status.value == "certified")
    data = editing.get(ont, "concepts", name)
    edit = editing.put(ont, "concepts", name, {**data, "definition": "Something else."})
    assert edit.recertify and edit.ontology.concepts[name].status.value == "draft"
    same = editing.put(ont, "concepts", name, {**data, "confidence": 0.5})  # review state only
    assert not same.recertify and same.ontology.concepts[name].status.value == "certified"


def test_delete_refuses_then_cascades(ont):
    with pytest.raises(ValueError, match="is used by"):
        editing.delete(ont, "concepts", "Customer")
    new, also = editing.delete(ont, "concepts", "Customer", cascade=True)
    assert "Customer" not in new.concepts and also
    assert all("Customer" not in (r.from_, r.to) for r in new.relationships)


def test_api_create_edit_delete_and_audit(client):
    r = client.put(f"{BASE}/item", json={"section": "concepts", "new_id": "Collateral", "by": "ana",
                                         "yaml": "label: {en: Collateral, fr: Garantie}\ndefinition: An asset pledged.\n"})
    assert r.status_code == 200, r.text
    got = client.get(f"{BASE}/item", params={"section": "concepts", "id": "Collateral"}).json()
    assert "Garantie" in got["yaml"] and "created by ana" in got["yaml"]
    r = client.put(f"{BASE}/item", json={"section": "relationships", "by": "ana",
                                         "yaml": "from: Loan\nverb: secured by\nto: Collateral\ncardinality: n..1\n"})
    assert r.json()["id"] == "Loan secured by Collateral"
    refused = client.delete(f"{BASE}/item", params={"section": "concepts", "id": "Collateral"})
    assert refused.status_code == 400 and "Loan secured by Collateral" in refused.json()["detail"]
    bad = client.put(f"{BASE}/item", json={"section": "metrics", "id": "customers", "yaml": "base: Nope\nexpr: count(*)\n"})
    assert bad.status_code == 400 and "Nope" in bad.json()["detail"]
    listed = client.get(f"{BASE}/items").json()
    assert {"header", "concepts", "constraints", "golden_questions", "notes"} <= set(listed)
    actions = [a["action"] for a in client.get(f"{BASE}/audit").json()]
    assert "create concepts" in actions and "create relationships" in actions


def test_api_whole_source(client):
    text = client.get(f"{BASE}/source").json()["yaml"]
    r = client.put(f"{BASE}/source", json={"yaml": text.replace("retail_lending", "retail_banking", 1), "by": "ana"})
    assert r.status_code == 200 and r.json()["changed"] == ["header/"]
    assert client.put(f"{BASE}/source", json={"yaml": "domain: x\nmetrics: {m: {base: Ghost, expr: '1'}}\n"}).status_code == 400


def test_rediscovery_keeps_people_edits(client):
    client.put(f"{BASE}/item", json={"section": "concepts", "id": "Branch", "by": "ana",
                                     "yaml": "label: {en: Branch, fr: Agence}\ndefinition: A physical agency.\n"})
    client.post(f"{BASE}/review", json={"item": "concept:Product", "action": "certify", "by": "ana"})
    client.delete(f"{BASE}/item", params={"section": "relationships",
                                          "id": client.get(f"{BASE}/ontology").json()["relationships"][0]["id"]})
    gone = client.get(f"{BASE}/ontology").json()["relationships"]
    assert client.post(f"{BASE}/rediscover").status_code == 200
    after = client.get(f"{BASE}/ontology").json()
    branch = next(c for c in after["concepts"] if c["name"] == "Branch")
    assert branch["label"]["fr"] == "Agence" and branch["definition"] == "A physical agency."
    assert next(c for c in after["concepts"] if c["name"] == "Product")["status"] == "certified"
    assert [r["id"] for r in after["relationships"]] == [r["id"] for r in gone]  # the deletion stays deleted
    assert any("kept" in line for line in client.get(f"{BASE}/overview").json()["log"])


def test_blank_template_fields_take_defaults(ont):
    template = "label: {en: Collateral, fr: }\ndefinition: \nbindings: []\nproperties: {}\nowner: \n"
    edit = editing.put(ont, "concepts", None, editing.parse_yaml(template), new_id="Collateral", by="ana")
    c = edit.ontology.concepts["Collateral"]
    assert c.label == {"en": "Collateral"} and c.owner is None and c.evidence[0].detail == "created by ana"
