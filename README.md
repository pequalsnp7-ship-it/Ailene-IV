# AILENE IV — Arbitrage Trader

A modular cross-DEX arbitrage research and execution workspace. The repository is intentionally **paper-trading only**: it analyzes supplied market snapshots, estimates costs, applies deterministic risk checks, and records simulated trades.

> **Status:** research scaffold. This is not a live trading release, audited strategy, or evidence of profitability.

## Quick start

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest
uvicorn ailene.api:app --reload
```

## Container deployment

A Docker image build is included. Pull requests build the image; pushes to `main` publish it to GitHub Container Registry. See [container deployment instructions](docs/DEPLOYMENT.md). This publishes a container image only; a hosting provider must still be configured to run it.

## Release preflight

Use [the AILENE IV preflight checklist](docs/PREFLIGHT_CHECKLIST.md) as the release gate. It separates repository hygiene, CI, quote correctness, risk accounting, API security, wallet integration, and live-release requirements.

## Private dashboard and control access

Set a strong `AILENE_CONTROL_TOKEN` in the server environment. The dashboard prompts for it and sends it as a bearer token in the Authorization header. If it is not configured, protected endpoints fail closed. Use HTTPS and a secret manager outside localhost. See [control security and paper safeguards](docs/CONTROL_SECURITY.md).

## Start / Stop control

Open the dashboard from the same origin as the FastAPI service. Start arms the in-memory paper executor. Stop closes admission to new work and waits for in-flight simulations to finish. The controller is process-local and resets when the API process restarts.

## Paper P&L status

The current paper ledger is **not settlement-based**: it sums each trade's estimated opportunity profit when the paper trade is created. This is modeled opportunity P&L, not a realized or independently settled paper outcome. The ledger is in-memory and resets on process restart. Treat daily-loss accounting as provisional until explicit settlement records, persistence, and restart/concurrency tests are complete.

## Google Gemini advisory and voice assistant

Set `GEMINI_API_KEY` in the server environment. Gemini may veto a paper simulation but cannot override deterministic risk checks. Set `GEMINI_REQUIRED=true` to reject submissions when Gemini is unavailable. The voice endpoint is also protected by the control token. Browser speech recognition and speech synthesis provide the first voice interface; this is not native Gemini Live audio.

## Base Mainnet wallet boundary

The optional browser-side wallet guard targets Base Mainnet (chain ID 8453 / `0x2105`). The expected MetaMask owner EOA is `0x8512c7F04e430020b7Bd1bE4840AC968c62cc6f1`. The smart-account contract address, implementation, ABI, and real on-chain verifier are still required before owner verification can succeed.

## Safety boundary

- `TRADING_MODE=paper` and `LIVE_TRADING_ENABLED=false` remain mandatory defaults.
- No private-key/seed-phrase loading, backend signing, UserOperation submission, or live order route exists.
- Stop drains in-flight paper work; it is not a kill switch for external exchange systems.
- Control endpoints require `AILENE_CONTROL_TOKEN`; never expose the service publicly without HTTPS and appropriate infrastructure controls.
- Never commit seed phrases, private keys, RPC credentials, or API keys.
- Paper fills are simulations, not exchange fills. A positive modeled edge is not a guarantee of execution or profit.
