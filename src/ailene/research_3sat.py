"""Complete reference solver for 3-CNF research validation.

This is a DPLL reference implementation, NOT a polynomial-time algorithm.
Its purpose is to independently validate small/medium SAT witnesses and
UNSAT claims while candidate algorithms are developed.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence

Literal = int
Clause = tuple[Literal, ...]
CNF = tuple[Clause, ...]


def validate_3cnf(clauses: Iterable[Iterable[int]]) -> CNF:
    """Return an immutable CNF; reject zero literals and clauses wider than 3."""
    normalized: list[Clause] = []
    for index, raw_clause in enumerate(clauses):
        clause = tuple(raw_clause)
        if not 1 <= len(clause) <= 3:
            raise ValueError(f"clause {index} must contain 1 to 3 literals")
        if any(type(lit) is not int or lit == 0 for lit in clause):
            raise ValueError(f"clause {index} contains an invalid literal")
        normalized.append(clause)
    return tuple(normalized)


def verify_assignment(
    clauses: Iterable[Iterable[int]], assignment: Mapping[int, bool]
) -> bool:
    """Independently check a proposed total or partial Boolean assignment."""
    cnf = validate_3cnf(clauses)
    for clause in cnf:
        if not any(
            (assignment.get(abs(lit)) is (lit > 0))
            for lit in clause
            if abs(lit) in assignment
        ):
            return False
    return True


def _simplify(cnf: CNF, variable: int, value: bool) -> CNF | None:
    """Apply one assignment; None denotes an empty-clause contradiction."""
    satisfied_literal = variable if value else -variable
    falsified_literal = -satisfied_literal
    result: list[Clause] = []
    for clause in cnf:
        if satisfied_literal in clause:
            continue
        reduced = tuple(lit for lit in clause if lit != falsified_literal)
        if not reduced:
            return None
        result.append(reduced)
    return tuple(result)


def _propagate(cnf: CNF, assignment: dict[int, bool]) -> tuple[CNF, dict[int, bool]] | None:
    """Perform unit propagation and detect contradictions."""
    current = cnf
    values = dict(assignment)
    while True:
        if not current:
            return current, values
        units = [clause[0] for clause in current if len(clause) == 1]
        if not units:
            return current, values
        changed = False
        for literal in units:
            variable, value = abs(literal), literal > 0
            previous = values.get(variable)
            if previous is not None and previous != value:
                return None
            if previous is None:
                values[variable] = value
                changed = True
                reduced = _simplify(current, variable, value)
                if reduced is None:
                    return None
                current = reduced
        if not changed:
            return current, values


def solve_3cnf(clauses: Iterable[Iterable[int]]) -> dict[int, bool] | None:
    """Return a satisfying assignment, or None if UNSAT.

    Complete DPLL search can take exponential time in the worst case.
    No polynomial runtime guarantee is claimed.
    """
    cnf = validate_3cnf(clauses)

    def search(state: CNF, values: dict[int, bool]) -> dict[int, bool] | None:
        propagated = _propagate(state, values)
        if propagated is None:
            return None
        reduced, current = propagated
        if not reduced:
            return current

        counts = Counter(abs(lit) for clause in reduced for lit in clause)
        variable = max(counts, key=lambda item: (counts[item], -item))
        for value in (True, False):
            next_state = _simplify(reduced, variable, value)
            if next_state is None:
                continue
            result = search(next_state, {**current, variable: value})
            if result is not None:
                return result
        return None

    result = search(cnf, {})
    if result is not None and not verify_assignment(cnf, result):
        raise AssertionError("internal solver error: returned assignment failed verification")
    return result


def verify_resolution_refutation(
    clauses: Iterable[Iterable[int]],
    steps: Iterable[tuple[int, int, int]],
) -> bool:
    """Check a resolution refutation; indices address inputs then prior steps.

    Each step is (left_parent_index, right_parent_index, positive_pivot_variable).
    The final derived clause must be empty. Runtime is polynomial in the
    encoded input and supplied proof length; proof generation is not provided.
    """
    try:
        cnf = validate_3cnf(clauses)
        database: list[frozenset[int]] = [frozenset(clause) for clause in cnf]
        for left_index, right_index, pivot in steps:
            if (
                type(left_index) is not int
                or type(right_index) is not int
                or type(pivot) is not int
                or pivot <= 0
                or left_index < 0
                or right_index < 0
                or left_index >= len(database)
                or right_index >= len(database)
            ):
                return False
            left, right = database[left_index], database[right_index]
            if pivot in left and -pivot in right:
                resolvent = (left - {pivot}) | (right - {-pivot})
            elif -pivot in left and pivot in right:
                resolvent = (left - {-pivot}) | (right - {pivot})
            else:
                return False
            if any(-literal in resolvent for literal in resolvent):
                return False
            database.append(frozenset(resolvent))
        return bool(database) and len(database[-1]) == 0
    except (TypeError, ValueError):
        return False
