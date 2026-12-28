# AILENE IV — Base live-market and execution service

AILENE IV combines Base market discovery, M-311 route ranking, Uniswap live quote construction, Pimlico paymaster proxying, and a wallet-mediated execution console.

> **Deployment status:** the Render live console deploys from `feature/receipt-cost-measurement`. The deployed browser path is Base mainnet (chain 8453), not Ethereum Mainnet. This is a live-capable, operator-authorized wallet flow; it is **not yet an unattended autonomous cross-DEX arbitrage executor**.

- Base read-only quote coverage: Sushi API v7, Uniswap V3/V4 Trading API, PancakeSwap Smart Router, plus optional Aerodrome Swap API through `AERODROME_QUOTE_API_URL`. The UI prioritizes WETH/cbBTC, WETH/FAI and WETH/OVPP, includes USDC/AERO and custom Base token contracts, and can load any discovered pool pair after reading both ERC-20 decimals from Base RPC. The public pool board searches WETH, cbBTC, AERO, USDC, FAI and OVPP and filters by discovered DEX venue. Quote comparisons never submit transactions; public DexScreener pool discovery remains indicative, not executable.

## Current capabilities

- Public Base DEX pool discovery and historical candles.
- Multi-provider Base/Ethereum read-only RPC health and failover.
- Live Uniswap Trading API quote, approval-check, and swap-calldata construction.
- Atomic Base cross-DEX USDC → WETH → USDC execution preparation: Uniswap first leg, Sushi return leg, WETH approval, and both swaps in one `wallet_sendCalls` batch.
- The second leg is simulated by Sushi; route eligibility uses conservative minimum output, live Uniswap/Sushi gas estimates, a fresh Base gas-price read, CoinGecko WETH/USD, and the configured Pimlico sponsorship markup.
- Chain-scoped Pimlico RPC/paymaster proxy for ERC-7677 sponsored wallet calls.
- Browser wallet connection on Base, atomic `wallet_sendCalls`, wallet receipt polling, and receipt archive.
- M-311 1,000-lane route ranking with eigenspace participation and a hard $25 projected net-profit floor.
- Route economics use a caller-supplied gas/sponsorship estimate; zero and stale estimates are rejected. The route-ranking endpoint does not itself obtain a Pimlico bill estimate or submit transactions.

## Live Base wallet setup

The browser console defaults to 5 USDC on Base and WETH as output. The operator connects a compatible Base smart-wallet provider. The provider must report both atomic `wallet_sendCalls` support and ERC-7677 `paymasterService.supported=true` for Base.

Required server configuration:

- `LIVE_TRADING_ENABLED=true`
- `LIVE_OPERATOR_TOKEN`: at least 32 random characters.
- `UNISWAP_API_KEY`: Uniswap Developer Platform key.
- `PIMLICO_API_KEY` or `PIMLICO_BASE_RPC_URL`: Base-specific Pimlico RPC access.
- `PIMLICO_BASE_SPONSORSHIP_POLICY_ID`: Base sponsorship policy ID (or a policy ID in the configured Base RPC URL query).

The Ethereum-specific variables `PIMLICO_RPC_URL` and `PIMLICO_SPONSORSHIP_POLICY_ID` do not satisfy Base configuration. Keep all credential values in Render's secret configuration; never commit them or expose them to browser code. The operator token is entered into the browser console and sent only as a bearer credential to protected server endpoints.

The server never requests a seed phrase or private key. The connected smart wallet remains the signing authority. The operator must review the exact quote and explicitly approve the wallet submission. The application refuses an unsponsored fallback.

## Gas and route economics

No fixed Base gas allowance is used. Route economics subtract the supplied live network gas plus applicable sponsorship cost from gross spread, alongside venue fees and slippage. Each route request must include a positive gas estimate, its source, and its observation timestamp. Gas estimates older than the route freshness window are pruned. A value supplied by a caller is not independently verified by the scanner: the upstream quote producer must obtain it from the actual transaction/UserOperation and current sponsorship terms. Pimlico's billing records remain the authority for the sponsor-account charge.

## What is not yet implemented

- The 1,000-lane endpoint ranks caller-supplied quote pairs. It does not construct all live route lanes, authorize a trade, or submit a transaction.
- The live browser path now prepares a two-leg Uniswap→Sushi USDC/WETH round trip in one atomic Base smart-wallet batch. The supported production pair is currently canonical Base WETH and USDC only; broader tokens and venues are not enabled by this path.
- The wallet still supplies signing authority and the operator approves the batch. No private key is stored server-side and no unattended server-side signer is deployed.
- The current implementation does not prove or guarantee profitability. Quotes can move, revert, or be affected by MEV and network conditions. The $25 gate is applied to conservative quoted output after estimated network gas and Pimlico sponsorship markup; final realized gas, including Base L1 data fees, must be reconciled from the confirmed receipt and Pimlico billing record.
- A production-ready two-leg executor still needs live exact-input/exact-output route construction, same-block simulation, atomic execution semantics, realized gas/sponsorship accounting, durable idempotent execution records, and receipt reconciliation.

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
