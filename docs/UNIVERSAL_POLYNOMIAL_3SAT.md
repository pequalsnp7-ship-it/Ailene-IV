# Universal polynomial-time 3-SAT research target

## Objective

Develop and verify an algorithm for arbitrary well-formed 3-CNF formulas that:

1. Returns a Boolean assignment satisfying every clause when the formula is SAT.
2. Returns a checkable UNSAT certificate when the formula is UNSAT.
3. Has a rigorously proved worst-case running-time bound polynomial in the encoded input length.
4. Uses an independently implemented verifier, with no trusted solver internals.

A solver that returns only SAT/UNSAT without a verifiable witness or refutation is insufficient.

## Input model

A formula is a finite conjunction of clauses. Each clause contains one, two, or three nonzero signed integer literals. Variables are positive integer identifiers. Input length is measured in bits, including literal identifiers and delimiters; runtime claims must use this encoding.

## Required proof obligations

- **Soundness (SAT):** every returned assignment satisfies every input clause.
- **Completeness (SAT):** every satisfiable input receives a satisfying assignment.
- **Soundness (UNSAT):** every returned refutation is accepted by a small independent checker and implies unsatisfiability.
- **Completeness (UNSAT):** every unsatisfiable input admits a refutation produced by the algorithm.
- **Polynomial construction:** the algorithm constructs its output and certificate within the claimed bound.
- **Polynomial verification:** the independent verifier runs in polynomial time in the input plus certificate length.
- **Worst-case bound:** prove a uniform bound such as O(n^k) for a fixed constant k, with explicit definitions of n and all constants. Average-case, empirical, instance-family, and parameterized bounds do not establish this obligation.

## Current executable baseline

`src/ailene/research_3sat.py` contains a complete DPLL reference solver for validation. It returns a satisfying assignment or `None` for UNSAT and independently checks SAT assignments. DPLL may take exponential time in the worst case; it is not the target polynomial solver.

The same module contains an independent resolution-refutation checker. It validates parent-clause indices, pivot polarity, each derived resolvent, and requires the final derived clause to be empty. Checking time is polynomial in the supplied proof length. This does **not** establish that every UNSAT instance has a polynomial-size resolution proof, nor does it provide a polynomial-time proof generator.

## Research boundary

No polynomial-time algorithm or P=NP proof is claimed by this document. A proposed M-311/NSIS mechanism must be specified as a deterministic or randomized algorithm with exact state, transition, output, and bit-cost semantics. Any claimed polynomial bound must cover every input, including adversarial families, and cannot rely on hidden witness access, exhaustive fallback, unproved invariants, or a bounded benchmark set.

## Next validation sequence

1. Freeze the 3-CNF encoding and independent SAT witness checker.
2. Use the resolution checker to validate UNSAT proof objects; separately establish proof-generation completeness and size bounds.
3. Define the candidate algorithm in executable pseudocode and exact arithmetic.
4. Compare candidate outputs against this reference implementation on generated small instances and adversarial families.
5. Cross-check the reference solver against all 64 formulas in a small two-variable clause family (automated regression test).
6. Prove soundness, completeness, and the worst-case bit-complexity bound independently of benchmark results.
7. Port the mathematical core and certificate checker into Lean; audit theorem assumptions and exported axioms.
