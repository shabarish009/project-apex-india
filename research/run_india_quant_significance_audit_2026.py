"""
Project APEX-India — Institutional Statistical Significance Audit (2026-12-25).

Evaluates EVERY strategy (V3 Frozen, V4 Canonical, V5A Core, APEX-LTCG-15, Passive 80/20,
Dynamic 2D V5A+Buybacks, Edge #1 Tender Buybacks, Edge #2 ASBA IPO QIB>=25x) using
institutional-grade, non-naive statistics:
  1. Newey-West (HAC, lag=10) t-stat & p-value on Excess Return (> 6.25% RF) and Active Return (> Nifty 50)
  2. CAPM Regression vs Nifty 50 with HAC standard errors: Alpha (ann%), Beta, t(alpha), p(alpha), IR
  3. Skewness, Excess Kurtosis, Probabilistic Sharpe Ratio (PSR), and Bailey & Lopez de Prado
     Deflated Sharpe Ratio (DSR) penalized for N_trials = 30 tested families in Project APEX-India
  4. Minimum Track Record Length (MinTRL, years at 95% confidence)
  5. Stationary Block Bootstrap (Politis-Romano, 5,000 resamples, mean block = 20d) p-values
  6. Exact parametric + non-parametric (Wilcoxon signed-rank, Exact Binomial) tests on Event Edges #1 & #2

Zero edits to Frozen V3.0 or Canonical V4.0.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from scipy import stats

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from src.nse_bhavcopy_loader import load_complete_bhavcopy_panel
from research.run_apex_diagonal_round1 import KITE_DAILY, calc_metrics
from research.run_india_canonical_4pod_v4_audit import sanitize_panel_goldbees
from research.run_india_adversarial_ltcg_and_events_audit import simulate_apex_ltcg

RF_ANNUAL = 0.0625
RF_DAILY = (1.0 + RF_ANNUAL) ** (1.0 / 252.0) - 1.0
N_TRIALS_MULTIPLE_TESTING = 30
EULER_GAMMA = 0.5772156649015329


def newey_west_mean_tstat(x: np.ndarray, lags: int = 10) -> tuple[float, float]:
    """Newey-West HAC t-stat and two-sided p-value for H0: E[x] = 0."""
    x = np.asarray(x, dtype=float)
    x = x[np.isfinite(x)]
    n = len(x)
    if n < 20:
        return 0.0, 1.0
    mu = float(np.mean(x))
    xc = x - mu
    gamma0 = float(np.dot(xc, xc) / n)
    var_nw = gamma0
    for k in range(1, min(lags, n - 1) + 1):
        w = 1.0 - k / (lags + 1.0)
        gk = float(np.dot(xc[k:], xc[:-k]) / n)
        var_nw += 2.0 * w * gk
    se = math.sqrt(max(var_nw, 1e-18) / n)
    t_val = mu / se
    p_val = float(2.0 * (1.0 - stats.norm.cdf(abs(t_val))))
    return float(t_val), p_val


def capm_hac(r_strat: np.ndarray, r_mkt: np.ndarray, lags: int = 10) -> dict[str, float]:
    """OLS CAPM (r_strat - rf = alpha + beta * (r_mkt - rf)) with Newey-West HAC SEs."""
    y = np.asarray(r_strat, dtype=float) - RF_DAILY
    xm = np.asarray(r_mkt, dtype=float) - RF_DAILY
    mask = np.isfinite(y) & np.isfinite(xm)
    y, xm = y[mask], xm[mask]
    n = len(y)
    X = np.column_stack([np.ones(n), xm])
    XtX_inv = np.linalg.inv(X.T @ X)
    b = XtX_inv @ (X.T @ y)
    u = y - X @ b

    # Newey-West meat matrix S = sum_k w_k * sum_t (u_t x_t)(u_{t-k} x_{t-k})'
    Xu = X * u[:, None]
    S = Xu.T @ Xu
    for k in range(1, min(lags, n - 1) + 1):
        w = 1.0 - k / (lags + 1.0)
        G = Xu[k:].T @ Xu[:-k]
        S += w * (G + G.T)
    cov = XtX_inv @ S @ XtX_inv
    se_alpha = math.sqrt(max(float(cov[0, 0]), 1e-18))
    alpha_d = float(b[0])
    beta = float(b[1])
    t_alpha = alpha_d / se_alpha
    p_alpha = float(2.0 * (1.0 - stats.norm.cdf(abs(t_alpha))))
    alpha_ann = alpha_d * 252.0 * 100.0

    # Active Information Ratio vs Nifty 50
    active = np.asarray(r_strat, dtype=float)[mask] - np.asarray(r_mkt, dtype=float)[mask]
    te_ann = float(np.std(active, ddof=1) * math.sqrt(252.0))
    ir = float((np.mean(active) * 252.0) / te_ann) if te_ann > 1e-9 else 0.0
    t_act, p_act = newey_west_mean_tstat(active, lags=lags)

    return {
        "alpha_ann_pct": round(alpha_ann, 2),
        "beta": round(beta, 3),
        "t_alpha_hac": round(t_alpha, 2),
        "p_alpha_hac": round(p_alpha, 4),
        "ir_vs_nifty": round(ir, 2),
        "te_ann_pct": round(te_ann * 100.0, 2),
        "t_active_hac": round(t_act, 2),
        "p_active_hac": round(p_act, 4),
    }


def psr_dsr_mintrl(r_strat: np.ndarray, n_trials: int = N_TRIALS_MULTIPLE_TESTING) -> dict[str, float]:
    """
    Bailey & Lopez de Prado (2014) Probabilistic Sharpe Ratio (PSR),
    Deflated Sharpe Ratio (DSR) for N_trials, and Minimum Track Record Length (MinTRL, years).
    """
    ex = np.asarray(r_strat, dtype=float) - RF_DAILY
    ex = ex[np.isfinite(ex)]
    n = len(ex)
    mu = float(np.mean(ex))
    sd = float(np.std(ex, ddof=1))
    sr_d = mu / sd if sd > 1e-12 else 0.0
    sr_ann = sr_d * math.sqrt(252.0)

    skew = float(stats.skew(ex))
    kurt = float(stats.kurtosis(ex, fisher=False))  # Pearson kurtosis (normal = 3.0)
    ex_kurt = kurt - 3.0

    # Variance of daily SR estimator
    denom = math.sqrt(max(1.0 - skew * sr_d + ((kurt - 1.0) / 4.0) * (sr_d ** 2), 1e-9))
    z_psr = (sr_d * math.sqrt(max(n - 1, 1))) / denom
    psr = float(stats.norm.cdf(z_psr))

    # Expected maximum daily SR under H0 across N_trials independent strategies
    # Using conservative cross-trial variance proxy (std of daily SR across trials ~ 1/sqrt(n))
    z1 = stats.norm.ppf(1.0 - 1.0 / n_trials)
    z2 = stats.norm.ppf(1.0 - 1.0 / (n_trials * math.e))
    e_max_z = (1.0 - EULER_GAMMA) * z1 + EULER_GAMMA * z2
    sr0_d = e_max_z / math.sqrt(max(n - 1, 1))
    z_dsr = ((sr_d - sr0_d) * math.sqrt(max(n - 1, 1))) / denom
    dsr = float(stats.norm.cdf(z_dsr))

    # MinTRL in years (95% confidence, one-sided z = 1.64485)
    if sr_d > 1e-6:
        mintrl_days = 1.0 + (1.0 - skew * sr_d + ((kurt - 1.0) / 4.0) * (sr_d ** 2)) * ((1.64485 / sr_d) ** 2)
        mintrl_yrs = mintrl_days / 252.0
    else:
        mintrl_yrs = 999.0

    return {
        "ex_sharpe_ann": round(sr_ann, 2),
        "skew": round(skew, 2),
        "ex_kurt": round(ex_kurt, 2),
        "psr_pct": round(psr * 100.0, 1),
        "dsr_n30_pct": round(dsr * 100.0, 1),
        "mintrl_95_yrs": round(min(mintrl_yrs, 99.9), 1),
    }


def stationary_block_bootstrap(
    r_strat: np.ndarray,
    r_mkt: np.ndarray,
    n_boot: int = 3000,
    mean_block: float = 20.0,
    seed: int = 42,
) -> dict[str, float]:
    """Politis-Romano Stationary Block Bootstrap p-values (preserves vol clustering & autocorrelation)."""
    rng = np.random.default_rng(seed)
    rs = np.asarray(r_strat, dtype=float)
    rm = np.asarray(r_mkt, dtype=float)
    mask = np.isfinite(rs) & np.isfinite(rm)
    rs, rm = rs[mask], rm[mask]
    n = len(rs)
    p_new = 1.0 / mean_block

    ex_ge0 = 0
    beat_mkt = 0
    for _ in range(n_boot):
        idx = np.empty(n, dtype=np.int64)
        idx[0] = rng.integers(0, n)
        u = rng.random(n)
        jumps = rng.integers(0, n, size=n)
        for t in range(1, n):
            if u[t] < p_new:
                idx[t] = jumps[t]
            else:
                idx[t] = (idx[t - 1] + 1) % n
        bs_s = rs[idx]
        bs_m = rm[idx]
        if np.mean(bs_s) > RF_DAILY:
            ex_ge0 += 1
        if np.prod(1.0 + bs_s) > np.prod(1.0 + bs_m):
            beat_mkt += 1

    return {
        "p_boot_excess_gt0": round(1.0 - ex_ge0 / n_boot, 4),
        "p_boot_beat_nifty": round(1.0 - beat_mkt / n_boot, 4),
    }


def build_passive_80_20(panel: dict[str, Any], start_date: str) -> pd.Series:
    """Exact 80% JUNIORBEES + 20% GOLDBEES Buy & Hold post-tax daily return series."""
    cal = panel["cal"]
    jb = panel["etfs"]["JUNIORBEES"]["close"].reindex(cal).ffill()
    gb = panel["etfs"]["GOLDBEES"]["close"].reindex(cal).ffill()
    idx = cal[cal >= pd.Timestamp(start_date)]
    jb_r = jb.reindex(idx) / jb.reindex(idx).iloc[0]
    gb_r = gb.reindex(idx) / gb.reindex(idx).iloc[0]
    nav = 300_000.0 * (0.80 * jb_r + 0.20 * gb_r)
    # Apply Sec 112A LTCG (12.5%+4% cess = 13% over ₹1.25L exemption) on terminal gain
    gain = float(nav.iloc[-1] - 300_000.0)
    tax = max(0.0, gain - 125_000.0) * 0.13
    nav.iloc[-1] -= tax
    return nav.pct_change().fillna(0.0)


def main() -> None:
    print("Loading canonical V3/V4/V5 daily returns & NSE Bhavcopy panel...")
    v5_df = pd.read_csv(REPO / "results" / "india_canonical_4pod_v5_daily_returns.csv", parse_dates=["date"]).set_index("date")
    panel_raw = load_complete_bhavcopy_panel()
    kite_raw = pd.read_parquet(KITE_DAILY)
    kite_gold = kite_raw[kite_raw["symbol"] == "GOLDBEES"].set_index("date")["close"].sort_index()
    panel = sanitize_panel_goldbees(panel_raw, kite_gold)

    # Generate APEX-LTCG-15 & PASSIVE 80/20 on exact same calendars
    ltcg_10y = simulate_apex_ltcg(panel, kite_gold, start_date="2016-01-12", top_n=15, enforce_ltcg_lock=True)["ret"]
    ltcg_6y = simulate_apex_ltcg(panel, kite_gold, start_date="2021-01-01", top_n=15, enforce_ltcg_lock=True)["ret"]
    pas_10y = build_passive_80_20(panel, "2016-01-12")
    pas_6y = build_passive_80_20(panel, "2021-01-01")

    # Build Dynamic 2D (V5A + BB_GATE_12PCT Realistic Crowd-Diluted 15%/35%) 6y daily series
    bb_df = pd.read_csv(REPO / "results" / "india_championship_edge1_tender_buybacks_2021_2026.csv")
    bb_df = bb_df.sort_values("entry_date").reset_index(drop=True)
    # Non-overlapping serial BB_GATE_12PCT deals (same rule as Edge #1 championship)
    last_exit = ""
    bb_deals = []
    for _, row in bb_df.iterrows():
        if float(row["premium_pct"]) < 12.0:
            continue
        if last_exit and str(row["entry_date"]) <= last_exit:
            continue
        last_exit = str(row["exit_date"])
        # Realistic crowd-diluted acceptance: 15% if prem > 30%, else 35%
        acc = 0.15 if float(row["premium_pct"]) > 30.0 else 0.35
        cap = 185_000.0
        gross_ret = acc * (float(row["premium_pct"]) / 100.0) + (1.0 - acc) * (float(row["unacc_ret_pct"]) / 100.0)
        net_pre = cap * (gross_ret - 0.0040) - 15.34
        net_post = net_pre * (1.0 - 0.208) if net_pre > 0 else net_pre
        # Subtract 6.85% Arb MF opportunity cost (post-tax 5.425%) over lock_days
        arb_opp = cap * (0.0685 * (1.0 - 0.208)) * (float(row["lock_days"]) / 365.0)
        alpha_inr = net_post - arb_opp
        # Also ultra-conservative flat 20% acceptance
        gross_20 = 0.20 * (float(row["premium_pct"]) / 100.0) + 0.80 * (float(row["unacc_ret_pct"]) / 100.0)
        net_pre20 = cap * (gross_20 - 0.0040) - 15.34
        net_post20 = net_pre20 * (1.0 - 0.208) if net_pre20 > 0 else net_pre20
        alpha20_inr = net_post20 - arb_opp
        bb_deals.append({
            "symbol": row["symbol"],
            "exit_date": str(row["exit_date"]),
            "alpha_realistic_inr": alpha_inr,
            "alpha_20pct_inr": alpha20_inr,
        })

    v5a_6y_s = v5_df["v5a_core_post"].loc["2021-01-01":].dropna().copy()
    d2_6y_s = v5a_6y_s.copy()
    for dl in bb_deals:
        dt_e = pd.Timestamp(dl["exit_date"])
        # Find nearest trading day >= exit_date
        pos = d2_6y_s.index.searchsorted(dt_e)
        if pos < len(d2_6y_s):
            d2_6y_s.iloc[pos] += dl["alpha_realistic_inr"] / 300_000.0

    # Assemble all strategy series to audit
    nifty_10y = v5_df["nifty50"].dropna()
    nifty_6y = v5_df["nifty50"].loc["2021-01-01":].dropna()

    suites = [
        ("10.5y (2016-2026)", nifty_10y, [
            ("V3_FROZEN_CORE_10Y", v5_df["v3_datafix"].dropna()),
            ("V4_CORE_POST_10Y", v5_df["v4_core_post"].dropna()),
            ("V5A_CORE_POST_10Y", v5_df["v5a_core_post"].dropna()),
            ("APEX_LTCG_15_10Y", ltcg_10y),
            ("PASSIVE_80_20_10Y", pas_10y),
        ]),
        ("6y (2021-2026)", nifty_6y, [
            ("V3_UNI_MTF_6Y", v5_df["v3_uni"].dropna()),
            ("V4_UNI_REAL_POST_6Y", v5_df["v4_uni_real_post"].dropna()),
            ("V5A_CORE_POST_6Y", v5a_6y_s),
            ("DYNAMIC_2D_V5A_BB_6Y", d2_6y_s),
            ("APEX_LTCG_15_6Y", ltcg_6y),
            ("PASSIVE_80_20_6Y", pas_6y),
        ]),
    ]

    out: dict[str, Any] = {"equity_strategies": {}, "event_edges": {}}

    for span_lbl, mkt_s, strat_list in suites:
        print(f"\n================ {span_lbl} ================")
        out["equity_strategies"][span_lbl] = []
        for name, ser in strat_list:
            idx = ser.index.intersection(mkt_s.index)
            rs = ser.reindex(idx).values
            rm = mkt_s.reindex(idx).values
            m = calc_metrics(ser.reindex(idx))
            t_ex, p_ex = newey_west_mean_tstat(rs - RF_DAILY, lags=10)
            capm = capm_hac(rs, rm, lags=10)
            pdsr = psr_dsr_mintrl(rs, n_trials=N_TRIALS_MULTIPLE_TESTING)
            boot = stationary_block_bootstrap(rs, rm, n_boot=3000, mean_block=20.0)
            rec = {
                "strategy": name,
                "n_days": len(idx),
                "cagr_pct": round(m["cagr"], 2),
                "vol_pct": round(m["vol"], 2),
                "mdd_pct": round(m["mdd"], 2),
                "t_excess_hac": round(t_ex, 2),
                "p_excess_hac": round(p_ex, 4),
                **capm,
                **pdsr,
                **boot,
            }
            out["equity_strategies"][span_lbl].append(rec)
            print(
                f"{name:22s} | CAGR={rec['cagr_pct']:5.2f}% | ExSh={rec['ex_sharpe_ann']:4.2f} | "
                f"t_ex={rec['t_excess_hac']:4.2f} (p={rec['p_excess_hac']:.4f}) | "
                f"α={rec['alpha_ann_pct']:+5.2f}% β={rec['beta']:.2f} (t_α={rec['t_alpha_hac']:4.2f}, p_α={rec['p_alpha_hac']:.4f}) | "
                f"PSR={rec['psr_pct']:5.1f}% DSR(30)={rec['dsr_n30_pct']:5.1f}% | MinTRL={rec['mintrl_95_yrs']:4.1f}y | "
                f"p_boot(Ex)={rec['p_boot_excess_gt0']:.4f} p_boot(>N50)={rec['p_boot_beat_nifty']:.4f}"
            )

    # =========================================================================
    # EVENT EDGES: EXACT PARAMETRIC + NON-PARAMETRIC SIGNIFICANCE TESTS
    # =========================================================================
    print("\n================ EVENT EDGES (EXACT TESTS) ================")
    # Edge #1: BB_GATE_12PCT (N=30 non-overlapping deals)
    a_real = np.array([d["alpha_realistic_inr"] for d in bb_deals], dtype=float)
    a_20 = np.array([d["alpha_20pct_inr"] for d in bb_deals], dtype=float)
    for lbl, arr in [("BB_GATE_12PCT_REALISTIC_15_35", a_real), ("BB_GATE_12PCT_CONSERVATIVE_20", a_20)]:
        n = len(arr)
        t_stat, p_t = stats.ttest_1samp(arr, 0.0)
        w_stat, p_w = stats.wilcoxon(arr)
        wins = int(np.sum(arr > 0))
        p_bin = float(stats.binomtest(wins, n, 0.5, alternative="greater").pvalue)
        rec = {
            "n_deals": n,
            "mean_alpha_inr": round(float(np.mean(arr)), 1),
            "median_alpha_inr": round(float(np.median(arr)), 1),
            "win_rate_pct": round(100.0 * wins / n, 1),
            "t_stat": round(float(t_stat), 2),
            "p_ttest_2s": round(float(p_t), 5),
            "p_wilcoxon_2s": round(float(p_w), 5),
            "p_binomial_1s": round(p_bin, 5),
        }
        out["event_edges"][lbl] = rec
        print(
            f"{lbl:32s} | N={n:2d} | Mean=₹{rec['mean_alpha_inr']:+,.0f} Med=₹{rec['median_alpha_inr']:+,.0f} | "
            f"WR={rec['win_rate_pct']:5.1f}% | t={rec['t_stat']:4.2f} p_t={rec['p_ttest_2s']:.5f} | "
            f"p_Wilcoxon={rec['p_wilcoxon_2s']:.5f} | p_Binom={rec['p_binomial_1s']:.5f}"
        )

    # Edge #2: ASBA Mainboard IPO QIB >= 25x (Complete 2026 N=101 universe)
    ipo_df = pd.read_csv(REPO / "results" / "india_championship_edge2_asba_ipo_2021_2026.csv")
    ipo_2026 = ipo_df[ipo_df["year"] == 2026].copy()
    for lbl, sub in [
        ("ASBA_IPO_2026_QIB_25X", ipo_2026[ipo_2026["qib_x"] >= 25.0]),
        ("ASBA_IPO_2026_QIB_25X_1430_STRESS", ipo_2026[(0.70 * ipo_2026["qib_x"]) >= 25.0]),
    ]:
        arr = sub["open_ret_pct"].values.astype(float)
        n = len(arr)
        t_stat, p_t = stats.ttest_1samp(arr, 0.0)
        w_stat, p_w = stats.wilcoxon(arr)
        wins = int(np.sum(arr > 0))
        p_bin = float(stats.binomtest(wins, n, 0.5, alternative="greater").pvalue)
        rec = {
            "n_ipos": n,
            "mean_open_pct": round(float(np.mean(arr)), 2),
            "median_open_pct": round(float(np.median(arr)), 2),
            "win_rate_pct": round(100.0 * wins / n, 1),
            "t_stat": round(float(t_stat), 2),
            "p_ttest_2s": float(f"{p_t:.2e}"),
            "p_wilcoxon_2s": float(f"{p_w:.2e}"),
            "p_binomial_1s": float(f"{p_bin:.2e}"),
        }
        out["event_edges"][lbl] = rec
        print(
            f"{lbl:32s} | N={n:2d} | Mean={rec['mean_open_pct']:+5.2f}% Med={rec['median_open_pct']:+5.2f}% | "
            f"WR={rec['win_rate_pct']:5.1f}% | t={rec['t_stat']:4.2f} p_t={p_t:.2e} | "
            f"p_Wilcoxon={p_w:.2e} | p_Binom={p_bin:.2e}"
        )

    out_path = REPO / "results" / "india_quant_significance_audit_2026.json"
    out_path.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(f"\nSaved institutional significance audit -> {out_path}")


if __name__ == "__main__":
    main()
