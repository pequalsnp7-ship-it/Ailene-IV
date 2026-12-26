import os
from importlib.resources import files as resource_files
from decimal import Decimal
from typing import Any

import httpx
from fastapi import Body, FastAPI, Header, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel

from .engine import analyze_opportunity
from .models import OpportunityRequest, TraderProfile
from .paper import PaperBroker
from .risk import RiskLimits, evaluate
from .live import (
    USDC_MAINNET,
    WETH_MAINNET,
    LiveExecutionUnavailable,
    authorize_operator,
    live_is_configured,
    pimlico_proxy,
    uniswap_post,
    validate_address,
    validate_amount_usdc,
    verify_paymaster_proxy_token,
)

app = FastAPI(title="AILENE IV API", version="0.2.0", description="Paper-first arbitrage research API")
broker = PaperBroker()
limits = RiskLimits(
    max_position_usd=Decimal(os.getenv("MAX_POSITION_USD", "250")),
    max_daily_loss_usd=Decimal(os.getenv("MAX_DAILY_LOSS_USD", "50")),
    max_slippage_bps=Decimal(os.getenv("MAX_SLIPPAGE_BPS", "50")),
    min_net_edge_bps=Decimal(os.getenv("MIN_NET_EDGE_BPS", "30")),
)


class LiveSwapRequest(BaseModel):
    wallet_address: str
    amount_usdc: str = "5"
    token_out: str = WETH_MAINNET


class LiveSwapBuildRequest(BaseModel):
    quote: dict[str, Any]
    permit_data: dict[str, Any] | None = None
    signature: str | None = None


def _operator(authorization: str | None) -> None:
    try:
        authorize_operator(authorization)
    except LiveExecutionUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc


def _validate_live_request(request: LiveSwapRequest) -> tuple[str, str, str]:
    try:
        wallet = validate_address(request.wallet_address, "wallet_address")
        token_out = validate_address(request.token_out, "token_out")
        amount = validate_amount_usdc(request.amount_usdc)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if token_out.lower() == USDC_MAINNET.lower():
        raise HTTPException(status_code=422, detail="Input and output tokens must differ.")
    return wallet, token_out, amount


@app.get("/health")
def health() -> dict[str, str | bool]:
    return {"status": "ok", "mode": "paper", "live_trading_enabled": live_is_configured()}


@app.get("/live")
def live_console():
    return FileResponse(str(resource_files("ailene").joinpath("static", "live-test.html")),
                        media_type="text/html")


@app.get("/api/live/status")
def live_status() -> dict[str, Any]:
    return {
        "configured": live_is_configured(),
        "chain_id": 1,
        "chain": "Ethereum Mainnet",
        "input_token": USDC_MAINNET,
        "default_output_token": os.getenv("LIVE_TEST_TOKEN_OUT", WETH_MAINNET),
        "operator_token_required": True,
        "wallet_signing": "MetaMask only; no server-side keys",
        "execution_state": "QUOTE_ONLY",
        "durable_ledger_configured": bool(os.getenv("DATABASE_URL")),
        "live_swap_construction_enabled": False,
        "execution_blockers": [
            "No durable Postgres ledger is configured for this service.",
            "The live adapter currently obtains a single-venue swap quote, not an independently verified two-venue arbitrage opportunity.",
            "Server-issued quote-bound risk approval and receipt reconciliation are not deployed.",
        ],
    }


@app.post("/api/live/check-approval")
async def live_check_approval(
    request: LiveSwapRequest,
    authorization: str | None = Header(default=None),
):
    _operator(authorization)
    wallet, token_out, amount = _validate_live_request(request)
    payload = {
        "walletAddress": wallet,
        "token": USDC_MAINNET,
        "amount": amount,
        "chainId": 1,
        "tokenOut": token_out,
        "tokenOutChainId": 1,
    }
    try:
        result = await uniswap_post("check_approval", payload)
    except httpx.HTTPStatusError as exc:
        raise HTTPException(status_code=502, detail=f"Uniswap approval check failed: {exc.response.text[:500]}") from exc
    except (httpx.HTTPError, LiveExecutionUnavailable) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return result


