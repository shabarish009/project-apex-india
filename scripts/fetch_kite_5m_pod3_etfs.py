"""
Fetch and cache official Zerodha Kite 5-minute historical bars (2021-2026) for Pod 3 MTF:
  - NIFTYBEES (NSE EQ) -> symbol='NIFTYBEES'
  - BANKBEES  (NSE EQ) -> symbol='BANKBEES'
  - NIFTY 50  (NSE INDICES) -> symbol='NIFTY50'
  - NIFTY BANK (NSE INDICES) -> symbol='BANKNIFTY'

Output schema matches `run_india_canonical_4pod_v4_audit.py` & `v5_audit.py`:
  columns = ['symbol', 'ts', 'date', 'hhmm', 'open', 'high', 'low', 'close', 'volume']
  saved to: data/nse_cache/kite_etfs_nb_bb_5m_2021_2026.parquet
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import json
import time
import urllib.error
import urllib.request
from pathlib import Path

import pandas as pd

REPO = Path(__file__).resolve().parent.parent
SECRETS_PATH = Path("/home/ubuntu/.apex_india_secrets.json")
OUT_PATH = REPO / "data" / "nse_cache" / "kite_etfs_nb_bb_5m_2021_2026.parquet"

# Map Kite tradingsymbol -> canonical symbol name expected by Pod 3 audit scripts
SYMBOL_MAP = {
    "NIFTYBEES": "NIFTYBEES",
    "BANKBEES": "BANKBEES",
    "NIFTY 50": "NIFTY50",
    "NIFTY BANK": "BANKNIFTY",
}


def main() -> None:
    if not SECRETS_PATH.exists():
        raise FileNotFoundError(f"Missing Kite secrets file: {SECRETS_PATH}")
    sec = json.loads(SECRETS_PATH.read_text(encoding="utf-8"))
    api_key = sec.get("ZERODHA_API_KEY", "")
    access_token = sec.get("ZERODHA_ACCESS_TOKEN", "")
    if not api_key or not access_token:
        raise RuntimeError("ZERODHA_API_KEY or ZERODHA_ACCESS_TOKEN missing in secrets file.")

    hdr = {"X-Kite-Version": "3", "Authorization": f"token {api_key}:{access_token}"}

    # 1. Fail fast if token is expired
    try:
        req = urllib.request.Request("https://api.kite.trade/user/profile", headers=hdr)
        with urllib.request.urlopen(req, timeout=15) as r:
            prof = json.loads(r.read().decode("utf-8"))
        print(f"Kite auth OK: {prof.get('data', {}).get('user_shortname', 'OK')}", flush=True)
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"Kite auth failed (HTTP {e.code}): {body}") from e

    # 2. Resolve exact NSE instrument tokens
    req = urllib.request.Request("https://api.kite.trade/instruments/NSE", headers=hdr)
    with urllib.request.urlopen(req, timeout=30) as r:
        inst_text = r.read().decode("utf-8")

    tokens: dict[str, int] = {}
    for row in csv.DictReader(io.StringIO(inst_text)):
        tsym = row.get("tradingsymbol", "")
        seg = row.get("segment", "")
        if tsym in SYMBOL_MAP and seg in ("NSE", "INDICES"):
            tokens[SYMBOL_MAP[tsym]] = int(row["instrument_token"])

    missing = set(SYMBOL_MAP.values()) - set(tokens.keys())
    if missing:
        raise RuntimeError(f"Failed to resolve instrument tokens for: {sorted(missing)}")
    print(f"Resolved tokens: {tokens}", flush=True)

    # 3. Fetch 2021-01-01 .. 2026-12-23 in 90-day chunks (Kite 5m max is 100 days/call)
    chunks: list[tuple[str, str]] = []
    d = dt.date(2021, 1, 1)
    end = dt.date(2026, 12, 23)
    while d <= end:
        d2 = min(d + dt.timedelta(days=89), end)
        chunks.append((d.strftime("%Y-%m-%d"), d2.strftime("%Y-%m-%d")))
        d = d2 + dt.timedelta(days=1)

    rows: list[tuple] = []
    for sym in ["NIFTYBEES", "BANKBEES", "NIFTY50", "BANKNIFTY"]:
        tok = tokens[sym]
        sym_bars = 0
        for c1, c2 in chunks:
            url = (
                f"https://api.kite.trade/instruments/historical/{tok}/5minute"
                f"?from={c1}+09:15:00&to={c2}+15:30:00"
            )
            for attempt in range(3):
                try:
                    req = urllib.request.Request(url, headers=hdr)
                    with urllib.request.urlopen(req, timeout=20) as r:
                        data = json.loads(r.read().decode("utf-8"))
                    for c in data.get("data", {}).get("candles", []):
                        ts_str = c[0]  # e.g. '2021-01-01T09:15:00+0530'
                        rows.append((sym, ts_str, ts_str[:10], ts_str[11:16], c[1], c[2], c[3], c[4], c[5]))
                        sym_bars += 1
                    break
                except Exception as e:
                    if attempt == 2:
                        print(f"  WARN {sym} {c1}..{c2}: {e}", flush=True)
                    time.sleep(1.0)
            time.sleep(0.36)
        print(f"Fetched {sym}: {sym_bars:,} bars", flush=True)

    df = pd.DataFrame(
        rows,
        columns=["symbol", "ts", "date", "hhmm", "open", "high", "low", "close", "volume"],
    )
    df["date"] = pd.to_datetime(df["date"]).dt.normalize()
    df = df.drop_duplicates(subset=["symbol", "ts"]).sort_values(["symbol", "ts"]).reset_index(drop=True)

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(OUT_PATH, index=False)
    print(f"SAVED {OUT_PATH}: {len(df):,} rows, date range {df['date'].min().date()} -> {df['date'].max().date()}", flush=True)


if __name__ == "__main__":
    main()
