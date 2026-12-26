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


def _enable_live_test_mode(monkeypatch):
    monkeypatch.setenv("LIVE_TRADING_ENABLED", "true")
    monkeypatch.setenv("LIVE_OPERATOR_TOKEN", "test-secret-that-is-long-enough-for-live-mode")
    monkeypatch.setenv("UNISWAP_API_KEY", "test-uniswap-key")
    monkeypatch.setenv("PIMLICO_API_KEY", "test-pimlico-key")


def test_live_quote_is_quote_only_and_does_not_issue_paymaster_token(monkeypatch):
    import asyncio
    import ailene.api as api_module

    _enable_live_test_mode(monkeypatch)

    async def fake_uniswap_post(endpoint, payload):
        assert endpoint == "quote"
        assert payload["chainId"] if "chainId" in payload else payload["tokenInChainId"] == 1
        return {"quote": {"amount": payload["amount"], "output": {"amount": "123"}}, "routing": "CLASSIC"}

    monkeypatch.setattr(api_module, "uniswap_post", fake_uniswap_post)
    response = client.post(
        "/api/live/quote",
        headers={"Authorization": "Bearer test-secret-that-is-long-enough-for-live-mode"},
        json={"wallet_address": "0x" + "1" * 40, "amount_usdc": "5"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["ailene_execution"]["state"] == "QUOTE_ONLY"
    assert data["ailene_execution"]["executable"] is False
    assert "paymaster_proxy" not in data


def test_live_quote_rejects_notional_above_shared_position_limit(monkeypatch):
    _enable_live_test_mode(monkeypatch)
    response = client.post(
        "/api/live/quote",
        headers={"Authorization": "Bearer test-secret-that-is-long-enough-for-live-mode"},
        json={"wallet_address": "0x" + "1" * 40, "amount_usdc": "251"},
    )
    assert response.status_code == 409
    assert "exceeds MAX_POSITION_USD" in response.json()["detail"]


def test_live_status_discloses_unmet_execution_gates(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    data = client.get("/api/live/status").json()
    assert data["execution_state"] == "QUOTE_ONLY"
    assert data["live_swap_construction_enabled"] is False
    assert data["durable_ledger_configured"] is False
    assert len(data["execution_blockers"]) >= 3
