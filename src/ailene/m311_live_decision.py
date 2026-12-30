"""Live-trading M-311 Boolean decision boundary.

This module binds live route facts to the canonical ten-factor Boolean state.
The independent verifier reconstructs the state and checks the exact CNF gate.
It deliberately reports downstream geometry/rotor workers as unavailable until
those mathematical operators are implemented and independently tested; it
never fabricates PHG, Pluecker, IHO, SEB, eigenspace, or rotor results.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from hashlib import sha256
import json
from typing import Any

from .m311_trade_space import (
    FACTOR_NAMES,
    TradeSpaceCandidate,
    encode_trade_space,
    verify_trade_space_encoding,
)


@dataclass(frozen=True)
class M311LiveDecision:
    candidate_id: str
    eligible: bool
    boolean_state: dict[str, bool]
    state_sha256: str
    cnf: tuple[tuple[int, ...], ...]
    verifier_passed: bool
    failed_gates: tuple[str, ...]
    stages: tuple[dict[str, str], ...]
    receipt_sha256: str

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["cnf"] = [list(clause) for clause in self.cnf]
        result["failed_gates"] = list(self.failed_gates)
        result["stages"] = list(self.stages)
        return result


def decide_live_route(
    *,
    candidate_id: str,
    chain_supported: bool,
    asset_pair_supported: bool,
    venue_supported: bool,
    direction_supported: bool,
    liquidity_sufficient: bool,
    fees_known: bool,
    gas_cost_known: bool,
    sponsorship_available: bool,
    execution_enabled: bool,
    route_policy_allowed: bool,
    economic_edge_positive: bool,
) -> M311LiveDecision:
    """Encode and independently verify the route before it can be approved.

    Gas-estimate and sponsorship availability are recorded as Boolean facts but
    remain diagnostic, matching the existing live engine's explicit policy:
    missing gas estimates do not silently change route profitability.
    """
    candidate = TradeSpaceCandidate(
        candidate_id=candidate_id,
        chain_supported=chain_supported,
        asset_pair_supported=asset_pair_supported,
        venue_supported=venue_supported,
        direction_supported=direction_supported,
        liquidity_sufficient=liquidity_sufficient,
        fees_known=fees_known,
        gas_cost_known=gas_cost_known,
        sponsorship_available=sponsorship_available,
        execution_enabled=execution_enabled,
        route_policy_allowed=route_policy_allowed,
    )
    encoded = encode_trade_space((candidate,))
    verifier_passed = verify_trade_space_encoding((candidate,), encoded)

    state = {name: getattr(candidate, name) for name in FACTOR_NAMES}
    # Unit clauses preserve exact Boolean semantics. Diagnostic-only facts
    # (gas estimate and sponsorship) are intentionally not hard route gates.
    required = (
        "chain_supported",
        "asset_pair_supported",
        "venue_supported",
        "direction_supported",
        "liquidity_sufficient",
        "fees_known",
        "execution_enabled",
        "route_policy_allowed",
    )
    indices = {name: index + 1 for index, name in enumerate(FACTOR_NAMES)}
    cnf = tuple((indices[name] if state[name] else -indices[name],) for name in required)
    assignment = {indices[name]: state[name] for name in FACTOR_NAMES}
    cnf_satisfied = all(
        any(assignment[abs(lit)] is (lit > 0) for lit in clause)
        for clause in cnf
    )
    failed = tuple(name for name in required if not state[name])
    eligible = bool(verifier_passed and cnf_satisfied and not failed and economic_edge_positive)

    stages = (
        {"stage": "problem_facts", "status": "completed"},
        {"stage": "boolean_encoding", "status": "completed"},
        {"stage": "independent_encoding_verifier", "status": "passed" if verifier_passed else "failed"},
        {"stage": "boolean_constraint_gate", "status": "passed" if cnf_satisfied and not failed else "blocked"},
        {"stage": "economic_edge_gate", "status": "passed" if economic_edge_positive else "blocked"},
        {"stage": "PHG_Pluecker", "status": "not_implemented"},
        {"stage": "IHO_SEB", "status": "not_implemented"},
        {"stage": "eigenspace_participation", "status": "not_implemented"},
        {"stage": "Newton_Rotor", "status": "not_implemented"},
        {"stage": "human_wallet_approval", "status": "required" if eligible else "not_available"},
    )
    receipt_payload = {
        "candidate_id": candidate_id,
        "eligible": eligible,
        "boolean_state": state,
        "state_sha256": encoded.state_sha256,
        "cnf": cnf,
        "verifier_passed": verifier_passed,
        "failed_gates": failed,
        "stages": stages,
    }
    receipt_sha = sha256(
        json.dumps(receipt_payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return M311LiveDecision(
        candidate_id=candidate_id,
        eligible=eligible,
        boolean_state=state,
        state_sha256=encoded.state_sha256,
        cnf=cnf,
        verifier_passed=verifier_passed,
        failed_gates=failed,
        stages=stages,
        receipt_sha256=receipt_sha,
    )
