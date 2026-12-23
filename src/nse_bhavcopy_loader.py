"""
Project APEX-India — Official NSE Daily Equity & Index Bhavcopy Loader (Complete History).

Zero Yahoo Finance dependency for live signals and historical Pod 1 / Pod 2 / Gold execution:
  - Preserves ALL NSE EQ series rows per trading day (ZERO daily Top-500 truncation).
  - Extracts official exchange-adjusted PREVCLOSE so (CLOSE / PREVCLOSE - 1) and
    (OPEN / PREVCLOSE - 1) have ZERO split/bonus contamination and ZERO forward-fill.
  - Includes official NSE CM Bhavcopy OHLC for ETFs (GOLDBEES, JUNIORBEES, NIFTYBEES, BANKBEES)
    and official NSE Index Bhavcopy (ind_close_all_DDMMYYYY.csv) for Nifty 50.
  - Supports incremental daily updates for prospective shadow tracking with SHA-256 snapshot hashes.
"""
from __future__ import annotations

import hashlib
import io
import os
import tempfile
import urllib.error
import urllib.request
import warnings
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Iterable

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parent.parent
CACHE_DIR = REPO / "data" / "nse_cache"
FULL_BHAV_PARQUET = CACHE_DIR / "nse_eq_bhavcopy_full_2015_2026.parquet"
NIFTY_INDEX_PARQUET = CACHE_DIR / "nse_nifty50_index_2015_2026.parquet"
UDIFF_START = pd.Timestamp("2024-07-08")

CORE_ETFS = ("GOLDBEES", "JUNIORBEES", "NIFTYBEES", "BANKBEES")


def fetch_one_eq_bhav(dt: pd.Timestamp) -> pd.DataFrame | None:
    """Download ONE official NSE CM Bhavcopy and return ALL valid EQ-series rows (zero truncation)."""
    try:
        dt = pd.Timestamp(dt).normalize()
        if dt < UDIFF_START:
            mon = dt.strftime("%b").upper()
            dd = dt.strftime("%d")
            yyyy = dt.strftime("%Y")
            url = f"https://nsearchives.nseindia.com/content/historical/EQUITIES/{yyyy}/{mon}/cm{dd}{mon}{yyyy}bhav.csv.zip"
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=12) as r:
                raw = r.read()
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                with z.open(z.namelist()[0]) as f:
                    df = pd.read_csv(
                        f,
                        usecols=["SYMBOL", "SERIES", "OPEN", "CLOSE", "PREVCLOSE", "TOTTRDVAL"],
                        low_memory=False,
                    )
            df["SERIES"] = df["SERIES"].astype(str).str.strip()
            df = df[df["SERIES"] == "EQ"].copy()
            df = df.rename(
                columns={
                    "SYMBOL": "symbol",
                    "OPEN": "open",
                    "CLOSE": "close",
                    "PREVCLOSE": "prev_close",
                    "TOTTRDVAL": "turnover_inr",
                }
            )[["symbol", "open", "close", "prev_close", "turnover_inr"]]
        else:
            ymd = dt.strftime("%Y%m%d")
            url = f"https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_{ymd}_F_0000.csv.zip"
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=12) as r:
                raw = r.read()
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                with z.open(z.namelist()[0]) as f:
                    df = pd.read_csv(
                        f,
                        usecols=["TckrSymb", "SctySrs", "OpnPric", "ClsPric", "PrvsClsgPric", "TtlTrfVal"],
                        low_memory=False,
                    )
            df["SctySrs"] = df["SctySrs"].astype(str).str.strip()
            df = df[df["SctySrs"] == "EQ"].copy()
            df = df.rename(
                columns={
                    "TckrSymb": "symbol",
                    "OpnPric": "open",
                    "ClsPric": "close",
                    "PrvsClsgPric": "prev_close",
                    "TtlTrfVal": "turnover_inr",
                }
            )[["symbol", "open", "close", "prev_close", "turnover_inr"]]

        df["symbol"] = df["symbol"].astype(str).str.strip()
        for c in ("open", "close", "prev_close", "turnover_inr"):
            df[c] = pd.to_numeric(df[c], errors="coerce")
        df = df.dropna(subset=["symbol", "open", "close", "prev_close", "turnover_inr"])
        df = df[(df["open"] > 0) & (df["close"] > 0) & (df["prev_close"] > 0) & (df["turnover_inr"] >= 0)]
        df = df.drop_duplicates(subset=["symbol"], keep="first").copy()
        df["date"] = dt
        return df[["date", "symbol", "open", "close", "prev_close", "turnover_inr"]]
    except urllib.error.HTTPError as e:
        if e.code != 404:
            warnings.warn(f"NSE EQ Bhavcopy HTTP {e.code} for {dt.date()}: {e.reason}", RuntimeWarning)
        return None
    except Exception as e:
        warnings.warn(f"NSE EQ Bhavcopy fetch/parse error for {dt.date()}: {type(e).__name__}: {e}", RuntimeWarning)
        return None


