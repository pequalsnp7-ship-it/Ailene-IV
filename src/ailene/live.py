"""Server-side Uniswap/Pimlico proxy and protected MetaMask signer loader."""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx
from eth_account import Account

USDC_MAINNET = "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48"
WETH_MAINNET = "0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2"
USDC_BASE = "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"
WETH_BASE = "0x4200000000000000000000000000000000000006"
AUTHORIZED_WALLET = "0x8512c7F04e430020b7Bd1bE4840AC968c62cc6f1"
UNISWAP_URL = "https://trade-api.gateway.uniswap.org/v1"

CHAIN_CONFIG = {
    1: {
        "name": "Ethereum Mainnet",
        "slug": "ethereum",
        "pimlico_path": "1",
        "rpc_env": "PIMLICO_RPC_URL",
        "policy_env": "PIMLICO_SPONSORSHIP_POLICY_ID",
        "usdc": USDC_MAINNET,
        "weth": WETH_MAINNET,
    },
    8453: {
        "name": "Base",
        "slug": "base",
        "pimlico_path": "8453",
        "rpc_env": "PIMLICO_BASE_RPC_URL",
        "policy_env": "PIMLICO_BASE_SPONSORSHIP_POLICY_ID",
        "usdc": USDC_BASE,
        "weth": WETH_BASE,
    },
}


class LiveExecutionUnavailable(RuntimeError):
    pass


def chain_config(chain_id: int) -> dict[str, str]:
    try:
        return CHAIN_CONFIG[int(chain_id)]
    except (KeyError, TypeError, ValueError):
        raise LiveExecutionUnavailable("Only Ethereum Mainnet (1) and Base (8453) are enabled for live swaps.") from None


def config_value(name: str, default: str = "") -> str:
    """Read a setting from the environment or its Render Secret File."""
    value = os.getenv(name, "").strip()
    if value:
        return value
    path = os.getenv(f"{name}_FILE", f"/etc/secrets/{name}").strip()
    if not path:
        return default
    try:
        return Path(path).read_text(encoding="utf-8").strip() or default
    except (OSError, ValueError):
        return default




def config_source_status(name: str) -> dict[str, Any]:
    """Return secret-source presence metadata only; never return secret values."""
    env_present = bool(os.getenv(name, "").strip())
    override = os.getenv(f"{name}_FILE", "").strip()
    path = override or f"/etc/secrets/{name}"
    try:
        file_present = Path(path).is_file() and Path(path).stat().st_size > 0
    except OSError:
        file_present = False
    return {
        "environment_present": env_present,
        "file_override_configured": bool(override),
        "secret_file_present": file_present,
        "source": "environment" if env_present else ("secret_file" if file_present else "unresolved"),
    }

def load_metamask_account():
    """Load the MetaMask EOA key from a protected env var or Render Secret File.

    Preferred Render Secret File name: METAMASK_PRIVATE_KEY, mounted at
    /etc/secrets/METAMASK_PRIVATE_KEY. An alternate path can be supplied with
    METAMASK_PRIVATE_KEY_FILE. The key is never returned by any API or logged.
    """
    private_key = os.getenv("METAMASK_PRIVATE_KEY", "").strip()
    if not private_key:
        secret_path = os.getenv(
            "METAMASK_PRIVATE_KEY_FILE", "/etc/secrets/METAMASK_PRIVATE_KEY"
        ).strip()
        try:
            private_key = Path(secret_path).read_text(encoding="utf-8").strip()
        except (OSError, ValueError):
            raise LiveExecutionUnavailable(
                "MetaMask signing key file is not mounted; add the METAMASK_PRIVATE_KEY file to Render."
            ) from None
    if private_key.startswith("0x"):
        private_key = private_key[2:]
    if not re.fullmatch(r"[0-9a-fA-F]{64}", private_key):
        raise LiveExecutionUnavailable("MetaMask signing key has an invalid format.")
    try:
        account = Account.from_key(private_key)
    except (ValueError, TypeError):
        raise LiveExecutionUnavailable("MetaMask signing key could not be loaded.") from None
    if account.address.lower() != AUTHORIZED_WALLET.lower():
        raise LiveExecutionUnavailable(
            "MetaMask signer address does not match this deployment's authorized wallet."
        )
    return account


