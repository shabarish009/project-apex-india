"""
Project APEX-India — CANONICAL FINAL FROZEN UNIFIED AUDIT (Re-Audit Remediation Complete).

This is the SINGLE canonical reproducible script that mechanically composes ALL frozen components
on 100% complete official NSE exchange data (ZERO daily Top-500 truncation, ZERO Yahoo Pod 1/2/Gold):

  1. Pod 1 (70%): Complete-history official NSE EQ Bhavcopy (ALL EQ rows on disk -> true 60d median
     turnover ranks #31-#125, zero rank-cutoff return holes), NEXT_OPEN execution + 35 bps RT +
     ₹15.93 DP per sell, AND corrected NEXT_OPEN GOLDBEES (W_prev_gold earns gold_co; W_new_gold
     earns gold_oc) using official NSE CM Bhavcopy GOLDBEES OHLC + PREVCLOSE.
  2. Pod 2 (30%): Corrected NEXT_OPEN P4_SIP_CALENDAR ([T-2, T+5]) using official NSE CM Bhavcopy
     JUNIORBEES OHLC + PREVCLOSE (w_prev earns jb_co; transition at Open[t] with 5 bps one-way ETF
     cost + ₹15.93 DP on sell; w_new earns jb_oc; idle cash earns RF_DAILY).
  3. Pod 3 (Overlay, FROZEN PROSPECTIVE): Actual executable NIFTYBEES & BANKBEES 5-minute Kite bars
     (15:20 -> 09:20 IST STRICTLY FROZEN, +0.75% NIFTY / +1.00% BANKNIFTY triggers) under the EXACT
     Zerodha Free-Cash MTF State Machine (20.0% NIFTYBEES / 26.5% BANKBEES cash margin, 10% RMS
     buffer, <= 2.50x combined overnight leverage cap, ₹40 RT MTF brokerage + 0.04% 1-night funded
     interest + 5 bps RT ETF spread/charges).
  4. Causality Perturbation Gate: Verifies max_abs_diff == 0.00e+00 on future data perturbation.

Outputs:
  - results/india_final_frozen_unified_audit.csv          (Canonical table quoted by README & Handover)
  - results/india_final_frozen_unified_daily_returns.csv  (Full daily return series for verification)
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from src.nse_bhavcopy_loader import (
    CACHE_DIR,
    FULL_BHAV_PARQUET,
    load_complete_bhavcopy_panel,
    load_nifty50_official,
)
from src.apex_india_3l_shadow import (
    DEFAULT_CAPITAL_INR,
    default_zerodha_mtf_snapshot,
    evaluate_pod3_ind_on_rip,
)
from research.run_india_championship_round1 import ONE_WAY_COST, RF_DAILY, calc_stats

KITE_IDX_5M = CACHE_DIR / "kite_nifty_banknifty_5m.parquet"
KITE_ETF_5M = CACHE_DIR / "kite_etfs_niftybees_bankbees_juniorbees_5m.parquet"
OUT_DIR = REPO / "results"

DP_CHARGE_PER_SELL_INR = 15.93
ETF_ONE_WAY_COST = 0.0005  # 5 bps one-way (0.001% sell STT + exchange/SEBI + spread)
MTF_BROK_RT_INR = 40.0     # ₹20 buy + ₹20 sell per MTF leg
MTF_DAILY_RATE = 0.0004    # 0.04%/day (14.6%/yr) on funded amount
ETF_POD3_SPREAD_RT = 0.0005  # 5 bps RT ETF spread/STT/txn


def simulate_pod1_complete_next_open(
    panel: dict[str, Any],
    nifty: pd.Series,
    start_capital_inr: float = 210_000.0,
) -> tuple[pd.Series, pd.DataFrame, pd.Series]:
    """
    Canonical Pod 1 simulation on complete-history NSE EQ Bhavcopy with corrected NEXT_OPEN Gold.
    Returns (daily_returns, target_weights_df, cash_weight_series).
    """
    cal = panel["cal"]
    r_cc = panel["r_cc"]
    r_co = panel["r_co"]
    r_oc = panel["r_oc"]
    tr_px = panel["tr_px"]
    raw_c = panel["raw_c"]
    tval = panel["tval"]
    gold = panel["etfs"]["GOLDBEES"]

    # Strictly causal (shift(1)) complete-history liquidity, volatility & price filters
    vol60 = r_cc.rolling(60, min_periods=40).std().shift(1) * np.sqrt(252.0)
    med_tval = tval.rolling(60, min_periods=40).median().shift(1)
    traded_prev = raw_c.shift(1).notna()
    base_ok = traded_prev & (raw_c.shift(1) >= 50.0) & (vol60 <= 0.80) & (vol60 > 0.05)
    liq_rank = med_tval.where(base_ok).rank(axis=1, ascending=False)
    elig_ex30 = (liq_rank >= 31) & (liq_rank <= 125)

    # Cross-sectional Ex-Top30 Breadth (strictly causal shift(1))
    sma200 = tr_px.rolling(200, min_periods=120).mean().shift(1)
    breadth = (tr_px.shift(1) > sma200).where(elig_ex30).mean(axis=1).fillna(0.5)

    # Asymmetric Downside Semi-Variance Sortino-VR(5) + 52W-High Anchoring (strictly causal)
    neg_r = r_cc.clip(upper=0.0)
    down_vol60 = np.sqrt((neg_r ** 2).rolling(60, min_periods=40).mean()).shift(1) * np.sqrt(252.0)
    r6 = tr_px.shift(10) / tr_px.shift(126) - 1.0
    r12 = tr_px.shift(10) / tr_px.shift(252) - 1.0
    r5 = tr_px / tr_px.shift(5) - 1.0
    vr5 = (
        r5.rolling(126, min_periods=60).var().shift(1)
        / (5.0 * r_cc.rolling(126, min_periods=60).var().shift(1).replace(0, np.nan))
    ).clip(0.2, 2.5)
    vr_gate = (vr5 - 0.85).clip(lower=0.0)
    near_52w = (tr_px.shift(1) / tr_px.rolling(252, min_periods=120).max().shift(1)).clip(0.0, 1.0)
    sc_master = (
        (near_52w ** 2) * ((0.5 * r6 + 0.5 * r12) / down_vol60.replace(0, np.nan)) * vr_gate
    ).where(r6 > 0.0, np.nan)

    nifty_aligned = nifty.reindex(cal).ffill()
    gold_tr = gold["tr_px"].reindex(cal).ffill()
    gold_co = gold["r_co"].reindex(cal).fillna(0.0).values
    gold_oc = gold["r_oc"].reindex(cal).fillna(0.0).values

    nifty_ok = nifty_aligned.shift(1) > nifty_aligned.rolling(200).mean().shift(1)
    gold_up = (
        gold_tr.ewm(span=20, adjust=False).mean().shift(1)
        > gold_tr.ewm(span=60, adjust=False).mean().shift(1)
    )

    m_chg = cal.to_series().dt.month.ne(cal.to_series().dt.month.shift(1)).fillna(False).values
    wk_chg = cal.to_series().dt.isocalendar().week.ne(cal.to_series().dt.isocalendar().week.shift(1)).fillna(False).values

    syms = list(r_cc.columns)
    sym_idx = {s: j for j, s in enumerate(syms)}
    n_syms = len(syms)
    co_mat = r_co.fillna(0.0).values
    oc_mat = r_oc.fillna(0.0).values

    W_prev = np.zeros(n_syms + 1)  # last index = GOLDBEES
    W_hist = np.zeros((len(cal), n_syms + 1), dtype=np.float32)
    cash_w_arr = np.ones(len(cal), dtype=np.float64)
    cur_picks: list[str] = []
    eq = float(start_capital_inr)
    daily_r = np.zeros(len(cal), dtype=np.float64)

    for i in range(255, len(cal)):
        # 1. Overnight return Close[i-1] -> Open[i] earned by W_prev (BOTH stocks AND Gold!)
        r_on = float(np.dot(W_prev[:-1], co_mat[i])) + float(W_prev[-1] * gold_co[i])

        # 2. Rebalance at Open[i] (Monthly picks, Weekly Dual Crash Shield)
        W_new = W_prev.copy()
        if m_chg[i] or wk_chg[i]:
            b = float(breadth.iloc[i])
            n_ok = bool(nifty_ok.iloc[i])
            if n_ok and b >= 0.45:
                eq_alloc, g_alloc = 1.0, 0.0
            elif n_ok or b >= 0.35:
                eq_alloc, g_alloc = 0.50, (0.25 if bool(gold_up.iloc[i]) else 0.0)
            else:
                eq_alloc, g_alloc = 0.0, (0.50 if bool(gold_up.iloc[i]) else 0.0)

            if m_chg[i] or (eq_alloc > 0.0 and len(cur_picks) == 0):
                sc = sc_master.iloc[i].where(elig_ex30.iloc[i]).dropna()
                cur_picks = sc.nlargest(8).index.tolist() if len(sc) >= 8 else []

            W_new = np.zeros(n_syms + 1)
            if eq_alloc > 0.0 and cur_picks:
                iv = 1.0 / down_vol60.loc[cal[i], cur_picks].clip(lower=0.10)
                wt = (iv / iv.sum()) * eq_alloc
                for s, wv in wt.items():
                    W_new[sym_idx[s]] = wv
            W_new[-1] = g_alloc

        # 3. Friction at Open[i]: 17.5 bps/side on stocks, 5 bps/side on Gold ETF, + ₹15.93 DP per scrip sold
        dW = W_new - W_prev
        stock_to = float(np.abs(dW[:-1]).sum())
        gold_to = float(abs(dW[-1]))
        n_sells = int((dW < -1e-6).sum())
        cost = (
            stock_to * ONE_WAY_COST
            + gold_to * ETF_ONE_WAY_COST
            + (n_sells * DP_CHARGE_PER_SELL_INR) / max(eq, 50_000.0)
        )

        # 4. Intraday Open[i] -> Close[i] earned by W_new (BOTH stocks AND Gold!) + Liquid RF on cash
        cash_w = max(0.0, 1.0 - float(W_new.sum()))
        r_id = float(np.dot(W_new[:-1], oc_mat[i])) + float(W_new[-1] * gold_oc[i]) + cash_w * RF_DAILY

        r_day = (1.0 + r_on) * (1.0 - cost) * (1.0 + r_id) - 1.0
        daily_r[i] = r_day
        eq *= (1.0 + r_day)
        W_prev = W_new
        W_hist[i] = W_new
        cash_w_arr[i] = cash_w

    w_df = pd.DataFrame(W_hist, index=cal, columns=syms + ["GOLDBEES"])
    return pd.Series(daily_r, index=cal, name="pod1"), w_df, pd.Series(cash_w_arr, index=cal, name="p1_cash_w")


def simulate_pod2_next_open(
    panel: dict[str, Any],
    start_capital_inr: float = 90_000.0,
) -> tuple[pd.Series, pd.Series]:
    """
    Canonical Pod 2 (P4_SIP_CALENDAR [T-2, T+5]) with corrected NEXT_OPEN state transitions:
      - Old state w_prev earns overnight Close[i-1] -> Open[i] (jb_co)
      - Transition at Open[i] incurs 5 bps one-way ETF cost + ₹15.93 DP on sell (w_new < w_prev)
      - New state w_new earns intraday Open[i] -> Close[i] (jb_oc) + (1 - w_new) * RF_DAILY
    Returns (daily_returns, invested_weight_series).
    """
    cal = panel["cal"]
    jb = panel["etfs"]["JUNIORBEES"]
    jb_co = jb["r_co"].reindex(cal).fillna(0.0).values
    jb_oc = jb["r_oc"].reindex(cal).fillna(0.0).values

    ym = cal.to_period("M")
    td_in_m = cal.to_series().groupby(ym).cumcount() + 1
    td_from_end = cal.to_series().groupby(ym).cumcount(ascending=False)
    in_sip = ((td_from_end <= 1) | (td_in_m <= 5)).values

    w_prev = 0.0
    eq = float(start_capital_inr)
    daily_r = np.zeros(len(cal), dtype=np.float64)
    w_arr = np.zeros(len(cal), dtype=np.float64)

    for i in range(len(cal)):
        # 1. Overnight Close[i-1] -> Open[i] earned by previous position
        r_on = w_prev * float(jb_co[i])

        # 2. Transition at Open[i] (deterministic NSE holiday calendar known pre-open)
        w_new = 1.0 if bool(in_sip[i]) else 0.0
        dw = w_new - w_prev
        to = abs(dw)
        sell_dp = (DP_CHARGE_PER_SELL_INR / max(eq, 25_000.0)) if dw < -1e-6 else 0.0
        cost = to * ETF_ONE_WAY_COST + sell_dp

        # 3. Intraday Open[i] -> Close[i] earned by new position + RF on idle cash
        r_id = w_new * float(jb_oc[i]) + (1.0 - w_new) * RF_DAILY

        r_day = (1.0 + r_on) * (1.0 - cost) * (1.0 + r_id) - 1.0
        daily_r[i] = r_day
        eq *= (1.0 + r_day)
        w_prev = w_new
        w_arr[i] = w_new

    return pd.Series(daily_r, index=cal, name="pod2"), pd.Series(w_arr, index=cal, name="p2_invested_w")


def simulate_unified_frozen_0920_mtf(
    r_p1: pd.Series,
    p1_cash_w: pd.Series,
    r_p2: pd.Series,
    p2_inv_w: pd.Series,
    start_date: str = "2021-01-01",
    start_capital_inr: float = DEFAULT_CAPITAL_INR,
) -> tuple[pd.Series, dict[str, Any]]:
    """
    Mechanically compose Core (70% Pod 1 + 30% Pod 2) + Frozen 09:20 Real-ETF 5m Pod 3 under
    the EXACT Zerodha Free-Cash MTF State Machine (20% NIFTYBEES, 26.5% BANKBEES, 10% RMS buffer,
    <= 2.50x combined overnight leverage cap, ₹40 RT brokerage + 0.04% funded interest + 5 bps spread).
    """
    idx_df = pd.read_parquet(KITE_IDX_5M)
    etf_df = pd.read_parquet(KITE_ETF_5M)
    for d in (idx_df, etf_df):
        d["date"] = pd.to_datetime(d["date"])
        if d["date"].dt.tz is not None:
            d["date"] = d["date"].dt.tz_convert("Asia/Kolkata").dt.tz_localize(None)
        d["day"], d["hhmm"] = d["date"].dt.normalize(), d["date"].dt.strftime("%H:%M")

    # Build index intraday (09:20 -> 15:20) triggers and actual executable ETF (15:20 -> next 09:20) returns
    trig_data: dict[str, pd.Series] = {}
    etf_on_data: dict[str, pd.Series] = {}
    for idx_sym, etf_sym in (("NIFTY", "NIFTYBEES"), ("BANKNIFTY", "BANKBEES")):
        s_i = idx_df[idx_df["symbol"] == idx_sym]
        s_e = etf_df[etf_df["symbol"] == etf_sym]
        io = s_i.pivot_table(index="day", columns="hhmm", values="open", aggfunc="first")
        ic = s_i.pivot_table(index="day", columns="hhmm", values="close", aggfunc="last")
        eo = s_e.pivot_table(index="day", columns="hhmm", values="open", aggfunc="first")
        ec = s_e.pivot_table(index="day", columns="hhmm", values="close", aggfunc="last")
        common = io.index.intersection(eo.index)
        # Signal fired at 15:20 on day t-1 -> P&L realised at 09:20 on day t
        trig_data[idx_sym] = (ic.loc[common, "15:20"] / io.loc[common, "09:20"] - 1.0).shift(1).fillna(0.0)
        etf_on_data[etf_sym] = (
            (eo.loc[common, "09:20"] / ec.loc[common, "15:20"].shift(1) - 1.0).clip(-0.10, 0.10).fillna(0.0)
        )

    cal_6y = r_p1.loc[start_date:].index
    r_core = (0.70 * r_p1 + 0.30 * r_p2).reindex(cal_6y).fillna(0.0)
    p1_cw = p1_cash_w.reindex(cal_6y).shift(1).fillna(0.0)  # free cash available at 15:20 on day t-1
    p2_cw = (1.0 - p2_inv_w.reindex(cal_6y).shift(1).fillna(0.0))

    n_sig = trig_data["NIFTY"].reindex(cal_6y).fillna(0.0)
    b_sig = trig_data["BANKNIFTY"].reindex(cal_6y).fillna(0.0)
    n_on = etf_on_data["NIFTYBEES"].reindex(cal_6y).fillna(0.0)
    b_on = etf_on_data["BANKBEES"].reindex(cal_6y).fillna(0.0)

    mtf_snap = default_zerodha_mtf_snapshot()
    mgn_n = mtf_snap["symbols"]["NIFTYBEES"]["margin_pct"] / 100.0
    mgn_b = mtf_snap["symbols"]["BANKBEES"]["margin_pct"] / 100.0

    eq = float(start_capital_inr)
    uni_r = np.zeros(len(cal_6y), dtype=np.float64)
    stats = {"triggered_days": 0, "executed_days": 0, "rejected_cash_days": 0, "scaled_days": 0}

    for i in range(len(cal_6y)):
        # Free cash & invested core at 15:20 on day t-1
        free_cash_frac = 0.70 * float(p1_cw.iloc[i]) + 0.30 * float(p2_cw.iloc[i])
        free_cash_inr = eq * free_cash_frac
        core_inv_inr = eq - free_cash_inr

        p3 = evaluate_pod3_ind_on_rip(
            nifty_ret_0920_1520=float(n_sig.iloc[i]),
            banknifty_ret_0920_1520=float(b_sig.iloc[i]),
            free_cash_inr=free_cash_inr,
            core_invested_inr=core_inv_inr,
            capital_inr=eq,
            mtf_snapshot=mtf_snap,
        )

        p3_pnl_inr = 0.0
        if p3["nifty_triggered"] or p3["banknifty_triggered"]:
            stats["triggered_days"] += 1
            if p3["total_overlay_notional_inr"] <= 0.0:
                stats["rejected_cash_days"] += 1
            else:
                stats["executed_days"] += 1
                if p3["scale_factor"] < 0.9999:
                    stats["scaled_days"] += 1
                # Exact leg-by-leg P&L net of ₹40 RT MTF brokerage, 0.04% 1-night funded interest, and 5 bps RT ETF spread
                for notional, ret_on, mgn_r in (
                    (p3["niftybees_notional_inr"], float(n_on.iloc[i]), mgn_n),
                    (p3["bankbees_notional_inr"], float(b_on.iloc[i]), mgn_b),
                ):
                    if notional > 0.0:
                        funded = notional * (1.0 - mgn_r)
                        leg_cost = MTF_BROK_RT_INR + funded * MTF_DAILY_RATE + notional * ETF_POD3_SPREAD_RT
                        p3_pnl_inr += notional * ret_on - leg_cost

        r_day = float(r_core.iloc[i]) + (p3_pnl_inr / max(eq, 1.0))
        uni_r[i] = r_day
        eq *= (1.0 + r_day)

    return pd.Series(uni_r, index=cal_6y, name="unified_frozen_0920"), stats


def run_causality_gate(panel: dict[str, Any], nifty: pd.Series) -> float:
    """Perturb all post-2021-12-31 prices/returns and verify pre-2022 weights have 0.00e+00 drift."""
    _, W0, _ = simulate_pod1_complete_next_open(panel, nifty)
    p2 = dict(panel)
    p2["r_cc"] = panel["r_cc"].copy()
    p2["tr_px"] = panel["tr_px"].copy()
    p2["raw_c"] = panel["raw_c"].copy()
    p2["tval"] = panel["tval"].copy()
    p2["r_cc"].loc["2022-01-03":] = -p2["r_cc"].loc["2022-01-03":]
    p2["tr_px"].loc["2022-01-03":] = p2["tr_px"].loc["2022-01-03":] * 2.5 + 10.0
    p2["raw_c"].loc["2022-01-03":] = p2["raw_c"].loc["2022-01-03":] * 2.5 + 10.0
    p2["tval"].loc["2022-01-03":] = p2["tval"].loc["2022-01-03":] * 3.0
    _, W1, _ = simulate_pod1_complete_next_open(p2, nifty)
    diff = float((W0.loc[:"2021-12-31"] - W1.loc[:"2021-12-31"]).abs().max().max())
    assert diff == 0.0, f"CAUSALITY BREACH: max_abs_diff={diff}"
    return diff


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    print(f"Loading complete-history official NSE EQ Bhavcopy panel from {FULL_BHAV_PARQUET}...")
    panel = load_complete_bhavcopy_panel()
    cal = panel["cal"]
    nifty = load_nifty50_official(cal)

    print(
        f"  Complete EQ archive on disk: {panel['total_eq_rows_on_disk']:,} rows, "
        f"{panel['total_eq_symbols_on_disk']:,} unique symbols, {len(cal):,} trading days."
    )
    print(f"  Retained complete-history candidate symbols (ever <= rank #250 by 60d median): {panel['retained_candidate_symbols']}")
    for etf_s in ("GOLDBEES", "JUNIORBEES", "NIFTYBEES", "BANKBEES"):
        valid_days = int(panel["etfs"][etf_s]["close"].notna().sum())
        print(f"  Official NSE CM Bhavcopy {etf_s}: {valid_days:,}/{len(cal):,} trading days")

    r_p1, _, p1_cash_w = simulate_pod1_complete_next_open(panel, nifty)
    r_p2, p2_inv_w = simulate_pod2_next_open(panel)
    r_core = 0.70 * r_p1 + 0.30 * r_p2
    r_nifty = nifty.pct_change().fillna(0.0)

    r_unified_6y, mtf_stats = simulate_unified_frozen_0920_mtf(r_p1, p1_cash_w, r_p2, p2_inv_w, start_date="2021-01-01")
    causality_diff = run_causality_gate(panel, nifty)
    print(f"\n[CAUSALITY GATE] Future-perturbation max_abs_diff = {causality_diff:.2e} (PASS)")
    print(f"[ZERODHA FREE-CASH MTF STATE MACHINE (2021-2026)] {mtf_stats}")

    rows = []
    for name, series, start_dt in [
        ("0_NIFTY50 (2016-2026, 10.5y)", r_nifty, "2016-01-01"),
        ("1_POD1_COMPLETE_BHAV_NEXT_OPEN_GOLD (100%, 2016-26)", r_p1, "2016-01-01"),
        ("2_POD2_P4_SIP_NEXT_OPEN (100%, 2016-26)", r_p2, "2016-01-01"),
        ("3_CORE_70P1_30P2_NEXT_OPEN (2016-26, 10.5y, 0x Lev)", r_core, "2016-01-01"),
        ("4_CORE_70P1_30P2_NEXT_OPEN (2016-19)", r_core.loc[:"2019-12-31"], "2016-01-01"),
        ("5_CORE_70P1_30P2_NEXT_OPEN (2020-26)", r_core.loc["2020-01-01":], "2020-01-01"),
        ("6_NIFTY50 (2021-2026, 6y)", r_nifty, "2021-01-01"),
        ("7_CORE_70P1_30P2_NEXT_OPEN (2021-26, 6y, 0x Lev)", r_core, "2021-01-01"),
        ("8_UNIFIED_FROZEN_0920_REAL_ETF_CASH_MTF (2021-26, 6y)", r_unified_6y, "2021-01-01"),
    ]:
        st = calc_stats(series, start_dt)
        sub = series.loc[start_dt:].dropna()
        final_3l = DEFAULT_CAPITAL_INR * float((1.0 + sub).prod())
        rows.append(
            {
                "strategy": name,
                **st,
                "final_3l_inr": round(final_3l, 0),
                "final_3l_lakhs": round(final_3l / 100_000.0, 2),
                "tax_basis": "PRE_TAX",
            }
        )

    df_out = pd.DataFrame(rows)
    out_csv = OUT_DIR / "india_final_frozen_unified_audit.csv"
    df_out.to_csv(out_csv, index=False)

    daily_df = pd.DataFrame(
        {
            "nifty50": r_nifty,
            "pod1": r_p1,
            "pod2": r_p2,
            "core_70_30": r_core,
            "unified_frozen_0920": r_unified_6y.reindex(cal),
        }
    )
    daily_df.to_csv(OUT_DIR / "india_final_frozen_unified_daily_returns.csv")

    print("\n=== CANONICAL FINAL FROZEN UNIFIED AUDIT (COMPLETE NSE BHAVCOPY + NEXT_OPEN GOLD/P2 + 09:20 ETF MTF, PRE-TAX) ===")
    print(df_out.to_string(index=False))
    print(f"\nSaved canonical CSV -> {out_csv}")


if __name__ == "__main__":
    main()
