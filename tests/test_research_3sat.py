import pytest

from ailene.research_3sat import solve_3cnf, validate_3cnf, verify_assignment


def test_sat_instance_returns_independently_verified_assignment():
    cnf = [(1, 2, 3), (-1, 2), (-2, 3)]
    assignment = solve_3cnf(cnf)
    assert assignment is not None
    assert verify_assignment(cnf, assignment)


def test_unsat_unit_conflict_is_detected():
    assert solve_3cnf([(1,), (-1,)]) is None


def test_unsat_pigeonhole_style_small_formula():
    # x and not-x are both required by the clauses.
    assert solve_3cnf([(1, 2), (-1,), (-2,)]) is None


def test_empty_formula_is_satisfiable():
    assert solve_3cnf([]) == {}


def test_rejects_non_3cnf_clause_width():
    with pytest.raises(ValueError):
        validate_3cnf([(1, 2, 3, 4)])


def test_rejects_zero_literal():
    with pytest.raises(ValueError):
        validate_3cnf([(0, 1)])


def test_partial_assignment_must_satisfy_every_clause():
    assert not verify_assignment([(1, 2)], {1: False})
    assert verify_assignment([(1, 2)], {1: True})


def test_resolution_checker_accepts_empty_clause_refutation():
    from ailene.research_3sat import verify_resolution_refutation

    assert verify_resolution_refutation([(1,), (-1,)], [(0, 1, 1)])


def test_resolution_checker_rejects_wrong_pivot():
    from ailene.research_3sat import verify_resolution_refutation

    assert not verify_resolution_refutation([(1,), (-1,)], [(0, 1, 2)])


def test_resolution_checker_requires_empty_final_clause():
    from ailene.research_3sat import verify_resolution_refutation

    assert not verify_resolution_refutation([(1, 2), (-1,)], [(0, 1, 1)])



def test_deep_pruning_removes_tautologies_duplicates_and_subsumed_clauses():
    from ailene.research_3sat import _deep_prune

    reduced = _deep_prune([
        (1, -1, 2),
        (1, 2),
        (2, 1),
        (1, 2, 3),
        (-2, 3),
    ])
    assert {frozenset(clause) for clause in reduced} == {frozenset((1, 2)), frozenset((-2, 3))}


def test_pure_literal_pruning_preserves_and_returns_sat_witness():
    cnf = [(1, 2), (1, -3), (2, 3)]
    assignment = solve_3cnf(cnf)
    assert assignment is not None
    assert verify_assignment(cnf, assignment)


def test_deep_pruning_keeps_unsat_detection_sound():
    cnf = [(1, 2), (-1, 2), (1, -2), (-1, -2), (3, -3, 1)]
    assert solve_3cnf(cnf) is None
