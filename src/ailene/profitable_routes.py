"""M-311 profitable-route pruning and 1,000-lane ranking.

Each lane owns one independently supplied pair of executable venue quotes.
Economically dominated lanes are pruned before eigenspace ranking. Eigenspace
participation orders eligible routes but can never make a losing route eligible.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from decimal import Decimal
from math import isfinite
from typing import Sequence

from .engine import analyze_opportunity
from .models import Opportunity, OpportunityRequest
from .research_3sat import solve_3cnf, verify_assignment

ROUTE_LANE_COUNT = 1000
MIN_NET_PROFIT_USD = Decimal("25")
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
    sat_selected: bool = False


def _route_selector_cnf(eligible: Sequence[bool]) -> tuple[tuple[int, ...], ...]:
    """Build a linear-size 3-CNF exactly-one selector for ranked route candidates.

    Variables 1..n select candidates. Sequential-counter auxiliaries enforce
    at-most-one; a 3-CNF chain enforces at-least-one. Ineligible candidates are
    disabled with unit clauses. The top-ranked eligible candidate is pinned by
    the caller, so this CNF is a feasibility certificate, not a profit optimizer.
    """
    n = len(eligible)
    if n == 0:
        return ()
    x = list(range(1, n + 1))
    clauses: list[tuple[int, ...]] = []
    clauses.append(tuple(x) if n <= 3 else (x[0], x[1], 2 * n))

    # At-most-one sequential counter.
    if n >= 2:
        s = list(range(n + 1, 2 * n))
        clauses.append((-x[0], s[0]))
        for i in range(1, n - 1):
            clauses.extend(((-x[i], s[i]), (-s[i - 1], s[i]), (-x[i], -s[i - 1])))
        clauses.append((-x[-1], -s[-1]))

    # At-least-one chain, using a disjoint auxiliary-variable range.
    if n >= 4:
        y = list(range(2 * n, 3 * n - 3))
        for i in range(1, len(y)):
            clauses.append((-y[i - 1], x[i + 1], y[i]))
        clauses.append((-y[-1], x[-2], x[-1]))

    clauses.extend((-x[i],) for i, allowed in enumerate(eligible) if not allowed)
    return tuple(clauses)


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
    """Evaluate 1,000 route lanes; return eligible routes first, best net profit first."""
    if len(lanes) != ROUTE_LANE_COUNT:
        raise ValueError(f"profitable-route scan requires exactly {ROUTE_LANE_COUNT} lanes")
    ids = [lane.lane_id for lane in lanes]
    if len(set(ids)) != ROUTE_LANE_COUNT or any(type(i) is not int or i < 0 for i in ids):
        raise ValueError("route lane IDs must be unique nonnegative integers")
    fingerprints = [lane.request.model_dump_json(exclude_none=True) for lane in lanes]
    if len(set(fingerprints)) != ROUTE_LANE_COUNT:
        raise ValueError("route lanes must contain distinct quote-pair evidence; duplicate lane payloads are not independent")
    if min_net_profit_usd < MIN_NET_PROFIT_USD:
        raise ValueError("minimum projected net profit cannot be lower than $25")
    basis = _basis_vectors(eigenspace_basis)

    results: list[RouteLaneResult] = []
    for lane in lanes:
        opportunity = analyze_opportunity(lane.request, max_quote_age_seconds=max_quote_age_seconds)
        participation = _participation(lane.eigenvector, basis)
        reason = None
        if opportunity.is_stale:
            reason = "stale executable quote"
        elif opportunity.estimated_net_profit_usd < min_net_profit_usd:
            reason = "projected net profit below $25 floor after venue fees and slippage"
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

    ranked = sorted(results, key=lambda r: (
        not r.eligible,
        -r.net_profit_usd,
        -r.eigenspace_participation,
        r.lane_id,
    ))
    if not ranked or not ranked[0].eligible:
        # Prove this finite route set has no eligible selector assignment.
        clauses = _route_selector_cnf([False for _ in ranked])
        witness = solve_3cnf(clauses) if clauses else None
        if witness is not None and verify_assignment(clauses, witness):
            raise RuntimeError("M-311 route selector produced a witness despite all routes being ineligible")
        return tuple(ranked)

    # SAT feasibility certificate for the economically top-ranked route.
    # The forced top candidate is still checked against the complete selector CNF.
    clauses = list(_route_selector_cnf([item.eligible for item in ranked]))
    clauses.append((1,))
    if len(ranked) >= 4:
        clauses.extend((-(variable),) for variable in range(2 * len(ranked), 3 * len(ranked) - 3))
    witness = solve_3cnf(clauses)
    if witness is None or not verify_assignment(clauses, witness) or witness.get(1) is not True:
        raise RuntimeError("M-311 route selector failed to certify the top-ranked eligible route")
    return tuple(replace(item, sat_selected=(index == 0)) for index, item in enumerate(ranked))
