from decimal import Decimal

from .models import Opportunity, RiskDecision, TraderProfile


class RiskLimits:
    def __init__(
        self,
        *,
        max_position_usd: Decimal = Decimal("250"),
        max_daily_loss_usd: Decimal = Decimal("50"),
        max_slippage_bps: Decimal = Decimal("50"),
        min_net_edge_bps: Decimal = Decimal("30"),
    ) -> None:
        if max_position_usd <= 0 or max_daily_loss_usd <= 0:
            raise ValueError("position and daily-loss limits must be positive")
        if max_slippage_bps < 0 or min_net_edge_bps < 0:
            raise ValueError("slippage and minimum edge limits cannot be negative")
        self.max_position_usd = max_position_usd
        self.max_daily_loss_usd = max_daily_loss_usd
        self.max_slippage_bps = max_slippage_bps
        self.min_net_edge_bps = min_net_edge_bps


def evaluate(
    opportunity: Opportunity,
    limits: RiskLimits,
    *,
    estimated_slippage_bps: Decimal,
    daily_pnl_usd: Decimal = Decimal("0"),
    profile: TraderProfile = TraderProfile.NORMAL,
) -> RiskDecision:
    # Profiles share this exact gate; profile cannot relax limits.
    _ = profile
    reasons: list[str] = []
    if opportunity.is_stale:
        reasons.append("market quote is stale or time-incoherent")
    if opportunity.notional_usd > limits.max_position_usd:
        reasons.append("position exceeds maximum notional")
    if estimated_slippage_bps > limits.max_slippage_bps:
        reasons.append("estimated slippage exceeds limit")
    if opportunity.net_edge_bps < limits.min_net_edge_bps:
        reasons.append("net edge is below minimum threshold")
    projected_daily_pnl = daily_pnl_usd + opportunity.estimated_net_profit_usd
    if projected_daily_pnl <= -limits.max_daily_loss_usd:
        reasons.append("trade would reach or exceed daily loss limit")
    return RiskDecision(approved=not reasons, reasons=reasons)
