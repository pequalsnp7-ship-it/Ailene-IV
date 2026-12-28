import asyncio

import pytest
from fastapi import HTTPException

from ailene import api


@pytest.fixture
def trade_request():
    return api.LiveSwapRequest(
        wallet_address="0x8512c7F04e430020b7Bd1bE4840AC968c62cc6f1",
        chain_id=8453,
        amount_usdc="5",
        token_out=api.WETH_BASE,
    )


def test_agent_execute_requires_human_wallet_approval(monkeypatch, trade_request):
    monkeypatch.setattr(api, "_operator", lambda *_args, **_kwargs: None)

    async def forbidden_executor(*_args, **_kwargs):
        raise AssertionError("agent endpoint must never invoke the live executor")

    monkeypatch.setattr(api, "live_execute", forbidden_executor)

    with pytest.raises(HTTPException) as exc:
        asyncio.run(api.agent_execute(trade_request, "Bearer test"))

    assert exc.value.status_code == 403
    assert "Human approval required" in exc.value.detail
    assert "No transaction was submitted" in exc.value.detail


def test_legacy_server_executor_is_disabled(trade_request, monkeypatch):
    monkeypatch.setattr(api, "_operator", lambda *_args, **_kwargs: None)

    with pytest.raises(HTTPException) as exc:
        asyncio.run(api.live_execute(trade_request, "Bearer test"))

    assert exc.value.status_code == 403
    assert "Human approval required" in exc.value.detail
    assert "No transaction was submitted" in exc.value.detail
