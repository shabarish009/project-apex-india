"""
Project APEX-India — Untouched Historical Out-of-Sample (OOS) Validation (2008-2014).

Downloads official, 100% survivorship-free NSE Equity Bhavcopy ZIP archives (2007-01-01 -> 2014-12-31,
including all delisted stocks of that era) and runs our EXACT FROZEN strategies with ZERO parameter edits:
  1. V5A Core (0x leverage, no Pod 3 MTF, 6.85% Equity Arbitrage MF sweep)
  2. APEX-LTCG-15 (0x quarterly, 366d LTCG winner lock + STCL loser harvest)
  3. Passive 80/20 (80% JUNIORBEES + 20% GOLDBEES Buy & Hold)
  4. Nifty 50 Benchmark (NIFTYBEES from official NSE Bhavcopy)

Evaluates:
  - Full 7-Year Untouched OOS (2008-01-15 -> 2014-12-31): Post-Tax CAGR, Vol, ExSh, MDD, Calmar
  - Newey-West HAC p_excess, CAPM alpha/beta/p_alpha
  - 2008 Global Financial Crisis (2008-01-15 -> 2009-03-31)
  - 2011-2013 Indian Stagflation / Taper Tantrum Bear (2011-01-01 -> 2013-08-31)
"""
from __future__ import annotations

import concurrent.futures
import datetime as dt
import io
import json
import sys
import zipfile
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import requests

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from research.run_apex_diagonal_round1 import calc_metrics
from research.run_india_canonical_4pod_v5_audit import simulate_unified_account_v5
from research.run_india_adversarial_ltcg_and_events_audit import simulate_apex_ltcg
from research.run_india_quant_significance_audit_2026 import (
    RF_DAILY,
    build_passive_80_20,
    capm_hac,
    newey_west_mean_tstat,
)

OOS_PARQUET = REPO / "data" / "nse_cache" / "nse_eq_bhavcopy_oos_2007_2014.parquet"
NSE_HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/126.0.0.0 Safari/537.36",
    "Referer": "https://www.nseindia.com/",
}


def _fetch_one_day(d: dt.date) -> pd.DataFrame | None:
    mon = d.strftime("%b").upper()
    fn = f"cm{d.strftime('%d')}{mon}{d.year}bhav.csv.zip"
    url = f"https://archives.nseindia.com/content/historical/EQUITIES/{d.year}/{mon}/{fn}"
    try:
        r = requests.get(url, headers=NSE_HEADERS, timeout=12)
        if r.status_code != 200 or len(r.content) < 500:
            return None
        with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
            csv_name = zf.namelist()[0]
            df = pd.read_csv(zf.open(csv_name))
        df.columns = [c.strip().upper() for c in df.columns]
        if "SERIES" in df.columns:
            df = df[df["SERIES"].astype(str).str.strip() == "EQ"]
        if df.empty:
            return None
        out = pd.DataFrame(
            {
                "date": pd.Timestamp(d),
                "symbol": df["SYMBOL"].astype(str).str.strip(),
                "open": pd.to_numeric(df["OPEN"], errors="coerce"),
                "close": pd.to_numeric(df["CLOSE"], errors="coerce"),
                "prev_close": pd.to_numeric(df["PREVCLOSE"], errors="coerce"),
                "turnover_inr": pd.to_numeric(df["TOTTRDVAL"], errors="coerce").fillna(0.0),
            }
        ).dropna(subset=["open", "close"])
        return out
    except Exception:
        return None


def download_or_load_oos_bhavcopy() -> pd.DataFrame:
    if OOS_PARQUET.exists() and OOS_PARQUET.stat().st_size > 5_000_000:
        print(f"Loaded cached 2007-2014 NSE Bhavcopy -> {OOS_PARQUET}")
        return pd.read_parquet(OOS_PARQUET)

    dates = [
        d.date()
        for d in pd.bdate_range("2007-01-01", "2014-12-31")
    ]
    print(f"Downloading official NSE Equity Bhavcopy archives for {len(dates)} weekdays (2007-2014)...")
    frames: list[pd.DataFrame] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=14) as ex:
        for i, res in enumerate(ex.map(_fetch_one_day, dates), 1):
            if res is not None and not res.empty:
                frames.append(res)
            if i % 400 == 0:
                print(f"  Progress: {i}/{len(dates)} weekdays checked ({len(frames)} trading days fetched)...", flush=True)

    full = pd.concat(frames, ignore_index=True)
    OOS_PARQUET.parent.mkdir(parents=True, exist_ok=True)
    full.to_parquet(OOS_PARQUET, index=False)
    print(f"Saved {len(full):,} rows across {full['symbol'].nunique()} symbols ({full['date'].min().date()} -> {full['date'].max().date()})")
    return full


def build_panel_from_df(df: pd.DataFrame) -> dict[str, Any]:
    df = df.copy()
    df["date"] = pd.to_datetime(df["date"])
    df = df.sort_values(["date", "symbol"]).drop_duplicates(["date", "symbol"], keep="last")

    raw_c = df.pivot(index="date", columns="symbol", values="close").sort_index()
    raw_o = df.pivot(index="date", columns="symbol", values="open").sort_index()
    prev_c = df.pivot(index="date", columns="symbol", values="prev_close").sort_index()
    tval = df.pivot(index="date", columns="symbol", values="turnover_inr").sort_index().fillna(0.0)
    cal = raw_c.index

    # Exact corporate-action-safe daily return using exchange prev_close (same as production loader)
    r_cc = (raw_c / prev_c - 1.0).clip(-0.50, 0.50)
    r_co = (raw_o / prev_c - 1.0).clip(-0.50, 0.50)
    r_oc = (raw_c / raw_o - 1.0).clip(-0.50, 0.50)
    tr_px = (1.0 + r_cc.fillna(0.0)).cumprod()

    etfs: dict[str, pd.DataFrame] = {}
    for sym in ("GOLDBEES", "JUNIORBEES", "NIFTYBEES", "BANKBEES", "LIQUIDBEES"):
        if sym in raw_c.columns:
            edf = pd.DataFrame(
                {
                    "open": raw_o[sym],
                    "close": raw_c[sym],
                    "prev_close": prev_c[sym],
                    "r_cc": r_cc[sym],
                    "r_co": r_co[sym],
                    "r_oc": r_oc[sym],
                    "tr_px": tr_px[sym],
                },
                index=cal,
            ).ffill()
            etfs[sym] = edf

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
    }


