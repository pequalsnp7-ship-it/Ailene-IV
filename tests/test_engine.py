from datetime import datetime, timedelta, timezone
from decimal import Decimal

from ailene.engine import analyze_opportunity
from ailene.models import MarketQuote, OpportunityRequest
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
        gas_estimate_source="live_base_gas_and_pimlico_estimate",
        gas_estimate_observed_at=datetime.now(timezone.utc),
        estimated_slippage_bps=Decimal("10"),
    )


def test_base_gas_estimate_is_telemetry_not_a_route_cost():
    opportunity = analyze_opportunity(request())
    assert opportunity.gross_spread_bps == Decimal("100.00")
    assert opportunity.gas_diagnostic_usd == Decimal("0.05")
    assert opportunity.total_cost_bps == Decimal("20.00")
    assert opportunity.net_edge_bps == Decimal("80.00")
    assert opportunity.estimated_net_profit_usd == Decimal("0.8000")
    assert opportunity.gas_estimate_source == "live_base_gas_and_pimlico_estimate"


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


def test_stale_quotes_are_rejected():
    old = datetime.now(timezone.utc) - timedelta(minutes=5)
    req = request()
    req.buy = MarketQuote(**{**req.buy.model_dump(), "observed_at": old})
    req.sell = MarketQuote(**{**req.sell.model_dump(), "observed_at": old})
    opportunity = analyze_opportunity(req)
    decision = evaluate(opportunity, RiskLimits(), estimated_slippage_bps=Decimal("10"))
    assert opportunity.is_stale
    assert not decision.approved


def test_stale_gas_estimate_does_not_reject_fresh_quotes():
    req = request()
    req.gas_estimate_observed_at = datetime.now(timezone.utc) - timedelta(minutes=2)
    opportunity = analyze_opportunity(req)
    assert not opportunity.is_stale


def test_missing_or_zero_gas_estimate_is_allowed_as_telemetry():
    payload = request().model_dump()
    payload["estimated_gas_usd"] = Decimal("0")
    opportunity_request = OpportunityRequest(**payload)
    opportunity = analyze_opportunity(opportunity_request)
    assert opportunity.gas_diagnostic_usd == Decimal("0")
    assert opportunity.estimated_net_profit_usd > 0
    payload["estimated_gas_usd"] = None
    payload["gas_estimate_source"] = None
    payload["gas_estimate_observed_at"] = None
    opportunity_request = OpportunityRequest(**payload)
    assert analyze_opportunity(opportunity_request).gas_diagnostic_usd is None


def test_non_base_uses_supplied_gas_estimate():
    req = request()
    req.buy = MarketQuote(**{**req.buy.model_dump(), "chain": "ethereum"})
    req.sell = MarketQuote(**{**req.sell.model_dump(), "chain": "ethereum"})
    opportunity = analyze_opportunity(req)
    assert opportunity.gas_diagnostic_usd == Decimal("0.05")
    assert opportunity.total_cost_bps == Decimal("20.00")
