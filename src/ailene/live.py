"""Server-side Uniswap/Pimlico proxy for explicitly approved MetaMask swaps.

No wallet keys are handled here. The browser wallet signs and submits every call.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import time
from urllib.parse import parse_qs, urlparse
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx

USDC_MAINNET = "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48"
WETH_MAINNET = "0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2"
UNISWAP_URL = "https://trade-api.gateway.uniswap.org/v1"
PIMLICO_URL = "https://api.pimlico.io/v2/1/rpc"


def pimlico_rpc_url() -> str:
    """Use the configured Pimlico RPC bundle URL, or build it from its API key."""
    configured = os.getenv("PIMLICO_RPC_URL", "").strip()
    if configured:
        parsed = urlparse(configured)
        if parsed.scheme != "https" or parsed.hostname != "api.pimlico.io" or parsed.path.rstrip("/") != "/v2/1/rpc":
            raise LiveExecutionUnavailable("PIMLICO_RPC_URL must be a Pimlico Ethereum Mainnet RPC URL.")
        if not parse_qs(parsed.query).get("apikey"):
            raise LiveExecutionUnavailable("PIMLICO_RPC_URL is missing its API key.")
        return configured
    api_key = os.getenv("PIMLICO_API_KEY", "")
    if not api_key:
        raise LiveExecutionUnavailable("Pimlico RPC bundle or API key is not configured.")
    return f"{PIMLICO_URL}?apikey={api_key}"


def pimlico_policy_id() -> str:
    configured = os.getenv("PIMLICO_SPONSORSHIP_POLICY_ID", "").strip()
    if configured:
        return configured
    rpc_url = os.getenv("PIMLICO_RPC_URL", "").strip()
    if rpc_url:
        return parse_qs(urlparse(rpc_url).query).get("sponsorshipPolicyId", [""])[0]
    return ""


class LiveExecutionUnavailable(RuntimeError):
    pass


def live_is_configured() -> bool:
    operator_token = os.getenv("LIVE_OPERATOR_TOKEN", "")
    return (
        os.getenv("LIVE_TRADING_ENABLED", "").lower() == "true"
        and len(operator_token) >= 32
        and operator_token != "replace-with-a-long-random-secret"
        and bool(os.getenv("UNISWAP_API_KEY"))
        and bool(os.getenv("PIMLICO_API_KEY") or os.getenv("PIMLICO_RPC_URL"))
        and bool(pimlico_policy_id())
    )


def require_live_configuration() -> None:
    if not live_is_configured():
        raise LiveExecutionUnavailable(
            "Live execution is disabled or missing operator, Uniswap, or Pimlico sponsorship configuration."
        )


def validate_amount_usdc(value: str) -> str:
    try:
        amount = Decimal(value)
    except (InvalidOperation, TypeError):
        raise ValueError("amount_usdc must be a positive decimal amount") from None
    if not amount.is_finite() or amount <= 0 or amount.as_tuple().exponent < -6:
        raise ValueError("amount_usdc must be positive and use no more than 6 decimal places")
    return str(int(amount * Decimal(1_000_000)))


def validate_address(value: str, field: str) -> str:
    if not re.fullmatch(r"0x[a-fA-F0-9]{40}", value or ""):
        raise ValueError(f"{field} must be a 20-byte EVM address")
    return value


def authorize_operator(authorization: str | None) -> None:
    require_live_configuration()
    expected = os.environ["LIVE_OPERATOR_TOKEN"]
    supplied = (authorization or "").removeprefix("Bearer ").strip()
    if not supplied or not hmac.compare_digest(supplied, expected):
        raise PermissionError("A valid AILENE operator token is required.")


def make_paymaster_proxy_token(now: int | None = None) -> tuple[int, str]:
    """Create a five-minute, chain-1-scoped token for the wallet paymaster proxy URL."""
    require_live_configuration()
    expiry = (now if now is not None else int(time.time())) + 300
    secret = os.environ["LIVE_OPERATOR_TOKEN"].encode()
    signature = hmac.new(secret, f"ethereum-mainnet:{expiry}".encode(), hashlib.sha256).hexdigest()
    return expiry, signature


def verify_paymaster_proxy_token(expiry: int, signature: str, now: int | None = None) -> bool:
    if expiry < (now if now is not None else int(time.time())) or expiry > (now if now is not None else int(time.time())) + 300:
        return False
    secret = os.getenv("LIVE_OPERATOR_TOKEN", "").encode()
    expected = hmac.new(secret, f"ethereum-mainnet:{expiry}".encode(), hashlib.sha256).hexdigest()
    return bool(secret) and hmac.compare_digest(signature, expected)


async def uniswap_post(endpoint: str, payload: dict[str, Any]) -> dict[str, Any]:
    require_live_configuration()
    headers = {
        "x-api-key": os.environ["UNISWAP_API_KEY"],
        "accept": "application/json",
        "content-type": "application/json",
    }
    async with httpx.AsyncClient(timeout=25.0) as client:
        response = await client.post(f"{UNISWAP_URL}/{endpoint}", headers=headers, json=payload)
        response.raise_for_status()
        return response.json()


async def pimlico_proxy(payload: Any) -> tuple[int, Any]:
    require_live_configuration()
    allowed_methods = {"pm_getPaymasterData", "pm_getPaymasterStubData"}
    requests = payload if isinstance(payload, list) else [payload]
    policy_id = pimlico_policy_id()
    if not policy_id:
        raise LiveExecutionUnavailable("PIMLICO_SPONSORSHIP_POLICY_ID is required for sponsored gas.")
    if not requests:
        raise ValueError("A Pimlico paymaster JSON-RPC request is required.")
    for item in requests:
        if not isinstance(item, dict) or item.get("method") not in allowed_methods:
            raise ValueError("Only Pimlico ERC-7677 paymaster-data RPC methods are allowed.")
        params = item.get("params")
        if not isinstance(params, list) or len(params) != 4:
            raise ValueError("ERC-7677 requests must include user operation, entry point, chain ID, and context.")
        chain_id = str(params[2]).lower()
        if chain_id not in {"0x1", "1"}:
            raise ValueError("Pimlico sponsorship proxy is restricted to Ethereum Mainnet (chain ID 1).")
        context = params[3]
        if not isinstance(context, dict):
            raise ValueError("Pimlico sponsorship context must be an object.")
        if context.get("sponsorshipPolicyId") != policy_id:
            raise ValueError("Request does not use the configured Pimlico sponsorship policy.")
    url = pimlico_rpc_url()
    async with httpx.AsyncClient(timeout=25.0) as client:
        response = await client.post(url, json=payload)
        try:
            data = response.json()
        except ValueError:
            data = {"error": "Pimlico returned a non-JSON response"}
        return response.status_code, data
