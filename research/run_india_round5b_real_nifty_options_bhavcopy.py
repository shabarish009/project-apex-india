"""
Project APEX-India — Round 5B: REAL Contract-Level NSE F&O Bhavcopy NIFTY Iron Condor Audit.

ZERO proxies. Downloads official NSE UDiFF F&O Bhavcopies (2024-07-08 -> 2026-12-18)
directly from nsearchives.nseindia.com, extracts real NIFTY CE/PE strike closing prices,
and simulates a strictly defined-risk 1-lot weekly NIFTY Iron Condor on ₹3,00,000 pledged collateral:
  - Entry: 4 trading days before weekly expiry (typically Friday close)
  - Structure: Sell ~2.0% OTM CE & PE; Buy +400pt OTM CE wing & -400pt OTM PE wing (strictly capped loss)
  - Lot size: 75 (SEBI post-Nov 2024 standard; ₹50k-₹60k hedged margin -> <= 20% of ₹3L!)
  - Exact Indian F&O friction: ₹80 brokerage (4 legs) + 0.10% sell STT + txn/GST + 2 pts/leg slippage (8 pts RT)
"""
from __future__ import annotations

import io
import json
import sys
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from src.data_loader import CACHE_DIR, download_and_cache

OUT_DIR = REPO / "results"
OPT_CACHE = CACHE_DIR / "nse_nifty_weekly_options_2024_2026.parquet"
LOT_SIZE = 75
WING_WIDTH = 400.0
OTM_PCT = 0.020
SLIP_PTS_TOTAL = 8.0  # 2 pts/leg x 4 legs
FIXED_BROK_INR = 80.0 # ₹20 x 4 legs


def _fetch_one_fo_bhav(dt: pd.Timestamp) -> pd.DataFrame | None:
    ymd = dt.strftime("%Y%m%d")
    url = f"https://nsearchives.nseindia.com/content/fo/BhavCopy_NSE_FO_0_0_0_{ymd}_F_0000.csv.zip"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=10) as r:
            raw = r.read()
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            csv_name = z.namelist()[0]
            with z.open(csv_name) as f:
                df = pd.read_csv(
                    f,
                    usecols=["TradDt", "FinInstrmTp", "TckrSymb", "XpryDt", "StrkPric", "OptnTp", "ClsPric", "UndrlygPric"],
                    low_memory=False,
                )
        sub = df[(df["TckrSymb"] == "NIFTY") & (df["FinInstrmTp"] == "IDO")].copy()
        if sub.empty:
            return None
        return sub
    except Exception:
        return None


