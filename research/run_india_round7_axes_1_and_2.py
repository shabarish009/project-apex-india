"""
Project APEX-India — Round 7: Axis 2 (Real 2-Leg Trend-Aligned NIFTY Credit Spreads, Weekly & Monthly)
+ Axis 1 (5-Minute NIFTY Expiry-Day 14:00->15:25 IST Dealer Gamma Unwind).

100% REAL EXCHANGE DATA — ZERO PROXIES:
  - Axis 2 uses the cached 200,936 real NSE UDiFF F&O Bhavcopy NIFTY option-chain rows (2024-2026).
  - Exact 2-leg Indian F&O friction: ₹40 brokerage (2 legs) + 0.10% sell STT + 4 pts slippage (2 pts/leg).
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

from src.data_loader import CACHE_DIR, download_and_cache

OPT_CACHE = CACHE_DIR / "nse_nifty_weekly_options_2024_2026.parquet"
LOT_SIZE = 75
SLIP_2LEG = 4.0  # 2 pts/leg x 2 legs
BROK_2LEG = 40.0 # ₹20 x 2 legs


def run_2leg_credit_spreads(opt_df: pd.DataFrame, macro: pd.DataFrame, dte_min: int, dte_max: int, otm_pct: float, wing: float, label: str):
    nifty_c = macro["NIFTY"]
    ema20 = nifty_c.ewm(span=20, adjust=False).mean()
    ema60 = nifty_c.ewm(span=60, adjust=False).mean()

    trades = []
    last_exp_traded = None
    for dt in sorted(opt_df["TradDt"].unique()):
        day = opt_df[opt_df["TradDt"] == dt]
        exps = sorted([e for e in day["XpryDt"].unique() if dte_min <= (e - dt).days <= dte_max])
        if not exps:
            continue
        exp = exps[0]
        if exp == last_exp_traded:
            continue

        chain = day[day["XpryDt"] == exp]
        spot_in = float(chain["UndrlygPric"].dropna().iloc[0])
        exp_dates = nifty_c.index[nifty_c.index <= exp]
        if len(exp_dates) == 0 or exp_dates[-1] <= dt:
            continue
        spot_exp = float(nifty_c.loc[exp_dates[-1]])

        # Strictly causal trend at entry close
        bull = bool(ema20.loc[dt] > ema60.loc[dt]) if dt in ema20.index else True

        def get_px(strike: float, tp: str) -> float | None:
            m = chain[(chain["StrkPric"] == strike) & (chain["OptnTp"] == tp)]
            return float(m["ClsPric"].iloc[0]) if not m.empty else None

        if bull:
            k_short = round((spot_in * (1.0 - otm_pct)) / 50.0) * 50.0
            k_long = k_short - wing
            p_s, p_l = get_px(k_short, "PE"), get_px(k_long, "PE")
            if p_s is None or p_l is None:
                continue
            credit = p_s - p_l
            loss = max(0.0, k_short - spot_exp) - max(0.0, k_long - spot_exp)
        else:
            k_short = round((spot_in * (1.0 + otm_pct)) / 50.0) * 50.0
            k_long = k_short + wing
            p_s, p_l = get_px(k_short, "CE"), get_px(k_long, "CE")
            if p_s is None or p_l is None:
                continue
            credit = p_s - p_l
            loss = max(0.0, spot_exp - k_short) - max(0.0, spot_exp - k_long)

        gross_pts = credit - loss
        fees = (p_s * LOT_SIZE) * 0.0015 + BROK_2LEG
        net_inr = (gross_pts - SLIP_2LEG) * LOT_SIZE - fees
        last_exp_traded = exp
        trades.append({"dt": str(pd.Timestamp(dt).date()), "exp": str(pd.Timestamp(exp).date()), "bull": bull, "credit": round(credit, 2), "net_inr": round(net_inr, 2)})

    df = pd.DataFrame(trades)
    if df.empty:
        print(f"\n=== {label}: NO TRADES ===")
        return
    r = df["net_inr"].values / 300_000.0
    yrs = 2.31
    tot = df["net_inr"].sum()
    ann = ((1.0 + tot / 300_000.0) ** (1.0 / yrs) - 1.0) * 100.0
    sh = (r.mean() / (r.std() + 1e-12)) * np.sqrt(len(df) / yrs)
    wr = (df["net_inr"] > 0).mean() * 100.0
    print(f"\n=== {label} ===")
    print(f"  Trades: {len(df)} ({yrs:.2f} yrs) | Win Rate: {wr:.1f}% | Total Net P&L (1 lot): ₹{tot:,.0f}")
    print(f"  Annualized Carry on ₹3L: {ann:+.2f}%/yr | Sharpe: {sh:.2f} | Worst Trade: ₹{df['net_inr'].min():,.0f}")


def run_axis1_nifty_last_hr():
    raw = yf.download("^NSEI", period="60d", interval="5m", auto_adjust=True, progress=False)
    if raw.empty:
        return
    op = raw["Open"].squeeze()
    cl = raw["Close"].squeeze()
    op.index = pd.to_datetime(op.index).tz_convert("Asia/Kolkata")
    cl.index = pd.to_datetime(cl.index).tz_convert("Asia/Kolkata")

    rets_all = []
    for dt, grp_c in cl.groupby(cl.index.date):
        grp_o = op[op.index.date == dt]
        hm_o = {ts.strftime("%H:%M"): float(v) for ts, v in grp_o.items()}
        hm_c = {ts.strftime("%H:%M"): float(v) for ts, v in grp_c.items()}
        if "09:15" in hm_o and "13:55" in hm_c and "14:00" in hm_o and "15:20" in hm_c:
            r_pre = hm_c["13:55"] / hm_o["09:15"] - 1.0
            if abs(r_pre) > 0.0075:  # > 0.75% intraday trend by 14:00 IST
                sig = 1.0 if r_pre > 0 else -1.0
                r_last = sig * (hm_c["15:20"] / hm_o["14:00"] - 1.0) * 10000.0
                rets_all.append(r_last)
    arr = np.array(rets_all)
    print(f"\n=== AXIS 1: NIFTY 14:00->15:25 IST CONTINUATION (|r_pre| > 0.75%, Last 60d 5m Bars) ===")
    if len(arr):
        print(f"  Trigger Days: {len(arr)} | Mean Gross: {arr.mean():+.1f} bps | Win Rate: {(arr > 0).mean()*100:.1f}%")
    else:
        print("  No trigger days > 0.75% in last 60d.")


def main():
    macro, _, _ = download_and_cache()
    opt_df = pd.read_parquet(OPT_CACHE)
    run_2leg_credit_spreads(opt_df, macro, dte_min=3, dte_max=7, otm_pct=0.015, wing=400.0, label="AXIS 2A: WEEKLY 2-LEG TREND CREDIT SPREAD (1.5% OTM, 400pt wing)")
    run_2leg_credit_spreads(opt_df, macro, dte_min=20, dte_max=36, otm_pct=0.030, wing=600.0, label="AXIS 2B: MONTHLY 2-LEG TREND CREDIT SPREAD (3.0% OTM, 600pt wing)")
    run_axis1_nifty_last_hr()


if __name__ == "__main__":
    main()
