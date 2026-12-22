"""
Project APEX-DIAGONAL — Round 2A:
  1. Honest iNAV Premium Audit of MON100 vs True Nasdaq-100 in INR (^NDX * USD/INR).
  2. Pre-Registered Zero-Bond-Distortion Macro/Currency Diagonal Challengers (STRICT NEXT_CLOSE,
     TRUE Indian Excess Sharpe over RF=6.25%/yr, 0.00e+00 causality gate, ZERO edits to Frozen Core):
       - DIAG_5A_GOLD_INR_TREND   : 100% GOLDBEES when Close > SMA126, else LIQUIDBEES (monthly)
       - DIAG_5B_GOLD_MON100_EW   : 50% GOLDBEES + 50% MON100 (each active only if Close > SMA126, else RF)
       - DIAG_5C_GOLD_NDX_INAV    : Same 50/50 rule using PURE ^NDX * USD/INR (zero RBI-cap ETF premium!)
       - DIAG_5D_GOLD_GILT_EW     : 50% GOLDBEES + 50% LTGILTBEES (equal-weight, no inv-vol bond choke)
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
    ETF_ONE_WAY_COST,
    KITE_DAILY,
    RF_DAILY,
    _monthly_rebalance_mask,
    block_bootstrap_p_beat,
    calc_metrics,
    simulate_next_close_etf,
    verify_causality,
)

OUT_CSV = REPO / "results" / "apex_diagonal_round2a_macro_inav.csv"


def make_ew_tsmom(assets: list[str], lookback: int = 126):
    def _fn(close_df: pd.DataFrame) -> pd.DataFrame:
        px = close_df[assets]
        sma = px.rolling(lookback, min_periods=lookback).mean()
        m_chg = _monthly_rebalance_mask(px.index)
        w_df = pd.DataFrame(0.0, index=px.index, columns=assets)
        cur_w = np.zeros(len(assets), dtype=np.float64)
        for i in range(len(px)):
            if m_chg[i]:
                cur_w = np.zeros(len(assets), dtype=np.float64)
                listed = [j for j in range(len(assets)) if pd.notna(px.iloc[i, j]) and pd.notna(sma.iloc[i, j])]
                if listed:
                    slot = 1.0 / len(listed)
                    for j in listed:
                        if px.iloc[i, j] > sma.iloc[i, j]:
                            cur_w[j] = slot
            w_df.iloc[i] = cur_w
        return w_df

    return _fn


def main() -> None:
    raw = pd.read_parquet(KITE_DAILY)
    close_df = raw.pivot(index="date", columns="symbol", values="close").sort_index()

    # Audit MON100 vs true ^NDX * USD/INR (iNAV proxy)
    ndx = yf.download("^NDX", start="2015-01-01", end="2026-12-31", progress=False, auto_adjust=False, threads=False)["Close"].squeeze()
    fx = yf.download("INR=X", start="2015-01-01", end="2026-12-31", progress=False, auto_adjust=False, threads=False)["Close"].squeeze()
    ndx_inr = (ndx * fx).reindex(close_df.index).ffill()
    close_df["NDX_INR_INAV"] = ndx_inr

    # Measure MON100 vs NDX_INR_INAV tracking divergence
    mon = close_df["MON100"].dropna()
    inav = close_df["NDX_INR_INAV"].reindex(mon.index).dropna()
    common = mon.index.intersection(inav.index)
    rel = (mon.loc[common] / mon.loc[common].iloc[0]) / (inav.loc[common] / inav.loc[common].iloc[0])
    print("=== MON100 vs TRUE ^NDX*USDINR iNAV AUDIT (2015-2026) ===")
    for y in [2016, 2018, 2020, 2022, 2023, 2024, 2025, 2026]:
        s_y = rel[rel.index.year == y]
        if len(s_y):
            print(f"  {y}: end_ratio={s_y.iloc[-1]:.3f} (max={s_y.max():.3f}, min={s_y.min():.3f})")

    core_df = pd.read_csv(CORE_DAILY, parse_dates=[0], index_col=0)
    first_active = core_df.index[core_df["pod1"].ne(0.0)][0]
    core_r = core_df.loc[first_active:, "core_70_30"]
    uni_r = core_df.loc["2021-01-01":, "unified_frozen_0920"]

    challengers = [
        ("DIAG_5A_GOLD_INR_TREND", make_ew_tsmom(["GOLDBEES"])),
        ("DIAG_5B_GOLD_MON100_EW", make_ew_tsmom(["GOLDBEES", "MON100"])),
        ("DIAG_5C_GOLD_NDX_INAV_EW", make_ew_tsmom(["GOLDBEES", "NDX_INR_INAV"])),
        ("DIAG_5D_GOLD_GILT_EW", make_ew_tsmom(["GOLDBEES", "LTGILTBEES"])),
    ]

    rows = []
    m_core = calc_metrics(core_r)
    m_core_h1 = calc_metrics(core_r.loc["2016-01-12":"2020-12-31"])
    m_core_h2 = calc_metrics(core_r.loc["2021-01-01":])
    c_1819 = float(((1.0 + core_r.loc["2018-01-01":"2019-12-31"]).prod() - 1.0) * 100.0)
    c_2022 = float(((1.0 + core_r.loc["2022-01-01":"2022-12-31"]).prod() - 1.0) * 100.0)
    rows.append({
        "challenger": "BASELINE_FROZEN_CORE_70_30",
        "drift": 0.0,
        "cagr%": m_core["cagr"],
        "vol%": m_core["vol"],
        "sh_ex": m_core["sh_ex"],
        "sh_raw": m_core["sh_raw"],
        "mdd%": m_core["mdd"],
        "sh_ex_16_20": m_core_h1["sh_ex"],
        "sh_ex_21_26": m_core_h2["sh_ex"],
        "ret_1819%": round(c_1819, 2),
        "ret_2022%": round(c_2022, 2),
        "corr": 1.00,
        "sh_ex_2x": m_core["sh_ex"],
        "b80_20_cagr%": m_core["cagr"],
        "b80_20_sh_ex": m_core["sh_ex"],
        "b80_20_sh_raw": m_core["sh_raw"],
        "b80_20_mdd%": m_core["mdd"],
        "b80_20_1819%": round(c_1819, 2),
        "p_beat_ex%": 50.0,
        "verdict": "FROZEN_BASELINE",
    })

    for name, fn in challengers:
        drift = verify_causality(close_df, fn)
        r_1x = simulate_next_close_etf(close_df, fn, one_way_cost=ETF_ONE_WAY_COST)
        r_2x = simulate_next_close_etf(close_df, fn, one_way_cost=ETF_ONE_WAY_COST * 2.0)

        r_al = r_1x.reindex(core_r.index).fillna(0.0)
        r_2x_al = r_2x.reindex(core_r.index).fillna(0.0)

        m_all = calc_metrics(r_al)
        m_h1 = calc_metrics(r_al.loc["2016-01-12":"2020-12-31"])
        m_h2 = calc_metrics(r_al.loc["2021-01-01":])
        m_2x = calc_metrics(r_2x_al)
        ret_1819 = float(((1.0 + r_al.loc["2018-01-01":"2019-12-31"]).prod() - 1.0) * 100.0)
        ret_2022 = float(((1.0 + r_al.loc["2022-01-01":"2022-12-31"]).prod() - 1.0) * 100.0)
        corr = float(r_al.corr(core_r))

        r_blend = 0.80 * core_r + 0.20 * r_al
        mb = calc_metrics(r_blend)
        b_1819 = float(((1.0 + r_blend.loc["2018-01-01":"2019-12-31"]).prod() - 1.0) * 100.0)
        p_beat = block_bootstrap_p_beat(r_blend, core_r)

        passed = (
            drift == 0.0
            and m_h1["sh_ex"] > 0.25
            and m_h2["sh_ex"] > 0.25
            and corr < 0.35
            and p_beat >= 90.0
            and m_2x["sh_ex"] > 0.25
        )
        verdict = "PASS_GRADUATED" if passed else "KILLED"

        rows.append({
            "challenger": name,
            "drift": drift,
            "cagr%": m_all["cagr"],
            "vol%": m_all["vol"],
            "sh_ex": m_all["sh_ex"],
            "sh_raw": m_all["sh_raw"],
            "mdd%": m_all["mdd"],
            "sh_ex_16_20": m_h1["sh_ex"],
            "sh_ex_21_26": m_h2["sh_ex"],
            "ret_1819%": round(ret_1819, 2),
            "ret_2022%": round(ret_2022, 2),
            "corr": round(corr, 3),
            "sh_ex_2x": m_2x["sh_ex"],
            "b80_20_cagr%": mb["cagr"],
            "b80_20_sh_ex": mb["sh_ex"],
            "b80_20_sh_raw": mb["sh_raw"],
            "b80_20_mdd%": mb["mdd"],
            "b80_20_1819%": round(b_1819, 2),
            "p_beat_ex%": p_beat,
            "verdict": verdict,
        })

    out = pd.DataFrame(rows)
    out.to_csv(OUT_CSV, index=False)
    pd.set_option("display.max_columns", 30)
    pd.set_option("display.width", 240)
    print("\n=== APEX-DIAGONAL ROUND 2A (TRUE EXCESS SHARPE OVER 6.25% RF) ===")
    print(out.to_string(index=False))
    print(f"\nSaved -> {OUT_CSV}")


if __name__ == "__main__":
    main()
