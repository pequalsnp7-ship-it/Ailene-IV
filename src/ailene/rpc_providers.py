"""Multi-provider public RPC discovery for AILENE IV.

The public endpoints are shared and rate-limited. The optional keyed Alchemy
endpoint is preferred when ALCHEMY_API_KEY is configured; PublicNode and
Alchemy's public gateways remain independent fallbacks.
"""
from __future__ import annotations

import asyncio
import os
import time
from typing import Any

import httpx

RPC_ENDPOINTS: dict[str, dict[str, str]] = {
    "base": {
        "alchemy_public": "https://base-mainnet.g.alchemy.com/public",
        "publicnode": "https://base-rpc.publicnode.com",
    },
    "ethereum": {
        "alchemy_public": "https://eth-mainnet.g.alchemy.com/public",
        "publicnode": "https://ethereum-rpc.publicnode.com",
    },
}
CHAIN_IDS = {"ethereum": "0x1", "base": "0x2105"}


def rpc_candidates(network: str) -> list[tuple[str, str]]:
    if network not in RPC_ENDPOINTS:
        raise ValueError("Supported RPC networks are ethereum and base.")
    candidates: list[tuple[str, str]] = []
    key = os.getenv("ALCHEMY_API_KEY", "").strip()
    if key:
        host = "eth-mainnet" if network == "ethereum" else "base-mainnet"
        candidates.append(("alchemy_keyed", f"https://{host}.g.alchemy.com/v2/{key}"))
    candidates.extend(RPC_ENDPOINTS[network].items())
    return candidates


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


async def probe_rpc_providers(network: str) -> dict[str, Any]:
    candidates = rpc_candidates(network)
    timeout = httpx.Timeout(7.0, connect=3.0)
    async with httpx.AsyncClient(timeout=timeout, limits=httpx.Limits(max_connections=8)) as client:
        results = await asyncio.gather(
            *(_probe(client, network, name, url) for name, url in candidates)
        )
    healthy = sorted(
        (item for item in results if item["ok"]),
        key=lambda item: item["latency_ms"],
    )
    return {
        "network": network,
        "chain_id": int(CHAIN_IDS[network], 16),
        "providers": results,
        "preferred_read_provider": healthy[0]["provider"] if healthy else None,
        "healthy_count": len(healthy),
        "checked_at_epoch": time.time(),
        "note": "Public RPC endpoints are shared and rate-limited; use the next healthy provider on errors or throttling.",
    }
