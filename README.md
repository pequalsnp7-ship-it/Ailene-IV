# AILENE IV — Arbitrage Trader

A modular cross-DEX arbitrage research and execution workspace. This first repository baseline is intentionally **paper-trading only**: it discovers candidate price differences from supplied market snapshots, estimates costs, applies independent risk gates, and records simulated fills.

> **Status:** initial scaffold. This is not a live trading release, audited strategy, or evidence of profitability. Historical testing mentioned in project discussions has not yet been imported or independently verified in this repository.

## Project goals

- Separate market observations, opportunity math, risk decisions, and execution.
- Keep NORMAL and ASHLYNN NSIS as operating profiles over the same risk controls.
- Provide an independently testable risk gate and append-only paper-trade ledger.
- Keep DEX adapters and ERC-4337/Pimlico sponsorship behind explicit interfaces.
- Default to no signing, no broadcast, and no real funds.

## Current implementation

- Python core: normalized market snapshots, net-edge calculation, risk checks, and in-memory paper execution.
- FastAPI service: health, opportunity analysis, and paper execution endpoints.
- Unit tests for cost math, risk rejection, and paper execution.
- Environment template contains no secrets.

## Quick start

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest
uvicorn ailene.api:app --reload
```

Open `http://127.0.0.1:8000/docs` for the local API docs.

## Safety boundary

- `LIVE_TRADING_ENABLED` is hard-disabled in this baseline. There is no private-key loading, transaction signing, wallet connection, paymaster call, or on-chain submission path.
- Do not put seed phrases, private keys, RPC secrets, API keys, or wallet credentials in source control.
- Paper fills are simulations, not exchange fills. A displayed positive edge is not a guarantee that a route can be executed at that price.
- Before any live integration: add chain- and pool-specific adapters, validate token decimals and pool fees, model gas and slippage conservatively, add nonce/reorg handling, obtain independent security review, and test on a fork/testnet.
- Pimlico/ERC-4337 is a planned adapter boundary only; no UserOperation is currently built or submitted.

## Universal 3-SAT research track

The repository includes a reference 3-CNF DPLL solver, an independent SAT-assignment checker, a resolution-refutation checker, and exhaustive small-instance regression tests. These are validation tools, not a polynomial-time 3-SAT algorithm. DPLL has exponential worst-case behavior, and the resolution checker verifies supplied proofs without guaranteeing polynomial proof size or generation time.

See [the universal polynomial 3-SAT research specification](docs/UNIVERSAL_POLYNOMIAL_3SAT.md) for the required soundness, completeness, certificate, and worst-case bit-complexity obligations. No P=NP result is claimed.

## Operating profiles

`NORMAL` and `ASHLYNN_NSIS` use the same risk gate. The profile is descriptive metadata and cannot bypass position, daily-loss, slippage, or minimum-edge checks. M-311/NSIS research is optional and is not required for this trader's execution logic.

## Repository layout

- `src/ailene/models.py` — market and trade data structures.
- `src/ailene/engine.py` — deterministic opportunity math.
- `src/ailene/risk.py` — independent risk checks.
- `src/ailene/paper.py` — simulation-only execution ledger.
- `src/ailene/api.py` — local FastAPI endpoints.
- `tests/` — regression tests.

## Next milestones

1. Import and reconcile the historical test suite/results and the existing AILENE implementation.
2. Add read-only market-data adapters with source timestamps and stale-data rejection.
3. Add DEX-specific quote adapters and fork-based integration tests.
4. Add a reviewed ERC-4337/Pimlico adapter in a separate, disabled-by-default package.
5. Add a Next.js operator dashboard after API contracts stabilize.
6. Only consider live execution after explicit approval and independent audit.
