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
