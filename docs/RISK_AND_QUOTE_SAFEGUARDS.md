# Risk accounting and quote-coherence safeguards

## Projected daily loss

Every candidate's estimated net P&L is added to the current UTC-day simulated P&L before the daily-loss limit is evaluated. A candidate is rejected if the projected total is less than or equal to the negative configured limit. The paper broker holds one lock across the P&L snapshot, deterministic risk evaluation, and ledger append, so concurrent submissions cannot all pass against the same stale P&L snapshot.

This is estimated mark-to-model paper P&L, not realized exchange P&L. The ledger remains process-local and resets on restart.

## Quote time coherence

Both quote timestamps must be timezone-aware (enforced by the model). The engine marks a candidate stale if the older quote exceeds the configured maximum age, if either timestamp is more than two seconds in the future, or if the two quote timestamps differ by more than five seconds. These defaults are conservative guardrails, not a substitute for venue-specific block-number and block-hash consistency.

## Remaining market-data correctness work

Current API input is still caller-supplied market snapshots. It does not independently verify token contract addresses, decimals, pool fee tiers, quote size, route, block number, or quote source signatures. A live market-data adapter must bind those fields to trusted chain data and use exact-input/exact-output quote simulation before any execution feature is considered.
