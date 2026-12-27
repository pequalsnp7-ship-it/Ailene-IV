from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum
from pydantic import BaseModel, ConfigDict, Field, field_validator


class TraderProfile(str, Enum):
    NORMAL = "NORMAL"
    ASHLYNN_NSIS = "ASHLYNN_NSIS"


class MarketQuote(BaseModel):
    model_config = ConfigDict(frozen=True)
    venue: str = Field(min_length=1, max_length=80)
    chain: str = Field(min_length=1, max_length=40)
    token_in: str = Field(min_length=1, max_length=20)
    token_out: str = Field(min_length=1, max_length=20)
    buy_price: Decimal = Field(gt=0, description="Quote price in token_out per token_in")
    sell_price: Decimal = Field(gt=0, description="Quote price in token_out per token_in")
    fee_bps: Decimal = Field(ge=0, lt=10_000)
    observed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @field_validator("observed_at")
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("observed_at must include a timezone")
        return value


class OpportunityRequest(BaseModel):
    buy: MarketQuote
    sell: MarketQuote
    notional_usd: Decimal = Field(gt=0)
    estimated_gas_usd: Decimal = Field(ge=0, default=Decimal("0"))
    estimated_slippage_bps: Decimal = Field(ge=0, lt=10_000, default=Decimal("0"))


class Opportunity(BaseModel):
    buy_venue: str
    sell_venue: str
    chain: str
    token_in: str
    token_out: str
    notional_usd: Decimal
    gross_spread_bps: Decimal
    total_cost_bps: Decimal
    net_edge_bps: Decimal
    estimated_net_profit_usd: Decimal
    gas_diagnostic_usd: Decimal = Decimal("0")
    observed_at: datetime
    is_stale: bool = False


class RiskDecision(BaseModel):
    approved: bool
    reasons: list[str] = Field(default_factory=list)


class PaperTrade(BaseModel):
    trade_id: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    profile: TraderProfile
    opportunity: Opportunity
    status: str = "SIMULATED"
    live_transaction_hash: str | None = None
