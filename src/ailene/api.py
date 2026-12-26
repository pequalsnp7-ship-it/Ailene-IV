import os
from decimal import Decimal
from fastapi import FastAPI, HTTPException

from .engine import analyze_opportunity
from .models import OpportunityRequest, TraderProfile
from .paper import PaperBroker
from .risk import RiskLimits, evaluate

app = FastAPI(title="AILENE IV API", version="0.1.0", description="Paper-first arbitrage research API")
broker = PaperBroker()
limits = RiskLimits(
    max_position_usd=Decimal(os.getenv("MAX_POSITION_USD", "250")),
    max_daily_loss_usd=Decimal(os.getenv("MAX_DAILY_LOSS_USD", "50")),
    max_slippage_bps=Decimal(os.getenv("MAX_SLIPPAGE_BPS", "50")),
    min_net_edge_bps=Decimal(os.getenv("MIN_NET_EDGE_BPS", "30")),
)


@app.get("/health")
def health() -> dict[str, str | bool]:
    return {"status": "ok", "mode": "paper", "live_trading_enabled": False}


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
