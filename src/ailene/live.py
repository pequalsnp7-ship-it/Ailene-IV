"""Server-side Uniswap/Pimlico proxy for explicitly approved MetaMask swaps.

No wallet keys are handled here. The browser wallet signs and submits every call.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import time
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx

USDC_MAINNET = "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48"
WETH_MAINNET = "0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2"
UNISWAP_URL = "https://trade-api.gateway.uniswap.org/v1"
PIMLICO_URL = "https://api.pimlico.io/v2/1/rpc"


class LiveExecutionUnavailable(RuntimeError):
    pass


def live_is_configured() -> bool:
    operator_token = os.getenv("LIVE_OPERATOR_TOKEN", "")
    return (
        os.getenv("LIVE_TRADING_ENABLED", "").lower() == "true"
        and len(operator_token) >= 32
        and operator_token != "replace-with-a-long-random-secret"
        and bool(os.getenv("UNISWAP_API_KEY"))
        and bool(os.getenv("PIMLICO_API_KEY"))
    )


def require_live_configuration() -> None:
    if not live_is_configured():
        raise LiveExecutionUnavailable(
            "Live execution is disabled or missing LIVE_OPERATOR_TOKEN, UNISWAP_API_KEY, or PIMLICO_API_KEY."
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
    """Forward only bounded, well-formed Ethereum-mainnet paymaster RPC requests."""
    require_live_configuration()
    allowed_methods = {"pm_getPaymasterData", "pm_getPaymasterStubData"}
    requests = payload if isinstance(payload, list) else [payload]
    if not requests or len(requests) > 8:
        raise ValueError("Paymaster proxy accepts between 1 and 8 RPC requests.")
    try:
        encoded = json.dumps(payload, separators=(",", ":"), allow_nan=False).encode()
    except (TypeError, ValueError):
        raise ValueError("Paymaster payload must be valid JSON.") from None
    if len(encoded) > 32_768:
        raise ValueError("Paymaster payload exceeds the 32 KiB limit.")

    for item in requests:
        if not isinstance(item, dict):
            raise ValueError("Each paymaster RPC request must be an object.")
        if item.get("jsonrpc") != "2.0":
            raise ValueError("Paymaster RPC requests must use JSON-RPC 2.0.")
        request_id = item.get("id")
        if isinstance(request_id, bool) or not isinstance(request_id, (str, int)):
            raise ValueError("Each paymaster RPC request must include a string or integer id.")
        if item.get("method") not in allowed_methods:
            raise ValueError("Only Pimlico paymaster-data RPC methods are allowed through this proxy.")
        params = item.get("params")
        if not isinstance(params, list) or len(params) not in (3, 4):
            raise ValueError("Paymaster RPC params must contain userOperation, entryPoint, chainId, and optional context.")
        user_operation, entry_point, chain_id = params[:3]
        if not isinstance(user_operation, dict) or not isinstance(user_operation.get("sender"), str):
            raise ValueError("Paymaster userOperation must include a sender address.")
        try:
            validate_address(user_operation["sender"], "userOperation.sender")
            validate_address(entry_point, "entryPoint")
        except ValueError as exc:
            raise ValueError(str(exc)) from None
        if isinstance(chain_id, str):
            try:
                parsed_chain_id = int(chain_id, 16) if chain_id.startswith("0x") else int(chain_id)
            except ValueError:
                parsed_chain_id = -1
        elif isinstance(chain_id, int) and not isinstance(chain_id, bool):
            parsed_chain_id = chain_id
        else:
            parsed_chain_id = -1
        if parsed_chain_id != 1:
            raise ValueError("Only Ethereum Mainnet (chain ID 1) is allowed.")
        if len(params) == 4 and not isinstance(params[3], dict):
            raise ValueError("Paymaster context must be an object when supplied.")

    url = f"{PIMLICO_URL}?apikey={os.environ['PIMLICO_API_KEY']}"
    async with httpx.AsyncClient(timeout=25.0) as client:
        response = await client.post(url, content=encoded, headers={"content-type": "application/json"})
        try:
            data = response.json()
        except ValueError:
            data = {"error": "Pimlico returned a non-JSON response"}
        return response.status_code, data
