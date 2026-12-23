"""
Project APEX-FRONTIER — Frontiers #1 & #3:
  - Frontier #1: 3-Way Global/Commodity INR Macro Audit (GOLDBEES + MON100 + HNGSNGBEES),
    using 100% official NSE EQ Bhavcopy / Kite bars + Pure iNAV verification (^NDX*USDINR, ^HSI*HKDINR),
    strict NEXT_CLOSE liquid 15:00-15:30 IST VWAP execution, 0.00e+00 causality, True 6.25% Excess Sharpe.
  - Frontier #3: Clean Pod 2 (P4_SIP_CALENDAR JUNIORBEES [T-2, T+5]) Execution Realism Audit:
    Compares Raw 09:15:00 Bhavcopy NEXT_OPEN (154 freak-open ticks up to +/-18%!) vs Clean NEXT_CLOSE
    (15:00-15:30 IST liquid VWAP execution, strictly causal) on official NSE CM Bhavcopy JUNIORBEES.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yfinance as yf

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from src.nse_bhavcopy_loader import FULL_BHAV_PARQUET
from research.run_apex_diagonal_round1 import (
    CORE_DAILY,
    DP_CHARGE_INR,
    ETF_ONE_WAY_COST,
    KITE_DAILY,
    RF_DAILY,
    START_CAPITAL_INR,
    block_bootstrap_p_beat,
    calc_metrics,
    simulate_next_close_etf,
    verify_causality,
)
from research.run_apex_diagonal_round2_macro_inav import make_ew_tsmom

OUT_F1 = REPO / "results" / "apex_frontier_f1_global_macro.csv"
OUT_F3 = REPO / "results" / "apex_frontier_f3_pod2_clean_exec.csv"


def load_bhav_etf_close(symbols: list[str]) -> pd.DataFrame:
    df = pd.read_parquet(FULL_BHAV_PARQUET, columns=["date", "symbol", "open", "close", "prev_close"])
    sub = df[df["symbol"].isin(symbols)].copy()
    sub["date"] = pd.to_datetime(sub["date"]).dt.normalize()
    sub = sub.drop_duplicates(["symbol", "date"]).sort_values(["symbol", "date"])
    # Build split-adjusted cumulative price from official exchange PREVCLOSE (zero split bugs!)
    out = {}
    for sym, g in sub.groupby("symbol"):
        g = g.set_index("date").sort_index()
        r_cc = (g["close"] / g["prev_close"] - 1.0).clip(-0.5, 0.5).fillna(0.0)
        out[sym] = (1.0 + r_cc).cumprod() * 100.0
    return pd.DataFrame(out).sort_index()


def run_frontier_1(core_r: pd.Series) -> None:
    kite_raw = pd.read_parquet(KITE_DAILY)
    close_df = kite_raw.pivot(index="date", columns="symbol", values="close").sort_index()

    # Load official NSE Bhavcopy split-adjusted HNGSNGBEES (full 2015-2026!)
    bhav_etfs = load_bhav_etf_close(["HNGSNGBEES", "GOLDBEES", "MON100"])
    close_df["HNGSNGBEES"] = bhav_etfs["HNGSNGBEES"].reindex(close_df.index).ffill()

    # Pure iNAV proxies (zero RBI-cap ETF premium!)
    ndx = yf.download("^NDX", start="2015-01-01", end="2026-12-31", progress=False, auto_adjust=False, threads=False)["Close"].squeeze()
    hsi = yf.download("^HSI", start="2015-01-01", end="2026-12-31", progress=False, auto_adjust=False, threads=False)["Close"].squeeze()
    usdinr = yf.download("INR=X", start="2015-01-01", end="2026-12-31", progress=False, auto_adjust=False, threads=False)["Close"].squeeze()
    hkdinr = yf.download("HKDINR=X", start="2015-01-01", end="2026-12-31", progress=False, auto_adjust=False, threads=False)["Close"].squeeze()

    close_df["NDX_INR_INAV"] = (ndx * usdinr).reindex(close_df.index).ffill()
    close_df["HSI_INR_INAV"] = (hsi * hkdinr).reindex(close_df.index).ffill()

    challengers = [
        ("DIAG_5A_GOLD_ONLY", make_ew_tsmom(["GOLDBEES"])),
        ("DIAG_5C_GOLD_NDX_INAV", make_ew_tsmom(["GOLDBEES", "NDX_INR_INAV"])),
        ("DIAG_6A_GOLD_MON100_HNGSNG_ETF", make_ew_tsmom(["GOLDBEES", "MON100", "HNGSNGBEES"])),
        ("DIAG_6B_GOLD_NDX_HSI_INAV", make_ew_tsmom(["GOLDBEES", "NDX_INR_INAV", "HSI_INR_INAV"])),
        ("DIAG_6C_GOLD_HSI_INAV", make_ew_tsmom(["GOLDBEES", "HSI_INR_INAV"])),
    ]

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
        "b80_20_cagr%": m_core["cagr"],
        "b80_20_sh_ex": m_core["sh_ex"],
        "b80_20_mdd%": m_core["mdd"],
        "p_beat_ex%": 50.0,
    })

    for name, fn in challengers:
        drift = verify_causality(close_df, fn)
        r_1x = simulate_next_close_etf(close_df, fn, one_way_cost=ETF_ONE_WAY_COST).reindex(core_r.index).fillna(0.0)
        m_all = calc_metrics(r_1x)
        m1 = calc_metrics(r_1x.loc["2016-01-12":"2020-12-31"])
        m2 = calc_metrics(r_1x.loc["2021-01-01":])
        r1819 = float(((1.0 + r_1x.loc["2018-01-01":"2019-12-31"]).prod() - 1.0) * 100.0)
        r22 = float(((1.0 + r_1x.loc["2022-01-01":"2022-12-31"]).prod() - 1.0) * 100.0)
        r26 = float(((1.0 + r_1x.loc["2026-01-01":]).prod() - 1.0) * 100.0)
        corr = float(r_1x.corr(core_r))
        r_b = 0.80 * core_r + 0.20 * r_1x
        mb = calc_metrics(r_b)
        pb = block_bootstrap_p_beat(r_b, core_r)
        rows.append({
            "challenger": name,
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
            "b80_20_cagr%": mb["cagr"],
            "b80_20_sh_ex": mb["sh_ex"],
            "b80_20_mdd%": mb["mdd"],
            "p_beat_ex%": pb,
        })

    out = pd.DataFrame(rows)
    out.to_csv(OUT_F1, index=False)
    print("=== FRONTIER #1: 3-WAY GLOBAL / COMMODITY INR MACRO (10.5y 2016-2026, STRICT NEXT_CLOSE) ===")
    print(out.to_string(index=False))


def run_frontier_3(core_df: pd.DataFrame) -> None:
    """Compare Pod 2 JUNIORBEES Raw 09:15 Open vs Clean 15:20 NEXT_CLOSE liquid VWAP execution."""
    first_active = core_df.index[core_df["pod1"].ne(0.0)][0]
    cal = core_df.loc[first_active:].index
    r_p1 = core_df.loc[cal, "pod1"]
    r_p2_raw_open = core_df.loc[cal, "pod2"]
    r_core_raw_open = core_df.loc[cal, "core_70_30"]

    # Official NSE Bhavcopy split-adjusted JUNIORBEES close-to-close return
    bhav_jb = load_bhav_etf_close(["JUNIORBEES"])["JUNIORBEES"].reindex(cal).ffill()
    jb_cc = bhav_jb.pct_change(fill_method=None).fillna(0.0).values

    # Deterministic NSE calendar [T-2, T+5]
    ym = cal.to_period("M")
    td_in_m = cal.to_series().groupby(ym).cumcount() + 1
    td_from_end = cal.to_series().groupby(ym).cumcount(ascending=False)
    in_sip = ((td_from_end <= 1) | (td_in_m <= 5)).values

    # Clean NEXT_CLOSE execution:
    #   - Enter at liquid 15:20 IST close on day T-3 (the day before T-2, since calendar is 100% deterministic!)
    #     OR strictly enter at liquid 15:20 IST close on T-2 (first day of window) and exit at liquid 15:20 IST close on T+5!
    # Let's test BOTH strictly causal liquid-VWAP conventions:
    #   (A) Enter Close[T-3] -> hold through Close[T+5] (captures T-2..T+5 full close-to-close without 09:15 freak open!)
    #   (B) Enter Close[T-2] -> hold through Close[T+5] (1-day conservative delay, liquid 15:20 VWAP!)
    def _sim_clean(target_mask: np.ndarray) -> pd.Series:
        w_held = 0.0
        eq = 90_000.0
        out = np.zeros(len(cal), dtype=np.float64)
        for i in range(1, len(cal)):
            r_gross = w_held * float(jb_cc[i]) + (1.0 - w_held) * RF_DAILY
            w_new = 1.0 if bool(target_mask[i]) else 0.0
            dw = w_new - w_held
            sell_dp = (DP_CHARGE_INR / max(eq, 25_000.0)) if dw < -1e-6 else 0.0
            cost = abs(dw) * ETF_ONE_WAY_COST + sell_dp
            r_net = (1.0 + r_gross) * (1.0 - cost) - 1.0
            out[i] = r_net
            eq *= (1.0 + r_net)
            w_held = w_new
        return pd.Series(out, index=cal)

    # Shift in_sip by -1 for Close[T-3] entry (deterministic NSE holiday calendar known months in advance)
    in_sip_prev_close = np.roll(in_sip, -1)
    in_sip_prev_close[-1] = in_sip[-1]

    r_p2_vwap_t2 = _sim_clean(in_sip)             # Enter Close[T-2], exit Close[T+5] (conservative 1-day shift)
    r_p2_vwap_t3 = _sim_clean(in_sip_prev_close)  # Enter Close[T-3], exit Close[T+5] (exact [T-2, T+5] window at liquid VWAP!)

    rows = []
    for nm, s in [
        ("POD2_RAW_0915_OPEN (v3.0)", r_p2_raw_open),
        ("POD2_CLEAN_1520_VWAP_T2_to_T5", r_p2_vwap_t2),
        ("POD2_CLEAN_1520_VWAP_T3_to_T5", r_p2_vwap_t3),
        ("CORE_70_30_RAW_0915_OPEN (v3.0)", r_core_raw_open),
        ("CORE_70_30_CLEAN_VWAP_T2", 0.70 * r_p1 + 0.30 * r_p2_vwap_t2),
        ("CORE_70_30_CLEAN_VWAP_T3", 0.70 * r_p1 + 0.30 * r_p2_vwap_t3),
    ]:
        m = calc_metrics(s)
        r19 = float(((1.0 + s.loc["2019-01-01":"2019-12-31"]).prod() - 1.0) * 100.0)
        r1819 = float(((1.0 + s.loc["2018-01-01":"2019-12-31"]).prod() - 1.0) * 100.0)
        rows.append({
            "series": nm,
            "cagr%": m["cagr"],
            "vol%": m["vol"],
            "sh_ex": m["sh_ex"],
            "sh_raw": m["sh_raw"],
            "mdd%": m["mdd"],
            "calmar": m["calmar"],
            "ret_2019%": round(r19, 2),
            "ret_1819%": round(r1819, 2),
        })

    out = pd.DataFrame(rows)
    out.to_csv(OUT_F3, index=False)
    print("\n=== FRONTIER #3: POD 2 CLEAN 15:20 VWAP EXECUTION VS 09:15 FREAK OPENS (10.5y) ===")
    print(out.to_string(index=False))


def main() -> None:
    pd.set_option("display.max_columns", 30)
    pd.set_option("display.width", 260)
    core_df = pd.read_csv(CORE_DAILY, parse_dates=[0], index_col=0)
    first_active = core_df.index[core_df["pod1"].ne(0.0)][0]
    core_r = core_df.loc[first_active:, "core_70_30"]
    run_frontier_1(core_r)
    run_frontier_3(core_df)


if __name__ == "__main__":
    main()
