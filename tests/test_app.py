"""The web app API, end to end on the sample project."""
import io
import zipfile

import pytest

from .conftest import FIXTURES, SAMPLE

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

from keystone.app.server import create_app  # noqa: E402


@pytest.fixture()
def client(tmp_path):
    c = TestClient(create_app(tmp_path / "ws"))
    r = c.post("/api/projects", json={"name": "Retail Lending", "path": str(SAMPLE)})
    assert r.status_code == 200, r.text
    return c


def test_page_and_static(client):
    assert "Keystone" in client.get("/").text
    assert client.get("/static/app.js").status_code == 200


def test_project_overview(client):
    assert [p["name"] for p in client.get("/api/projects").json()] == ["retail-lending"]
    o = client.get("/api/projects/retail-lending/overview").json()
    assert o["counts"]["concepts"] == 5 and o["counts"]["conflicts"] == 1
    assert o["domain"] == "retail_lending" and any(line.startswith("dbt:") for line in o["log"])
    assert o["severity"]["high"] >= 1


def test_ontology_graph_and_details(client):
    ont = client.get("/api/projects/retail-lending/ontology").json()
    assert {c["name"] for c in ont["concepts"]} == {"Customer", "Account", "Product", "Branch", "Loan"}
    graph = client.get("/api/projects/retail-lending/graph").json()
    assert len(graph["edges"]) == 4
    c = client.get("/api/projects/retail-lending/concepts/Customer").json()
    assert c["identity_key"] == "client_golden_id" and c["page"].startswith("# Customer")
    assert any(m["id"] == "customers" for m in c["metrics"])
    m = client.get("/api/projects/retail-lending/metrics/active_customers").json()
    assert m["status"] == "conflict" and len(m["alternatives"]) == 2
    assert client.get("/api/projects/retail-lending/concepts/Nope").status_code == 404


def test_review_workflow_with_audit(client):
    base = "/api/projects/retail-lending"
    q = client.get(f"{base}/queue").json()
    assert q["items"][0]["id"] == "active_customers" and len(q["items"][0]["alternatives"]) == 2
    blocked = client.post(f"{base}/review", json={"item": "metric:active_customers", "action": "certify", "by": "ana"})
    assert blocked.status_code == 400 and "conflict" in blocked.json()["detail"]
    r = client.post(f"{base}/review/resolve", json={"metric": "active_customers", "pick": 0, "by": "ana",
                                                     "description": "Txn in the last 90 days."})
    assert r.json()["status"] == "certified"
    r = client.post(f"{base}/review", json={"item": "concept:Customer", "action": "certify", "by": "ana"})
    assert r.json()["status"] == "certified"
    r = client.post(f"{base}/review/bulk", json={"threshold": 0.75, "by": "ana"})
    assert len(r.json()["certified"]) > 10
    golden = client.get(f"{base}/golden").json()
    assert all(g["outcome"] == "pass" for g in golden)
    audit = client.get(f"{base}/audit").json()
    assert [a["action"] for a in audit[:3]] == ["bulk certify", "certify", "resolve conflict"]
    assert audit[0]["by"] == "ana" and audit[-1]["action"] == "discover"


def test_ask_logs_gaps(client):
    base = "/api/projects/retail-lending"
    a = client.post(f"{base}/ask", json={"question": "What is the 30+ day delinquency rate by branch region?"}).json()
    assert a["metric"] == "delinquency_30_plus" and "branch_region" in a["sql"]
    gap = client.post(f"{base}/ask", json={"question": "What is the customer churn rate?"}).json()
    assert gap["status"] == "gap"
    assert client.get(f"{base}/gaps").json()[0]["question"] == "What is the customer churn rate?"


def test_governance_and_lineage(client):
    base = "/api/projects/retail-lending"
    g = client.get(f"{base}/governance").json()
    assert g["stats"]["Tables"].startswith("13") and any(f["severity"] == "high" for f in g["findings"])
    hits = client.get(f"{base}/assets", params={"q": "core_loans"}).json()
    assert hits[0]["id"] == "table:lending.bronze.core_loans"
    down = client.get(f"{base}/lineage", params={"asset": hits[0]["id"], "direction": "down"}).json()
    assert "measure:LendingKPIs.Delinquency 30+" in {n["id"] for n in down["nodes"]}


def test_publish_and_download(client):
    base = "/api/projects/retail-lending"
    files = client.get(f"{base}/compile/databricks").json()["files"]
    assert any(f["path"].startswith("metric_views/") for f in files)
    assert client.get(f"{base}/compile/lineage").json()["files"]
    zipped = zipfile.ZipFile(io.BytesIO(client.get(f"{base}/download/owl").content))
    assert zipped.namelist() == ["retail_lending.ttl"]
    both = zipfile.ZipFile(io.BytesIO(client.get(f"{base}/download/ontology").content))
    assert set(both.namelist()) == {"ontology.yaml", "catalog.json"}


def test_upload_files_and_zip(tmp_path):
    c = TestClient(create_app(tmp_path / "ws"))
    root = FIXTURES / "platforms" / "snowflake"
    files = [("files", (p.name, p.read_bytes())) for p in root.iterdir()]
    r = c.post("/api/projects/upload", data={"name": "sf"}, files=files)
    assert r.status_code == 200, r.text
    assert r.json()["counts"]["metrics"] >= 2
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("models/semantic.yaml", (root / "revenue.yaml").read_text(encoding="utf-8"))
        zf.writestr("../evil.txt", "nope")
    r = c.post("/api/projects/upload", data={"name": "zipped"}, files=[("files", ("bundle.zip", buf.getvalue()))])
    assert r.status_code == 200
    assert not (tmp_path / "ws" / "evil.txt").exists() and not (tmp_path / "ws" / "zipped" / "evil.txt").exists()


def test_paths_locked_down_off_localhost(tmp_path):
    c = TestClient(create_app(tmp_path / "ws", allow_paths=False))
    r = c.post("/api/projects", json={"name": "x", "path": str(SAMPLE)})
    assert r.status_code == 403
    c = TestClient(create_app(tmp_path / "ws2", allow_roots=[FIXTURES]))
    assert c.post("/api/projects", json={"name": "x", "path": str(SAMPLE)}).status_code == 403
    assert c.post("/api/projects", json={"name": "y", "path": str(FIXTURES / "formats")}).status_code == 200
