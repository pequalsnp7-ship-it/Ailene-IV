from datetime import datetime, timezone
from decimal import Decimal
from typing import Sequence

from .m311_population import LaneDecision, M311Lane, rank_m311_population
from .models import Opportunity, OpportunityRequest

BPS = Decimal("10000")


def rank_m311_decisions(
    clauses: Sequence[Sequence[int]],
    lanes: Sequence[M311Lane],
    eigenspace_basis: Sequence[Sequence[float]],
) -> tuple[LaneDecision, ...]:
    """Core decision-engine entry point for 1,000-lane M-311 ranking."""
    return rank_m311_population(clauses, lanes, eigenspace_basis)


def analyze_opportunity(request: OpportunityRequest, *, max_quote_age_seconds: int = 15) -> Opportunity:
    buy, sell = request.buy, request.sell
    if (buy.chain, buy.token_in, buy.token_out) != (sell.chain, sell.token_in, sell.token_out):
        raise ValueError("quotes must use the same chain and token pair")
    if buy.venue == sell.venue:
        raise ValueError("buy and sell venues must differ")

    gross_bps = ((sell.sell_price - buy.buy_price) / buy.buy_price) * BPS
    venue_fees_bps = buy.fee_bps + sell.fee_bps
    # Gas is diagnostic telemetry only. Pinnacle/paymaster sponsorship is
    # expected to cover residual network fees; never reject an edge on gas.
    # Venue fees and slippage remain economic costs in the route calculation.
    gas_usd = request.estimated_gas_usd
    total_cost_bps = venue_fees_bps + request.estimated_slippage_bps
    net_bps = gross_bps - total_cost_bps

    now = datetime.now(timezone.utc)
    # Quote freshness governs eligibility. Gas timestamp is retained for
    # diagnostics but cannot make a route stale or eligible/ineligible.
    oldest_observation = min(buy.observed_at, sell.observed_at)
    age = max((now - oldest_observation).total_seconds(), 0)
    return Opportunity(
        buy_venue=buy.venue,
        sell_venue=sell.venue,
        chain=buy.chain,
        token_in=buy.token_in,
        token_out=buy.token_out,
        notional_usd=request.notional_usd,
        gross_spread_bps=gross_bps,
        total_cost_bps=total_cost_bps,
        net_edge_bps=net_bps,
        estimated_net_profit_usd=request.notional_usd * net_bps / BPS,
        gas_diagnostic_usd=gas_usd,
        gas_estimate_source=request.gas_estimate_source,
        gas_estimate_observed_at=request.gas_estimate_observed_at,
        observed_at=min(buy.observed_at, sell.observed_at),
        is_stale=age > max_quote_age_seconds,
    )
