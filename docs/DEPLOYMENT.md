# AILENE IV container deployment

This repository now builds a portable Docker image. Pull requests build the image without publishing it. A push to `main` builds and publishes two tags to GitHub Container Registry (GHCR):

- `ghcr.io/pequalsnp7-ship-it/ailene-iv:latest`
- `ghcr.io/pequalsnp7-ship-it/ailene-iv:sha-<commit>`

The image is a deployable **paper-mode API/dashboard container**, not a live trading service. Publishing an image does not deploy it to a hosting provider.

## Required runtime configuration

Set these in the hosting provider's secret/environment settings. Never bake them into the image.

- `AILENE_CONTROL_TOKEN`: required; use a long random secret.
- `PORT`: hosting platform's assigned port (defaults to 8000).
- `TRADING_MODE=paper`
- `LIVE_TRADING_ENABLED=false`

Optional:
- `GEMINI_API_KEY`
- `GEMINI_MODEL` (defaults to `gemini-2.5-flash`)
- `GEMINI_REQUIRED` (defaults to `false`)
- `MAX_POSITION_USD`, `MAX_DAILY_LOSS_USD`, `MAX_SLIPPAGE_BPS`, `MIN_NET_EDGE_BPS`

The public `/health` endpoint is intended for the platform's HTTP health check. Dashboard and control endpoints require the bearer token.

## Build and run locally

```bash
docker build -t ailene-iv:local .
docker run --rm -p 8000:8000 \
  -e AILENE_CONTROL_TOKEN='replace-with-a-long-random-secret' \
  -e TRADING_MODE=paper \
  -e LIVE_TRADING_ENABLED=false \
  ailene-iv:local
```

Open `http://localhost:8000`. Configure the same bearer token in the dashboard prompt.

## Hosting-provider step still required

To complete an actual hosted deployment, connect the GHCR image to the chosen container host, configure the environment variables above, attach persistent storage if/when a persistent ledger is implemented, and configure HTTPS, access restrictions, monitoring, and backups. No hosting provider or deployment credentials are configured in this repository, so this workflow publishes the image but does not claim to deploy a running service.

## Trading boundary

The image runs the existing paper-only application. There is no live quote adapter, wallet signing, ERC-4337 UserOperation submission, transaction broadcast, or real order route. Keep live-trading settings disabled. A real Base Mainnet test trade cannot be made from this image.
