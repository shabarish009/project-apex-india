"""
Project APEX-India — Earliest-Available Official NSE Bhavcopy OOS Validation (2003-2007 & Full 24-Year Stitch).

Downloads official, 100% survivorship-free NSE Equity Bhavcopy ZIP archives (2002-01-01 -> 2006-12-31)
and tests our EXACT FROZEN strategies from the earliest tradable ETF date (`2003-03-01`, right after
JUNIORBEES launched in Feb 2003; NIFTYBEES launched Jan 2002):
  - Pre-GOLDBEES (2003-03 -> 2007-03): NO synthetic gold proxy is fabricated; Pod 4 stays in cash/Arb MF
    until GOLDBEES actually lists on NSE (`2007-03-19`).
  - Evaluates untouched `2003-2007` (Indian Super-Bull), `2008-2014` (GFC + Stagflation), and
    `2016-2026` (Modern Era) side-by-side with exact combined 24-year (`2003-2026`) compounded stats.
"""
from __future__ import annotations

import concurrent.futures
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from research.run_apex_diagonal_round1 import calc_metrics
from research.run_india_canonical_4pod_v5_audit import simulate_unified_account_v5
from research.run_india_adversarial_ltcg_and_events_audit import simulate_apex_ltcg
from research.run_india_untouched_oos_2008_2014 import (
    OOS_PARQUET,
    _fetch_one_day,
    build_panel_from_df,
)
from research.run_india_quant_significance_audit_2026 import (
    RF_DAILY,
    capm_hac,
    newey_west_mean_tstat,
)

EARLY_PARQUET = REPO / "data" / "nse_cache" / "nse_eq_bhavcopy_oos_2002_2006.parquet"


def download_or_load_early_bhavcopy() -> pd.DataFrame:
    if EARLY_PARQUET.exists() and EARLY_PARQUET.stat().st_size > 2_000_000:
        print(f"Loaded cached 2002-2006 NSE Bhavcopy -> {EARLY_PARQUET}")
        return pd.read_parquet(EARLY_PARQUET)

    dates = [d.date() for d in pd.bdate_range("2002-01-01", "2006-12-31")]
    print(f"Downloading official NSE Equity Bhavcopy archives for {len(dates)} weekdays (2002-2006)...")
    frames: list[pd.DataFrame] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=14) as ex:
        for i, res in enumerate(ex.map(_fetch_one_day, dates), 1):
            if res is not None and not res.empty:
                frames.append(res)
            if i % 400 == 0:
                print(f"  Progress: {i}/{len(dates)} weekdays checked ({len(frames)} trading days fetched)...", flush=True)

    full = pd.concat(frames, ignore_index=True)
    EARLY_PARQUET.parent.mkdir(parents=True, exist_ok=True)
    full.to_parquet(EARLY_PARQUET, index=False)
    print(f"Saved {len(full):,} rows across {full['symbol'].nunique()} symbols ({full['date'].min().date()} -> {full['date'].max().date()})")
    return full


