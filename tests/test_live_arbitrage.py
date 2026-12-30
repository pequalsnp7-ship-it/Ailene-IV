from fastapi.testclient import TestClient
from decimal import Decimal

import ailene.api as api


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


class FakeClient:
    async def get(self, url, params=None, headers=None):
        assert url == "https://api.sushi.com/swap/v7/8453"
        assert params["tokenIn"] == api.WETH_BASE
        assert params["tokenOut"] == api.USDC_BASE
        assert params["simulate"] == "true"
        return FakeResponse({
            "status": "Success",
            "assumedAmountOut": "126000000",
            "tx": {
                "from": api.AUTHORIZED_WALLET,
                "to": "0x2222222222222222222222222222222222222222",
                "data": "0x12345678",
                "value": "0",
                "gas": "0x186a0",
                "gasPrice": "0x3b9aca00",
            },
        })

    async def post(self, url, json=None, headers=None):
        if json["method"] == "eth_estimateGas":
            return FakeResponse({"result": "0xb000"})
        if json["method"] == "eth_gasPrice":
            return FakeResponse({"result": "0x3b9aca00"})
        raise AssertionError(json)


def configure(monkeypatch):
    monkeypatch.setenv("AILENE_ACCESS_PASSWORD", "test-access-password")
    monkeypatch.setenv("AILENE_SESSION_SECRET", "s" * 48)
    monkeypatch.setenv("LIVE_TRADING_ENABLED", "true")
    monkeypatch.setenv("LIVE_OPERATOR_TOKEN", "x" * 40)
    monkeypatch.setenv("UNISWAP_API_KEY", "uniswap-test")
    monkeypatch.setenv("PIMLICO_API_KEY", "pimlico-test")
    monkeypatch.setenv("PIMLICO_BASE_SPONSORSHIP_POLICY_ID", "sp_base_test")
    monkeypatch.setattr(api, "_provider_client", lambda: FakeClient())

    async def reference(token_out, chain_id, token_in):
        return {
            "provider": "CoinGecko",
            "chain": "base",
            "usdc": {"price_usd": 1.0},
            "token_out": {"address": token_out, "price_usd": 2000.0},
        }

    monkeypatch.setattr(api, "_coingecko_reference_prices", reference)


def authenticated_client():
    client = TestClient(api.app, base_url="https://testserver")
    response = client.post("/api/auth/login", json={"password": "test-access-password"})
    assert response.status_code == 200
    return client


def payload():
    return {
        "wallet_address": api.AUTHORIZED_WALLET,
        "chain_id": 8453,
        "token_in": api.WETH_BASE,
        "amount_in": "50000000000000000",
        "initial_amount_usdc": "100000000",
        "first_leg_gas_fee_wei": "1000000000000",
        "first_leg_approval_gas_fee_wei": "0",
    }


def test_atomic_second_leg_is_returned_when_net_profit_is_positive(monkeypatch):
    configure(monkeypatch)
    response = authenticated_client().post(
        "/api/live/arbitrage/second-leg",
        headers={"Authorization": "Bearer " + "x" * 40},
        json=payload(),
    )
    assert response.status_code == 200
    result = response.json()
    assert result["eligible"] is True
    assert result["m311_decision"]["eligible"] is True
    assert result["m311_decision"]["verifier_passed"] is True
    assert result["m311_decision"]["receipt_sha256"]
    assert result["decision_authority"].startswith("M-311 Boolean gate")
    assert result["estimated_net_profit_usd"] > "0"
    assert result["buy_venue"] == "Uniswap"
    assert result["sell_venue"] == "Sushi"
    assert result["approval_call"]["to"] == api.WETH_BASE
    assert result["swap_call"]["to"] == "0x2222222222222222222222222222222222222222"


def test_second_leg_prunes_negative_net_profit_without_calldata(monkeypatch):
    configure(monkeypatch)
    body = payload()
    body["initial_amount_usdc"] = "127000000"
    response = authenticated_client().post(
        "/api/live/arbitrage/second-leg",
        headers={"Authorization": "Bearer " + "x" * 40},
        json=body,
    )
    assert response.status_code == 200
    result = response.json()
    assert result["eligible"] is False
    assert "approval_call" not in result
    assert "swap_call" not in result


def test_second_leg_rejects_noncanonical_intermediate_token(monkeypatch):
    configure(monkeypatch)
    body = payload()
    body["token_in"] = "0x3333333333333333333333333333333333333333"
    response = authenticated_client().post(
        "/api/live/arbitrage/second-leg",
        headers={"Authorization": "Bearer " + "x" * 40},
        json=body,
    )
    assert response.status_code == 422


