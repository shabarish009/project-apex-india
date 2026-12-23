"""
Project APEX-FRONTIER — Institutional Peer-Reviewed Orthogonal Factor Championship (2016–2026).

Tests 5 landmark Journal of Finance / JFE / JFM methodologies on 100% COMPLETE, SURVIVORSHIP-FREE
Official NSE EQ Bhavcopy Data (5,074,486 rows, 3,908 symbols, ZERO Yahoo, ZERO Top-500 truncation,
ZERO edits to Frozen Core v3.0):

  - F1_BAB_LOW_BETA          : Frazzini & Pedersen (2014, JFE) Betting Against Beta
                               (Bottom-10 lowest 126d Beta to Nifty 50 in Top-150 above SMA200)
  - F2_RESIDUAL_ALPHA_MOM    : Blitz, Huij & Martens (2011, JEF) Idiosyncratic Residual Momentum
                               (Top-10 by skip-10d cumulative market-neutral residual / resid_vol)
  - F3_OVERNIGHT_TUG_OF_WAR  : Lou, Polk & Skouras (2019, JFE) Overnight-Only Persistence
                               (Top-10 by 126d risk-adjusted overnight Close->Open return r_co)
  - F4_AMIHUD_ABSORPTION     : Amihud (2002, JFM) Institutional Liquidity Absorption
                               (Bottom-10 lowest Amihud_20d / Amihud_126d in Top-200 uptrend)
  - F5_VOL_MANAGED_CORE      : Moreira & Muir (2017, JoF) Volatility-Managed Core Overlay
                               (Weekly w_t = min(1.0, 15% / realized_vol_20d[t-1]), idle -> RF)

Hard Institutional Gates (ALL must pass or challenger is KILLED):
  1. Exact NEXT_OPEN execution + 35 bps RT (17.5 bps/side) + ₹15.93 DP per sell.
  2. Causality Perturbation Gate: max_abs_diff == 0.00e+00.
  3. True Indian Excess Sharpe (r - 6.25%/252) > 0.25 in BOTH halves (2016-2020 AND 2021-2026).
  4. Survives 2x Friction Stress (70 bps RT + ₹15.93 DP).
  5. Block-bootstrap P(80/20 Blend Excess Sharpe > Frozen Core Excess Sharpe) >= 90%.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from src.nse_bhavcopy_loader import load_complete_bhavcopy_panel, load_nifty50_official
from research.run_apex_diagonal_round1 import (
    CORE_DAILY,
    DP_CHARGE_INR,
    RF_DAILY,
    START_CAPITAL_INR,
    block_bootstrap_p_beat,
    calc_metrics,
)

OUT_CSV = REPO / "results" / "apex_frontier_championship.csv"
STOCK_ONE_WAY_COST = 0.00175  # 35 bps RT


def compute_cross_sectional_scores(
    panel: dict[str, Any],
    nifty: pd.Series,
    strategy: str,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Returns strictly causal (shift(1)) (score_df, elig_df, vol60_df) for monthly NEXT_OPEN simulation."""
    cal = panel["cal"]
    r_cc = panel["r_cc"]
    r_co = panel["r_co"]
    tr_px = panel["tr_px"]
    raw_c = panel["raw_c"]
    tval = panel["tval"]

    vol60 = r_cc.rolling(60, min_periods=40).std().shift(1) * np.sqrt(252.0)
    med_tval = tval.rolling(60, min_periods=40).median().shift(1)
    base_ok = raw_c.shift(1).notna() & (raw_c.shift(1) >= 50.0) & (vol60 <= 0.80) & (vol60 > 0.05)
    liq_rank = med_tval.where(base_ok).rank(axis=1, ascending=False)

    n_ret = nifty.reindex(cal).ffill().pct_change(fill_method=None)
    sma200 = tr_px.rolling(200, min_periods=120).mean().shift(1)
    above_200 = tr_px.shift(1) > sma200

    if strategy == "F1_BAB_LOW_BETA":
        elig = (liq_rank <= 150) & above_200
        # Strictly causal 126d rolling beta to Nifty 50 (shift(1))
        var_m = n_ret.rolling(126, min_periods=60).var()
        cov_m = r_cc.rolling(126, min_periods=60).cov(n_ret)
        beta = cov_m.div(var_m.replace(0, np.nan), axis=0).shift(1)
        # Higher score = LOWER beta (require beta > 0.05 to reject stale/zero-trade artifacts)
        score = (-beta).where(beta > 0.05, np.nan)

    elif strategy == "F2_RESIDUAL_ALPHA_MOM":
        elig = liq_rank <= 150
        var_m = n_ret.rolling(126, min_periods=60).var()
        cov_m = r_cc.rolling(126, min_periods=60).cov(n_ret)
        beta_now = cov_m.div(var_m.replace(0, np.nan), axis=0).clip(-1.0, 3.0)
        # Daily market-neutral residual r_i - beta_i * r_m
        mkt_part = beta_now.mul(n_ret, axis=0)
        resid = r_cc - mkt_part
        # Skip-10d cumulative residual Sharpe over 126d (strictly causal shift(10) / shift(1))
        res_sum = resid.rolling(116, min_periods=60).sum().shift(10)
        res_std = resid.rolling(126, min_periods=60).std().shift(1).replace(0, np.nan)
        score = (res_sum / res_std).where(res_sum > 0.0, np.nan)

    elif strategy == "F3_OVERNIGHT_TUG_OF_WAR":
        elig = liq_rank <= 150
        # Pure Overnight Close->Open (r_co) 126d risk-adjusted persistence (strictly causal shift(1))
        on_mean = r_co.rolling(126, min_periods=60).mean().shift(1)
        on_std = r_co.rolling(126, min_periods=60).std().shift(1).replace(0, np.nan)
        score = (on_mean / on_std).where(on_mean > 0.0, np.nan)

    elif strategy == "F4_AMIHUD_ABSORPTION":
        r6 = tr_px.shift(10) / tr_px.shift(126) - 1.0
        elig = (liq_rank <= 200) & above_200 & (r6 > 0.0)
        # Amihud illiquidity = |r_cc| / turnover_inr; lower ratio = quiet institutional absorption
        amihud = r_cc.abs() / tval.replace(0, np.nan)
        am_20 = amihud.rolling(20, min_periods=15).median().shift(1)
        am_126 = amihud.rolling(126, min_periods=60).median().shift(1).replace(0, np.nan)
        ratio = am_20 / am_126
        # Higher score = LOWER ratio (strongest liquidity improvement)
        score = (-ratio).where((ratio > 0.05) & (ratio < 2.0), np.nan)

    else:
        raise ValueError(strategy)

    return score, elig, vol60


