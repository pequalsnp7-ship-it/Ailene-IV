from fastapi.testclient import TestClient

from ailene.api import app


def test_live_console_is_served_from_installed_package():
    response = TestClient(app).get("/live")
    assert response.status_code == 200
    assert "AILENE IV — Ethereum live test" in response.text
    assert "MetaMask" in response.text