def load_real_nifty_options(dates: list[pd.Timestamp]) -> pd.DataFrame:
    if OPT_CACHE.exists():
        return pd.read_parquet(OPT_CACHE)
    print(f"Fetching official NSE UDiFF F&O Bhavcopies for {len(dates)} dates (Fridays/Expiries)...")
    frames = []
    with ThreadPoolExecutor(max_workers=10) as ex:
        for res in ex.map(_fetch_one_fo_bhav, dates):
            if res is not None:
                frames.append(res)
    full = pd.concat(frames, ignore_index=True)
    full["TradDt"] = pd.to_datetime(full["TradDt"])
    full["XpryDt"] = pd.to_datetime(full["XpryDt"])
    full["StrkPric"] = pd.to_numeric(full["StrkPric"], errors="coerce")
    full["ClsPric"] = pd.to_numeric(full["ClsPric"], errors="coerce")
    full["UndrlygPric"] = pd.to_numeric(full["UndrlygPric"], errors="coerce")
    OPT_CACHE.parent.mkdir(parents=True, exist_ok=True)
    full.to_parquet(OPT_CACHE, index=False)
    print(f"Cached {len(full):,} real NIFTY option-chain rows to {OPT_CACHE}")
    return full


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    macro, _, _ = download_and_cache()
    # Focus on Fridays (entry day) from 2024-07-08 (UDiFF launch) to 2026-12-18
    sub_idx = macro.loc["2024-07-08":].index
    fridays = [d for d in sub_idx if d.weekday() == 4]
    opt_df = load_real_nifty_options(fridays)

    nifty_close = macro["NIFTY"]
    vix = macro["INDIAVIX"]
    vix_ema20 = vix.ewm(span=20, adjust=False).mean()

    trades = []
    for dt in sorted(opt_df["TradDt"].unique()):
        day = opt_df[opt_df["TradDt"] == dt]
        # Nearest weekly expiry strictly > dt (3 to 7 calendar days ahead)
        exps = sorted([e for e in day["XpryDt"].unique() if 3 <= (e - dt).days <= 7])
        if not exps:
            continue
        exp = exps[0]
        chain = day[day["XpryDt"] == exp]
        spot_in = float(chain["UndrlygPric"].dropna().iloc[0])

        # Find expiry-day Nifty close from official macro index (nearest trading day <= exp)
        exp_dates = nifty_close.index[nifty_close.index <= exp]
        if len(exp_dates) == 0 or exp_dates[-1] <= dt:
            continue
        spot_exp = float(nifty_close.loc[exp_dates[-1]])

        # Pick strikes: ~2.0% OTM CE & PE (rounded to nearest 50), wings +400 / -400
        k_ce_short = round((spot_in * (1.0 + OTM_PCT)) / 50.0) * 50.0
        k_ce_long = k_ce_short + WING_WIDTH
        k_pe_short = round((spot_in * (1.0 - OTM_PCT)) / 50.0) * 50.0
        k_pe_long = k_pe_short - WING_WIDTH

        def get_px(strike: float, tp: str) -> float | None:
            m = chain[(chain["StrkPric"] == strike) & (chain["OptnTp"] == tp)]
            if m.empty:
                return None
            return float(m["ClsPric"].iloc[0])

        p_cs = get_px(k_ce_short, "CE")
        p_cl = get_px(k_ce_long, "CE")
        p_ps = get_px(k_pe_short, "PE")
        p_pl = get_px(k_pe_long, "PE")
        if any(x is None for x in (p_cs, p_cl, p_ps, p_pl)):
            continue

        credit_pts = (p_cs - p_cl) + (p_ps - p_pl)
        # Intrinsic payoff at expiry
        ce_loss = max(0.0, spot_exp - k_ce_short) - max(0.0, spot_exp - k_ce_long)
        pe_loss = max(0.0, k_pe_short - spot_exp) - max(0.0, k_pe_long - spot_exp)
        gross_pts = credit_pts - ce_loss - pe_loss

        # Exact Indian F&O friction: 8 pts slippage + ₹80 brokerage + 0.1% sell STT on short premiums
        sell_turnover = (p_cs + p_ps) * LOT_SIZE
        stt_and_fees = sell_turnover * 0.0015 + FIXED_BROK_INR
        net_inr = (gross_pts - SLIP_PTS_TOTAL) * LOT_SIZE - stt_and_fees

        vix_val = float(vix.loc[dt]) if dt in vix.index else 15.0
        vix_e20 = float(vix_ema20.loc[dt]) if dt in vix_ema20.index else 15.0
        vix_ok = (vix_val <= 24.0) and (vix_val < 1.15 * vix_e20)

        trades.append({
            "entry_dt": str(pd.Timestamp(dt).date()),
            "expiry_dt": str(pd.Timestamp(exp).date()),
            "spot_in": round(spot_in, 1),
            "spot_exp": round(spot_exp, 1),
            "credit_pts": round(credit_pts, 2),
            "gross_pts": round(gross_pts, 2),
            "net_inr_1lot": round(net_inr, 2),
            "ret_on_3L_pct": round(net_inr / 300_000.0 * 100.0, 3),
            "vix_ok": vix_ok,
        })

    df = pd.DataFrame(trades)
    df.to_csv(OUT_DIR / "india_round5b_real_nifty_iron_condor.csv", index=False)

    for label, sub in [("ALL_WEEKS (1 lot on ₹3L)", df), ("VIX_GATED (1 lot on ₹3L)", df[df["vix_ok"]])]:
        if sub.empty:
            continue
        r = sub["ret_on_3L_pct"].values / 100.0
        yrs = max(0.5, len(df) / 52.0)
        tot_inr = sub["net_inr_1lot"].sum()
        ann_pct = ((1.0 + tot_inr / 300_000.0) ** (1.0 / yrs) - 1.0) * 100.0
        sh = (r.mean() / (r.std() + 1e-12)) * np.sqrt(len(sub) / yrs)
        wr = (sub["net_inr_1lot"] > 0).mean() * 100.0
        worst = sub["net_inr_1lot"].min()
        print(f"\n=== {label} ===")
        print(f"  Weeks Traded: {len(sub)}/{len(df)} ({yrs:.2f} yrs) | Win Rate: {wr:.1f}%")
        print(f"  Total Net P&L (1 lot): ₹{tot_inr:,.0f} | Annualized Carry on ₹3L: {ann_pct:+.2f}%/yr | Sharpe: {sh:.2f}")
        print(f"  Worst Single Week (capped by 400pt wing): ₹{worst:,.0f} ({worst/300000*100:.2f}% of ₹3L)")


if __name__ == "__main__":
    main()
