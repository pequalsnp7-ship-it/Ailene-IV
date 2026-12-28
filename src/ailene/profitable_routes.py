"""M-311 profitable-route pruning and 1,000-lane ranking.

Each lane owns one independently supplied pair of executable venue quotes.
Economically dominated lanes are pruned before eigenspace ranking. Eigenspace
participation orders eligible routes but can never make a losing route eligible.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from math import isfinite
from typing import Sequence

from .engine import analyze_opportunity
from .models import Opportunity, OpportunityRequest

ROUTE_LANE_COUNT = 1000
MIN_NET_PROFIT_USD = Decimal("0")
ORTHONORMAL_TOLERANCE = 1e-6


@dataclass(frozen=True)
class RouteLane:
    lane_id: int
    request: OpportunityRequest
    eigenvector: tuple[float, ...]


@dataclass(frozen=True)
class RouteLaneResult:
    lane_id: int
    eligible: bool
    pruned: bool
    reason: str | None
    net_profit_usd: Decimal
    net_edge_bps: Decimal
    eigenspace_participation: float
    opportunity: Opportunity


def _basis_vectors(basis: Sequence[Sequence[float]]) -> tuple[tuple[float, ...], ...]:
    vectors = tuple(tuple(float(x) for x in v) for v in basis)
    if not vectors:
        return ()
    dim = len(vectors[0])
    if dim == 0 or any(len(v) != dim for v in vectors):
        raise ValueError("eigenspace basis vectors must have a common nonzero dimension")
    if any(not isfinite(x) for v in vectors for x in v):
        raise ValueError("eigenspace basis must be finite")
    for i, left in enumerate(vectors):
        for j, right in enumerate(vectors):
            expected = 1.0 if i == j else 0.0
            if abs(sum(a*b for a, b in zip(left, right)) - expected) > ORTHONORMAL_TOLERANCE:
                raise ValueError("eigenspace basis must be orthonormal")
    return vectors


def _participation(vector: Sequence[float], basis: Sequence[Sequence[float]]) -> float:
    if not basis:
        return 0.0
    if len(vector) != len(basis[0]) or any(not isfinite(float(x)) for x in vector):
        raise ValueError("route eigenvector dimension mismatch or non-finite value")
    norm = sum(float(x) ** 2 for x in vector)
    if norm == 0:
        return 0.0
    projected = sum(sum(float(x)*b for x, b in zip(vector, axis)) ** 2 for axis in basis)
    return min(1.0, max(0.0, projected / norm))


def scan_profitable_routes(
    lanes: Sequence[RouteLane],
    eigenspace_basis: Sequence[Sequence[float]],
    *,
    min_net_profit_usd: Decimal = MIN_NET_PROFIT_USD,
    max_quote_age_seconds: int = 15,
) -> tuple[RouteLaneResult, ...]:
    """Evaluate up to 1,000 supplied route lanes; return eligible routes first, best net profit first."""
    if not 1 <= len(lanes) <= ROUTE_LANE_COUNT:
        raise ValueError(f"profitable-route scan requires between 1 and {ROUTE_LANE_COUNT} lanes")
    ids = [lane.lane_id for lane in lanes]
    if len(set(ids)) != len(lanes) or any(type(i) is not int or i < 0 for i in ids):
        raise ValueError("route lane IDs must be unique nonnegative integers")
    if min_net_profit_usd < Decimal("0"):
        raise ValueError("minimum projected net profit cannot be negative")
    basis = _basis_vectors(eigenspace_basis)

    results: list[RouteLaneResult] = []
    for lane in lanes:
        opportunity = analyze_opportunity(lane.request, max_quote_age_seconds=max_quote_age_seconds)
        participation = _participation(lane.eigenvector, basis)
        reason = None
        if opportunity.is_stale:
            reason = "stale executable quote"
        elif opportunity.estimated_net_profit_usd <= min_net_profit_usd:
            reason = "projected net profit is not positive after venue fees, slippage, and gas"
        results.append(RouteLaneResult(
            lane_id=lane.lane_id,
            eligible=reason is None,
            pruned=reason is not None,
            reason=reason,
            net_profit_usd=opportunity.estimated_net_profit_usd,
            net_edge_bps=opportunity.net_edge_bps,
            eigenspace_participation=participation,
            opportunity=opportunity,
        ))

    return tuple(sorted(results, key=lambda r: (
        not r.eligible,
        -r.net_profit_usd,
        -r.eigenspace_participation,
        r.lane_id,
    )))
