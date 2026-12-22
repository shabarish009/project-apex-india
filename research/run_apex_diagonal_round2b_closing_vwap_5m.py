"""
Project APEX-DIAGONAL — Round 2B:
  DIAG_3_NSE_CLOSING_VWAP: India-Unique 15:00-15:30 IST Forced Closing-VWAP Plumbing Audit
  on Official Executable Zerodha Kite Connect 5-Minute Bars (NIFTYBEES & BANKBEES, 2021-2026).

Pre-Registered Economic Hypothesis (ZERO tuning, ZERO overlap with Pod 3 IND_ON_RIP):
  - NSE calculates official closing prices as the 30-minute VWAP from 15:00 to 15:30 IST.
  - On Month-End institutional NAV-marking / passive rebalance days (last 2 trading days of month:
    T-1, T), institutional VWAP orders flow into the close.
  - Test strictly causal 15:20 -> 09:20 IST next-morning overnight hold on NIFTYBEES & BANKBEES
    on Month-End (T-1, T) days, STRICTLY EXCLUDING Pod 3 IND_ON_RIP trigger days (0% overlap!),
    net of exact 10 bps RT (5 bps ETF spread/STT + 4 bps 1-night MTF + brokerage).
  - Hard Gate: Positive net expectancy & Sharpe across BOTH halves (2021-2023 AND 2024-2026)
    and survives 2x slippage (15 bps RT).
"""
from __future__ import annotations

import datetime as dt
import json
import time
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parent.parent
CACHE_5M = REPO / "data" / "nse_cache" / "kite_etfs_nb_bb_5m_2021_2026.parquet"
OUT_CSV = REPO / "results" / "apex_diagonal_round2b_closing_vwap_5m.csv"
SECRETS_PATH = Path(r"C:\Users\asus\.gemini\antigravity\scratch\.apex_india_secrets.json")


def fetch_or_load_5m() -> pd.DataFrame:
    if CACHE_5M.exists():
        return pd.read_parquet(CACHE_5M)

    sec = json.loads(SECRETS_PATH.read_text(encoding="utf-8"))
    hdr = {"X-Kite-Version": "3", "Authorization": f"token {sec['ZERODHA_API_KEY']}:{sec['ZERODHA_ACCESS_TOKEN']}"}

    toks = {"NIFTYBEES": "2707457", "BANKBEES": "2928385", "NIFTY50": "256265", "BANKNIFTY": "260105"}
    start = dt.date(2021, 1, 1)
    end = dt.date(2026, 12, 22)

    rows = []
    for sym, tok in toks.items():
        cur = start
        sym_cnt = 0
        while cur <= end:
            nxt = min(end, cur + dt.timedelta(days=58))
            url = f"https://api.kite.trade/instruments/historical/{tok}/5minute?from={cur}&to={nxt}"
            with urllib.request.urlopen(urllib.request.Request(url, headers=hdr), timeout=20) as r:
                candles = json.loads(r.read().decode("utf-8")).get("data", {}).get("candles", [])
            for c in candles:
                # Keep only 09:20 and 15:20 IST bars to stay ultra-compact & fast
                ts = c[0]
                hhmm = ts[11:16]
                if hhmm in ("09:20", "15:00", "15:20"):
                    rows.append((sym, ts[:10], hhmm, float(c[1]), float(c[4]), float(c[5])))
                    sym_cnt += 1
            cur = nxt + dt.timedelta(days=1)
            time.sleep(0.10)
        print(f"  Fetched {sym:10s}: {sym_cnt} key 5m bars (09:20/15:00/15:20 IST)")

    df = pd.DataFrame(rows, columns=["symbol", "date", "hhmm", "open", "close", "volume"])
    df["date"] = pd.to_datetime(df["date"])
    df = df.drop_duplicates(["symbol", "date", "hhmm"]).sort_values(["symbol", "date", "hhmm"]).reset_index(drop=True)
    CACHE_5M.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(CACHE_5M, index=False)
    print(f"Saved -> {CACHE_5M} ({len(df)} rows)")
    return df


