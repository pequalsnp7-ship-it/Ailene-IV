import os
import re
import asyncio
import json
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
from importlib.resources import files as resource_files
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
from fastapi import Body, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, RedirectResponse, StreamingResponse
from pydantic import BaseModel, Field

from .engine import analyze_opportunity, rank_m311_decisions
from .m311_population import LANE_COUNT, M311Lane
from .profitable_routes import ROUTE_LANE_COUNT, RouteLane, scan_profitable_routes
from .models import OpportunityRequest, TraderProfile
from .paper import PaperBroker
from .risk import RiskLimits, evaluate
from .rpc_providers import probe_rpc_providers, rpc_read
from .live import (
    USDC_MAINNET,
    WETH_MAINNET,
    USDC_BASE,
    WETH_BASE,
    LiveExecutionUnavailable,
    authorize_operator,
    live_is_configured,
    make_paymaster_proxy_token,
    pimlico_proxy,
    UNISWAP_URL,
    chain_config,
    validate_address,
    validate_amount_usdc,
    verify_paymaster_proxy_token,
    require_live_configuration,
)

app = FastAPI(title="AILENE IV API", version="0.2.0", description="Paper-first arbitrage research API")
broker = PaperBroker()

# Shared HTTP/2 keep-alive pool reduces repeated TLS setup on quote refreshes.
_provider_http: httpx.AsyncClient | None = None


def _provider_client() -> httpx.AsyncClient:
    global _provider_http
    if _provider_http is None or _provider_http.is_closed:
        _provider_http = httpx.AsyncClient(
            timeout=httpx.Timeout(25.0, connect=4.0),
            limits=httpx.Limits(max_connections=40, max_keepalive_connections=20, keepalive_expiry=30.0),
        )
    return _provider_http


async def _uniswap_post_pooled(
    endpoint: str, payload: dict[str, Any], chain_id: int | None = None
) -> dict[str, Any]:
    chain_id = int(chain_id or payload.get("chainId") or payload.get("tokenInChainId") or 1)
    require_live_configuration(chain_id)
    response = await _provider_client().post(
        f"{UNISWAP_URL}/{endpoint}",
        headers={"x-api-key": os.environ["UNISWAP_API_KEY"], "accept": "application/json",
                 "content-type": "application/json"},
        json=payload,
    )
    response.raise_for_status()
    return response.json()


