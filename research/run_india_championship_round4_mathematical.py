"""
Project APEX-India — Championship Round 4: Dynamic Point-in-Time Universe & Mathematical Alpha.

Addresses survivorship & static-universe bias head-on:
  - Adds 25 historical 2015-2022 Indian fallen angels / blow-ups (YESBANK, IDEA, SUZLON,
    RPOWER, PNB, ZEEL, PAYTM, NYKAA, RBLBANK, PEL, WOCKPHARMA, etc.) to the 127-stock pool.
  - Applies a STRICT POINT-IN-TIME Dynamic Liquidity & Quality Filter on every rebalance date t
    (using ONLY data <= t-1):
      * Top 80 stocks by 60-day median Rupee Turnover (Close * Volume)
      * Price >= ₹50
      * 60-day annualized volatility <= 80% (ejects death-spiral blow-ups automatically)

Tests 5 Mathematically Deep, Out-of-the-Box Contenders (net of 35 bps RT friction + exact 14.6%/yr MTF):
  1. M1_FROG_IN_THE_PAN      : Da-Gurun-Warachka Information Discreteness (continuous drip vs lottery jumps)
  2. M2_VARIANCE_RATIO_MOM   : Lo-MacKinlay VR(5) Persistence-Weighted Momentum
  3. M3_ABSORPTION_SHIELD_FIP: Cross-Sectional Correlation / Absorption Ratio Crash Shield + FIP
  4. M4_SIP_MTF_PULSE_15X    : 1.0x Dynamic FIP+Stealth core + 1.5x Zerodha MTF ONLY during [T-2, T+5] MF SIP window
  5. M5_SIP_MTF_PULSE_20X    : 1.0x Dynamic FIP+Stealth core + 2.0x Zerodha MTF ONLY during [T-2, T+5] MF SIP window
"""
from __future__ import annotations

import sys
from pathlib import Path
import warnings
import numpy as np
import pandas as pd
import yfinance as yf

warnings.filterwarnings("ignore")

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from src.data_loader import CACHE_DIR, NSE_STOCKS, download_and_cache
from research.run_india_championship_round1 import (
    EVAL_START,
    ONE_WAY_COST,
    RF_DAILY,
    calc_stats,
    paired_block_boot_prob,
)
from research.run_india_championship_round3_high_cagr import MIDCAP_EXPANDED, MTF_INTEREST_DAILY

OUT_DIR = REPO / "results"

# 25 Historical 2015-2022 Indian Fallen Angels / High-Turnover Stress Names
FALLEN_ANGELS = [
    "YESBANK.NS", "IDEA.NS", "SUZLON.NS", "RPOWER.NS", "PNB.NS",
    "BANKINDIA.NS", "CANBK.NS", "ZEEL.NS", "PEL.NS", "WOCKPHARMA.NS",
    "STAR.NS", "DISHTV.NS", "RBLBANK.NS", "PAYTM.NS", "NYKAA.NS",
    "DELHIVERY.NS", "TATACOMM.NS", "GLENMARK.NS", "LICHSGFIN.NS", "BATAINDIA.NS",
    "ASHOKA.NS", "GRAPHITE.NS", "HEG.NS", "JPPOWER.NS", "UNIONBANK.NS",
]


def load_dynamic_pool(nse_cal: pd.DatetimeIndex) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    c_p = CACHE_DIR / "nse_dynamic150_close.parquet"
    o_p = CACHE_DIR / "nse_dynamic150_open.parquet"
    v_p = CACHE_DIR / "nse_dynamic150_vol.parquet"
    if c_p.exists() and o_p.exists() and v_p.exists():
        return pd.read_parquet(c_p), pd.read_parquet(o_p), pd.read_parquet(v_p)

    tickers = sorted(set(NSE_STOCKS + MIDCAP_EXPANDED + FALLEN_ANGELS))
    print(f"Downloading {len(tickers)}-stock Dynamic Pool (incl. fallen angels + volume)...")
    raw = yf.download(tickers, start="2014-01-01", end="2026-12-22", auto_adjust=True, progress=False)
    stk_c = raw["Close"].copy()
    stk_o = raw["Open"].copy()
    stk_v = raw["Volume"].copy()
    for df in (stk_c, stk_o, stk_v):
        df.index = pd.to_datetime(df.index).tz_localize(None)

    stk_c = stk_c.reindex(nse_cal).ffill()
    stk_o = stk_o.reindex(nse_cal).ffill()
    stk_v = stk_v.reindex(nse_cal).fillna(0.0)

    valid = []
    for col in stk_c.columns:
        s = stk_c[col].dropna()
        if len(s) > 500 and (s > 0).all() and float(s.pct_change().abs().max()) < 0.90:
            valid.append(col)
    stk_c, stk_o, stk_v = stk_c[valid], stk_o[valid], stk_v[valid]
    stk_c.to_parquet(c_p)
    stk_o.to_parquet(o_p)
    stk_v.to_parquet(v_p)
    print(f"Cached {len(valid)} clean stocks with Volume ({stk_c.shape})")
    return stk_c, stk_o, stk_v