def main() -> None:
    df = fetch_or_load_5m()
    # Pivot daily 09:20 open, 15:00 open, 15:20 close for each symbol
    p_o920 = df[df["hhmm"] == "09:20"].pivot(index="date", columns="symbol", values="open").sort_index()
    p_c920 = df[df["hhmm"] == "09:20"].pivot(index="date", columns="symbol", values="close").sort_index()
    p_o1500 = df[df["hhmm"] == "15:00"].pivot(index="date", columns="symbol", values="open").sort_index()
    p_c1520 = df[df["hhmm"] == "15:20"].pivot(index="date", columns="symbol", values="close").sort_index()

    cal = p_c1520.index.intersection(p_c920.index).sort_values()
    ym = cal.to_period("M")
    td_from_end = cal.to_series().groupby(ym).cumcount(ascending=False)
    is_me = td_from_end <= 1  # Last 2 trading days of each month (T-1, T)

    # Identify Pod 3 IND_ON_RIP days so we STRICTLY exclude them (0% overlap)
    n_id = p_c1520["NIFTY50"].reindex(cal) / p_o920["NIFTY50"].reindex(cal) - 1.0
    b_id = p_c1520["BANKNIFTY"].reindex(cal) / p_o920["BANKNIFTY"].reindex(cal) - 1.0
    p3_n = n_id > 0.0075
    p3_b = b_id > 0.0100

    # Overnight 15:20[t] -> 09:20[t+1] executable ETF returns
    on_nb = p_c920["NIFTYBEES"].reindex(cal).shift(-1) / p_c1520["NIFTYBEES"].reindex(cal) - 1.0
    on_bb = p_c920["BANKBEES"].reindex(cal).shift(-1) / p_c1520["BANKBEES"].reindex(cal) - 1.0

    # 15:00 -> 15:20 VWAP closing ramp
    ramp_nb = p_c1520["NIFTYBEES"].reindex(cal) / p_o1500["NIFTYBEES"].reindex(cal) - 1.0
    ramp_bb = p_c1520["BANKBEES"].reindex(cal) / p_o1500["BANKBEES"].reindex(cal) - 1.0

    tests = [
        ("ME_T1_T_NIFTYBEES_EX_P3", on_nb, is_me & (~p3_n)),
        ("ME_T1_T_BANKBEES_EX_P3", on_bb, is_me & (~p3_b)),
        ("VWAP_RAMP_UP_NIFTYBEES_EX_P3", on_nb, (ramp_nb > 0.0025) & (~p3_n)),
        ("VWAP_RAMP_UP_BANKBEES_EX_P3", on_bb, (ramp_bb > 0.0030) & (~p3_b)),
    ]

    rows = []
    for name, on_s, trig in tests:
        for cost_bps in (10.0, 15.0):
            cost = cost_bps / 10_000.0
            tr = (on_s[trig].dropna() - cost)
            daily = pd.Series(0.0, index=cal)
            daily.loc[tr.index] = tr.values
            sh_all = float((daily.mean() / daily.std()) * np.sqrt(252.0)) if daily.std() > 1e-12 else 0.0
            d1 = daily.loc[:"2023-12-31"]
            d2 = daily.loc["2024-01-01":]
            sh1 = float((d1.mean() / d1.std()) * np.sqrt(252.0)) if d1.std() > 1e-12 else 0.0
            sh2 = float((d2.mean() / d2.std()) * np.sqrt(252.0)) if d2.std() > 1e-12 else 0.0
            cagr = float(((1.0 + daily).prod() ** (252.0 / len(daily)) - 1.0) * 100.0)
            verdict = "PASS" if (sh1 > 0.3 and sh2 > 0.3 and sh_all > 0.5) else "KILLED"
            rows.append({
                "signal": name,
                "cost_bps": cost_bps,
                "trades": int(len(tr)),
                "mean_net_bps": round(float(tr.mean() * 10_000.0), 1) if len(tr) else np.nan,
                "win_rate%": round(float((tr > 0).mean() * 100.0), 1) if len(tr) else np.nan,
                "cagr_1x%": round(cagr, 2),
                "sh_all": round(sh_all, 2),
                "sh_21_23": round(sh1, 2),
                "sh_24_26": round(sh2, 2),
                "verdict": verdict,
            })

    out = pd.DataFrame(rows)
    out.to_csv(OUT_CSV, index=False)
    pd.set_option("display.max_columns", 20)
    pd.set_option("display.width", 200)
    print("\n=== DIAG_3 NSE CLOSING-VWAP 5M PLUMBING AUDIT (2021-2026, ZERO POD-3 OVERLAP) ===")
    print(out.to_string(index=False))
    print(f"\nSaved -> {OUT_CSV}")


if __name__ == "__main__":
    main()
