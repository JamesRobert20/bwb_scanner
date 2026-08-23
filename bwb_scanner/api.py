from typing import Annotated, Optional
from collections import OrderedDict
from fastapi import FastAPI, Body
from fastapi.middleware.cors import CORSMiddleware
from .scanner import BWBScanner
from .data_generator import OptionsChainGenerator
import math
import os

app = FastAPI(
    title="BWB Scanner API",
    description="REST API for Broken Wing Butterfly options strategy scanner",
    version="1.0.0"
)

origins_env = os.getenv("ALLOWED_ORIGINS", "*")
origins = origins_env.split(",") if origins_env != "*" else ["*"]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=origins_env != "*",
    allow_methods=["*"],
    allow_headers=["*"],
)

SUPPORTED_TICKERS = {
    "SPY": 450.0,
    "QQQ": 380.0,
    "IWM": 200.0,
    "AAPL": 175.0,
    "MSFT": 375.0,
    "NVDA": 475.0,
    "TSLA": 250.0,
    "AMD": 125.0,
}

def _generate_chain_data():
    """Generate options chain data for all supported tickers."""
    all_chains = []
    for ticker, spot_price in SUPPORTED_TICKERS.items():
        generator = OptionsChainGenerator(ticker=ticker)
        chain = generator.generate_chain(spot_price=spot_price, num_strikes=15)
        all_chains.append(chain)
    import pandas as pd
    return pd.concat(all_chains, ignore_index=True)

_chain_data = _generate_chain_data()
_scanner = BWBScanner.from_dataframe(_chain_data)

MAX_CACHE_SIZE = 100
_scan_cache: OrderedDict = OrderedDict()


def _json_safe_records(df):
    """Convert result rows to JSON-serializable dicts (inf -> null)."""
    records = df.to_dict(orient="records")
    for row in records:
        score = row.get("score")
        if isinstance(score, float) and math.isinf(score):
            row["score"] = None
            row["score_unbounded"] = True
        else:
            row["score_unbounded"] = False
    return records


def _json_safe_number(value):
    if isinstance(value, float) and math.isinf(value):
        return None
    return value


def scan_chain(ticker: str, expiry: Optional[str] = None):
    cache_key = f"{ticker}:{expiry or 'all'}"
    if cache_key in _scan_cache:
        _scan_cache.move_to_end(cache_key)
        return _scan_cache[cache_key]

    if expiry:
        combined = _scanner.scan(ticker, expiry)
    else:
        combined = _scanner.scan_all_expiries(ticker)

    if len(_scan_cache) >= MAX_CACHE_SIZE:
        _scan_cache.popitem(last=False)
    _scan_cache[cache_key] = combined

    return combined


@app.get("/")
async def root():
    return {"message": "BWB Scanner API ready"}


@app.get("/tickers")
async def list_tickers():
    return {
        "supported_tickers": list(SUPPORTED_TICKERS.keys()),
        "spot_prices": SUPPORTED_TICKERS,
        "data_note": "Demo API uses synthetic options chains, not live market quotes."
    }


@app.post("/scan")
async def scan_bwb(
    ticker: Annotated[str, Body()],
    expiry: Annotated[Optional[str], Body()] = None
):
    import time
    start = time.time()
    results = scan_chain(ticker, expiry)
    scan_time_ms = round((time.time() - start) * 1000)

    if results.empty:
        return {
            "results": [],
            "summary": {
                "total_found": 0,
                "avg_score": 0.0,
                "best_score": 0.0,
                "avg_credit": 0.0,
                "scan_time_ms": scan_time_ms
            }
        }

    stats = _scanner.get_summary_stats(results)
    return {
        "results": _json_safe_records(results),
        "summary": {
            "total_found": stats["total_positions"],
            "avg_score": _json_safe_number(stats["avg_score"]),
            "best_score": _json_safe_number(stats["best_score"]),
            "avg_credit": stats["avg_credit"],
            "scan_time_ms": scan_time_ms
        }
    }


@app.get("/health")
async def health_check():
    return {
        "status": "healthy",
        "service": "bwb-scanner-api",
        "version": "1.0.0"
    }
