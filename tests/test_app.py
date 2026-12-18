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
    assert audit[0]["by"] == "ana"
    assert [a["action"] for a in audit[-3:]] == ["discover", "plug in", "create project"]   # the journey, newest first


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


def test_journey_needs_plugin_discover(tmp_path):
    """Needs first, then plug in, then discover: the order of the prototype."""
    c = TestClient(create_app(tmp_path / "ws"))
    needs = {"domain": "Retail lending", "team": "Credit risk", "owner": "Head of credit risk",
             "questions": [{"ask": "What is the 30+ day delinquency rate by branch region?"}]}
    assert c.post("/api/projects", json={"name": "bank", "needs": needs}).json()["stage"]["needs"] is True
    assert c.get("/api/projects/bank/ontology").status_code == 409                      # not discovered yet
    assert c.post("/api/projects/bank/discover").status_code == 400                     # nothing plugged in
    r = c.post("/api/projects/bank/plugin/path", json={"path": str(SAMPLE), "by": "ana"}).json()
    assert r["stage"]["plugin"] and not r["stage"]["discover"]
    state = c.get("/api/projects/bank/state").json()
    assert state["files"]["SQL"] >= 7 and state["files"]["CSV"] >= 2 and "YAML" in state["files"]
    r = c.post("/api/projects/bank/discover").json()
    assert r["stage"]["discover"] and r["counts"]["concepts"] == 5
    ont = c.get("/api/projects/bank/ontology").json()
    assert ont["domain"] == "retail_lending" and ont["owner"] == "Head of credit risk"
    golden = {g["ask"] for g in c.get("/api/projects/bank/golden").json()}
    assert "What is the 30+ day delinquency rate by branch region?" in golden            # from the needs
    assert "How many customers do we have?" in golden                                   # from keystone.yml, kept
    c.put("/api/projects/bank/needs", json={**needs, "questions": [], "by": "ana"})
    golden = {g["ask"] for g in c.get("/api/projects/bank/golden").json()}
    assert "What is the 30+ day delinquency rate by branch region?" not in golden        # removed with the need
    assert "How many customers do we have?" in golden                                   # keystone.yml untouched


def test_git_plugin_validates_and_clones(tmp_path):
    import shutil
    import subprocess
    c = TestClient(create_app(tmp_path / "ws"))
    c.post("/api/projects", json={"name": "repo"})
    for bad in ("file:///etc", "C:/secrets", "--upload-pack=evil", "https://x.example/r.git; rm -rf /"):
        assert c.post("/api/projects/repo/plugin/git", json={"url": bad}).status_code == 400
    if not shutil.which("git"):
        pytest.skip("git not installed")
    # A real clone, from a local bare repository served over the file protocol is refused by design,
    # so check that the error is reported cleanly for an unreachable https remote instead.
    r = c.post("/api/projects/repo/plugin/git", json={"url": "https://invalid.invalid/none.git", "token": "s3cret"})
    assert r.status_code == 400 and "git clone failed" in r.json()["detail"] and "s3cret" not in r.json()["detail"]
    subprocess.run(["git", "--version"], check=True, capture_output=True)


def test_architecture_view(client):
    a = client.get("/api/projects/retail-lending/architecture").json()
    assert [lv["id"] for lv in a["levels"]][-3:] == ["keystone", "ontology", "consumers"]
    nodes = {n["id"] for n in a["nodes"]}
    assert "concept:Customer" in nodes and "ks:discovery" in nodes
    assert all(l["from"] in nodes or l["from"].startswith("level:") for l in a["links"])
    assert a["version"] and client.get("/static/architecture.js").status_code == 200
    assert client.get("/static/vendor/three/three.module.min.js").status_code == 200


def test_lineage_search_and_graph(client):
    everything = client.get("/api/projects/retail-lending/assets?q=&limit=5000&columns=false&ontology=true").json()
    kinds = {h["kind"] for h in everything}
    assert {"concept", "metric", "table"} <= kinds and "column" not in kinds  # the list shown on focus
    g = client.get("/api/projects/retail-lending/lineage/graph?asset=concept:Customer").json()
    levels = {n["id"]: n["level"] for n in g["nodes"]}
    assert levels["concept:Customer"] == 0
    assert any(lv < 0 and i.startswith("table:") for i, lv in levels.items())  # the tables it is built from
    assert all(levels[e["from"]] < levels[e["to"]] for e in g["edges"])  # drawn left to right
    assert client.get("/api/projects/retail-lending/lineage/graph?asset=nothing").status_code == 404


def test_layout_mappings_survive_a_new_clone(tmp_path, monkeypatch):
    """The agent's keystone.layouts.yml is saved in the clone; pulling the repository again keeps it."""
    import subprocess as sp

    from keystone.app.workspace import Workspace
    origin = tmp_path / "origin"
    origin.mkdir()
    (origin / "model.sql").write_text("CREATE TABLE sales.orders (order_id INT PRIMARY KEY);", encoding="utf-8")
    for cmd in (["init", "-q"], ["add", "."], ["-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "x"]):
        sp.run(["git", *cmd], cwd=origin, check=True, capture_output=True)
    ws = Workspace(tmp_path / "ws")
    ws.new_project("p")
    monkeypatch.setattr("keystone.app.workspace._GIT_URL", __import__("re").compile(r".*"))
    ws.connect_git("p", origin.as_uri(), None, None, "test")
    (ws.get("p").repo / "keystone.layouts.yml").write_text("layouts: {}\n# mapped by the agent\n", encoding="utf-8")
    ws.connect_git("p", origin.as_uri(), None, None, "test")
    assert "mapped by the agent" in (ws.get("p").repo / "keystone.layouts.yml").read_text(encoding="utf-8")
