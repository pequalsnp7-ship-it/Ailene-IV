import os
import hmac
import hashlib
import time
import shutil
import tempfile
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
from fastapi.responses import FileResponse, RedirectResponse, StreamingResponse, HTMLResponse, JSONResponse
from pydantic import BaseModel, Field

from .engine import rank_m311_decisions
from .m311_population import LANE_COUNT, M311Lane
from .profitable_routes import ROUTE_LANE_COUNT, RouteLane, scan_profitable_routes
from .models import OpportunityRequest
from .m311_trade_space import (
    TradeSpaceCandidate,
    encode_trade_space,
    verify_trade_space_encoding,
)
from .rpc_providers import probe_rpc_providers, rpc_read
from .live import (
    USDC_MAINNET,
    WETH_MAINNET,
    USDC_BASE,
    WETH_BASE,
    AUTHORIZED_WALLET,
    LiveExecutionUnavailable,
    authorize_operator,
    live_is_configured,
    make_paymaster_proxy_token,
    pimlico_proxy,
    UNISWAP_URL,
    chain_config,
    config_value,
    config_source_status,
    validate_address,
    validate_amount_usdc,
    verify_paymaster_proxy_token,
    require_live_configuration,
    metamask_signer_status,
)

app = FastAPI(title="AILENE IV API", version="0.2.0", description="Live-market arbitrage and wallet execution API")

_SESSION_COOKIE = "ailene_session"
_SESSION_TTL = 12 * 60 * 60
_LOGIN_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>AILENE IV Sign In</title><style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:#11110f;color:#f3efe3;font:16px Arial,sans-serif}.card{width:min(390px,calc(100% - 40px));padding:28px;border:1px solid #494538;border-radius:14px;background:#191916}h1{font:500 30px Georgia,serif;margin:0 0 8px}p{color:#aaa38f;line-height:1.5}input,button{box-sizing:border-box;width:100%;padding:14px;margin-top:12px;border-radius:7px}input{background:#090d12;color:white;border:1px solid #555}button{border:0;background:#d6b66c;color:#17130a;font-weight:700;cursor:pointer}#msg{min-height:24px;color:#e9bd72}</style></head><body><main class="card"><h1>AILENE IV</h1><p>Private operator sign-in. Your session stays on this device for 12 hours.</p><form id="f"><input id="pw" type="password" autocomplete="current-password" placeholder="Access password — no operator number required" required><button>Sign in</button></form><p id="msg" role="status"></p></main><script>document.getElementById('f').addEventListener('submit',async e=>{e.preventDefault();const b=e.target.querySelector('button'),m=document.getElementById('msg');b.disabled=true;m.textContent='Signing in…';try{const r=await fetch('/api/auth/login',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({password:document.getElementById('pw').value})});const j=await r.json();if(!r.ok)throw new Error(j.detail||'Sign-in failed');location.replace('/live')}catch(x){m.textContent=x.message;b.disabled=false}})</script></body></html>"""

def _session_secret() -> bytes:
    # Prefer a dedicated session secret. For deployments predating that setting,
    # derive a domain-separated session key from the already-required operator token.
    secret = config_value("AILENE_SESSION_SECRET")
    if len(secret) >= 32:
        return secret.encode()
    operator_token = config_value("LIVE_OPERATOR_TOKEN")
    if len(operator_token) >= 32 and operator_token != "replace-with-a-long-random-secret":
        return hmac.new(operator_token.encode(), b"AILENE-IV/session-cookie/v1", hashlib.sha256).digest()
    return b""

def _session_signature(expiry: int) -> str:
    secret = _session_secret()
    if not secret:
        return ""
    return hmac.new(secret, str(expiry).encode(), hashlib.sha256).hexdigest()

def _valid_session(request: Request) -> bool:
    raw = request.cookies.get(_SESSION_COOKIE, "")
    try:
        expiry_text, supplied = raw.split(".", 1)
        expiry = int(expiry_text)
    except (ValueError, TypeError):
        return False
    if expiry <= int(time.time()) or expiry > int(time.time()) + _SESSION_TTL:
        return False
    expected = _session_signature(expiry)
    return bool(expected) and hmac.compare_digest(supplied, expected)

