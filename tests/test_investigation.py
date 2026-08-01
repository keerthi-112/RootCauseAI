import asyncio

from fastapi.testclient import TestClient

from app.agent.graph import InvestigationRequest, run_investigation
from app.agent.nodes import InvestigationService, classify_failure
from app.agent.tools import load_config
from app.models.schema import FailureType


def test_classifies_permission_failure():
    assert classify_failure("permission denied") is FailureType.PERMISSION_ERROR


def test_local_investigation_uses_synthetic_evidence():
    config = load_config()
    service = InvestigationService(config)
    result = asyncio.run(run_investigation(service, InvestigationRequest("T-1", "worker", "large import", "out of memory")))
    assert result["failure_type"] is FailureType.RESOURCE_EXHAUSTION
    assert result["evidence"]["historical_incidents"]
    assert "local synthetic incident corpus" in result["sources_checked"]


def test_investigation_api_contract(monkeypatch):
    monkeypatch.setenv("JIRA_URL", "")
    monkeypatch.setenv("JIRA_EMAIL", "")
    monkeypatch.setenv("JIRA_API_TOKEN", "")
    from app.main import app
    with TestClient(app) as client:
        response = client.post("/api/v1/investigations", json={
            "ticket_id": "T-2", "job_name": "worker", "description": "large import",
            "log_excerpt": "out of memory",
        })
    assert response.status_code == 200
    assert response.json()["failure_type"] == "resource_exhaustion"


def test_readiness_and_basic_security_headers():
    from app.main import app
    with TestClient(app) as client:
        response = client.get("/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ready"}
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-request-id"]


def test_rejects_oversized_requests():
    from app.main import app
    with TestClient(app) as client:
        response = client.post("/api/v1/investigations", headers={"Content-Length": "50001"})
    assert response.status_code == 413


def test_edge_fixture_rejects_path_traversal():
    from edge_node_service.edge_agent import app
    response = app.test_client().get("/api/logs?name=../../config")
    assert response.status_code == 404
