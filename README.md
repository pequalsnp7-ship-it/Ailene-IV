# AILENE IV — Arbitrage Trader

A modular cross-DEX arbitrage research and execution workspace. The repository is intentionally **paper-trading only**: it analyzes supplied market snapshots, estimates costs, applies independent risk gates, and records simulated fills.

> **Status:** research scaffold. This is not a live trading release, audited strategy, or evidence of profitability.

## Project goals

- Separate market observations, opportunity math, risk decisions, and execution.
- Keep NORMAL and ASHLYNN NSIS as operating profiles over the same risk controls.
- Provide an independently testable risk gate and simulation-only execution ledger.
- Keep DEX adapters and ERC-4337/Pimlico sponsorship behind explicit interfaces.
- Default to no signing, no broadcast, and no real funds.

## Quick start

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest
uvicorn ailene.api:app --reload
```

Wallet guard tests:

```bash
cd web
npm test
```

## Base Mainnet wallet boundary

The optional browser-side wallet guard uses the OS-independent EIP-1193 provider interface and targets Base Mainnet (chain ID 8453 / `0x2105`). The expected MetaMask owner EOA is `0x8512c7F04e430020b7Bd1bE4840AC968c62cc6f1`.

The smart-account contract address is a separate required value. The repository does not yet contain the authoritative Base smart-account address, implementation, or ABI, so on-chain owner verification remains blocked until those details are configured. The guard fails closed if any of them is missing or the contract-specific verifier does not confirm authorization.

See [Base smart-account integration boundary](docs/BASE_SMART_ACCOUNT_INTEGRATION.md).

## Safety boundary

- `LIVE_TRADING_ENABLED=false` and `TRADING_MODE=paper` remain the operating defaults.
- There is no private-key/seed-phrase loading or backend signing.
- This wallet guard does not submit transactions or UserOperations.
- Any future transaction must require explicit MetaMask approval.
- Pimlico/ERC-4337 remains unimplemented pending verified account and EntryPoint details.
- Never commit seed phrases, private keys, RPC credentials, or API keys.
- Paper fills are simulations, not exchange fills. A positive displayed edge is not a guarantee of execution or profit.
- Live execution requires independent security review and fork-based integration testing.

## Operating profiles

`NORMAL` and `ASHLYNN_NSIS` share the same risk gate. Profile selection cannot bypass position, daily-loss, slippage, or minimum-edge controls. M-311/NSIS research is optional and is not a required premise of trader execution.

## Repository layout

- `src/ailene/` — Python opportunity, risk, paper execution, and API modules.
- `tests/` — Python regression tests.
- `web/src/base-wallet.mjs` — EIP-1193 Base wallet identity/owner-verification guard.
- `web/test/` — wallet guard tests.
