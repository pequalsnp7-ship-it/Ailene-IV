from dataclasses import replace
from decimal import Decimal

import pytest

from ailene.newton_rotor import (
    ALIAS_DIGIT_LIMIT,
    CHANNEL,
    IHO_FIRST_STEP,
    IHO_LAST_STEP,
    PLUCKER_MAX,
    PLUCKER_MIN,
    ROOF,
    ROUTER_END,
    ROUTER_START,
    START,
    deterministic_snap,
    rotor_state,
    validate_alias_digits,
)


def test_rotor_starts_at_14_4_and_reaches_588_8_roof():
    start = rotor_state(0.0)
    roof = rotor_state(1.0, iho_step=IHO_LAST_STEP)
    assert start.x == START
    assert roof.x == ROOF
    assert start.phase == 0.0 and roof.phase == 1.0
    assert start.y == pytest.approx(0.0, abs=1e-10)
    assert roof.y == pytest.approx(0.0, abs=1e-10)
    assert rotor_state(0.5).y == pytest.approx(float(ROOF), rel=1e-12)


def test_router_adjustment_is_deterministic_on_channel_37():
    start = rotor_state(0.0)
    midpoint = rotor_state(0.5)
    roof = rotor_state(1.0)
    assert start.router == ROUTER_START
    assert midpoint.router == Decimal("32.75")
    assert roof.router == ROUTER_END
    assert {start.channel, midpoint.channel, roof.channel} == {CHANNEL}


def test_snap_commits_exact_roof_and_preserves_m311_constraints():
    pre_snap = rotor_state(1.0, plucker="4.35", iho_step=63)
    snapped = deterministic_snap(pre_snap)
    assert snapped.snapped
    assert snapped.x == Decimal("588.8")
    assert snapped.router == Decimal("33.5")
    assert snapped.channel == 37
    assert PLUCKER_MIN <= snapped.plucker <= PLUCKER_MAX
    assert IHO_FIRST_STEP <= snapped.iho_step <= IHO_LAST_STEP


@pytest.mark.parametrize("plucker", ["4.19", "4.51"])
def test_rotor_rejects_plucker_outside_band(plucker):
    with pytest.raises(ValueError, match="Plücker"):
        rotor_state(0.5, plucker=plucker)


@pytest.mark.parametrize("step", [58, 64])
def test_rotor_rejects_iho_steps_outside_59_to_63(step):
    with pytest.raises(ValueError, match="IHO"):
        rotor_state(0.5, iho_step=step)


def test_snap_rejects_pre_roof_and_repeated_snap():
    with pytest.raises(ValueError, match="only valid"):
        deterministic_snap(rotor_state(0.99))
    snapped = deterministic_snap(rotor_state(1.0))
    with pytest.raises(ValueError, match="already snapped"):
        deterministic_snap(snapped)


def test_snap_rejects_wrong_router_coordinate():
    wrong = replace(rotor_state(1.0), router=Decimal("33.4"))
    with pytest.raises(ValueError, match="33.5"):
        deterministic_snap(wrong)


def test_308_digit_alias_limit_is_enforced():
    assert validate_alias_digits("7" * ALIAS_DIGIT_LIMIT)
    assert not validate_alias_digits("7" * (ALIAS_DIGIT_LIMIT + 1))
    assert not validate_alias_digits("")
    assert not validate_alias_digits("12x")