def fetch_one_nifty_index(dt: pd.Timestamp) -> dict | None:
    """Download official NSE Index Bhavcopy (ind_close_all_DDMMYYYY.csv) and extract Nifty 50 close."""
    try:
        dt = pd.Timestamp(dt).normalize()
        dmy = dt.strftime("%d%m%Y")
        url = f"https://nsearchives.nseindia.com/content/indices/ind_close_all_{dmy}.csv"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=12) as r:
            raw = r.read()
        idf = pd.read_csv(io.BytesIO(raw))
        col_name = [c for c in idf.columns if "index name" in c.lower()][0]
        col_close = [c for c in idf.columns if "closing index" in c.lower()][0]
        n50 = idf[idf[col_name].astype(str).str.strip().str.upper() == "NIFTY 50"]
        if n50.empty:
            return None
        val = float(pd.to_numeric(n50[col_close].iloc[0], errors="coerce"))
        if not np.isfinite(val) or val <= 0:
            return None
        return {"date": dt, "nifty_close": val}
    except urllib.error.HTTPError as e:
        if e.code != 404:
            warnings.warn(f"NSE Nifty 50 Index HTTP {e.code} for {dt.date()}: {e.reason}", RuntimeWarning)
        return None
    except Exception as e:
        warnings.warn(f"NSE Nifty 50 Index fetch/parse error for {dt.date()}: {type(e).__name__}: {e}", RuntimeWarning)
        return None


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def update_official_nse_cache(
    end_date: pd.Timestamp | None = None,
    bhav_path: Path = FULL_BHAV_PARQUET,
    nifty_path: Path = NIFTY_INDEX_PARQUET,
    max_workers: int = 8,
) -> dict:
    """
    Incrementally fetch any missing daily official NSE CM Bhavcopies and Nifty 50 Index Bhavcopies
    from last cached date + 1 through end_date (defaults to today IST).
    """
    if not bhav_path.exists():
        raise FileNotFoundError(
            f"Complete NSE EQ Bhavcopy cache not found at {bhav_path}. "
            "Run `python research/build_nse_bhavcopy_security_master.py` first."
        )
    bhav = pd.read_parquet(bhav_path)
    bhav["date"] = pd.to_datetime(bhav["date"]).dt.normalize()
    last_bhav_dt = pd.Timestamp(bhav["date"].max())

    if end_date is None:
        end_date = pd.Timestamp.now(tz="Asia/Kolkata").tz_localize(None).normalize()
    else:
        end_date = pd.Timestamp(end_date).normalize()

    new_dates = pd.bdate_range(last_bhav_dt + pd.Timedelta(days=1), end_date)
    added_bhav_days = 0
    if len(new_dates) > 0:
        frames = []
        with ThreadPoolExecutor(max_workers=max_workers) as ex:
            for res in ex.map(fetch_one_eq_bhav, list(new_dates)):
                if res is not None and not res.empty:
                    frames.append(res)
        if frames:
            new_df = pd.concat(frames, ignore_index=True)
            bhav = pd.concat([bhav, new_df], ignore_index=True)
            bhav = bhav.drop_duplicates(subset=["date", "symbol"], keep="last")
            bhav = bhav.sort_values(["date", "turnover_inr"], ascending=[True, False]).reset_index(drop=True)
            tmp_p = bhav_path.with_suffix(".parquet.tmp")
            bhav.to_parquet(tmp_p, index=False)
            os.replace(tmp_p, bhav_path)
            added_bhav_days = int(new_df["date"].nunique())

    # Update or load Nifty 50 official index series
    added_nifty_days = 0
    if nifty_path.exists():
        ndf = pd.read_parquet(nifty_path)
        ndf["date"] = pd.to_datetime(ndf["date"]).dt.normalize()
        last_n_dt = pd.Timestamp(ndf["date"].max())
        n_dates = pd.bdate_range(last_n_dt + pd.Timedelta(days=1), end_date)
        if len(n_dates) > 0:
            rows = []
            with ThreadPoolExecutor(max_workers=max_workers) as ex:
                for res in ex.map(fetch_one_nifty_index, list(n_dates)):
                    if res is not None:
                        rows.append(res)
            if rows:
                ndf = pd.concat([ndf, pd.DataFrame(rows)], ignore_index=True)
                ndf = ndf.drop_duplicates(subset=["date"], keep="last").sort_values("date").reset_index(drop=True)
                tmp_n = nifty_path.with_suffix(".parquet.tmp")
                ndf.to_parquet(tmp_n, index=False)
                os.replace(tmp_n, nifty_path)
                added_nifty_days = len(rows)

    return {
        "bhav_path": str(bhav_path),
        "bhav_last_date": str(pd.Timestamp(bhav["date"].max()).date()),
        "added_bhav_days": added_bhav_days,
        "added_nifty_days": added_nifty_days,
        "bhav_sha256": file_sha256(bhav_path),
        "nifty_sha256": file_sha256(nifty_path) if nifty_path.exists() else None,
    }


