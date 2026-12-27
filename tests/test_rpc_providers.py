from ailene.rpc_providers import rpc_candidates


def test_rpc_pool_contains_independent_public_fallbacks(monkeypatch):
    monkeypatch.delenv("ALCHEMY_API_KEY", raising=False)
    base = dict(rpc_candidates("base"))
    ethereum = dict(rpc_candidates("ethereum"))
    assert base["alchemy_public"] == "https://base-mainnet.g.alchemy.com/public"
    assert base["publicnode"] == "https://base-rpc.publicnode.com"
    assert ethereum["alchemy_public"] == "https://eth-mainnet.g.alchemy.com/public"
    assert ethereum["publicnode"] == "https://ethereum-rpc.publicnode.com"


def test_keyed_alchemy_endpoint_is_added_without_exposing_key(monkeypatch):
    monkeypatch.setenv("ALCHEMY_API_KEY", "test-key-value")
    candidates = rpc_candidates("base")
    assert candidates[0] == (
        "alchemy_keyed",
        "https://base-mainnet.g.alchemy.com/v2/test-key-value",
    )
    assert candidates[1][0] == "alchemy_public"


def test_rpc_pool_rejects_unsupported_network():
    try:
        rpc_candidates("solana")
    except ValueError as exc:
        assert "ethereum and base" in str(exc)
    else:
        raise AssertionError("unsupported network was accepted")
