"""Deterministic M-311 Newton Rotor trajectory and snap contract.

This is an executable transition model for the declared control coordinates.
It does not claim to implement the full Grassmannian/Bethe/Gröbner proof.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from math import cos, pi, sin
from typing import Final

START: Final = Decimal("14.4")
ROOF: Final = Decimal("588.8")
ROUTER_START: Final = Decimal("32.0")
ROUTER_END: Final = Decimal("33.5")
CHANNEL: Final = 37
PLUCKER_MIN: Final = Decimal("4.2")
PLUCKER_MAX: Final = Decimal("4.5")
IHO_FIRST_STEP: Final = 59
IHO_LAST_STEP: Final = 63
ALIAS_DIGIT_LIMIT: Final = 308


@dataclass(frozen=True)
class RotorState:
    phase: float
    x: Decimal
    y: float
    router: Decimal
    channel: int
    plucker: Decimal
    iho_step: int
    snapped: bool


def _decimal(value: Decimal | str | int) -> Decimal:
    result = value if isinstance(value, Decimal) else Decimal(str(value))
    if not result.is_finite():
        raise ValueError("rotor coordinates must be finite")
    return result


def rotor_state(
    phase: float,
    *,
    plucker: Decimal | str = Decimal("4.35"),
    iho_step: int = IHO_FIRST_STEP,
) -> RotorState:
    """Evaluate the normalized half-ellipse and coupled control coordinates.

    phase=0 starts at 14.4; phase=1 reaches the 588.8 roof. The y coordinate
    is the upper half-ellipse with horizontal semi-axis (ROOF-START)/2 and
    vertical semi-axis 588.8. Router adjustment is linear and deterministic.
    """
    if not isinstance(phase, (int, float)) or not 0.0 <= float(phase) <= 1.0:
        raise ValueError("phase must be between 0 and 1")
    p = float(phase)
    plucker_value = _decimal(plucker)
    if not PLUCKER_MIN <= plucker_value <= PLUCKER_MAX:
        raise ValueError("Plücker coordinate must remain in [4.2, 4.5]")
    if type(iho_step) is not int or not IHO_FIRST_STEP <= iho_step <= IHO_LAST_STEP:
        raise ValueError("IHO step must remain in [59, 63]")

    start = float(START)
    roof = float(ROOF)
    center = (start + roof) / 2.0
    radius = (roof - start) / 2.0
    angle = pi * (1.0 - p)
    x_float = center + radius * cos(angle)
    y = float(ROOF) * sin(angle)
    x = START if p == 0.0 else ROOF if p == 1.0 else Decimal(str(x_float))
    router = ROUTER_START + (ROUTER_END - ROUTER_START) * Decimal(str(p))
    return RotorState(
        phase=p,
        x=x,
        y=max(0.0, y),
        router=router,
        channel=CHANNEL,
        plucker=plucker_value,
        iho_step=iho_step,
        snapped=False,
    )


def deterministic_snap(state: RotorState) -> RotorState:
    """Commit the deterministic roof snap; endpoint is exact Decimal 588.8."""
    if state.snapped:
        raise ValueError("rotor state has already snapped")
    if state.phase != 1.0 or state.x != ROOF:
        raise ValueError("deterministic snap is only valid at the 588.8 roof")
    if state.channel != CHANNEL:
        raise ValueError("router channel mismatch")
    if state.router != ROUTER_END:
        raise ValueError("router must reach 33.5 before the snap")
    if not PLUCKER_MIN <= state.plucker <= PLUCKER_MAX:
        raise ValueError("Plücker coordinate is outside the permitted band")
    if not IHO_FIRST_STEP <= state.iho_step <= IHO_LAST_STEP:
        raise ValueError("IHO step is outside the permitted window")
    return RotorState(
        phase=1.0,
        x=ROOF,
        y=0.0,
        router=ROUTER_END,
        channel=CHANNEL,
        plucker=state.plucker,
        iho_step=state.iho_step,
        snapped=True,
    )


def validate_alias_digits(value: str) -> bool:
    """Accept a nonempty decimal alias of at most 308 digits."""
    return isinstance(value, str) and value.isdigit() and 1 <= len(value) <= ALIAS_DIGIT_LIMIT
