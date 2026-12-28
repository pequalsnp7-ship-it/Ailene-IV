from fastapi.testclient import TestClient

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
    response = TestClient(api.app).post(
        "/api/live/arbitrage/second-leg",
        headers={"Authorization": "Bearer " + "x" * 40},
        json=payload(),
    )
    assert response.status_code == 200
    result = response.json()
    assert result["eligible"] is True
    assert result["estimated_net_profit_usd"] > "0"
    assert result["buy_venue"] == "Uniswap"
    assert result["sell_venue"] == "Sushi"
    assert result["approval_call"]["to"] == api.WETH_BASE
    assert result["swap_call"]["to"] == "0x2222222222222222222222222222222222222222"


def test_second_leg_prunes_negative_net_profit_without_calldata(monkeypatch):
    configure(monkeypatch)
    body = payload()
    body["initial_amount_usdc"] = "127000000"
    response = TestClient(api.app).post(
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
    response = TestClient(api.app).post(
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

    response = TestClient(api.app).post(
        "/api/live/execute",
        headers={"Authorization": "Bearer " + "x" * 40},
        json={"wallet_address": api.AUTHORIZED_WALLET, "chain_id": 8453, "amount_usdc": "5"},
    )
    assert response.status_code == 200
    assert response.json()["state"] == "confirmed"
    assert response.json()["execution"]["transactionHash"] == "0x" + "ab" * 32
    assert response.json()["m311"]["verified"] is True
    assert response.json()["m311"]["factors"]["sponsorship_available"] is True
    assert response.json()["m311"]["gas_cost_known_is_telemetry_only"] is True
    assert submitted["wallet"] == api.AUTHORIZED_WALLET
    assert len(submitted["calls"]) == 4
    assert submitted["calls"][0]["to"] == api.USDC_BASE
    assert submitted["calls"][1]["to"] == "0x4444444444444444444444444444444444444444"
    assert submitted["calls"][2]["to"] == api.WETH_BASE
    assert submitted["calls"][3]["to"] == "0x5555555555555555555555555555555555555555"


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

    response = TestClient(api.app).post(
        "/api/live/execute",
        headers={"Authorization": "Bearer " + "x" * 40},
        json={"wallet_address": api.AUTHORIZED_WALLET, "chain_id": 8453, "amount_usdc": "5"},
    )
    assert response.status_code == 200
    assert response.json()["state"] == "pruned"
