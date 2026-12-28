from fastapi.testclient import TestClient

from ailene.api import app


def authenticated_client(monkeypatch):
    monkeypatch.setenv("AILENE_ACCESS_PASSWORD", "test-access-password")
    monkeypatch.setenv("AILENE_SESSION_SECRET", "s" * 48)
    client = TestClient(app, base_url="https://testserver")
    response = client.post("/api/auth/login", json={"password": "test-access-password"})
    assert response.status_code == 200
    return client


def test_root_and_dashboard_redirect_to_live_console(monkeypatch):
    client = authenticated_client(monkeypatch)
    for path in ("/", "/dashboard"):
        response = client.get(path, follow_redirects=False)
        assert response.status_code == 307
        assert response.headers["location"] == "/live"
        page = client.get(path, follow_redirects=True)
        assert page.status_code == 200
        assert "Mission control" in page.text


def test_live_console_is_served_from_installed_package(monkeypatch):
    response = authenticated_client(monkeypatch).get("/live")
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
    rendered = str(payload)
    for secret_value in ("uniswap-test-secret", "pimlico-test-secret", "replace-with-a-long-random-secret"):
        assert secret_value not in rendered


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
    assert response.json()["execution_bridge"]["node_available"] is True
    assert response.json()["execution_bridge"]["npm_available"] is True
    assert response.json()["execution_bridge"]["executor_script_packaged"] is True