def main() -> None:
    df = download_or_load_oos_bhavcopy()
    panel = build_panel_from_df(df)
    cal = panel["cal"]
    print(f"Panel built: {len(cal)} trading days ({cal[0].date()} -> {cal[-1].date()}), {panel['raw_c'].shape[1]} symbols")
    for etf in ("GOLDBEES", "JUNIORBEES", "NIFTYBEES"):
        s = panel["etfs"][etf]["close"].dropna()
        print(f"  ETF {etf:11s}: {s.index[0].date()} -> {s.index[-1].date()} (n={len(s)})")

    nifty = panel["etfs"]["NIFTYBEES"]["close"].reindex(cal).ffill()
    gold_s = panel["etfs"]["GOLDBEES"]["close"].reindex(cal).ffill()
    start_dt = "2008-01-15"

    print(f"\n=== RUNNING UNTOUCHED FROZEN STRATEGIES ON 2008-2014 OOS (start={start_dt}) ===")
    v5a = simulate_unified_account_v5(
        panel, nifty, gold_s, include_pod3=False, start_date=start_dt, arb_annual_yield=0.0685
    )
    ltcg = simulate_apex_ltcg(panel, gold_s, start_date=start_dt, top_n=15, enforce_ltcg_lock=True)
    pas = build_passive_80_20(panel, start_dt)
    n50_ret = nifty.pct_change().fillna(0.0).loc[start_dt:]

    smap = {
        "V5A_Core_OOS": v5a["r_post"],
        "APEX_LTCG_15_OOS": ltcg["ret"],
        "Passive_80_20_OOS": pas,
        "NIFTYBEES_OOS": n50_ret,
    }

    summary: dict[str, Any] = {"period": f"{start_dt} -> {cal[-1].date()}", "strategies": {}, "crises": {}}
    print("\n--- FULL 7-YEAR UNTOUCHED OOS (2008-2014, Post-Tax) ---")
    for nm, ser in smap.items():
        idx = ser.index.intersection(n50_ret.index)
        rs = ser.reindex(idx)
        rm = n50_ret.reindex(idx)
        m = calc_metrics(rs)
        calmar = m["cagr"] / abs(m["mdd"]) if m["mdd"] < 0 else 0.0
        t_ex, p_ex = newey_west_mean_tstat(rs.values - RF_DAILY, lags=10)
        capm = capm_hac(rs.values, rm.values, lags=10) if nm != "NIFTYBEES_OOS" else {"alpha_ann_pct": 0.0, "beta": 1.0, "t_alpha_hac": 0.0, "p_alpha_hac": 1.0}
        rec = {
            "cagr_pct": round(m["cagr"], 2),
            "vol_pct": round(m["vol"], 2),
            "ex_sharpe": round(m["sh_ex"], 2),
            "mdd_pct": round(m["mdd"], 2),
            "calmar": round(calmar, 2),
            "t_ex_hac": round(t_ex, 2),
            "p_ex_hac": round(p_ex, 4),
            "alpha_ann_pct": capm["alpha_ann_pct"],
            "beta": capm["beta"],
            "p_alpha_hac": capm["p_alpha_hac"],
        }
        summary["strategies"][nm] = rec
        print(
            f"  {nm:18s} | Post={rec['cagr_pct']:5.2f}% | Vol={rec['vol_pct']:5.2f}% | ExSh={rec['ex_sharpe']:4.2f} | "
            f"MDD={rec['mdd_pct']:6.2f}% | Cal={rec['calmar']:4.2f} | p_ex={rec['p_ex_hac']:.4f} | "
            f"α={rec['alpha_ann_pct']:+5.2f}% β={rec['beta']:.2f} (p_α={rec['p_alpha_hac']:.4f})"
        )

    print("\n--- HISTORICAL CRISIS STRESS (UNTOUCHED OOS) ---")
    for cname, s0, e0 in [
        ("2008_GFC_Crash", "2008-01-15", "2009-03-31"),
        ("2009_2010_Recovery", "2009-04-01", "2010-12-31"),
        ("2011_2013_Stagflation", "2011-01-01", "2013-08-31"),
        ("2014_Breakout", "2014-01-01", "2014-12-31"),
    ]:
        summary["crises"][cname] = {}
        parts = []
        for nm, ser in smap.items():
            sub = ser.loc[s0:e0].dropna()
            tot = round(float((1.0 + sub).prod() - 1.0) * 100.0, 2) if len(sub) else 0.0
            summary["crises"][cname][nm] = tot
            parts.append(f"{nm.replace('_OOS','')}={tot:+6.2f}%")
        print(f"  {cname:22s} | " + " | ".join(parts))

    out_path = REPO / "results" / "india_untouched_oos_2008_2014_summary.json"
    out_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"\nSaved untouched 2008-2014 OOS results -> {out_path}")


if __name__ == "__main__":
    main()
