from ailene.m311_live_decision import decide_live_route


def facts(**overrides):
    values = dict(
        candidate_id="route-test-1",
        chain_supported=True,
        asset_pair_supported=True,
        venue_supported=True,
        direction_supported=True,
        liquidity_sufficient=True,
        fees_known=True,
        gas_cost_known=False,
        sponsorship_available=False,
        execution_enabled=True,
        route_policy_allowed=True,
        economic_edge_positive=True,
    )
    values.update(overrides)
    return values


def test_live_route_is_boolean_encoded_and_independently_verified():
    result = decide_live_route(**facts())
    assert result.eligible
    assert result.verifier_passed
    assert len(result.state_sha256) == 64
    assert len(result.receipt_sha256) == 64
    assert result.boolean_state["gas_cost_known"] is False
    assert result.boolean_state["sponsorship_available"] is False
    assert {stage["stage"]: stage["status"] for stage in result.stages}[
        "independent_encoding_verifier"
    ] == "passed"


def test_failed_boolean_gate_blocks_live_route():
    result = decide_live_route(**facts(liquidity_sufficient=False))
    assert not result.eligible
    assert result.failed_gates == ("liquidity_sufficient",)


def test_economic_loss_blocks_even_when_boolean_facts_pass():
    result = decide_live_route(**facts(economic_edge_positive=False))
    assert not result.eligible
    assert result.verifier_passed


def test_missing_gas_or_sponsorship_diagnostics_do_not_silently_prune():
    result = decide_live_route(**facts(gas_cost_known=False, sponsorship_available=False))
    assert result.eligible
