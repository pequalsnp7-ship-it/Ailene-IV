from datetime import datetime, timezone
from decimal import Decimal

import pytest

from ailene.models import MarketQuote, OpportunityRequest
from ailene.profitable_routes import (
    MIN_NET_PROFIT_USD, ROUTE_LANE_COUNT, RouteLane, scan_profitable_routes,
    _route_selector_cnf,
)


def route_request(sell_price: str, lane_id: int = 0) -> OpportunityRequest:
    now = datetime.now(timezone.utc)
    buy = MarketQuote(
        venue=f"venue-a-{lane_id}", chain="ethereum", token_in="USDC", token_out="WETH",
        buy_price=Decimal("100"), sell_price=Decimal("100"),
        fee_bps=Decimal("10"), observed_at=now,
    )
    sell = MarketQuote(
        venue=f"venue-b-{lane_id}", chain="ethereum", token_in="USDC", token_out="WETH",
        buy_price=Decimal(sell_price), sell_price=Decimal(sell_price),
        fee_bps=Decimal("10"), observed_at=now,
    )
    return OpportunityRequest(
        buy=buy, sell=sell, notional_usd=Decimal("10000"),
        estimated_gas_usd=Decimal("1"), estimated_slippage_bps=Decimal("10"),
    )


def make_lanes():
    return [
        RouteLane(
            lane_id=i,
            request=route_request("103" if i == 0 else "100.5", lane_id=i),
            eigenvector=(1.0, 0.0) if i == 0 else (0.0, 1.0),
        )
        for i in range(ROUTE_LANE_COUNT)
    ]


def test_all_1000_route_lanes_are_evaluated_and_profitable_route_ranks_first():
    ranked = scan_profitable_routes(make_lanes(), ((1.0, 0.0),))
    assert len(ranked) == ROUTE_LANE_COUNT
    assert ranked[0].lane_id == 0
    assert ranked[0].eligible
    assert ranked[0].sat_selected
    assert sum(item.sat_selected for item in ranked) == 1
    assert ranked[0].net_profit_usd >= MIN_NET_PROFIT_USD
    assert ranked[1].pruned
    assert ranked[1].reason == "projected net profit below $25 floor after venue fees and slippage"


def test_eigenspace_never_rescues_a_route_below_25_dollars():
    lanes = make_lanes()
    lanes[0] = RouteLane(0, route_request("100.5"), (1.0, 0.0))
    lanes[1] = RouteLane(1, route_request("103"), (0.0, 1.0))
    ranked = scan_profitable_routes(lanes, ((1.0, 0.0),))
    assert ranked[0].lane_id == 1
    assert ranked[0].eligible
    assert ranked[0].sat_selected
    assert ranked[0].lane_id == 1
    assert next(item for item in ranked if item.lane_id == 0).pruned


def test_profitable_route_scan_requires_exactly_1000_lanes():
    with pytest.raises(ValueError, match="exactly 1000"):
        scan_profitable_routes(make_lanes()[:999], ((1.0, 0.0),))


def test_profit_floor_cannot_be_configured_below_25():
    with pytest.raises(ValueError, match="cannot be lower than"):
        scan_profitable_routes(
            make_lanes(), ((1.0, 0.0),), min_net_profit_usd=Decimal("1")
        )


def test_gas_diagnostic_does_not_prune_a_route_at_the_25_dollar_floor():
    lanes = make_lanes()
    lanes[0] = RouteLane(0, route_request("100.55"), (1.0, 0.0))
    ranked = scan_profitable_routes(lanes, ((1.0, 0.0),))
    route = next(item for item in ranked if item.lane_id == 0)
    assert route.eligible
    assert route.net_profit_usd == Decimal("25.0000")
    assert route.opportunity.gas_diagnostic_usd == Decimal("1")


def test_route_selector_is_three_cnf_and_disables_ineligible_candidates():
    clauses = _route_selector_cnf([True, False, True, False, True])
    assert clauses
    assert all(1 <= len(clause) <= 3 for clause in clauses)
    assert (-2,) in clauses
    assert (-4,) in clauses


def test_duplicate_quote_evidence_cannot_masquerade_as_independent_lanes():
    lanes = make_lanes()
    lanes[1] = RouteLane(1, lanes[0].request, lanes[1].eigenvector)
    with pytest.raises(ValueError, match="distinct quote-pair evidence"):
        scan_profitable_routes(lanes, ((1.0, 0.0),))