def test_live_execute_submits_one_server_side_atomic_batch(monkeypatch):
    configure(monkeypatch)
    submitted = {}

    async def approval(request, authorization):
        return {
            "approval": {"to": api.USDC_BASE, "data": "0x1111", "value": "0"},
            "cancel": None,
            "gasFee": "100",
        }

    async def quote(request, authorization):
        return {
            "routing": "CLASSIC",
            "quote": {"output": {"minimumAmount": "5000000000000000"}},
        }

    async def swap(request, authorization):
        return {
            "swap": {
                "to": "0x4444444444444444444444444444444444444444",
                "data": "0x2222",
                "value": "0",
            },
            "gasFee": "200",
        }

    async def second_leg(request, authorization):
        assert request.amount_in == "5000000000000000"
        return {
            "eligible": True,
            "estimated_net_profit_usd": "0.02",
            "estimated_total_sponsored_cost_usd": "0.001",
            "conservative_min_output_usdc_base_units": "5100000",
            "gas_estimate_observed_at": "2026-12-28T10:00:00+00:00",
            "buy_venue": "Uniswap",
            "sell_venue": "Sushi",
            "token_path": ["USDC", "WETH", "USDC"],
            "approval_call": {"to": api.WETH_BASE, "data": "0x3333", "value": "0"},
            "swap_call": {
                "to": "0x5555555555555555555555555555555555555555",
                "data": "0x4444",
                "value": "0",
            },
        }

    async def sponsorship_probe(chain_id=8453):
        return {"state": "sponsored", "accepted": True, "broadcast": False}

    async def submit(calls, wallet):
        submitted["calls"] = calls
        submitted["wallet"] = wallet
        return {
            "state": "confirmed",
            "success": True,
            "userOpHash": "0x" + "cd" * 32,
            "transactionHash": "0x" + "ab" * 32,
        }

    monkeypatch.setattr(api, "live_check_approval", approval)
    monkeypatch.setattr(api, "live_quote", quote)
    monkeypatch.setattr(api, "live_swap_build", swap)
    monkeypatch.setattr(api, "live_arbitrage_second_leg", second_leg)
    monkeypatch.setattr(api, "_probe_pimlico_sponsorship", sponsorship_probe)
    monkeypatch.setattr(api, "_submit_pimlico_batch", submit)

    response = authenticated_client().post(
        "/api/live/execute",
        headers={"Authorization": "Bearer " + "x" * 40},
        json={"wallet_address": api.AUTHORIZED_WALLET, "chain_id": 8453, "amount_usdc": "5"},
    )
    assert response.status_code == 403
    assert "Human approval required" in response.json()["detail"]
    assert submitted == {}


def test_live_execute_prunes_unprofitable_route_without_submission(monkeypatch):
    configure(monkeypatch)

    async def approval(request, authorization):
        return {"approval": None, "cancel": None}

    async def quote(request, authorization):
        return {
            "routing": "CLASSIC",
            "quote": {"output": {"minimumAmount": "5000000000000000"}},
        }

    async def swap(request, authorization):
        return {
            "swap": {
                "to": "0x4444444444444444444444444444444444444444",
                "data": "0x2222",
                "value": "0",
            },
            "gasFee": "200",
        }

    async def second_leg(request, authorization):
        return {"eligible": False, "estimated_net_profit_usd": "-0.01"}

    async def forbidden_submit(calls, wallet):
        raise AssertionError("Unprofitable route must not reach the UserOperation bridge.")

    monkeypatch.setattr(api, "live_check_approval", approval)
    monkeypatch.setattr(api, "live_quote", quote)
    monkeypatch.setattr(api, "live_swap_build", swap)
    monkeypatch.setattr(api, "live_arbitrage_second_leg", second_leg)
    monkeypatch.setattr(api, "_submit_pimlico_batch", forbidden_submit)

    response = authenticated_client().post(
        "/api/live/execute",
        headers={"Authorization": "Bearer " + "x" * 40},
        json={"wallet_address": api.AUTHORIZED_WALLET, "chain_id": 8453, "amount_usdc": "5"},
    )
    assert response.status_code == 403
    assert "Human approval required" in response.json()["detail"]


def test_high_gas_estimate_is_telemetry_and_does_not_prune_profitable_route(monkeypatch):
    configure(monkeypatch)
    body = payload()
    body["first_leg_gas_fee_wei"] = "1000000000000000000"
    response = authenticated_client().post(
        "/api/live/arbitrage/second-leg",
        json=body,
    )
    assert response.status_code == 200
    result = response.json()
    assert result["eligible"] is True
    assert Decimal(result["estimated_net_profit_usd"]) > Decimal("0")
    assert Decimal(result["estimated_net_profit_after_sponsored_cost_usd"]) < Decimal("0")
    assert result["gas_estimate_complete"] is True


def test_missing_gas_estimates_remain_diagnostic_only(monkeypatch):
    import httpx

    configure(monkeypatch)

    class NoGasClient(FakeClient):
        async def post(self, url, json=None, headers=None):
            raise httpx.ConnectError("diagnostic RPC unavailable")

    monkeypatch.setattr(api, "_provider_client", lambda: NoGasClient())
    body = payload()
    body["first_leg_gas_fee_wei"] = "0"
    response = authenticated_client().post(
        "/api/live/arbitrage/second-leg",
        json=body,
    )
    assert response.status_code == 200
    result = response.json()
    assert result["eligible"] is True
    assert result["estimated_net_profit_usd"] is not None
    assert result["estimated_total_sponsored_cost_usd"] is None
    assert result["gas_estimate_complete"] is False
