from datetime import datetime, timezone
from decimal import Decimal
from threading import RLock
from uuid import uuid4

from .models import Opportunity, PaperTrade, TraderProfile
from .risk import RiskLimits, evaluate
from .models import RiskDecision


class PaperBroker:
    """In-memory simulator with atomic risk-check-and-record and UTC-day modeled P&L."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._trades: list[PaperTrade] = []

    def _daily_pnl_locked(self, now: datetime | None = None) -> Decimal:
        current_day = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).date()
        return sum(
            (
                trade.opportunity.estimated_net_profit_usd
                for trade in self._trades
                if trade.created_at.astimezone(timezone.utc).date() == current_day
            ),
            Decimal("0"),
        )

    def execute(self, opportunity: Opportunity, decision: RiskDecision, profile: TraderProfile) -> PaperTrade:
        if not decision.approved:
            raise PermissionError("risk gate rejected trade: " + "; ".join(decision.reasons))
        trade = PaperTrade(
            trade_id=str(uuid4()),
            profile=profile,
            opportunity=opportunity,
        )
        with self._lock:
            self._trades.append(trade)
        return trade

    def execute_with_risk(
        self,
        opportunity: Opportunity,
        limits: RiskLimits,
        *,
        estimated_slippage_bps: Decimal,
        profile: TraderProfile,
    ) -> tuple[PaperTrade | None, RiskDecision, Decimal]:
        """Atomically check projected daily P&L and append an approved paper trade."""
        with self._lock:
            current_pnl = self._daily_pnl_locked()
            decision = evaluate(
                opportunity,
                limits,
                estimated_slippage_bps=estimated_slippage_bps,
                daily_pnl_usd=current_pnl,
                profile=profile,
            )
            if not decision.approved:
                return None, decision, current_pnl
            trade = PaperTrade(
                trade_id=str(uuid4()),
                profile=profile,
                opportunity=opportunity,
            )
            self._trades.append(trade)
            return trade, decision, current_pnl

    def daily_simulated_pnl(self, *, now: datetime | None = None) -> Decimal:
        """Sum simulated opportunity P&L for the current UTC date (not realized exchange P&L)."""
        with self._lock:
            return self._daily_pnl_locked(now)

    def history(self) -> list[PaperTrade]:
        with self._lock:
            return list(self._trades)