@app.middleware("http")
async def require_operator_session(request: Request, call_next):
    """Enforce the smoke-screen session and inject Render's operator secret server-side."""
    path = request.url.path
    protected = path.startswith("/api/live/") and path != "/api/live/status"
    protected = protected or path == "/api/market/stream"
    if not protected:
        return await call_next(request)

    if not _valid_session(request):
        return JSONResponse(
            {"detail": "AILENE session required or expired. Sign in with the access password."},
            status_code=401,
        )

    # The browser never supplies or receives LIVE_OPERATOR_TOKEN. Resolve it from
    # Render's environment/Secret File on the server for every protected request.
    token = config_value("LIVE_OPERATOR_TOKEN")
    if len(token) < 32 or token == "replace-with-a-long-random-secret":
        return JSONResponse(
            {"detail": "Server-side operator authorization is not configured in Render."},
            status_code=503,
        )

    headers = list(request.scope.get("headers", []))
    headers = [(k, v) for k, v in headers if k.lower() != b"authorization"]
    headers.append((b"authorization", ("Bearer " + token).encode()))
    request.scope["headers"] = headers
    return await call_next(request)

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
        headers={"x-api-key": config_value("UNISWAP_API_KEY"), "accept": "application/json",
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
    token_in_decimals: int = Field(default=18, ge=0, le=36)


class LiveSwapRequest(BaseModel):
    wallet_address: str
    chain_id: int = Field(default=8453, ge=1)
    amount_usdc: str = "5"
    token_out: str = WETH_BASE



class LiveArbitrageSecondLegRequest(BaseModel):
    wallet_address: str
    chain_id: int = Field(default=8453, ge=1)
    token_in: str = WETH_BASE
    amount_in: str
    initial_amount_usdc: str
    first_leg_gas_fee_wei: str
    first_leg_approval_gas_fee_wei: str = "0"
    max_slippage: float = Field(default=0.005, gt=0, le=0.01)


class LiveSwapBuildRequest(BaseModel):
    quote: dict[str, Any]
    permit_data: dict[str, Any] | None = None
    signature: str | None = None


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
        if wallet.lower() != AUTHORIZED_WALLET.lower():
            raise ValueError("This AILENE deployment is locked to its designated MetaMask owner account.")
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
    return {"status": "ok", "mode": "live-only", "live_trading_enabled": live_is_configured(8453), "live_chain": "Base"}


@app.get("/", include_in_schema=False)
@app.get("/dashboard", include_in_schema=False)
def live_dashboard_redirect():
    """Make the service URL and /dashboard open the actual live console."""
    return RedirectResponse(url="/live", status_code=307)


@app.get("/login", response_class=HTMLResponse)
def operator_login():
    return HTMLResponse(_LOGIN_PAGE, headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0", "Pragma": "no-cache", "Expires": "0"})

@app.post("/api/auth/login")
def operator_login_submit(payload: dict[str, Any] = Body(...)):
    expected = config_value("AILENE_ACCESS_PASSWORD")
    if not expected or not _session_secret():
        raise HTTPException(status_code=503, detail="Operator sign-in is not configured on the server.")
    supplied = str(payload.get("password", ""))
    if not hmac.compare_digest(supplied, expected):
        raise HTTPException(status_code=401, detail="Incorrect access password.")
    expiry = int(time.time()) + _SESSION_TTL
    response = JSONResponse({"ok": True, "expires_in": _SESSION_TTL})
    response.set_cookie(_SESSION_COOKIE, f"{expiry}.{_session_signature(expiry)}",
                        max_age=_SESSION_TTL, httponly=True, secure=True,
                        samesite="strict", path="/")
    return response

@app.post("/api/auth/logout")
def operator_logout():
    response = JSONResponse({"ok": True})
    response.delete_cookie(_SESSION_COOKIE, path="/", secure=True, httponly=True, samesite="strict")
    return response

@app.get("/live")
def live_console(request: Request):
    if not _valid_session(request):
        return RedirectResponse(url="/login", status_code=303)
    return FileResponse(str(resource_files("ailene").joinpath("static", "live-test.html")),
                        media_type="text/html",
                        headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0", "Pragma": "no-cache", "Expires": "0"})


@app.get("/api/live/status")
async def live_status(chain_id: int = Query(default=8453)) -> dict[str, Any]:
    """Expose chain-specific readiness and missing variable NAMES only."""
    missing: list[str] = []
    try:
        config = chain_config(chain_id)
    except LiveExecutionUnavailable as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if os.getenv("LIVE_TRADING_ENABLED", "").lower() != "true":
        missing.append("LIVE_TRADING_ENABLED=true")
    token = config_value("LIVE_OPERATOR_TOKEN")
    if len(token) < 32 or token == "replace-with-a-long-random-secret":
        missing.append("LIVE_OPERATOR_TOKEN (32+ characters)")
    if not config_value("UNISWAP_API_KEY"):
        missing.append("UNISWAP_API_KEY (Uniswap Developer Platform)")
    from .live import pimlico_rpc_url, pimlico_policy_id
    pimlico_rpc_ready = True
    try:
        pimlico_rpc_url(chain_id)
    except LiveExecutionUnavailable:
        pimlico_rpc_ready = False
        missing.append(config["rpc_env"] + " or PIMLICO_API_KEY")
    if not pimlico_policy_id(chain_id):
        missing.append(config["policy_env"])
    try:
        sponsorship_probe = await _probe_pimlico_sponsorship(chain_id) if not missing else {"state": "not_configured", "accepted": False, "broadcast": False}
    except Exception:
        sponsorship_probe = {"state": "probe_error", "accepted": False, "broadcast": False, "reason": "Non-broadcast sponsorship check failed; no transaction was sent."}
    config_sources = {
        name: config_source_status(name)
        for name in (
            "UNISWAP_API_KEY",
            "PIMLICO_BASE_RPC_URL",
            "PIMLICO_API_KEY",
            "PIMLICO_BASE_SPONSORSHIP_POLICY_ID",
            "METAMASK_PRIVATE_KEY",
            "LIVE_OPERATOR_TOKEN",
        )
    }
    return {
        "configured": not missing,
        "missing_configuration": missing,
        "state": "ready" if not missing else "configuration_required",
        "chain": config["name"],
        "chain_id": chain_id,
        "operator_token_required": True,
        "server_signer": metamask_signer_status(),
        "config_source_diagnostics": config_sources,
        "execution_bridge": {
            "node_available": bool(shutil.which("node")),
            "npm_available": bool(shutil.which("npm")),
            "executor_script_packaged": (Path(__file__).resolve().parent / "bridge" / "execute.mjs").is_file(),
        },
        "sponsorship_policy_id_configured": bool(pimlico_policy_id(chain_id)),
        "sponsorship_probe": sponsorship_probe,
        "provider_readiness": {
            "uniswap_api_key": bool(config_value("UNISWAP_API_KEY")),
            "pimlico_rpc": bool(pimlico_rpc_ready),
            "pimlico_sponsorship_policy": bool(pimlico_policy_id(chain_id)),
            "operator_authorization": len(token) >= 32 and token != "replace-with-a-long-random-secret",
            "live_trading_enabled": os.getenv("LIVE_TRADING_ENABLED", "").lower() == "true",
        },
    }


@app.post("/api/live/check-approval")
async def live_check_approval(
    request: LiveSwapRequest,
    authorization: str | None = Header(default=None),
):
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
    """Compare read-only Sushi, Uniswap and optional Aerodrome exact-input quotes."""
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
            "protocols": ["V3", "V4"],
        }
        # Read-only quote comparison requires the Uniswap key, not live execution,
        # operator authorization, or Pimlico sponsorship configuration.
        response = await _provider_client().post(
            f"{UNISWAP_URL}/quote",
            headers={
                "x-api-key": os.environ["UNISWAP_API_KEY"],
                "accept": "application/json",
                "content-type": "application/json",
            },
            json=payload,
        )
        response.raise_for_status()
        return response.json()

    async def pancakeswap_quote():
        response = await _provider_client().get(
            "https://router.pancakeswap.finance/v0/quote",
            params={
                "tokenInAddress": request.token_in,
                "tokenInChainId": request.chain_id,
                "tokenOutAddress": request.token_out,
                "tokenOutChainId": request.chain_id,
                "amount": request.amount,
                "type": "exactIn",
                "maxHops": 3,
                "maxSplits": 4,
            },
            headers={"accept": "application/json"},
        )
        response.raise_for_status()
        return response.json()

    async def aerodrome_quote():
        endpoint = os.getenv("AERODROME_QUOTE_API_URL", "").strip()
        if not endpoint:
            return {"available": False, "reason": "AERODROME_QUOTE_API_URL is not configured; Aerodrome pools remain visible in public discovery."}
        parsed = httpx.URL(endpoint)
        if parsed.scheme != "https" or not parsed.host or parsed.path.rstrip("/").split("/")[-1] != "quote":
            return {"available": False, "reason": "AERODROME_QUOTE_API_URL must be an HTTPS Aerodrome /v1/quote endpoint."}
        human_amount = Decimal(request.amount) / (Decimal(10) ** request.token_in_decimals)
        response = await _provider_client().get(
            endpoint,
            params={
                "quotetarget": "base",
                "from_token": request.token_in,
                "to_token": request.token_out,
                "amount": format(human_amount, "f"),
                "slippage": str(request.max_slippage),
            },
            headers={"accept": "application/json"},
        )
        response.raise_for_status()
        return response.json()

    async def capture(name, operation):
        try:
            result = await operation()
            if isinstance(result, dict) and result.get("available") is False:
                return {"provider": name, **result}
            return {"provider": name, "available": True, "quote": result}
        except Exception as exc:
            return {"provider": name, "available": False, "error": str(exc)[:300]}

    sushi, uniswap, aerodrome, pancakeswap = await asyncio.gather(
        capture("Sushi API v7", sushi_quote),
        capture("Uniswap V3/V4 Trading API", uniswap_quote),
        capture("Aerodrome Swap API", aerodrome_quote),
        capture("PancakeSwap Smart Router", pancakeswap_quote),
    )
    return {
        "chain": chain,
        "chain_id": request.chain_id,
        "amount_in_base_units": request.amount,
        "quote_only": True,
        "transaction_submitted": False,
        "quote_timestamp": datetime.now(timezone.utc).isoformat(),
        "quotes": [sushi, uniswap, aerodrome, pancakeswap],
        "note": "Quotes are read-only estimates, not executable guarantees. Uniswap V3/V4 requires UNISWAP_API_KEY and a swapper address; Sushi and PancakeSwap quotes are public read-only requests; Aerodrome requires an operator-configured HTTPS AERODROME_QUOTE_API_URL. Public pool discovery is separate from executable quotes.",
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
    queries = ("WETH", "cbBTC", "AERO", "USDC", "FAI", "OVPP")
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
        "search_universe": ["WETH", "cbBTC", "AERO", "USDC", "FAI", "OVPP"],
        "pools": pools,
    }


@app.get("/api/dex/token-decimals")
async def public_token_decimals(token_address: str = Query(..., min_length=42, max_length=42)):
    """Read ERC-20 decimals from Base RPC for a token discovered in public pool data."""
    if not re.fullmatch(r"0x[a-fA-F0-9]{40}", token_address):
        raise HTTPException(status_code=422, detail="token_address must be a valid EVM address.")
    try:
        result = await rpc_read(
            "base",
            "eth_call",
            [{"to": token_address, "data": "0x313ce567"}, "latest"],
        )
        raw = result.get("result")
        if not isinstance(raw, str) or not raw.startswith("0x") or len(raw) < 3:
            raise ValueError("ERC-20 decimals() returned no ABI value.")
        decimals = int(raw, 16)
        if not 0 <= decimals <= 36:
            raise ValueError(f"ERC-20 decimals value {decimals} is outside the supported range.")
    except (RuntimeError, ValueError, TypeError) as exc:
        raise HTTPException(status_code=502, detail=f"Could not read token decimals from Base RPC: {exc}") from exc
    return {
        "token_address": token_address,
        "decimals": decimals,
        "provider": result.get("provider"),
        "observed_at": datetime.now(timezone.utc).isoformat(),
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



@app.post("/api/live/arbitrage/second-leg")
async def live_arbitrage_second_leg(
    request: LiveArbitrageSecondLegRequest,
    authorization: str | None = Header(default=None),
):
    """Build and price the Sushi return leg for an atomic Base USDC→WETH→USDC batch.

    The first leg is a fresh Uniswap CLASSIC swap. This endpoint quotes Sushi's
    WETH→USDC return leg, simulates it, estimates both legs plus the WETH approval,
    and returns executable calls only when conservative net profit is positive after actual costs.
    """
    _operator(authorization, request.chain_id)
    if request.chain_id != 8453:
        raise HTTPException(status_code=422, detail="Atomic cross-DEX execution is Base-only.")
    try:
        wallet = validate_address(request.wallet_address, "wallet_address")
        if wallet.lower() != AUTHORIZED_WALLET.lower():
            raise ValueError("This AILENE deployment is locked to its designated MetaMask owner account.")
        token_in = validate_address(request.token_in, "token_in")
        if token_in.lower() != WETH_BASE.lower():
            raise ValueError("The first production route is restricted to canonical Base WETH.")
        amount_in = int(request.amount_in, 10)
        initial_usdc = int(request.initial_amount_usdc, 10)
        first_gas_wei = int(request.first_leg_gas_fee_wei, 10)
        first_approval_gas_wei = int(request.first_leg_approval_gas_fee_wei, 10)
        if min(amount_in, initial_usdc, first_gas_wei) <= 0 or first_approval_gas_wei < 0:
            raise ValueError("Amounts and first-leg gas estimates must be positive integer base units.")
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    params = {
        "tokenIn": WETH_BASE,
        "tokenOut": USDC_BASE,
        "amount": str(amount_in),
        "maxSlippage": str(request.max_slippage),
        "sender": wallet,
        "simulate": "true",
    }
    try:
        response = await _provider_client().get(
            "https://api.sushi.com/swap/v7/8453",
            params=params,
            headers={"accept": "application/json"},
        )
        response.raise_for_status()
        sushi = response.json()
    except httpx.HTTPStatusError as exc:
        raise HTTPException(status_code=502, detail=f"Sushi return-leg API failed: {exc.response.text[:400]}") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"Sushi return-leg API unavailable: {exc}") from exc

    tx = sushi.get("tx") or {}
    if sushi.get("status") != "Success":
        raise HTTPException(status_code=422, detail=f"Sushi has no complete return route (status={sushi.get('status')}).")
    try:
        tx_from = validate_address(tx.get("from", ""), "Sushi transaction from")
        tx_to = validate_address(tx.get("to", ""), "Sushi transaction to")
        tx_data = tx.get("data", "")
        if tx_from.lower() != wallet.lower():
            raise ValueError("Sushi return transaction sender does not match the connected wallet.")
        if not re.fullmatch(r"0x[0-9a-fA-F]+", tx_data) or len(tx_data) < 10:
            raise ValueError("Sushi did not return valid executable calldata.")
        sushi_gas = int(str(tx.get("gas")), 0)
        sushi_gas_price = int(str(tx.get("gasPrice")), 0)
        assumed_out = int(str(sushi.get("assumedAmountOut")), 10)
        if min(sushi_gas, sushi_gas_price, assumed_out) <= 0:
            raise ValueError("Sushi simulation did not return positive output and gas estimates.")
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=502, detail=f"Incomplete Sushi simulation response: {exc}") from exc

    # Approve exactly the WETH amount consumed by the return leg. It executes
    # after the first swap and before Sushi, in the same atomic wallet batch.
    approve_data = "0x095ea7b3" + tx_to[2:].lower().rjust(64, "0") + format(amount_in, "064x")
    approve_call = {"to": WETH_BASE, "data": approve_data, "value": "0x0"}
    rpc_url = os.getenv("BASE_GAS_ESTIMATE_RPC_URL", "https://mainnet.base.org")
    try:
        gas_response = await _provider_client().post(
            rpc_url,
            json={"jsonrpc": "2.0", "id": 1, "method": "eth_estimateGas",
                  "params": [{"from": wallet, "to": WETH_BASE, "data": approve_data}]},
            headers={"content-type": "application/json"},
        )
        gas_response.raise_for_status()
        gas_payload = gas_response.json()
        if gas_payload.get("error") or not gas_payload.get("result"):
            raise ValueError(str(gas_payload.get("error") or "eth_estimateGas returned no result"))
        approval_gas = int(gas_payload["result"], 16)
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(status_code=502, detail=f"Could not obtain live Base approval gas estimate: {exc}") from exc

    try:
        reference = await _coingecko_reference_prices(WETH_BASE, 8453, USDC_BASE)
        eth_usd = Decimal(str(reference["token_out"]["price_usd"]))
        usdc_usd = Decimal(str(reference["usdc"]["price_usd"]))
        gas_price_response = await _provider_client().post(
            rpc_url,
            json={"jsonrpc": "2.0", "id": 2, "method": "eth_gasPrice", "params": []},
            headers={"content-type": "application/json"},
        )
        gas_price_response.raise_for_status()
        gas_price_payload = gas_price_response.json()
        if gas_price_payload.get("error") or not gas_price_payload.get("result"):
            raise ValueError(str(gas_price_payload.get("error") or "eth_gasPrice returned no result"))
        live_gas_price = int(gas_price_payload["result"], 16)
        if min(eth_usd, usdc_usd, Decimal(live_gas_price)) <= 0:
            raise ValueError("Live gas price and token USD references must be positive.")
    except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=502, detail=f"Live gas/USD reference unavailable: {exc}") from exc

    sushi_gas_wei = sushi_gas * max(sushi_gas_price, live_gas_price)
    approval_gas_wei = approval_gas * live_gas_price
    total_gas_wei = first_gas_wei + first_approval_gas_wei + sushi_gas_wei + approval_gas_wei
    markup_bps = int(os.getenv("PIMLICO_SPONSORSHIP_MARKUP_BPS", "1000"))
    if markup_bps < 0 or markup_bps > 5000:
        raise HTTPException(status_code=503, detail="PIMLICO_SPONSORSHIP_MARKUP_BPS must be between 0 and 5000.")
    base_gas_usd = Decimal(total_gas_wei) / Decimal(10**18) * eth_usd
    sponsorship_usd = base_gas_usd * Decimal(markup_bps) / Decimal(10_000)
    total_sponsored_cost_usd = base_gas_usd + sponsorship_usd

    # Apply the Sushi max-slippage bound to the simulated output; this is the
    # conservative amount used for the positive-net eligibility check.
    min_return_usdc = int(Decimal(assumed_out) * (Decimal(1) - Decimal(str(request.max_slippage))))
    gross_return_usd = Decimal(min_return_usdc) / Decimal(10**6) * usdc_usd
    initial_notional_usd = Decimal(initial_usdc) / Decimal(10**6) * usdc_usd
    net_profit_usd = gross_return_usd - initial_notional_usd - total_sponsored_cost_usd
    eligible = net_profit_usd > Decimal("0")

    result = {
        "chain": "Base",
        "chain_id": 8453,
        "buy_venue": "Uniswap",
        "sell_venue": "Sushi",
        "token_path": ["USDC", "WETH", "USDC"],
        "amount_in_usdc_base_units": str(initial_usdc),
        "weth_amount_in_base_units": str(amount_in),
        "sushi_assumed_output_usdc_base_units": str(assumed_out),
        "conservative_min_output_usdc_base_units": str(min_return_usdc),
        "gross_return_usd": str(gross_return_usd),
        "initial_notional_usd": str(initial_notional_usd),
        "base_network_gas_cost_usd": str(base_gas_usd),
        "pimlico_sponsorship_markup_bps": markup_bps,
        "pimlico_sponsorship_markup_usd": str(sponsorship_usd),
        "estimated_total_sponsored_cost_usd": str(total_sponsored_cost_usd),
        "estimated_net_profit_usd": str(net_profit_usd),
        "minimum_net_profit_usd": "0.00",
        "eligible": eligible,
        "gas_estimate_source": "Uniswap swap gasFee + Sushi simulated tx.gas × max(Sushi tx.gasPrice, live Base eth_gasPrice) + live eth_estimateGas WETH approval; live CoinGecko WETH/USD; configured Pimlico markup",
        "gas_estimate_observed_at": datetime.now(timezone.utc).isoformat(),
        "sushi_status": sushi.get("status"),
    }
    if eligible:
        result["approval_call"] = approve_call
        result["swap_call"] = {"to": tx_to, "data": tx_data, "value": str(tx.get("value") or "0")}
        result["execution"] = "One atomic wallet_sendCalls batch: USDC approval(s), Uniswap USDC→WETH, WETH approval, Sushi WETH→USDC."
    else:
        result["execution"] = "PRUNED: no executable second-leg calldata returned because conservative net profit is at or below zero after actual costs."
    return result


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