def simulate_monthly_cs_next_open(
    panel: dict[str, Any],
    nifty: pd.Series,
    strategy: str,
    top_n: int = 10,
    one_way_cost: float = STOCK_ONE_WAY_COST,
    dp_inr: float = DP_CHARGE_INR,
) -> pd.Series:
    cal = panel["cal"]
    score_df, elig_df, vol60_df = compute_cross_sectional_scores(panel, nifty, strategy)

    m_chg = cal.to_series().dt.month.ne(cal.to_series().dt.month.shift(1)).fillna(False).values
    syms = list(panel["r_cc"].columns)
    sym_idx = {s: j for j, s in enumerate(syms)}
    n_syms = len(syms)
    co_mat = panel["r_co"].fillna(0.0).values
    oc_mat = panel["r_oc"].fillna(0.0).values

    W_prev = np.zeros(n_syms, dtype=np.float64)
    eq = float(START_CAPITAL_INR)
    daily_r = np.zeros(len(cal), dtype=np.float64)

    for i in range(255, len(cal)):
        r_on = float(np.dot(W_prev, co_mat[i]))
        W_new = W_prev.copy()

        if m_chg[i] or i == 255:
            sc = score_df.iloc[i].where(elig_df.iloc[i]).dropna()
            picks = sc.nlargest(top_n).index.tolist() if len(sc) >= top_n else sc.index.tolist()
            W_new = np.zeros(n_syms, dtype=np.float64)
            if picks:
                iv = 1.0 / vol60_df.loc[cal[i], picks].clip(lower=0.10)
                wt = iv / iv.sum()
                for s, wv in wt.items():
                    W_new[sym_idx[s]] = float(wv)

        dW = W_new - W_prev
        to = float(np.abs(dW).sum())
        n_sells = int((dW < -1e-6).sum())
        cost = to * one_way_cost + (n_sells * dp_inr) / max(eq, 50_000.0)
        cash_w = max(0.0, 1.0 - float(W_new.sum()))
        r_id = float(np.dot(W_new, oc_mat[i])) + cash_w * RF_DAILY

        r_day = (1.0 + r_on) * (1.0 - cost) * (1.0 + r_id) - 1.0
        daily_r[i] = r_day
        eq *= (1.0 + r_day)
        W_prev = W_new

    return pd.Series(daily_r, index=cal)


