# AILENE IV — Base live-market and execution service

AILENE IV combines Base market discovery, M-311 route ranking, Uniswap live quote construction, Pimlico paymaster proxying, and a wallet-mediated execution console.

> **Deployment status:** the Render live console deploys from `feature/receipt-cost-measurement`. Live trade preparation is available, but server-side unattended signing/submission is disabled. Every trade requires a person to review the exact atomic batch and approve it in the connected Base wallet.

- Base read-only quote coverage: Sushi API v7, Uniswap V3/V4 Trading API, PancakeSwap Smart Router, plus optional Aerodrome Swap API through `AERODROME_QUOTE_API_URL`. The UI prioritizes WETH/cbBTC, WETH/FAI and WETH/OVPP, includes USDC/AERO and custom Base token contracts, and can load any discovered pool pair after reading both ERC-20 decimals from Base RPC. The public pool board searches WETH, cbBTC, AERO, USDC, FAI and OVPP and filters by discovered DEX venue. Quote comparisons never submit transactions; public DexScreener pool discovery remains indicative, not executable.

## Current capabilities

- Public Base DEX pool discovery and historical candles.
- Multi-provider Base/Ethereum read-only RPC health and failover.
- Live Uniswap Trading API quote, approval-check, and swap-calldata construction.
- Atomic Base cross-DEX USDC → WETH → USDC trade preparation: Uniswap first leg, Sushi return leg, WETH approval, and both swaps are assembled into one wallet batch. A human must approve the batch in the connected wallet.
- The second leg is simulated by Sushi; route eligibility uses conservative minimum output, live Uniswap/Sushi gas estimates, a fresh Base gas-price read, CoinGecko WETH/USD, and the configured Pimlico sponsorship markup.
- Chain-scoped Pimlico RPC/paymaster proxy for ERC-7677 sponsored wallet calls.
- Browser wallet signing/submission with a separate explicit review and wallet-confirmation step. The autonomous scanner can prepare a route and then pauses for human approval; the agent API cannot submit trades.
- M-311 1,000-lane route ranking with eigenspace participation and no fixed $25 projected-profit floor.
- Route eligibility uses positive executable economics after venue fees and slippage. Gas and sponsorship estimates are diagnostic telemetry only; missing, zero, or stale gas estimates do not by themselves prune a route. Live Pimlico sponsorship acceptance remains a separate required execution check.

## Live Base wallet setup

The console defaults to 5 USDC on Base and WETH as output. The connected owner wallet signs and submits the exact atomic batch. The server never signs a trade on its own. The connected wallet and configured Base sponsorship policy must support the required atomic calls and sponsored paymaster flow.

Required server configuration:

- `LIVE_TRADING_ENABLED=true`
- `LIVE_OPERATOR_TOKEN`: at least 32 random characters.
- `UNISWAP_API_KEY`: Uniswap Developer Platform key.
- `PIMLICO_API_KEY` or `PIMLICO_BASE_RPC_URL`: Base-specific Pimlico RPC access.
- `PIMLICO_BASE_SPONSORSHIP_POLICY_ID`: Base sponsorship policy ID (or a policy ID in the configured Base RPC URL query).

The Ethereum-specific variables `PIMLICO_RPC_URL` and `PIMLICO_SPONSORSHIP_POLICY_ID` do not satisfy Base configuration. Keep all credential values in Render's secret configuration; never commit them or expose them to browser code. The operator token is entered into the browser console and sent only as a bearer credential to protected server endpoints.

The server never requests a seed phrase or private key. The connected smart wallet remains the signing authority. A route can be prepared autonomously, but a person must review the exact calls and approve the wallet submission. Voice agents cannot bypass this approval. The application refuses an unsponsored fallback.


## ChatGPT and Gemini voice operators

Use the same OpenAPI contract in both assistants:

- `https://ailene-iv-live-console.onrender.com/api/agent/openapi.json`
- Authentication: HTTP Bearer using the existing AILENE operator token. Keep it in each assistant's private action/connector credential settings; never paste it into conversation text.
- Available agent actions: authenticated status and live quote.
- Trade submission from an assistant is intentionally blocked. The assistant can explain the quote and direct the operator to the signed-in console; a human reviews the route and approves in the connected Base wallet.
- Code changes and production fixes must be proposed as reviewable changes and explicitly approved before merge/deploy. The bridge does not grant arbitrary shell, secret, or production-write access.

## Gas and route economics

No fixed Base gas allowance is used. Route economics subtract the supplied live network gas plus applicable sponsorship cost from gross spread, alongside venue fees and slippage. Each route request must include a positive gas estimate, its source, and its observation timestamp. Gas estimates older than the route freshness window are pruned. A value supplied by a caller is not independently verified by the scanner: the upstream quote producer must obtain it from the actual transaction/UserOperation and current sponsorship terms. Pimlico's billing records remain the authority for the sponsor-account charge.

## Execution bridge

- The agent bridge exposes an OpenAPI contract at `/api/agent/openapi.json` for ChatGPT Actions, Gemini function calling, and other OpenAPI-capable clients.
- Voice agents can read authenticated status and request live quotes. The agent execution endpoint deliberately returns HTTP 403; it never broadcasts.
- The dashboard prepares the Uniswap → Sushi call sequence and pauses for human review. The connected wallet must explicitly approve the atomic batch.
- The UI monitors wallet batch status and records a trade only after a confirmed receipt. An accepted/pending batch must be checked before any retry.

## Run locally

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
pytest
uvicorn ailene.api:app --reload --env-file .env
```

API documentation: `http://127.0.0.1:8000/docs`

Live console: `http://127.0.0.1:8000/live`

## Security and deployment

- Keep the live operator token and provider credentials in Render environment variables or a linked secret group.
- The Render service currently deploys the feature branch above; do not switch it to `main` until the tested changes have been merged there.
- Do not expose private keys in source, logs, client JavaScript, or chat.
- Wallet acceptance is not a confirmed receipt. Archive only receipts returned with a confirmed status.
- The current deployment is not a substitute for independent smart-contract, wallet, or execution-path review.

## Universal 3-SAT research track

The repository includes a reference 3-CNF DPLL solver, an independent SAT-assignment checker, a resolution-refutation checker, and exhaustive small-instance regression tests. These are validation tools, not a polynomial-time 3-SAT algorithm. DPLL has exponential worst-case behavior, and the resolution checker verifies supplied proofs without guaranteeing polynomial proof size or generation time.

See [the universal polynomial 3-SAT research specification](docs/UNIVERSAL_POLYNOMIAL_3SAT.md) for the required soundness, completeness, certificate, and worst-case bit-complexity obligations. No P=NP result is claimed.