def metamask_signer_status() -> dict[str, Any]:
    """Return safe signer readiness metadata without exposing the private key."""
    try:
        account = load_metamask_account()
    except LiveExecutionUnavailable as exc:
        return {"configured": False, "matches_authorized_wallet": False, "error": str(exc)}
    return {
        "configured": True,
        "matches_authorized_wallet": True,
        "address": account.address,
        "chain_id": 8453,
        "signing_mode": "server-side EOA key loaded; EIP-7702 Simple7702Account + Pimlico EntryPoint 0.8",
    }


def pimlico_rpc_url(chain_id: int = 1) -> str:
    """Resolve a chain-scoped Pimlico RPC URL without crossing sponsorship networks."""
    config = chain_config(chain_id)
    configured = config_value(config["rpc_env"])
    if configured:
        parsed = urlparse(configured)
        expected_path = f"/v2/{config['pimlico_path']}/rpc"
        if parsed.scheme != "https" or parsed.hostname != "api.pimlico.io" or parsed.path.rstrip("/") != expected_path:
            raise LiveExecutionUnavailable(f"{config['rpc_env']} must be a Pimlico {config['name']} RPC URL.")
        if not parse_qs(parsed.query).get("apikey"):
            raise LiveExecutionUnavailable(f"{config['rpc_env']} is missing its API key.")
        return configured
    api_key = config_value("PIMLICO_API_KEY")
    if not api_key:
        raise LiveExecutionUnavailable("PIMLICO_API_KEY or a chain-specific Pimlico RPC URL is required.")
    return f"https://api.pimlico.io/v2/{config['pimlico_path']}/rpc?apikey={api_key}"


def pimlico_policy_id(chain_id: int = 1) -> str:
    """Resolve the sponsorship policy from an explicit secret or the configured RPC URL.

    Render commonly stores the complete Pimlico RPC URL (including its policy query
    parameter) as a Secret File. Resolve that exact URL through config_value so
    environment variables and mounted Secret Files follow the same path.
    """
    config = chain_config(chain_id)
    configured = config_value(config["policy_env"])
    if configured:
        return configured.strip()

    rpc_url = config_value(config["rpc_env"])
    if not rpc_url:
        return ""

    try:
        query = parse_qs(urlparse(rpc_url).query, keep_blank_values=False)
    except (TypeError, ValueError):
        return ""

    # Accept canonical Pimlico spelling and common case/underscore variants.
    for key, values in query.items():
        normalized = re.sub(r"[^a-z]", "", key.lower())
        if normalized in {"sponsorshippolicyid", "policyid"}:
            value = next((v.strip() for v in values if v and v.strip()), "")
            if value:
                return value
    return ""


def live_is_configured(chain_id: int = 1) -> bool:
    try:
        chain_config(chain_id)
        pimlico_rpc_url(chain_id)
    except LiveExecutionUnavailable:
        return False
    operator_token = config_value("LIVE_OPERATOR_TOKEN")
    return (
        os.getenv("LIVE_TRADING_ENABLED", "").lower() == "true"
        and len(operator_token) >= 32
        and operator_token != "replace-with-a-long-random-secret"
        and bool(config_value("UNISWAP_API_KEY"))
        and bool(pimlico_policy_id(chain_id))
    )


