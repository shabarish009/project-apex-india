"""
Project APEX-India — Round 14: Official SEBI Promoter Open-Market Buying (PIT Filings, 2020-2026).

100% Orthogonal Non-Price Fundamental / Insider-Conviction Data:
  - Source: Official NSE SEBI PIT API (https://www.nseindia.com/api/corporates-pit)
  - Strictly causal: Uses public NSE broadcast date (`date`) -> enters ONLY at NEXT_OPEN (Open[t+1])!
  - Strict institutional filters:
      * Category: Promoters / Promoter Group
      * Mode: Market Purchase (actual open-market cash buying — excludes ESOPs, gifts, off-market)
      * Size: >= ₹1 Crore (secVal >= 10,000,000 INR)
      * Execution: Matched strictly against our 100% survivorship-free 1,479,000-row NSE EQ Bhavcopy
        security master (NEXT_OPEN + 35 bps RT + ₹15.93 DP per sell).
"""
from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path
import numpy as np
import pandas as pd
import requests

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from src.data_loader import CACHE_DIR, download_and_cache
from research.run_india_championship_round1 import (
    ONE_WAY_COST,
    RF_DAILY,
    calc_stats,
    paired_block_boot_prob,
)
from research.run_india_final_survivorship_free_audit import (
    BHAV_PARQUET,
    DP_CHARGE_PER_SELL_INR,
    run_part1_true_nse_bhavcopy_pod1,
)

PIT_PARQUET = CACHE_DIR / "nse_sebi_pit_2020_2026.parquet"
OUT_CSV = REPO / "results" / "india_round14_sebi_promoter_buying.csv"


def fetch_and_cache_pit() -> pd.DataFrame:
    if PIT_PARQUET.exists():
        return pd.read_parquet(PIT_PARQUET)

    hdr = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"}
    rows = []
    cur = dt.date(2020, 1, 1)
    end_all = dt.date(2026, 12, 21)
    print("Fetching 7 years (2020-2026) of official SEBI PIT Insider Trading filings from NSE...")
    while cur <= end_all:
        nxt = min(end_all, cur + dt.timedelta(days=89))
        url = f"https://www.nseindia.com/api/corporates-pit?index=equities&from_date={cur.strftime('%d-%m-%Y')}&to_date={nxt.strftime('%d-%m-%Y')}"
        try:
            r = requests.get(url, headers=hdr, timeout=15)
            if r.status_code == 200:
                js = r.json()
                data = js.get("data", [])
                for item in data:
                    rows.append({
                        "symbol": str(item.get("symbol", "")).strip(),
                        "person_cat": str(item.get("personCategory", "")).strip(),
                        "acq_mode": str(item.get("acqMode", "")).strip(),
                        "tx_type": str(item.get("tdpTransactionType", "")).strip(),
                        "sec_val": item.get("secVal"),
                        "broadcast_dt": str(item.get("date", "")).strip(),
                    })
        except Exception as e:
            print(f"  [WARN] {cur}..{nxt}: {e}")
        cur = nxt + dt.timedelta(days=1)

    df = pd.DataFrame(rows)
    df["sec_val"] = pd.to_numeric(df["sec_val"], errors="coerce")
    df["broadcast_dt"] = pd.to_datetime(df["broadcast_dt"], errors="coerce")
    df = df.dropna(subset=["symbol", "broadcast_dt", "sec_val"])
    df["date"] = df["broadcast_dt"].dt.normalize()
    PIT_PARQUET.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(PIT_PARQUET, index=False)
    print(f"Cached {len(df):,} official SEBI PIT filings to {PIT_PARQUET}")
    return df