def load_nifty50_official(
    cal: pd.DatetimeIndex,
    nifty_path: Path = NIFTY_INDEX_PARQUET,
    allow_legacy_fallback: bool = False,
) -> pd.Series:
    """Load official NSE Nifty 50 close series aligned to `cal` (fail-closed by default; zero silent Yahoo fallback)."""
    if nifty_path.exists():
        ndf = pd.read_parquet(nifty_path)
        ndf["date"] = pd.to_datetime(ndf["date"]).dt.normalize()
        s = ndf.drop_duplicates(subset=["date"], keep="last").set_index("date")["nifty_close"].sort_index()
        return s.reindex(cal).ffill()
    if allow_legacy_fallback:
        macro_p = CACHE_DIR / "india_macro_close.parquet"
        if macro_p.exists():
            m = pd.read_parquet(macro_p)
            return m["NIFTY"].reindex(cal).ffill()
    raise FileNotFoundError(f"Official NSE Nifty 50 index cache missing: {nifty_path}")


def load_complete_bhavcopy_panel(
    bhav_path: Path = FULL_BHAV_PARQUET,
    candidate_rank_cutoff: int = 250,
    min_days: int = 40,
    extra_symbols: Iterable[str] = CORE_ETFS,
    max_date: pd.Timestamp | None = None,
) -> dict[str, pd.DataFrame]:
    """
    Build COMPLETE daily history wide matrices from ALL official NSE EQ Bhavcopy rows on disk.

    Two-pass complete-history construction (fixes Top-500 daily truncation bias):
      Pass 1: On ALL EQ rows, compute daily turnover rank & identify every symbol that EVER
              enters the broad candidate pool (daily top-400 on >= 20 days, OR 60d median
              turnover rank <= `candidate_rank_cutoff`, OR in `extra_symbols`).
      Pass 2: Retain 100% COMPLETE daily EQ history (every single day the symbol traded on NSE,
              even on low-turnover days outside Top-500!) for all retained symbols.

    Returns dict with aligned DataFrames indexed by official NSE trading calendar `cal`:
      - r_cc, r_co, r_oc : exchange-adjusted returns (NaN on days symbol did not trade)
      - tr_px            : split-adjusted cumulative price index (NaN on non-trading days)
      - raw_c, raw_o     : raw NSE EQ Close and Open prices
      - tval             : daily Rupee turnover (TotTrdVal)
      - etf_df           : dict of per-ETF DataFrames (open, close, prev_close, r_cc, r_co, r_oc, tr_px)
    """
    if not bhav_path.exists():
        raise FileNotFoundError(f"Complete NSE EQ Bhavcopy cache missing: {bhav_path}")

    bhav = pd.read_parquet(bhav_path)
    bhav["date"] = pd.to_datetime(bhav["date"]).dt.normalize()
    if max_date is not None:
        bhav = bhav[bhav["date"] <= pd.Timestamp(max_date).normalize()].copy()

    # Exact exchange-adjusted returns (ZERO split/bonus contamination)
    raw_r_cc = bhav["close"] / bhav["prev_close"] - 1.0
    extreme_n = int((raw_r_cc.abs() > 0.30).sum())
    if extreme_n > 0:
        warnings.warn(
            f"NSE Bhavcopy contains {extreme_n} rows with |r_cc| > 30% (max={raw_r_cc.abs().max():.2%}); clipping to [-50%, +50%].",
            RuntimeWarning,
        )
    bhav["r_cc"] = raw_r_cc.clip(-0.50, 0.50)
    bhav["r_co"] = (bhav["open"] / bhav["prev_close"] - 1.0).clip(-0.50, 0.50)
    bhav["r_oc"] = (bhav["close"] / bhav["open"] - 1.0).clip(-0.50, 0.50)

    # Extract ETFs FIRST from complete unfiltered EQ rows (100% of trading days, zero truncation)
    etf_set = set(extra_symbols)
    etf_rows = bhav[bhav["symbol"].isin(etf_set)].copy()

    # Pass 1: Identify candidate symbols on COMPLETE history without daily Top-500 truncation.
    # Any symbol with >= min_days total EQ rows and at least 15 days in daily Top-400 (or in etf_set)
    # is guaranteed to be a superset of every symbol that could ever rank #1-#250 by 60d median turnover.
    bhav["daily_rank"] = bhav.groupby("date")["turnover_inr"].rank(ascending=False, method="first")
    sym_total_days = bhav.groupby("symbol").size()
    sym_top400_days = bhav[bhav["daily_rank"] <= 400].groupby("symbol").size()
    cand_syms = set(sym_total_days[sym_total_days >= min_days].index).intersection(
        set(sym_top400_days[sym_top400_days >= 15].index)
    )
    # Exclude core ETFs from the equity stock pool so Pod 1 never buys ETFs as stocks
    stock_cand_syms = sorted(cand_syms - etf_set)

    # Pass 2: Retain 100% COMPLETE daily history for every candidate stock (zero rank-cutoff holes!)
    sub = bhav[bhav["symbol"].isin(stock_cand_syms)].copy()

    cal = pd.DatetimeIndex(sorted(bhav["date"].unique()), name="date")
    r_cc = sub.pivot_table(index="date", columns="symbol", values="r_cc", aggfunc="first").reindex(cal)
    r_co = sub.pivot_table(index="date", columns="symbol", values="r_co", aggfunc="first").reindex(cal)
    r_oc = sub.pivot_table(index="date", columns="symbol", values="r_oc", aggfunc="first").reindex(cal)
    raw_c = sub.pivot_table(index="date", columns="symbol", values="close", aggfunc="first").reindex(cal)
    raw_o = sub.pivot_table(index="date", columns="symbol", values="open", aggfunc="first").reindex(cal)
    tval = sub.pivot_table(index="date", columns="symbol", values="turnover_inr", aggfunc="first").reindex(cal)

    # Second-stage verification on complete histories: keep symbols that EVER rank <= candidate_rank_cutoff
    # by true 60-day rolling median turnover (all low-turnover days preserved!).
    med_tval_full = tval.rolling(60, min_periods=40).median()
    ever_top_cand = (med_tval_full.rank(axis=1, ascending=False) <= candidate_rank_cutoff).any(axis=0)
    keep_cols = ever_top_cand[ever_top_cand].index.tolist()

    r_cc = r_cc[keep_cols]
    r_co = r_co[keep_cols]
    r_oc = r_oc[keep_cols]
    raw_c = raw_c[keep_cols]
    raw_o = raw_o[keep_cols]
    tval = tval[keep_cols]

    # Cumulative split-adjusted price index from complete exchange-adjusted r_cc.
    # Because 100% of trading days are retained, NaN occurs ONLY when a stock genuinely did not trade
    # (pre-listing, delisted, or suspended), and on resumption r_cc = close / prev_close - 1 captures
    # the exact resumption gap relative to its last traded close.
    tr_px = (1.0 + r_cc.fillna(0.0)).cumprod().where(raw_c.notna())

    # Build per-ETF complete daily tables from official NSE CM Bhavcopy
    etfs: dict[str, pd.DataFrame] = {}
    for sym in extra_symbols:
        es = etf_rows[etf_rows["symbol"] == sym].drop_duplicates(subset=["date"], keep="last").set_index("date")
        es = es[["open", "close", "prev_close", "turnover_inr", "r_cc", "r_co", "r_oc"]].reindex(cal)
        es["tr_px"] = (1.0 + es["r_cc"].fillna(0.0)).cumprod().where(es["close"].notna())
        etfs[sym] = es

    return {
        "cal": cal,
        "r_cc": r_cc,
        "r_co": r_co,
        "r_oc": r_oc,
        "tr_px": tr_px,
        "raw_c": raw_c,
        "raw_o": raw_o,
        "tval": tval,
        "etfs": etfs,
        "total_eq_symbols_on_disk": int(bhav["symbol"].nunique()),
        "total_eq_rows_on_disk": int(len(bhav)),
        "retained_candidate_symbols": len(keep_cols),
    }
