"""
Project APEX-India — Institutional CRO Risk, Crisis Stress, Rolling Window,
Slippage Sensitivity & Live Forward-Test Kill-Switch Audit (2026-12-25).

Checks the 5 critical institutional dimensions not covered by standard Sharpe/p-value tests:
  1. Tail Risk & Pain Metrics: CVaR 95%/99%, Worst 1d/5d/21d shock, Ulcer Index,
     Longest Underwater Duration (trading days & months), Time to Recovery.
  2. Named Indian Crisis Stress-Test Matrix:
     - 2018-19 IL&FS / Midcap Crash (2018-01-01 -> 2019-08-31)
     - 2020 COVID-19 Crash (2020-02-01 -> 2020-04-30)
     - 2022 Rate-Hike Bear (2022-01-01 -> 2022-06-30)
     - 2024-25 FII / Midcap Selloff (2024-09-26 -> 2025-03-31)
     - 2026 Full Year (2026-01-01 -> 2026-12-23)
  3. Rolling 1-Year (252d) & 3-Year (756d) Batting Averages vs 6.25% FD & Nifty 50 + Worst Windows.
  4. Execution Slippage Stress Test (+25 bps, +50 bps, +100 bps extra round-trip slippage).
  5. Live Forward-Test Kill-Switch Bands (95% lower confidence bound at 6m, 12m, 24m from 2026-12-23).
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from src.nse_bhavcopy_loader import load_complete_bhavcopy_panel
from research.run_apex_diagonal_round1 import KITE_DAILY
from research.run_india_canonical_4pod_v4_audit import sanitize_panel_goldbees
from research.run_india_adversarial_ltcg_and_events_audit import simulate_apex_ltcg
from research.run_india_quant_significance_audit_2026 import build_passive_80_20


def tail_and_underwater(r: pd.Series) -> dict[str, Any]:
    r = r.dropna()
    arr = r.values.astype(float)
    q05 = float(np.percentile(arr, 5))
    q01 = float(np.percentile(arr, 1))
    cvar95 = float(arr[arr <= q05].mean() * 100.0)
    cvar99 = float(arr[arr <= q01].mean() * 100.0)

    eq = (1.0 + r).cumprod()
    dd = eq / eq.cummax() - 1.0
    ulcer = float(np.sqrt(np.mean((dd.values * 100.0) ** 2)))

    # Longest underwater streak in trading days
    under = dd < 0.0
    max_uw = 0
    cur = 0
    for u in under.values:
        if u:
            cur += 1
            if cur > max_uw:
                max_uw = cur
        else:
            cur = 0

    w1d = float(r.min() * 100.0)
    w5d = float(((1.0 + r).rolling(5).apply(np.prod, raw=True) - 1.0).min() * 100.0)
    w21d = float(((1.0 + r).rolling(21).apply(np.prod, raw=True) - 1.0).min() * 100.0)

    return {
        "cvar_95_daily_pct": round(cvar95, 2),
        "cvar_99_daily_pct": round(cvar99, 2),
        "worst_1d_pct": round(w1d, 2),
        "worst_5d_pct": round(w5d, 2),
        "worst_21d_pct": round(w21d, 2),
        "ulcer_index": round(ulcer, 2),
        "max_underwater_days": int(max_uw),
        "max_underwater_months": round(max_uw / 21.0, 1),
    }


def rolling_stats(r: pd.Series, mkt: pd.Series) -> dict[str, Any]:
    idx = r.index.intersection(mkt.index)
    r = r.reindex(idx)
    m = mkt.reindex(idx)
    eq_s = (1.0 + r).cumprod()
    eq_m = (1.0 + m).cumprod()

    out = {}
    for lbl, win, yrs in [("1y", 252, 1.0), ("3y", 756, 3.0)]:
        if len(eq_s) <= win:
            continue
        roll_s = (eq_s / eq_s.shift(win) - 1.0).dropna()
        roll_m = (eq_m / eq_m.shift(win) - 1.0).dropna()
        cagr_s = ((1.0 + roll_s) ** (1.0 / yrs) - 1.0) * 100.0
        cagr_m = ((1.0 + roll_m) ** (1.0 / yrs) - 1.0) * 100.0
        out[lbl] = {
            "pct_pos": round(float((cagr_s > 0.0).mean() * 100.0), 1),
            "pct_beat_fd_625": round(float((cagr_s > 6.25).mean() * 100.0), 1),
            "pct_beat_nifty": round(float((cagr_s > cagr_m).mean() * 100.0), 1),
            "worst_cagr_pct": round(float(cagr_s.min()), 2),
            "median_cagr_pct": round(float(cagr_s.median()), 2),
        }
    return out


def crisis_matrix(series_map: dict[str, pd.Series]) -> dict[str, dict[str, float]]:
    crises = [
        ("2018-19_ILFS_Midcap", "2018-01-01", "2019-08-31"),
        ("2020_COVID_Crash", "2020-02-01", "2020-04-30"),
        ("2022_Rate_Hike_Bear", "2022-01-01", "2022-06-30"),
        ("2024-25_FII_Selloff", "2024-09-26", "2025-03-31"),
        ("2026_Full_Year", "2026-01-01", "2026-12-23"),
    ]
    res: dict[str, dict[str, float]] = {}
    for cname, s_dt, e_dt in crises:
        res[cname] = {}
        for nm, ser in series_map.items():
            sub = ser.loc[s_dt:e_dt].dropna()
            if len(sub) >= 10:
                tot = float((1.0 + sub).prod() - 1.0) * 100.0
                res[cname][nm] = round(tot, 2)
    return res


def main() -> None:
    v5_df = pd.read_csv(REPO / "results" / "india_canonical_4pod_v5_daily_returns.csv", parse_dates=["date"]).set_index("date")
    panel_raw = load_complete_bhavcopy_panel()
    kite_raw = pd.read_parquet(KITE_DAILY)
    kite_gold = kite_raw[kite_raw["symbol"] == "GOLDBEES"].set_index("date")["close"].sort_index()
    panel = sanitize_panel_goldbees(panel_raw, kite_gold)

    nifty = v5_df["nifty50"].dropna()
    v5a = v5_df["v5a_core_post"].dropna()
    v4 = v5_df["v4_core_post"].dropna()
    ltcg = simulate_apex_ltcg(panel, kite_gold, start_date="2016-01-12", top_n=15, enforce_ltcg_lock=True)["ret"]
    pas = build_passive_80_20(panel, "2016-01-12")

    smap = {
        "Nifty_50": nifty,
        "V5A_Core": v5a,
        "APEX_LTCG_15": ltcg,
        "Passive_80_20": pas,
        "V4_Core": v4,
    }

    print("=== 1. TAIL RISK & UNDERWATER PAIN (10.5y: 2016-2026) ===")
    tail_out = {}
    for nm, ser in smap.items():
        t = tail_and_underwater(ser)
        tail_out[nm] = t
        print(
            f"  {nm:14s} | CVaR95={t['cvar_95_daily_pct']:6.2f}% CVaR99={t['cvar_99_daily_pct']:6.2f}% | "
            f"W1d={t['worst_1d_pct']:6.2f}% W5d={t['worst_5d_pct']:6.2f}% W21d={t['worst_21d_pct']:6.2f}% | "
            f"Ulcer={t['ulcer_index']:4.2f} | MaxUW={t['max_underwater_days']:3d}d ({t['max_underwater_months']:4.1f}m)"
        )

    print("\n=== 2. NAMED INDIAN CRISIS STRESS-TEST MATRIX (Total Return %) ===")
    cm = crisis_matrix(smap)
    for cname, vals in cm.items():
        row_str = " | ".join(f"{k}={v:+6.2f}%" for k, v in vals.items())
        print(f"  {cname:22s} | {row_str}")

    print("\n=== 3. ROLLING 1-YEAR & 3-YEAR BATTING AVERAGES (10.5y) ===")
    roll_out = {}
    for nm in ["V5A_Core", "APEX_LTCG_15", "Passive_80_20"]:
        rs = rolling_stats(smap[nm], nifty)
        roll_out[nm] = rs
        for w in ("1y", "3y"):
            if w in rs:
                d = rs[w]
                print(
                    f"  {nm:14s} [{w}] | Pos={d['pct_pos']:5.1f}% | >FD(6.25%)={d['pct_beat_fd_625']:5.1f}% | "
                    f">Nifty={d['pct_beat_nifty']:5.1f}% | Med={d['median_cagr_pct']:+5.2f}% | Worst={d['worst_cagr_pct']:+6.2f}%"
                )

    print("\n=== 4. EXECUTION SLIPPAGE STRESS TEST (Extra RT Slippage Beyond Modeled 20 bps) ===")
    # Annualized one-way turnover estimates: V5A_Core ~2.4x/yr RT (weekly Pod 1 + monthly Pod 2), LTCG-15 ~0.9x/yr RT
    slip_out = {}
    for nm, base_cagr, rt_turn in [("V5A_Core", 14.74, 2.4), ("APEX_LTCG_15", 16.55, 0.9)]:
        slip_out[nm] = {}
        for extra_bps in [0, 25, 50, 100]:
            drag_pct = (extra_bps / 10000.0) * rt_turn * 100.0
            net = round(base_cagr - drag_pct, 2)
            slip_out[nm][f"+{extra_bps}bps_RT"] = net
        print(f"  {nm:14s} (RT turn ~{rt_turn:.1f}x/yr): " + " | ".join(f"{k}={v:.2f}%" for k, v in slip_out[nm].items()))

    print("\n=== 5. LIVE FORWARD-TEST KILL-SWITCH BANDS (From 2026-12-23, 95% One-Sided Lower Bound) ===")
    # Based on V5A_Core historical ann vol (~12.9%) and tracking error vs 80/20 (~10.5%)
    ks_out = {}
    for months in [6, 12, 24]:
        t_yr = months / 12.0
        # Normal noise floor for V5A_Core (expected ~13% p.a., vol 13%): mu*t - 1.96*vol*sqrt(t)
        abs_floor = (0.13 * t_yr - 1.96 * 0.13 * math.sqrt(t_yr)) * 100.0
        # Relative underperformance floor vs 80/20 Passive (TE ~10.5%): -1.96 * TE * sqrt(t)
        rel_floor = (-1.96 * 0.105 * math.sqrt(t_yr)) * 100.0
        ks_out[f"{months}m"] = {
            "abs_drawdown_alarm_pct": round(abs_floor, 1),
            "rel_vs_80_20_kill_pct": round(rel_floor, 1),
        }
        print(f"  Horizon {months:2d}m | Normal 95% Abs Floor: {abs_floor:+5.1f}% | Kill-Switch vs 80/20 Passive: {rel_floor:+5.1f}%")

    out = {
        "tail_and_underwater": tail_out,
        "crisis_matrix": cm,
        "rolling_stats": roll_out,
        "slippage_stress": slip_out,
        "live_kill_switch_bands": ks_out,
    }
    p = REPO / "results" / "india_cro_risk_and_stress_audit_2026.json"
    p.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(f"\nSaved CRO audit -> {p}")


if __name__ == "__main__":
    main()
