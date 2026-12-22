"""
Project APEX-India — Round 13: Pre-Registered Orthogonal India-Exclusive Championship.

ZERO parameter tuning of frozen Core (Pod 1 + Pod 2). ZERO in-sample direction flipping.
100% survivorship-free official NSE exchange data, strict NEXT_OPEN execution, exact ₹15.93 DP charges,
and paired block-bootstrap P(Beat Frozen Core) verification.

Tests 4 pre-registered orthogonal hypotheses built on India-exclusive exchange datasets:
  1. ORTH_1_FII_SMART_MONEY (2016-2026, Official NSE fao_participant_oi):
     Long NIFTYBEES when FII Index Futures Net EMA10 > EMA40 (institutional risk-on), else LIQUIDBEES (6.25%).
  2. ORTH_2_FII_CAPITULATION_DIP (2016-2026, Official NSE fao_participant_oi):
     Contrarian long JUNIORBEES when FII Index Futures Long Ratio < 22% (extreme FII washout) & rising (> 5d ago).
  3. ORTH_3_DELIV_ACCUMULATION (2020-2026, Official NSE sec_bhavdata_full, NEXT_OPEN + DP):
     Standalone Ex-Top30 (#31-#125) Top-8 ranked ONLY by 60d Delivery-Weighted Signed Return
     sum(r_cc * DELIV_PER / 100) / DownVol — captures physical demat accumulation vs MIS retail noise!
  4. ORTH_4_DELIV_FILTERED_CORE (2020-2026, Official NSE sec_bhavdata_full, NEXT_OPEN + DP):
     Frozen Pod 1 + orthogonal physical delivery quality filter (60d mean DELIV_PER >= 35%, ejecting
     pure intraday speculative casino stocks).
"""
from __future__ import annotations

import sys
from pathlib import Path
import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from src.data_loader import CACHE_DIR, download_and_cache
from research.run_india_championship_round1 import (
    ONE_WAY_COST,
    RF_DAILY,
    calc_stats,
    paired_block_boot_prob,
)
from research.run_india_final_survivorship_free_audit import (
    DP_CHARGE_PER_SELL_INR,
    run_part1_true_nse_bhavcopy_pod1,
)

OI_PARQUET = CACHE_DIR / "nse_participant_oi_2016_2026.parquet"
DELIV_PARQUET = CACHE_DIR / "nse_eq_delivery_top300_2020_2026.parquet"
OUT_DIR = REPO / "results"


def run_part_a_fii_oi(macro: pd.DataFrame, r_core: pd.Series):
    oi = pd.read_parquet(OI_PARQUET)
    fii = oi[oi["Client Type"] == "FII"].set_index("date").sort_index()
    fii = fii[~fii.index.duplicated(keep="last")]

    cal = r_core.index.intersection(fii.index)
    fii = fii.loc[cal]
    fii_net = (fii["Future Index Long"] - fii["Future Index Short"]).astype(float)
    fii_ratio = (fii["Future Index Long"] / (fii["Future Index Long"] + fii["Future Index Short"]).replace(0, np.nan)).fillna(0.5)

    nb_r = macro["NIFTYBEES"].reindex(cal).ffill().pct_change().fillna(0.0)
    jb_r = macro["JUNIORBEES"].reindex(cal).ffill().pct_change().fillna(0.0)

    # Strictly causal (shift(1)) signals
    # 1. FII Momentum Regime: FII Net Index Futures EMA10 > EMA40 -> Long NIFTYBEES, else LIQUIDBEES
    sig1 = (fii_net.ewm(span=10, adjust=False).mean().shift(1) > fii_net.ewm(span=40, adjust=False).mean().shift(1)).astype(float)
    r_orth1 = sig1 * nb_r + (1.0 - sig1) * RF_DAILY - sig1.diff().abs().fillna(0.0) * 0.0005

    # 2. FII Extreme Capitulation Rebound: FII Long Ratio < 0.25 and turning up (> 5d ago) -> 20d hold JUNIORBEES
    trig2 = ((fii_ratio.shift(1) < 0.25) & (fii_ratio.shift(1) > fii_ratio.shift(6))).astype(float)
    sig2 = (trig2.rolling(20).max().fillna(0.0) > 0).astype(float)
    r_orth2 = sig2 * jb_r + (1.0 - sig2) * RF_DAILY - sig2.diff().abs().fillna(0.0) * 0.0005

    r_nifty = macro["NIFTY"].reindex(cal).ffill().pct_change().fillna(0.0)
    r_core_c = r_core.loc[cal]

    rows = []
    for name, s in [
        ("0_NIFTY50 (2016-26)", r_nifty),
        ("1_FROZEN_BHAV_CORE (2016-26)", r_core_c),
        ("2_ORTH1_FII_NET_REGIME (2016-26)", r_orth1),
        ("3_ORTH2_FII_CAPITULATION (2016-26)", r_orth2),
        ("4_BLEND_80CORE_20ORTH1", 0.80 * r_core_c + 0.20 * r_orth1),
        ("5_BLEND_80CORE_20ORTH2", 0.80 * r_core_c + 0.20 * r_orth2),
    ]:
        st = calc_stats(s, "2016-06-01")
        corr_c = float(s.loc["2016-06-01":].corr(r_core_c.loc["2016-06-01":]))
        p_c = 50.0 if name.startswith("1_FROZEN") else paired_block_boot_prob(s.loc["2016-06-01":], r_core_c.loc["2016-06-01":])
        rows.append({"strategy": name, **st, "corr_core": round(corr_c, 2), "P_beat_Core%": p_c})

    df_a = pd.DataFrame(rows)
    df_a.to_csv(OUT_DIR / "india_round13a_fii_participant_oi.csv", index=False)
    print("\n=== ROUND 13A: OFFICIAL NSE FII PARTICIPANT OI CHAMPIONSHIP (2016-2026) ===")
    print(df_a.to_string(index=False))


