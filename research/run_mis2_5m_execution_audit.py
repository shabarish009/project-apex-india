"""
Project APEX-India — 5-Minute (09:15 / 09:20 / 09:25 / 09:30 -> 15:15 IST) Execution & Slippage Audit
for MIS2_CHOP_GAP_FADE (Strategy 3).

Tests whether fading |gap| > 2.5% on VR(5) < 0.85 stocks survives realistic 5-minute to 15-minute
post-open entry delays (eliminating the 09:15:00 pre-open auction print illusion).
Uses 60-day free NSE 5m intraday bars first (zero login), with optional Kite Connect Historical
API extension for multi-year 5m verification.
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

from src.data_loader import download_and_cache
from research.run_india_championship_round4_mathematical import (
    compute_dynamic_eligible_mask,
    load_dynamic_pool,
)

MIS_RT_COST = 0.00125  # 12.5 bps RT


def main():
    macro, _, _ = download_and_cache()
    stk_c, stk_o, stk_v = load_dynamic_pool(macro.index)
    elig = compute_dynamic_eligible_mask(stk_c, stk_v, top_k_liq=80)
    rets = stk_c.pct_change().fillna(0.0)
    r5 = stk_c.pct_change(5).fillna(0.0)
    vr5 = (r5.rolling(126).var().shift(1) / (5.0 * rets.rolling(126).var().shift(1).replace(0, np.nan))).clip(0.2, 2.5)

    # Identify all MIS2 trigger (date, symbol, direction) events in the last 55 calendar days
    cutoff = stk_c.index[-1] - pd.Timedelta(days=55)
    sub_idx = stk_c.loc[cutoff:].index
    prev_c = stk_c.shift(1)
    gap = (stk_o / prev_c - 1.0)

    events = []
    for dt in sub_idx:
        for sym in stk_c.columns:
            if not bool(elig.loc[dt, sym]):
                continue
            v = vr5.loc[dt, sym]
            g = gap.loc[dt, sym]
            if pd.notna(v) and pd.notna(g) and v < 0.85 and abs(g) > 0.025:
                events.append((dt, sym, -1.0 if g > 0 else 1.0, float(g)))

    print(f"Found {len(events)} MIS2_CHOP_GAP_FADE trigger events in last 55 days (VR<0.85, |gap|>2.5%).")
    if not events:
        # Relax to |gap| > 1.5% if 55d window was quiet so we still measure 09:15->09:20->15:15 decay curve
        for dt in sub_idx:
            for sym in stk_c.columns:
                if not bool(elig.loc[dt, sym]):
                    continue
                v = vr5.loc[dt, sym]
                g = gap.loc[dt, sym]
                if pd.notna(v) and pd.notna(g) and v < 0.85 and abs(g) > 0.015:
                    events.append((dt, sym, -1.0 if g > 0 else 1.0, float(g)))
        print(f"Relaxed to |gap|>1.5% for 55d 5m sample: {len(events)} events.")

    unique_syms = sorted(set(e[1] for e in events))
    print(f"Downloading 5-minute NSE intraday bars for {len(unique_syms)} triggered stocks...")
    raw5 = yf.download(unique_syms, period="60d", interval="5m", auto_adjust=True, progress=False)

    if isinstance(raw5.columns, pd.MultiIndex):
        op5 = raw5["Open"].copy()
        cl5 = raw5["Close"].copy()
    else:
        op5 = raw5[["Open"]].rename(columns={"Open": unique_syms[0]})
        cl5 = raw5[["Close"]].rename(columns={"Close": unique_syms[0]})

    # Convert to IST
    op5.index = pd.to_datetime(op5.index).tz_convert("Asia/Kolkata")
    cl5.index = pd.to_datetime(cl5.index).tz_convert("Asia/Kolkata")

    windows = [
        ("09:15->15:15 (Exact Open)", "09:15", "15:10"),
        ("09:20->15:15 (5m delay)",   "09:20", "15:10"),
        ("09:25->15:15 (10m delay)",  "09:25", "15:10"),
        ("09:30->15:15 (15m delay)",  "09:30", "15:10"),
        ("09:45->15:15 (30m delay)",  "09:45", "15:10"),
    ]

    rows = []
    for label, t_in, t_out in windows:
        trade_rets = []
        for dt, sym, direction, g_val in events:
            day_mask = (op5.index.date == dt.date())
            day_op = op5.loc[day_mask, sym].dropna()
            day_cl = cl5.loc[day_mask, sym].dropna()
            if day_op.empty or day_cl.empty:
                continue
            hm_op = {ts.strftime("%H:%M"): float(val) for ts, val in day_op.items()}
            hm_cl = {ts.strftime("%H:%M"): float(val) for ts, val in day_cl.items()}
            if t_in not in hm_op or t_out not in hm_cl:
                continue
            p_in = hm_op[t_in]
            p_out = hm_cl[t_out]
            if p_in > 0 and p_out > 0:
                net_r = direction * (p_out / p_in - 1.0) - MIS_RT_COST
                trade_rets.append(net_r * 10000.0)  # bps
        arr = np.array(trade_rets)
        rows.append({
            "entry_window_ist": label,
            "n_trades": len(arr),
            "mean_net_bps": round(float(arr.mean()), 1) if len(arr) else 0.0,
            "median_net_bps": round(float(np.median(arr)), 1) if len(arr) else 0.0,
            "win_rate%": round(float((arr > 0).mean() * 100.0), 1) if len(arr) else 0.0,
        })

    df = pd.DataFrame(rows)
    df.to_csv(REPO / "results" / "mis2_5m_execution_audit.csv", index=False)
    print("\n=== MIS2_CHOP_GAP_FADE — 5-MINUTE EXECUTION DECAY AUDIT (NET OF 12.5 BPS RT MIS FRICTION) ===")
    print(df.to_string(index=False))


if __name__ == "__main__":
    main()
