from itertools import product

from ailene.research_3sat import solve_3cnf, verify_assignment


def brute_force_sat(cnf, variables):
    for bits in product((False, True), repeat=len(variables)):
        candidate = dict(zip(variables, bits))
        if all(any(candidate[abs(lit)] == (lit > 0) for lit in clause) for clause in cnf):
            return candidate
    return None


def test_dpll_matches_truth_table_for_every_formula_in_small_clause_family():
    # Exhaust all 2^6 formulas over a compact family of valid 2-CNF clauses.
    clauses = [(1,), (-1,), (2,), (-2,), (1, 2), (-1, -2)]
    for mask in range(1 << len(clauses)):
        formula = [clause for i, clause in enumerate(clauses) if mask & (1 << i)]
        expected = brute_force_sat(formula, (1, 2))
        actual = solve_3cnf(formula)
        assert (actual is not None) == (expected is not None), formula
        if actual is not None:
            assert verify_assignment(formula, actual), formula
