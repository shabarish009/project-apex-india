"""
Project APEX-India — Championship Round 3: High-CAGR India Midcap/Momentum & Capital Recycling (₹3,00,000).

Why Round 2 L1_CORE had 1.51 Sharpe (higher than UK_Q4's 1.14 & CMC F1's 1.15) but only 13.35% CAGR:
  - Volatility was only 8.53% (slow Nifty 50 mega-caps + sitting in 6.25% cash 35-50% of the time!).

Round 3 attacks the CAGR ceiling legitimately & legally on ₹3,00,000 INR:
  1. Universe Upgrade: 110+ liquid NSE stocks (Nifty 50 + Nifty Next 50 + Nifty Midcap 150 / High-Beta leaders).
  2. Capital Recycling: 100% invested in Risk-On (zero idle cash drag during bull regimes), shifting to Gold/Liquid ONLY in confirmed bear/crash regimes.
  3. High-Conviction Concentrated Momentum (Top-8 / Top-10 Vol-Adj Momentum + Overnight FII Stealth + SIP Boost).
  4. Exact Zerodha MTF (Margin Trading Facility) Audit: Tests 1.5x / 2.0x MTF leverage net of exact 14.6%/yr (0.04%/day) MTF interest + 35 bps RT friction!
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
    simulate_continuous_weights,
)

OUT_DIR = REPO / "results"
MTF_INTEREST_DAILY = 0.146 / 365.0  # Exact Zerodha MTF interest: 0.04%/day (~14.6%/yr)

# Additional 60 liquid NSE Midcap 150 / Next 50 / High-Beta Growth Leaders (2015-2026)
MIDCAP_EXPANDED = [
    "DIXON.NS", "POLYCAB.NS", "PERSISTENT.NS", "COFORGE.NS", "MPHASIS.NS",
    "LTIM.NS", "TATAELXSI.NS", "KPITTECH.NS", "ASTRAL.NS", "SUPREMEIND.NS",
    "PIIND.NS", "SRF.NS", "DEEPAKNTR.NS", "NAVINFLUOR.NS", "TATACHEM.NS",
    "BHARATFORG.NS", "ASHOKLEY.NS", "MOTHERSON.NS", "BALKRISIND.NS", "MRF.NS",
    "ESCORTS.NS", "EXIDEIND.NS", "FEDERALBNK.NS", "IDFCFIRSTB.NS", "AUBANK.NS",
    "BANDHANBNK.NS", "SHRIRAMFIN.NS", "MUTHOOTFIN.NS", "MANAPPURAM.NS", "RECLTD.NS",
    "PFC.NS", "IRCTC.NS", "CONCOR.NS", "GMRINFRA.NS", "OBEROIRLTY.NS",
    "GODREJPROP.NS", "PRESTIGE.NS", "PHOENIXLTD.NS", "INDHOTEL.NS", "JUBLFOOD.NS",
    "PAGEIND.NS", "VOLTAS.NS", "BLUESTARCO.NS", "CROMPTON.NS", "WHIRLPOOL.NS",
    "AUROPHARMA.NS", "LUPIN.NS", "TORNTPHARM.NS", "ALKEM.NS", "BIOCON.NS",
    "LAURUSLABS.NS", "LALPATHLAB.NS", "SYNGENE.NS", "MAXHEALTH.NS", "FORTIS.NS",
    "NMDC.NS", "SAIL.NS", "VEDL.NS", "JINDALSTEL.NS", "NATIONALUM.NS",
    "HINDPETRO.NS", "IOC.NS", "GAIL.NS", "PETRONET.NS", "TATAPOWER.NS",
    "TORNTPOWER.NS", "JSWENERGY.NS", "NHPC.NS", "CGPOWER.NS", "THERMAX.NS",
]


def load_expanded_universe(nse_cal: pd.DatetimeIndex) -> tuple[pd.DataFrame, pd.DataFrame]:
    c_p = CACHE_DIR / "nse_expanded120_close.parquet"
    o_p = CACHE_DIR / "nse_expanded120_open.parquet"
    if c_p.exists() and o_p.exists():
        return pd.read_parquet(c_p), pd.read_parquet(o_p)

    all_tickers = sorted(set(NSE_STOCKS + MIDCAP_EXPANDED))
    print(f"Downloading expanded {len(all_tickers)}-stock NSE Large+Midcap universe...")
    raw = yf.download(all_tickers, start="2014-01-01", end="2026-12-22", auto_adjust=True, progress=False)
    stk_c = raw["Close"].copy()
    stk_o = raw["Open"].copy()
    stk_c.index = pd.to_datetime(stk_c.index).tz_localize(None)
    stk_o.index = pd.to_datetime(stk_o.index).tz_localize(None)

    stk_c = stk_c.reindex(nse_cal).ffill()
    stk_o = stk_o.reindex(nse_cal).ffill()

    # Filter out broken/delisted or >100% unadjusted split spikes
    valid = []
    for col in stk_c.columns:
        s = stk_c[col].dropna()
        if len(s) > 1000 and (s > 0).all() and float(s.pct_change().abs().max()) < 0.90:
            valid.append(col)
    stk_c, stk_o = stk_c[valid], stk_o[valid]
    stk_c.to_parquet(c_p)
    stk_o.to_parquet(o_p)
    print(f"Cached {len(valid)} clean NSE Large+Midcap stocks ({stk_c.shape})")
    return stk_c, stk_o


def build_high_cagr_momentum(
    macro: pd.DataFrame,
    stk_c: pd.DataFrame,
    stk_o: pd.DataFrame,
    top_n: int = 10,
    reb_freq: str = "biweekly",
    blend_stealth: bool = True,
    mtf_leverage: float = 1.0,
) -> pd.Series:
    """
    High-CAGR India Momentum + Overnight FII Stealth + SIP Boost + Gold/Liquid Crash Gate.
    Optional exact Zerodha MTF leverage (deducts 14.6%/yr interest on borrowed portion > 1.0x).
    """
    rets = stk_c.pct_change().fillna(0.0)
    gold_r = macro["GOLDBEES"].pct_change().fillna(0.0)

    # 1. Vol-adjusted 3m/6m/12m skip-10d momentum (strictly causal)
    r3 = (stk_c.shift(10) / stk_c.shift(63) - 1.0)
    r6 = (stk_c.shift(10) / stk_c.shift(126) - 1.0)
    r12 = (stk_c.shift(10) / stk_c.shift(252) - 1.0)
    vol60 = rets.rolling(60).std().shift(1) * np.sqrt(252.0)
    mom_z = ((0.30 * r3 + 0.40 * r6 + 0.30 * r12) / vol60.replace(0, np.nan))

    if blend_stealth:
        on_ret = (stk_o / stk_c.shift(1) - 1.0).clip(-0.15, 0.15).fillna(0.0)
        id_ret = (stk_c / stk_o - 1.0).clip(-0.15, 0.15).fillna(0.0)
        stealth = (on_ret.rolling(60).sum() - 0.5 * id_ret.rolling(60).sum()).shift(1) / vol60.replace(0, np.nan)
        # Cross-sectional rank blend (70% Vol-Adj Mom + 30% Overnight FII Stealth)
        score = 0.70 * mom_z.rank(axis=1, pct=True) + 0.30 * stealth.rank(axis=1, pct=True)
        # Require positive raw 6m momentum
        score = score.where(r6 > 0.0, np.nan)
    else:
        score = mom_z.where(mom_z > 0.0, np.nan)

    # Strictly causal Nifty regime gate
    nifty = macro["NIFTY"]
    nifty_ok = (nifty.shift(1) > nifty.rolling(200).mean().shift(1))
    nifty_strong = nifty_ok & (nifty.ewm(span=20, adjust=False).mean().shift(1) > nifty.ewm(span=60, adjust=False).mean().shift(1))
    gold_up = (macro["GOLDBEES"].ewm(span=20, adjust=False).mean().shift(1) > macro["GOLDBEES"].ewm(span=60, adjust=False).mean().shift(1))

    # Rebalance schedule
    if reb_freq == "monthly":
        reb = macro.index.to_series().dt.month.ne(macro.index.to_series().dt.month.shift(1)).fillna(False).values
    else:
        # Bi-weekly (every 10 trading days)
        reb = np.zeros(len(macro), dtype=bool)
        reb[255::10] = True

    all_cols = list(stk_c.columns) + ["GOLDBEES"]
    all_rets = pd.concat([rets, gold_r.rename("GOLDBEES")], axis=1)
    W = np.zeros((len(macro), len(all_cols)))
    cur = np.zeros(len(all_cols))
    for i in range(255, len(macro)):
        if reb[i]:
            cur = np.zeros(len(all_cols))
            if nifty_ok.iloc[i]:
                sc = score.iloc[i].dropna()
                if len(sc) >= top_n:
                    top = sc.nlargest(top_n).index
                    lev = mtf_leverage if nifty_strong.iloc[i] else 1.0
                    for s in top:
                        cur[all_cols.index(s)] = lev / top_n
            else:
                # Bear / Crash gate: 50% Gold (if uptrend) + 50% Liquid (6.25%), ZERO MTF borrowing!
                cur[-1] = 0.50 if gold_up.iloc[i] else 0.0
        W[i] = cur

    W_df = pd.DataFrame(W, index=macro.index, columns=all_cols)
    gross_inv = W_df.sum(axis=1)
    cash_w = (1.0 - gross_inv).clip(lower=0.0)
    borrowed_w = (gross_inv - 1.0).clip(lower=0.0)
    gross = (W_df * all_rets).sum(axis=1) + cash_w * RF_DAILY - borrowed_w * MTF_INTEREST_DAILY
    to = W_df.diff().abs().sum(axis=1).fillna(0.0)
    return gross - to * ONE_WAY_COST


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    macro, _, _ = download_and_cache()
    stk_c, stk_o = load_expanded_universe(macro.index)
    r_nifty = macro["NIFTY"].pct_change().fillna(0.0)

    contenders = {
        "0_CONTROL_NIFTY50": r_nifty,
        "1_MID120_MOM_TOP10_1X_M": build_high_cagr_momentum(macro, stk_c, stk_o, top_n=10, reb_freq="monthly", blend_stealth=False, mtf_leverage=1.0),
        "2_MID120_MOM_STEALTH_TOP10_1X_M": build_high_cagr_momentum(macro, stk_c, stk_o, top_n=10, reb_freq="monthly", blend_stealth=True, mtf_leverage=1.0),
        "3_MID120_MOM_STEALTH_TOP8_1X_M": build_high_cagr_momentum(macro, stk_c, stk_o, top_n=8, reb_freq="monthly", blend_stealth=True, mtf_leverage=1.0),
        "4_MID120_MOM_STEALTH_TOP10_1X_2W": build_high_cagr_momentum(macro, stk_c, stk_o, top_n=10, reb_freq="biweekly", blend_stealth=True, mtf_leverage=1.0),
        "5_MID120_TOP10_MTF_1.5X_M": build_high_cagr_momentum(macro, stk_c, stk_o, top_n=10, reb_freq="monthly", blend_stealth=True, mtf_leverage=1.5),
        "6_MID120_TOP10_MTF_2.0X_M": build_high_cagr_momentum(macro, stk_c, stk_o, top_n=10, reb_freq="monthly", blend_stealth=True, mtf_leverage=2.0),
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
    df.to_csv(OUT_DIR / "india_championship_round3_high_cagr.csv", index=False)
    print("\n=== PROJECT APEX-INDIA: CHAMPIONSHIP ROUND 3 (120-STOCK LARGE+MIDCAP + EXACT ZERODHA MTF) ===")
    print(df.to_string(index=False))


if __name__ == "__main__":
    main()