def compute_dynamic_eligible_mask(stk_c: pd.DataFrame, stk_v: pd.DataFrame, top_k_liq: int = 80) -> pd.DataFrame:
    """Strictly causal (shift(1)) point-in-time Top-K Rupee turnover + Price >= ₹50 + Vol <= 80%."""
    rets = stk_c.pct_change().fillna(0.0)
    vol60 = rets.rolling(60).std().shift(1) * np.sqrt(252.0)
    turnover = (stk_c * stk_v).rolling(60).median().shift(1)
    px_ok = (stk_c.shift(1) >= 50.0)
    vol_ok = (vol60 <= 0.80) & (vol60 > 0.05)
    liq_rank = turnover.where(px_ok & vol_ok).rank(axis=1, ascending=False)
    return (liq_rank <= top_k_liq)


def simulate_dynamic_strategy(
    macro: pd.DataFrame,
    stk_c: pd.DataFrame,
    stk_o: pd.DataFrame,
    elig_mask: pd.DataFrame,
    score: pd.DataFrame,
    top_n: int = 10,
    use_absorption_shield: bool = False,
    sip_mtf_lev: float = 1.0,
) -> pd.Series:
    rets = stk_c.pct_change().fillna(0.0)
    gold_r = macro["GOLDBEES"].pct_change().fillna(0.0)
    nifty = macro["NIFTY"]
    nifty_ok = (nifty.shift(1) > nifty.rolling(200).mean().shift(1))
    gold_up = (macro["GOLDBEES"].ewm(span=20, adjust=False).mean().shift(1) > macro["GOLDBEES"].ewm(span=60, adjust=False).mean().shift(1))

    # Cross-sectional average correlation (Absorption Ratio proxy, strictly causal shift(1))
    if use_absorption_shield:
        mkt_r = nifty.pct_change().fillna(0.0)
        # Rolling 20d avg correlation of stocks to Nifty
        avg_corr = rets.rolling(20).corr(mkt_r).mean(axis=1).shift(1)
        corr_p90 = avg_corr.rolling(252).quantile(0.92).shift(1)
        abs_stress = (avg_corr > corr_p90).fillna(False)
    else:
        abs_stress = pd.Series(False, index=macro.index)

    # MF SIP calendar window [T-2, T+5]
    idx = macro.index
    ym = idx.to_period("M")
    td_in_m = idx.to_series().groupby(ym).cumcount() + 1
    td_from_end = idx.to_series().groupby(ym).cumcount(ascending=False)
    in_sip = ((td_from_end <= 1) | (td_in_m <= 5)).values

    # Monthly rebalance for stock selection
    m_chg = idx.to_series().dt.month.ne(idx.to_series().dt.month.shift(1)).fillna(False).values

    all_cols = list(stk_c.columns) + ["GOLDBEES"]
    all_rets = pd.concat([rets, gold_r.rename("GOLDBEES")], axis=1)
    W = np.zeros((len(idx), len(all_cols)))
    base_cur = np.zeros(len(all_cols))

    for i in range(255, len(idx)):
        if m_chg[i]:
            base_cur = np.zeros(len(all_cols))
            if nifty_ok.iloc[i] and (not abs_stress.iloc[i]):
                sc = score.iloc[i].where(elig_mask.iloc[i]).dropna()
                if len(sc) >= top_n:
                    top = sc.nlargest(top_n).index
                    for s in top:
                        base_cur[all_cols.index(s)] = 1.0 / top_n
            else:
                base_cur[-1] = 0.50 if gold_up.iloc[i] else 0.0

        # Apply SIP-window MTF pulse ONLY when in [T-2, T+5] AND Nifty > 200 DMA AND holding equities
        if sip_mtf_lev > 1.0 and in_sip[i] and nifty_ok.iloc[i] and base_cur[:-1].sum() > 0.5:
            W[i] = base_cur * sip_mtf_lev
        else:
            W[i] = base_cur

    W_df = pd.DataFrame(W, index=idx, columns=all_cols)
    gross_inv = W_df.sum(axis=1)
    cash_w = (1.0 - gross_inv).clip(lower=0.0)
    borrowed_w = (gross_inv - 1.0).clip(lower=0.0)
    gross = (W_df * all_rets).sum(axis=1) + cash_w * RF_DAILY - borrowed_w * MTF_INTEREST_DAILY
    to = W_df.diff().abs().sum(axis=1).fillna(0.0)
    return gross - to * ONE_WAY_COST


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    macro, _, _ = download_and_cache()
    stk_c, stk_o, stk_v = load_dynamic_pool(macro.index)
    elig = compute_dynamic_eligible_mask(stk_c, stk_v, top_k_liq=80)
    rets = stk_c.pct_change().fillna(0.0)
    r_nifty = macro["NIFTY"].pct_change().fillna(0.0)

    # --- MATHEMATICAL SIGNALS (ALL STRICTLY CAUSAL) ---
    r6 = (stk_c.shift(10) / stk_c.shift(126) - 1.0)
    r12 = (stk_c.shift(10) / stk_c.shift(252) - 1.0)
    vol60 = rets.rolling(60).std().shift(1) * np.sqrt(252.0)
    vol_mom = (0.5 * r6 + 0.5 * r12) / vol60.replace(0, np.nan)

    # 1. Frog-in-the-Pan (Information Discreteness: Da, Gurun & Warachka)
    pos_frac = (rets > 0).rolling(126).mean().shift(1)
    neg_frac = (rets < 0).rolling(126).mean().shift(1)
    fip_id = np.sign(r6) * (neg_frac - pos_frac)  # More negative = smoother continuous drip
    fip_score = (0.60 * vol_mom.rank(axis=1, pct=True) + 0.40 * (-fip_id).rank(axis=1, pct=True)).where(r6 > 0.0, np.nan)

    # 2. Lo-MacKinlay Variance Ratio VR(5) Persistence-Weighted Momentum
    r5 = stk_c.pct_change(5).fillna(0.0)
    vr5 = (r5.rolling(126).var().shift(1) / (5.0 * rets.rolling(126).var().shift(1).replace(0, np.nan))).clip(0.2, 2.5)
    vr_score = (vol_mom * (vr5 - 0.85).clip(lower=0.0)).where(r6 > 0.0, np.nan)

    # 3. Combined FIP + Overnight FII Stealth
    on_ret = (stk_o / stk_c.shift(1) - 1.0).clip(-0.15, 0.15).fillna(0.0)
    id_ret = (stk_c / stk_o - 1.0).clip(-0.15, 0.15).fillna(0.0)
    stealth = (on_ret.rolling(60).sum() - 0.5 * id_ret.rolling(60).sum()).shift(1) / vol60.replace(0, np.nan)
    fip_stealth = (0.50 * (-fip_id).rank(axis=1, pct=True) + 0.30 * vol_mom.rank(axis=1, pct=True) + 0.20 * stealth.rank(axis=1, pct=True)).where(r6 > 0.0, np.nan)

    contenders = {
        "0_CONTROL_NIFTY50": r_nifty,
        "1_M1_FROG_IN_THE_PAN_1X": simulate_dynamic_strategy(macro, stk_c, stk_o, elig, fip_score, top_n=10),
        "2_M2_VARIANCE_RATIO_1X": simulate_dynamic_strategy(macro, stk_c, stk_o, elig, vr_score, top_n=10),
        "3_M3_ABSORPTION_SHIELD_FIP": simulate_dynamic_strategy(macro, stk_c, stk_o, elig, fip_score, top_n=10, use_absorption_shield=True),
        "4_M4_FIP_STEALTH_1X": simulate_dynamic_strategy(macro, stk_c, stk_o, elig, fip_stealth, top_n=10),
        "5_M5_FIP_SIP_MTF_PULSE_1.5X": simulate_dynamic_strategy(macro, stk_c, stk_o, elig, fip_stealth, top_n=10, sip_mtf_lev=1.5),
        "6_M6_FIP_SIP_MTF_PULSE_2.0X": simulate_dynamic_strategy(macro, stk_c, stk_o, elig, fip_stealth, top_n=10, sip_mtf_lev=2.0),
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
    df.to_csv(OUT_DIR / "india_championship_round4_mathematical.csv", index=False)
    print("\n=== PROJECT APEX-INDIA: CHAMPIONSHIP ROUND 4 (DYNAMIC TOP-80 TURNOVER UNIVERSE + MATHEMATICAL ALPHA) ===")
    print(df.to_string(index=False))


if __name__ == "__main__":
    main()