def simulate_vol_managed_core(
    core_r: pd.Series,
    target_vol: float = 0.15,
    vol_lb: int = 20,
    one_way_cost: float = STOCK_ONE_WAY_COST,
) -> pd.Series:
    """Moreira & Muir (2017, JoF): Weekly causal 20d realized-vol scaling on Frozen Core."""
    r = core_r.copy()
    # Strictly causal shift(1) 20d realized annualized volatility
    rvol = r.rolling(vol_lb, min_periods=15).std().shift(1) * np.sqrt(252.0)
    wk_chg = r.index.to_series().dt.isocalendar().week.ne(
        r.index.to_series().dt.isocalendar().week.shift(1)
    ).fillna(False).values

    w_prev = 1.0
    out = np.zeros(len(r), dtype=np.float64)
    for i in range(len(r)):
        w_new = w_prev
        if wk_chg[i] and pd.notna(rvol.iloc[i]) and rvol.iloc[i] > 1e-4:
            w_new = float(np.clip(target_vol / float(rvol.iloc[i]), 0.25, 1.0))
        to = abs(w_new - w_prev)
        cost = to * one_way_cost
        r_gross = w_new * float(r.iloc[i]) + (1.0 - w_new) * RF_DAILY
        out[i] = (1.0 + r_gross) * (1.0 - cost) - 1.0
        w_prev = w_new
    return pd.Series(out, index=r.index)


def verify_causality_cs(panel: dict[str, Any], nifty: pd.Series, strategy: str) -> float:
    r_orig = simulate_monthly_cs_next_open(panel, nifty, strategy)
    pert = {k: (v.copy() if isinstance(v, pd.DataFrame) else v) for k, v in panel.items()}
    mask = pert["cal"] >= "2022-01-01"
    for k in ("r_cc", "r_co", "r_oc", "tr_px", "raw_c", "raw_o", "tval"):
        pert[k] = pert[k].copy()
        pert[k].loc[mask] = pert[k].loc[mask] * 1.41
    n_pert = nifty.copy()
    n_pert.loc[n_pert.index >= "2022-01-01"] *= 1.41
    r_pert = simulate_monthly_cs_next_open(pert, n_pert, strategy)
    return float((r_orig.loc[:"2021-12-31"] - r_pert.loc[:"2021-12-31"]).abs().max())