_live_execution_lock = asyncio.Lock()
_bridge_install_lock = asyncio.Lock()
_bridge_installed = False


async def _ensure_pimlico_bridge() -> tuple[str, Path]:
    global _bridge_installed
    packaged_dir = Path(__file__).resolve().parent / "bridge"
    bridge_dir = Path(tempfile.gettempdir()) / "ailene-iv-bridge"
    bridge_dir.mkdir(parents=True, exist_ok=True)
    for name in ("package.json", "execute.mjs"):
        source = packaged_dir / name
        target = bridge_dir / name
        if not source.is_file():
            raise HTTPException(status_code=503, detail=f"Packaged EIP-7702 bridge asset is missing: {name}")
        shutil.copy2(source, target)
    node = shutil.which("node")
    npm = shutil.which("npm")
    if not node or not npm:
        raise HTTPException(
            status_code=503,
            detail="Node.js bridge runtime is unavailable; install the pinned nodejs-wheel runtime.",
        )
    async with _bridge_install_lock:
        if not _bridge_installed and not (bridge_dir / "node_modules" / "permissionless" / "package.json").exists():
            install = await asyncio.create_subprocess_exec(
                npm, "install", "--prefix", str(bridge_dir), "--omit=dev",
                "--no-audit", "--no-fund",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=str(bridge_dir),
            )
            out, err = await asyncio.wait_for(install.communicate(), timeout=180)
            if install.returncode != 0:
                raise HTTPException(
                    status_code=503,
                    detail="Could not install the pinned EIP-7702 bridge dependencies: "
                    + (err.decode(errors="replace")[-1200:] or out.decode(errors="replace")[-1200:]),
                )
        _bridge_installed = True
    return node, bridge_dir / "execute.mjs"


