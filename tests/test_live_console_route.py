from fastapi.testclient import TestClient

from ailene.api import app


def test_root_and_dashboard_redirect_to_live_console():
    client = TestClient(app)
    for path in ("/", "/dashboard"):
        response = client.get(path, follow_redirects=False)
        assert response.status_code == 307
        assert response.headers["location"] == "/live"
        page = client.get(path, follow_redirects=True)
        assert page.status_code == 200
        assert "Where the markets meet the floor." in page.text


def test_live_console_is_served_from_installed_package():
    response = TestClient(app).get("/live")
    assert response.status_code == 200
    assert "Where the markets meet the floor." in response.text
    assert "MetaMask" in response.text
    assert "SP:SPX" in response.text
    assert "NYMEX:CL1!" in response.text
    assert "COMEX:GC1!" in response.text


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
    assert "PIMLICO_RPC_URL or PIMLICO_API_KEY" in payload["missing_configuration"]
    assert "PIMLICO_SPONSORSHIP_POLICY_ID (or sponsorshipPolicyId in PIMLICO_RPC_URL)" in payload["missing_configuration"]
    assert "secret" not in str(payload).lower()


def test_live_status_reports_ready_when_all_required_settings_exist(monkeypatch):
    monkeypatch.setenv("LIVE_TRADING_ENABLED", "true")
    monkeypatch.setenv("LIVE_OPERATOR_TOKEN", "x" * 40)
    monkeypatch.setenv("UNISWAP_API_KEY", "uniswap-test-secret")
    monkeypatch.setenv("PIMLICO_API_KEY", "pimlico-test-secret")
    monkeypatch.setenv("PIMLICO_SPONSORSHIP_POLICY_ID", "sp_test_policy")
    response = TestClient(app).get("/api/live/status")
    assert response.status_code == 200
    assert response.json()["configured"] is True
    assert response.json()["missing_configuration"] == []


def test_agent_pool_controls_are_authenticated_and_bounded(monkeypatch):
    monkeypatch.setenv("LIVE_TRADING_ENABLED", "true")
    monkeypatch.setenv("LIVE_OPERATOR_TOKEN", "x" * 40)
    monkeypatch.setenv("UNISWAP_API_KEY", "uniswap-test-secret")
    monkeypatch.setenv("PIMLICO_API_KEY", "pimlico-test-secret")
    monkeypatch.setenv("PIMLICO_SPONSORSHIP_POLICY_ID", "sp_test_policy")
    with TestClient(app) as client:
        assert client.get("/api/agents/status").json()["requested_agents"] == 1
        assert client.post("/api/agents/start").status_code == 401
        headers = {"Authorization": "Bearer " + "x" * 40}
        assert client.put("/api/agents/count", json={"agents": 501}, headers=headers).status_code == 422
        updated = client.put("/api/agents/count", json={"agents": 12}, headers=headers)
        assert updated.status_code == 200
        assert updated.json()["requested_agents"] == 12
        started = client.post("/api/agents/start", headers=headers)
        assert started.status_code == 200
        assert started.json()["active_agents"] == 12
        assert started.json()["mode"] == "standby"
        assert started.json()["engine_ready"] is False
        stopped = client.post("/api/agents/stop", headers=headers)
        assert stopped.status_code == 200
        assert stopped.json()["active_agents"] == 0
        assert stopped.json()["running"] is False



def test_live_quote_combines_uniswap_execution_quote_and_coingecko_reference(monkeypatch):
    import ailene.api as api

    monkeypatch.setenv("LIVE_TRADING_ENABLED", "true")
    monkeypatch.setenv("LIVE_OPERATOR_TOKEN", "x" * 40)
    monkeypatch.setenv("UNISWAP_API_KEY", "uniswap-test-secret")
    monkeypatch.setenv("PIMLICO_API_KEY", "pimlico-test-secret")
    monkeypatch.setenv("PIMLICO_SPONSORSHIP_POLICY_ID", "sp_test_policy")

    async def fake_uniswap(endpoint, payload):
        assert endpoint == "quote"
        assert payload["tokenIn"] == api.USDC_MAINNET
        return {"quote": {"output": {"amount": "12345"}}}

    async def fake_coingecko(token_out):
        assert token_out == api.WETH_MAINNET
        return {
            "provider": "CoinGecko",
            "chain": "ethereum",
            "usdc": {"price_usd": 1.0},
            "token_out": {"address": token_out, "price_usd": 2500.0},
        }

    monkeypatch.setattr(api, "uniswap_post", fake_uniswap)
    monkeypatch.setattr(api, "_coingecko_reference_prices", fake_coingecko)
    monkeypatch.setattr(api, "make_paymaster_proxy_token", lambda: (1234567890, "signed"))

    response = TestClient(api.app).post(
        "/api/live/quote",
        headers={"Authorization": "Bearer " + "x" * 40},
        json={"wallet_address": "0x1111111111111111111111111111111111111111", "amount_usdc": "10"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["quote_sources"]["executable"] == "Uniswap Trading API"
    assert payload["quote_sources"]["independent_usd_reference"] == "CoinGecko API"
    assert payload["market_reference"]["token_out"]["price_usd"] == 2500.0
    assert payload["quote"]["output"]["amount"] == "12345"
