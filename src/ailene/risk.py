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
        max_total_exposure_usd: Decimal = Decimal("5000000"),
        max_loan_balance_usd: Decimal = Decimal("900000"),
        max_cumulative_loss_usd: Decimal = Decimal("900000"),
    ) -> None:
        self.max_position_usd = max_position_usd
        self.max_daily_loss_usd = max_daily_loss_usd
        self.max_slippage_bps = max_slippage_bps
        self.min_net_edge_bps = min_net_edge_bps
        self.max_total_exposure_usd = max_total_exposure_usd
        self.max_loan_balance_usd = max_loan_balance_usd
        self.max_cumulative_loss_usd = max_cumulative_loss_usd


def evaluate(
    opportunity: Opportunity,
    limits: RiskLimits,
    *,
    estimated_slippage_bps: Decimal,
    realized_daily_pnl_usd: Decimal = Decimal("0"),
    current_total_exposure_usd: Decimal | None = None,
    current_loan_balance_usd: Decimal = Decimal("900000"),
    realized_cumulative_pnl_usd: Decimal = Decimal("0"),
    profile: TraderProfile = TraderProfile.NORMAL,
) -> RiskDecision:
    # Profiles share this exact gate; profile cannot relax limits.
    _ = profile
    reasons: list[str] = []
    if opportunity.is_stale:
        reasons.append("market quote is stale")
    if opportunity.notional_usd > limits.max_position_usd:
        reasons.append("position exceeds maximum notional")
    total_exposure = (current_total_exposure_usd if current_total_exposure_usd is not None else opportunity.notional_usd)
    if total_exposure > limits.max_total_exposure_usd:
        reasons.append("total exposure exceeds hard $5,000,000 ceiling")
    if current_loan_balance_usd > limits.max_loan_balance_usd:
        reasons.append("loan balance exceeds hard $900,000 ceiling")
    if realized_cumulative_pnl_usd <= -limits.max_cumulative_loss_usd:
        reasons.append("hard cumulative loss stop reached; new trades are disabled")
    if estimated_slippage_bps > limits.max_slippage_bps:
        reasons.append("estimated slippage exceeds limit")
    if opportunity.net_edge_bps < limits.min_net_edge_bps:
        reasons.append("net edge is below minimum threshold")
    if realized_daily_pnl_usd <= -limits.max_daily_loss_usd:
        reasons.append("daily loss limit reached")
    return RiskDecision(approved=not reasons, reasons=reasons)
