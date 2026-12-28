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
                "from": "0x1111111111111111111111111111111111111111",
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
        "wallet_address": "0x1111111111111111111111111111111111111111",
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
