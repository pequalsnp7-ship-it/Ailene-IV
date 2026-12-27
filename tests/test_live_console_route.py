from fastapi.testclient import TestClient

from ailene.api import app


def test_live_console_is_served_from_installed_package():
    response = TestClient(app).get("/live")
    assert response.status_code == 200
    assert "AILENE IV — Ethereum live test" in response.text
    assert "MetaMask" in response.text


def test_live_status_reports_missing_configuration_without_exposing_values(monkeypatch):
    for key in ("LIVE_TRADING_ENABLED", "LIVE_OPERATOR_TOKEN", "UNISWAP_API_KEY", "PIMLICO_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    response = TestClient(app).get("/api/live/status")
    assert response.status_code == 200
    payload = response.json()
    assert payload["configured"] is False
    assert "LIVE_TRADING_ENABLED=true" in payload["missing_configuration"]
    assert "LIVE_OPERATOR_TOKEN (32+ characters)" in payload["missing_configuration"]
    assert "UNISWAP_API_KEY" in payload["missing_configuration"]
    assert "PIMLICO_API_KEY" in payload["missing_configuration"]
    assert "secret" not in str(payload).lower()


def test_live_status_reports_ready_when_all_required_settings_exist(monkeypatch):
    monkeypatch.setenv("LIVE_TRADING_ENABLED", "true")
    monkeypatch.setenv("LIVE_OPERATOR_TOKEN", "x" * 40)
    monkeypatch.setenv("UNISWAP_API_KEY", "uniswap-test-secret")
    monkeypatch.setenv("PIMLICO_API_KEY", "pimlico-test-secret")
    response = TestClient(app).get("/api/live/status")
    assert response.status_code == 200
    assert response.json()["configured"] is True
    assert response.json()["missing_configuration"] == []
