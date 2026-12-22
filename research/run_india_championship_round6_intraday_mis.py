"""
Project APEX-India — Championship Round 6: Intraday MIS Forced-Flow (0.0% Interest, 5x Legal Leverage).

Tests 4 mathematically distinct, strictly causal Intraday MIS strategies (09:15 Open -> 15:15 Close,
ZERO overnight hold, ZERO 14.6% MTF interest, exact Indian MIS friction = 12.5 bps RT:
0.025% sell-only STT + txn/SEBI/GST + 5 bps/side slippage) across 11.5 years (2015-2026) on the
Dynamic Point-in-Time Top-80 Turnover Universe (incl. all 25 fallen angels):
  1. MIS_1_VR_GAP_AND_GO   : Institutional Gap-and-Go Drift on VR(5) > 1.0 trending stocks (|gap| > 2.0%)
  2. MIS_2_CHOP_GAP_FADE   : Retail Overreaction Gap-Fade on VR(5) < 0.85 mean-reverting stocks (|gap| > 2.5%)
  3. MIS_3_SIP_INTRADAY    : Forced MF SIP Intraday Long on [T-2, T+5] (Top-5 VR leaders)
  4. MIS_4_VIX_OPEN_REVERS : India VIX > 18 Opening Panic Gap-Down (< -2.0%) Intraday Reversal

Then stacks surviving MIS winners (at conservative <= 2.0x intraday notional, zero overnight risk)
ON TOP OF the locked APEX-INDIA-3L Core (70% M2_VR_1.0X + 30% P4_SIP) on the SAME ₹3,00,000!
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
    build_p4_sip_calendar_flow,
    calc_stats,
    paired_block_boot_prob,
)
from research.run_india_championship_round4_mathematical import (
    compute_dynamic_eligible_mask,
    load_dynamic_pool,
)
from research.run_india_championship_round5a_vr_mtf import run_m2_vr_mtf

OUT_DIR = REPO / "results"
MIS_RT_COST = 0.00125  # 12.5 bps round-trip (0.025% sell STT + txn/GST + 5bps/side slip)


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    macro, _, _ = download_and_cache()
    stk_c, stk_o, stk_v = load_dynamic_pool(macro.index)
    elig = compute_dynamic_eligible_mask(stk_c, stk_v, top_k_liq=80)
    rets = stk_c.pct_change().fillna(0.0)
    r_nifty = macro["NIFTY"].pct_change().fillna(0.0)

    # Strictly causal 09:15 IST gap and 09:15->15:15 intraday return
    prev_c = stk_c.shift(1)
    gap = (stk_o / prev_c - 1.0).clip(-0.15, 0.15)
    id_ret = (stk_c / stk_o - 1.0).clip(-0.15, 0.15).fillna(0.0)

    # Strictly causal VR(5) and 200 DMA (shift(1))
    r5 = stk_c.pct_change(5).fillna(0.0)
    vr5 = (r5.rolling(126).var().shift(1) / (5.0 * rets.rolling(126).var().shift(1).replace(0, np.nan))).clip(0.2, 2.5)
    above_200 = (prev_c > stk_c.rolling(200).mean().shift(1))
    vix_prev = macro["INDIAVIX"].shift(1)

    def eval_mis_signal(sig_df: pd.DataFrame, max_intraday_lev: float = 1.5) -> pd.Series:
        """Equal-weight active intraday signals up to max_intraday_lev (conservative cap, zero overnight)."""
        sig = sig_df.where(elig, 0.0).fillna(0.0)
        n_act = (sig != 0).sum(axis=1)
        # Scale so each trade is at most max_intraday_lev / max(3, n_act)
        w = sig.div(n_act.clip(lower=3.0), axis=0) * max_intraday_lev
        gross = (w * id_ret).sum(axis=1)
        cost = w.abs().sum(axis=1) * MIS_RT_COST
        return (gross - cost).fillna(0.0)

    # 1. MIS_1: VR(5) > 1.05 Gap-and-Go Drift (|gap| > 2.0%)
    sig1 = np.where((vr5 > 1.05) & (gap > 0.020), 1.0, np.where((vr5 > 1.05) & (gap < -0.020), -1.0, 0.0))
    r_mis1 = eval_mis_signal(pd.DataFrame(sig1, index=stk_c.index, columns=stk_c.columns), max_intraday_lev=1.5)

    # 2. MIS_2: VR(5) < 0.85 Retail Overreaction Gap-Fade (|gap| > 2.5%)
    sig2 = np.where((vr5 < 0.85) & (gap > 0.025), -1.0, np.where((vr5 < 0.85) & (gap < -0.025), 1.0, 0.0))
    r_mis2 = eval_mis_signal(pd.DataFrame(sig2, index=stk_c.index, columns=stk_c.columns), max_intraday_lev=1.5)

    # 3. MIS_3: Forced MF SIP Intraday Long on [T-2, T+5] (Top-5 liquid VR>1.0 stocks)
    idx = macro.index
    ym = idx.to_period("M")
    td_in_m = idx.to_series().groupby(ym).cumcount() + 1
    td_from_end = idx.to_series().groupby(ym).cumcount(ascending=False)
    in_sip = ((td_from_end <= 1) | (td_in_m <= 5))
    top5_vr = vr5.where(elig & above_200).rank(axis=1, ascending=False) <= 5
    sig3 = top5_vr.astype(float).mul(in_sip.astype(float), axis=0)
    r_mis3 = eval_mis_signal(sig3, max_intraday_lev=1.5)

    # 4. MIS_4: India VIX > 18 Opening Panic Gap-Down (< -2.0%) Reversal on > 200 DMA stocks
    sig4 = ((gap < -0.020) & above_200).astype(float).mul((vix_prev > 18.0).astype(float), axis=0)
    r_mis4 = eval_mis_signal(sig4, max_intraday_lev=1.5)

    # Locked Layer 1 Core (ZERO leverage): 70% M2_VR_1.0X + 30% P4_SIP
    r_vr10 = run_m2_vr_mtf(macro, stk_c, elig, top_n=10, mtf_lev=1.0)
    r_p4 = build_p4_sip_calendar_flow(macro)
    r_l1_core = 0.70 * r_vr10 + 0.30 * r_p4

    contenders = {
        "0_CONTROL_NIFTY50": r_nifty,
        "1_L1_CORE_70VR10_30P4 (0x Lev)": r_l1_core,
        "2_MIS1_VR_GAP_AND_GO": r_mis1,
        "3_MIS2_CHOP_GAP_FADE": r_mis2,
        "4_MIS3_SIP_INTRADAY": r_mis3,
        "5_MIS4_VIX_PANIC_OPEN_REV": r_mis4,
        "6_STACKED_L1_PLUS_MIS2_FADE": r_l1_core + r_mis2,
        "7_STACKED_L1_PLUS_MIS2_AND_MIS4": r_l1_core + r_mis2 + r_mis4,
    }

    rows = []
    for name, r in contenders.items():
        st = calc_stats(r, EVAL_START)
        st1 = calc_stats(r.loc[:"2019-12-31"], EVAL_START)
        st2 = calc_stats(r.loc["2020-01-01":], "2020-01-01")
        r2020 = ((1.0 + r.loc["2020-01-01":"2020-12-31"]).prod() - 1.0) * 100.0
        r2022 = ((1.0 + r.loc["2022-01-01":"2022-12-31"]).prod() - 1.0) * 100.0
        corr_l1 = float(r.loc[EVAL_START:].corr(r_l1_core.loc[EVAL_START:]))
        p_n50 = 50.0 if name == "0_CONTROL_NIFTY50" else paired_block_boot_prob(r.loc[EVAL_START:], r_nifty.loc[EVAL_START:])
        p_l1 = 50.0 if name.startswith("1_L1_CORE") else paired_block_boot_prob(r.loc[EVAL_START:], r_l1_core.loc[EVAL_START:])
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
            "corr_L1": round(corr_l1, 2),
            "P_beat_N50%": p_n50,
            "P_beat_L1%": p_l1,
            "3L_to_INR": int(round(end_3l)),
        })

    df = pd.DataFrame(rows)
    df.to_csv(OUT_DIR / "india_championship_round6_intraday_mis.csv", index=False)
    print("\n=== PROJECT APEX-INDIA: CHAMPIONSHIP ROUND 6 (INTRADAY MIS FORCED-FLOW, 0% INTEREST, 12.5 BPS RT) ===")
    print(df.to_string(index=False))


if __name__ == "__main__":
    main()
