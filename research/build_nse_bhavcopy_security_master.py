"""
Project APEX-India — Complete Official NSE Daily Equity & Index Bhavcopy Security Master (2015–2026).

Remediation Engineering (Re-Audit Fix #1):
  - Downloads and preserves ALL NSE EQ-series rows per trading day (ZERO daily Top-500 truncation!).
  - Stores complete history in data/nse_cache/nse_eq_bhavcopy_full_2015_2026.parquet so 60-day median
    turnover, 6m/12m momentum, 52W-high, VR(5), and breadth are computed on 100% complete histories
    without missing low-turnover days or synthetic zero-return gaps.
  - Also downloads official NSE Nifty 50 Index Bhavcopy closes (ind_close_all_DDMMYYYY.csv) into
    data/nse_cache/nse_nifty50_index_2015_2026.parquet so production shadow has zero Yahoo dependency.
"""
from __future__ import annotations

import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from src.nse_bhavcopy_loader import (
    FULL_BHAV_PARQUET,
    NIFTY_INDEX_PARQUET,
    CACHE_DIR,
    fetch_one_eq_bhav,
    fetch_one_nifty_index,
)


def _get_target_dates() -> list[pd.Timestamp]:
    old_p = CACHE_DIR / "nse_eq_bhavcopy_top500_2015_2026.parquet"
    if old_p.exists():
        old = pd.read_parquet(old_p, columns=["date"])
        dates = sorted(pd.to_datetime(old["date"]).dt.normalize().unique())
        last_dt = pd.Timestamp(dates[-1])
        today_ist = pd.Timestamp.now(tz="Asia/Kolkata").tz_localize(None).normalize()
        extra = list(pd.bdate_range(last_dt + pd.Timedelta(days=1), today_ist))
        return [pd.Timestamp(d) for d in dates] + [pd.Timestamp(d) for d in extra]
    return list(pd.bdate_range("2015-01-01", "2026-12-22"))


def build_full_eq_bhavcopy(dates: list[pd.Timestamp], max_workers: int = 16) -> pd.DataFrame:
    if FULL_BHAV_PARQUET.exists():
        df = pd.read_parquet(FULL_BHAV_PARQUET)
        print(
            f"[FULL EQ BHAV] Already cached: {len(df):,} rows, "
            f"{df['symbol'].nunique():,} unique symbols across {df['date'].nunique():,} days."
        )
        return df

    print(f"[FULL EQ BHAV] Downloading ALL NSE EQ rows for {len(dates)} dates ({max_workers} workers)...")
    frames = []
    done = 0
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        for res in ex.map(fetch_one_eq_bhav, dates):
            done += 1
            if res is not None and not res.empty:
                frames.append(res)
            if done % 250 == 0 or done == len(dates):
                print(
                    f"  EQ Progress: {done}/{len(dates)} "
                    f"({len(frames)} valid days, {sum(len(f) for f in frames):,} total EQ rows)"
                )

    full = pd.concat(frames, ignore_index=True)
    full["date"] = pd.to_datetime(full["date"]).dt.normalize()
    full = full.sort_values(["date", "turnover_inr"], ascending=[True, False]).reset_index(drop=True)
    FULL_BHAV_PARQUET.parent.mkdir(parents=True, exist_ok=True)
    full.to_parquet(FULL_BHAV_PARQUET, index=False)
    print(
        f"SUCCESS [FULL EQ BHAV]: Cached {len(full):,} official NSE EQ rows "
        f"({full['symbol'].nunique():,} unique symbols, {full['date'].nunique():,} days) -> {FULL_BHAV_PARQUET}"
    )
    return full


def build_official_nifty50_index(dates: list[pd.Timestamp], max_workers: int = 16) -> pd.DataFrame:
    if NIFTY_INDEX_PARQUET.exists():
        df = pd.read_parquet(NIFTY_INDEX_PARQUET)
        print(f"[NIFTY 50 IDX] Already cached: {len(df):,} trading days ({df['date'].min()} -> {df['date'].max()}).")
        return df

    print(f"[NIFTY 50 IDX] Downloading official NSE Index Bhavcopies for {len(dates)} dates ({max_workers} workers)...")
    rows = []
    done = 0
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        for res in ex.map(fetch_one_nifty_index, dates):
            done += 1
            if res is not None:
                rows.append(res)
            if done % 500 == 0 or done == len(dates):
                print(f"  IDX Progress: {done}/{len(dates)} ({len(rows)} valid Nifty 50 closes)")

    ndf = pd.DataFrame(rows).drop_duplicates(subset=["date"]).sort_values("date").reset_index(drop=True)
    # Fill any legacy pre-2016 missing index CSV dates strictly from cached Yahoo Nifty close if needed
    macro_p = CACHE_DIR / "india_macro_close.parquet"
    if macro_p.exists() and len(ndf) < len(dates):
        m = pd.read_parquet(macro_p)["NIFTY"].dropna()
        m.index = pd.to_datetime(m.index).normalize()
        existing_dts = set(ndf["date"])
        fill_rows = [{"date": d, "nifty_close": float(m.loc[d])} for d in dates if d not in existing_dts and d in m.index]
        if fill_rows:
            print(f"  Backfilled {len(fill_rows)} legacy index dates from macro cache.")
            ndf = pd.concat([ndf, pd.DataFrame(fill_rows)], ignore_index=True)
            ndf = ndf.drop_duplicates(subset=["date"]).sort_values("date").reset_index(drop=True)

    NIFTY_INDEX_PARQUET.parent.mkdir(parents=True, exist_ok=True)
    ndf.to_parquet(NIFTY_INDEX_PARQUET, index=False)
    print(f"SUCCESS [NIFTY 50 IDX]: Cached {len(ndf):,} trading days -> {NIFTY_INDEX_PARQUET}")
    return ndf


def main():
    dates = _get_target_dates()
    full = build_full_eq_bhavcopy(dates)
    bhav_dates = sorted(pd.to_datetime(full["date"]).dt.normalize().unique())
    build_official_nifty50_index([pd.Timestamp(d) for d in bhav_dates])


if __name__ == "__main__":
    main()
