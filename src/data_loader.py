"""
Project APEX-India — Phase 1: Official NSE Cash Equity, ETF & Macro Data Cache.

Governance:
- STRICT RESEARCH / PAPER ONLY — ZERO LIVE ORDERS.
- Zero futures roll-gap contamination (100% cash equities, NSE ETFs, and spot indices).
- Uses Adj Close for total-return signal/valuation and Open/Close for exact NEXT_OPEN execution.
- Caches all data locally in data/nse_cache/ for 100% offline reproducible championships.
"""
from __future__ import annotations

from pathlib import Path
import warnings
import numpy as np
import pandas as pd
import yfinance as yf

warnings.filterwarnings("ignore")

REPO = Path(__file__).resolve().parent.parent
CACHE_DIR = REPO / "data" / "nse_cache"

# Core India ETFs & Macro Indices
MACRO_TICKERS = {
    "NIFTY": "^NSEI",
    "BANKNIFTY": "^NSEBANK",
    "INDIAVIX": "^INDIAVIX",
    "USDINR": "INR=X",
    "NIFTYBEES": "NIFTYBEES.NS",
    "JUNIORBEES": "JUNIORBEES.NS",
    "BANKBEES": "BANKBEES.NS",
    "GOLDBEES": "GOLDBEES.NS",
    "CNXIT": "^CNXIT",
    "CNXPHARMA": "^CNXPHARMA",
    "CNXFMCG": "^CNXFMCG",
    "CNXAUTO": "^CNXAUTO",
    "CNXMETAL": "^CNXMETAL",
    "CNXENERGY": "^CNXENERGY",
    "CNXREALTY": "^CNXREALTY",
}

# 60 Highly Liquid NSE Cash Stocks (Nifty 50 + Nifty Next 50 core, multi-sector, 2015-2026)
NSE_STOCKS = [
    "RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "ICICIBANK.NS", "INFY.NS",
    "HINDUNILVR.NS", "ITC.NS", "SBIN.NS", "BHARTIARTL.NS", "KOTAKBANK.NS",
    "LT.NS", "AXISBANK.NS", "ASIANPAINT.NS", "MARUTI.NS", "SUNPHARMA.NS",
    "TITAN.NS", "BAJFINANCE.NS", "WIPRO.NS", "ULTRACEMCO.NS", "NESTLEIND.NS",
    "HCLTECH.NS", "M&M.NS", "NTPC.NS", "POWERGRID.NS", "TATAMOTORS.NS",
    "TATASTEEL.NS", "JSWSTEEL.NS", "ADANIENT.NS", "ADANIPORTS.NS", "ONGC.NS",
    "COALINDIA.NS", "GRASIM.NS", "TECHM.NS", "INDUSINDBK.NS", "HINDALCO.NS",
    "CIPLA.NS", "DRREDDY.NS", "DIVISLAB.NS", "EICHERMOT.NS", "BAJAJ-AUTO.NS",
    "HEROMOTOCO.NS", "BRITANNIA.NS", "APOLLOHOSP.NS", "BPCL.NS", "TATACONSUM.NS",
    "PIDILITIND.NS", "SIEMENS.NS", "ABB.NS", "TRENT.NS", "BEL.NS",
    "HAL.NS", "DLF.NS", "GODREJCP.NS", "DABUR.NS", "HAVELLS.NS",
    "INDIGO.NS", "CHOLAFIN.NS", "TVSMOTOR.NS", "CUMMINSIND.NS", "BHEL.NS",
]


def download_and_cache(start: str = "2014-01-01", end: str = "2026-12-22") -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    macro_p = CACHE_DIR / "india_macro_close.parquet"
    stk_c_p = CACHE_DIR / "nse_stocks_close.parquet"
    stk_o_p = CACHE_DIR / "nse_stocks_open.parquet"

    if macro_p.exists() and stk_c_p.exists() and stk_o_p.exists():
        return pd.read_parquet(macro_p), pd.read_parquet(stk_c_p), pd.read_parquet(stk_o_p)

    print("Downloading India macro & ETF series...")
    macro_raw = yf.download(list(MACRO_TICKERS.values()), start=start, end=end, auto_adjust=True, progress=False)
    macro_c = macro_raw["Close"].copy()
    inv_map = {v: k for k, v in MACRO_TICKERS.items()}
    macro_c = macro_c.rename(columns=inv_map)
    macro_c.index = pd.to_datetime(macro_c.index).tz_localize(None)
    macro_c = macro_c.sort_index().ffill()

    print(f"Downloading {len(NSE_STOCKS)} liquid NSE cash stocks (Open + Adj Close)...")
    stk_raw = yf.download(NSE_STOCKS, start=start, end=end, auto_adjust=True, progress=False)
    stk_c = stk_raw["Close"].copy()
    stk_o = stk_raw["Open"].copy()
    stk_c.index = pd.to_datetime(stk_c.index).tz_localize(None)
    stk_o.index = pd.to_datetime(stk_o.index).tz_localize(None)

    # Align to NSE trading calendar (where NIFTY traded)
    nse_cal = macro_c["NIFTY"].dropna().index
    macro_c = macro_c.reindex(nse_cal).ffill()

    # Repair Yahoo Finance double-adjustment bug on Nippon India ETF splits (2019-12-23):
    # GOLDBEES (100:1), NIFTYBEES (10:1), BANKBEES (10:1)
    split_dt = pd.Timestamp("2019-12-23")
    for col, factor in (("GOLDBEES", 100.0), ("NIFTYBEES", 10.0), ("BANKBEES", 10.0)):
        if col in macro_c.columns:
            jump = macro_c.loc[split_dt, col] / macro_c.loc[macro_c.index < split_dt, col].iloc[-1]
            if jump > factor * 0.5:
                macro_c.loc[macro_c.index < split_dt, col] *= factor

    # Fail-closed sanity check: no ETF/index (excl. INDIAVIX) may have > 100% single-day jump
    for col in macro_c.columns:
        if col != "INDIAVIX":
            max_r = float(macro_c[col].pct_change().abs().max())
            assert max_r < 1.0, f"Unrepaired split/data spike in {col}: {max_r*100:.1f}%"

    stk_c = stk_c.reindex(nse_cal).ffill()
    stk_o = stk_o.reindex(nse_cal).ffill()

    # Drop any stock with < 70% history or bad data
    valid_cols = [c for c in stk_c.columns if stk_c[c].notna().mean() > 0.70 and (stk_c[c].dropna() > 0).all()]
    stk_c = stk_c[valid_cols]
    stk_o = stk_o[valid_cols]

    macro_c.to_parquet(macro_p)
    stk_c.to_parquet(stk_c_p)
    stk_o.to_parquet(stk_o_p)
    print(f"Cached macro ({macro_c.shape}) and {len(valid_cols)} NSE stocks ({stk_c.shape}) to {CACHE_DIR}")
    return macro_c, stk_c, stk_o


if __name__ == "__main__":
    download_and_cache()