def test_removed_paper_endpoints_and_human_approval_agent_contract(monkeypatch):
    client = authenticated_client(monkeypatch)
    for path in ("/api/agents/status", "/api/agents/count", "/api/agents/start",
                 "/api/agents/stop", "/api/paper/status"):
        assert client.get(path).status_code == 404 or client.post(path).status_code == 404
    page = client.get("/live").text.lower()
    assert "voice operators" in page
    assert "human approval" in page
    assert "paperbroker" not in page
    assert "cross-dex arbitrage scanning" in page
    assert 'id="voicecommandpanel"' in page
    assert 'id="voicestart"' in page and 'id="voicestop"' in page
    assert "speechrecognition" in page
    assert "gas estimates are diagnostic telemetry only" in page
    assert "after live gas, sponsorship" not in page
    assert "const optionalgas=value=>" in page
    assert "missing/zero estimates never reject a route" in page
    assert "did not provide a live first-leg gas estimate" not in page
    voice_logic = page[page.index("async function runvoicecommand"):page.index("function startvoicesession")]
    assert "wallet_sendCalls" not in voice_logic
    assert '$("submit").click()' not in voice_logic
    contract = client.get("/api/agent/openapi.json").json()
    assert "/api/agent/v1/status" in contract["paths"]
    assert "/api/agent/v1/quote" in contract["paths"]
    assert "human approval" in contract["paths"]["/api/agent/v1/execute"]["post"]["description"].lower()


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

    client = authenticated_client(monkeypatch)
    response = client.post(
        "/api/live/quote",
        json={"wallet_address": api.AUTHORIZED_WALLET, "amount_usdc": "10"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["quote_sources"]["executable"] == "Uniswap Trading API"
    assert payload["quote_sources"]["independent_usd_reference"] == "CoinGecko API"
    assert payload["market_reference"]["token_out"]["price_usd"] == 2500.0
    assert payload["quote"]["output"]["amount"] == "12345"



def test_live_console_module_script_has_valid_javascript(monkeypatch):
    import re
    import shutil
    import subprocess

    node = shutil.which("node")
    if not node:
        return
    page = authenticated_client(monkeypatch).get("/live").text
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



def test_quote_coverage_ui_exposes_base_assets_and_read_only_comparison(monkeypatch):
    page = authenticated_client(monkeypatch).get("/live").text
    assert 'id="quoteCoverageDesk"' in page
    assert 'id="quoteTokenIn"' in page
    assert 'id="quoteTokenOut"' in page
    assert 'id="quoteAmount"' in page
    assert 'id="compareQuotes"' in page
    assert "cbBTC" in page and "AERO" in page and "WETH" in page and "USDC" in page
    assert "PancakeSwap" in page and "pairWethFai" in page and "pairWethOvpp" in page
    assert "Quote pair" in page and "/api/dex/token-decimals" in page
    assert "/api/dex/compare-quotes" in page
    assert "wallet_sendCalls" not in page[page.index("async function compareBaseQuotes"):page.index('let provider, wallet')]
    assert 'id="dexVenueFilter"' in page
    assert "<th>DEX VENUE</th>" in page


def test_read_only_dex_quote_comparison_does_not_require_live_or_pimlico_configuration(monkeypatch):
    import ailene.api as api

    monkeypatch.setenv("UNISWAP_API_KEY", "quote-only-test-key")
    monkeypatch.delenv("AERODROME_QUOTE_API_URL", raising=False)
    for key in ("LIVE_TRADING_ENABLED", "LIVE_OPERATOR_TOKEN", "PIMLICO_API_KEY",
                "PIMLICO_BASE_RPC_URL", "PIMLICO_BASE_SPONSORSHIP_POLICY_ID"):
        monkeypatch.delenv(key, raising=False)

    class FakeResponse:
        def __init__(self, payload):
            self.payload = payload

        def raise_for_status(self):
            return None

        def json(self):
            return self.payload

    class FakeClient:
        async def get(self, url, params=None, headers=None):
            if url.endswith("/quote/v7/8453"):
                assert params["tokenIn"] == api.USDC_BASE
                return FakeResponse({"status": "Success", "assumedAmountOut": "40000000000000000"})
            assert url == "https://router.pancakeswap.finance/v0/quote"
            assert params["tokenInChainId"] == 8453 and params["type"] == "exactIn"
            return FakeResponse({"trade": {"outputAmount": "42000000000000000"}})

        async def post(self, url, headers=None, json=None):
            assert url == api.UNISWAP_URL + "/quote"
            assert headers["x-api-key"] == "quote-only-test-key"
            assert json["tokenInChainId"] == 8453
            return FakeResponse({"quote": {"output": {"amount": "41000000000000000"}}})

    monkeypatch.setattr(api, "_provider_client", lambda: FakeClient())
    response = TestClient(api.app).post(
        "/api/dex/compare-quotes",
        json={
            "chain_id": 8453,
            "token_in": api.USDC_BASE,
            "token_out": api.WETH_BASE,
            "amount": "100000000",
            "swapper": "0x1111111111111111111111111111111111111111",
        },
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["quote_only"] is True
    assert payload["transaction_submitted"] is False
    assert payload["quote_timestamp"]
    assert [item["provider"] for item in payload["quotes"]] == ["Sushi API v7", "Uniswap V3/V4 Trading API", "Aerodrome Swap API", "PancakeSwap Smart Router"]
    assert payload["quotes"][0]["available"] is True
    assert payload["quotes"][1]["available"] is True
    assert payload["quotes"][2]["available"] is False
    assert "AERODROME_QUOTE_API_URL" in payload["quotes"][2]["reason"]
    assert payload["quotes"][3]["available"] is True
    assert payload["quotes"][3]["quote"]["trade"]["outputAmount"] == "42000000000000000"
    assert payload["quotes"][0]["quote"]["assumedAmountOut"] == "40000000000000000"
    assert payload["quotes"][1]["quote"]["quote"]["output"]["amount"] == "41000000000000000"



def test_aerodrome_quote_uses_base_units_and_optional_configured_endpoint(monkeypatch):
    import ailene.api as api

    monkeypatch.setenv("AERODROME_QUOTE_API_URL", "https://quicknode.example/addon/1051/v1/quote")
    monkeypatch.delenv("UNISWAP_API_KEY", raising=False)

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {"output": {"amount_wei": "876388", "amount": 0.876388}}

    class FakeClient:
        async def get(self, url, params=None, headers=None):
            if url == "https://quicknode.example/addon/1051/v1/quote":
                assert params["quotetarget"] == "base"
                assert params["from_token"] == api.USDC_BASE
                assert params["to_token"] == "0x940181a94A35A4569E4529A3CDfB74e38FD98631"
                assert params["amount"] == "2"
                assert params["slippage"] == "0.005"
                return FakeResponse()
            if url == "https://router.pancakeswap.finance/v0/quote":
                return FakeResponse({"trade": {"outputAmount": "900000"}})
            assert url.endswith("/quote/v7/8453")
            return FakeResponse()

        async def post(self, *args, **kwargs):
            raise AssertionError("Uniswap should be unavailable without its API key")

    monkeypatch.setattr(api, "_provider_client", lambda: FakeClient())
    response = TestClient(api.app).post(
        "/api/dex/compare-quotes",
        json={
            "chain_id": 8453,
            "token_in": api.USDC_BASE,
            "token_out": "0x940181a94A35A4569E4529A3CDfB74e38FD98631",
            "amount": "2000000",
            "token_in_decimals": 6,
        },
    )
    assert response.status_code == 200
    quotes = response.json()["quotes"]
    aerodrome = next(item for item in quotes if item["provider"] == "Aerodrome Swap API")
    assert aerodrome["available"] is True
    assert aerodrome["quote"]["output"]["amount_wei"] == "876388"



def test_public_token_decimals_uses_base_rpc(monkeypatch):
    import ailene.api as api

    async def fake_rpc_read(network, method, params):
        assert network == "base"
        assert method == "eth_call"
        assert params[0]["data"] == "0x313ce567"
        assert params[1] == "latest"
        return {"provider": "publicnode", "result": "0x08"}

    monkeypatch.setattr(api, "rpc_read", fake_rpc_read)
    response = TestClient(api.app).get(
        "/api/dex/token-decimals?token_address=0xcbb7c0000ab88b473b1f5afd9ef808440eed33bf"
    )
    assert response.status_code == 200
    assert response.json()["decimals"] == 8
    assert response.json()["provider"] == "publicnode"


def test_pimlico_bridge_assets_are_packaged_and_node_syntax_is_valid():
    from pathlib import Path
    import shutil
    import subprocess
    import ailene.api as api

    bridge = Path(api.__file__).resolve().parent / "bridge"
    script = bridge / "execute.mjs"
    assert script.is_file()
    assert (bridge / "package.json").is_file()
    node = shutil.which("node")
    assert node, "nodejs-wheel should provide the Node runtime"
    checked = subprocess.run([node, "--check", str(script)], capture_output=True, text=True, check=False)
    assert checked.returncode == 0, checked.stderr
