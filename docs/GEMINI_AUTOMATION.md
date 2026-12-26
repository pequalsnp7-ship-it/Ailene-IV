# AILENE IV Start/Stop and Gemini advisory integration

## Control surface

- `POST /api/automation/start` arms the paper arbitrage processor.
- `POST /api/automation/stop` disarms it immediately for subsequent submissions.
- `GET /api/automation/status` reports the current in-process state.
- `POST /api/automation/submit` accepts a market snapshot only while started.

Open `web/automation.html` from the same origin as the FastAPI service to use the Start and Stop buttons.

## Gemini API

Set `GEMINI_API_KEY` in the deployment environment and optionally `GEMINI_MODEL`. The integration calls Google's Gemini generateContent API as an advisory review for each submitted opportunity. Gemini output can veto a paper simulation but can never override the deterministic risk gate or approve a live transaction. If the API key is absent, the advisor is unavailable and submissions fail closed.

The Gemini API is a model endpoint, not a persistent autonomous agent runtime. This implementation invokes the model per submitted opportunity; it does not claim that independent agents are running continuously. Google Workspace/Cloud APIs are not configured by this integration.

## Safety and deployment

- The processor is paper-only and in-memory; restarting the API resets its running state and counters.
- Stop prevents new submissions. It does not reverse a paper trade already recorded.
- No signing, UserOperation, broadcast, or live order path is present.
- The control endpoints have no authentication in this development scaffold. Do not expose them to the public internet until authentication, authorization, CSRF protections, and deployment controls are added.
- Run behind a trusted local network during development. Keep API keys in environment secrets, never in source control.