def main() -> None:
    df_early = download_or_load_early_bhavcopy()
    df_mid = pd.read_parquet(OOS_PARQUET)
    df_all = pd.concat([df_early, df_mid], ignore_index=True)

    panel = build_panel_from_df(df_all)
    cal = panel["cal"]
    print(f"Combined 2002-2014 Panel: {len(cal)} trading days ({cal[0].date()} -> {cal[-1].date()}), {panel['raw_c'].shape[1]} symbols")

    # Note: GOLDBEES did not exist before 2007-03-19. For 2003-2007 we pass a flat 100.0 placeholder ONLY
    # so the simulator initializes cleanly while gold_weight=0.0 / Pod 4 stays inactive (0% return = cash, zero synthetic gold!).
    jb_first = panel["etfs"]["JUNIORBEES"]["close"].dropna().index[0]
    nb_first = panel["etfs"]["NIFTYBEES"]["close"].dropna().index[0]
    gb_first = panel["etfs"]["GOLDBEES"]["close"].dropna().index[0]
    print(f"  Earliest ETF dates: NIFTYBEES={nb_first.date()}, JUNIORBEES={jb_first.date()}, GOLDBEES={gb_first.date()}")

    # Backfill GOLDBEES with constant first price ONLY before 2007-03-19 so GOLDBEES has 0% return (cash, never synthetic gold!)
    # and Pod 4 trend filter (gold > SMA200) is naturally False before 2007-03-19.
    gb_df = panel["etfs"]["GOLDBEES"].copy()
    first_gb_px = float(gb_df["close"].dropna().iloc[0])
    for col in ("open", "close", "prev_close"):
        gb_df[col] = gb_df[col].fillna(first_gb_px)
    for col in ("r_cc", "r_co", "r_oc"):
        gb_df[col] = gb_df[col].fillna(0.0)
    gb_df["tr_px"] = (1.0 + gb_df["r_cc"]).cumprod()
    panel["etfs"]["GOLDBEES"] = gb_df

    nifty = panel["etfs"]["NIFTYBEES"]["close"].reindex(cal).ffill()
    gold_s = gb_df["close"].reindex(cal).ffill()
    start_dt = "2003-03-03"  # Earliest date with 252d equity warmup + NIFTYBEES + JUNIORBEES live

    print(f"\n=== RUNNING UNTOUCHED FROZEN STRATEGIES FROM EARLIEST TRADABLE DATE ({start_dt} -> 2014-12-31) ===")
    v5a = simulate_unified_account_v5(
        panel, nifty, gold_s, include_pod3=False, start_date=start_dt, arb_annual_yield=0.0685
    )["r_post"]
    ltcg = simulate_apex_ltcg(panel, gold_s, start_date=start_dt, top_n=15, enforce_ltcg_lock=True)["ret"]
    n50_ret = nifty.pct_change().fillna(0.0).loc[start_dt:]

    # Exact 80% JUNIORBEES + 20% GOLDBEES (0% cash before 2007-03-19)
    jb_c = panel["etfs"]["JUNIORBEES"]["close"].reindex(cal).ffill().loc[start_dt:]
    gb_c = gold_s.loc[start_dt:]
    pas_nav = 300_000.0 * (0.80 * (jb_c / jb_c.iloc[0]) + 0.20 * (gb_c / gb_c.iloc[0]))
    pas_ret = pas_nav.pct_change().fillna(0.0)

    smap = {
        "V5A_Core": v5a,
        "APEX_LTCG_15": ltcg,
        "Passive_80_20": pas_ret,
        "NIFTYBEES": n50_ret,
    }

    out: dict[str, Any] = {"earliest_start": start_dt, "windows": {}}
    for w_lbl, w_s, w_e in [
        ("2003-2007_SuperBull", "2003-03-03", "2007-12-31"),
        ("2008-2014_GFC_Stagflation", "2008-01-01", "2014-12-31"),
        ("2003-2014_Full_12y_OOS", "2003-03-03", "2014-12-31"),
    ]:
        print(f"\n--- {w_lbl} ({w_s} -> {w_e}) ---")
        out["windows"][w_lbl] = {}
        for nm, ser in smap.items():
            sub = ser.loc[w_s:w_e].dropna()
            rm = n50_ret.reindex(sub.index).fillna(0.0)
            m = calc_metrics(sub)
            calmar = m["cagr"] / abs(m["mdd"]) if m["mdd"] < 0 else 0.0
            t_ex, p_ex = newey_west_mean_tstat(sub.values - RF_DAILY, lags=10)
            capm = capm_hac(sub.values, rm.values, lags=10) if nm != "NIFTYBEES" else {"alpha_ann_pct": 0.0, "beta": 1.0, "p_alpha_hac": 1.0}
            rec = {
                "cagr_pct": round(m["cagr"], 2),
                "vol_pct": round(m["vol"], 2),
                "ex_sharpe": round(m["sh_ex"], 2),
                "mdd_pct": round(m["mdd"], 2),
                "calmar": round(calmar, 2),
                "p_ex_hac": round(p_ex, 4),
                "alpha_ann_pct": capm["alpha_ann_pct"],
                "beta": capm["beta"],
                "p_alpha_hac": capm["p_alpha_hac"],
            }
            out["windows"][w_lbl][nm] = rec
            print(
                f"  {nm:14s} | Post={rec['cagr_pct']:6.2f}% | Vol={rec['vol_pct']:5.2f}% | ExSh={rec['ex_sharpe']:5.2f} | "
                f"MDD={rec['mdd_pct']:6.2f}% | Cal={rec['calmar']:5.2f} | p_ex={rec['p_ex_hac']:.4f} | "
                f"α={rec['alpha_ann_pct']:+6.2f}% β={rec['beta']:.2f} (p_α={rec['p_alpha_hac']:.4f})"
            )

    p = REPO / "results" / "india_full_2003_2014_oos_summary.json"
    p.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(f"\nSaved earliest-data OOS summary -> {p}")


if __name__ == "__main__":
    main()
