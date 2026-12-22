"""
Project APEX-India — Championship Round 9: Deep India Market Plumbing & Asymmetric Mathematical Alpha.

Breaks out of textbook TA echo chambers and tests 2 distinct institutional frontiers:

PART A — Official Zerodha Kite Connect 5-Minute Plumbing (215,345 bars, 2021-2026, NIFTY & BANKNIFTY):
  1. PLUMB_1_RMS_SQUARE_OFF   : 15:15->15:25 IST Broker MIS Auto-Square-Off Cascade (|r(09:15->15:10)| > 0.75%)
  2. PLUMB_2_VWAP_MOC_SIP     : 15:00->15:25 IST NSE 30-Min VWAP Close on MF SIP days ([T-2, T+5])
  3. PLUMB_3_OVERNIGHT_ONLY   : Lou-Polk-Skouras Tug-of-War: Hold ONLY Overnight (15:20 -> Next 09:20 IST)
  4. PLUMB_4_INTRADAY_ONLY    : Hold ONLY Intraday (09:20 -> 15:20 IST) — contrast vs Overnight
  5. PLUMB_5_TREND_OVERNIGHT  : Overnight (15:20 -> Next 09:20 IST) ONLY when EMA20 > EMA60 (zero intraday retail churn)

PART B — Asymmetric Mathematical Alpha & Small-Capital Edge (Dynamic Pool w/ 25 Fallen Angels, 2015-2026, 35 bps RT):
  6. MATH_1_SORTINO_VR5       : Downside Semi-Variance Momentum (does NOT penalize upside breakout vol!) x VR(5)
  7. MATH_2_52WK_HIGH_VR5     : George-Hwang Price/52-Week-High Anchoring x VR(5)
  8. MATH_3_EX_TOP30_EDGE     : Small-Capital Liquidity Advantage (exclude crowded Top-30 mega-caps, rank #31-#120)
  9. MATH_4_COMBINED_MATH_1X  : Sortino-VR5 + 52W-High Anchoring (Ex-Top30) + P4_SIP_CALENDAR (0x Lev)
 10. MATH_5_COMBINED_MATH_15X : Same with Regime-Gated 1.5x Zerodha MTF (exact 14.6%/yr interest)
"""
from __future__ import annotations

import sys
from pathlib import Path
import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from src.data_loader import download_and_cache
from research.run_india_championship_round1 import (
    EVAL_START,
    ONE_WAY_COST,
    RF_DAILY,
    build_p4_sip_calendar_flow,
    calc_stats,
    paired_block_boot_prob,
)
from research.run_india_championship_round3_high_cagr import MTF_INTEREST_DAILY
from research.run_india_championship_round4_mathematical import (
    compute_dynamic_eligible_mask,
    load_dynamic_pool,
)

KITE_5M = REPO / "data" / "nse_cache" / "kite_nifty_banknifty_5m.parquet"
OUT_DIR = REPO / "results"


