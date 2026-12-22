"""
Project APEX-India — Championship Round 5A: M2_VARIANCE_RATIO (1.0x / 1.5x / 2.0x Regime-Gated MTF) + P4 SIP Blend.
Runs on the Dynamic Top-80 Turnover Universe (incl. all 25 fallen angels), net of 35 bps RT + exact 14.6%/yr MTF interest.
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

OUT_DIR = REPO / "results"


def run_m2_vr_mtf(
    macro: pd.DataFrame,
    stk_c: pd.DataFrame,
    elig: pd.DataFrame,
    top_n: int = 10,
    mtf_lev: float = 1.0,
) -> pd.Series:
    rets = stk_c.pct_change().fillna(0.0)
    gold_r = macro["GOLDBEES"].pct_change().fillna(0.0)
    nifty = macro["NIFTY"]
    nifty_ok = (nifty.shift(1) > nifty.rolling(200).mean().shift(1))
    nifty_strong = nifty_ok & (nifty.ewm(span=20, adjust=False).mean().shift(1) > nifty.ewm(span=60, adjust=False).mean().shift(1))
    gold_up = (macro["GOLDBEES"].ewm(span=20, adjust=False).mean().shift(1) > macro["GOLDBEES"].ewm(span=60, adjust=False).mean().shift(1))

    # Lo-MacKinlay Variance Ratio VR(5) Persistence-Weighted Momentum (strictly causal)
    r6 = (stk_c.shift(10) / stk_c.shift(126) - 1.0)
    r12 = (stk_c.shift(10) / stk_c.shift(252) - 1.0)
    vol60 = rets.rolling(60).std().shift(1) * np.sqrt(252.0)
    vol_mom = (0.5 * r6 + 0.5 * r12) / vol60.replace(0, np.nan)
    r5 = stk_c.pct_change(5).fillna(0.0)
    vr5 = (r5.rolling(126).var().shift(1) / (5.0 * rets.rolling(126).var().shift(1).replace(0, np.nan))).clip(0.2, 2.5)
    vr_score = (vol_mom * (vr5 - 0.85).clip(lower=0.0)).where(r6 > 0.0, np.nan)

    idx = macro.index
    m_chg = idx.to_series().dt.month.ne(idx.to_series().dt.month.shift(1)).fillna(False).values

    all_cols = list(stk_c.columns) + ["GOLDBEES"]
    all_rets = pd.concat([rets, gold_r.rename("GOLDBEES")], axis=1)
    W = np.zeros((len(idx), len(all_cols)))
    cur = np.zeros(len(all_cols))
    for i in range(255, len(idx)):
        if m_chg[i]:
            cur = np.zeros(len(all_cols))
            if nifty_ok.iloc[i]:
                sc = vr_score.iloc[i].where(elig.iloc[i]).dropna()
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


def main():
    macro, _, _ = download_and_cache()
    stk_c, _, stk_v = load_dynamic_pool(macro.index)
    elig = compute_dynamic_eligible_mask(stk_c, stk_v, top_k_liq=80)
    r_nifty = macro["NIFTY"].pct_change().fillna(0.0)
    r_p4 = build_p4_sip_calendar_flow(macro)

    r_vr_10 = run_m2_vr_mtf(macro, stk_c, elig, top_n=10, mtf_lev=1.0)
    r_vr_15 = run_m2_vr_mtf(macro, stk_c, elig, top_n=10, mtf_lev=1.5)
    r_vr_20 = run_m2_vr_mtf(macro, stk_c, elig, top_n=10, mtf_lev=2.0)

    contenders = {
        "0_CONTROL_NIFTY50": r_nifty,
        "1_M2_VR_1.0X_DYNAMIC": r_vr_10,
        "2_M2_VR_1.5X_MTF_DYNAMIC": r_vr_15,
        "3_M2_VR_2.0X_MTF_DYNAMIC": r_vr_20,
        "4_BLEND_70_VR15_30_P4SIP": 0.70 * r_vr_15 + 0.30 * r_p4,
        "5_BLEND_70_VR20_30_P4SIP": 0.70 * r_vr_20 + 0.30 * r_p4,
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

    df = pd.DataFrame(rows)
    df.to_csv(OUT_DIR / "india_championship_round5a_vr_mtf.csv", index=False)
    print("\n=== ROUND 5A: M2_VARIANCE_RATIO (DYNAMIC TOP-80 + FALLEN ANGELS) + REGIME-GATED ZERODHA MTF ===")
    print(df.to_string(index=False))


if __name__ == "__main__":
    main()
