import os
from decimal import Decimal
from fastapi import FastAPI, HTTPException\nfrom fastapi.responses import FileResponse\nfrom pathlib import Path

from .automation import AutomationController
from .engine import analyze_opportunity
from .gemini_agent import review_opportunity
from .models import OpportunityRequest, TraderProfile
from .paper import PaperBroker
from .risk import RiskLimits, evaluate

app = FastAPI(title="AILENE IV API", version="0.2.0", description="Paper-first arbitrage research API")
broker = PaperBroker()
automation = AutomationController()
limits = RiskLimits(
    max_position_usd=Decimal(os.getenv("MAX_POSITION_USD", "250")),
    max_daily_loss_usd=Decimal(os.getenv("MAX_DAILY_LOSS_USD", "50")),
    max_slippage_bps=Decimal(os.getenv("MAX_SLIPPAGE_BPS", "50")),
    min_net_edge_bps=Decimal(os.getenv("MIN_NET_EDGE_BPS", "30")),
)


@app.get("/health")
def health() -> dict[str, str | bool]:
    return {"status": "ok", "mode": "paper", "live_trading_enabled": False}


@app.get("/api/automation/status")
def automation_status():
    return automation.status()


@app.post("/api/automation/start")
def automation_start():
    if os.getenv("TRADING_MODE", "paper").lower() != "paper":
        raise HTTPException(status_code=503, detail="Only paper mode is supported by this executor")
    if os.getenv("LIVE_TRADING_ENABLED", "false").lower() == "true":
        raise HTTPException(status_code=503, detail="Live trading is not implemented")
    return automation.start()


@app.post("/api/automation/stop")
def automation_stop():
    return automation.stop()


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


def _paper_process(request: OpportunityRequest, profile: TraderProfile):
    try:
        automation.require_running()
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    try:
        opportunity = analyze_opportunity(request)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    # Gemini is a secondary advisory gate only. It can veto a simulation,
    # but it cannot relax or replace the deterministic risk checks.
    gemini = review_opportunity(opportunity.model_dump(mode="json"))
    gemini_required = os.getenv("GEMINI_REQUIRED", "false").lower() == "true"
    if gemini_required and not gemini.get("available"):
        raise HTTPException(status_code=503, detail={"gemini": gemini, "message": "Gemini advisor required but unavailable"})
    if gemini.get("available") and gemini.get("approved") is not True:
        raise HTTPException(status_code=409, detail={"gemini": gemini, "message": "Gemini advisory gate declined the opportunity"})

    decision = evaluate(
        opportunity,
        limits,
        estimated_slippage_bps=request.estimated_slippage_bps,
        profile=profile,
    )
    if not decision.approved:
        raise HTTPException(status_code=409, detail={"approved": False, "reasons": decision.reasons})
    trade = broker.execute(opportunity, decision, profile)
    automation.record_processed()
    return {"trade": trade, "risk": decision, "gemini_advisory": gemini}


@app.post("/api/automation/submit")
def automation_submit(request: OpportunityRequest, profile: TraderProfile = TraderProfile.NORMAL):
    return _paper_process(request, profile)


@app.post("/api/paper/execute")
def paper_execute(request: OpportunityRequest, profile: TraderProfile = TraderProfile.NORMAL):
    # Legacy route now obeys the same Start/Stop control.
    return _paper_process(request, profile)


@app.get("/api/paper/history")
def paper_history():
    return broker.history()