_sponsorship_probe_lock = asyncio.Lock()
_sponsorship_probe_cache: dict[int, tuple[float, dict[str, Any]]] = {}


async def _probe_pimlico_sponsorship(chain_id: int = 8453) -> dict[str, Any]:
    """Ask Pimlico for real paymaster data for a harmless, non-broadcast UserOperation."""
    cached = _sponsorship_probe_cache.get(chain_id)
    now = time.monotonic()
    if cached and cached[0] > now:
        return cached[1]
    async with _sponsorship_probe_lock:
        cached = _sponsorship_probe_cache.get(chain_id)
        now = time.monotonic()
        if cached and cached[0] > now:
            return cached[1]
        if chain_id != 8453 or not live_is_configured(chain_id):
            return {"state": "not_configured", "accepted": False, "broadcast": False}
        signer = metamask_signer_status()
        if not signer.get("configured") or not signer.get("matches_authorized_wallet"):
            return {"state": "signer_not_ready", "accepted": False, "broadcast": False}
        node, script = await _ensure_pimlico_bridge()
        process = await asyncio.create_subprocess_exec(
            node, str(script),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=str(script.parent),
            env=os.environ.copy(),
        )
        payload = json.dumps({
            "mode": "sponsorship_check",
            "expectedWallet": AUTHORIZED_WALLET,
        }).encode()
        try:
            stdout, stderr = await asyncio.wait_for(process.communicate(payload), timeout=90)
        except asyncio.TimeoutError:
            process.kill()
            await process.wait()
            result = {"state": "timeout", "accepted": False, "broadcast": False,
                      "reason": "Pimlico sponsorship probe timed out; no UserOperation was broadcast."}
        else:
            try:
                data = json.loads(stdout.decode()) if stdout else {}
            except (UnicodeDecodeError, json.JSONDecodeError):
                data = {}
            if process.returncode == 0 and isinstance(data, dict) and data.get("state") in {"sponsored", "rejected"}:
                result = data
            else:
                result = {
                    "state": "probe_error",
                    "accepted": False,
                    "broadcast": False,
                    "reason": "The non-broadcast Pimlico sponsorship preparation did not complete. No transaction was sent.",
                }
        _sponsorship_probe_cache[chain_id] = (time.monotonic() + 60, result)
        return result


