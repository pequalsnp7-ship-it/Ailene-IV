from uuid import uuid4

from .models import Opportunity, PaperTrade, TraderProfile
from .risk import RiskDecision


class PaperBroker:
    """In-memory simulator. This class has no wallet or network access."""

    def __init__(self) -> None:
        self._trades: list[PaperTrade] = []

    def execute(self, opportunity: Opportunity, decision: RiskDecision, profile: TraderProfile) -> PaperTrade:
        if not decision.approved:
            raise PermissionError("risk gate rejected trade: " + "; ".join(decision.reasons))
        trade = PaperTrade(
            trade_id=str(uuid4()),
            profile=profile,
            opportunity=opportunity,
        )
        self._trades.append(trade)
        return trade

    def history(self) -> list[PaperTrade]:
        return list(self._trades)
