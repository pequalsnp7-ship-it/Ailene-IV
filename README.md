# AILENE IV — Arbitrage Trader

A modular cross-DEX arbitrage research and execution workspace. The repository is intentionally **paper-trading only**: it analyzes supplied market snapshots, estimates costs, applies independent risk gates, and records simulated fills.

> **Status:** research scaffold. This is not a live trading release, audited strategy, or evidence of profitability.

## Quick start

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest
uvicorn ailene.api:app --reload
```

## Start / Stop control

Open `web/automation.html` from the same origin as the FastAPI service. The Start button arms the in-memory paper executor; Stop disarms it and rejects subsequent paper execution requests. API routes:

- `GET /api/automation/status`
- `POST /api/automation/start`
- `POST /api/automation/stop`
- `POST /api/automation/submit`

The processor handles submitted market snapshots; it does not independently fetch exchange quotes or run a continuous trading loop. The controller is process-local and resets when the API process restarts.

## Google Gemini advisory agent

Set `GEMINI_API_KEY` in the deployment environment. The integration invokes Google's Gemini API to review each submitted opportunity. Gemini may veto a paper simulation but cannot override the deterministic risk gate. Set `GEMINI_REQUIRED=true` to reject submissions when Gemini is unavailable; otherwise the deterministic risk gate remains in force if no Gemini key is configured.

This is a per-opportunity Gemini API call, not a persistent autonomous agent runtime. Google Workspace/Cloud APIs and autonomous multi-agent orchestration are not configured. See [Gemini automation notes](docs/GEMINI_AUTOMATION.md).

## Base Mainnet wallet boundary

The optional browser-side wallet guard uses EIP-1193 and targets Base Mainnet (chain ID 8453 / `0x2105`). The expected MetaMask owner EOA is `0x8512c7F04e430020b7Bd1bE4840AC968c62cc6f1`. The smart-account contract address, implementation, ABI, and real on-chain verifier are still required before owner verification can succeed.

## Safety boundary

- `TRADING_MODE=paper` and `LIVE_TRADING_ENABLED=false` remain mandatory defaults.
- No private-key/seed-phrase loading, backend signing, UserOperation submission, or live order route exists.
- The Start/Stop control only gates paper simulations. It is not a kill switch for external exchange systems.
- The control endpoints have no authentication in this scaffold. Do not expose them publicly until authentication and authorization are added.
- Never commit seed phrases, private keys, RPC credentials, or API keys.
- Paper fills are simulations, not exchange fills. A positive displayed edge is not a guarantee of execution or profit.