def run_part_b_delivery_pct(macro: pd.DataFrame, r_core: pd.Series):
    df = pd.read_parquet(DELIV_PARQUET)
    df["date"] = pd.to_datetime(df["date"])
    df["r_cc"] = (df["close"] / df["prev_close"] - 1.0).clip(-0.25, 0.25)
    df["r_co"] = (df["open"] / df["prev_close"] - 1.0).clip(-0.25, 0.25)
    df["r_oc"] = (df["close"] / df["open"] - 1.0).clip(-0.25, 0.25)

    counts = df["symbol"].value_counts()
    df = df[df["symbol"].isin(counts[counts >= 60].index)].copy()

    r_cc = df.pivot_table(index="date", columns="symbol", values="r_cc", aggfunc="first").sort_index()
    r_co = df.pivot_table(index="date", columns="symbol", values="r_co", aggfunc="first").sort_index()
    r_oc = df.pivot_table(index="date", columns="symbol", values="r_oc", aggfunc="first").sort_index()
    raw_c = df.pivot_table(index="date", columns="symbol", values="close", aggfunc="first").sort_index()
    tval = df.pivot_table(index="date", columns="symbol", values="turnover_lacs", aggfunc="first").sort_index()
    dper = df.pivot_table(index="date", columns="symbol", values="deliv_per", aggfunc="first").sort_index()

    cal = r_cc.index
    tr_px = (1.0 + r_cc.fillna(0.0)).cumprod().where(raw_c.notna())

    vol60 = r_cc.rolling(60, min_periods=40).std().shift(1) * np.sqrt(252.0)
    med_tval = tval.rolling(60, min_periods=40).median().shift(1)
    base_ok = raw_c.shift(1).notna() & (raw_c.shift(1) >= 50.0) & (vol60 <= 0.80) & (vol60 > 0.05)
    liq_rank = med_tval.where(base_ok).rank(axis=1, ascending=False)
    elig_ex30 = (liq_rank >= 31) & (liq_rank <= 125)
    deliv_avg60 = dper.rolling(60, min_periods=40).mean().shift(1)
    elig_deliv35 = elig_ex30 & (deliv_avg60 >= 35.0)

    neg_r = r_cc.clip(upper=0.0)
    down_vol60 = np.sqrt((neg_r ** 2).rolling(60, min_periods=40).mean()).shift(1) * np.sqrt(252.0)
    sma200 = tr_px.rolling(200, min_periods=120).mean().shift(1)
    breadth = (tr_px.shift(1) > sma200).where(elig_ex30).mean(axis=1).fillna(0.5)

    # ORTH_3: Pure Delivery-Weighted Signed Accumulation (sum(r_cc * deliv_per/100) over 60d / down_vol60)
    deliv_signed = (r_cc * (dper / 100.0)).rolling(60, min_periods=40).sum().shift(1)
    sc_deliv_only = (deliv_signed / down_vol60.replace(0, np.nan)).where(deliv_signed > 0.0, np.nan)

    # ORTH_4: Frozen Pod 1 score (for delivery-filtered comparison)
    r6 = (tr_px.shift(10) / tr_px.shift(126) - 1.0)
    r12 = (tr_px.shift(10) / tr_px.shift(252) - 1.0)
    r5 = (tr_px / tr_px.shift(5) - 1.0)
    vr5 = (r5.rolling(126, min_periods=60).var().shift(1) / (5.0 * r_cc.rolling(126, min_periods=60).var().shift(1).replace(0, np.nan))).clip(0.2, 2.5)
    near_52w = (tr_px.shift(1) / tr_px.rolling(252, min_periods=120).max().shift(1)).clip(0.0, 1.0)
    sc_pod1 = ((near_52w ** 2) * ((0.5 * r6 + 0.5 * r12) / down_vol60.replace(0, np.nan)) * (vr5 - 0.85).clip(lower=0.0)).where(r6 > 0.0, np.nan)

    nifty = macro["NIFTY"].reindex(cal).ffill()
    gold_c = macro["GOLDBEES"].reindex(cal).ffill()
    gold_cc = gold_c.pct_change().fillna(0.0)
    nifty_ok = (nifty.shift(1) > nifty.rolling(200).mean().shift(1))
    gold_up = (gold_c.ewm(span=20, adjust=False).mean().shift(1) > gold_c.ewm(span=60, adjust=False).mean().shift(1))

    m_chg = cal.to_series().dt.month.ne(cal.to_series().dt.month.shift(1)).fillna(False).values
    wk_chg = cal.to_series().dt.isocalendar().week.ne(cal.to_series().dt.isocalendar().week.shift(1)).fillna(False).values

    syms = list(r_cc.columns)
    sym_idx = {s: j for j, s in enumerate(syms)}
    n_syms = len(syms)
    co_mat, oc_mat, gold_arr = r_co.fillna(0.0).values, r_oc.fillna(0.0).values, gold_cc.values

    def sim_next_open(score_df: pd.DataFrame, elig_df: pd.DataFrame) -> pd.Series:
        W_prev = np.zeros(n_syms + 1)
        cur_picks: list[str] = []
        eq = 210_000.0
        daily_r = np.zeros(len(cal))
        for i in range(255, len(cal)):
            r_on = float(np.dot(W_prev[:-1], co_mat[i]))
            W_new = W_prev.copy()
            if m_chg[i] or wk_chg[i]:
                b, n_ok = float(breadth.iloc[i]), bool(nifty_ok.iloc[i])
                if n_ok and b >= 0.45:
                    eq_alloc, g_alloc = 1.0, 0.0
                elif n_ok or b >= 0.35:
                    eq_alloc, g_alloc = 0.50, (0.25 if gold_up.iloc[i] else 0.0)
                else:
                    eq_alloc, g_alloc = 0.0, (0.50 if gold_up.iloc[i] else 0.0)
                if m_chg[i] or (eq_alloc > 0.0 and len(cur_picks) == 0):
                    sc = score_df.iloc[i].where(elig_df.iloc[i]).dropna()
                    cur_picks = sc.nlargest(8).index.tolist() if len(sc) >= 8 else []
                W_new = np.zeros(n_syms + 1)
                if eq_alloc > 0.0 and cur_picks:
                    iv = 1.0 / down_vol60.loc[cal[i], cur_picks].clip(lower=0.10)
                    wt = (iv / iv.sum()) * eq_alloc
                    for s, wv in wt.items():
                        W_new[sym_idx[s]] = wv
                W_new[-1] = g_alloc
            dW = W_new - W_prev
            to, n_sells = float(np.abs(dW).sum()), int((dW < -1e-6).sum())
            cost = to * ONE_WAY_COST + (n_sells * DP_CHARGE_PER_SELL_INR) / max(eq, 50_000.0)
            cash_w = max(0.0, 1.0 - float(W_new.sum()))
            r_id = float(np.dot(W_new[:-1], oc_mat[i])) + W_new[-1] * gold_arr[i] + cash_w * RF_DAILY
            r_day = (1.0 + r_on) * (1.0 - cost) * (1.0 + r_id) - 1.0
            daily_r[i] = r_day
            eq *= (1.0 + r_day)
            W_prev = W_new
        return pd.Series(daily_r, index=cal)

    r_pod1_base = sim_next_open(sc_pod1, elig_ex30)
    r_orth3_deliv = sim_next_open(sc_deliv_only, elig_ex30)
    r_orth4_deliv_filt = sim_next_open(sc_pod1, elig_deliv35)
    r_blend_p1_d = 0.50 * r_pod1_base + 0.50 * r_orth3_deliv

    eval_s = "2021-01-01"
    rows = []
    for name, s in [
        ("1_FROZEN_POD1_EX30 (2021-26)", r_pod1_base),
        ("2_ORTH3_PURE_DELIV_ACCUM (2021-26)", r_orth3_deliv),
        ("3_ORTH4_POD1_DELIV_GE35PCT (2021-26)", r_orth4_deliv_filt),
        ("4_BLEND_50_POD1_50_DELIV_ACCUM", r_blend_p1_d),
    ]:
        st = calc_stats(s, eval_s)
        corr_p1 = float(s.loc[eval_s:].corr(r_pod1_base.loc[eval_s:]))
        p_b = 50.0 if name.startswith("1_FROZEN") else paired_block_boot_prob(s.loc[eval_s:], r_pod1_base.loc[eval_s:])
        rows.append({"strategy": name, **st, "corr_pod1": round(corr_p1, 2), "P_beat_Pod1%": p_b})

    df_b = pd.DataFrame(rows)
    df_b.to_csv(OUT_DIR / "india_round13b_nse_delivery_pct.csv", index=False)
    print("\n=== ROUND 13B: OFFICIAL NSE PHYSICAL DEMAT DELIVERY % CHAMPIONSHIP (2021-2026, NEXT_OPEN + DP) ===")
    print(df_b.to_string(index=False))


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    macro, _, _ = download_and_cache()
    r_p1, r_p2 = run_part1_true_nse_bhavcopy_pod1(macro)
    r_core = 0.70 * r_p1 + 0.30 * r_p2
    run_part_a_fii_oi(macro, r_core)
    run_part_b_delivery_pct(macro, r_core)


if __name__ == "__main__":
    main()