async def _submit_pimlico_batch(calls: list[dict[str, str]], wallet: str) -> dict[str, Any]:
    node, script = await _ensure_pimlico_bridge()
    process = await asyncio.create_subprocess_exec(
        node, str(script),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=str(script.parent),
        env=os.environ.copy(),
    )
    payload = json.dumps({"calls": calls, "expectedWallet": wallet}).encode()
    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(payload), timeout=240)
    except asyncio.TimeoutError:
        process.kill()
        await process.wait()
        raise HTTPException(
            status_code=504,
            detail="Pimlico bridge timed out. Check the account's UserOperation status before any retry.",
        ) from None
    if process.returncode != 0:
        detail = stderr.decode(errors="replace")[-1800:] or stdout.decode(errors="replace")[-1800:]
        raise HTTPException(status_code=502, detail="Pimlico EIP-7702 submission failed: " + detail)
    try:
        return json.loads(stdout.decode())
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise HTTPException(
            status_code=502,
            detail="Pimlico bridge returned an unreadable receipt payload; do not resubmit until status is checked.",
        ) from None


@app.post("/api/live/execute")
async def live_execute(
    request: LiveSwapRequest,
    authorization: str | None = Header(default=None),
):
    """Build, sponsor and submit one atomic Base USDC→WETH→USDC UserOperation."""
    _operator(authorization, request.chain_id)
    wallet, token_out, amount, chain_id, token_in = _validate_live_request(request)
    if chain_id != 8453 or token_out.lower() != WETH_BASE.lower():
        raise HTTPException(status_code=422, detail="The autonomous executor is restricted to Base USDC/WETH.")
    if _live_execution_lock.locked():
        raise HTTPException(status_code=409, detail="An execution cycle is already in flight; refusing a duplicate.")
    async with _live_execution_lock:
        check = await live_check_approval(request, authorization)
        quote_data = await live_quote(request, authorization)
        if quote_data.get("routing") and quote_data["routing"] != "CLASSIC":
            raise HTTPException(status_code=422, detail="Uniswap returned a non-CLASSIC route; no batch submitted.")
        quote = quote_data.get("quote") or {}
        minimum_weth = str((quote.get("output") or {}).get("minimumAmount") or "")
        if not minimum_weth.isdigit() or int(minimum_weth) <= 0:
            raise HTTPException(status_code=502, detail="Uniswap quote has no positive minimum WETH output.")
        permit_data = quote_data.get("permitData")
        signature = None
        if permit_data:
            try:
                from eth_account.messages import encode_typed_data
                from .live import load_metamask_account
                signer = load_metamask_account()
                signable = encode_typed_data(full_message=permit_data)
                signature = "0x" + bytes(signer.sign_message(signable).signature).hex()
            except Exception as exc:
                raise HTTPException(
                    status_code=502,
                    detail=f"Could not sign Uniswap's exact permit payload with the configured owner key: {exc}",
                ) from exc
        swap_data = await live_swap_build(
            LiveSwapBuildRequest(quote=quote, permit_data=permit_data, signature=signature),
            authorization,
        )
        first_swap = swap_data.get("swap") or swap_data.get("swapTransaction")
        if not isinstance(first_swap, dict):
            raise HTTPException(status_code=502, detail="Uniswap did not return executable swap calldata.")
        first_gas = str(swap_data.get("gasFee") or quote_data.get("swapGasFee") or "")
        if not first_gas.isdigit() or int(first_gas) <= 0:
            raise HTTPException(status_code=502, detail="Uniswap did not return a positive live first-leg gas estimate.")
        approval = check.get("approval")
        cancel = check.get("cancel")
        approval_gas = 0
        if approval:
            fee = str(check.get("gasFee") or "")
            if not fee.isdigit() or int(fee) <= 0:
                raise HTTPException(status_code=502, detail="USDC approval gas estimate is missing.")
            approval_gas += int(fee)
        if cancel:
            fee = str(check.get("cancelGasFee") or "")
            if not fee.isdigit() or int(fee) <= 0:
                raise HTTPException(status_code=502, detail="USDC allowance-reset gas estimate is missing.")
            approval_gas += int(fee)
        second_leg = await live_arbitrage_second_leg(
            LiveArbitrageSecondLegRequest(
                wallet_address=wallet,
                chain_id=8453,
                token_in=WETH_BASE,
                amount_in=minimum_weth,
                initial_amount_usdc=amount,
                first_leg_gas_fee_wei=first_gas,
                first_leg_approval_gas_fee_wei=str(approval_gas),
                max_slippage=0.005,
            ),
            authorization,
        )
        if not second_leg.get("eligible"):
            return {
                "state": "pruned",
                "route": second_leg,
                "message": "No UserOperation submitted; conservative net return did not exceed actual costs.",
            }

        # M-311 execution gate: encode this one concrete route's Boolean state.
        # The 1,000-lane research/proof endpoints are deliberately not invoked.
        sponsorship_probe = await _probe_pimlico_sponsorship(chain_id)
        m311_candidate = TradeSpaceCandidate(
            candidate_id="base-usdc-weth-uniswap-sushi",
            chain_supported=(chain_id == 8453),
            asset_pair_supported=(token_in.lower() == USDC_BASE.lower()
                                  and token_out.lower() == WETH_BASE.lower()),
            venue_supported=(second_leg.get("buy_venue") == "Uniswap"
                             and second_leg.get("sell_venue") == "Sushi"),
            direction_supported=(second_leg.get("token_path") == ["USDC", "WETH", "USDC"]),
            liquidity_sufficient=(int(minimum_weth) > 0
                                  and int(second_leg.get("conservative_min_output_usdc_base_units", "0")) > 0),
            fees_known=(second_leg.get("estimated_net_profit_usd") is not None
                        and second_leg.get("estimated_total_sponsored_cost_usd") is not None),
            # Telemetry only: deliberately excluded from the Boolean eligibility conjunction.
            gas_cost_known=(int(first_gas) > 0
                            and second_leg.get("gas_estimate_observed_at") is not None),
            sponsorship_available=(sponsorship_probe.get("accepted") is True
                                   and sponsorship_probe.get("broadcast") is False),
            execution_enabled=(os.getenv("LIVE_TRADING_ENABLED", "").lower() == "true"),
            route_policy_allowed=(Decimal(str(second_leg.get("estimated_net_profit_usd", "0"))) > 0),
        )
        m311_encoded = encode_trade_space([m311_candidate])
        if not verify_trade_space_encoding([m311_candidate], m311_encoded):
            raise HTTPException(status_code=502, detail="M-311 Boolean-state independent verification failed; no batch submitted.")
        m311_required = (
            m311_candidate.chain_supported,
            m311_candidate.asset_pair_supported,
            m311_candidate.venue_supported,
            m311_candidate.direction_supported,
            m311_candidate.liquidity_sufficient,
            m311_candidate.fees_known,
            m311_candidate.sponsorship_available,
            m311_candidate.execution_enabled,
            m311_candidate.route_policy_allowed,
        )
        if not all(m311_required):
            return {
                "state": "pruned",
                "route": second_leg,
                "m311": {
                    "verified": True,
                    "candidate_id": m311_candidate.candidate_id,
                    "boolean_state_sha256": m311_encoded.state_sha256,
                    "factors": {name: getattr(m311_candidate, name) for name in m311_encoded.factor_names},
                    "sponsorship_probe": sponsorship_probe,
                },
                "message": "M-311 Boolean admissibility gate pruned this route; no UserOperation submitted.",
            }

        def tx_call(tx: dict[str, Any], label: str) -> dict[str, str]:
            if not isinstance(tx, dict) or not re.fullmatch(r"0x[a-fA-F0-9]{40}", str(tx.get("to") or "")):
                raise HTTPException(status_code=502, detail=f"{label} target address is invalid.")
            data = str(tx.get("data") or "")
            if not re.fullmatch(r"0x(?:[0-9a-fA-F]{2})+", data):
                raise HTTPException(status_code=502, detail=f"{label} calldata is invalid.")
            value = str(tx.get("value") or "0")
            if value not in {"0", "0x0", "0x00"}:
                raise HTTPException(status_code=422, detail=f"{label} unexpectedly requires native value.")
            return {"to": str(tx["to"]), "data": data, "value": "0"}

        calls: list[dict[str, str]] = []
        if cancel:
            calls.append(tx_call(cancel, "USDC allowance reset"))
        if approval:
            calls.append(tx_call(approval, "USDC approval"))
        calls.append(tx_call(first_swap, "Uniswap swap"))
        calls.append(tx_call(second_leg.get("approval_call"), "WETH approval"))
        calls.append(tx_call(second_leg.get("swap_call"), "Sushi swap"))
        execution = await _submit_pimlico_batch(calls, wallet)
        state = execution.get("state")
        if state == "pending":
            return {
                "state": "pending",
                "route": second_leg,
                "execution": execution,
                "message": "UserOperation accepted; receipt not yet confirmed. Do not resubmit.",
            }
        if state == "failed" or execution.get("success") is False:
            return {"state": "failed", "route": second_leg, "execution": execution}
        if state != "confirmed" or not execution.get("transactionHash"):
            raise HTTPException(
                status_code=502,
                detail="Submission returned no confirmed transaction receipt. Do not resubmit until status is checked.",
            )
        return {
            "state": "confirmed",
            "route": second_leg,
            "m311": {
                "verified": True,
                "candidate_id": m311_candidate.candidate_id,
                "boolean_state_sha256": m311_encoded.state_sha256,
                "factors": {name: getattr(m311_candidate, name) for name in m311_encoded.factor_names},
                "gas_cost_known_is_telemetry_only": True,
            },
            "execution": execution,
            "explorer": "https://basescan.org/tx/" + execution["transactionHash"],
        }


