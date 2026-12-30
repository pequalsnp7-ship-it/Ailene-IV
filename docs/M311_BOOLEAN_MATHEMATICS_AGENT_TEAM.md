# M-311 Boolean Mathematics Agent Team

Status: architecture specification; not yet implemented as running workers.

## Mission

The worker team performs mathematical encoding and verification for AILENE IV's M-311 decision path. It does not merely refresh market data, and it does not submit trades. Every problem instance is first represented as a canonical Boolean state. The M-311 rotor receives only a validated state and produces auditable mathematical transitions.

This specification does not claim a polynomial-time SAT algorithm, a P=NP result, or a successful live rotor run.

## Shared contract

Every work item must carry:

- immutable `problem_id`, source-data timestamp, canonical variable map, and CNF clause set;
- a lossless Boolean encoding, canonical factor order, bit count, and state digest;
- explicit assumptions and domain constraints;
- a transition trace: input state, transformation, output state, and measured cost;
- an independent verification result;
- status: `queued`, `running`, `completed`, `rejected`, or `unverified`.

No worker may silently alter variable identity, clause meaning, or Boolean semantics. A digest detects accidental state changes but is not itself a proof of correctness.

## Mathematical worker roles

1. **Problem Formalizer** — translates the admissibility/problem statement into variables, domains, constraints, and a canonical CNF. Records every modeling assumption.
2. **Boolean Encoder** — emits the canonical Boolean vector/chunks and variable map. Preserves exact clause semantics and deterministic ordering.
3. **Encoding Auditor** — independently reconstructs the Boolean state from the original problem and checks round-trip equivalence, clause validity, and digest.
4. **Constraint Propagator** — applies only sound, recorded Boolean implications and simplifications. Emits each forced assignment and contradiction trace.
5. **PHG / Plücker Geometry Analyst** — computes the specified geometric representation from the validated state; reports exact inputs, coordinate conventions, and residuals. No floating-point threshold may silently decide Boolean satisfiability.
6. **IHO / SEB Analyst** — computes the declared information and bridge quantities, with units, normalization, and derivation recorded. Separates measured values from hypotheses.
7. **Eigenspace Participation Analyst** — computes and validates the declared basis and participation values. Participation is a genuine ranking input, never a substitute for Boolean verification.
8. **Newton Rotor Transition Worker** — applies the documented rotor transition to the current M-311 state, returning a deterministic transition record. It may not invent a witness or change the problem.
9. **Independent Verifier** — checks every returned assignment against the original CNF and independently checks any UNSAT certificate against its proof rules. It does not trust worker rankings or telemetry.
10. **Complexity and Regression Auditor** — records worst-case bit-operation and memory accounting, tests adversarial families and boundary cases, and flags any exponential or unbounded subroutine. Empirical speed is not a complexity proof.
11. **Disagreement / Counterexample Worker** — tries to falsify each claimed invariant, finds mismatches between independent encoders, and preserves minimized counterexamples.
12. **Receipt Publisher** — emits the signed-off work receipt only after all required checks finish; failed or missing checks remain explicitly visible.

## Rotor pipeline

`Problem -> Canonical CNF -> Boolean State -> Independent Encoding Check -> PHG/Plücker -> IHO/SEB -> Eigenspace Participation -> Newton Rotor Transition -> Independent Boolean/Certificate Verification -> Receipt`

The rotor is a sequence of explicit transformations over a fixed, versioned state. Each stage consumes the prior stage's output and records its own trace. No stage may skip the Boolean encoding audit.

## Parallelism and coordination

Workers may operate concurrently only on immutable snapshots of the same problem version or on explicitly partitioned sub-obligations. The coordinator reconciles outputs by `problem_id` and state digest. Conflicting results are quarantined for the disagreement worker; they are not averaged or silently resolved.

A lane is a proof/analysis work allocation, not an assumption that a satisfying assignment exists. Population ranking may prioritize verified progress and validated eigenspace participation, but it cannot turn an unverified state into a solution.

## Completion gates

A work item is complete only when:

- the original problem and canonical CNF are preserved;
- Boolean encoding round-trips and independently verifies;
- each rotor transition has a reproducible trace;
- SAT claims include a witness independently checked against the original CNF;
- UNSAT claims include an independently checked certificate;
- complexity claims are supported by a worst-case derivation, not timing alone;
- all tests, rejected workers, and unresolved assumptions appear in the receipt.

## Separation from live execution

This team prepares and verifies mathematical decision artifacts. It cannot call wallet signing, broadcast transactions, bypass human approval, or reinterpret a mathematical score as trade authorization. The live console remains responsible for market quotes, risk checks, explicit human review, wallet approval, and confirmed on-chain receipts.

## Implementation sequence

1. Add typed work-item, worker-result, and receipt schemas.
2. Connect the existing `m311_trade_space` encoder and independent verifier to the coordinator.
3. Connect existing population ranking without changing Boolean semantics.
4. Add isolated PHG/Plücker, IHO/SEB, eigenspace, and rotor adapters, each with exact contracts and tests.
5. Add independent verifier and adversarial regression suite.
6. Add a read-only status endpoint exposing worker counts, stage timings, failures, and latest verified receipt.
7. Only after tests pass, deploy the mathematical worker service. Live trading remains separately gated by human wallet approval.
