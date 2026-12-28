# AILENE IV — Base live-market and execution service

AILENE IV combines Base market discovery, M-311 route ranking, Uniswap live quote construction, Pimlico paymaster proxying, and a wallet-mediated execution console.

> **Deployment status:** the Render live console deploys from `feature/receipt-cost-measurement`. The Base (8453) execution path now includes a server-side EIP-7702 / ERC-4337 bridge using the documented `Simple7702Account` implementation, EntryPoint 0.8, and Pimlico sponsorship. The engine can submit an atomic cross-DEX UserOperation from the designated EOA after live route and cost checks.

- Base read-only quote coverage: Sushi API v7, Uniswap V3/V4 Trading API, PancakeSwap Smart Router, plus optional Aerodrome Swap API through `AERODROME_QUOTE_API_URL`. The UI prioritizes WETH/cbBTC, WETH/FAI and WETH/OVPP, includes USDC/AERO and custom Base token contracts, and can load any discovered pool pair after reading both ERC-20 decimals from Base RPC. The public pool board searches WETH, cbBTC, AERO, USDC, FAI and OVPP and filters by discovered DEX venue. Quote comparisons never submit transactions; public DexScreener pool discovery remains indicative, not executable.

## Current capabilities

- Public Base DEX pool discovery and historical candles.
- Multi-provider Base/Ethereum read-only RPC health and failover.
- Live Uniswap Trading API quote, approval-check, and swap-calldata construction.
- Atomic Base cross-DEX USDC → WETH → USDC execution: Uniswap first leg, Sushi return leg, WETH approval, and both swaps in one ERC-4337 UserOperation from the original EOA via EIP-7702.
- The second leg is simulated by Sushi; route eligibility uses conservative minimum output, live Uniswap/Sushi gas estimates, a fresh Base gas-price read, CoinGecko WETH/USD, and the configured Pimlico sponsorship markup.
- Chain-scoped Pimlico RPC/paymaster proxy for ERC-7677 sponsored wallet calls.
- Server-side signing from the Render Secret File, Pimlico-sponsored UserOperation submission, and on-chain receipt polling. The browser START/STOP controls operate the server executor and do not require an injected wallet.
- M-311 1,000-lane route ranking with eigenspace participation and a hard $25 projected net-profit floor.
- Route economics use a caller-supplied gas/sponsorship estimate; zero and stale estimates are rejected. The route-ranking endpoint does not itself obtain a Pimlico bill estimate or submit transactions.

## Live Base wallet setup

The console defaults to 5 USDC on Base and WETH as output. The server uses the designated EOA private key from the Render Secret File and the Base Pimlico sponsorship policy. On first execution, the EOA is delegated to the official `Simple7702Account` implementation using EIP-7702; subsequent batches use EntryPoint 0.8. The EOA address and funds remain unchanged.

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

## Execution bridge

- `bridge/execute.mjs` uses `permissionless` and `viem` to construct a `Simple7702Account` at the existing EOA address.
- `eth_sendUserOperation` is submitted through Pimlico EntryPoint 0.8 with the configured Base sponsorship policy. The first UserOperation includes the EIP-7702 authorization; later UserOperations reuse the same delegation.
- The backend constructs the complete Uniswap → Sushi call sequence, simulates and prices the return leg, prunes non-positive routes, then submits one atomic UserOperation. A revert rolls back every call in the batch.
- The engine stops on an uncertain/pending receipt and will not automatically resubmit an accepted UserOperation.
- The EIP-7702 delegation persists on the EOA until the owner explicitly revokes or replaces it. The owner retains the private key and direct control of the account.
- No trade is reported as complete until Pimlico returns a successful UserOperation receipt with a Base transaction hash.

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
