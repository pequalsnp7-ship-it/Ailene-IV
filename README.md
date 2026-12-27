# AILENE IV — Arbitrage Trader

A live-market cross-DEX arbitrage and execution service. Simulation and paper-trading endpoints are not part of the runtime. The public DEX market board is read-only; live quote construction and wallet submission use Uniswap and a Pimlico paymaster proxy.

> **Status:** live execution is opt-in and depends on wallet capability support. This is not an audited trading release or evidence of profitability.

## Project goals

- Separate market observations, opportunity math, risk decisions, and execution.
- Separate market observations from executable quotes and confirmed wallet receipts.
- Keep DEX adapters and ERC-4337/Pimlico sponsorship behind explicit interfaces.
- Never represent a quote, route estimate, or wallet acceptance as a completed trade.

## Quick start

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
pytest
uvicorn ailene.api:app --reload --env-file .env
```

API documentation: `http://127.0.0.1:8000/docs`

Live operator console: `http://127.0.0.1:8000/live`

## Live-test setup

The wallet execution path is disabled unless all of these server environment variables are configured. These credentials are not used by the public DEX market board:

- `LIVE_TRADING_ENABLED=true`
- `LIVE_OPERATOR_TOKEN`: long random operator secret, entered into the local console at runtime.
- `UNISWAP_API_KEY`: Uniswap Trading API key (execution quote/build only; not needed for public DEX market data).
- `PIMLICO_API_KEY`: Pimlico API key.

Never put any of these secrets in source control or browser code. The Uniswap and Pimlico keys remain on the server. The paymaster URL given to the wallet is a five-minute, signed proxy URL; it does not expose the Pimlico key.

The initial console defaults to a 5 USDC exact-input quote on Ethereum Mainnet and WETH as the output token. The amount and output token can be changed before requesting a quote. The console:

1. Connects to the user's injected MetaMask provider and verifies chain ID 1.
2. Checks MetaMask's `wallet_getCapabilities` response for atomic batch support and ERC-7677 `paymasterService` support.
3. Requests an approval check and quote from Uniswap's server API.
4. Requires a classic on-chain route, obtains the swap calldata, and includes any required approval in the same atomic call batch.
5. Shows the exact quote and asks for a separate confirmation before requesting `wallet_sendCalls`.
6. Polls `wallet_getCallsStatus` for the resulting receipt.

**No unsponsored fallback is used.** If MetaMask does not report `paymasterService.supported=true` on Ethereum, the console stops before submission. In that case the wallet integration must be enabled/supported before a Pimlico-sponsored test can run. A browser extension cannot be assumed to expose arbitrary EIP-7702 authorization signing.

The app never receives a seed phrase or private key and never signs on the server. MetaMask remains the signer. The first live swap is not automatic: the operator must review the quote and approve it in MetaMask.

### Gas accounting

Pimlico sponsorship is separate from the USDC notional, Uniswap route fees, and slippage. The wallet's transaction receipt shows on-chain execution data; Pimlico's own dashboard/billing record is the authoritative source for the sponsored amount billed to the account. The app does not impose a hard-coded trade-count or cumulative-notional ceiling on the live adapter.

### Deployment security

Run the console behind HTTPS and an authenticated operator-only deployment. The operator token protects quote/build endpoints; the short-lived paymaster proxy token limits the wallet-facing proxy URL. Do not expose this service as an unauthenticated public endpoint. Rotate API keys if they are ever disclosed.

## Public DEX market data

- `GET /api/dex/pools?network=base` returns public trending pools, price, liquidity, 24-hour volume and price-change data. Supported networks include Base and Ethereum.
- `GET /api/dex/history?network=base&pool_address=0x...&timeframe=hour&aggregate=1&limit=48` returns historical OHLCV candles for a selected pool.
- Both endpoints use the keyless GeckoTerminal Public API. They do not require a connected wallet, operator token, Uniswap API key, or Pimlico credentials.
- Public pool data is provider-cached (approximately one minute) and subject to public rate limits; it is not a tick-by-tick execution quote. Historical candles describe the selected pool, not a consolidated token-wide price.

## Current implementation

- Python core: public market discovery, provider quote comparison, net-edge calculation, and wallet execution adapters. The cross-DEX scanner does not yet generate and execute a complete two-leg arbitrage cycle.
- FastAPI service: health, public DEX discovery, profitable-route ranking, and protected live-provider proxy endpoints.
- Browser console: public DexScreener pool discovery and historical pool candles; separately, a manually approved single-venue Uniswap swap flow with MetaMask, Pimlico sponsorship, and wallet receipt polling. This is not an autonomous arbitrage trader.
- Unit tests for quote validation, route economics, and live input/token validation.

## Safety boundary

- `LIVE_TRADING_ENABLED` defaults to false.
- There is no private-key loading or server-side transaction signing.
- The live console will not submit unless the connected wallet reports both atomic call batching and ERC-7677 `paymasterService` support for Base. MetaMask's documented `wallet_getCapabilities` response currently documents atomic support only; use a compatible smart wallet/provider for Pimlico-sponsored execution.
- Quotes are time-sensitive. Always review token, amount, minimum received, route, and slippage in the wallet before approval.
- A wallet acceptance response is not a confirmed on-chain receipt.
- Fork/testnet validation and an independent security review remain outstanding before unattended or automated execution.

## Universal 3-SAT research track

The repository includes a reference 3-CNF DPLL solver, an independent SAT-assignment checker, a resolution-refutation checker, and exhaustive small-instance regression tests. These are validation tools, not a polynomial-time 3-SAT algorithm. DPLL has exponential worst-case behavior, and the resolution checker verifies supplied proofs without guaranteeing polynomial proof size or generation time.

See [the universal polynomial 3-SAT research specification](docs/UNIVERSAL_POLYNOMIAL_3SAT.md) for the required soundness, completeness, certificate, and worst-case bit-complexity obligations. No P=NP result is claimed.

## Repository layout

- `src/ailene/models.py` — market and trade data structures.
- `src/ailene/engine.py` — deterministic opportunity math.
- `src/ailene/live.py` — Uniswap/Pimlico server-side provider proxy and validation.
- `src/ailene/api.py` — FastAPI endpoints.
- `web/live-test.html` — MetaMask operator console.
- `tests/` — regression tests.

## Next milestones

1. Connect live cross-DEX exact-input buy/sell quotes, validate both legs against fresh executable calldata, and require at least $25 projected net profit after fees, slippage, and the actual live Base gas/sponsorship cost.
2. Run the CI suite and validate the console against the exact connected MetaMask build on Base.
3. Verify both swap legs can be submitted atomically and confirmed by a Base receipt before enabling autonomous execution.
4. Add persistent trade receipts and monitoring before enabling any unattended execution.