def run_part_a_kite_plumbing():
    df = pd.read_parquet(KITE_5M)
    df["date"] = pd.to_datetime(df["date"])
    if df["date"].dt.tz is not None:
        df["date"] = df["date"].dt.tz_convert("Asia/Kolkata").dt.tz_localize(None)
    df["day"] = df["date"].dt.normalize()
    df["hhmm"] = df["date"].dt.strftime("%H:%M")

    data = {}
    for sym in ("NIFTY", "BANKNIFTY"):
        sub = df[df["symbol"] == sym]
        data[sym] = {
            "o": sub.pivot_table(index="day", columns="hhmm", values="open", aggfunc="first"),
            "c": sub.pivot_table(index="day", columns="hhmm", values="close", aggfunc="last"),
        }
    cal = data["NIFTY"]["o"].index.intersection(data["BANKNIFTY"]["o"].index)
    RT_COST = 0.0005  # 5 bps RT

    results = {}

    # 1. RMS Auto-Square-Off Cascade (15:15->15:25 IST) on >0.75% trend days (2x MIS)
    r1 = pd.Series(0.0, index=cal)
    for sym in ("NIFTY", "BANKNIFTY"):
        o, c = data[sym]["o"].loc[cal], data[sym]["c"].loc[cal]
        r_pre = (c["15:10"] / o["09:15"] - 1.0).fillna(0.0)
        sig = np.where(r_pre.abs() > 0.0075, np.sign(r_pre), 0.0)
        r_rms = (c["15:25"] / o["15:15"] - 1.0).fillna(0.0)
        r1 += 0.5 * 2.0 * pd.Series(sig * r_rms - np.abs(sig) * RT_COST, index=cal)
    results["PLUMB_1_RMS_1515_1525 (2x)"] = r1

    # 2. NSE 30-min VWAP Close on MF SIP days ([T-2, T+5], 15:00->15:25 IST, 2x MIS)
    ym = cal.to_period("M")
    td_in_m = cal.to_series().groupby(ym).cumcount() + 1
    td_from_end = cal.to_series().groupby(ym).cumcount(ascending=False)
    in_sip = ((td_from_end <= 1) | (td_in_m <= 5)).astype(float).values
    r2 = pd.Series(0.0, index=cal)
    for sym in ("NIFTY", "BANKNIFTY"):
        o, c = data[sym]["o"].loc[cal], data[sym]["c"].loc[cal]
        r_vwap = (c["15:25"] / o["15:00"] - 1.0).fillna(0.0)
        r2 += 0.5 * 2.0 * pd.Series(in_sip * r_vwap - in_sip * RT_COST, index=cal)
    results["PLUMB_2_VWAP_MOC_SIP (2x)"] = r2

    # 3 & 4 & 5. Lou-Polk-Skouras Overnight (15:20 -> Next 09:20) vs Intraday (09:20 -> 15:20) on NIFTY (1x, ZERO Yahoo open bugs!)
    no, nc = data["NIFTY"]["o"].loc[cal], data["NIFTY"]["c"].loc[cal]
    # Overnight return realized at 09:20[t] from buying at 15:20[t-1]
    r_on_gross = (no["09:20"] / nc["15:20"].shift(1) - 1.0).fillna(0.0)
    r_id_gross = (nc["15:20"] / no["09:20"] - 1.0).fillna(0.0)
    results["PLUMB_3_NIFTY_OVERNIGHT_GROSS (1x)"] = r_on_gross
    results["PLUMB_4_NIFTY_INTRADAY_GROSS (1x)"] = r_id_gross
    results["PLUMB_3B_NIFTY_OVERNIGHT_NET5bps (1x)"] = r_on_gross - RT_COST

    # Trend-gated Overnight (only when NIFTY close EMA20 > EMA60)
    e20 = nc["15:20"].ewm(span=20, adjust=False).mean().shift(1)
    e60 = nc["15:20"].ewm(span=60, adjust=False).mean().shift(1)
    bull = (e20 > e60).astype(float)
    results["PLUMB_5_TREND_OVERNIGHT_NET (1x)"] = bull * (r_on_gross - RT_COST) + (1.0 - bull) * RF_DAILY

    rows = []
    for name, s in results.items():
        s = s.dropna()
        eq = (1.0 + s).cumprod()
        yrs = len(s) / 252.0
        cagr = (eq.iloc[-1] ** (1.0 / yrs) - 1.0) * 100.0
        sh = (s.mean() / (s.std() + 1e-12)) * np.sqrt(252.0)
        mdd = ((eq / eq.cummax()) - 1.0).min() * 100.0
        sh1 = (s.loc[:"2023-12-31"].mean() / (s.loc[:"2023-12-31"].std() + 1e-12)) * np.sqrt(252.0)
        sh2 = (s.loc["2024-01-01":].mean() / (s.loc["2024-01-01":].std() + 1e-12)) * np.sqrt(252.0)
        rows.append({
            "plumbing_strategy": name,
            "cagr%": round(cagr, 2),
            "sharpe": round(sh, 2),
            "mdd%": round(mdd, 2),
            "sh_21_23": round(sh1, 2),
            "sh_24_26": round(sh2, 2),
        })
    df_a = pd.DataFrame(rows)
    df_a.to_csv(OUT_DIR / "india_round9a_kite_plumbing.csv", index=False)
    print("\n=== ROUND 9A: OFFICIAL KITE 5-MINUTE MARKET PLUMBING (2021-2026, 215,345 BARS) ===")
    print(df_a.to_string(index=False))


