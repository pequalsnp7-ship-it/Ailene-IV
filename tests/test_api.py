from fastapi.testclient import TestClient

from ailene.api import app

client = TestClient(app)


def test_control_routes_fail_closed_without_configured_token(monkeypatch):
    monkeypatch.delenv("AILENE_CONTROL_TOKEN", raising=False)
    assert client.post("/api/automation/start").status_code == 503
    assert client.get("/api/automation/status").status_code == 503


def test_control_routes_require_bearer_token(monkeypatch):
    monkeypatch.setenv("AILENE_CONTROL_TOKEN", "test-control-secret")
    assert client.post("/api/automation/start").status_code == 401
    assert client.get("/api/automation/status", headers={"Authorization": "Bearer wrong"}).status_code == 401


def test_valid_bearer_token_can_start_and_stop(monkeypatch):
    monkeypatch.setenv("AILENE_CONTROL_TOKEN", "test-control-secret")
    headers = {"Authorization": "Bearer test-control-secret"}
    started = client.post("/api/automation/start", headers=headers)
    assert started.status_code == 200
    assert started.json()["running"] is True
    stopped = client.post("/api/automation/stop", headers=headers)
    assert stopped.status_code == 200
    assert stopped.json()["running"] is False


def test_health_remains_public(monkeypatch):
    monkeypatch.delenv("AILENE_CONTROL_TOKEN", raising=False)
    assert client.get("/health").status_code == 200
