"""Scalable M-311 population decision layer.

The population is demand-sized: any nonempty set of Boolean lanes up to the
configured resource ceiling is valid. 1,000 is capacity, never a required size.
SAT semantics and independent assignment verification remain authoritative.
"""
from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from typing import Mapping, Sequence

from .research_3sat import CNF, _propagate, _simplify, validate_3cnf, verify_assignment

MAX_LANES = 1000
ORTHONORMAL_TOLERANCE = 1e-6


@dataclass(frozen=True)
class M311Lane:
    lane_id: int
    assignments: Mapping[int, bool]
    eigenvector: tuple[float, ...]


@dataclass(frozen=True)
class LaneDecision:
    lane_id: int
    assignments: Mapping[int, bool]
    contradiction: bool
    solved: bool
    remaining_clauses: int
    remaining_literals: int
    forced_assignments: int
    eliminated_clauses: int
    eigenspace_participation: float


def _validate_basis(basis: Sequence[Sequence[float]]) -> tuple[tuple[float, ...], ...]:
    vectors = tuple(tuple(float(x) for x in vector) for vector in basis)
    if not vectors:
        return ()
    dimension = len(vectors[0])
    if dimension == 0 or any(len(v) != dimension for v in vectors):
        raise ValueError("eigenspace basis vectors must have one common nonzero dimension")
    if any(not isfinite(x) for vector in vectors for x in vector):
        raise ValueError("eigenspace basis must contain only finite values")
    for i, left in enumerate(vectors):
        for j, right in enumerate(vectors):
            dot = sum(a * b for a, b in zip(left, right))
            if abs(dot - (1.0 if i == j else 0.0)) > ORTHONORMAL_TOLERANCE:
                raise ValueError("eigenspace basis must be orthonormal")
    return vectors


def _participation(vector: Sequence[float], basis: Sequence[Sequence[float]]) -> float:
    if not basis:
        return 0.0
    if len(vector) != len(basis[0]):
        raise ValueError("lane eigenvector dimension does not match eigenspace basis")
    if any(not isfinite(float(x)) for x in vector):
        raise ValueError("lane eigenvector must contain only finite values")
    norm_sq = sum(float(x) ** 2 for x in vector)
    if norm_sq == 0:
        return 0.0
    projection_sq = sum(sum(float(x) * b for x, b in zip(vector, axis)) ** 2 for axis in basis)
    return min(1.0, max(0.0, projection_sq / norm_sq))


def _evaluate_lane(cnf: CNF, lane: M311Lane, basis: Sequence[Sequence[float]]) -> LaneDecision:
    reduced = cnf
    values: dict[int, bool] = {}
    try:
        for variable, value in sorted(lane.assignments.items()):
            if type(variable) is not int or variable <= 0 or type(value) is not bool:
                raise ValueError("lane assignments must map positive integer variables to bool")
            if variable in values and values[variable] != value:
                raise ValueError("conflicting lane assignment")
            values[variable] = value
            next_state = _simplify(reduced, variable, value)
            if next_state is None:
                raise ArithmeticError("contradiction")
            reduced = next_state
        propagated = _propagate(reduced, values)
        if propagated is None:
            raise ArithmeticError("contradiction")
        reduced, values = propagated
    except ArithmeticError:
        return LaneDecision(
            lane_id=lane.lane_id, assignments=dict(lane.assignments),
            contradiction=True, solved=False, remaining_clauses=0,
            remaining_literals=0, forced_assignments=0,
            eliminated_clauses=len(cnf), eigenspace_participation=0.0,
        )

    remaining_literals = sum(len(clause) for clause in reduced)
    solved = not reduced and verify_assignment(cnf, values)
    return LaneDecision(
        lane_id=lane.lane_id, assignments=dict(values),
        contradiction=False, solved=solved,
        remaining_clauses=len(reduced), remaining_literals=remaining_literals,
        forced_assignments=max(0, len(values) - len(lane.assignments)),
        eliminated_clauses=max(0, len(cnf) - len(reduced)),
        eigenspace_participation=_participation(lane.eigenvector, basis),
    )


def rank_m311_population(
    clauses: Sequence[Sequence[int]],
    lanes: Sequence[M311Lane],
    eigenspace_basis: Sequence[Sequence[float]],
) -> tuple[LaneDecision, ...]:
    """Rank the supplied demand-sized population; 1,000 is a ceiling, not a quota.

    Contradictions are last; independently verified satisfying states lead.
    Otherwise pruning/propagation progress leads, with eigenspace participation
    as a genuine ranking signal. The function never fabricates or pads lanes.
    """
    if not 1 <= len(lanes) <= MAX_LANES:
        raise ValueError(f"M-311 population requires between 1 and {MAX_LANES} lanes")
    ids = [lane.lane_id for lane in lanes]
    if len(set(ids)) != len(lanes) or any(type(i) is not int or i < 0 for i in ids):
        raise ValueError("lane_id values must be unique nonnegative integers")
    cnf = validate_3cnf(clauses)
    basis = _validate_basis(eigenspace_basis)
    decisions = [_evaluate_lane(cnf, lane, basis) for lane in lanes]
    return tuple(sorted(
        decisions,
        key=lambda d: (
            d.contradiction, not d.solved, d.remaining_clauses,
            d.remaining_literals, -d.forced_assignments,
            -d.eliminated_clauses, -d.eigenspace_participation, d.lane_id,
        ),
    ))
