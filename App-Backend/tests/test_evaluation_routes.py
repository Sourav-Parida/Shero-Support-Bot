import json
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from shero_backend.api.routes import evaluations
from shero_backend.api.routes.admin import current_admin
from shero_backend.rag_eval import runner


def test_offline_report_writes_distinct_timestamped_files(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "REPORTS_DIR", tmp_path)
    first = runner.run_evaluation("offline")
    second = runner.run_evaluation("offline")
    assert first != second
    report = json.loads(first.read_text(encoding="utf-8"))
    assert report["evaluation_type"] == "offline"
    assert report["sample_count"] > 0
    assert report["retrieval"]["keyword"]["recall_at_5"] is not None
    assert report["answer_quality"]["judged_count"] == 0


def test_report_routes_and_admin_authorization(tmp_path, monkeypatch):
    monkeypatch.setattr(evaluations, "REPORTS_DIR", tmp_path)
    app = FastAPI()
    app.include_router(evaluations.router)
    client = TestClient(app)
    assert client.get("/admin/evaluations/reports").status_code in (401, 403)
    assert client.post("/admin/evaluations/run", json={}).status_code in (401, 403)
    app.dependency_overrides[current_admin] = lambda: object()
    assert client.get("/admin/evaluations/reports").json() == []
    old = "dashboard_report_20260101_000000_000000.json"
    new = "dashboard_report_20260102_000000_000000.json"
    (tmp_path / old).write_text('{"sample_count": 1}', encoding="utf-8")
    (tmp_path / new).write_text('{"sample_count": 2}', encoding="utf-8")
    (tmp_path / "dashboard_report_invalid.json").write_text('broken', encoding="utf-8")
    assert [r["filename"] for r in client.get("/admin/evaluations/reports").json()] == [new, old]
    monkeypatch.setattr(evaluations.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=0, stdout=new + "\n"))
    assert client.post("/admin/evaluations/run", json={"kind": "offline"}).json()["filename"] == new
    assert client.post("/admin/evaluations/run", json={"kind": "invalid"}).status_code == 422