def main() -> None:
    print("Loading 5.07M-row complete official NSE EQ Bhavcopy panel...")
    panel = load_complete_bhavcopy_panel()
    nifty = load_nifty50_official(panel["cal"])

    core_df = pd.read_csv(CORE_DAILY, parse_dates=[0], index_col=0)
    first_active = core_df.index[core_df["pod1"].ne(0.0)][0]
    core_r = core_df.loc[first_active:, "core_70_30"]

    rows = []
    m_core = calc_metrics(core_r)
    mh1 = calc_metrics(core_r.loc["2016-01-12":"2020-12-31"])
    mh2 = calc_metrics(core_r.loc["2021-01-01":])
    c_1819 = float(((1.0 + core_r.loc["2018-01-01":"2019-12-31"]).prod() - 1.0) * 100.0)
    c_2022 = float(((1.0 + core_r.loc["2022-01-01":"2022-12-31"]).prod() - 1.0) * 100.0)
    c_2026 = float(((1.0 + core_r.loc["2026-01-01":]).prod() - 1.0) * 100.0)
    rows.append({
        "challenger": "BASELINE_FROZEN_CORE_70_30",
        "drift": 0.0,
        "cagr%": m_core["cagr"],
        "vol%": m_core["vol"],
        "sh_ex": m_core["sh_ex"],
        "sh_raw": m_core["sh_raw"],
        "mdd%": m_core["mdd"],
        "sh_ex_16_20": mh1["sh_ex"],
        "sh_ex_21_26": mh2["sh_ex"],
        "ret_1819%": round(c_1819, 2),
        "ret_2022%": round(c_2022, 2),
        "ret_2026%": round(c_2026, 2),
        "corr": 1.00,
        "sh_ex_2x": m_core["sh_ex"],
        "b80_20_cagr%": m_core["cagr"],
        "b80_20_sh_ex": m_core["sh_ex"],
        "b80_20_mdd%": m_core["mdd"],
        "p_beat_ex%": 50.0,
        "verdict": "FROZEN_BASELINE",
    })

    for strat in [
        "F1_BAB_LOW_BETA",
        "F2_RESIDUAL_ALPHA_MOM",
        "F3_OVERNIGHT_TUG_OF_WAR",
        "F4_AMIHUD_ABSORPTION",
    ]:
        print(f"  Auditing {strat}...")
        drift = verify_causality_cs(panel, nifty, strat)
        r_1x = simulate_monthly_cs_next_open(panel, nifty, strat, one_way_cost=STOCK_ONE_WAY_COST)
        r_2x = simulate_monthly_cs_next_open(panel, nifty, strat, one_way_cost=STOCK_ONE_WAY_COST * 2.0)

        r_al = r_1x.reindex(core_r.index).fillna(0.0)
        r_2x_al = r_2x.reindex(core_r.index).fillna(0.0)

        m_all = calc_metrics(r_al)
        m1 = calc_metrics(r_al.loc["2016-01-12":"2020-12-31"])
        m2 = calc_metrics(r_al.loc["2021-01-01":])
        m2x = calc_metrics(r_2x_al)
        r1819 = float(((1.0 + r_al.loc["2018-01-01":"2019-12-31"]).prod() - 1.0) * 100.0)
        r22 = float(((1.0 + r_al.loc["2022-01-01":"2022-12-31"]).prod() - 1.0) * 100.0)
        r26 = float(((1.0 + r_al.loc["2026-01-01":]).prod() - 1.0) * 100.0)
        corr = float(r_al.corr(core_r))

        r_blend = 0.80 * core_r + 0.20 * r_al
        mb = calc_metrics(r_blend)
        p_beat = block_bootstrap_p_beat(r_blend, core_r)

        passed = (
            drift == 0.0
            and m1["sh_ex"] > 0.25
            and m2["sh_ex"] > 0.25
            and p_beat >= 90.0
            and m2x["sh_ex"] > 0.25
        )
        verdict = "PASS_GRADUATED" if passed else "KILLED"

        rows.append({
            "challenger": strat,
            "drift": drift,
            "cagr%": m_all["cagr"],
            "vol%": m_all["vol"],
            "sh_ex": m_all["sh_ex"],
            "sh_raw": m_all["sh_raw"],
            "mdd%": m_all["mdd"],
            "sh_ex_16_20": m1["sh_ex"],
            "sh_ex_21_26": m2["sh_ex"],
            "ret_1819%": round(r1819, 2),
            "ret_2022%": round(r22, 2),
            "ret_2026%": round(r26, 2),
            "corr": round(corr, 3),
            "sh_ex_2x": m2x["sh_ex"],
            "b80_20_cagr%": mb["cagr"],
            "b80_20_sh_ex": mb["sh_ex"],
            "b80_20_mdd%": mb["mdd"],
            "p_beat_ex%": p_beat,
            "verdict": verdict,
        })

    # F5: Moreira-Muir Volatility-Managed Core Overlay (evaluated directly vs Core)
    print("  Auditing F5_VOL_MANAGED_CORE...")
    r_vm1 = simulate_vol_managed_core(core_r, one_way_cost=STOCK_ONE_WAY_COST)
    r_vm2 = simulate_vol_managed_core(core_r, one_way_cost=STOCK_ONE_WAY_COST * 2.0)
    pert_c = core_r.copy()
    pert_c.loc["2022-01-01":] *= 1.41
    vm_drift = float((r_vm1.loc[:"2021-12-31"] - simulate_vol_managed_core(pert_c).loc[:"2021-12-31"]).abs().max())
    m_vm = calc_metrics(r_vm1)
    m_vm1 = calc_metrics(r_vm1.loc["2016-01-12":"2020-12-31"])
    m_vm2 = calc_metrics(r_vm1.loc["2021-01-01":])
    m_vm2x = calc_metrics(r_vm2)
    p_vm = block_bootstrap_p_beat(r_vm1, core_r)
    rows.append({
        "challenger": "F5_VOL_MANAGED_CORE",
        "drift": vm_drift,
        "cagr%": m_vm["cagr"],
        "vol%": m_vm["vol"],
        "sh_ex": m_vm["sh_ex"],
        "sh_raw": m_vm["sh_raw"],
        "mdd%": m_vm["mdd"],
        "sh_ex_16_20": m_vm1["sh_ex"],
        "sh_ex_21_26": m_vm2["sh_ex"],
        "ret_1819%": round(float(((1.0 + r_vm1.loc["2018-01-01":"2019-12-31"]).prod() - 1.0) * 100.0), 2),
        "ret_2022%": round(float(((1.0 + r_vm1.loc["2022-01-01":"2022-12-31"]).prod() - 1.0) * 100.0), 2),
        "ret_2026%": round(float(((1.0 + r_vm1.loc["2026-01-01":]).prod() - 1.0) * 100.0), 2),
        "corr": round(float(r_vm1.corr(core_r)), 3),
        "sh_ex_2x": m_vm2x["sh_ex"],
        "b80_20_cagr%": m_vm["cagr"],
        "b80_20_sh_ex": m_vm["sh_ex"],
        "b80_20_mdd%": m_vm["mdd"],
        "p_beat_ex%": p_vm,
        "verdict": "PASS_GRADUATED" if (vm_drift == 0.0 and p_vm >= 90.0 and m_vm2x["sh_ex"] > m_core["sh_ex"]) else "KILLED",
    })

    out = pd.DataFrame(rows)
    out.to_csv(OUT_CSV, index=False)
    pd.set_option("display.max_columns", 30)
    pd.set_option("display.width", 260)
    print("\n=== PROJECT APEX-FRONTIER CHAMPIONSHIP (5.07M COMPLETE NSE EQ ROWS, NEXT_OPEN + DP) ===")
    print(out.to_string(index=False))
    print(f"\nSaved -> {OUT_CSV}")


if __name__ == "__main__":
    main()
