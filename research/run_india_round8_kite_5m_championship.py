"""
Project APEX-India — Championship Round 8: Official Zerodha Kite Connect 5-Minute Intraday Championship
(215,345 real NSE 5m bars, 2021-01-01 -> 2026-12-21, NIFTY & BANKNIFTY).

ZERO daily-open illusions, ZERO lookahead, exact 5 bps RT intraday friction (NIFTYBEES/BANKBEES MIS
or NIFTY/BANKNIFTY futures: 0.025% sell STT + txn + realistic 2 bps slip).

Tests 6 distinct, strictly causal 5-minute microstructure contenders:
  1. K1_LAST_HR_CONT_075     : 14:00->15:25 IST Continuation when |r(09:15->13:55)| > 0.75%
  2. K2_LAST_HR_CONT_100     : 14:00->15:25 IST Continuation when |r(09:15->13:55)| > 1.00%
  3. K3_EXPIRY_LAST_HR_075   : Expiry-Day (Thu/Tue) 14:00->15:25 IST Dealer Gamma Unwind
  4. K4_ORB_30M_COIL_BREAK   : 09:45->15:20 IST Coiled 30m Opening Range Breakout (range < 0.75%)
  5. K5_BN_LEAD_NIFTY_CATCH  : BANKNIFTY - NIFTY > 0.50% (09:15->13:30) -> NIFTY 13:30->15:20 catch-up
  6. K6_1030_SURPRISE_MOM    : 10:30->15:20 IST Statistical Surprise Breakout (|r| > 1.5 sigma)
"""
from __future__ import annotations

import sys
from pathlib import Path
import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

KITE_5M = REPO / "data" / "nse_cache" / "kite_nifty_banknifty_5m.parquet"
OUT_CSV = REPO / "results" / "india_round8_kite_5m_championship.csv"
RT_COST = 0.0005  # 5 bps RT (exact intraday MIS/futures friction)


