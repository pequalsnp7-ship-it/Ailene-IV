from ailene.rpc_providers import rpc_candidates


def test_base_rpc_pool_orders_keyed_primary_and_independent_fallbacks(monkeypatch):
    monkeypatch.setenv("ALCHEMY_API_KEY", "alchemy-test")
    monkeypatch.setenv("INFURA_API_KEY", "infura-test")
    candidates = rpc_candidates("base")
    names = [name for name, _ in candidates]
    assert names[:2] == ["alchemy_keyed", "infura_keyed"]
    assert "publicnode" in names
    assert "alchemy_public" in names
    assert "drpc" in names
    assert candidates[0][1] == "https://base-mainnet.g.alchemy.com/v2/alchemy-test"
    assert candidates[1][1] == "https://base-mainnet.infura.io/v3/infura-test"


def test_custom_chainstack_and_drpc_urls_are_optional(monkeypatch):
    monkeypatch.delenv("ALCHEMY_API_KEY", raising=False)
    monkeypatch.delenv("INFURA_API_KEY", raising=False)
    monkeypatch.setenv("BASE_CHAINSTACK_RPC_URL", "https://base.example-rpc.invalid")
    monkeypatch.setenv("BASE_DRPC_RPC_URL", "https://base.drpc.example")
    names = [name for name, _ in rpc_candidates("base")]
    assert names[:2] == ["chainstack_custom", "drpc_custom"]


def test_ethereum_rpc_candidates_use_correct_chain_hosts(monkeypatch):
    monkeypatch.setenv("ALCHEMY_API_KEY", "key")
    monkeypatch.setenv("INFURA_API_KEY", "infura")
    candidates = dict(rpc_candidates("ethereum"))
    assert candidates["alchemy_keyed"] == "https://eth-mainnet.g.alchemy.com/v2/key"
    assert candidates["infura_keyed"] == "https://ethereum-mainnet.infura.io/v3/infura"
    assert candidates["publicnode"] == "https://ethereum-rpc.publicnode.com"


def test_rpc_pool_rejects_unsupported_network():
    try:
        rpc_candidates("solana")
    except ValueError as exc:
        assert "ethereum and base" in str(exc)
    else:
        raise AssertionError("unsupported network was accepted")
