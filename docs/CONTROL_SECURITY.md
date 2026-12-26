# Control security and paper P&L safeguards

## Control token

All dashboard control, voice, paper execution, paper history, and opportunity-analysis endpoints require an HTTP bearer token configured as `AILENE_CONTROL_TOKEN`. If the token is unset, these endpoints fail closed with HTTP 503. Missing or incorrect bearer credentials return HTTP 401. The dashboard prompts for the token and keeps it in page memory only; it does not write it to localStorage, sessionStorage, or a URL.

Use a long random secret supplied through the deployment secret manager. Serve the dashboard only over HTTPS outside localhost. Rotate the token through the deployment secret manager if it is exposed. This is a single shared bearer credential, not user identity, role-based access control, or an audit log.

## Stop semantics

The executor atomically admits work by incrementing an in-flight counter under a condition lock. Stop first closes admission, then waits until all already-admitted paper simulations have exited. Stop therefore returns only after in-flight work has drained. New work and Start requests are rejected during the drain. This is a paper-simulation drain control, not a live-exchange kill switch.

## Daily simulated P&L

The paper broker totals each accepted trade's modeled `estimated_net_profit_usd` for the current UTC day. The deterministic risk gate receives this daily simulated P&L and rejects further opportunities once it is at or below the negative daily-loss limit. This is mark-to-model paper P&L, not realized exchange P&L, settlement accounting, or a persistent ledger. The ledger resets when the process restarts.

## Remaining deployment controls

Keep the service private until HTTPS, secret management, host-level access restrictions, monitoring, and backup/recovery are configured. The token is sent in an Authorization header; do not put it in query parameters or logs. The service still has no multi-user identity system, persistent database, live market data, or live trading path.
