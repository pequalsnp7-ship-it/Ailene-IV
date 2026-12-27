from ailene.live import (
    make_paymaster_proxy_token,
    validate_address,
    validate_amount_usdc,
    verify_paymaster_proxy_token,
)


def test_usdc_amount_converts_to_base_units():
    assert validate_amount_usdc("5") == "5000000"
    assert validate_amount_usdc("0.000001") == "1"


def test_amount_rejects_invalid_precision_and_nonpositive_values():
    for value in ("0", "-1", "1.0000001", "NaN", "not-a-number"):
        try:
            validate_amount_usdc(value)
        except ValueError:
            pass
        else:
            raise AssertionError(f"accepted invalid amount: {value}")


def test_address_validation():
    assert validate_address("0x" + "a" * 40, "token_out").endswith("a" * 40)
    try:
        validate_address("not-an-address", "token_out")
    except ValueError:
        pass
    else:
        raise AssertionError("invalid address accepted")


def test_paymaster_proxy_token_is_short_lived(monkeypatch):
    monkeypatch.setenv("LIVE_TRADING_ENABLED", "true")
    monkeypatch.setenv("LIVE_OPERATOR_TOKEN", "test-secret-that-is-long-enough-for-live-mode")
    monkeypatch.setenv("UNISWAP_API_KEY", "uniswap-test")
    monkeypatch.setenv("PIMLICO_API_KEY", "pimlico-test")
    monkeypatch.setenv("PIMLICO_SPONSORSHIP_POLICY_ID", "sp_test_policy")
    expiry, signature = make_paymaster_proxy_token(now=1000)
    assert expiry == 1300
    assert verify_paymaster_proxy_token(expiry, signature, now=1001)
    assert not verify_paymaster_proxy_token(expiry, signature, now=1301)
    assert not verify_paymaster_proxy_token(expiry, "wrong", now=1001)


def test_base_chain_configuration_and_pimlico_endpoint(monkeypatch):
    from ailene.live import (
        USDC_BASE,
        WETH_BASE,
        chain_config,
        pimlico_rpc_url,
        pimlico_policy_id,
        make_paymaster_proxy_token,
        verify_paymaster_proxy_token,
    )

    assert chain_config(8453)["usdc"] == USDC_BASE
    assert chain_config(8453)["weth"] == WETH_BASE
    monkeypatch.setenv("LIVE_TRADING_ENABLED", "true")
    monkeypatch.setenv("LIVE_OPERATOR_TOKEN", "test-secret-that-is-long-enough-for-live-mode")
    monkeypatch.setenv("UNISWAP_API_KEY", "uniswap-test")
    monkeypatch.setenv("PIMLICO_API_KEY", "pimlico-test")
    monkeypatch.setenv("PIMLICO_BASE_SPONSORSHIP_POLICY_ID", "sp_base_test")
    assert pimlico_rpc_url(8453) == "https://api.pimlico.io/v2/8453/rpc?apikey=pimlico-test"
    assert pimlico_policy_id(8453) == "sp_base_test"
    expiry, signature = make_paymaster_proxy_token(8453, now=1000)
    assert verify_paymaster_proxy_token(expiry, signature, 8453, now=1001)
    assert not verify_paymaster_proxy_token(expiry, signature, 1, now=1001)


def test_base_configuration_does_not_fall_back_to_ethereum_policy(monkeypatch):
    from ailene.live import pimlico_policy_id

    monkeypatch.setenv("PIMLICO_SPONSORSHIP_POLICY_ID", "sp_ethereum_only")
    monkeypatch.delenv("PIMLICO_BASE_SPONSORSHIP_POLICY_ID", raising=False)
    monkeypatch.delenv("PIMLICO_BASE_RPC_URL", raising=False)
    assert pimlico_policy_id(8453) == ""


def test_live_swap_request_defaults_to_base():
    from ailene.api import LiveSwapRequest, _validate_live_request
    from ailene.live import USDC_BASE, WETH_BASE

    request = LiveSwapRequest(wallet_address="0x" + "1" * 40)
    wallet, token_out, amount, chain_id, token_in = _validate_live_request(request)
    assert wallet == "0x" + "1" * 40
    assert token_out == WETH_BASE
    assert amount == "5000000"
    assert chain_id == 8453
    assert token_in == USDC_BASE


def test_base_live_route_gate_stays_closed_until_m311_is_connected():
    import pytest
    from fastapi import HTTPException
    from ailene.api import _require_m311_live_route_gate

    with pytest.raises(HTTPException) as exc:
        _require_m311_live_route_gate(8453)
    assert exc.value.status_code == 503
    assert "$25" in exc.value.detail
    _require_m311_live_route_gate(1)
