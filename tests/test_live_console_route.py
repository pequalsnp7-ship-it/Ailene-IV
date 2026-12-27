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
        assert "Mission control" in page.text


def test_live_console_is_served_from_installed_package():
    response = TestClient(app).get("/live")
    assert response.status_code == 200
    assert "Mission control" in response.text
    assert "Base smart wallet" in response.text
    assert "BASE MAINNET" in response.text
    assert "SP:SPX" in response.text
    assert "NYMEX:CL1!" in response.text
    assert "COMEX:GC1!" in response.text


def test_live_status_reports_missing_configuration_without_exposing_values(monkeypatch):
    for key in ("LIVE_TRADING_ENABLED", "LIVE_OPERATOR_TOKEN", "UNISWAP_API_KEY", "PIMLICO_API_KEY", "PIMLICO_BASE_RPC_URL", "PIMLICO_BASE_SPONSORSHIP_POLICY_ID"):
        monkeypatch.delenv(key, raising=False)
    response = TestClient(app).get("/api/live/status")
    assert response.status_code == 200
    payload = response.json()
    assert payload["configured"] is False
    assert "LIVE_TRADING_ENABLED=true" in payload["missing_configuration"]
    assert "LIVE_OPERATOR_TOKEN (32+ characters)" in payload["missing_configuration"]
    assert any(item.startswith("UNISWAP_API_KEY") for item in payload["missing_configuration"])
    assert "PIMLICO_BASE_RPC_URL or PIMLICO_API_KEY" in payload["missing_configuration"]
    assert "PIMLICO_BASE_SPONSORSHIP_POLICY_ID" in payload["missing_configuration"]
    assert "secret" not in str(payload).lower()


def test_live_status_reports_ready_when_all_required_settings_exist(monkeypatch):
    monkeypatch.setenv("LIVE_TRADING_ENABLED", "true")
    monkeypatch.setenv("LIVE_OPERATOR_TOKEN", "x" * 40)
    monkeypatch.setenv("UNISWAP_API_KEY", "uniswap-test-secret")
    monkeypatch.setenv("PIMLICO_API_KEY", "pimlico-test-secret")
    monkeypatch.setenv("PIMLICO_BASE_SPONSORSHIP_POLICY_ID", "sp_test_policy")
    response = TestClient(app).get("/api/live/status")
    assert response.status_code == 200
    assert response.json()["configured"] is True
    assert response.json()["missing_configuration"] == []


def test_removed_paper_and_agent_endpoints_stay_absent():
    client = TestClient(app)
    for path in ("/api/agents/status", "/api/agents/count", "/api/agents/start",
                 "/api/agents/stop", "/api/paper/status"):
        assert client.get(path).status_code == 404 or client.post(path).status_code == 404
    page = client.get("/live").text.lower()
    assert "agent" not in page
    assert "standby" not in page
    assert "paperbroker" not in page
    assert "cross-dex arbitrage scanning" in page


def test_live_quote_combines_uniswap_execution_quote_and_coingecko_reference(monkeypatch):
    import ailene.api as api

    monkeypatch.setenv("LIVE_TRADING_ENABLED", "true")
    monkeypatch.setenv("LIVE_OPERATOR_TOKEN", "x" * 40)
    monkeypatch.setenv("UNISWAP_API_KEY", "uniswap-test-secret")
    monkeypatch.setenv("PIMLICO_API_KEY", "pimlico-test-secret")
    monkeypatch.setenv("PIMLICO_BASE_SPONSORSHIP_POLICY_ID", "sp_test_policy")

    async def fake_uniswap(endpoint, payload):
        assert endpoint == "quote"
        assert payload["tokenIn"] == api.USDC_BASE
        return {"quote": {"output": {"amount": "12345"}}}

    async def fake_coingecko(token_out, chain_id, token_in):
        assert token_out == api.WETH_BASE
        return {
            "provider": "CoinGecko",
            "chain": "base",
            "usdc": {"price_usd": 1.0},
            "token_out": {"address": token_out, "price_usd": 2500.0},
        }

    monkeypatch.setattr(api, "uniswap_post", fake_uniswap)
    monkeypatch.setattr(api, "_coingecko_reference_prices", fake_coingecko)
    monkeypatch.setattr(api, "make_paymaster_proxy_token", lambda chain_id: (1234567890, "signed"))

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



def test_live_console_module_script_has_valid_javascript():
    import re
    import shutil
    import subprocess

    node = shutil.which("node")
    if not node:
        return
    page = TestClient(app).get("/live").text
    match = re.search(r'<script type="module">(.*?)</script>', page, re.DOTALL)
    assert match, "live console module script is missing"
    checked = subprocess.run(
        [node, "--check", "--input-type=module"],
        input=match.group(1),
        text=True,
        capture_output=True,
        check=False,
    )
    assert checked.returncode == 0, checked.stderr
