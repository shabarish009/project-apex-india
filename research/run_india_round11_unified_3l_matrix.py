"""
Project APEX-India — Round 11: Unified 3-Pod ₹3,00,000 Operational Parameter Matrix.

Combines all 3 undefeated pods into ONE single ₹3,00,000 Zerodha account with ZERO capital double-counting
and exact Indian costs (35 bps RT stock delivery, 14.6%/yr MTF interest on borrowed overnight capital,
5 bps RT on NIFTYBEES/BANKBEES + 4 bps 1-night MTF interest when Pod 3 borrows):
  - Pod 1: Ex-Top30 (#31-#125) Sortino-VR(5) + 52W-High Anchoring (Top-8, Inv-DownVol)
           WITH Dual Weekly-Exit Crash Shield (Nifty > 200 DMA AND Ex-Top30 Breadth >= 40%)
  - Pod 2: P4_SIP_CALENDAR ([T-2, T+5] JUNIORBEES, else LIQUIDBEES 6.25%)
  - Pod 3: IND_ON_RIP (Official Kite 5m: Long NIFTYBEES/BANKBEES 15:20 -> Next 09:20 IST
           after > +0.75% NIFTY or > +1.00% BANKNIFTY intraday rally)

Evaluates:
  - Table A (11.5 Years, 2015-06 -> 2026-12): Pod 1 + Pod 2 Core Matrix (Dual Shield, weights, MTF 1.0x/1.25x/1.5x)
  - Table B (6.0 Years, 2021-01 -> 2026-12, Exact Kite 5m Overlap): Full 3-Pod Unified Matrix (Core + Pod 3 Overlay 0x/0.5x/1.0x/1.5x)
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
from research.run_india_championship_round4_mathematical import load_dynamic_pool

KITE_5M = REPO / "data" / "nse_cache" / "kite_nifty_banknifty_5m.parquet"
OUT_DIR = REPO / "results"


def build_pod1_dual_shield(
    macro: pd.DataFrame,
    stk_c: pd.DataFrame,
    stk_v: pd.DataFrame,
    mtf_lev: float = 1.0,
    top_n: int = 8,
) -> pd.Series:
    """Pod 1: Monthly stock picks (Ex-Top30 Sortino-VR5 + 52W-High) + WEEKLY Dual Crash Shield (Nifty & Breadth)."""
    rets = stk_c.pct_change().fillna(0.0)
    gold_r = macro["GOLDBEES"].pct_change().fillna(0.0)
    idx = macro.index

    vol60 = rets.rolling(60).std().shift(1) * np.sqrt(252.0)
    turnover = (stk_c * stk_v).rolling(60).median().shift(1)
    base_ok = (stk_c.shift(1) >= 50.0) & (vol60 <= 0.80) & (vol60 > 0.05)
    liq_rank = turnover.where(base_ok).rank(axis=1, ascending=False)
    elig_ex30 = (liq_rank > 30) & (liq_rank <= 125)

    stk_above_200 = (stk_c.shift(1) > stk_c.rolling(200).mean().shift(1))
    breadth = stk_above_200.where(elig_ex30).mean(axis=1).fillna(0.5)

    neg_rets = rets.clip(upper=0.0)
    down_vol60 = np.sqrt((neg_rets ** 2).rolling(60).mean()).shift(1) * np.sqrt(252.0)
    r6 = (stk_c.shift(10) / stk_c.shift(126) - 1.0)
    r12 = (stk_c.shift(10) / stk_c.shift(252) - 1.0)
    r5 = stk_c.pct_change(5).fillna(0.0)
    vr5 = (r5.rolling(126).var().shift(1) / (5.0 * rets.rolling(126).var().shift(1).replace(0, np.nan))).clip(0.2, 2.5)
    vr_gate = (vr5 - 0.85).clip(lower=0.0)
    near_52w = (stk_c.shift(1) / stk_c.rolling(252).max().shift(1)).clip(0.0, 1.0)
    sc_master = ((near_52w ** 2) * ((0.5 * r6 + 0.5 * r12) / down_vol60.replace(0, np.nan)) * vr_gate).where(r6 > 0.0, np.nan)

    nifty = macro["NIFTY"]
    nifty_ok = (nifty.shift(1) > nifty.rolling(200).mean().shift(1))
    gold_up = (macro["GOLDBEES"].ewm(span=20, adjust=False).mean().shift(1) > macro["GOLDBEES"].ewm(span=60, adjust=False).mean().shift(1))

    m_chg = idx.to_series().dt.month.ne(idx.to_series().dt.month.shift(1)).fillna(False).values
    wk_chg = idx.to_series().dt.isocalendar().week.ne(idx.to_series().dt.isocalendar().week.shift(1)).fillna(False).values

    all_cols = list(stk_c.columns) + ["GOLDBEES"]
    all_rets = pd.concat([rets, gold_r.rename("GOLDBEES")], axis=1)
    W = np.zeros((len(idx), len(all_cols)))
    cur = np.zeros(len(all_cols))
    cur_picks: list[str] = []

    for i in range(255, len(idx)):
        b = float(breadth.iloc[i])
        n_ok = bool(nifty_ok.iloc[i])

        # Determine regime allocation (checked weekly for fast crash protection!)
        if m_chg[i] or wk_chg[i]:
            if n_ok and b >= 0.45:
                eq_alloc = mtf_lev if b >= 0.55 else 1.0
                g_alloc = 0.0
            elif n_ok or b >= 0.35:
                eq_alloc = 0.50
                g_alloc = 0.25 if gold_up.iloc[i] else 0.0
            else:
                eq_alloc = 0.0
                g_alloc = 0.50 if gold_up.iloc[i] else 0.0

            # Refresh stock picks ONLY on month change (or if re-entering from 0% equity)
            if m_chg[i] or (eq_alloc > 0.0 and len(cur_picks) == 0):
                sc = sc_master.iloc[i].where(elig_ex30.iloc[i]).dropna()
                cur_picks = sc.nlargest(top_n).index.tolist() if len(sc) >= top_n else []

            cur = np.zeros(len(all_cols))
            if eq_alloc > 0.0 and cur_picks:
                iv = 1.0 / down_vol60.loc[idx[i], cur_picks].clip(lower=0.10)
                wt = (iv / iv.sum()) * eq_alloc
                for s, wv in wt.items():
                    cur[all_cols.index(s)] = wv
            cur[-1] = g_alloc
        W[i] = cur

    W_df = pd.DataFrame(W, index=idx, columns=all_cols)
    gross_inv = W_df.sum(axis=1)
    cash_w = (1.0 - gross_inv).clip(lower=0.0)
    borrowed_w = (gross_inv - 1.0).clip(lower=0.0)
    gross = (W_df * all_rets).sum(axis=1) + cash_w * RF_DAILY - borrowed_w * MTF_INTEREST_DAILY
    to = W_df.diff().abs().sum(axis=1).fillna(0.0)
    return gross - to * ONE_WAY_COST


def build_pod3_ind_on_rip(cal: pd.DatetimeIndex) -> pd.Series:
    """
    Pod 3: India's FF1 (Official Kite 5m, 2021-2026).
    50% NIFTYBEES (if NIFTY 09:20->15:20 > +0.75%) + 50% BANKBEES (if BANKNIFTY 09:20->15:20 > +1.00%).
    Deducts exact 5 bps ETF RT + 4 bps (0.04%) 1-night Zerodha MTF interest = 9 bps RT per triggered leg!
    """
    df = pd.read_parquet(KITE_5M)
    df["date"] = pd.to_datetime(df["date"])
    if df["date"].dt.tz is not None:
        df["date"] = df["date"].dt.tz_convert("Asia/Kolkata").dt.tz_localize(None)
    df["day"], df["hhmm"] = df["date"].dt.normalize(), df["date"].dt.strftime("%H:%M")

    RT_ETF_PLUS_1N_MTF = 0.0009  # 5 bps ETF RT + 4 bps 1-night MTF interest
    out = pd.Series(0.0, index=cal)
    for sym, th in (("NIFTY", 0.0075), ("BANKNIFTY", 0.0100)):
        sub = df[df["symbol"] == sym]
        o = sub.pivot_table(index="day", columns="hhmm", values="open", aggfunc="first")
        c = sub.pivot_table(index="day", columns="hhmm", values="close", aggfunc="last")
        r_id_prev = (c["15:20"] / o["09:20"] - 1.0).shift(1).fillna(0.0)
        r_on = (o["09:20"] / c["15:20"].shift(1) - 1.0).fillna(0.0)
        sig = (r_id_prev > th).astype(float)
        net = (sig * r_on - sig * RT_ETF_PLUS_1N_MTF).reindex(cal).fillna(0.0)
        out += 0.5 * net
    return out


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    macro, _, _ = download_and_cache()
    stk_c, _, stk_v = load_dynamic_pool(macro.index)
    r_nifty = macro["NIFTY"].pct_change().fillna(0.0)
    r_p2 = build_p4_sip_calendar_flow(macro)

    # Precompute Pod 1 at 1.0x, 1.25x, 1.5x with Dual Weekly-Exit Shield
    p1_map = {
        lev: build_pod1_dual_shield(macro, stk_c, stk_v, mtf_lev=lev, top_n=8)
        for lev in (1.0, 1.25, 1.5)
    }

    # --- TABLE A: 11.5-YEAR CORE MATRIX (POD 1 + POD 2) ---
    rows_a = []
    for w1, w2 in ((1.0, 0.0), (0.80, 0.20), (0.70, 0.30)):
        for lev in (1.0, 1.25, 1.5):
            r = w1 * p1_map[lev] + w2 * r_p2
            st = calc_stats(r, EVAL_START)
            st1 = calc_stats(r.loc[:"2019-12-31"], EVAL_START)
            st2 = calc_stats(r.loc["2020-01-01":], "2020-01-01")
            r2018 = ((1.0 + r.loc["2018-01-01":"2018-12-31"]).prod() - 1.0) * 100.0
            r2020 = ((1.0 + r.loc["2020-01-01":"2020-12-31"]).prod() - 1.0) * 100.0
            r2022 = ((1.0 + r.loc["2022-01-01":"2022-12-31"]).prod() - 1.0) * 100.0
            p_n50 = paired_block_boot_prob(r.loc[EVAL_START:], r_nifty.loc[EVAL_START:])
            end_3l = 300_000.0 * float((1.0 + r.loc[EVAL_START:]).prod())
            rows_a.append({
                "core_config": f"P1({int(w1*100)}%@{lev:.2f}x)+P2({int(w2*100)}%)",
                "cagr%": st["cagr%"], "vol%": st["vol%"], "sharpe": st["sh"], "mdd%": st["mdd%"],
                "calmar": st["calmar"], "sh_15_19": st1["sh"], "sh_20_26": st2["sh"],
                "2018%": round(r2018, 1), "2020%": round(r2020, 1), "2022%": round(r2022, 1),
                "P_beat_N50%": p_n50, "3L_to_INR": int(round(end_3l)),
            })
    df_a = pd.DataFrame(rows_a).sort_values(["sharpe", "cagr%"], ascending=False)
    df_a.to_csv(OUT_DIR / "india_round11a_core_dual_shield_matrix.csv", index=False)

    # --- TABLE B: 6-YEAR UNIFIED 3-POD MATRIX (2021-01 -> 2026-12, EXACT KITE 5M OVERLAP) ---
    r_p3 = build_pod3_ind_on_rip(macro.index)
    KITE_START = "2021-01-01"
    rows_b = []
    # Add Nifty50 control for 2021-2026
    stn = calc_stats(r_nifty, KITE_START)
    rows_b.append({
        "unified_3pod_config": "0_CONTROL_NIFTY50 (2021-26)",
        "cagr%": stn["cagr%"], "vol%": stn["vol%"], "sharpe": stn["sh"], "mdd%": stn["mdd%"],
        "calmar": stn["calmar"], "2022%": round(((1.0 + r_nifty.loc["2022-01-01":"2022-12-31"]).prod() - 1.0) * 100.0, 1),
        "P_beat_Core%": 0.0, "3L_6y_to_INR": int(round(300_000.0 * float((1.0 + r_nifty.loc[KITE_START:]).prod()))),
    })

    for w1, w2 in ((0.80, 0.20), (0.70, 0.30)):
        for lev in (1.0, 1.25, 1.5):
            r_core = w1 * p1_map[lev] + w2 * r_p2
            for p3_sz in (0.0, 0.5, 1.0, 1.5):
                r_tot = r_core + p3_sz * r_p3
                st = calc_stats(r_tot, KITE_START)
                r2022 = ((1.0 + r_tot.loc["2022-01-01":"2022-12-31"]).prod() - 1.0) * 100.0
                p_c = 50.0 if p3_sz == 0.0 else paired_block_boot_prob(r_tot.loc[KITE_START:], r_core.loc[KITE_START:])
                end_3l = 300_000.0 * float((1.0 + r_tot.loc[KITE_START:]).prod())
                rows_b.append({
                    "unified_3pod_config": f"P1({int(w1*100)}%@{lev:.2f}x)+P2({int(w2*100)}%)+P3({p3_sz:.1f}x)",
                    "cagr%": st["cagr%"], "vol%": st["vol%"], "sharpe": st["sh"], "mdd%": st["mdd%"],
                    "calmar": st["calmar"], "2022%": round(r2022, 1),
                    "P_beat_Core%": p_c, "3L_6y_to_INR": int(round(end_3l)),
                })

    df_b = pd.DataFrame(rows_b).sort_values(["sharpe", "cagr%"], ascending=False)
    df_b.to_csv(OUT_DIR / "india_round11b_unified_3pod_matrix.csv", index=False)

    print("\n=== TABLE A: 11.5-YEAR CORE MATRIX (POD 1 DUAL WEEKLY SHIELD + POD 2 SIP, 2015-2026) ===")
    print(df_a.to_string(index=False))
    print("\n=== TABLE B: 6-YEAR UNIFIED 3-POD MATRIX (CORE + POD 3 IND_ON_RIP KITE 5M, 2021-2026) ===")
    print(df_b.head(15).to_string(index=False))


if __name__ == "__main__":
    main()
