from datetime import datetime, timezone
from decimal import Decimal

from .models import Opportunity, OpportunityRequest

BPS = Decimal("10000")


def analyze_opportunity(
    request: OpportunityRequest,
    *,
    max_quote_age_seconds: int = 15,
    max_quote_skew_seconds: int = 5,
    max_future_skew_seconds: int = 2,
) -> Opportunity:
    buy, sell = request.buy, request.sell
    if (buy.chain.lower(), buy.token_in.lower(), buy.token_out.lower()) != (
        sell.chain.lower(), sell.token_in.lower(), sell.token_out.lower()
    ):
        raise ValueError("quotes must use the same chain and token pair")
    if buy.venue.casefold() == sell.venue.casefold():
        raise ValueError("buy and sell venues must differ")

    gross_bps = ((sell.sell_price - buy.buy_price) / buy.buy_price) * BPS
    venue_fees_bps = buy.fee_bps + sell.fee_bps
    gas_bps = (request.estimated_gas_usd / request.notional_usd) * BPS
    total_cost_bps = venue_fees_bps + gas_bps + request.estimated_slippage_bps
    net_bps = gross_bps - total_cost_bps
    net_profit = request.notional_usd * net_bps / BPS

    now = datetime.now(timezone.utc)
    buy_time = buy.observed_at.astimezone(timezone.utc)
    sell_time = sell.observed_at.astimezone(timezone.utc)
    oldest_age = (now - min(buy_time, sell_time)).total_seconds()
    future_skew = max((max(buy_time, sell_time) - now).total_seconds(), 0)
    quote_skew = abs((buy_time - sell_time).total_seconds())
    time_incoherent = (
        oldest_age > max_quote_age_seconds
        or future_skew > max_future_skew_seconds
        or quote_skew > max_quote_skew_seconds
    )

    return Opportunity(
        buy_venue=buy.venue,
        sell_venue=sell.venue,
        chain=buy.chain,
        token_in=buy.token_in,
        token_out=buy.token_out,
        notional_usd=request.notional_usd,
        gross_spread_bps=gross_bps,
        total_cost_bps=total_cost_bps,
        net_edge_bps=net_bps,
        estimated_net_profit_usd=net_profit,
        observed_at=min(buy_time, sell_time),
        is_stale=time_incoherent,
    )
