import hmac
import os
from decimal import Decimal
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .automation import AutomationController
from .engine import analyze_opportunity
from .gemini_agent import review_opportunity
from .models import OpportunityRequest, TraderProfile
from .paper import PaperBroker
from .risk import RiskLimits, evaluate
from .voice_assistant import converse

app = FastAPI(title="AILENE IV API", version="0.4.1", description="Paper-first arbitrage research API")
broker = PaperBroker()
automation = AutomationController()
limits = RiskLimits(
    max_position_usd=Decimal(os.getenv("MAX_POSITION_USD", "250")),
    max_daily_loss_usd=Decimal(os.getenv("MAX_DAILY_LOSS_USD", "50")),
    max_slippage_bps=Decimal(os.getenv("MAX_SLIPPAGE_BPS", "50")),
    min_net_edge_bps=Decimal(os.getenv("MIN_NET_EDGE_BPS", "30")),
)


class VoiceMessage(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    history: list[dict] = Field(default_factory=list, max_length=12)


def require_control_access(authorization: str | None = Header(default=None)) -> None:
    expected = os.getenv("AILENE_CONTROL_TOKEN", "")
    if not expected:
        raise HTTPException(status_code=503, detail="Control access is disabled: configure AILENE_CONTROL_TOKEN")
    supplied = authorization or ""
    if not supplied.startswith("Bearer ") or not hmac.compare_digest(supplied[7:], expected):
        raise HTTPException(status_code=401, detail="Valid bearer token required")


@app.get("/", include_in_schema=False)
def automation_dashboard():
    dashboard = Path(__file__).resolve().parents[2] / "web" / "automation.html"
    return FileResponse(dashboard)


@app.get("/health")
def health() -> dict[str, str | bool]:
    return {"status": "ok", "mode": "paper", "live_trading_enabled": False}


@app.get("/api/automation/status", dependencies=[Depends(require_control_access)])
def automation_status():
    return {**automation.status(), "simulated_daily_pnl_usd": str(broker.daily_simulated_pnl())}


@app.post("/api/automation/start", dependencies=[Depends(require_control_access)])
def automation_start():
    if os.getenv("TRADING_MODE", "paper").lower() != "paper":
        raise HTTPException(status_code=503, detail="Only paper mode is supported by this executor")
    if os.getenv("LIVE_TRADING_ENABLED", "false").lower() == "true":
        raise HTTPException(status_code=503, detail="Live trading is not implemented")
    try:
        return automation.start()
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/api/automation/stop", dependencies=[Depends(require_control_access)])
def automation_stop():
    return automation.stop()


@app.post("/api/voice/chat", dependencies=[Depends(require_control_access)])
def voice_chat(request: VoiceMessage):
    status = automation.status()
    context = {
        "executor": status,
        "mode": "paper",
        "live_trading_enabled": False,
        "simulated_daily_pnl_usd": str(broker.daily_simulated_pnl()),
        "risk_limits": {
            "max_position_usd": str(limits.max_position_usd),
            "max_daily_loss_usd": str(limits.max_daily_loss_usd),
            "max_slippage_bps": str(limits.max_slippage_bps),
            "min_net_edge_bps": str(limits.min_net_edge_bps),
        },
        "gemini_advisor_configured": bool(os.getenv("GEMINI_API_KEY")),
    }
    return converse(request.message, request.history, context)


@app.post("/api/opportunities/analyze", dependencies=[Depends(require_control_access)])
def analyze(request: OpportunityRequest):
    try:
        opportunity = analyze_opportunity(request)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    daily_pnl = broker.daily_simulated_pnl()
    decision = evaluate(
        opportunity,
        limits,
        estimated_slippage_bps=request.estimated_slippage_bps,
        daily_pnl_usd=daily_pnl,
    )
    return {
        "opportunity": opportunity,
        "risk": decision,
        "simulated_daily_pnl_usd": daily_pnl,
        "note": "Analysis is advisory; final paper submission repeats risk evaluation atomically.",
    }


def _paper_process(request: OpportunityRequest, profile: TraderProfile):
    try:
        automation.begin_execution()
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    try:
        try:
            opportunity = analyze_opportunity(request)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        gemini = review_opportunity(opportunity.model_dump(mode="json"))
        gemini_required = os.getenv("GEMINI_REQUIRED", "false").lower() == "true"
        if gemini_required and not gemini.get("available"):
            raise HTTPException(status_code=503, detail={"gemini": gemini, "message": "Gemini advisor required but unavailable"})
        if gemini.get("available") and gemini.get("approved") is not True:
            raise HTTPException(status_code=409, detail={"gemini": gemini, "message": "Gemini advisory gate declined the opportunity"})

        trade, decision, daily_pnl = broker.execute_with_risk(
            opportunity,
            limits,
            estimated_slippage_bps=request.estimated_slippage_bps,
            profile=profile,
        )
        if not decision.approved or trade is None:
            raise HTTPException(status_code=409, detail={
                "approved": False,
                "reasons": decision.reasons,
                "simulated_daily_pnl_usd": str(daily_pnl),
                "projected_daily_pnl_usd": str(daily_pnl + opportunity.estimated_net_profit_usd),
            })
        automation.record_processed()
        return {"trade": trade, "risk": decision, "gemini_advisory": gemini}
    finally:
        automation.end_execution()


@app.post("/api/automation/submit", dependencies=[Depends(require_control_access)])
def automation_submit(request: OpportunityRequest, profile: TraderProfile = TraderProfile.NORMAL):
    return _paper_process(request, profile)


@app.post("/api/paper/execute", dependencies=[Depends(require_control_access)])
def paper_execute(request: OpportunityRequest, profile: TraderProfile = TraderProfile.NORMAL):
    return _paper_process(request, profile)


@app.get("/api/paper/history", dependencies=[Depends(require_control_access)])
def paper_history():
    return broker.history()
