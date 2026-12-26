from datetime import datetime, timezone
from decimal import Decimal
from threading import RLock
from uuid import uuid4

from .models import Opportunity, PaperTrade, TraderProfile
from .risk import RiskDecision


class PaperBroker:
    """In-memory simulator and UTC-day mark-to-model P&L ledger; never accesses a wallet."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._trades: list[PaperTrade] = []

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

    def daily_simulated_pnl(self, *, now: datetime | None = None) -> Decimal:
        """Sum simulated opportunity P&L for the current UTC date (not realized exchange P&L)."""
        current_day = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).date()
        with self._lock:
            return sum(
                (
                    trade.opportunity.estimated_net_profit_usd
                    for trade in self._trades
                    if trade.created_at.astimezone(timezone.utc).date() == current_day
                ),
                Decimal("0"),
            )

    def history(self) -> list[PaperTrade]:
        with self._lock:
            return list(self._trades)