async def uniswap_post(endpoint: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Injectable adapter for live Uniswap Trading API requests."""
    return await _uniswap_post_pooled(endpoint, payload)


@app.on_event("shutdown")
async def close_provider_client() -> None:
    global _provider_http
    if _provider_http is not None and not _provider_http.is_closed:
        await _provider_http.aclose()
    _provider_http = None

# Process-local standby control plane. These slots do not place trades.
agent_pool: dict[str, Any] = {
    "running": False, "requested_agents": 1, "active_agents": 0,
    "mode": "stopped", "engine_ready": False,
    "message": "Execution adapter is not connected; agent slots cannot trade.",
}
agent_pool_lock = asyncio.Lock()
agent_stop_event: asyncio.Event | None = None
agent_tasks: list[asyncio.Task] = []


async def _standby_agent(agent_id: int, stop_event: asyncio.Event) -> None:
    while not stop_event.is_set():
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=15.0)
        except asyncio.TimeoutError:
            pass


class AgentPoolRequest(BaseModel):
    agents: int = Field(ge=1, le=500)
limits = RiskLimits(
    max_position_usd=Decimal("5000000"),
    max_daily_loss_usd=Decimal("900000"),
    max_slippage_bps=Decimal(os.getenv("MAX_SLIPPAGE_BPS", "50")),
    min_net_edge_bps=Decimal(os.getenv("MIN_NET_EDGE_BPS", "30")),
)


class M311LaneInput(BaseModel):
    lane_id: int = Field(ge=0)
    assignments: dict[int, bool] = Field(default_factory=dict)
    eigenvector: list[float]


class M311RankRequest(BaseModel):
    clauses: list[list[int]]
    lanes: list[M311LaneInput]
    eigenspace_basis: list[list[float]]


class ProfitableRouteLaneInput(BaseModel):
    lane_id: int = Field(ge=0)
    request: OpportunityRequest
    eigenvector: list[float]


class ProfitableRouteScanRequest(BaseModel):
    lanes: list[ProfitableRouteLaneInput]
    eigenspace_basis: list[list[float]]


class DexQuoteCompareRequest(BaseModel):
    chain_id: int = Field(default=8453, ge=1)
    token_in: str
    token_out: str
    amount: str
    swapper: str | None = None
    max_slippage: float = Field(default=0.005, gt=0, le=0.05)


class LiveSwapRequest(BaseModel):
    wallet_address: str
    chain_id: int = Field(default=8453, ge=1)
    amount_usdc: str = "5"
    token_out: str = WETH_BASE


class LiveSwapBuildRequest(BaseModel):
    quote: dict[str, Any]
    permit_data: dict[str, Any] | None = None
    signature: str | None = None


def _require_m311_live_route_gate(chain_id: int) -> None:
    if chain_id == 8453:
        raise HTTPException(
            status_code=503,
            detail=(
                "Base live execution is locked until the M-311 1,000-lane cross-DEX "
                "verifier is connected to this wallet flow and confirms at least $25 "
                "projected net profit after venue fees and slippage. No swap was prepared."
            ),
        )


def _operator(authorization: str | None, chain_id: int = 1) -> None:
    try:
        authorize_operator(authorization, chain_id)
    except LiveExecutionUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc


def _validate_live_request(request: LiveSwapRequest) -> tuple[str, str, str, int, str]:
    try:
        wallet = validate_address(request.wallet_address, "wallet_address")
        token_out = validate_address(request.token_out, "token_out")
        amount = validate_amount_usdc(request.amount_usdc)
        chain = chain_config(request.chain_id)
    except (ValueError, LiveExecutionUnavailable) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    token_in = chain["usdc"]
    if token_out.lower() == token_in.lower():
        raise HTTPException(status_code=422, detail="Input and output tokens must differ.")
    if Decimal(amount) / Decimal(1_000_000) > Decimal("5000000"):
        raise HTTPException(status_code=422, detail="Trade exceeds hard $5,000,000 notional ceiling.")
    return wallet, token_out, amount, request.chain_id, token_in


@app.get("/health")
def health() -> dict[str, str | bool]:
    return {"status": "ok", "mode": "paper", "live_trading_enabled": False, "live_chain": "Base", "live_route_gate_ready": False}


@app.get("/", include_in_schema=False)
@app.get("/dashboard", include_in_schema=False)
def live_dashboard_redirect():
    """Make the service URL and /dashboard open the actual live console."""
    return RedirectResponse(url="/live", status_code=307)


@app.get("/live")
def live_console():
    return FileResponse(str(resource_files("ailene").joinpath("static", "live-test.html")),
                        media_type="text/html")


@app.get("/api/agents/status")
def agents_status() -> dict[str, Any]:
    return dict(agent_pool)


@app.put("/api/agents/count")
async def set_agent_count(request: AgentPoolRequest, authorization: str | None = Header(default=None)):
    _operator(authorization)
    async with agent_pool_lock:
        agent_pool["requested_agents"] = request.agents
        if agent_pool["running"]:
            await _stop_agent_tasks()
            await _start_agent_tasks(request.agents)
    return dict(agent_pool)


async def _stop_agent_tasks() -> None:
    global agent_stop_event, agent_tasks
    if agent_stop_event is not None:
        agent_stop_event.set()
    for task in agent_tasks:
        task.cancel()
    if agent_tasks:
        await asyncio.gather(*agent_tasks, return_exceptions=True)
    agent_tasks = []
    agent_stop_event = None
    agent_pool["active_agents"] = 0


async def _start_agent_tasks(count: int) -> None:
    global agent_stop_event, agent_tasks
    agent_stop_event = asyncio.Event()
    agent_tasks = [asyncio.create_task(_standby_agent(i + 1, agent_stop_event)) for i in range(count)]
    agent_pool["active_agents"] = count


@app.post("/api/agents/start")
async def start_agents(authorization: str | None = Header(default=None)):
    _operator(authorization)
    async with agent_pool_lock:
        if not agent_pool["running"]:
            await _start_agent_tasks(int(agent_pool["requested_agents"]))
        agent_pool.update({
            "running": True, "mode": "standby", "engine_ready": False,
            "message": "Agent slots are running in standby. No market scanner or execution adapter is connected; no trades will be placed.",
        })
    return dict(agent_pool)


@app.post("/api/agents/stop")
async def stop_agents(authorization: str | None = Header(default=None)):
    _operator(authorization)
    async with agent_pool_lock:
        await _stop_agent_tasks()
        agent_pool.update({
            "running": False, "mode": "stopped", "engine_ready": False,
            "message": "Agent pool stopped.",
        })
    return dict(agent_pool)


@app.get("/api/live/status")
def live_status(chain_id: int = Query(default=8453)) -> dict[str, Any]:
    """Expose chain-specific readiness and missing variable NAMES only."""
    missing: list[str] = []
    try:
        config = chain_config(chain_id)
    except LiveExecutionUnavailable as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if os.getenv("LIVE_TRADING_ENABLED", "").lower() != "true":
        missing.append("LIVE_TRADING_ENABLED=true")
    token = os.getenv("LIVE_OPERATOR_TOKEN", "")
    if len(token) < 32 or token == "replace-with-a-long-random-secret":
        missing.append("LIVE_OPERATOR_TOKEN (32+ characters)")
    if not os.getenv("UNISWAP_API_KEY"):
        missing.append("UNISWAP_API_KEY (Uniswap Developer Platform)")
    from .live import pimlico_rpc_url, pimlico_policy_id
    try:
        pimlico_rpc_url(chain_id)
    except LiveExecutionUnavailable:
        missing.append(config["rpc_env"] + " or PIMLICO_API_KEY")
    if not pimlico_policy_id(chain_id):
        missing.append(config["policy_env"])
    return {
        "configured": not missing,
        "missing_configuration": missing,
        "state": "ready" if not missing else "configuration_required",
        "chain": config["name"],
        "chain_id": chain_id,
        "operator_token_required": True,
        "sponsorship_policy_id_configured": bool(pimlico_policy_id(chain_id)),
        "sponsorship_policy_id": pimlico_policy_id(chain_id) or None,
        "execution_gate_ready": False,
        "execution_gate_blocker": (
            "M-311 1,000-lane cross-DEX verification is not yet connected to the live wallet flow; "
            "the $25 projected net-profit floor cannot yet be verified."
        ) if chain_id == 8453 else None,
    }


@app.post("/api/live/check-approval")
async def live_check_approval(
    request: LiveSwapRequest,
    authorization: str | None = Header(default=None),
):
    _require_m311_live_route_gate(request.chain_id)
    _operator(authorization, request.chain_id)
    wallet, token_out, amount, chain_id, token_in = _validate_live_request(request)
    payload = {
        "walletAddress": wallet,
        "token": token_in,
        "amount": amount,
        "chainId": chain_id,
        "tokenOut": token_out,
        "tokenOutChainId": chain_id,
    }
    try:
        result = await _uniswap_post_pooled("check_approval", payload)
    except httpx.HTTPStatusError as exc:
        raise HTTPException(status_code=502, detail=f"Uniswap approval check failed: {exc.response.text[:500]}") from exc
    except (httpx.HTTPError, LiveExecutionUnavailable) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return result


async def _coingecko_reference_prices(token_out: str, chain_id: int, token_in: str) -> dict[str, Any]:
    """Fetch independent USD spot references for USDC and the output token."""
    addresses = f"{token_in},{token_out}"
    params = {
        "contract_addresses": addresses,
        "vs_currencies": "usd",
        "include_24hr_change": "true",
        "include_last_updated_at": "true",
    }
    headers = {"accept": "application/json"}
    demo_key = os.getenv("COINGECKO_DEMO_API_KEY", "").strip()
    pro_key = os.getenv("COINGECKO_PRO_API_KEY", "").strip()
    base = "https://api.coingecko.com/api/v3"
    platform = "base" if chain_id == 8453 else "ethereum"
    if pro_key:
        base = "https://pro-api.coingecko.com/api/v3"
        headers["x-cg-pro-api-key"] = pro_key
    elif demo_key:
        headers["x-cg-demo-api-key"] = demo_key
    client = _provider_client()
    response = await client.get(
            f"{base}/simple/token_price/{platform}",
            params=params,
        headers=headers,
    )
    response.raise_for_status()
    data = response.json()
    usdc = data.get(token_in.lower(), {})
    output = data.get(token_out.lower(), {})
    if not usdc.get("usd") or not output.get("usd"):
        raise LiveExecutionUnavailable(
            "CoinGecko did not return USD reference prices for both USDC and the selected output token."
        )
    return {
        "provider": "CoinGecko",
        "chain": platform,
        "vs_currency": "usd",
        "usdc": {
            "price_usd": usdc["usd"],
            "change_24h_percent": usdc.get("usd_24h_change"),
            "last_updated_at": usdc.get("last_updated_at"),
        },
        "token_out": {
            "address": token_out,
            "price_usd": output["usd"],
            "change_24h_percent": output.get("usd_24h_change"),
            "last_updated_at": output.get("last_updated_at"),
        },
    }


@app.post("/api/live/quote")
async def live_quote(
    request: LiveSwapRequest,
    authorization: str | None = Header(default=None),
):
    _require_m311_live_route_gate(request.chain_id)
    _operator(authorization, request.chain_id)
    wallet, token_out, amount, chain_id, token_in = _validate_live_request(request)
    payload = {
        "type": "EXACT_INPUT",
        "amount": amount,
        "tokenInChainId": chain_id,
        "tokenOutChainId": chain_id,
        "tokenIn": token_in,
        "tokenOut": token_out,
        "swapper": wallet,
        "slippageTolerance": 0.5,
        "protocols": ["V2", "V3", "V4"],
    }
    try:
        # Uniswap is the executable venue quote; CoinGecko is the independent USD market reference.
        result, market_reference = await asyncio.gather(
            uniswap_post("quote", payload),
            _coingecko_reference_prices(token_out, chain_id, token_in),
        )
        expiry, signature = make_paymaster_proxy_token(chain_id)
    except httpx.HTTPStatusError as exc:
        raise HTTPException(status_code=502, detail=f"Live quote provider failed: {exc.response.text[:500]}") from exc
    except (httpx.HTTPError, LiveExecutionUnavailable) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    result["market_reference"] = market_reference
    result["quote_sources"] = {
        "executable": "Uniswap Trading API",
        "independent_usd_reference": "CoinGecko API",
    }
    result["paymaster_proxy"] = {"expiry": expiry, "signature": signature}
    return result


@app.post("/api/market/stream")
async def market_stream(
    request: LiveSwapRequest,
    http_request: Request,
    authorization: str | None = Header(default=None),
):
    """Stream fresh Uniswap execution quotes plus CoinGecko USD references."""
    _require_m311_live_route_gate(request.chain_id)
    _operator(authorization, request.chain_id)
    wallet, token_out, amount, chain_id, token_in = _validate_live_request(request)

    async def events():
        while True:
            if await http_request.is_disconnected():
                break
            try:
                payload = {
                    "type": "EXACT_INPUT",
                    "amount": amount,
                    "tokenInChainId": chain_id,
                    "tokenOutChainId": chain_id,
                    "tokenIn": token_in,
                    "tokenOut": token_out,
                    "swapper": wallet,
                    "slippageTolerance": 0.5,
                    "protocols": ["V2", "V3", "V4"],
                }
                uniswap_quote, reference = await asyncio.gather(
                    _uniswap_post_pooled("quote", payload),
                    _coingecko_reference_prices(token_out, chain_id, token_in),
                )
                packet = {
                    "type": "market",
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "uniswap": uniswap_quote,
                    "coingecko": reference,
                    "sources": ["Uniswap Trading API", "CoinGecko API"],
                }
                yield "data: " + json.dumps(packet, default=str) + chr(10) + chr(10)
            except Exception as exc:
                yield "data: " + json.dumps({
                    "type": "error", "timestamp": datetime.now(timezone.utc).isoformat(),
                    "message": str(exc)[:300],
                }) + chr(10) + chr(10)
            await asyncio.sleep(8)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )



@app.get("/api/rpc/status")
async def rpc_provider_status(network: str = Query(default="base")):
    """Probe independent public/keyed RPC providers for Base or Ethereum."""
    network = network.lower().strip()
    try:
        return await probe_rpc_providers(network)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/api/rpc/block")
async def rpc_latest_block(network: str = Query(default="base")):
    """Fetch latest block through the ordered RPC read-failover chain."""
    network = network.lower().strip()
    try:
        result = await rpc_read(network, "eth_blockNumber")
        return {
            "network": network,
            "chain_id": 8453 if network == "base" else 1,
            "provider": result["provider"],
            "block_number": int(result["result"], 16),
            "failovers": result["failovers"],
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/api/dex/compare-quotes")
async def compare_dex_quotes(request: DexQuoteCompareRequest):
    """Compare Sushi and Uniswap exact-input quotes; this endpoint never submits a swap."""
    if request.chain_id not in {1, 8453}:
        raise HTTPException(status_code=422, detail="Only Ethereum Mainnet (1) and Base (8453) are supported.")
    address_pattern = r"0x[a-fA-F0-9]{40}"
    if not re.fullmatch(address_pattern, request.token_in) or not re.fullmatch(address_pattern, request.token_out):
        raise HTTPException(status_code=422, detail="token_in and token_out must be valid EVM addresses.")
    if request.token_in.lower() == request.token_out.lower():
        raise HTTPException(status_code=422, detail="Input and output tokens must differ.")
    if not request.amount.isdigit() or int(request.amount) <= 0:
        raise HTTPException(status_code=422, detail="amount must be a positive integer in token base units.")
    if request.swapper and not re.fullmatch(address_pattern, request.swapper):
        raise HTTPException(status_code=422, detail="swapper must be a valid EVM address.")
    chain = "base" if request.chain_id == 8453 else "ethereum"

    async def sushi_quote():
        response = await _provider_client().get(
            f"https://api.sushi.com/quote/v7/{request.chain_id}",
            params={
                "tokenIn": request.token_in,
                "tokenOut": request.token_out,
                "amount": request.amount,
                "maxSlippage": str(request.max_slippage),
            },
            headers={"accept": "application/json"},
        )
        response.raise_for_status()
        return response.json()

    async def uniswap_quote():
        if not os.getenv("UNISWAP_API_KEY"):
            return {"available": False, "reason": "UNISWAP_API_KEY is not configured on the service."}
        if not request.swapper:
            return {"available": False, "reason": "A swapper wallet address is required by Uniswap's EVM quote API."}
        payload = {
            "type": "EXACT_INPUT",
            "amount": request.amount,
            "tokenInChainId": request.chain_id,
            "tokenOutChainId": request.chain_id,
            "tokenIn": request.token_in,
            "tokenOut": request.token_out,
            "swapper": request.swapper,
            "slippageTolerance": request.max_slippage * 100,
            "routingPreference": "BEST_PRICE",
        }
        return await uniswap_post("quote", payload)

    async def capture(name, operation):
        try:
            return {"provider": name, "available": True, "quote": await operation()}
        except Exception as exc:
            return {"provider": name, "available": False, "error": str(exc)[:300]}

    sushi, uniswap = await asyncio.gather(
        capture("Sushi API v7", sushi_quote),
        capture("Uniswap Trading API", uniswap_quote),
    )
    return {
        "chain": chain,
        "chain_id": request.chain_id,
        "amount_in_base_units": request.amount,
        "quote_only": True,
        "transaction_submitted": False,
        "quotes": [sushi, uniswap],
        "note": "Quotes are estimates, not executable guarantees. Refresh and simulate both legs at the same block before M-311 profit evaluation.",
    }


# Public DEX market data — no wallet, operator token, or private API key.
# GeckoTerminal Public API is keyless; responses are cached by the provider.
GECKOTERMINAL_URL = "https://api.geckoterminal.com/api/v2"
PUBLIC_DEX_NETWORKS = {"eth", "base", "arbitrum", "optimism", "polygon_pos", "bsc"}


async def _geckoterminal_get(path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    response = await _provider_client().get(
        f"{GECKOTERMINAL_URL}/{path.lstrip('/')}",
        params=params or {},
        headers={"accept": "application/json;version=20230302"},
    )
    response.raise_for_status()
    return response.json()


async def _dexscreener_pools(network: str) -> list[dict[str, Any]]:
    """Keyless, multi-token DEX discovery across stable and non-stable Base markets."""
    chain_ids = {
        "eth": "ethereum", "base": "base", "arbitrum": "arbitrum",
        "optimism": "optimism", "polygon_pos": "polygon", "bsc": "bsc",
    }
    queries = ("WETH", "cbBTC", "AERO", "USDC")
    responses = await asyncio.gather(
        *(
            _provider_client().get(
                "https://api.dexscreener.com/latest/dex/search",
                params={"q": query},
                headers={"accept": "application/json"},
            )
            for query in queries
        ),
        return_exceptions=True,
    )
    pairs_by_address: dict[str, dict[str, Any]] = {}
    for response in responses:
        if isinstance(response, Exception) or response.status_code >= 400:
            continue
        for pair in (response.json().get("pairs") or []):
            address = pair.get("pairAddress")
            if pair.get("chainId") == chain_ids[network] and address:
                pairs_by_address[address.lower()] = pair
    selected = list(pairs_by_address.values())
    selected.sort(
        key=lambda pair: float((pair.get("liquidity") or {}).get("usd") or 0),
        reverse=True,
    )
    pools = []
    for pair in selected[:80]:
        base = pair.get("baseToken") or {}
        quote = pair.get("quoteToken") or {}
        volume = pair.get("volume") or {}
        change = pair.get("priceChange") or {}
        pools.append({
            "id": f"{network}_{pair['pairAddress']}",
            "address": pair["pairAddress"],
            "name": f"{base.get('symbol', '?')}/{quote.get('symbol', '?')}",
            "base_token": base,
            "quote_token": quote,
            "base_token_price_usd": pair.get("priceUsd"),
            "quote_token_price_usd": None,
            "reserve_in_usd": (pair.get("liquidity") or {}).get("usd"),
            "volume_usd": {"h24": volume.get("h24"), "h6": volume.get("h6"), "h1": volume.get("h1")},
            "price_change_percentage": {"h1": change.get("h1"), "h24": change.get("h24")},
            "transactions": pair.get("txns") or {},
            "pool_created_at": pair.get("pairCreatedAt"),
            "dex_id": pair.get("dexId"),
            "dex_url": pair.get("url"),
            "source": "DexScreener Public API",
        })
    if not pools:
        raise httpx.HTTPError("DexScreener returned no matching pools for the selected network.")
    return pools


@app.get("/api/dex/pools")
async def public_dex_pools(network: str = Query(default="base")):
    """DexScreener-first public discovery; prices are indicative, never execution quotes."""
    network = network.lower().strip()
    if network not in PUBLIC_DEX_NETWORKS:
        raise HTTPException(status_code=422, detail="Unsupported network.")
    try:
        pools = await _dexscreener_pools(network)
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"DexScreener public pool discovery unavailable: {exc}") from exc
    return {
        "provider": "DexScreener Public API",
        "network": network,
        "wallet_required": False,
        "api_key_required": False,
        "data_timestamp": datetime.now(timezone.utc).isoformat(),
        "cache_note": "Multi-token public market discovery; cached/indicative pool data, not executable quotes.",
        "provider_fallback": False,
        "search_universe": ["WETH", "cbBTC", "AERO", "USDC"],
        "pools": pools,
    }


@app.get("/api/dex/history")
async def public_dex_history(
    network: str = Query(default="base"),
    pool_address: str = Query(..., min_length=42, max_length=42),
    timeframe: str = Query(default="hour"),
    aggregate: int = Query(default=1),
    limit: int = Query(default=48, ge=1, le=200),
):
    """Public OHLCV history for a DEX pool, no wallet or private credentials required."""
    network = network.lower().strip()
    timeframe = timeframe.lower().strip()
    if network not in PUBLIC_DEX_NETWORKS:
        raise HTTPException(status_code=422, detail="Unsupported network.")
    if timeframe not in {"minute", "hour", "day"}:
        raise HTTPException(status_code=422, detail="Timeframe must be minute, hour, or day.")
    allowed_aggregates = {"minute": {1, 5, 15}, "hour": {1, 4, 12}, "day": {1}}
    if aggregate not in allowed_aggregates[timeframe]:
        raise HTTPException(status_code=422, detail="Unsupported candle aggregation.")
    if not re.fullmatch(r"0x[a-fA-F0-9]{40}", pool_address):
        raise HTTPException(status_code=422, detail="Invalid pool address.")
    try:
        payload = await _geckoterminal_get(
            f"networks/{network}/pools/{pool_address}/ohlcv/{timeframe}",
            {"aggregate": aggregate, "limit": limit, "currency": "usd"},
        )
    except httpx.HTTPStatusError as exc:
        raise HTTPException(status_code=502, detail=f"Public DEX history provider returned {exc.response.status_code}.") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"Public DEX history unavailable: {exc}") from exc
    candles = payload.get("data", {}).get("attributes", {}).get("ohlcv_list", [])
    return {
        "provider": "GeckoTerminal Public API",
        "network": network,
        "pool_address": pool_address,
        "timeframe": timeframe,
        "aggregate": aggregate,
        "wallet_required": False,
        "api_key_required": False,
        "candles": [
            {"timestamp": row[0], "open": row[1], "high": row[2], "low": row[3], "close": row[4], "volume_usd": row[5]}
            for row in candles if isinstance(row, list) and len(row) >= 6
        ],
    }


NEWS_FEEDS = (
    ("CoinDesk", "https://www.coindesk.com/arc/outboundfeeds/rss/"),
    ("Cointelegraph", "https://cointelegraph.com/rss"),
    ("The Block", "https://www.theblock.co/rss.xml"),
    ("Decrypt", "https://decrypt.co/feed"),
)
BREAKING_TERMS = (
    "hack", "exploit", "breach", "attack", "emergency", "halt", "suspends",
    "sec approves", "etf approved", "lawsuit", "liquidation", "depeg",
    "bankruptcy", "outage", "critical vulnerability", "stolen", "resigns",
)


async def _fetch_crypto_news() -> list[dict[str, Any]]:
    headlines: list[dict[str, Any]] = []
    async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
        results = await asyncio.gather(
            *[client.get(url, headers={"User-Agent": "AILENE-IV-News/1.0"}) for _, url in NEWS_FEEDS],
            return_exceptions=True,
        )
    now = datetime.now(timezone.utc)
    for (source, feed_url), response in zip(NEWS_FEEDS, results):
        if isinstance(response, Exception) or response.status_code >= 400:
            continue
        try:
            root = ET.fromstring(response.content)
        except ET.ParseError:
            continue
        for item in root.iter():
            if item.tag.rsplit("}", 1)[-1] not in {"item", "entry"}:
                continue
            fields = {}
            for child in item:
                key = child.tag.rsplit("}", 1)[-1]
                fields[key] = (child.text or "").strip()
            title = fields.get("title", "")
            link = fields.get("link", "")
            if not link:
                link_node = next((x for x in item if x.tag.rsplit("}", 1)[-1] == "link"), None)
                link = (link_node.attrib.get("href", "") if link_node is not None else "")
            published = fields.get("pubDate") or fields.get("published") or fields.get("updated") or ""
            try:
                published_at = parsedate_to_datetime(published) if published else now
                if published_at.tzinfo is None:
                    published_at = published_at.replace(tzinfo=timezone.utc)
                published_at = published_at.astimezone(timezone.utc)
            except (TypeError, ValueError, OverflowError):
                published_at = now
            if not title or not link:
                continue
            age_minutes = max((now - published_at).total_seconds() / 60, 0)
            breaking = age_minutes <= 90 and any(term in title.lower() for term in BREAKING_TERMS)
            headlines.append({
                "id": f"{source}:{link}",
                "source": source,
                "title": title[:300],
                "url": link,
                "published_at": published_at.isoformat(),
                "age_minutes": round(age_minutes, 1),
                "breaking": breaking,
            })
    headlines.sort(key=lambda item: item["published_at"], reverse=True)
    return headlines[:60]


@app.get("/api/news/stream")
async def news_stream(request: Request):
    """Stream crypto headlines; recent high-impact headlines are marked BREAKING."""
    async def events():
        seen: set[str] = set()
        first = True
        while not await request.is_disconnected():
            headlines = await _fetch_crypto_news()
            fresh = [item for item in headlines if first or item["id"] not in seen]
            seen.update(item["id"] for item in headlines)
            yield "data: " + json.dumps({
                "type": "news", "timestamp": datetime.now(timezone.utc).isoformat(),
                "items": fresh, "sources": [name for name, _ in NEWS_FEEDS],
            }) + chr(10) + chr(10)
            first = False
            await asyncio.sleep(30)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )


@app.post("/api/live/swap")
async def live_swap_build(
    request: LiveSwapBuildRequest,
    authorization: str | None = Header(default=None),
):
    quote_chain = int(request.quote.get("chainId") or request.quote.get("input", {}).get("token", {}).get("chainId") or 8453)
    _require_m311_live_route_gate(quote_chain)
    if quote_chain not in (1, 8453):
        raise HTTPException(status_code=422, detail="Only Ethereum Mainnet and Base quotes are accepted.")
    _operator(authorization, quote_chain)
    payload: dict[str, Any] = {"quote": request.quote}
    if request.permit_data is not None:
        payload["permitData"] = request.permit_data
    if request.signature is not None:
        payload["signature"] = request.signature
    try:
        return await _uniswap_post_pooled("swap", payload, chain_id=quote_chain)
    except httpx.HTTPStatusError as exc:
        raise HTTPException(status_code=502, detail=f"Uniswap swap construction failed: {exc.response.text[:500]}") from exc
    except (httpx.HTTPError, LiveExecutionUnavailable) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/api/live/paymaster")
async def live_paymaster_proxy(
    payload: Any = Body(...),
    expiry: int = Query(...),
    signature: str = Query(...),
    chain_id: int = Query(default=8453),
):
    if not verify_paymaster_proxy_token(expiry, signature, chain_id):
        raise HTTPException(status_code=401, detail="Expired or invalid paymaster proxy token.")
    try:
        status, result = await pimlico_proxy(payload, chain_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except (httpx.HTTPError, LiveExecutionUnavailable) as exc:
        raise HTTPException(status_code=502, detail=f"Pimlico proxy failed: {exc}") from exc
    from fastapi.responses import JSONResponse
    return JSONResponse(content=result, status_code=status)


@app.post("/api/m311/rank")
def m311_rank(request: M311RankRequest):
    """Rank all 1,000 M-311 lanes using exact pruning and eigenspace participation."""
    if len(request.lanes) != LANE_COUNT:
        raise HTTPException(status_code=422, detail=f"Exactly {LANE_COUNT} M-311 lanes are required.")
    try:
        lanes = [
            M311Lane(item.lane_id, item.assignments, tuple(item.eigenvector))
            for item in request.lanes
        ]
        ranked = rank_m311_decisions(request.clauses, lanes, request.eigenspace_basis)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"lane_count": len(ranked), "ranked": ranked}


@app.post("/api/m311/profitable-routes")
def m311_profitable_routes(request: ProfitableRouteScanRequest):
    """Run 1,000 independent quote-pair lanes through net-profit pruning and M-311 ranking."""
    if len(request.lanes) != ROUTE_LANE_COUNT:
        raise HTTPException(status_code=422, detail=f"Exactly {ROUTE_LANE_COUNT} route lanes are required.")
    try:
        lanes = [
            RouteLane(item.lane_id, item.request, tuple(item.eigenvector))
            for item in request.lanes
        ]
        ranked = scan_profitable_routes(lanes, request.eigenspace_basis)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    eligible = [item for item in ranked if item.eligible]
    return {
        "lane_count": len(ranked),
        "eligible_count": len(eligible),
        "pruned_count": len(ranked) - len(eligible),
        "minimum_net_profit_usd": "25.00",
        "ranked_profitable_routes": eligible,
        "pruned_routes": [item for item in ranked if item.pruned],
    }


@app.post("/api/opportunities/analyze")
def analyze(request: OpportunityRequest):
    try:
        opportunity = analyze_opportunity(request)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    decision = evaluate(
        opportunity,
        limits,
        estimated_slippage_bps=request.estimated_slippage_bps,
    )
    return {"opportunity": opportunity, "risk": decision}


@app.post("/api/paper/execute")
def paper_execute(request: OpportunityRequest, profile: TraderProfile = TraderProfile.NORMAL):
    try:
        opportunity = analyze_opportunity(request)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    decision = evaluate(
        opportunity,
        limits,
        estimated_slippage_bps=request.estimated_slippage_bps,
        profile=profile,
    )
    if not decision.approved:
        raise HTTPException(status_code=409, detail={"approved": False, "reasons": decision.reasons})
    return broker.execute(opportunity, decision, profile)


@app.get("/api/paper/history")
def paper_history():
    return broker.history()