def run_part_b_asymmetric_math():
    macro, _, _ = download_and_cache()
    stk_c, _, stk_v = load_dynamic_pool(macro.index)
    rets = stk_c.pct_change().fillna(0.0)
    gold_r = macro["GOLDBEES"].pct_change().fillna(0.0)
    r_nifty = macro["NIFTY"].pct_change().fillna(0.0)
    r_p4 = build_p4_sip_calendar_flow(macro)

    # Dynamic Turnover Masks (strictly causal shift(1))
    vol60 = rets.rolling(60).std().shift(1) * np.sqrt(252.0)
    turnover = (stk_c * stk_v).rolling(60).median().shift(1)
    base_ok = (stk_c.shift(1) >= 50.0) & (vol60 <= 0.80) & (vol60 > 0.05)
    liq_rank = turnover.where(base_ok).rank(axis=1, ascending=False)
    elig_top80 = (liq_rank <= 80)
    elig_ex_top30 = (liq_rank > 30) & (liq_rank <= 125)  # Small-capital edge: skip crowded Nifty Top-30!

    # Asymmetric Downside Semi-Variance (ONLY penalize negative daily returns!)
    neg_rets = rets.clip(upper=0.0)
    down_vol60 = np.sqrt((neg_rets ** 2).rolling(60).mean()).shift(1) * np.sqrt(252.0)
    r6 = (stk_c.shift(10) / stk_c.shift(126) - 1.0)
    r12 = (stk_c.shift(10) / stk_c.shift(252) - 1.0)
    r5 = stk_c.pct_change(5).fillna(0.0)
    vr5 = (r5.rolling(126).var().shift(1) / (5.0 * rets.rolling(126).var().shift(1).replace(0, np.nan))).clip(0.2, 2.5)
    vr_gate = (vr5 - 0.85).clip(lower=0.0)

    # 1. Sortino-VR5 (Asymmetric Downside-Vol Momentum x VR(5))
    sortino_mom = (0.5 * r6 + 0.5 * r12) / down_vol60.replace(0, np.nan)
    sc_sortino_vr = (sortino_mom * vr_gate).where(r6 > 0.0, np.nan)

    # 2. George-Hwang 52-Week High Anchoring x VR(5)
    high_252 = stk_c.rolling(252).max().shift(1)
    near_52w = (stk_c.shift(1) / high_252).clip(0.0, 1.0)
    sc_52w_vr = ((near_52w ** 2) * sortino_mom * vr_gate).where(r6 > 0.0, np.nan)

    # Regime gates (strictly causal)
    nifty = macro["NIFTY"]
    nifty_ok = (nifty.shift(1) > nifty.rolling(200).mean().shift(1))
    nifty_strong = nifty_ok & (nifty.ewm(span=20, adjust=False).mean().shift(1) > nifty.ewm(span=60, adjust=False).mean().shift(1))
    gold_up = (macro["GOLDBEES"].ewm(span=20, adjust=False).mean().shift(1) > macro["GOLDBEES"].ewm(span=60, adjust=False).mean().shift(1))

    idx = macro.index
    m_chg = idx.to_series().dt.month.ne(idx.to_series().dt.month.shift(1)).fillna(False).values
    all_cols = list(stk_c.columns) + ["GOLDBEES"]
    all_rets = pd.concat([rets, gold_r.rename("GOLDBEES")], axis=1)

    def sim(score_df: pd.DataFrame, elig_df: pd.DataFrame, top_n: int = 10, mtf_lev: float = 1.0) -> pd.Series:
        W = np.zeros((len(idx), len(all_cols)))
        cur = np.zeros(len(all_cols))
        for i in range(255, len(idx)):
            if m_chg[i]:
                cur = np.zeros(len(all_cols))
                if nifty_ok.iloc[i]:
                    sc = score_df.iloc[i].where(elig_df.iloc[i]).dropna()
                    if len(sc) >= top_n:
                        top = sc.nlargest(top_n).index
                        lev = mtf_lev if nifty_strong.iloc[i] else 1.0
                        for s in top:
                            cur[all_cols.index(s)] = lev / top_n
                else:
                    cur[-1] = 0.50 if gold_up.iloc[i] else 0.0
            W[i] = cur
        W_df = pd.DataFrame(W, index=idx, columns=all_cols)
        gross_inv = W_df.sum(axis=1)
        cash_w = (1.0 - gross_inv).clip(lower=0.0)
        borrowed_w = (gross_inv - 1.0).clip(lower=0.0)
        gross = (W_df * all_rets).sum(axis=1) + cash_w * RF_DAILY - borrowed_w * MTF_INTEREST_DAILY
        to = W_df.diff().abs().sum(axis=1).fillna(0.0)
        return gross - to * ONE_WAY_COST

    r_sortino_top80 = sim(sc_sortino_vr, elig_top80, top_n=10, mtf_lev=1.0)
    r_52w_top80 = sim(sc_52w_vr, elig_top80, top_n=10, mtf_lev=1.0)
    r_ex30_sortino = sim(sc_sortino_vr, elig_ex_top30, top_n=10, mtf_lev=1.0)
    r_ex30_52w = sim(sc_52w_vr, elig_ex_top30, top_n=10, mtf_lev=1.0)
    r_ex30_52w_top8 = sim(sc_52w_vr, elig_ex_top30, top_n=8, mtf_lev=1.0)
    r_ex30_52w_15x = sim(sc_52w_vr, elig_ex_top30, top_n=10, mtf_lev=1.5)

    contenders = {
        "0_CONTROL_NIFTY50": r_nifty,
        "1_MATH_SORTINO_VR5_TOP80": r_sortino_top80,
        "2_MATH_52WHIGH_VR5_TOP80": r_52w_top80,
        "3_EX_TOP30_SORTINO_VR5_1X": r_ex30_sortino,
        "4_EX_TOP30_52WHIGH_VR5_1X": r_ex30_52w,
        "5_EX_TOP30_52WHIGH_TOP8_1X": r_ex30_52w_top8,
        "6_EX_TOP30_52WHIGH_MTF_1.5X": r_ex30_52w_15x,
        "7_BLEND_70_EX30_1X_30_P4SIP": 0.70 * r_ex30_52w + 0.30 * r_p4,
        "8_BLEND_70_EX30_15X_30_P4SIP": 0.70 * r_ex30_52w_15x + 0.30 * r_p4,
    }

    rows = []
    for name, r in contenders.items():
        st = calc_stats(r, EVAL_START)
        st1 = calc_stats(r.loc[:"2019-12-31"], EVAL_START)
        st2 = calc_stats(r.loc["2020-01-01":], "2020-01-01")
        r2020 = ((1.0 + r.loc["2020-01-01":"2020-12-31"]).prod() - 1.0) * 100.0
        r2022 = ((1.0 + r.loc["2022-01-01":"2022-12-31"]).prod() - 1.0) * 100.0
        p_n50 = 50.0 if name == "0_CONTROL_NIFTY50" else paired_block_boot_prob(r.loc[EVAL_START:], r_nifty.loc[EVAL_START:])
        end_3l = 300_000.0 * float((1.0 + r.loc[EVAL_START:]).prod())
        rows.append({
            "strategy": name,
            "cagr%": st["cagr%"],
            "vol%": st["vol%"],
            "sharpe": st["sh"],
            "mdd%": st["mdd%"],
            "calmar": st["calmar"],
            "sh_15_19": st1["sh"],
            "sh_20_26": st2["sh"],
            "2020%": round(r2020, 1),
            "2022%": round(r2022, 1),
            "P_beat_N50%": p_n50,
            "3L_to_INR": int(round(end_3l)),
        })

    df_b = pd.DataFrame(rows)
    df_b.to_csv(OUT_DIR / "india_round9b_asymmetric_math.csv", index=False)
    print("\n=== ROUND 9B: ASYMMETRIC SORTINO-VR5 + 52W-HIGH ANCHORING + EX-TOP30 SMALL-CAP EDGE (2015-2026) ===")
    print(df_b.to_string(index=False))


if __name__ == "__main__":
    run_part_a_kite_plumbing()
    run_part_b_asymmetric_math()