def require_live_configuration(chain_id: int = 1) -> None:
    if not live_is_configured(chain_id):
        config = chain_config(chain_id)
        raise LiveExecutionUnavailable(
            f"Live execution for {config['name']} is disabled or missing operator, Uniswap, or chain-specific Pimlico sponsorship configuration."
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


def authorize_operator(authorization: str | None, chain_id: int = 1) -> None:
    require_live_configuration(chain_id)
    expected = config_value("LIVE_OPERATOR_TOKEN")
    if not expected:
        raise LiveExecutionUnavailable("LIVE_OPERATOR_TOKEN is not configured.")
    supplied = (authorization or "").removeprefix("Bearer ").strip()
    if not supplied or not hmac.compare_digest(supplied, expected):
        raise PermissionError("A valid AILENE operator token is required.")


def make_paymaster_proxy_token(chain_id: int = 1, now: int | None = None) -> tuple[int, str]:
    """Create a five-minute, chain-scoped token for the wallet paymaster proxy URL."""
    require_live_configuration(chain_id)
    config = chain_config(chain_id)
    expiry = (now if now is not None else int(time.time())) + 300
    secret = config_value("LIVE_OPERATOR_TOKEN").encode()
    signature = hmac.new(secret, f"{config['slug']}:{expiry}".encode(), hashlib.sha256).hexdigest()
    return expiry, signature


def verify_paymaster_proxy_token(
    expiry: int, signature: str, chain_id: int = 1, now: int | None = None
) -> bool:
    try:
        config = chain_config(chain_id)
    except LiveExecutionUnavailable:
        return False
    current = now if now is not None else int(time.time())
    if expiry < current or expiry > current + 300:
        return False
    secret = config_value("LIVE_OPERATOR_TOKEN").encode()
    expected = hmac.new(secret, f"{config['slug']}:{expiry}".encode(), hashlib.sha256).hexdigest()
    return bool(secret) and hmac.compare_digest(signature, expected)


async def uniswap_post(endpoint: str, payload: dict[str, Any]) -> dict[str, Any]:
    require_live_configuration(int(payload.get("chainId") or payload.get("tokenInChainId") or 1))
    headers = {
        "x-api-key": config_value("UNISWAP_API_KEY"),
        "accept": "application/json",
        "content-type": "application/json",
    }
    async with httpx.AsyncClient(timeout=25.0) as client:
        response = await client.post(f"{UNISWAP_URL}/{endpoint}", headers=headers, json=payload)
        response.raise_for_status()
        return response.json()


async def pimlico_proxy(payload: Any, chain_id: int = 1) -> tuple[int, Any]:
    require_live_configuration(chain_id)
    allowed_methods = {"pm_getPaymasterData", "pm_getPaymasterStubData"}
    requests = payload if isinstance(payload, list) else [payload]
    policy_id = pimlico_policy_id(chain_id)
    if not policy_id:
        raise LiveExecutionUnavailable(f"{chain_config(chain_id)['policy_env']} is required for sponsored gas on this chain.")
    if not requests:
        raise ValueError("A Pimlico paymaster JSON-RPC request is required.")
    for item in requests:
        if not isinstance(item, dict) or item.get("method") not in allowed_methods:
            raise ValueError("Only Pimlico ERC-7677 paymaster-data RPC methods are allowed.")
        params = item.get("params")
        if not isinstance(params, list) or len(params) != 4:
            raise ValueError("ERC-7677 requests must include user operation, entry point, chain ID, and context.")
        requested_chain = str(params[2]).lower()
        expected_chain = hex(chain_id)
        if requested_chain not in {expected_chain, str(chain_id)}:
            raise ValueError(f"Pimlico sponsorship proxy is restricted to chain ID {chain_id}.")
        context = params[3]
        if not isinstance(context, dict):
            raise ValueError("Pimlico sponsorship context must be an object.")
        if context.get("sponsorshipPolicyId") != policy_id:
            raise ValueError("Request does not use the configured chain-specific Pimlico sponsorship policy.")
    url = pimlico_rpc_url(chain_id)
    async with httpx.AsyncClient(timeout=25.0) as client:
        response = await client.post(url, json=payload)
        try:
            data = response.json()
        except ValueError:
            data = {"error": "Pimlico returned a non-JSON response"}
        return response.status_code, data
