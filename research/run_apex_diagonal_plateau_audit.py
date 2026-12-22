"""
Project APEX-DIAGONAL — Frozen-Pod Portfolio Construction & Real Zerodha Free-Cash MTF Plateau Audit.

STRICT ANTI-OVERFITTING GOVERNANCE:
  - ZERO edits to any pod's internal parameters (Pod 1, Pod 2, Pod 3, DIAG_5A, DIAG_5C all 100% FROZEN).
  - NO grid search! Evaluates ONLY 4 pre-registered, textbook allocation structures:
      1. BASELINE_100_CORE   : 70.0% Pod 1 / 30.0% Pod 2 /  0.0% DIAG
      2. GROWTH_80_20        : 56.0% Pod 1 / 24.0% Pod 2 / 20.0% DIAG
      3. BALANCED_75_25      : 52.5% Pod 1 / 22.5% Pod 2 / 25.0% DIAG
      4. CAUSAL_INV_VOL_RP   : Monthly backward-looking 60d inverse-vol across {Pod 1, Pod 2, DIAG}
  - Evaluates BOTH graduated diagonal sleeves:
      * DIAG_5A : Pure Domestic Gold-INR (GOLDBEES > SMA126, else LIQUIDBEES — zero RBI cap risk)
      * DIAG_5C : Dual INR-Hedge Pure iNAV (50% GOLDBEES + 50% ^NDX*USDINR > SMA126, else LIQUIDBEES)
  - Evaluates BOTH Pod 3 risk-tolerance tiers (1.0x conservative vs 1.5x frozen standard) under the
    EXACT Zerodha Free-Cash MTF State Machine (`evaluate_pod3_ind_on_rip`, 20% NIFTYBEES / 26.5%
    BANKBEES cash margin, 10% RMS buffer, <= 2.50x combined cap, ₹40 RT brokerage + 0.04%/night
    funded interest + 5 bps RT ETF spread) on actual executable Kite 5m ETF bars (15:20 -> 09:20 IST).
  - Explicitly accounts for real free cash from BOTH Pod 2 idle days AND DIAG_5 idle days (conservative:
    assumes 0% free cash from Pod 1 so free cash is never overstated).
  - Verifies 0.00e+00 causality drift for the Causal Inverse-Vol Risk Parity allocator.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yfinance as yf

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from research.run_apex_diagonal_round1 import (
    CORE_DAILY,
    DP_CHARGE_INR,
    ETF_ONE_WAY_COST,
    KITE_DAILY,
    RF_DAILY,
    START_CAPITAL_INR,
    _monthly_rebalance_mask,
    block_bootstrap_p_beat,
    calc_metrics,
)
from research.run_apex_diagonal_round2_macro_inav import make_ew_tsmom
from src.apex_india_3l_shadow import default_zerodha_mtf_snapshot, evaluate_pod3_ind_on_rip

CACHE_5M = REPO / "data" / "nse_cache" / "kite_etfs_nb_bb_5m_2021_2026.parquet"
OUT_CSV = REPO / "results" / "apex_diagonal_plateau_audit.csv"

MTF_BROK_RT_INR = 40.0
MTF_DAILY_RATE = 0.0004
ETF_POD3_SPREAD_RT = 0.0005


def simulate_next_close_etf_with_cash(
    close_df: pd.DataFrame,
    target_w_fn,
    one_way_cost: float = ETF_ONE_WAY_COST,
    dp_inr: float = DP_CHARGE_INR,
    start_cap_inr: float = START_CAPITAL_INR,
) -> tuple[pd.Series, pd.Series]:
    """Returns (daily_returns, daily_idle_cash_weight) with strict NEXT_CLOSE execution."""
    raw_w = target_w_fn(close_df).fillna(0.0)
    cal = close_df.index
    syms = list(raw_w.columns)
    ret_mat = close_df[syms].pct_change(fill_method=None).fillna(0.0).values
    w_sig = raw_w.values

    n = len(cal)
    w_held = np.zeros(len(syms), dtype=np.float64)
    eq = float(start_cap_inr)
    daily_r = np.zeros(n, dtype=np.float64)
    cash_w_arr = np.ones(n, dtype=np.float64)

    for i in range(1, n):
        cash_w = max(0.0, 1.0 - float(w_held.sum()))
        r_gross = float(np.dot(w_held, ret_mat[i])) + cash_w * RF_DAILY

        w_new = w_sig[i - 1]
        dw = w_new - w_held
        to = float(np.abs(dw).sum())
        n_sells = int((dw < -1e-6).sum())
        cost = to * one_way_cost + (n_sells * dp_inr) / max(eq, 25_000.0)

        r_net = (1.0 + r_gross) * (1.0 - cost) - 1.0
        daily_r[i] = r_net
        eq *= (1.0 + r_net)
        w_held = w_new.copy()
        # End-of-day idle cash weight available at 15:20 IST for overnight MTF
        cash_w_arr[i] = max(0.0, 1.0 - float(w_held.sum()))

    return pd.Series(daily_r, index=cal), pd.Series(cash_w_arr, index=cal)


def compute_causal_inv_vol_weights(
    r_p1: pd.Series,
    r_p2: pd.Series,
    r_diag: pd.Series,
    vol_lb: int = 60,
) -> pd.DataFrame:
    """Strictly causal monthly 60d inverse-vol risk parity weights across {Pod 1, Pod 2, DIAG}."""
    df = pd.concat([r_p1.rename("p1"), r_p2.rename("p2"), r_diag.rename("diag")], axis=1).fillna(0.0)
    # Shift(1) so day t weights only use returns <= t-1
    vol = df.rolling(vol_lb, min_periods=30).std().shift(1) * np.sqrt(252.0)
    m_chg = _monthly_rebalance_mask(df.index)
    w_df = pd.DataFrame(0.0, index=df.index, columns=["p1", "p2", "diag"])
    cur = np.array([1.0 / 3.0, 1.0 / 3.0, 1.0 / 3.0], dtype=np.float64)

    for i in range(len(df)):
        if m_chg[i] or i == 0:
            v = vol.iloc[i].values
            if np.all(np.isfinite(v)):
                iv = 1.0 / np.clip(v, 0.05, 1.00)
                cur = iv / iv.sum()
        w_df.iloc[i] = cur
    return w_df


def run_pod3_free_cash_mtf(
    r_base: pd.Series,
    free_cash_frac: pd.Series,
    k5m: pd.DataFrame,
    overlay_x: float,
    start_date: str = "2021-01-01",
) -> tuple[pd.Series, dict[str, int]]:
    """Apply exact Zerodha Free-Cash MTF State Machine for Frozen 09:20 Pod 3 on executable Kite 5m ETFs."""
    r_sub = r_base.loc[start_date:].copy()
    fc_sub = free_cash_frac.reindex(r_sub.index).fillna(0.0)

    p_o920 = k5m[k5m["hhmm"] == "09:20"].pivot(index="date", columns="symbol", values="open").sort_index()
    p_c920 = k5m[k5m["hhmm"] == "09:20"].pivot(index="date", columns="symbol", values="close").sort_index()
    p_c1520 = k5m[k5m["hhmm"] == "15:20"].pivot(index="date", columns="symbol", values="close").sort_index()

    cal = r_sub.index
    n_id = (p_c1520["NIFTY50"] / p_o920["NIFTY50"] - 1.0).reindex(cal)
    b_id = (p_c1520["BANKNIFTY"] / p_o920["BANKNIFTY"] - 1.0).reindex(cal)

    # Next-session 09:20 exit return (aligned to entry date t)
    nb_on = (p_c920["NIFTYBEES"].shift(-1) / p_c1520["NIFTYBEES"] - 1.0).reindex(cal)
    bb_on = (p_c920["BANKBEES"].shift(-1) / p_c1520["BANKBEES"] - 1.0).reindex(cal)

    snap = default_zerodha_mtf_snapshot()
    eq = float(START_CAPITAL_INR)
    out_r = np.zeros(len(cal), dtype=np.float64)
    stats = {"triggered": 0, "executed": 0, "rejected": 0, "scaled": 0}

    for i in range(len(cal)):
        rb = float(r_sub.iloc[i])
        r_p3 = 0.0
        ni = n_id.iloc[i]
        bi = b_id.iloc[i]
        if pd.notna(ni) and pd.notna(bi):
            fc_w = float(np.clip(fc_sub.iloc[i], 0.0, 1.0))
            free_cash_inr = eq * fc_w
            core_inv_inr = eq * (1.0 - fc_w)
            res = evaluate_pod3_ind_on_rip(
                float(ni),
                float(bi),
                free_cash_inr=free_cash_inr,
                core_invested_inr=core_inv_inr,
                capital_inr=eq,
                overlay_x=overlay_x,
                mtf_snapshot=snap,
            )
            if res["nifty_triggered"] or res["banknifty_triggered"]:
                stats["triggered"] += 1
                if res["total_overlay_notional_inr"] > 0.0:
                    stats["executed"] += 1
                    if res["scale_factor"] < 0.9999:
                        stats["scaled"] += 1
                    n_not = float(res["niftybees_notional_inr"])
                    b_not = float(res["bankbees_notional_inr"])
                    mgn_used = float(res["mtf_cash_margin_required_inr"])
                    tot_not = n_not + b_not
                    funded = max(0.0, tot_not - mgn_used)
                    n_legs = int(n_not > 0) + int(b_not > 0)

                    pnl = 0.0
                    if n_not > 0 and pd.notna(nb_on.iloc[i]):
                        pnl += n_not * float(nb_on.iloc[i])
                    if b_not > 0 and pd.notna(bb_on.iloc[i]):
                        pnl += b_not * float(bb_on.iloc[i])
                    cost_inr = tot_not * ETF_POD3_SPREAD_RT + funded * MTF_DAILY_RATE + n_legs * MTF_BROK_RT_INR
                    r_p3 = (pnl - cost_inr) / max(eq, 50_000.0)
                else:
                    stats["rejected"] += 1

        r_tot = rb + r_p3
        out_r[i] = r_tot
        eq *= (1.0 + r_tot)

    return pd.Series(out_r, index=cal), stats


def main() -> None:
    raw = pd.read_parquet(KITE_DAILY)
    close_df = raw.pivot(index="date", columns="symbol", values="close").sort_index()
    ndx = yf.download("^NDX", start="2015-01-01", end="2026-12-31", progress=False, auto_adjust=False, threads=False)["Close"].squeeze()
    fx = yf.download("INR=X", start="2015-01-01", end="2026-12-31", progress=False, auto_adjust=False, threads=False)["Close"].squeeze()
    close_df["NDX_INR_INAV"] = (ndx * fx).reindex(close_df.index).ffill()

    core_df = pd.read_csv(CORE_DAILY, parse_dates=[0], index_col=0)
    first_active = core_df.index[core_df["pod1"].ne(0.0)][0]
    cal = core_df.loc[first_active:].index
    r_p1 = core_df.loc[cal, "pod1"]
    r_p2 = core_df.loc[cal, "pod2"]
    r_core_canon = core_df.loc[cal, "core_70_30"]
    r_uni_canon = core_df.loc["2021-01-01":, "unified_frozen_0920"]

    # Deterministic Pod 2 SIP window [T-2, T+5] idle-cash weight
    ym = cal.to_period("M")
    td_in_m = cal.to_series().groupby(ym).cumcount() + 1
    td_from_end = cal.to_series().groupby(ym).cumcount(ascending=False)
    p2_cash_w = pd.Series(np.where((td_from_end <= 1) | (td_in_m <= 5), 0.0, 1.0), index=cal)

    k5m = pd.read_parquet(CACHE_5M)

    # Pre-compute both graduated diagonal sleeves (strict NEXT_CLOSE + idle cash weight)
    diag_map = {}
    for dname, assets in [("DIAG_5A_GOLD", ["GOLDBEES"]), ("DIAG_5C_GOLD_NDX", ["GOLDBEES", "NDX_INR_INAV"])]:
        rd, cw = simulate_next_close_etf_with_cash(close_df, make_ew_tsmom(assets))
        diag_map[dname] = (rd.reindex(cal).fillna(0.0), cw.reindex(cal).fillna(1.0))

    # Causality check on Causal Inv-Vol RP
    w_rp_orig = compute_causal_inv_vol_weights(r_p1, r_p2, diag_map["DIAG_5A_GOLD"][0])
    r_p1_pert = r_p1.copy()
    r_p1_pert.loc["2022-01-01":] = r_p1_pert.loc["2022-01-01":] * 2.5
    w_rp_pert = compute_causal_inv_vol_weights(r_p1_pert, r_p2, diag_map["DIAG_5A_GOLD"][0])
    rp_drift = float((w_rp_orig.loc[:"2021-12-31"] - w_rp_pert.loc[:"2021-12-31"]).abs().max().max())
    print(f"CAUSAL_INV_VOL_RP Causality Perturbation Drift: {rp_drift:.2e} (PASS={rp_drift == 0.0})")

    # Build baseline Pod 3 (1.5x) on this exact cash-MTF simulator for apples-to-apples comparison
    base_fc_w = 0.30 * p2_cash_w
    r_base_u15, base_st15 = run_pod3_free_cash_mtf(r_core_canon, base_fc_w, k5m, overlay_x=1.50)
    print(
        f"Sanity Check — Canonical Unified 6y: {calc_metrics(r_uni_canon)['cagr']}% CAGR | "
        f"Conservative P1-0%-cash Unified 6y: {calc_metrics(r_base_u15)['cagr']}% CAGR (exec={base_st15['executed']}/{base_st15['triggered']})"
    )

    rows = []
    # First add canonical baseline at 1.0x and 1.5x
    for p3_x in (1.0, 1.5):
        r_u, st = run_pod3_free_cash_mtf(r_core_canon, base_fc_w, k5m, overlay_x=p3_x)
        m10 = calc_metrics(r_core_canon)
        m6 = calc_metrics(r_u)
        r1819 = float(((1.0 + r_core_canon.loc["2018-01-01":"2019-12-31"]).prod() - 1.0) * 100.0)
        r2026 = float(((1.0 + r_u.loc["2026-01-01":]).prod() - 1.0) * 100.0)
        mult6 = float((1.0 + r_u).prod())
        rows.append({
            "diag_sleeve": "NONE",
            "allocation": "1_BASELINE_100_CORE",
            "pod3_x": p3_x,
            "core10y_cagr%": m10["cagr"],
            "core10y_exSh": m10["sh_ex"],
            "core10y_mdd%": m10["mdd"],
            "ret_1819%": round(r1819, 2),
            "uni6y_cagr%": m6["cagr"],
            "uni6y_vol%": m6["vol"],
            "uni6y_exSh": m6["sh_ex"],
            "uni6y_rawSh": m6["sh_raw"],
            "uni6y_mdd%": m6["mdd"],
            "uni6y_calmar": m6["calmar"],
            "ret_2026%": round(r2026, 2),
            "3L_to_6y_L": round(3.0 * mult6, 2),
            "p3_exec": f"{st['executed']}/{st['triggered']}",
            "p_beat_10y%": 50.0,
            "p_beat_6y%": 50.0,
        })

    for dname, (r_diag, d_cash_w) in diag_map.items():
        w_rp = compute_causal_inv_vol_weights(r_p1, r_p2, r_diag)
        configs = [
            ("2_GROWTH_80_20", 0.56, 0.24, 0.20, None),
            ("3_BALANCED_75_25", 0.525, 0.225, 0.25, None),
            ("4_CAUSAL_INV_VOL_RP", None, None, None, w_rp),
        ]
        for cname, w1, w2, wd, wdf in configs:
            if wdf is None:
                r_comb = w1 * r_p1 + w2 * r_p2 + wd * r_diag
                fc_w = w2 * p2_cash_w + wd * d_cash_w
            else:
                r_comb = wdf["p1"] * r_p1 + wdf["p2"] * r_p2 + wdf["diag"] * r_diag
                fc_w = wdf["p2"] * p2_cash_w + wdf["diag"] * d_cash_w

            m10 = calc_metrics(r_comb)
            r1819 = float(((1.0 + r_comb.loc["2018-01-01":"2019-12-31"]).prod() - 1.0) * 100.0)
            p10 = block_bootstrap_p_beat(r_comb, r_core_canon)

            for p3_x in (1.0, 1.5):
                r_u, st = run_pod3_free_cash_mtf(r_comb, fc_w, k5m, overlay_x=p3_x)
                m6 = calc_metrics(r_u)
                r2026 = float(((1.0 + r_u.loc["2026-01-01":]).prod() - 1.0) * 100.0)
                mult6 = float((1.0 + r_u).prod())
                # Compare against same-tier baseline (1.5x vs 1.5x, 1.0x vs 1.0x)
                r_ref = r_base_u15 if p3_x == 1.5 else run_pod3_free_cash_mtf(r_core_canon, base_fc_w, k5m, overlay_x=1.0)[0]
                p6 = block_bootstrap_p_beat(r_u, r_ref)
                rows.append({
                    "diag_sleeve": dname,
                    "allocation": cname,
                    "pod3_x": p3_x,
                    "core10y_cagr%": m10["cagr"],
                    "core10y_exSh": m10["sh_ex"],
                    "core10y_mdd%": m10["mdd"],
                    "ret_1819%": round(r1819, 2),
                    "uni6y_cagr%": m6["cagr"],
                    "uni6y_vol%": m6["vol"],
                    "uni6y_exSh": m6["sh_ex"],
                    "uni6y_rawSh": m6["sh_raw"],
                    "uni6y_mdd%": m6["mdd"],
                    "uni6y_calmar": m6["calmar"],
                    "ret_2026%": round(r2026, 2),
                    "3L_to_6y_L": round(3.0 * mult6, 2),
                    "p3_exec": f"{st['executed']}/{st['triggered']}",
                    "p_beat_10y%": p10,
                    "p_beat_6y%": p6,
                })

    out = pd.DataFrame(rows)
    out.to_csv(OUT_CSV, index=False)
    pd.set_option("display.max_columns", 30)
    pd.set_option("display.width", 260)
    print("\n=== FROZEN-POD PORTFOLIO CONSTRUCTION & REAL ZERODHA FREE-CASH MTF PLATEAU AUDIT ===")
    print(out.to_string(index=False))
    print(f"\nSaved -> {OUT_CSV}")


if __name__ == "__main__":
    main()
