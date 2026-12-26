from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from ailene.engine import analyze_opportunity
from ailene.models import MarketQuote, Opportunity, OpportunityRequest, TraderProfile
from ailene.paper import PaperBroker
from ailene.risk import RiskLimits, evaluate


def quote(venue: str, price: str, *, observed_at=None) -> MarketQuote:
    return MarketQuote(
        venue=venue, chain="base", token_in="WETH", token_out="USDC",
        buy_price=Decimal(price), sell_price=Decimal(price),
        fee_bps=Decimal("5"), observed_at=observed_at or datetime.now(timezone.utc),
    )


def request() -> OpportunityRequest:
    return OpportunityRequest(
        buy=quote("uniswap", "2000"),
        sell=quote("sushiswap", "2020"),
        notional_usd=Decimal("100"),
        estimated_gas_usd=Decimal("0.05"),
        estimated_slippage_bps=Decimal("10"),
    )


def loss_opportunity(loss: str) -> Opportunity:
    return Opportunity(
        buy_venue="uniswap", sell_venue="sushiswap", chain="base",
        token_in="WETH", token_out="USDC", notional_usd=Decimal("100"),
        gross_spread_bps=Decimal("0"), total_cost_bps=Decimal("0"),
        net_edge_bps=Decimal("100"), estimated_net_profit_usd=Decimal(loss),
        observed_at=datetime.now(timezone.utc), is_stale=False,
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
    req.buy = quote("uniswap", "2000", observed_at=old)
    req.sell = quote("sushiswap", "2020", observed_at=old)
    opportunity = analyze_opportunity(req)
    decision = evaluate(opportunity, RiskLimits(), estimated_slippage_bps=Decimal("10"))
    assert opportunity.is_stale
    assert not decision.approved


def test_future_dated_quotes_are_rejected():
    future = datetime.now(timezone.utc) + timedelta(seconds=10)
    req = request()
    req.buy = quote("uniswap", "2000", observed_at=future)
    req.sell = quote("sushiswap", "2020", observed_at=future)
    assert analyze_opportunity(req).is_stale


def test_quotes_with_excessive_timestamp_skew_are_rejected():
    now = datetime.now(timezone.utc)
    req = request()
    req.buy = quote("uniswap", "2000", observed_at=now)
    req.sell = quote("sushiswap", "2020", observed_at=now - timedelta(seconds=8))
    assert analyze_opportunity(req).is_stale


def test_daily_loss_gate_uses_projected_pnl_not_only_current_pnl():
    opportunity = loss_opportunity("-20")
    decision = evaluate(
        opportunity, RiskLimits(max_daily_loss_usd=Decimal("50")),
        estimated_slippage_bps=Decimal("0"), daily_pnl_usd=Decimal("-40"),
    )
    assert not decision.approved
    assert "trade would reach or exceed daily loss limit" in decision.reasons


def test_atomic_risk_check_prevents_concurrent_daily_loss_overshoot():
    from concurrent.futures import ThreadPoolExecutor

    broker = PaperBroker()
    limits = RiskLimits(max_daily_loss_usd=Decimal("50"), min_net_edge_bps=Decimal("0"))
    # Existing paper loss leaves only $10 of daily loss capacity.
    seed = loss_opportunity("-40")
    seed_trade, seed_decision, _ = broker.execute_with_risk(
        seed, limits, estimated_slippage_bps=Decimal("0"), profile=TraderProfile.NORMAL
    )
    assert seed_trade is not None and seed_decision.approved

    candidate = loss_opportunity("-10")
    def submit():
        return broker.execute_with_risk(
            candidate, limits, estimated_slippage_bps=Decimal("0"), profile=TraderProfile.NORMAL
        )

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: submit(), range(8)))
    approved = [result for result in results if result[0] is not None]
    rejected = [result for result in results if result[0] is None]
    assert len(approved) == 0  # projected -$50 is rejected at the threshold
    assert len(rejected) == 8
    assert broker.daily_simulated_pnl() == Decimal("-40")


def test_daily_loss_limit_rejects_at_threshold():
    opportunity = loss_opportunity("-50")
    decision = evaluate(
        opportunity,
        RiskLimits(max_daily_loss_usd=Decimal("50")),
        estimated_slippage_bps=Decimal("0"),
        daily_pnl_usd=Decimal("0"),
    )
    assert not decision.approved
