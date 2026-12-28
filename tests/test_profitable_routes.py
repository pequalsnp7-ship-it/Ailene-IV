from datetime import datetime, timezone
from decimal import Decimal

import pytest

from ailene.models import MarketQuote, OpportunityRequest
from ailene.profitable_routes import (
    MIN_NET_PROFIT_USD, ROUTE_LANE_COUNT, RouteLane, scan_profitable_routes,
)


def route_request(sell_price: str) -> OpportunityRequest:
    now = datetime.now(timezone.utc)
    buy = MarketQuote(
        venue="venue-a", chain="ethereum", token_in="USDC", token_out="WETH",
        buy_price=Decimal("100"), sell_price=Decimal("100"),
        fee_bps=Decimal("10"), observed_at=now,
    )
    sell = MarketQuote(
        venue="venue-b", chain="ethereum", token_in="USDC", token_out="WETH",
        buy_price=Decimal(sell_price), sell_price=Decimal(sell_price),
        fee_bps=Decimal("10"), observed_at=now,
    )
    return OpportunityRequest(
        buy=buy, sell=sell, notional_usd=Decimal("10000"),
        estimated_gas_usd=Decimal("1"),
        gas_estimate_source="live_base_gas_and_pimlico_estimate",
        gas_estimate_observed_at=now,
        estimated_slippage_bps=Decimal("10"),
    )


def make_lanes():
    return [
        RouteLane(
            lane_id=i,
            request=route_request("103" if i == 0 else "100.1"),
            eigenvector=(1.0, 0.0) if i == 0 else (0.0, 1.0),
        )
        for i in range(ROUTE_LANE_COUNT)
    ]


def test_all_1000_route_lanes_are_evaluated_and_profitable_route_ranks_first():
    ranked = scan_profitable_routes(make_lanes(), ((1.0, 0.0),))
    assert len(ranked) == ROUTE_LANE_COUNT
    assert ranked[0].lane_id == 0
    assert ranked[0].eligible
    assert ranked[0].net_profit_usd >= MIN_NET_PROFIT_USD
    assert ranked[1].pruned
    assert ranked[1].reason == "projected net profit is not positive after venue fees and slippage"


def test_eigenspace_never_rescues_a_losing_route():
    lanes = make_lanes()
    lanes[0] = RouteLane(0, route_request("100.1"), (1.0, 0.0))
    lanes[1] = RouteLane(1, route_request("103"), (0.0, 1.0))
    ranked = scan_profitable_routes(lanes, ((1.0, 0.0),))
    assert ranked[0].lane_id == 1
    assert ranked[0].eligible
    assert next(item for item in ranked if item.lane_id == 0).pruned


def test_profitable_route_scan_requires_exactly_1000_lanes():
    with pytest.raises(ValueError, match="exactly 1000"):
        scan_profitable_routes(make_lanes()[:999], ((1.0, 0.0),))


def test_no_fixed_25_dollar_minimum_is_enforced():
    ranked = scan_profitable_routes(
        make_lanes(), ((1.0, 0.0),), min_net_profit_usd=Decimal("1")
    )
    assert ranked[0].eligible


def test_gas_is_diagnostic_only_and_no_25_dollar_floor_is_enforced():
    lanes = make_lanes()
    lanes[0] = RouteLane(0, route_request("100.56"), (1.0, 0.0))
    ranked = scan_profitable_routes(lanes, ((1.0, 0.0),))
    route = next(item for item in ranked if item.lane_id == 0)
    assert route.eligible
    assert route.net_profit_usd == Decimal("26.0000")
    assert route.opportunity.gas_diagnostic_usd == Decimal("1")
    assert route.opportunity.total_cost_bps == Decimal("30.00")
