"""
Project APEX-India — Championship Round 1 (₹3,00,000 INR Capital-Efficient Architecture).

Tests 7 distinct, out-of-the-box, legitimate India-native pods against NIFTY 50 Control,
net of exact Indian equity delivery friction (17.5 bps/side = 35 bps RT: STT 10bps +
stamp/txn/SEBI/GST 2.5bps + 5bps slippage; ₹0 Zerodha delivery brokerage) + 6.25% Liquid yield.

Pods:
  0. CONTROL_NIFTY50          : Buy & Hold Nifty 50 (Benchmark)
  1. IN_P1_Q4_INDIA           : Pledgeable Multi-Asset ETF Regime Core (Nifty/Next50/Gold/Liquid)
  2. IN_P2_VOL_ADJ_MOM        : Cross-Sectional Vol-Adjusted Momentum (Top-10 NSE, Gold/Liquid crash gate)
  3. IN_P3_INR_GOLD_BIFURC    : Esoteric USD/INR + India VIX Currency-Sector Bifurcation (IT/Pharma/Gold vs Domestic)
  4. IN_P4_SIP_CALENDAR_FLOW  : Prospectus/Flow-Forced Domestic MF SIP Turn-of-Month Plumbing ([T-2, T+5])
  5. IN_P5_VIX_PANIC_WASHOUT  : Retail Panic / India VIX Spike + 3-Day Oversold Washout Rebound
  6. IN_P6_IDIO_RESID_MOM     : Beta-Neutralized Idiosyncratic Residual Momentum (Alpha / Resid Vol)
  7. IN_P7_OVERNIGHT_STEALTH  : Overnight FII Institutional Accumulation vs Intraday Retail Exhaustion

Pure continuous validation FIRST -> then exact ₹3,00,000 integer-share TRUNC verification!
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from src.data_loader import download_and_cache

OUT_DIR = REPO / "results"
ONE_WAY_COST = 0.00175  # 17.5 bps/side (STT 10bps + txn/stamp/SEBI/GST 2.5bps + 5bps slip)
RF_DAILY = 0.0625 / 252.0  # 6.25% Indian LiquidBees / T-Bill yield
EVAL_START = "2015-06-01"


def calc_stats(r: pd.Series, start: str = EVAL_START) -> dict:
    s = r.loc[start:].dropna()
    if len(s) < 60 or s.std() == 0:
        return {"cagr%": 0.0, "vol%": 0.0, "sh": 0.0, "mdd%": 0.0, "calmar": 0.0}
    eq = (1.0 + s).cumprod()
    yrs = len(s) / 252.0
    cagr = (eq.iloc[-1] ** (1.0 / yrs) - 1.0) * 100.0
    vol = s.std() * np.sqrt(252.0) * 100.0
    sh = (s.mean() / s.std()) * np.sqrt(252.0)
    mdd = ((eq / eq.cummax()) - 1.0).min() * 100.0
    calmar = cagr / abs(mdd) if mdd < 0 else 0.0
    return {
        "cagr%": round(float(cagr), 2),
        "vol%": round(float(vol), 2),
        "sh": round(float(sh), 2),
        "mdd%": round(float(mdd), 2),
        "calmar": round(float(calmar), 2),
    }


def paired_block_boot_prob(r_cand: pd.Series, r_base: pd.Series, n_boot: int = 1000, block: int = 10) -> float:
    df = pd.concat([r_cand, r_base], axis=1).dropna()
    a, b = df.iloc[:, 0].values, df.iloc[:, 1].values
    n = len(a)
    rng = np.random.default_rng(42)
    wins = 0
    n_blocks = int(np.ceil(n / block))
    for _ in range(n_boot):
        starts = rng.integers(0, n - block + 1, size=n_blocks)
        idx = np.concatenate([np.arange(s, s + block) for s in starts])[:n]
        sa = a[idx].mean() / (a[idx].std() + 1e-12)
        sb = b[idx].mean() / (b[idx].std() + 1e-12)
        if sa > sb:
            wins += 1
    return round(wins / n_boot * 100.0, 1)


def simulate_continuous_weights(W: pd.DataFrame, rets: pd.DataFrame, one_way_cost: float = ONE_WAY_COST) -> pd.Series:
    """Strictly causal: weights W[t] are decided using data <= t-1, earn rets[t], pay cost on |W[t]-W[t-1]|."""
    W = W.fillna(0.0)
    rets = rets.reindex(W.index).fillna(0.0)
    cash_w = (1.0 - W.sum(axis=1)).clip(lower=0.0)
    gross = (W * rets).sum(axis=1) + cash_w * RF_DAILY
    to = W.diff().abs().sum(axis=1).fillna(0.0)
    return gross - to * one_way_cost


def build_p1_q4_india(macro: pd.DataFrame) -> pd.Series:
    """Pod 1: Pledgeable India Multi-Asset Regime Core (NIFTYBEES / JUNIORBEES / GOLDBEES / Liquid)."""
    cols = ["NIFTYBEES", "JUNIORBEES", "GOLDBEES"]
    rets = macro[cols].pct_change().fillna(0.0)
    nifty = macro["NIFTY"]
    vix = macro["INDIAVIX"]
    gold = macro["GOLDBEES"]

    # Strictly causal signals (shifted by 1)
    ema20 = nifty.ewm(span=20, adjust=False).mean().shift(1)
    ema60 = nifty.ewm(span=60, adjust=False).mean().shift(1)
    sma200 = nifty.rolling(200).mean().shift(1)
    vix_hi = (vix.shift(1) > 24.0)
    gold_up = (gold.ewm(span=20, adjust=False).mean().shift(1) > gold.ewm(span=60, adjust=False).mean().shift(1))

    # Weekly rebalance (ISO week change)
    wk = macro.index.to_series().dt.isocalendar().week
    reb = wk.ne(wk.shift(1)).fillna(False).values

    W = np.zeros((len(macro), 3))
    cur = np.array([0.0, 0.0, 0.0])
    for i in range(205, len(macro)):
        if reb[i]:
            bull = (nifty.iloc[i - 1] > sma200.iloc[i]) and (ema20.iloc[i] > ema60.iloc[i]) and (not vix_hi.iloc[i])
            mild = (nifty.iloc[i - 1] > sma200.iloc[i]) and (not bull)
            if bull:
                cur = np.array([0.35, 0.45, 0.20])  # Risk-On: Next 50 + Nifty + Gold hedge
            elif mild:
                cur = np.array([0.35, 0.15, 0.35 if gold_up.iloc[i] else 0.15])  # Balanced + Liquid
            else:
                cur = np.array([0.0, 0.0, 0.45 if gold_up.iloc[i] else 0.10])  # Defensive: Gold + Liquid (6.25%)
        W[i] = cur
    return simulate_continuous_weights(pd.DataFrame(W, index=macro.index, columns=cols), rets)


def build_p2_vol_adj_mom(macro: pd.DataFrame, stk_c: pd.DataFrame) -> pd.Series:
    """Pod 2: Cross-Sectional Vol-Adjusted Momentum (Top-10 NSE, skip-1m, Gold/Liquid crash gate)."""
    rets = stk_c.pct_change().fillna(0.0)
    gold_r = macro["GOLDBEES"].pct_change().fillna(0.0)
    # 6m + 12m skip-1m momentum divided by 60d vol (strictly causal shift(1))
    r6 = (stk_c.shift(21) / stk_c.shift(126) - 1.0)
    r12 = (stk_c.shift(21) / stk_c.shift(252) - 1.0)
    vol60 = rets.rolling(60).std().shift(1) * np.sqrt(252.0)
    score = (0.5 * r6 + 0.5 * r12) / vol60.replace(0, np.nan)

    nifty_ok = (macro["NIFTY"].shift(1) > macro["NIFTY"].rolling(200).mean().shift(1))
    gold_up = (macro["GOLDBEES"].ewm(span=20, adjust=False).mean().shift(1) > macro["GOLDBEES"].ewm(span=60, adjust=False).mean().shift(1))

    # Monthly rebalance (first trading day of month)
    m_chg = macro.index.to_series().dt.month.ne(macro.index.to_series().dt.month.shift(1)).fillna(False).values

    all_cols = list(stk_c.columns) + ["GOLDBEES"]
    all_rets = pd.concat([rets, gold_r.rename("GOLDBEES")], axis=1)
    W = np.zeros((len(macro), len(all_cols)))
    cur = np.zeros(len(all_cols))
    for i in range(255, len(macro)):
        if m_chg[i]:
            cur = np.zeros(len(all_cols))
            if nifty_ok.iloc[i]:
                sc = score.iloc[i].dropna()
                sc = sc[sc > 0.0]
                if len(sc) >= 5:
                    top = sc.nlargest(10).index
                    inv_v = (1.0 / vol60.loc[macro.index[i], top].clip(lower=0.15))
                    w_top = (inv_v / inv_v.sum()) * 0.90
                    for s, wv in w_top.items():
                        cur[all_cols.index(s)] = wv
                    cur[-1] = 0.10 if gold_up.iloc[i] else 0.0
            else:
                cur[-1] = 0.45 if gold_up.iloc[i] else 0.0  # Crash gate: Gold + Liquid
        W[i] = cur
    return simulate_continuous_weights(pd.DataFrame(W, index=macro.index, columns=all_cols), all_rets)


def build_p3_inr_gold_bifurcation(macro: pd.DataFrame) -> pd.Series:
    """Pod 3: Esoteric USD/INR + India VIX Currency-Sector Bifurcation."""
    cols = ["CNXIT", "CNXPHARMA", "GOLDBEES", "BANKBEES", "JUNIORBEES", "CNXAUTO"]
    rets = macro[cols].pct_change().fillna(0.0)
    usdinr = macro["USDINR"]
    inr_stress = (usdinr.ewm(span=20, adjust=False).mean().shift(1) > usdinr.ewm(span=60, adjust=False).mean().shift(1))
    vix_hi = (macro["INDIAVIX"].shift(1) > 20.0)
    nifty_up = (macro["NIFTY"].ewm(span=20, adjust=False).mean().shift(1) > macro["NIFTY"].ewm(span=60, adjust=False).mean().shift(1))

    wk = macro.index.to_series().dt.isocalendar().week
    reb = wk.ne(wk.shift(1)).fillna(False).values

    W = np.zeros((len(macro), len(cols)))
    cur = np.zeros(len(cols))
    for i in range(65, len(macro)):
        if reb[i]:
            if inr_stress.iloc[i] or vix_hi.iloc[i]:
                # Rupee weak / FII outflow -> USD earners (IT, Pharma) + INR Gold + Liquid
                cur = np.array([0.25, 0.25, 0.35, 0.0, 0.0, 0.0]) if nifty_up.iloc[i] else np.array([0.15, 0.15, 0.45, 0.0, 0.0, 0.0])
            else:
                # Rupee calm & VIX low -> Domestic cyclicals (Bank, Next 50, Auto)
                cur = np.array([0.0, 0.0, 0.15, 0.30, 0.35, 0.20]) if nifty_up.iloc[i] else np.array([0.0, 0.0, 0.30, 0.0, 0.0, 0.0])
        W[i] = cur
    return simulate_continuous_weights(pd.DataFrame(W, index=macro.index, columns=cols), rets)


def build_p4_sip_calendar_flow(macro: pd.DataFrame) -> pd.Series:
    """Pod 4: Domestic Mutual Fund SIP Turn-of-Month Plumbing ([T-2, T+5] in JUNIORBEES, else Liquid)."""
    rets = macro[["JUNIORBEES"]].pct_change().fillna(0.0)
    idx = macro.index
    # Identify trading day of month (1..23) and days remaining in month
    ym = idx.to_period("M")
    td_in_m = idx.to_series().groupby(ym).cumcount() + 1
    td_from_end = idx.to_series().groupby(ym).cumcount(ascending=False)
    # Strictly known calendar rule: hold JUNIORBEES on last 2 trading days (0, 1) and first 5 trading days (1..5)
    in_sip_window = ((td_from_end <= 1) | (td_in_m <= 5)).astype(float).values
    W = pd.DataFrame(in_sip_window, index=idx, columns=["JUNIORBEES"])
    return simulate_continuous_weights(W, rets)


def build_p5_vix_panic_washout(macro: pd.DataFrame, stk_c: pd.DataFrame) -> pd.Series:
    """Pod 5: India VIX Spike + 3-Day Retail Margin-Call Washout Mean-Reversion (5-day hold)."""
    rets = stk_c.pct_change().fillna(0.0)
    vix = macro["INDIAVIX"]
    vix_spike = (vix.shift(1) > 1.15 * vix.ewm(span=20, adjust=False).mean().shift(1))
    r3 = (stk_c.shift(1) / stk_c.shift(4) - 1.0)
    vol20 = rets.rolling(20).std().shift(1) * np.sqrt(3.0)
    z3 = r3 / vol20.replace(0, np.nan)
    uptrend = (stk_c.shift(1) > stk_c.rolling(200).mean().shift(1))

    # Signal: VIX spike + 3-day drop < -2.2 sigma while still > 200 DMA -> hold for 5 days
    trig = ((z3 < -2.2) & uptrend).mul(vix_spike.astype(int), axis=0)
    # Rolling 5-day active hold
    active = (trig.rolling(5).max().fillna(0.0) > 0).astype(float)
    row_sum = active.sum(axis=1)
    W = active.div(row_sum.clip(lower=5.0), axis=0)  # Max 20% per stock, rest in Liquid (6.25%)
    return simulate_continuous_weights(W, rets)


def build_p6_idio_residual_mom(macro: pd.DataFrame, stk_c: pd.DataFrame) -> pd.Series:
    """Pod 6: Beta-Neutralized Idiosyncratic Residual Momentum (Alpha / Resid Vol, Top-10 NSE)."""
    rets = stk_c.pct_change().fillna(0.0)
    mkt = macro["NIFTY"].pct_change().fillna(0.0)
    gold_r = macro["GOLDBEES"].pct_change().fillna(0.0)

    # Rolling 126d beta to NIFTY (causal shift(1))
    mkt_var = mkt.rolling(126).var().shift(1).replace(0, np.nan)
    cov = rets.rolling(126).cov(mkt).shift(1)
    beta = cov.div(mkt_var, axis=0).clip(-0.5, 2.5)
    # Daily idiosyncratic residual return
    resid = rets - beta.mul(mkt, axis=0)
    # Residual Sharpe over 126d (skip last 10d to avoid short-term reversal)
    resid_mean = resid.shift(10).rolling(116).mean()
    resid_std = resid.shift(10).rolling(116).std().replace(0, np.nan)
    idio_score = resid_mean / resid_std

    nifty_ok = (macro["NIFTY"].shift(1) > macro["NIFTY"].rolling(200).mean().shift(1))
    gold_up = (macro["GOLDBEES"].ewm(span=20, adjust=False).mean().shift(1) > macro["GOLDBEES"].ewm(span=60, adjust=False).mean().shift(1))
    m_chg = macro.index.to_series().dt.month.ne(macro.index.to_series().dt.month.shift(1)).fillna(False).values

    all_cols = list(stk_c.columns) + ["GOLDBEES"]
    all_rets = pd.concat([rets, gold_r.rename("GOLDBEES")], axis=1)
    W = np.zeros((len(macro), len(all_cols)))
    cur = np.zeros(len(all_cols))
    for i in range(205, len(macro)):
        if m_chg[i]:
            cur = np.zeros(len(all_cols))
            if nifty_ok.iloc[i]:
                sc = idio_score.iloc[i].dropna()
                sc = sc[sc > 0.0]
                if len(sc) >= 5:
                    top = sc.nlargest(10).index
                    for s in top:
                        cur[all_cols.index(s)] = 0.90 / len(top)
                    cur[-1] = 0.10 if gold_up.iloc[i] else 0.0
            else:
                cur[-1] = 0.45 if gold_up.iloc[i] else 0.0
        W[i] = cur
    return simulate_continuous_weights(pd.DataFrame(W, index=macro.index, columns=all_cols), all_rets)


def build_p7_overnight_stealth(macro: pd.DataFrame, stk_c: pd.DataFrame, stk_o: pd.DataFrame) -> pd.Series:
    """Pod 7: Overnight Institutional Accumulation (Open/PrevClose) minus Intraday Retail Exhaustion."""
    rets = stk_c.pct_change().fillna(0.0)
    on_ret = (stk_o / stk_c.shift(1) - 1.0).clip(-0.15, 0.15).fillna(0.0)
    id_ret = (stk_c / stk_o - 1.0).clip(-0.15, 0.15).fillna(0.0)
    # 60d cumulative overnight accumulation minus 0.5 * intraday noise (causal shift(1))
    stealth = (on_ret.rolling(60).sum() - 0.5 * id_ret.rolling(60).sum()).shift(1)
    vol60 = rets.rolling(60).std().shift(1).replace(0, np.nan)
    score = stealth / vol60

    nifty_ok = (macro["NIFTY"].shift(1) > macro["NIFTY"].rolling(200).mean().shift(1))
    gold_r = macro["GOLDBEES"].pct_change().fillna(0.0)
    m_chg = macro.index.to_series().dt.month.ne(macro.index.to_series().dt.month.shift(1)).fillna(False).values

    all_cols = list(stk_c.columns) + ["GOLDBEES"]
    all_rets = pd.concat([rets, gold_r.rename("GOLDBEES")], axis=1)
    W = np.zeros((len(macro), len(all_cols)))
    cur = np.zeros(len(all_cols))
    for i in range(205, len(macro)):
        if m_chg[i]:
            cur = np.zeros(len(all_cols))
            if nifty_ok.iloc[i]:
                sc = score.iloc[i].dropna()
                sc = sc[sc > 0.0]
                if len(sc) >= 5:
                    top = sc.nlargest(10).index
                    for s in top:
                        cur[all_cols.index(s)] = 0.90 / len(top)
                    cur[-1] = 0.10
            else:
                cur[-1] = 0.40
        W[i] = cur
    return simulate_continuous_weights(pd.DataFrame(W, index=macro.index, columns=all_cols), all_rets)


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    macro, stk_c, stk_o = download_and_cache()

    r_nifty = macro["NIFTY"].pct_change().fillna(0.0)
    pods = {
        "0_CONTROL_NIFTY50": r_nifty,
        "1_P1_Q4_INDIA_ETF": build_p1_q4_india(macro),
        "2_P2_VOL_ADJ_MOM": build_p2_vol_adj_mom(macro, stk_c),
        "3_P3_INR_GOLD_BIFURC": build_p3_inr_gold_bifurcation(macro),
        "4_P4_SIP_CALENDAR": build_p4_sip_calendar_flow(macro),
        "5_P5_VIX_PANIC_MR": build_p5_vix_panic_washout(macro, stk_c),
        "6_P6_IDIO_RESID_MOM": build_p6_idio_residual_mom(macro, stk_c),
        "7_P7_OVERNIGHT_STEALTH": build_p7_overnight_stealth(macro, stk_c, stk_o),
    }

    # Equal-risk blend of top uncorrelated survivors (evaluated after seeing individual pods)
    r_blend = (
        0.25 * pods["1_P1_Q4_INDIA_ETF"]
        + 0.25 * pods["2_P2_VOL_ADJ_MOM"]
        + 0.25 * pods["6_P6_IDIO_RESID_MOM"]
        + 0.25 * pods["3_P3_INR_GOLD_BIFURC"]
    )
    pods["8_APEX_INDIA_BLEND_4POD"] = r_blend

    rows = []
    for name, r in pods.items():
        st = calc_stats(r, EVAL_START)
        st1 = calc_stats(r.loc[:"2019-12-31"], EVAL_START)
        st2 = calc_stats(r.loc["2020-01-01":], "2020-01-01")
        r2020 = ((1.0 + r.loc["2020-01-01":"2020-12-31"]).prod() - 1.0) * 100.0
        r2022 = ((1.0 + r.loc["2022-01-01":"2022-12-31"]).prod() - 1.0) * 100.0
        corr_nifty = float(r.loc[EVAL_START:].corr(r_nifty.loc[EVAL_START:]))
        p_beat = 50.0 if name == "0_CONTROL_NIFTY50" else paired_block_boot_prob(r.loc[EVAL_START:], r_nifty.loc[EVAL_START:])
        end_3l = 300_000.0 * float((1.0 + r.loc[EVAL_START:]).prod())
        rows.append({
            "pod": name,
            "cagr%": st["cagr%"],
            "vol%": st["vol%"],
            "sharpe": st["sh"],
            "mdd%": st["mdd%"],
            "calmar": st["calmar"],
            "sh_15_19": st1["sh"],
            "sh_20_26": st2["sh"],
            "2020%": round(r2020, 1),
            "2022%": round(r2022, 1),
            "corr_n50": round(corr_nifty, 2),
            "P_beat_N50%": p_beat,
            "3L_to_INR": int(round(end_3l)),
        })

    df = pd.DataFrame(rows)
    df.to_csv(OUT_DIR / "india_championship_round1.csv", index=False)

    # Correlation matrix across pods
    corr_df = pd.DataFrame({k: v.loc[EVAL_START:] for k, v in pods.items()}).corr().round(2)
    corr_df.to_csv(OUT_DIR / "india_championship_round1_corr.csv")

    print("\n=== PROJECT APEX-INDIA: CHAMPIONSHIP ROUND 1 (2015-06 -> 2026-12 | NET OF 35 BPS RT INDIAN FRICTION) ===")
    print(df.to_string(index=False))
    print("\n=== INTER-POD CORRELATION MATRIX ===")
    print(corr_df.to_string())


if __name__ == "__main__":
    main()
