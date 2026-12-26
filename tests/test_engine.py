from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from ailene.engine import analyze_opportunity
from ailene.models import MarketQuote, OpportunityRequest, TraderProfile
from ailene.paper import PaperBroker
from ailene.risk import RiskLimits, evaluate


def quote(venue: str, price: str) -> MarketQuote:
    return MarketQuote(
        venue=venue, chain="base", token_in="WETH", token_out="USDC",
        buy_price=Decimal(price), sell_price=Decimal(price),
        fee_bps=Decimal("5"), observed_at=datetime.now(timezone.utc),
    )


def request() -> OpportunityRequest:
    return OpportunityRequest(
        buy=quote("uniswap", "2000"),
        sell=quote("sushiswap", "2020"),
        notional_usd=Decimal("100"),
        estimated_gas_usd=Decimal("0.05"),
        estimated_slippage_bps=Decimal("10"),
    )


def test_net_edge_accounts_for_fees_gas_and_slippage():
    opportunity = analyze_opportunity(request())
    assert opportunity.gross_spread_bps == Decimal("100.00")
    assert opportunity.total_cost_bps == Decimal("25.00")
    assert opportunity.net_edge_bps == Decimal("75.00")
    assert opportunity.estimated_net_profit_usd == Decimal("0.7500")


def test_risk_gate_rejects_position_above_limit():
    req = request()
    req.notional_usd = Decimal("1000")
    opportunity = analyze_opportunity(req)
    decision = evaluate(
        opportunity, RiskLimits(max_position_usd=Decimal("250")),
        estimated_slippage_bps=req.estimated_slippage_bps,
    )
    assert not decision.approved
    assert "position exceeds maximum notional" in decision.reasons


def test_profiles_cannot_bypass_same_risk_gate():
    opportunity = analyze_opportunity(request())
    limits = RiskLimits(min_net_edge_bps=Decimal("80"))
    decisions = [
        evaluate(opportunity, limits, estimated_slippage_bps=Decimal("10"), profile=p)
        for p in TraderProfile
    ]
    assert decisions[0] == decisions[1]
    assert not decisions[0].approved


def test_paper_broker_records_simulation_only():
    opportunity = analyze_opportunity(request())
    decision = evaluate(opportunity, RiskLimits(), estimated_slippage_bps=Decimal("10"))
    trade = PaperBroker().execute(opportunity, decision, TraderProfile.NORMAL)
    assert trade.status == "SIMULATED"
    assert trade.live_transaction_hash is None


def test_stale_quotes_are_rejected():
    old = datetime.now(timezone.utc) - timedelta(minutes=5)
    req = request()
    req.buy = MarketQuote(**{**req.buy.model_dump(), "observed_at": old})
    req.sell = MarketQuote(**{**req.sell.model_dump(), "observed_at": old})
    opportunity = analyze_opportunity(req)
    decision = evaluate(opportunity, RiskLimits(), estimated_slippage_bps=Decimal("10"))
    assert opportunity.is_stale
    assert not decision.approved


def test_daily_loss_limit_rejects_at_threshold():
    opportunity = analyze_opportunity(request())
    decision = evaluate(
        opportunity,
        RiskLimits(max_daily_loss_usd=Decimal("50")),
        estimated_slippage_bps=Decimal("10"),
        daily_pnl_usd=Decimal("-50"),
    )
    assert not decision.approved
    assert "daily loss limit reached" in decision.reasons