def main():
    pit = fetch_and_cache_pit()
    # Filter strictly to Promoter / Promoter Group Open-Market Purchases >= ₹1 Crore
    is_prom = pit["person_cat"].str.contains("Promoter", case=False, na=False)
    is_mkt_buy = (
        pit["acq_mode"].str.contains("Market Purchase", case=False, na=False)
        & pit["tx_type"].str.contains("Buy", case=False, na=False)
    )
    buys = pit[is_prom & is_mkt_buy & (pit["sec_val"] >= 10_000_000.0)].copy()
    print(f"Filtered to {len(buys):,} Promoter Open-Market Purchases >= ₹1 Cr ({buys['symbol'].nunique()} unique stocks).")

    # Load survivorship-free Bhavcopy security master
    bhav = pd.read_parquet(BHAV_PARQUET)
    bhav["date"] = pd.to_datetime(bhav["date"])
    bhav = bhav[bhav["date"] >= "2020-01-01"].copy()
    bhav["r_co"] = (bhav["open"] / bhav["prev_close"] - 1.0).clip(-0.25, 0.25)
    bhav["r_oc"] = (bhav["close"] / bhav["open"] - 1.0).clip(-0.25, 0.25)

    valid_syms = set(buys["symbol"]).intersection(set(bhav["symbol"]))
    bhav_sub = bhav[bhav["symbol"].isin(valid_syms)]
    r_co = bhav_sub.pivot_table(index="date", columns="symbol", values="r_co", aggfunc="first").sort_index()
    r_oc = bhav_sub.pivot_table(index="date", columns="symbol", values="r_oc", aggfunc="first").sort_index()
    raw_c = bhav_sub.pivot_table(index="date", columns="symbol", values="close", aggfunc="first").sort_index()
    cal = r_co.index

    # Map each public disclosure date -> strictly NEXT trading day Open[t+1]
    trig_mat = pd.DataFrame(0.0, index=cal, columns=r_co.columns)
    for _, row in buys.iterrows():
        sym = row["symbol"]
        if sym not in trig_mat.columns:
            continue
        # Strictly next trading day AFTER public broadcast date
        nxt_days = cal[cal > row["date"]]
        if len(nxt_days) == 0:
            continue
        d_in = nxt_days[0]
        # Require stock traded >= ₹50 on prior day
        prev_idx = cal.get_loc(d_in) - 1
        if prev_idx >= 0 and pd.notna(raw_c.iloc[prev_idx][sym]) and raw_c.iloc[prev_idx][sym] >= 50.0:
            trig_mat.loc[d_in, sym] = 1.0

    macro, _, _ = download_and_cache()
    r_p1, r_p2 = run_part1_true_nse_bhavcopy_pod1(macro)
    r_core = (0.70 * r_p1 + 0.30 * r_p2).reindex(cal).fillna(0.0)
    r_nifty = macro["NIFTY"].reindex(cal).ffill().pct_change().fillna(0.0)

    co_arr = r_co.fillna(0.0).values
    oc_arr = r_oc.fillna(0.0).values

    def sim_pit_hold(hold_days: int) -> pd.Series:
        active = (trig_mat.rolling(hold_days, min_periods=1).max() > 0).astype(float)
        # Equal weight up to max 10 slots (min 10% per slot -> excess sits in LIQUIDBEES 6.25%)
        n_act = active.sum(axis=1)
        W_df = active.div(n_act.clip(lower=10.0), axis=0)
        W_vals = W_df.values
        W_prev = np.zeros(W_vals.shape[1])
        eq = 300_000.0
        daily_r = np.zeros(len(cal))
        for i in range(len(cal)):
            r_on = float(np.dot(W_prev, co_arr[i]))
            W_new = W_vals[i]
            dW = W_new - W_prev
            to, n_sells = float(np.abs(dW).sum()), int((dW < -1e-6).sum())
            cost = to * ONE_WAY_COST + (n_sells * DP_CHARGE_PER_SELL_INR) / max(eq, 50_000.0)
            cash_w = max(0.0, 1.0 - float(W_new.sum()))
            r_id = float(np.dot(W_new, oc_arr[i])) + cash_w * RF_DAILY
            r_day = (1.0 + r_on) * (1.0 - cost) * (1.0 + r_id) - 1.0
            daily_r[i] = r_day
            eq *= (1.0 + r_day)
            W_prev = W_new
        return pd.Series(daily_r, index=cal)

    r_pit20 = sim_pit_hold(20)
    r_pit40 = sim_pit_hold(40)
    r_pit60 = sim_pit_hold(60)
    r_blend = 0.75 * r_core + 0.25 * r_pit40

    eval_s = "2020-04-01"
    rows = []
    for name, s in [
        ("0_NIFTY50 (2020-26)", r_nifty),
        ("1_FROZEN_BHAV_CORE (2020-26)", r_core),
        ("2_SEBI_PROMOTER_BUY_20D (NEXT_OPEN)", r_pit20),
        ("3_SEBI_PROMOTER_BUY_40D (NEXT_OPEN)", r_pit40),
        ("4_SEBI_PROMOTER_BUY_60D (NEXT_OPEN)", r_pit60),
        ("5_BLEND_75CORE_25PIT40", r_blend),
    ]:
        st = calc_stats(s, eval_s)
        corr_c = float(s.loc[eval_s:].corr(r_core.loc[eval_s:]))
        p_c = 50.0 if name.startswith("1_FROZEN") else paired_block_boot_prob(s.loc[eval_s:], r_core.loc[eval_s:])
        rows.append({"strategy": name, **st, "corr_core": round(corr_c, 2), "P_beat_Core%": p_c})

    out = pd.DataFrame(rows)
    out.to_csv(OUT_CSV, index=False)
    print("\n=== ROUND 14: OFFICIAL SEBI PROMOTER OPEN-MARKET BUYING (>=₹1 Cr, 2020-2026, NEXT_OPEN + DP) ===")
    print(out.to_string(index=False))


if __name__ == "__main__":
    main()
