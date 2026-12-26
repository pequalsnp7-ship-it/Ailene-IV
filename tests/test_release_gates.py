from fastapi.testclient import TestClient

from ailene.api import app

client = TestClient(app)


def _opportunity_payload():
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc).isoformat()
    return {
        "buy": {
            "venue": "uniswap", "chain": "ethereum", "token_in": "WETH",
            "token_out": "USDC", "buy_price": "2000", "sell_price": "2000",
            "fee_bps": "5", "observed_at": now,
        },
        "sell": {
            "venue": "sushiswap", "chain": "ethereum", "token_in": "WETH",
            "token_out": "USDC", "buy_price": "2020", "sell_price": "2020",
            "fee_bps": "5", "observed_at": now,
        },
        "notional_usd": "100",
        "estimated_gas_usd": "0.05",
        "estimated_slippage_bps": "10",
    }


def test_helper_preflight_is_read_only_and_uses_shared_risk_gate():
    response = client.post("/api/helper/preflight", json=_opportunity_payload())
    assert response.status_code == 200
    data = response.json()
    assert data["agent_mode"] == "READ_ONLY"
    assert data["can_sign"] is False
    assert data["can_broadcast"] is False
    assert data["action"] == "ADVISORY_ONLY"


def test_helper_preflight_blocks_below_minimum_edge():
    payload = _opportunity_payload()
    payload["sell"]["buy_price"] = "2000"
    payload["sell"]["sell_price"] = "2000"
    response = client.post("/api/helper/preflight", json=payload)
    assert response.status_code == 200
    assert response.json()["action"] == "BLOCK"
    assert response.json()["risk"]["approved"] is False


def test_live_swap_build_fails_closed_without_quote_bound_risk_approval(monkeypatch):
    monkeypatch.setenv("LIVE_TRADING_ENABLED", "true")
    monkeypatch.setenv("LIVE_OPERATOR_TOKEN", "test-secret-that-is-long-enough-for-live-mode")
    monkeypatch.setenv("UNISWAP_API_KEY", "test-uniswap-key")
    monkeypatch.setenv("PIMLICO_API_KEY", "test-pimlico-key")
    response = client.post(
        "/api/live/swap",
        headers={"Authorization": "Bearer test-secret-that-is-long-enough-for-live-mode"},
        json={"quote": {"chainId": 1, "amount": "5000000"}},
    )
    assert response.status_code == 503
    assert "quote-bound server risk approval" in response.json()["detail"]
