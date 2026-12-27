"""Server-side Ethereum signer for pre-authorized AILENE execution.

The private key is read only from the process environment and is never returned.
Only the current Ethereum Mainnet Uniswap Universal Router is an allowed target.
"""
from __future__ import annotations

import os
from decimal import Decimal
from typing import Any

import httpx
from eth_account import Account

UNISWAP_UNIVERSAL_ROUTER_MAINNET = "0x23617e59A5925b2A4Bf75d73ff6711cD0b29De85"
KEY_NAMES = ("AILENE_SIGNER_PRIVATE_KEY", "WALLET_PRIVATE_KEY", "PRIVATE_KEY")
RPC_NAMES = ("ETHEREUM_RPC_URL", "ALCHEMY_RPC_URL", "INFURA_RPC_URL")


class SignerUnavailable(RuntimeError):
    pass


def _secret(name_list: tuple[str, ...]) -> str:
    for name in name_list:
        value = os.getenv(name, "").strip()
        if value:
            return value
    raise SignerUnavailable("Server signer or Ethereum RPC is not configured.")


def signer_account():
    try:
        return Account.from_key(_secret(KEY_NAMES))
    except SignerUnavailable:
        raise
    except Exception as exc:
        raise SignerUnavailable("Configured signer key is invalid.") from exc


def signer_ready() -> bool:
    try:
        signer_account()
        _secret(RPC_NAMES)
        return True
    except SignerUnavailable:
        return False


async def _rpc(client: httpx.AsyncClient, url: str, method: str, params: list[Any]) -> Any:
    response = await client.post(url, json={
        "jsonrpc": "2.0", "id": 1, "method": method, "params": params
    })
    response.raise_for_status()
    payload = response.json()
    if payload.get("error"):
        raise SignerUnavailable(f"Ethereum RPC {method} failed: {payload['error'].get('message', 'unknown error')}")
    return payload.get("result")


async def sign_and_broadcast(transaction: dict[str, Any]) -> dict[str, str]:
    """Simulate, sign and broadcast a Uniswap router transaction on Ethereum Mainnet."""
    account = signer_account()
    rpc_url = _secret(RPC_NAMES)
    to = str(transaction.get("to", ""))
    if to.lower() != UNISWAP_UNIVERSAL_ROUTER_MAINNET.lower():
        raise ValueError("Transaction target is not the allowlisted Ethereum Mainnet Uniswap Universal Router.")
    data = transaction.get("data")
    if not isinstance(data, str) or not data.startswith("0x") or len(data) <= 2:
        raise ValueError("Uniswap transaction calldata is missing or invalid.")
    chain_id = transaction.get("chainId", transaction.get("chain_id", 1))
    if int(chain_id) != 1:
        raise ValueError("Only Ethereum Mainnet (chain ID 1) is enabled.")
    sender = str(transaction.get("from", account.address))
    if sender.lower() != account.address.lower():
        raise ValueError("Uniswap transaction sender does not match the configured server signer.")
    value = int(str(transaction.get("value", "0")), 16) if str(transaction.get("value", "0")).startswith("0x") else int(transaction.get("value", 0))
    async with httpx.AsyncClient(timeout=25.0) as client:
        actual_chain = int(await _rpc(client, rpc_url, "eth_chainId", []), 16)
        if actual_chain != 1:
            raise ValueError("Configured Ethereum RPC is not connected to Mainnet.")
        nonce = int(await _rpc(client, rpc_url, "eth_getTransactionCount", [account.address, "pending"]), 16)
        call = {"from": account.address, "to": to, "data": data, "value": hex(value)}
        await _rpc(client, rpc_url, "eth_call", [call, "latest"])
        estimated_gas = int(await _rpc(client, rpc_url, "eth_estimateGas", [call]), 16)
        gas_limit = max(estimated_gas + estimated_gas // 5, int(transaction.get("gasLimit", 0) or 0))
        tx: dict[str, Any] = {
            "chainId": 1, "nonce": nonce, "to": to, "value": value,
            "data": data, "gas": gas_limit,
        }
        max_fee = transaction.get("maxFeePerGas")
        priority_fee = transaction.get("maxPriorityFeePerGas")
        if max_fee and priority_fee:
            tx["type"] = 2
            tx["maxFeePerGas"] = int(str(max_fee), 16) if str(max_fee).startswith("0x") else int(max_fee)
            tx["maxPriorityFeePerGas"] = int(str(priority_fee), 16) if str(priority_fee).startswith("0x") else int(priority_fee)
        else:
            gas_price = transaction.get("gasPrice")
            if gas_price:
                tx["gasPrice"] = int(str(gas_price), 16) if str(gas_price).startswith("0x") else int(gas_price)
            else:
                tx["gasPrice"] = int(await _rpc(client, rpc_url, "eth_gasPrice", []), 16)
        signed = account.sign_transaction(tx)
        raw = signed.raw_transaction.hex()
        tx_hash = await _rpc(client, rpc_url, "eth_sendRawTransaction", [raw])
    return {"transaction_hash": tx_hash, "sender": account.address, "to": to, "chain": "Ethereum Mainnet"}