# Provider-neutral agent bridge: one authenticated REST contract for ChatGPT,
# Gemini, and any client that supports OpenAPI/function calling.
_AGENT_OPENAPI = {
    "openapi": "3.1.0",
    "info": {
        "title": "AILENE IV Agent Bridge",
        "version": "1.0.0",
        "description": "Authenticated Base USDC/WETH quote and execution interface. Live execution submits a real on-chain UserOperation."
    },
    "servers": [{"url": "https://ailene-iv-live-console.onrender.com"}],
    "security": [{"BearerOperator": []}],
    "paths": {
        "/api/agent/v1/status": {
            "get": {
                "operationId": "getAileneStatus",
                "summary": "Get Base execution status",
                "parameters": [{"name": "chain_id", "in": "query", "required": False,
                                "schema": {"type": "integer", "default": 8453}}],
                "responses": {"200": {"description": "Current execution status"}}
            }
        },
        "/api/agent/v1/quote": {
            "post": {
                "operationId": "getAileneLiveQuote",
                "summary": "Get a live Base USDC/WETH quote without submitting a trade",
                "requestBody": {"required": True, "content": {"application/json": {
                    "schema": {"$ref": "#/components/schemas/LiveSwapRequest"}
                }}},
                "responses": {"200": {"description": "Live quote and market reference"}}
            }
        },
        "/api/agent/v1/execute": {
            "post": {
                "operationId": "executeAileneTrade",
                "summary": "Execute one Base USDC/WETH arbitrage cycle and wait for its receipt",
                "description": "This submits a real transaction when eligible. The server enforces its configured owner, sponsorship, route, slippage, and $5,000,000 hard notional cap. A confirmed response includes a transaction hash.",
                "requestBody": {"required": True, "content": {"application/json": {
                    "schema": {"$ref": "#/components/schemas/LiveSwapRequest"}
                }}},
                "responses": {
                    "200": {"description": "Execution result, including confirmed receipt when successful"},
                    "409": {"description": "An execution cycle is already in flight"},
                    "422": {"description": "Request or route is not eligible"}
                }
            }
        }
    },
    "components": {
        "securitySchemes": {
            "BearerOperator": {"type": "http", "scheme": "bearer", "bearerFormat": "Operator token"}
        },
        "schemas": {
            "LiveSwapRequest": {
                "type": "object",
                "additionalProperties": False,
                "required": ["wallet_address"],
                "properties": {
                    "wallet_address": {"type": "string", "description": "Authorized AILENE owner wallet address"},
                    "chain_id": {"type": "integer", "default": 8453, "const": 8453},
                    "amount_usdc": {"type": "string", "default": "5", "description": "USDC amount in human units"},
                    "token_out": {"type": "string", "default": WETH_BASE, "description": "Base WETH contract address"}
                }
            }
        }
    }
}


@app.get("/api/agent/openapi.json", include_in_schema=False)
def agent_openapi():
    """Public machine-readable contract for ChatGPT Actions and Gemini function calling."""
    return _AGENT_OPENAPI


@app.get("/api/agent/v1/status", include_in_schema=False)
async def agent_status(chain_id: int = Query(default=8453),
                       authorization: str | None = Header(default=None)):
    _operator(authorization, chain_id)
    return await live_status(chain_id)


@app.post("/api/agent/v1/quote", include_in_schema=False)
async def agent_quote(request: LiveSwapRequest,
                      authorization: str | None = Header(default=None)):
    _operator(authorization, request.chain_id)
    return await live_quote(request, authorization)


@app.post("/api/agent/v1/execute", include_in_schema=False)
async def agent_execute(request: LiveSwapRequest,
                        authorization: str | None = Header(default=None)):
    _operator(authorization, request.chain_id)
    return await live_execute(request, authorization)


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
        "minimum_net_profit_usd": "0.00",
        "ranked_profitable_routes": eligible,
        "pruned_routes": [item for item in ranked if item.pruned],
    }