@app.post("/api/live/quote")
async def live_quote(
    request: LiveSwapRequest,
    authorization: str | None = Header(default=None),
):
    _operator(authorization)
    wallet, token_out, amount = _validate_live_request(request)
    payload = {
        "type": "EXACT_INPUT",
        "amount": amount,
        "tokenInChainId": 1,
        "tokenOutChainId": 1,
        "tokenIn": USDC_MAINNET,
        "tokenOut": token_out,
        "swapper": wallet,
        "slippageTolerance": 0.5,
        "protocols": ["V2", "V3", "V4"],
    }
    if Decimal(amount) / Decimal(1_000_000) > limits.max_position_usd:
        raise HTTPException(status_code=409, detail="Quote not issued: requested notional exceeds MAX_POSITION_USD.")
    try:
        result = await uniswap_post("quote", payload)
    except httpx.HTTPStatusError as exc:
        raise HTTPException(status_code=502, detail=f"Uniswap quote failed: {exc.response.text[:500]}") from exc
    except (httpx.HTTPError, LiveExecutionUnavailable) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    result["ailene_execution"] = {
        "state": "QUOTE_ONLY",
        "executable": False,
        "quote_observed_at_unix": int(__import__("time").time()),
        "reason": "A single Uniswap quote is not a verified arbitrage opportunity or execution authorization.",
    }
    return result


@app.post("/api/live/swap")
async def live_swap_build(
    request: LiveSwapBuildRequest,
    authorization: str | None = Header(default=None),
):
    _operator(authorization)
    # Fail closed: no server-issued quote-bound risk approval or durable
    # daily-loss/duplicate ledger exists yet. A client quote is not authorization.
    raise HTTPException(
        status_code=503,
        detail=(
            "Live swap construction is locked until quote-bound server risk "
            "approval and durable receipt/loss controls are deployed."
        ),
    )

@app.post("/api/live/paymaster")
async def live_paymaster_proxy(
    payload: Any = Body(...),
    expiry: int = Query(...),
    signature: str = Query(...),
):
    if not verify_paymaster_proxy_token(expiry, signature):
        raise HTTPException(status_code=401, detail="Expired or invalid paymaster proxy token.")
    try:
        status, result = await pimlico_proxy(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except (httpx.HTTPError, LiveExecutionUnavailable) as exc:
        raise HTTPException(status_code=502, detail=f"Pimlico proxy failed: {exc}") from exc
    from fastapi.responses import JSONResponse
    return JSONResponse(content=result, status_code=status)


@app.post("/api/opportunities/analyze")
def analyze(request: OpportunityRequest):
    try:
        opportunity = analyze_opportunity(request)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    decision = evaluate(
        opportunity,
        limits,
        estimated_slippage_bps=request.estimated_slippage_bps,
    )
    return {"opportunity": opportunity, "risk": decision}


@app.post("/api/helper/preflight")
def helper_preflight(request: OpportunityRequest, profile: TraderProfile = TraderProfile.NORMAL):
    """Read-only helper-agent risk preflight; never signs, broadcasts, or changes state."""
    try:
        opportunity = analyze_opportunity(request)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    decision = evaluate(
        opportunity,
        limits,
        estimated_slippage_bps=request.estimated_slippage_bps,
        profile=profile,
    )
    return {
        "agent_mode": "READ_ONLY",
        "can_sign": False,
        "can_broadcast": False,
        "profile": profile.value,
        "opportunity": opportunity,
        "risk": decision,
        "action": "ADVISORY_ONLY" if decision.approved else "BLOCK",
    }


@app.post("/api/paper/execute")
def paper_execute(request: OpportunityRequest, profile: TraderProfile = TraderProfile.NORMAL):
    try:
        opportunity = analyze_opportunity(request)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    decision = evaluate(
        opportunity,
        limits,
        estimated_slippage_bps=request.estimated_slippage_bps,
        profile=profile,
    )
    if not decision.approved:
        raise HTTPException(status_code=409, detail={"approved": False, "reasons": decision.reasons})
    return broker.execute(opportunity, decision, profile)


@app.get("/api/paper/history")
def paper_history():
    return broker.history()
