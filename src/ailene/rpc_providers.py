"""Ordered multi-provider RPC discovery for AILENE IV.

Reads fail over in a deterministic order. Signed writes must use one selected
provider only; broadcasting the same signed transaction to several providers
can create duplicate submissions and defeat private transaction routing.
"""
from __future__ import annotations

import asyncio
import os
import time
from typing import Any

import httpx

RPC_ENDPOINTS: dict[str, dict[str, str]] = {
    "base": {
        "publicnode": "https://base-rpc.publicnode.com",
        "alchemy_public": "https://base-mainnet.g.alchemy.com/public",
        "drpc": "https://base.drpc.org",
    },
    "ethereum": {
        "publicnode": "https://ethereum-rpc.publicnode.com",
        "alchemy_public": "https://eth-mainnet.g.alchemy.com/public",
    },
}
CHAIN_IDS = {"ethereum": "0x1", "base": "0x2105"}


def rpc_candidates(network: str) -> list[tuple[str, str]]:
    """Return ordered read providers: keyed primary, independent fallbacks."""
    if network not in RPC_ENDPOINTS:
        raise ValueError("Supported RPC networks are ethereum and base.")
    host = "eth-mainnet" if network == "ethereum" else "base-mainnet"
    candidates: list[tuple[str, str]] = []
    alchemy_key = os.getenv("ALCHEMY_API_KEY", "").strip()
    if alchemy_key:
        candidates.append(("alchemy_keyed", f"https://{host}.g.alchemy.com/v2/{alchemy_key}"))

    # Independent provider endpoints follow Alchemy; optional keyed Infura is
    # inserted ahead of public endpoints when configured.
    infura_key = os.getenv("INFURA_API_KEY", "").strip()
    if infura_key:
        infura_host = "mainnet" if network == "ethereum" else "base-mainnet"
        candidates.append(("infura_keyed", f"https://{infura_host}.infura.io/v3/{infura_key}"))

    for env_name, provider_name in (
        ("BASE_CHAINSTACK_RPC_URL" if network == "base" else "ETHEREUM_CHAINSTACK_RPC_URL", "chainstack_custom"),
        ("BASE_DRPC_RPC_URL" if network == "base" else "ETHEREUM_DRPC_RPC_URL", "drpc_custom"),
    ):
        custom_url = os.getenv(env_name, "").strip()
        if custom_url.startswith("https://"):
            candidates.append((provider_name, custom_url))

    candidates.extend(RPC_ENDPOINTS[network].items())
    # Preserve order while removing accidental duplicate URLs.
    seen: set[str] = set()
    return [(name, url) for name, url in candidates if not (url in seen or seen.add(url))]


async def _probe(client: httpx.AsyncClient, network: str, name: str, url: str) -> dict[str, Any]:
    started = time.perf_counter()
    payload = [
        {"jsonrpc": "2.0", "id": 1, "method": "eth_chainId", "params": []},
        {"jsonrpc": "2.0", "id": 2, "method": "eth_blockNumber", "params": []},
    ]
    try:
        response = await client.post(url, json=payload)
        response.raise_for_status()
        body = response.json()
        if isinstance(body, dict):
            body = [body]
        values = {item.get("id"): item.get("result") for item in body if isinstance(item, dict)}
        chain_id = values.get(1)
        if chain_id != CHAIN_IDS[network]:
            raise ValueError(f"wrong chain ID: {chain_id}")
        return {
            "provider": name,
            "ok": True,
            "chain_id": int(chain_id, 16),
            "block_number": int(values[2], 16) if values.get(2) else None,
            "latency_ms": round((time.perf_counter() - started) * 1000, 1),
        }
    except Exception as exc:
        return {
            "provider": name,
            "ok": False,
            "error": str(exc)[:240],
            "latency_ms": round((time.perf_counter() - started) * 1000, 1),
        }


async def rpc_read(network: str, method: str, params: list[Any] | None = None) -> dict[str, Any]:
    """Execute a read-only JSON-RPC method, failing over in configured provider order."""
    allowed = {
        "eth_chainId", "eth_blockNumber", "eth_getBlockByNumber",
        "eth_getBalance", "eth_call", "eth_getLogs", "eth_getTransactionReceipt",
    }
    if method not in allowed:
        raise ValueError("Only allowlisted read-only Ethereum JSON-RPC methods are available.")
    candidates = rpc_candidates(network)
    errors: list[dict[str, str]] = []
    timeout = httpx.Timeout(8.0, connect=3.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        for name, url in candidates:
            try:
                response = await client.post(
                    url,
                    json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or []},
                )
                response.raise_for_status()
                body = response.json()
                if body.get("error"):
                    raise RuntimeError(str(body["error"])[:240])
                if "result" not in body:
                    raise RuntimeError("RPC response omitted result")
                return {"provider": name, "method": method, "result": body["result"], "failovers": errors}
            except Exception as exc:
                errors.append({"provider": name, "error": str(exc)[:200]})
    raise RuntimeError("All configured RPC read providers failed: " + str(errors))


async def probe_rpc_providers(network: str) -> dict[str, Any]:
    candidates = rpc_candidates(network)
    timeout = httpx.Timeout(7.0, connect=3.0)
    async with httpx.AsyncClient(timeout=timeout, limits=httpx.Limits(max_connections=8)) as client:
        results = await asyncio.gather(
            *(_probe(client, network, name, url) for name, url in candidates)
        )
    healthy = [item for item in results if item["ok"]]
    preferred = next((item["provider"] for item in results if item["ok"]), None)
    return {
        "network": network,
        "chain_id": int(CHAIN_IDS[network], 16),
        "providers": results,
        "preferred_read_provider": preferred,
        "read_failover_order": [name for name, _ in candidates],
        "healthy_count": len(healthy),
        "checked_at_epoch": time.time(),
        "write_policy": "single-provider broadcast only; never fan out signed transactions",
        "note": "Reads fail over in configured order. Shared public RPCs are rate-limited.",
    }