def main():
    df = pd.read_parquet(KITE_5M)
    df["date"] = pd.to_datetime(df["date"])
    if df["date"].dt.tz is not None:
        df["date"] = df["date"].dt.tz_convert("Asia/Kolkata").dt.tz_localize(None)
    df["day"] = df["date"].dt.normalize()
    df["hhmm"] = df["date"].dt.strftime("%H:%M")

    # Pivot by symbol -> day -> hhmm
    data = {}
    for sym in ("NIFTY", "BANKNIFTY"):
        sub = df[df["symbol"] == sym]
        op = sub.pivot_table(index="day", columns="hhmm", values="open", aggfunc="first")
        hi = sub.pivot_table(index="day", columns="hhmm", values="high", aggfunc="max")
        lo = sub.pivot_table(index="day", columns="hhmm", values="low", aggfunc="min")
        cl = sub.pivot_table(index="day", columns="hhmm", values="close", aggfunc="last")
        data[sym] = {"o": op, "h": hi, "l": lo, "c": cl}

    cal = data["NIFTY"]["o"].index.intersection(data["BANKNIFTY"]["o"].index)
    # Build daily return series for each strategy (at 2.0x conservative MIS notional on ₹3L, 0% interest)
    LEV = 2.0
    strats: dict[str, pd.Series] = {}

    # Helper to compute daily net return across NIFTY + BANKNIFTY (50/50)
    def run_last_hr(thresh: float, expiry_only: bool = False) -> pd.Series:
        tot = pd.Series(0.0, index=cal)
        for sym in ("NIFTY", "BANKNIFTY"):
            o, c = data[sym]["o"].loc[cal], data[sym]["c"].loc[cal]
            r_pre = (c["13:55"] / o["09:15"] - 1.0).fillna(0.0)
            trig = r_pre.abs() > thresh
            if expiry_only:
                # NSE weekly expiry was Thursday (3) until Aug 2025, Tuesday (1) after
                is_exp = (cal.weekday == 3) | ((cal >= "2025-09-01") & (cal.weekday == 1))
                trig = trig & is_exp
            sig = np.where(trig, np.sign(r_pre), 0.0)
            r_hr = (c["15:20"] / o["14:00"] - 1.0).fillna(0.0)
            net = sig * r_hr - np.abs(sig) * RT_COST
            tot += 0.5 * LEV * pd.Series(net, index=cal)
        return tot

    strats["K1_LAST_HR_CONT_075"] = run_last_hr(0.0075, False)
    strats["K2_LAST_HR_CONT_100"] = run_last_hr(0.0100, False)
    strats["K3_EXPIRY_LAST_HR_075"] = run_last_hr(0.0075, True)

    # K4: Coiled 30m ORB (09:15-09:40 range < 0.75%, breakout at 09:45 close -> hold to 15:20)
    tot_k4 = pd.Series(0.0, index=cal)
    orb_cols = ["09:15", "09:20", "09:25", "09:30", "09:35", "09:40"]
    for sym in ("NIFTY", "BANKNIFTY"):
        o, h, l, c = data[sym]["o"].loc[cal], data[sym]["h"].loc[cal], data[sym]["l"].loc[cal], data[sym]["c"].loc[cal]
        or_hi = h[orb_cols].max(axis=1)
        or_lo = l[orb_cols].min(axis=1)
        or_rng = (or_hi - or_lo) / o["09:15"]
        coil = or_rng < 0.0075
        sig = np.where(coil & (c["09:45"] > or_hi), 1.0, np.where(coil & (c["09:45"] < or_lo), -1.0, 0.0))
        r_hold = (c["15:20"] / o["09:50"] - 1.0).fillna(0.0)
        tot_k4 += 0.5 * LEV * pd.Series(sig * r_hold - np.abs(sig) * RT_COST, index=cal)
    strats["K4_ORB_30M_COIL_BREAK"] = tot_k4

    # K5: BANKNIFTY - NIFTY Lead-Lag (09:15->13:30 diff > 0.50% -> NIFTY 13:35->15:20 catch-up)
    r_n_pre = (data["NIFTY"]["c"].loc[cal, "13:30"] / data["NIFTY"]["o"].loc[cal, "09:15"] - 1.0).fillna(0.0)
    r_b_pre = (data["BANKNIFTY"]["c"].loc[cal, "13:30"] / data["BANKNIFTY"]["o"].loc[cal, "09:15"] - 1.0).fillna(0.0)
    spread = r_b_pre - r_n_pre
    sig_k5 = np.where(spread > 0.005, 1.0, np.where(spread < -0.005, -1.0, 0.0))
    r_n_post = (data["NIFTY"]["c"].loc[cal, "15:20"] / data["NIFTY"]["o"].loc[cal, "13:35"] - 1.0).fillna(0.0)
    strats["K5_BN_LEAD_NIFTY_CATCH"] = LEV * pd.Series(sig_k5 * r_n_post - np.abs(sig_k5) * RT_COST, index=cal)

    # K6: 10:30 Statistical Surprise Breakout (|r(09:15->10:25)| > 1.5 sigma -> hold 10:30->15:20)
    tot_k6 = pd.Series(0.0, index=cal)
    for sym in ("NIFTY", "BANKNIFTY"):
        o, c = data[sym]["o"].loc[cal], data[sym]["c"].loc[cal]
        r_morn = (c["10:25"] / o["09:15"] - 1.0).fillna(0.0)
        sd = r_morn.rolling(20).std().shift(1)
        sig = np.where(r_morn.abs() > 1.5 * sd, np.sign(r_morn), 0.0)
        r_post = (c["15:20"] / o["10:30"] - 1.0).fillna(0.0)
        tot_k6 += 0.5 * LEV * pd.Series(sig * r_post - np.abs(sig) * RT_COST, index=cal)
    strats["K6_1030_SURPRISE_MOM"] = tot_k6

    rows = []
    for name, r in strats.items():
        s = r.dropna()
        act = s[s != 0.0]
        eq = (1.0 + s).cumprod()
        yrs = len(s) / 252.0
        cagr = (eq.iloc[-1] ** (1.0 / yrs) - 1.0) * 100.0
        sh = (s.mean() / (s.std() + 1e-12)) * np.sqrt(252.0)
        mdd = ((eq / eq.cummax()) - 1.0).min() * 100.0
        wr = (act > 0).mean() * 100.0 if len(act) else 0.0
        sh1 = (s.loc[:"2023-12-31"].mean() / (s.loc[:"2023-12-31"].std() + 1e-12)) * np.sqrt(252.0)
        sh2 = (s.loc["2024-01-01":].mean() / (s.loc["2024-01-01":].std() + 1e-12)) * np.sqrt(252.0)
        rows.append({
            "strategy": name,
            "trades": len(act),
            "win_rate%": round(wr, 1),
            "cagr%_2xMIS": round(cagr, 2),
            "sharpe": round(sh, 2),
            "mdd%": round(mdd, 2),
            "sh_21_23": round(sh1, 2),
            "sh_24_26": round(sh2, 2),
        })

    out = pd.DataFrame(rows)
    out.to_csv(OUT_CSV, index=False)
    print("\n=== ROUND 8: OFFICIAL KITE CONNECT 5-MINUTE INTRADAY CHAMPIONSHIP (2021-2026, 215,345 BARS, 5 BPS RT) ===")
    print(out.to_string(index=False))


if __name__ == "__main__":
    main()
