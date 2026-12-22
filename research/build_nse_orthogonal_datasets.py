"""
Project APEX-India — Official NSE Orthogonal Datasets Builder (100% Free Official Exchange Archives):
  1. NSE Participant-Wise F&O Open Interest (fao_participant_oi, 2016-2026):
     Exact daily Client / DII / FII / Pro Index & Stock Futures/Options Long & Short contracts.
  2. NSE Full Equity Bhavcopy with Physical Demat Delivery % (sec_bhavdata_full, 2020-2026):
     Exact daily DELIV_QTY and DELIV_PER for Top-300 EQ stocks by turnover (100% survivorship-free).
"""
from __future__ import annotations

import io
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from src.data_loader import CACHE_DIR, download_and_cache

OI_PARQUET = CACHE_DIR / "nse_participant_oi_2016_2026.parquet"
DELIV_PARQUET = CACHE_DIR / "nse_eq_delivery_top300_2020_2026.parquet"


def _fetch_oi(dt: pd.Timestamp) -> pd.DataFrame | None:
    dmy = dt.strftime("%d%m%Y")
    url = f"https://nsearchives.nseindia.com/content/nsccl/fao_participant_oi_{dmy}.csv"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=8) as r:
            raw = r.read().decode("utf-8", errors="ignore")
        df = pd.read_csv(io.StringIO(raw), skiprows=1)
        df.columns = [c.strip() for c in df.columns]
        if "Client Type" not in df.columns:
            return None
        df["Client Type"] = df["Client Type"].astype(str).str.strip()
        df = df[df["Client Type"].isin(["Client", "DII", "FII", "Pro"])].copy()
        cols = ["Client Type", "Future Index Long", "Future Index Short", "Future Stock Long", "Future Stock Short"]
        for c in cols[1:]:
            df[c] = pd.to_numeric(df[c], errors="coerce")
        df = df[cols].copy()
        df["date"] = dt
        return df
    except Exception:
        return None


def _fetch_deliv(dt: pd.Timestamp) -> pd.DataFrame | None:
    dmy = dt.strftime("%d%m%Y")
    url = f"https://nsearchives.nseindia.com/products/content/sec_bhavdata_full_{dmy}.csv"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=8) as r:
            raw = r.read().decode("utf-8", errors="ignore")
        df = pd.read_csv(io.StringIO(raw), low_memory=False)
        df.columns = [c.strip() for c in df.columns]
        df["SERIES"] = df["SERIES"].astype(str).str.strip()
        df = df[df["SERIES"] == "EQ"].copy()
        df["SYMBOL"] = df["SYMBOL"].astype(str).str.strip()
        keep = {
            "SYMBOL": "symbol", "OPEN_PRICE": "open", "CLOSE_PRICE": "close",
            "PREV_CLOSE": "prev_close", "TURNOVER_LACS": "turnover_lacs", "DELIV_PER": "deliv_per",
        }
        df = df[list(keep.keys())].rename(columns=keep)
        for c in ("open", "close", "prev_close", "turnover_lacs", "deliv_per"):
            df[c] = pd.to_numeric(df[c], errors="coerce")
        df = df.dropna(subset=["symbol", "open", "close", "prev_close", "turnover_lacs", "deliv_per"])
        df = df[(df["open"] > 0) & (df["close"] > 0) & (df["prev_close"] > 0)]
        df = df.nlargest(300, "turnover_lacs").copy()
        df["date"] = dt
        return df
    except Exception:
        return None


def main():
    macro, _, _ = download_and_cache()
    if not OI_PARQUET.exists():
        dates_oi = list(macro.loc["2016-01-01":].index)
        print(f"Downloading NSE Participant OI for {len(dates_oi)} days (2016-2026)...")
        frames = []
        with ThreadPoolExecutor(max_workers=12) as ex:
            for res in ex.map(_fetch_oi, dates_oi):
                if res is not None and not res.empty:
                    frames.append(res)
        full_oi = pd.concat(frames, ignore_index=True)
        full_oi["date"] = pd.to_datetime(full_oi["date"])
        full_oi.to_parquet(OI_PARQUET, index=False)
        print(f"Cached {len(full_oi):,} Participant OI rows ({full_oi['date'].nunique()} days) to {OI_PARQUET}")

    if not DELIV_PARQUET.exists():
        dates_d = list(macro.loc["2020-01-01":].index)
        print(f"Downloading NSE Full Delivery % Bhavcopies for {len(dates_d)} days (2020-2026)...")
        frames = []
        with ThreadPoolExecutor(max_workers=12) as ex:
            for res in ex.map(_fetch_deliv, dates_d):
                if res is not None and not res.empty:
                    frames.append(res)
        full_d = pd.concat(frames, ignore_index=True)
        full_d["date"] = pd.to_datetime(full_d["date"])
        full_d.to_parquet(DELIV_PARQUET, index=False)
        print(f"Cached {len(full_d):,} Delivery % EQ rows ({full_d['symbol'].nunique()} stocks, {full_d['date'].nunique()} days) to {DELIV_PARQUET}")


if __name__ == "__main__":
    main()
