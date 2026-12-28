"""
Project APEX-India — Hardened Virtual Paper Broker, Separate SHA-256 Blotters & Unified FIFO Tax Engine.

Re-Audit Remediation Complete (per ChatGPT Adversarial Audit of 344f38a):
  - MODE: PAPER_SHADOW_ONLY_ZERO_LIVE_ORDERS (ZERO live order placement APIs exist).
  - Separate SHA-256 hash-chained blotters & separate unified FIFO tax ledgers per track:
      * V4_4POD   -> results/virtual_platform/virtual_blotter_v4.jsonl
      * V3_FROZEN -> results/virtual_platform/virtual_blotter_v3.jsonl
  - FULL Pod 3 (IND_ON_RIP) lifecycle implemented:
      * 15:20 IST entry (`enter_pod3_overnight`): consumes `rec["pod3_ind_on_rip"]`, persists exact
        `pod3_overnight` legs (qty, entry_price, notional, margin_used, funded_inr, broker_mtf_snapshot),
        deducts ₹20/leg entry brokerage + entry spread, logs SHA-256 BUY_MTF fills & FIFO buy lots.
      * 09:20 IST next-session exit (`exit_pod3_overnight`): runs BEFORE any rebalance, exits all
        active legs at live 09:20 LTP, deducts exact 0.04%/night funded interest + ₹20/leg exit
        brokerage + exit spread, logs SHA-256 SELL_MTF fills & FIFO sell lots in SAME account ledger.
  - Dedicated `compute_v4_pod2_target()` for canonical V4 Pod 2 (`T-2 15:20 -> T+5 15:20`, 24% NAV).
  - Fail-closed Pod 4 Gold freshness guard: raises `IndiaShadowDataError` if Gold data is stale
    relative to `cutoff_dt` (zero silent fallback to historical caches).
  - 0.0% fictional yield on idle free MTF cash (no automatic RF credit on MTF-funding cash).
"""
from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import json
import math
import os
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Iterator

try:
    import fcntl  # type: ignore[import-not-found]
except ImportError:
    fcntl = None  # Windows fallback uses msvcrt
    import msvcrt  # type: ignore[import-not-found]

import numpy as np
import pandas as pd

from src.apex_india_3l_shadow import (
    DEFAULT_CAPITAL_INR,
    PARAMETER_HASH,
    IndiaShadowDataError,
    _is_in_sip_window,
    canonical_json,
    compute_stateful_shadow_signal,
    default_zerodha_mtf_snapshot,
    evaluate_pod3_ind_on_rip,
)
from src.india_tax_ledger import IndiaFIFOTaxLedger, infer_tax_asset_class
from src.nse_bhavcopy_loader import (
    FULL_BHAV_PARQUET,
    load_complete_bhavcopy_panel,
    load_nifty50_official,
    update_official_nse_cache,
)
from src.nse_holidays import next_nse_trading_day

REPO = Path(__file__).resolve().parent.parent
VP_DIR = Path(os.environ.get("APEX_STATE_DIR", str(REPO / "results" / "virtual_platform")))
VP_STATE_PATH = VP_DIR / "virtual_broker_state.json"
VP_BLOTTER_V4_PATH = VP_DIR / "virtual_blotter_v4.jsonl"
VP_BLOTTER_V3_PATH = VP_DIR / "virtual_blotter_v3.jsonl"
VP_NAV_PATH = VP_DIR / "virtual_nav_history.jsonl"
VP_EVENTS_PATH = VP_DIR / "operational_events.jsonl"

DEFAULT_EXTERNAL_SECRETS = Path(
    os.environ.get(
        "APEX_SECRETS_PATH",
        str(Path.home() / ".gemini" / "antigravity" / "scratch" / ".apex_india_secrets.json"),
    )
)

MODE = "PAPER_SHADOW_ONLY_ZERO_LIVE_ORDERS"
STOCK_ONE_WAY_COST = 0.00175
ETF_ONE_WAY_COST = 0.0005
DP_CHARGE_INR = 15.34           # Zerodha live CDSL DP charge: ₹13 + 18% GST per ISIN sold
MTF_BROK_PER_SIDE_INR = 20.0
MTF_PLEDGE_CHARGE_INR = 17.70   # Zerodha CDSL MTF pledge fee: ₹15 + 18% GST per ISIN
MTF_UNPLEDGE_DP_INR = 17.70     # Zerodha CDSL MTF unpledge fee: ₹15 + 18% GST per ISIN (verified live)
MTF_STAMP_DUTY_RATE = 0.00015   # 0.015% Indian buy-side stamp duty on delivery/MTF
MTF_ETF_SELL_STT_RATE = 0.00001 # 0.001% Indian equity ETF sell-side STT
MTF_EXCHANGE_SEBI_GST_RATE = 0.00004  # ~0.004% NSE txn + SEBI + 18% GST
MTF_DAILY_RATE = 0.0004
ETF_POD3_HALF_SPREAD = 0.00025  # 2.5 bps per side = 5 bps RT
FREE_MTF_CASH_DAILY_YIELD = 0.0  # Strict 0% yield on immediately usable MTF cash
SEBI_EPI_SELL_CREDIT_FRAC = 0.80  # SEBI Peak Margin: max 80% of CNC sell proceeds usable intraday for CNC buys
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


_BLOTTER_FILENAMES: dict[str, str] = {
    "V4_4POD": "virtual_blotter_v4.jsonl",
    "V3_FROZEN": "virtual_blotter_v3.jsonl",
    "APEX_LTCG_15": "virtual_blotter_apex_ltcg_15.jsonl",
    "V5A_CORE": "virtual_blotter_v5a_core.jsonl",
    "PASSIVE_80_20": "virtual_blotter_passive_80_20.jsonl",
}

ALL_SHADOW_TRACKS: tuple[str, ...] = (
    "APEX_LTCG_15",
    "V5A_CORE",
    "V4_4POD",
    "V3_FROZEN",
    "PASSIVE_80_20",
)


def blotter_path_for_track(track_id: str, base_dir: Path = VP_DIR) -> Path:
    fname = _BLOTTER_FILENAMES.get(track_id, f"virtual_blotter_{track_id.lower()}.jsonl")
    return base_dir / fname


def arb_fund_nav_as_of(as_of_date: str, annual_yield: float = 0.0685) -> float:
    """Deterministic Direct-Growth Equity Arbitrage MF NAV proxy anchored at 2026-01-01 = 100.00."""
    days = max(0, int((pd.Timestamp(as_of_date).normalize() - pd.Timestamp("2026-01-01")).days))
    return round(100.0 * ((1.0 + annual_yield) ** (days / 365.25)), 4)


def _atomic_write_text(path: Path, text: str) -> None:
    """Crash-safe atomic file write (write temp file in same dir, fsync, os.replace)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


@contextlib.contextmanager
def broker_state_lock(state_dir: Path = VP_DIR) -> Iterator[None]:
    """Exclusive cross-process advisory file lock preventing daemon/dashboard state races (POSIX + Windows)."""
    state_dir.mkdir(parents=True, exist_ok=True)
    lock_path = state_dir / ".virtual_broker.lock"
    with lock_path.open("a+", encoding="utf-8") as lock_fh:
        if fcntl is not None:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)
        else:
            lock_fh.seek(0)
            msvcrt.locking(lock_fh.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                lock_fh.seek(0)
                msvcrt.locking(lock_fh.fileno(), msvcrt.LK_UNLCK, 1)


def log_operational_event(
    event_type: str,
    details: dict[str, Any] | None = None,
    severity: str = "INFO",
    events_path: Path = VP_EVENTS_PATH,
) -> dict[str, Any]:
    """
    Append-only operational incident & audit logger (Governance Rule #11):
    honestly records Kite outages, stale fallbacks, skipped Pod 3 triggers, holiday skips,
    corporate-action adjustments, and daemon errors without ever failing the caller.
    """
    rec = {
        "timestamp_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "severity": str(severity).upper(),
        "event_type": str(event_type),
        "mode": MODE,
        "details": details or {},
    }
    try:
        events_path.parent.mkdir(parents=True, exist_ok=True)
        with events_path.open("a", encoding="utf-8") as fh:
            fh.write(canonical_json(rec) + "\n")
    except Exception:
        pass
    return rec


# --- EXTERNAL SECRETS & READ-ONLY KITE CONNECT v3 CLIENT ---

def load_external_secrets(path: Path = DEFAULT_EXTERNAL_SECRETS) -> dict[str, str]:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_external_secrets(obj: dict[str, str], path: Path = DEFAULT_EXTERNAL_SECRETS) -> None:
    _atomic_write_text(path, json.dumps(obj, indent=2) + "\n")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def get_kite_login_url(secrets_path: Path = DEFAULT_EXTERNAL_SECRETS) -> str:
    sec = load_external_secrets(secrets_path)
    api_key = sec.get("ZERODHA_API_KEY", "")
    return f"https://kite.zerodha.com/connect/login?v=3&api_key={api_key}" if api_key else ""


def extract_kite_request_token(raw_text: str) -> str | None:
    """
    Smart Kite request_token extractor handling:
      - Normal redirect URLs (`http://127.0.0.1:5000/?...&request_token=XYZ`)
      - iOS/Android single- or double-URL-encoded error-page wrappers (`%3D`, `%253D`, `error_page_loaded.html?url=...`)
      - Surrounding prose/newlines/quotes
      - `/token <anything>` prefix
      - Bare 32-char alphanumeric Kite request_token pasted directly
    """
    import re

    txt = (raw_text or "").strip()
    if not txt:
        return None
    # Unquote up to 3 times to handle nested / double-encoded mobile browser wrappers
    decoded = txt
    for _ in range(3):
        nxt = urllib.parse.unquote(decoded)
        if nxt == decoded:
            break
        decoded = nxt

    # Strip optional /token prefix
    if decoded.lower().startswith("/token"):
        parts = decoded.split(None, 1)
        decoded = parts[1].strip() if len(parts) > 1 else ""

    # 1. Explicit request_token=... match (case-insensitive key)
    m = re.search(r"request_token\s*=\s*([A-Za-z0-9_-]{16,64})", decoded, flags=re.IGNORECASE)
    if m:
        return m.group(1).strip()

    # 2. Bare 32-char alphanumeric Kite token (no spaces, no slashes, looks like Kite token)
    cleaned = decoded.strip(" \t\r\n\"'`<>")
    if re.fullmatch(r"[A-Za-z0-9]{24,48}", cleaned) and any(c.isdigit() for c in cleaned) and any(c.isalpha() for c in cleaned):
        return cleaned

    return None


def exchange_kite_request_token(request_token: str, secrets_path: Path = DEFAULT_EXTERNAL_SECRETS) -> dict[str, Any]:
    tok = extract_kite_request_token(request_token) or ""
    if not tok:
        return {"ok": False, "error": "Could not extract valid request_token from input"}

    sec = load_external_secrets(secrets_path)
    api_key = sec.get("ZERODHA_API_KEY", "")
    api_secret = sec.get("ZERODHA_API_SECRET", "")
    if not api_key or not api_secret:
        return {"ok": False, "error": "ZERODHA_API_KEY or ZERODHA_API_SECRET missing in external secrets"}

    checksum = hashlib.sha256((api_key + tok + api_secret).encode("utf-8")).hexdigest()
    body = urllib.parse.urlencode({"api_key": api_key, "request_token": tok, "checksum": checksum}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.kite.trade/session/token",
        data=body,
        headers={"X-Kite-Version": "3", "Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))["data"]
        sec["ZERODHA_ACCESS_TOKEN"] = data["access_token"]
        sec["updated_utc"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        save_external_secrets(sec, secrets_path)
        return {"ok": True, "user_id": data.get("user_id", ""), "updated_utc": sec["updated_utc"]}
    except urllib.error.HTTPError as e:
        msg = e.read().decode("utf-8", errors="ignore")
        return {"ok": False, "error": f"HTTP {e.code}: {msg[:200]}"}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def check_kite_status(secrets_path: Path = DEFAULT_EXTERNAL_SECRETS) -> dict[str, Any]:
    sec = load_external_secrets(secrets_path)
    api_key = sec.get("ZERODHA_API_KEY", "")
    access_token = sec.get("ZERODHA_ACCESS_TOKEN", "")
    if not api_key or not access_token:
        return {"connected": False, "reason": "No access_token", "login_url": get_kite_login_url(secrets_path)}
    req = urllib.request.Request(
        "https://api.kite.trade/quote/ltp?i=NSE:NIFTY%2050",
        headers={"X-Kite-Version": "3", "Authorization": f"token {api_key}:{access_token}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            j = json.loads(resp.read().decode("utf-8"))
        ltp = j.get("data", {}).get("NSE:NIFTY 50", {}).get("last_price")
        return {"connected": True, "nifty50_ltp": ltp, "updated_utc": sec.get("updated_utc", "")}
    except Exception as e:
        return {"connected": False, "reason": str(e)[:120], "login_url": get_kite_login_url(secrets_path)}


def fetch_kite_ltps(symbols: list[str], secrets_path: Path = DEFAULT_EXTERNAL_SECRETS) -> dict[str, float]:
    if not symbols:
        return {}
    sec = load_external_secrets(secrets_path)
    api_key = sec.get("ZERODHA_API_KEY", "")
    access_token = sec.get("ZERODHA_ACCESS_TOKEN", "")
    if not api_key or not access_token:
        return {}
    pairs = []
    for s in symbols:
        if s == "NIFTY50":
            pairs.append(("i", "NSE:NIFTY 50"))
        elif s == "BANKNIFTY":
            pairs.append(("i", "NSE:NIFTY BANK"))
        else:
            pairs.append(("i", f"NSE:{s}"))
    url = "https://api.kite.trade/quote/ltp?" + urllib.parse.urlencode(pairs)
    req = urllib.request.Request(
        url, headers={"X-Kite-Version": "3", "Authorization": f"token {api_key}:{access_token}"}
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8")).get("data", {})
        out: dict[str, float] = {}
        for k, v in data.items():
            sym = k.replace("NSE:", "")
            if sym == "NIFTY 50":
                sym = "NIFTY50"
            elif sym == "NIFTY BANK":
                sym = "BANKNIFTY"
            lp = v.get("last_price")
            if lp is not None and float(lp) > 0:
                out[sym] = float(lp)
        return out
    except Exception as e:
        log_operational_event("KITE_LTP_FETCH_ERROR", {"error": str(e)[:200], "symbol_count": len(symbols)}, severity="WARNING")
        return {}


def fetch_live_intraday_0920_1520_returns(secrets_path: Path = DEFAULT_EXTERNAL_SECRETS) -> tuple[float, float] | None:
    sec = load_external_secrets(secrets_path)
    api_key = sec.get("ZERODHA_API_KEY", "")
    access_token = sec.get("ZERODHA_ACCESS_TOKEN", "")
    if not api_key or not access_token:
        log_operational_event("KITE_INTRADAY_NO_TOKEN", {"reason": "Missing API key or access token"}, severity="WARNING")
        return None
    hdr = {"X-Kite-Version": "3", "Authorization": f"token {api_key}:{access_token}"}
    today_str = dt.datetime.now(IST).strftime("%Y-%m-%d")
    rets = []
    for tok in ("256265", "260105"):
        url = f"https://api.kite.trade/instruments/historical/{tok}/5minute?from={today_str}&to={today_str}"
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=hdr), timeout=10) as resp:
                candles = json.loads(resp.read().decode("utf-8")).get("data", {}).get("candles", [])
            o920, c1520 = None, None
            for c in candles:
                hhmm = c[0][11:16]
                if hhmm == "09:20":
                    o920 = float(c[1])
                if "15:15" <= hhmm <= "15:20":
                    c1520 = float(c[4])
            if o920 and c1520 and o920 > 0:
                rets.append(c1520 / o920 - 1.0)
            else:
                log_operational_event(
                    "KITE_INTRADAY_INCOMPLETE_CANDLES",
                    {"instrument_token": tok, "date": today_str, "candles_count": len(candles)},
                    severity="WARNING",
                )
                return None
        except Exception as e:
            log_operational_event(
                "KITE_INTRADAY_FETCH_ERROR",
                {"instrument_token": tok, "date": today_str, "error": str(e)[:200]},
                severity="WARNING",
            )
            return None
    return (rets[0], rets[1]) if len(rets) == 2 else None


def send_telegram_alert(text: str, secrets_path: Path = DEFAULT_EXTERNAL_SECRETS) -> dict[str, Any]:
    sec = load_external_secrets(secrets_path)
    bot_tok = sec.get("TELEGRAM_BOT_TOKEN", "")
    chat_id = sec.get("TELEGRAM_AUTHORIZED_CHAT_ID", "")
    if not bot_tok or not chat_id:
        return {"ok": False, "error": "Telegram credentials not found in external secrets"}
    url = f"https://api.telegram.org/bot{bot_tok}/sendMessage"
    for payload in (
        {"chat_id": chat_id, "text": text, "parse_mode": "Markdown"},
        {"chat_id": chat_id, "text": text},
    ):
        body = urllib.parse.urlencode(payload).encode("utf-8")
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=body, method="POST"), timeout=12) as resp:
                j = json.loads(resp.read().decode("utf-8"))
            return {"ok": bool(j.get("ok")), "message_id": j.get("result", {}).get("message_id")}
        except urllib.error.HTTPError as e:
            if e.code == 400 and "parse_mode" in payload:
                continue  # fallback cleanly to plain text when URLs contain underscores
            return {"ok": False, "error": str(e)}
        except Exception as e:
            return {"ok": False, "error": str(e)}
    return {"ok": False, "error": "Failed to send Telegram message"}


# --- DEDICATED V4 POD 2 & POD 4 SIGNAL GENERATORS ---

def compute_v4_pod2_target(
    trade_dt: pd.Timestamp,
    cal: pd.DatetimeIndex,
    nav_inr: float,
    juniorbees_price: float,
    weight: float = 0.24,
) -> dict[str, dict[str, Any]]:
    """
    Dedicated canonical V4 Pod 2 target generator (T-2 15:20 -> T+5 15:20 clean VWAP).
    Completely independent of v3 NEXT_OPEN Pod 2 output.
    """
    if not np.isfinite(juniorbees_price) or juniorbees_price <= 0.0:
        raise IndiaShadowDataError(f"Invalid JUNIORBEES price for V4 Pod 2: {juniorbees_price}")
    in_sip_t2 = _is_in_sip_window(pd.Timestamp(trade_dt).normalize(), cal)
    if not in_sip_t2:
        return {}
    qty = int(math.floor((nav_inr * weight) / juniorbees_price))
    if qty <= 0:
        return {}
    return {
        "JUNIORBEES": {
            "qty": qty,
            "price": float(juniorbees_price),
            "pod": "POD2",
            "is_equity_stt": True,
            "tax_asset_class": "EQUITY_STT",
        }
    }


def compute_tier2_liquidcase_target(
    nav_inr: float,
    pod1_invested_target_inr: float,
    pod4_gold_active: bool,
    liquidcase_price: float,
    pod1_weight: float = 0.56,
    pod4_weight: float = 0.20,
    pod2_invested_target_inr: float = 0.0,
    mtf_reserve_weight: float = 0.40,
    min_trade_inr: float = 5_000.0,
) -> dict[str, dict[str, Any]]:
    """
    Canonical V5D Two-Tier Zerodha Treasury Tranching (`LIQUIDCASE` ETF on Kite):
      - Strictly preserves `mtf_reserve_weight` (default 40% of NAV, above the 38.75% analytical
        dual-trigger 1.5x Pod 3 MTF margin + 10% RMS buffer floor) as 0.0% settled free cash so
        ZERO dual-trigger Pod 3 rip days are ever scaled down by treasury sweeps.
      - Sweeps ONLY true excess structural idle cash above the 40% MTF reserve (minimum ₹5,000
        to avoid dust churn) into integer shares of unpledged NSE:LIQUIDCASE (instant 80% EPI
        CNC buying power on Kite, ₹0 exit load, Sec 50AA slab tax).
    """
    if not np.isfinite(liquidcase_price) or liquidcase_price <= 0.0:
        raise IndiaShadowDataError(f"Invalid LIQUIDCASE price: {liquidcase_price}")
    pod4_invested = (nav_inr * pod4_weight) if pod4_gold_active else 0.0
    core_invested = max(0.0, float(pod1_invested_target_inr)) + max(0.0, float(pod2_invested_target_inr)) + pod4_invested
    total_idle = max(0.0, float(nav_inr) - core_invested)
    budget = max(0.0, total_idle - float(nav_inr) * float(mtf_reserve_weight))
    if budget < float(min_trade_inr):
        return {}
    qty = int(math.floor(budget / liquidcase_price))
    if qty <= 0:
        return {}
    return {
        "LIQUIDCASE": {
            "qty": qty,
            "price": float(liquidcase_price),
            "pod": "TREASURY_LIQUIDCASE",
            "is_equity_stt": False,
            "tax_asset_class": "SPECIFIED_DEBT_MF_50AA",
        }
    }


def _latest_bhav_symbol_close(symbol: str) -> float | None:
    if not FULL_BHAV_PARQUET.exists():
        return None
    df = pd.read_parquet(FULL_BHAV_PARQUET, columns=["date", "symbol", "close"])
    sub = df[df["symbol"] == symbol].sort_values("date")
    if sub.empty:
        return None
    px = float(sub["close"].iloc[-1])
    return px if np.isfinite(px) and px > 0 else None


def evaluate_pod4_gold_signal_strict(
    gold_close_series: pd.Series,
    cutoff_dt: pd.Timestamp,
) -> bool:
    """
    Strict fail-closed Pod 4 (DIAG_5A: GOLDBEES > SMA126) evaluator.
    Hard-fails if the Gold series' latest date is stale relative to `cutoff_dt` (zero silent fallback!).
    """
    s = gold_close_series.dropna().sort_index()
    if len(s) < 126:
        raise IndiaShadowDataError(f"Insufficient GOLDBEES history for Pod 4 SMA126: {len(s)} bars")
    last_dt = pd.Timestamp(s.index[-1]).normalize()
    req_dt = pd.Timestamp(cutoff_dt).normalize()
    if last_dt < req_dt:
        raise IndiaShadowDataError(
            f"Stale GOLDBEES data for Pod 4: last date {last_dt.date()} < cutoff_dt {req_dt.date()}"
        )
    s_cut = s.loc[:req_dt]
    if len(s_cut) < 126 or not np.isfinite(float(s_cut.iloc[-1])) or float(s_cut.iloc[-1]) <= 0:
        raise IndiaShadowDataError(f"Invalid GOLDBEES close at {req_dt.date()}")
    sma126 = float(s_cut.rolling(126, min_periods=126).mean().iloc[-1])
    return bool(float(s_cut.iloc[-1]) > sma126)


# --- VIRTUAL PAPER BROKER STATE & EXECUTION ENGINE ---

def _new_track(name: str, capital_inr: float = DEFAULT_CAPITAL_INR) -> dict[str, Any]:
    return {
        "track_id": name,
        "starting_capital_inr": float(capital_inr),
        "cash_inr": float(capital_inr),
        "unsettled_cash_inr": 0.0,
        "unsettled_settlement_date": None,
        "blocked_mtf_margin_inr": 0.0,
        "positions": {},
        "pod3_overnight": None,
        "shadow_state": None,
        "pod4_gold_active": False,
        "pod4_rebalance_date": None,
        "total_charges_inr": 0.0,
        "total_dp_inr": 0.0,
        "total_mtf_interest_inr": 0.0,
        "total_rf_earned_inr": 0.0,
        "tax_lots": {},
        "realised_events": [],
        "paid_tax_fys": [],
        "total_tax_paid_inr": 0.0,
        "last_rebalance_date": None,
        "ltcg_last_quarter": None,
    }


def load_broker_state(state_path: Path = VP_STATE_PATH) -> dict[str, Any]:
    if not state_path.exists():
        return {
            "schema_version": "apex_india_virtual_broker_v5_0",
            "mode": MODE,
            "parameter_hash": PARAMETER_HASH,
            "created_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "last_updated_utc": None,
            "last_bhavcopy_date": None,
            "nifty50_start_close": None,
            "tracks": {tid: _new_track(tid, DEFAULT_CAPITAL_INR) for tid in ALL_SHADOW_TRACKS},
        }
    st = json.loads(state_path.read_text(encoding="utf-8"))
    tracks = st.setdefault("tracks", {})
    for tid in ALL_SHADOW_TRACKS:
        if tid not in tracks:
            tracks[tid] = _new_track(tid, DEFAULT_CAPITAL_INR)
        else:
            tracks[tid].setdefault("paid_tax_fys", [])
            tracks[tid].setdefault("total_tax_paid_inr", 0.0)
    return st


def settle_fy_tax_if_due(
    track: dict[str, Any],
    as_of_date: str,
    events_path: Path | None = None,
) -> float:
    """
    Deduct any unpaid prior Indian Financial Year (April 1 - March 31) realized tax liability
    directly from `cash_inr` so multi-year shadow NAV is genuinely post-tax.
    """
    from src.india_tax_ledger import indian_fy

    cur_fy = indian_fy(pd.Timestamp(as_of_date))
    paid_fys = set(track.get("paid_tax_fys") or [])
    ledger = _reconstruct_tax_ledger(track)
    sched = ledger.compute_fy_tax_schedule()
    total_paid_now = 0.0
    for row in sched:
        fy = str(row["fy"])
        due = round(float(row.get("total_tax_inr", 0.0)), 2)
        if fy < cur_fy and fy not in paid_fys:
            paid_fys.add(fy)
            if due > 0.0:
                track["cash_inr"] = round(float(track.get("cash_inr", 0.0)) - due, 2)
                track["total_tax_paid_inr"] = round(float(track.get("total_tax_paid_inr", 0.0)) + due, 2)
                total_paid_now = round(total_paid_now + due, 2)
                if events_path is not None:
                    log_operational_event(
                        "FY_TAX_DEBITED",
                        {"track": track["track_id"], "fy": fy, "as_of_date": as_of_date, "tax_inr": due},
                        severity="INFO",
                        events_path=events_path,
                    )
    track["paid_tax_fys"] = sorted(paid_fys)
    return total_paid_now


def compute_apex_ltcg_15_targets(
    panel: dict[str, Any],
    track: dict[str, Any],
    nav_inr: float,
    prices: dict[str, float],
    exec_dt: pd.Timestamp,
    top_n: int = 15,
    gold_weight: float = 0.20,
) -> dict[str, dict[str, Any]]:
    """
    Pre-registered `APEX-LTCG-15` (0x Leverage, 4x/yr Quarterly Pre-Open):
      - 20% Passive Buy-and-Hold GOLDBEES (bought once at bootstrap, never churned).
      - 80% Top-15 Equal-Weight Jegadeesh-Titman 12-1 Momentum (Rank 31-200).
      - Strict 366d LTCG Winner Lock (0 STCG sells; exploits ₹1.25L/yr Sec 112A 0% shield)
        + immediate STCL loser harvest when rank drops > 2*top_n.
    """
    q_label = f"{exec_dt.year}Q{exec_dt.quarter}"
    positions = track.get("positions", {})
    is_bootstrap = len(positions) == 0
    is_quarter_rebal = is_bootstrap or (track.get("ltcg_last_quarter") != q_label)

    if not is_quarter_rebal:
        return _preserve_positions_as_targets(track, prices)

    track["ltcg_last_quarter"] = q_label
    targets = _preserve_positions_as_targets(track, prices)

    # 1. Passive 20% GOLDBEES (bought once at bootstrap or if missing on first valid price)
    if (is_bootstrap or "GOLDBEES" not in positions) and "GOLDBEES" in prices and float(prices["GOLDBEES"]) > 0:
        g_px = float(prices["GOLDBEES"])
        gq = int(math.floor((nav_inr * gold_weight) / (g_px * (1.0 + ETF_ONE_WAY_COST))))
        if gq > 0:
            targets["GOLDBEES"] = {
                "qty": gq,
                "price": g_px,
                "pod": "POD4_GOLD",
                "is_equity_stt": False,
                "tax_asset_class": "GOLD_ETF",
            }

    # 2. Strictly causal 12-1 Momentum on Rank 31-200 (evaluated strictly at cutoff cal[-1], matching backtest shift(21)/shift(252))
    r_cc, raw_c, tr_px, tval = panel["r_cc"], panel["raw_c"], panel["tr_px"], panel["tval"]
    vol60 = r_cc.rolling(60, min_periods=40).std().iloc[-1] * np.sqrt(252.0)
    med_tval = tval.rolling(60, min_periods=40).median().iloc[-1]
    last_c = raw_c.iloc[-1]
    base_ok = last_c.notna() & (last_c >= 50.0) & (vol60 <= 0.80) & (vol60 > 0.05)
    liq_rank = med_tval.where(base_ok).rank(ascending=False)
    elig = (liq_rank >= 31) & (liq_rank <= 200)
    if len(tr_px) >= 252:
        mom_12_1 = (tr_px.iloc[-21] / tr_px.iloc[-252] - 1.0).where(elig).dropna()
    else:
        mom_12_1 = (tr_px.iloc[-1] / tr_px.iloc[0] - 1.0).where(elig).dropna()
    mom_rank = mom_12_1.rank(ascending=False)

    # 3. Apply 366d LTCG Winner Lock + Immediate STCL Loser Harvest on existing equities
    avail_cash = float(track.get("cash_inr", 0.0))
    if (is_bootstrap or "GOLDBEES" not in positions) and "GOLDBEES" in targets:
        avail_cash = max(0.0, avail_cash - targets["GOLDBEES"]["qty"] * targets["GOLDBEES"]["price"] * (1.0 + ETF_ONE_WAY_COST))

    eq_held = [s for s, info in list(targets.items()) if info.get("pod") == "POD1_LTCG"]
    for sym in eq_held:
        pos_meta = positions.get(sym, {})
        px = float(prices.get(sym, pos_meta.get("last_price", pos_meta.get("avg_price", 0.0))))
        if px <= 0:
            continue
        avg_px = float(pos_meta.get("avg_price", px))
        entry_str = str(pos_meta.get("entry_date") or exec_dt.date())
        h_days = int((exec_dt.normalize() - pd.Timestamp(entry_str).normalize()).days)
        rk = mom_rank.get(sym, np.nan)
        out_of_band = pd.isna(rk) or (float(rk) > 2 * top_n)
        is_winner = px > avg_px
        if out_of_band and ((not is_winner) or (h_days >= 366)):
            # Account for SEBI 80% EPI same-day CNC sell credit so all open slots are sized evenly without stranding late buys
            net_sell = max(0.0, int(targets[sym]["qty"]) * px * (1.0 - STOCK_ONE_WAY_COST) - DP_CHARGE_INR)
            avail_cash += net_sell * SEBI_EPI_SELL_CREDIT_FRAC
            targets.pop(sym, None)

    # 4. Fill open equity slots up to top_n equally with highest-ranked new 12-1 momentum picks
    cur_eq_syms = {s for s, info in targets.items() if info.get("pod") == "POD1_LTCG"}
    open_slots = max(0, top_n - len(cur_eq_syms))
    if open_slots > 0 and avail_cash > 5_000.0:
        ranked_syms = mom_12_1.sort_values(ascending=False).index.tolist()
        new_picks = [s for s in ranked_syms if s not in cur_eq_syms and s != "GOLDBEES"][:open_slots]
        if new_picks:
            per_slot = (avail_cash * 0.99) / len(new_picks)
            for sym in new_picks:
                px = float(prices.get(sym, last_c.get(sym, 0.0)))
                if not np.isfinite(px) or px <= 0:
                    continue
                bq = int(math.floor(min(per_slot, max(0.0, avail_cash)) / (px * (1.0 + STOCK_ONE_WAY_COST))))
                if bq > 0:
                    avail_cash -= bq * px * (1.0 + STOCK_ONE_WAY_COST)
                    targets[sym] = {
                        "qty": bq,
                        "price": px,
                        "pod": "POD1_LTCG",
                        "is_equity_stt": True,
                        "tax_asset_class": "EQUITY_STT",
                    }
    return targets


def compute_passive_80_20_targets(
    track: dict[str, Any],
    nav_inr: float,
    prices: dict[str, float],
) -> dict[str, dict[str, Any]]:
    """Zero-code hurdle benchmark: 80% JUNIORBEES + 20% GOLDBEES Buy-and-Hold (0 trades after bootstrap)."""
    if track.get("positions"):
        return _preserve_positions_as_targets(track, prices)
    out: dict[str, dict[str, Any]] = {}
    if "JUNIORBEES" in prices and float(prices["JUNIORBEES"]) > 0:
        jp = float(prices["JUNIORBEES"])
        jq = int(math.floor((nav_inr * 0.80) / (jp * (1.0 + ETF_ONE_WAY_COST))))
        if jq > 0:
            out["JUNIORBEES"] = {
                "qty": jq,
                "price": jp,
                "pod": "PASSIVE_EQ",
                "is_equity_stt": True,
                "tax_asset_class": "EQUITY_STT",
            }
    if "GOLDBEES" in prices and float(prices["GOLDBEES"]) > 0:
        gp = float(prices["GOLDBEES"])
        gq = int(math.floor((nav_inr * 0.20) / (gp * (1.0 + ETF_ONE_WAY_COST))))
        if gq > 0:
            out["GOLDBEES"] = {
                "qty": gq,
                "price": gp,
                "pod": "PASSIVE_GOLD",
                "is_equity_stt": False,
                "tax_asset_class": "GOLD_ETF",
            }
    return out


def save_broker_state(state: dict[str, Any], state_path: Path = VP_STATE_PATH) -> None:
    state["last_updated_utc"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    _atomic_write_text(state_path, json.dumps(state, indent=2, sort_keys=True) + "\n")


def settle_pending_cash(track: dict[str, Any], as_of_date: str) -> float:
    """
    Settle any T+1 CNC sell proceeds whose settlement date <= as_of_date into settled `cash_inr`
    so Zerodha MTF can legally use them starting on T+1.
    """
    unsettled = float(track.get("unsettled_cash_inr", 0.0))
    settle_dt = track.get("unsettled_settlement_date")
    if unsettled <= 1e-6 or not settle_dt:
        return 0.0
    if pd.Timestamp(as_of_date).normalize() >= pd.Timestamp(settle_dt).normalize():
        track["cash_inr"] = round(float(track["cash_inr"]) + unsettled, 2)
        track["unsettled_cash_inr"] = 0.0
        track["unsettled_settlement_date"] = None
        return round(unsettled, 2)
    return 0.0


def apply_corporate_action_adjustments(
    track: dict[str, Any],
    exchange_prev_close: dict[str, float],
    as_of_date: str,
    events_path: Path = VP_EVENTS_PATH,
) -> list[dict[str, Any]]:
    """
    Detect official NSE split/bonus ex-date adjustments by comparing each held position's
    `last_price` against NSE Bhavcopy's exchange-adjusted `prev_close`.
    When `ratio = last_price / prev_close` is outside [0.69, 1.45] (e.g. 2:1, 3:2, 5:1, 10:1),
    proportionally adjust position qty, avg_price, last_price, and FIFO tax lots so splits
    NEVER trigger fake -50% NAV drops or duplicate buys.
    """
    adjustments: list[dict[str, Any]] = []
    pos = track.get("positions", {})
    tax_lots = track.get("tax_lots", {})

    for sym, p in list(pos.items()):
        ex_prev = float(exchange_prev_close.get(sym, 0.0))
        last_px = float(p.get("last_price", 0.0))
        if ex_prev <= 0.0 or last_px <= 0.0 or not math.isfinite(ex_prev) or not math.isfinite(last_px):
            continue
        if p.get("last_corp_action_date") == as_of_date:
            continue
        ratio = last_px / ex_prev
        if 0.69 <= ratio <= 1.45:
            continue

        old_qty = int(p["qty"])
        new_qty = max(1, int(round(old_qty * ratio)))
        eff_ratio = new_qty / max(old_qty, 1)
        old_avg = float(p["avg_price"])
        p["qty"] = new_qty
        p["avg_price"] = round(old_avg / eff_ratio, 4)
        p["last_price"] = round(ex_prev, 2)
        p["last_corp_action_date"] = as_of_date
        if sym == "GOLDBEES":
            if int(track.get("pod1_gold_qty") or 0) > 0:
                track["pod1_gold_qty"] = max(1, int(round(int(track["pod1_gold_qty"]) * eff_ratio)))
            if int(track.get("pod4_gold_qty") or 0) > 0:
                track["pod4_gold_qty"] = max(1, int(round(int(track["pod4_gold_qty"]) * eff_ratio)))

        if sym in tax_lots:
            for lot in tax_lots[sym]:
                lot["qty"] = round(float(lot["qty"]) * eff_ratio, 6)
                lot["buy_price"] = round(float(lot["buy_price"]) / eff_ratio, 4)

        adj = {
            "track": track["track_id"],
            "symbol": sym,
            "date": as_of_date,
            "old_qty": old_qty,
            "new_qty": new_qty,
            "ratio": round(eff_ratio, 4),
            "old_last_price": round(last_px, 2),
            "exchange_prev_close": round(ex_prev, 2),
        }
        adjustments.append(adj)
        log_operational_event("CORPORATE_ACTION_ADJUSTED", adj, severity="INFO", events_path=events_path)
    return adjustments


def _get_git_commit_sha() -> str:
    import subprocess
    try:
        out = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=str(REPO), stderr=subprocess.DEVNULL, text=True, timeout=3)
        return out.strip()
    except Exception:
        return "UNKNOWN"


def append_blotter(entry: dict[str, Any], blotter_path: Path) -> dict[str, Any]:
    blotter_path.parent.mkdir(parents=True, exist_ok=True)
    prev_hash = "GENESIS"
    if blotter_path.exists():
        lines = [ln for ln in blotter_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
        if lines:
            prev_hash = json.loads(lines[-1]).get("entry_hash", "GENESIS")
    rec = dict(entry)
    rec["prev_hash"] = prev_hash
    rec["mode"] = MODE
    rec.setdefault("git_commit_sha", _get_git_commit_sha())
    rec["entry_hash"] = hashlib.sha256(canonical_json(rec).encode("utf-8")).hexdigest()
    with blotter_path.open("a", encoding="utf-8") as fh:
        fh.write(canonical_json(rec) + "\n")
    return rec


def verify_blotter(blotter_path: Path) -> dict[str, Any]:
    """Cryptographically verify the SHA-256 hash chain of a virtual trade blotter JSONL file."""
    if not blotter_path.exists():
        return {"valid": True, "record_count": 0, "head_hash": "GENESIS"}
    prev_hash = "GENESIS"
    count = 0
    for idx, line in enumerate(blotter_path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        obj = json.loads(line)
        if obj.get("prev_hash") != prev_hash:
            raise ValueError(f"Blotter line {idx}: prev_hash chain break")
        claimed = obj.pop("entry_hash", None)
        expected = hashlib.sha256(canonical_json(obj).encode("utf-8")).hexdigest()
        if claimed != expected:
            raise ValueError(f"Blotter line {idx}: entry_hash SHA-256 mismatch")
        prev_hash = claimed
        count += 1
    return {"valid": True, "record_count": count, "head_hash": prev_hash}


def _reconstruct_tax_ledger(track: dict[str, Any]) -> IndiaFIFOTaxLedger:
    from collections import deque
    from src.india_tax_ledger import RealisedGainEvent, TaxLot

    ledger = IndiaFIFOTaxLedger(use_historical_rates=True)
    for sym, lots in track.get("tax_lots", {}).items():
        ledger.lots[sym] = deque(
            TaxLot(
                symbol=sym,
                buy_date=pd.Timestamp(l["buy_date"]),
                qty=float(l["qty"]),
                buy_price=float(l["buy_price"]),
                is_equity_stt=bool(l.get("is_equity_stt", True)),
                tax_asset_class=str(
                    l.get("tax_asset_class")
                    or infer_tax_asset_class(sym, is_equity_stt=bool(l.get("is_equity_stt", True)))
                ),
            )
            for l in lots
        )
    for ev in track.get("realised_events", []):
        ledger.realised_events.append(RealisedGainEvent(**ev))
    return ledger


def _save_tax_ledger_to_track(track: dict[str, Any], ledger: IndiaFIFOTaxLedger) -> None:
    track["tax_lots"] = {
        sym: [
            {
                "buy_date": str(l.buy_date.date()),
                "qty": round(l.qty, 6),
                "buy_price": round(l.buy_price, 4),
                "is_equity_stt": bool(l.is_equity_stt),
                "tax_asset_class": str(
                    getattr(l, "tax_asset_class", None) or infer_tax_asset_class(sym, is_equity_stt=bool(l.is_equity_stt))
                ),
            }
            for l in q
            if l.qty > 1e-9
        ]
        for sym, q in ledger.lots.items()
        if any(l.qty > 1e-9 for l in q)
    }
    track["realised_events"] = [e.__dict__ for e in ledger.realised_events]


# --- FULL POD 3 (IND_ON_RIP) 15:20 ENTRY -> OVERNIGHT STATE -> 09:20 EXIT LIFECYCLE ---

def enter_pod3_overnight(
    track: dict[str, Any],
    pod3_eval: dict[str, Any],
    prices: dict[str, float],
    trade_date: str,
    blotter_path: Path,
) -> list[dict[str, Any]]:
    """
    Execute 15:20 IST Pod 3 MTF entry from `evaluate_pod3_ind_on_rip` output.
    Persists exact `pod3_overnight` legs, deducts ₹20/leg entry brokerage + entry half-spread,
    records FIFO buy lots into the track's unified tax ledger, and logs SHA-256 BUY_MTF fills.
    """
    if track.get("pod3_overnight") is not None:
        return []  # already holding an overnight Pod 3 position; must exit at 09:20 first
    if not pod3_eval or float(pod3_eval.get("total_overlay_notional_inr", 0.0)) <= 0.0:
        return []

    snap = pod3_eval.get("broker_mtf_snapshot") or default_zerodha_mtf_snapshot()
    syms_cfg = snap.get("symbols", {})

    # Fail-closed atomic pre-validation: verify ALL triggered leg prices before mutating cash/blocked margin
    # Also enforce Zerodha's official MTF same-day sell/buy restriction (cannot re-buy a symbol on MTF on the same day it was sold from MTF).
    sold_mtf_dates = track.get("pod3_sold_mtf_dates") or {}
    validated_legs: list[tuple[str, float, float]] = []
    for sym, not_key in (("NIFTYBEES", "niftybees_notional_inr"), ("BANKBEES", "bankbees_notional_inr")):
        target_not = float(pod3_eval.get(not_key, 0.0))
        if target_not <= 0.0:
            continue
        if sold_mtf_dates.get(sym) == trade_date:
            continue
        px = float(prices.get(sym, 0.0))
        if px <= 0.0 or not math.isfinite(px):
            raise IndiaShadowDataError(f"Missing live/valid 15:20 price for Pod 3 {sym}")
        validated_legs.append((sym, target_not, px))

    ledger = _reconstruct_tax_ledger(track)
    legs: dict[str, dict[str, Any]] = {}
    fills: list[dict[str, Any]] = []

    for sym, target_not, px in validated_legs:
        qty = int(math.floor(target_not / px))
        if qty <= 0:
            continue
        actual_not = qty * px
        mgn_pct = float(syms_cfg.get(sym, {}).get("margin_pct", 25.0)) / 100.0
        mgn_used = round(actual_not * mgn_pct, 2)
        funded = round(max(0.0, actual_not - mgn_used), 2)
        entry_spread = actual_not * ETF_POD3_HALF_SPREAD
        stamp_duty = round(actual_not * MTF_STAMP_DUTY_RATE, 2)
        pledge_fee = MTF_PLEDGE_CHARGE_INR
        entry_cost = round(MTF_BROK_PER_SIDE_INR + pledge_fee + stamp_duty + entry_spread, 2)

        # Block MTF margin + deduct entry brokerage, CDSL pledge, stamp duty & half-spread from SETTLED free cash
        if track["cash_inr"] < (mgn_used + entry_cost):
            continue
        track["cash_inr"] = round(track["cash_inr"] - mgn_used - entry_cost, 2)
        track["blocked_mtf_margin_inr"] = round(float(track.get("blocked_mtf_margin_inr", 0.0)) + mgn_used, 2)
        track["total_charges_inr"] = round(track["total_charges_inr"] + entry_cost, 2)

        # Record FIFO buy lot in THE SAME unified account tax ledger (tagged symbol for lot clarity)
        ledger.record_buy(f"{sym}_P3", pd.Timestamp(trade_date), qty, px, is_equity_stt=True, tax_asset_class="EQUITY_STT")

        legs[sym] = {
            "qty": qty,
            "entry_price": round(px, 2),
            "notional_inr": round(actual_not, 2),
            "margin_used_inr": mgn_used,
            "funded_inr": funded,
        }
        fills.append(
            append_blotter(
                {
                    "timestamp_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "trade_date": trade_date,
                    "track": track["track_id"],
                    "side": "BUY_MTF",
                    "symbol": sym,
                    "pod": "POD3_MTF",
                    "qty": qty,
                    "fill_price_inr": round(px, 2),
                    "gross_inr": round(actual_not, 2),
                    "charges_inr": entry_cost,
                    "mtf_pledge_inr": pledge_fee,
                    "stamp_duty_inr": stamp_duty,
                    "dp_inr": 0.0,
                    "realised_pnl_inr": 0.0,
                    "mtf_margin_used_inr": mgn_used,
                    "mtf_funded_inr": funded,
                },
                blotter_path=blotter_path,
            )
        )

    if legs:
        track["pod3_overnight"] = {
            "entry_date": trade_date,
            "entry_ist": "15:20",
            "exit_ist": "09:20",
            "legs": legs,
            "broker_mtf_snapshot": snap,
        }
        _save_tax_ledger_to_track(track, ledger)
    return fills


def exit_pod3_overnight(
    track: dict[str, Any],
    prices: dict[str, float],
    exit_date: str,
    blotter_path: Path,
) -> list[dict[str, Any]]:
    """
    Execute next-session 09:20 IST Pod 3 MTF exit BEFORE any other rebalance.
    Charges exact 0.04%/night funded interest + ₹20/leg exit brokerage + exit half-spread,
    routes realised P&L into the track's unified FIFO tax ledger, and clears `pod3_overnight`.
    """
    p3 = track.get("pod3_overnight")
    if not p3 or not p3.get("legs"):
        return []

    # Fail-closed atomic pre-validation: verify ALL open leg exit prices before releasing any margin
    validated_exits: list[tuple[str, dict[str, Any], float]] = []
    for sym, leg in sorted(p3["legs"].items()):
        xp = float(prices.get(sym, 0.0))
        if xp <= 0.0 or not math.isfinite(xp):
            raise IndiaShadowDataError(f"Missing live/valid 09:20 exit price for Pod 3 {sym}")
        validated_exits.append((sym, leg, xp))

    ledger = _reconstruct_tax_ledger(track)
    fills: list[dict[str, Any]] = []
    nights = max(1, int((pd.Timestamp(exit_date) - pd.Timestamp(p3["entry_date"])).days))

    for sym, leg, xp in validated_exits:
        qty = int(leg["qty"])
        ep = float(leg["entry_price"])
        funded = float(leg["funded_inr"])
        gross_exit = qty * xp
        gross_pnl = qty * (xp - ep)
        mtf_interest = round(funded * MTF_DAILY_RATE * nights, 2)
        exit_spread = gross_exit * ETF_POD3_HALF_SPREAD
        stt_txn_gst = round(gross_exit * (MTF_ETF_SELL_STT_RATE + MTF_EXCHANGE_SEBI_GST_RATE), 2)
        unpledge_dp = MTF_UNPLEDGE_DP_INR
        exit_charges = round(MTF_BROK_PER_SIDE_INR + exit_spread + stt_txn_gst + unpledge_dp, 2)
        mgn_used = float(leg["margin_used_inr"])
        net_pnl = round(gross_pnl - exit_charges - mtf_interest, 2)

        # Release blocked MTF margin immediately to settled free cash (net of any realised loss),
        # while routing positive BTST/MTF profit into T+1 `unsettled_cash_inr` (matches real Zerodha!).
        immediate_cash = mgn_used + min(0.0, net_pnl)
        unsettled_profit = max(0.0, net_pnl)
        track["cash_inr"] = round(track["cash_inr"] + immediate_cash, 2)
        if unsettled_profit > 0.0:
            track["unsettled_cash_inr"] = round(float(track.get("unsettled_cash_inr", 0.0)) + unsettled_profit, 2)
            settle_dt = str(next_nse_trading_day(exit_date).date())
            prev_settle = track.get("unsettled_settlement_date")
            track["unsettled_settlement_date"] = max(str(prev_settle), settle_dt) if prev_settle else settle_dt
        track["blocked_mtf_margin_inr"] = round(max(0.0, float(track.get("blocked_mtf_margin_inr", 0.0)) - mgn_used), 2)
        track["total_charges_inr"] = round(track["total_charges_inr"] + exit_charges, 2)
        track["total_dp_inr"] = round(track["total_dp_inr"] + unpledge_dp, 2)
        track["total_mtf_interest_inr"] = round(track["total_mtf_interest_inr"] + mtf_interest, 2)

        evs = ledger.record_sell(f"{sym}_P3", pd.Timestamp(exit_date), qty, xp)
        realised_fifo = round(sum(e.realised_pnl_inr for e in evs), 2)

        fills.append(
            append_blotter(
                {
                    "timestamp_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "trade_date": exit_date,
                    "track": track["track_id"],
                    "side": "SELL_MTF",
                    "symbol": sym,
                    "pod": "POD3_MTF",
                    "qty": qty,
                    "fill_price_inr": round(xp, 2),
                    "gross_inr": round(gross_exit, 2),
                    "charges_inr": exit_charges,
                    "stt_txn_gst_inr": stt_txn_gst,
                    "mtf_interest_inr": mtf_interest,
                    "dp_inr": unpledge_dp,
                    "realised_pnl_inr": realised_fifo,
                    "net_cash_pnl_inr": net_pnl,
                },
                blotter_path=blotter_path,
            )
        )

        track.setdefault("pod3_sold_mtf_dates", {})[sym] = exit_date

    track["pod3_overnight"] = None
    _save_tax_ledger_to_track(track, ledger)
    return fills


def run_pod3_morning_exit_all(
    state_path: Path = VP_STATE_PATH,
    blotter_dir: Path = VP_DIR,
    secrets_path: Path = DEFAULT_EXTERNAL_SECRETS,
    override_prices: dict[str, float] | None = None,
    exit_date: str | None = None,
) -> dict[str, Any]:
    """Explicit 09:20 IST morning exit handler for all tracks holding overnight Pod 3 legs."""
    ex_dt = exit_date or dt.datetime.now(IST).strftime("%Y-%m-%d")
    events_path = blotter_dir / "operational_events.jsonl"
    with broker_state_lock(state_path.parent):
        state = load_broker_state(state_path)
        has_open = any(bool(tr.get("pod3_overnight")) for tr in state["tracks"].values())
        if not has_open:
            return {"exit_date": ex_dt, "fills_count": 0, "fills": []}
        prices = override_prices or fetch_kite_ltps(["NIFTYBEES", "BANKBEES"], secrets_path)
        if not prices:
            log_operational_event(
                "POD3_MORNING_EXIT_NO_PRICES",
                {"exit_date": ex_dt, "reason": "Empty Kite LTP response at 09:20 IST"},
                severity="ERROR",
                events_path=events_path,
            )
        all_fills: list[dict[str, Any]] = []
        for tid, tr in state["tracks"].items():
            settle_pending_cash(tr, ex_dt)
            if tr.get("pod3_overnight"):
                fills = exit_pod3_overnight(tr, prices, ex_dt, blotter_path_for_track(tid, blotter_dir))
                all_fills.extend(fills)
        if all_fills:
            save_broker_state(state, state_path)
            log_operational_event(
                "POD3_MORNING_EXIT_COMPLETED",
                {"exit_date": ex_dt, "fills_count": len(all_fills)},
                severity="INFO",
                events_path=events_path,
            )
        return {"exit_date": ex_dt, "fills_count": len(all_fills), "fills": all_fills}


def _execute_virtual_rebalance(
    track: dict[str, Any],
    targets: dict[str, dict[str, Any]],
    trade_date: str,
    blotter_path: Path,
    enforce_t1_settlement: bool = False,
    market_prices: dict[str, float] | None = None,
    events_path: Path = VP_EVENTS_PATH,
) -> list[dict[str, Any]]:
    ledger = _reconstruct_tax_ledger(track)
    fills: list[dict[str, Any]] = []
    pos = track["positions"]
    all_syms = sorted(set(pos.keys()) | set(targets.keys()))
    epi_usable_remaining = 0.0

    # 1. SELLS first
    for sym in all_syms:
        cur_q = int(pos.get(sym, {}).get("qty", 0))
        tgt_q = int(targets.get(sym, {}).get("qty", 0))
        if tgt_q < cur_q:
            # Delisting / suspension guard: never fabricate cash by selling a held stock with no valid exchange quote!
            if market_prices is not None and sym not in market_prices:
                pos[sym]["suspended"] = True
                log_operational_event(
                    "SUSPENDED_SYMBOL_HELD",
                    {
                        "track": track["track_id"],
                        "symbol": sym,
                        "trade_date": trade_date,
                        "qty": cur_q,
                        "last_price": pos[sym].get("last_price"),
                    },
                    severity="WARNING",
                    events_path=events_path,
                )
                continue

            sell_q = cur_q - tgt_q
            px = float(targets[sym]["price"]) if sym in targets else float(
                (market_prices or {}).get(sym, pos[sym].get("last_price", pos[sym]["avg_price"]))
            )
            is_arb_mf = sym == "ARB_FUND_V5"
            is_etf = sym in ("GOLDBEES", "JUNIORBEES", "NIFTYBEES", "BANKBEES", "MON100", "LIQUIDCASE", "LIQUIDBEES")
            rate = 0.0 if is_arb_mf else (ETF_ONE_WAY_COST if is_etf else STOCK_ONE_WAY_COST)
            gross = sell_q * px
            txn_cost = gross * rate
            dp = 0.0 if is_arb_mf else DP_CHARGE_INR
            net_proceeds = round(gross - txn_cost - dp, 2)

            if enforce_t1_settlement:
                track["unsettled_cash_inr"] = round(float(track.get("unsettled_cash_inr", 0.0)) + net_proceeds, 2)
                track["unsettled_settlement_date"] = str(next_nse_trading_day(trade_date).date())
                epi_usable_remaining = round(epi_usable_remaining + max(0.0, net_proceeds) * SEBI_EPI_SELL_CREDIT_FRAC, 2)
            else:
                track["cash_inr"] = round(track["cash_inr"] + net_proceeds, 2)
            track["total_charges_inr"] = round(track["total_charges_inr"] + txn_cost, 2)
            track["total_dp_inr"] = round(track["total_dp_inr"] + dp, 2)

            evs = ledger.record_sell(sym, pd.Timestamp(trade_date), sell_q, px)
            realised = round(sum(e.realised_pnl_inr for e in evs), 2)

            if tgt_q == 0:
                pos.pop(sym, None)
            else:
                pos[sym]["qty"] = tgt_q
                pos[sym]["last_price"] = round(px, 2)
                pos[sym].pop("suspended", None)

            fills.append(
                append_blotter(
                    {
                        "timestamp_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "trade_date": trade_date,
                        "track": track["track_id"],
                        "side": "SELL",
                        "symbol": sym,
                        "pod": targets.get(sym, {}).get("pod") or pos.get(sym, {}).get("pod", "CORE"),
                        "qty": sell_q,
                        "fill_price_inr": round(px, 2),
                        "gross_inr": round(gross, 2),
                        "charges_inr": round(txn_cost, 2),
                        "dp_inr": dp,
                        "realised_pnl_inr": realised,
                    },
                    blotter_path=blotter_path,
                )
            )

    # 2. BUYS within available cash (settled cash + up to 80% EPI credit from same-day CNC sells)
    for sym in all_syms:
        cur_q = int(pos.get(sym, {}).get("qty", 0))
        tgt_q = int(targets.get(sym, {}).get("qty", 0))
        if tgt_q > cur_q:
            buy_q = tgt_q - cur_q
            px = float(targets[sym]["price"])
            is_arb_mf = sym == "ARB_FUND_V5"
            is_etf = sym in ("GOLDBEES", "JUNIORBEES", "NIFTYBEES", "BANKBEES", "MON100", "LIQUIDCASE", "LIQUIDBEES")
            rate = 0.0 if is_arb_mf else (ETF_ONE_WAY_COST if is_etf else STOCK_ONE_WAY_COST)
            avail_buy_cash = max(0.0, float(track["cash_inr"]) + (epi_usable_remaining if enforce_t1_settlement else 0.0))
            max_aff = int(math.floor(avail_buy_cash / (px * (1.0 + rate))))
            buy_q = min(buy_q, max_aff)
            if buy_q <= 0:
                continue
            gross = buy_q * px
            txn_cost = gross * rate
            total_debit = round(gross + txn_cost, 2)
            if enforce_t1_settlement and epi_usable_remaining > 0.0:
                use_epi = round(min(total_debit, epi_usable_remaining, float(track.get("unsettled_cash_inr", 0.0))), 2)
                epi_usable_remaining = round(max(0.0, epi_usable_remaining - use_epi), 2)
                track["unsettled_cash_inr"] = round(max(0.0, float(track.get("unsettled_cash_inr", 0.0)) - use_epi), 2)
                rem_debit = round(total_debit - use_epi, 2)
                track["cash_inr"] = round(float(track["cash_inr"]) - rem_debit, 2)
            else:
                track["cash_inr"] = round(float(track["cash_inr"]) - total_debit, 2)
            track["total_charges_inr"] = round(track["total_charges_inr"] + txn_cost, 2)

            is_eq_stt = bool(targets[sym].get("is_equity_stt", sym not in ("GOLDBEES", "LIQUIDCASE", "LIQUIDBEES")))
            tax_ac = targets[sym].get("tax_asset_class") or infer_tax_asset_class(sym, is_equity_stt=is_eq_stt)
            ledger.record_buy(sym, pd.Timestamp(trade_date), buy_q, px, is_equity_stt=is_eq_stt, tax_asset_class=tax_ac)

            if sym in pos:
                old_q = int(pos[sym]["qty"])
                old_avg = float(pos[sym]["avg_price"])
                new_q = old_q + buy_q
                pos[sym]["qty"] = new_q
                pos[sym]["avg_price"] = round((old_q * old_avg + buy_q * px) / new_q, 2)
                pos[sym]["last_price"] = round(px, 2)
                pos[sym]["tax_asset_class"] = tax_ac
                if targets[sym].get("pod") == "POD1":
                    pos[sym]["pod"] = "POD1"
                pos[sym].pop("suspended", None)
            else:
                pos[sym] = {
                    "qty": buy_q,
                    "avg_price": round(px, 2),
                    "last_price": round(px, 2),
                    "pod": targets[sym]["pod"],
                    "entry_date": trade_date,
                    "is_equity_stt": is_eq_stt,
                    "tax_asset_class": tax_ac,
                }

            fills.append(
                append_blotter(
                    {
                        "timestamp_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "trade_date": trade_date,
                        "track": track["track_id"],
                        "side": "BUY",
                        "symbol": sym,
                        "pod": targets[sym]["pod"],
                        "qty": buy_q,
                        "fill_price_inr": round(px, 2),
                        "gross_inr": round(gross, 2),
                        "charges_inr": round(txn_cost, 2),
                        "dp_inr": 0.0,
                        "realised_pnl_inr": 0.0,
                    },
                    blotter_path=blotter_path,
                )
            )

    _save_tax_ledger_to_track(track, ledger)
    return fills


def compute_track_valuation(track: dict[str, Any], live_prices: dict[str, float], as_of_date: str) -> dict[str, Any]:
    holdings = []
    invested = 0.0
    unrealised = 0.0
    as_dt = pd.Timestamp(as_of_date)

    for sym, p in sorted(track["positions"].items()):
        qty = int(p["qty"])
        avg = float(p["avg_price"])
        ltp = float(live_prices.get(sym, p.get("last_price", avg)))
        val = qty * ltp
        pnl = qty * (ltp - avg)
        pnl_pct = ((ltp / avg) - 1.0) * 100.0 if avg > 0 else 0.0
        hdays = max(0, int((as_dt - pd.Timestamp(p["entry_date"])).days))
        invested += val
        unrealised += pnl
        holdings.append({
            "symbol": sym,
            "pod": p["pod"],
            "qty": qty,
            "avg_price": round(avg, 2),
            "ltp": round(ltp, 2),
            "value_inr": round(val, 2),
            "pnl_inr": round(pnl, 2),
            "pnl_pct": round(pnl_pct, 2),
            "holding_days": hdays,
            "suspended": bool(p.get("suspended", False)),
        })

    p3_notional = 0.0
    p3_pnl = 0.0
    if track.get("pod3_overnight"):
        for sym, leg in track["pod3_overnight"].get("legs", {}).items():
            q = int(leg["qty"])
            ep = float(leg["entry_price"])
            ltp = float(live_prices.get(sym, ep))
            p3_notional += q * ltp
            p3_pnl += q * (ltp - ep)

    free_cash = float(track["cash_inr"])
    unsettled_cash = float(track.get("unsettled_cash_inr", 0.0))
    blocked_mtf = float(track.get("blocked_mtf_margin_inr", 0.0))
    nav = free_cash + unsettled_cash + blocked_mtf + invested + p3_pnl
    start_cap = float(track["starting_capital_inr"])
    tot_ret_pct = ((nav / start_cap) - 1.0) * 100.0
    comb_lev = (invested + p3_notional) / max(nav, 1.0)

    ledger = _reconstruct_tax_ledger(track)
    tax_sched = ledger.compute_fy_tax_schedule()
    total_tax = round(sum(r["total_tax_inr"] for r in tax_sched), 2)

    return {
        "track_id": track["track_id"],
        "nav_inr": round(nav, 2),
        "starting_capital_inr": start_cap,
        "total_pnl_inr": round(nav - start_cap, 2),
        "total_return_pct": round(tot_ret_pct, 2),
        "free_cash_inr": round(free_cash, 2),
        "unsettled_cash_inr": round(unsettled_cash, 2),
        "blocked_mtf_margin_inr": round(blocked_mtf, 2),
        "core_invested_inr": round(invested, 2),
        "unrealised_pnl_inr": round(unrealised, 2),
        "pod3_overnight_notional_inr": round(p3_notional, 2),
        "pod3_unrealised_pnl_inr": round(p3_pnl, 2),
        "combined_leverage": round(comb_lev, 3),
        "total_charges_inr": round(float(track["total_charges_inr"]), 2),
        "total_dp_inr": round(float(track["total_dp_inr"]), 2),
        "total_mtf_interest_inr": round(float(track["total_mtf_interest_inr"]), 2),
        "total_tax_accrued_inr": total_tax,
        "total_tax_paid_inr": round(float(track.get("total_tax_paid_inr", 0.0)), 2),
        "tax_schedule": tax_sched,
        "holdings": holdings,
        "last_rebalance_date": track.get("last_rebalance_date"),
        "regime": (track.get("shadow_state") or {}).get("current_weekly_regime"),
        "pod4_gold_active": bool(track.get("pod4_gold_active", False)),
    }


def _sanitized_official_gold_series(panel: dict[str, Any]) -> pd.Series:
    """Official NSE CM Bhavcopy GOLDBEES cumulative series with 2019-12-23 100:1 split sanitized."""
    g = panel["etfs"]["GOLDBEES"].copy()
    r = g["r_cc"].fillna(0.0).copy()
    # Sanitize the known single-day 2019-12-23 100:1 split PREVCLOSE artifact (r_cc == -0.50 clip)
    split_dt = pd.Timestamp("2019-12-23")
    if split_dt in r.index and abs(float(r.loc[split_dt])) > 0.25:
        r.loc[split_dt] = 0.0
    return (1.0 + r).cumprod() * 100.0


def _extract_exchange_prev_close(panel: dict[str, Any]) -> dict[str, float]:
    """Derive official NSE Bhavcopy exchange-adjusted prev_close at cutoff_dt for corporate-action checks."""
    out: dict[str, float] = {}
    raw_c = panel["raw_c"].iloc[-1].dropna()
    r_cc = panel["r_cc"].iloc[-1].reindex(raw_c.index)
    for sym, c_val in raw_c.items():
        c = float(c_val)
        r = float(r_cc[sym]) if pd.notna(r_cc[sym]) else 0.0
        if c > 0.0 and (1.0 + r) > 0.05:
            out[str(sym)] = round(c / (1.0 + r), 4)
    for etf, df in panel.get("etfs", {}).items():
        if "prev_close" in df.columns and pd.notna(df["prev_close"].iloc[-1]):
            pc = float(df["prev_close"].iloc[-1])
            if pc > 0.0:
                out[str(etf)] = round(pc, 4)
    return out


def _preserve_positions_as_targets(
    track: dict[str, Any],
    prices: dict[str, float],
    include_pods: set[str] | None = None,
    exclude_pods: set[str] | None = None,
) -> dict[str, dict[str, Any]]:
    """Convert existing track positions into carry-through targets so non-scheduled pods are never re-traded."""
    out: dict[str, dict[str, Any]] = {}
    for sym, p in track.get("positions", {}).items():
        pod = str(p.get("pod", "POD1"))
        if include_pods is not None and pod not in include_pods:
            continue
        if exclude_pods is not None and pod in exclude_pods:
            continue
        px = float(prices.get(sym, p.get("last_price", p["avg_price"])))
        is_eq = bool(p.get("is_equity_stt", sym not in ("GOLDBEES", "LIQUIDCASE", "LIQUIDBEES")))
        out[sym] = {
            "qty": int(p["qty"]),
            "price": px,
            "pod": pod,
            "is_equity_stt": is_eq,
            "tax_asset_class": str(p.get("tax_asset_class") or infer_tax_asset_class(sym, is_equity_stt=is_eq)),
        }
    return out


def run_shadow_cycle(
    refresh_nse: bool = False,
    evaluate_pod3: bool = False,
    send_telegram: bool = False,
    state_path: Path = VP_STATE_PATH,
    blotter_dir: Path = VP_DIR,
    nav_path: Path = VP_NAV_PATH,
    secrets_path: Path = DEFAULT_EXTERNAL_SECRETS,
    override_intraday_rets: tuple[float, float] | None = None,
    execution_date: str | None = None,
    cycle_mode: str = "full",
    allow_stale_bhavcopy_fallback: bool = True,
    enable_unified_liquidcase_sweep: bool = False,
) -> dict[str, Any]:
    """
    Execute one strictly causal, locked, stateful virtual paper-trading cycle for BOTH tracks
    (V4_4POD and V3_FROZEN).

    Supported `cycle_mode` values (eliminating phantom 19:00 after-hours re-trading):
      - "morning_open"   (09:15 IST): Rebalances Pod 1 NEXT_OPEN (both tracks) & V3 Pod 2 NEXT_OPEN ONLY.
      - "intraday_close" (15:20 IST): Rebalances V4 Pod 2 (T-2 15:20), V4 Pod 4 (DIAG_5A), V4 Tier-2
                                      LIQUIDCASE, and evaluates/enters Pod 3 MTF (both tracks) on SETTLED cash.
      - "eod_sync"       (19:00 IST): Read-only Bhavcopy refresh, corporate-action split check, EOD
                                      mark-to-market & NAV snapshot — ZERO after-hours trades!
      - "full"           (default)  : Full rebalance across all pods + optional Pod 3 entry.
    """
    if cycle_mode not in ("full", "morning_open", "intraday_close", "eod_sync"):
        raise ValueError(f"Unsupported cycle_mode={cycle_mode!r}")

    events_path = blotter_dir / "operational_events.jsonl"
    if refresh_nse or cycle_mode == "eod_sync":
        if refresh_nse:
            update_official_nse_cache()

    panel = load_complete_bhavcopy_panel()
    nifty = load_nifty50_official(panel["cal"])
    cal = panel["cal"]
    cutoff_dt = pd.Timestamp(cal[-1]).normalize()
    if execution_date is not None:
        exec_dt = pd.Timestamp(execution_date).normalize()
    elif (evaluate_pod3 or cycle_mode in ("morning_open", "intraday_close")) and override_intraday_rets is None:
        exec_dt = pd.Timestamp(dt.datetime.now(IST).date())
    else:
        exec_dt = cutoff_dt
    trade_date = str(exec_dt.date())

    # Strict fail-closed Pod 4 Gold signal from official NSE Bhavcopy
    gold_series = _sanitized_official_gold_series(panel)
    gold_diag_up = evaluate_pod4_gold_signal_strict(gold_series, cutoff_dt)

    raw_c_last = panel["raw_c"].iloc[-1].dropna().to_dict()
    bhav_prices = {k: float(v) for k, v in raw_c_last.items() if float(v) > 0}
    for etf in ("GOLDBEES", "JUNIORBEES", "NIFTYBEES", "BANKBEES"):
        px = panel["etfs"][etf]["close"].iloc[-1]
        if pd.notna(px) and float(px) > 0:
            bhav_prices[etf] = float(px)
    lc_px = _latest_bhav_symbol_close("LIQUIDCASE")
    if lc_px is not None:
        bhav_prices["LIQUIDCASE"] = lc_px
    exchange_prev_close = _extract_exchange_prev_close(panel)

    with broker_state_lock(state_path.parent):
        state = load_broker_state(state_path)
        n50_last = float(nifty.reindex(cal).ffill().iloc[-1])
        if state.get("nifty50_start_close") is None:
            state["nifty50_start_close"] = round(n50_last, 2)
        state["last_bhavcopy_date"] = str(cutoff_dt.date())

        watch_syms = set(["NIFTY50", "BANKNIFTY", "GOLDBEES", "JUNIORBEES", "NIFTYBEES", "BANKBEES", "LIQUIDCASE"])
        for tr in state["tracks"].values():
            watch_syms.update(tr["positions"].keys())
        live_ltps = {} if cycle_mode == "eod_sync" else fetch_kite_ltps(sorted(watch_syms), secrets_path)
        if cycle_mode in ("morning_open", "intraday_close") and not live_ltps:
            log_operational_event(
                "KITE_EXPIRED_BHAVCOPY_FALLBACK",
                {"trade_date": trade_date, "cycle_mode": cycle_mode, "bhavcopy_cutoff": str(cutoff_dt.date()), "strict_fail_closed": not allow_stale_bhavcopy_fallback},
                severity="ERROR" if not allow_stale_bhavcopy_fallback else "WARNING",
                events_path=events_path,
            )
            if not allow_stale_bhavcopy_fallback:
                raise IndiaShadowDataError(
                    f"Fail-closed: Kite live quotes unavailable for {cycle_mode} on {trade_date} (stale Bhavcopy fallback disabled)"
                )
        prices = {**bhav_prices, **live_ltps}

        want_pod3 = (evaluate_pod3 or cycle_mode == "intraday_close") and cycle_mode not in ("morning_open", "eod_sync")
        id_rets = (
            override_intraday_rets
            if override_intraday_rets is not None
            else (fetch_live_intraday_0920_1520_returns(secrets_path) if want_pod3 else None)
        )
        if want_pod3 and id_rets is None:
            log_operational_event(
                "POD3_SKIPPED_NO_INTRADAY_RETURNS",
                {"trade_date": trade_date, "cycle_mode": cycle_mode},
                severity="WARNING",
                events_path=events_path,
            )
        mtf_snap = default_zerodha_mtf_snapshot()

        all_fills: list[dict[str, Any]] = []
        summaries: dict[str, Any] = {}

        for track_id, tr in state["tracks"].items():
            b_path = blotter_path_for_track(track_id, blotter_dir)
            prices["ARB_FUND_V5"] = arb_fund_nav_as_of(trade_date)
            bhav_prices["ARB_FUND_V5"] = prices["ARB_FUND_V5"]

            # 0a. Settle any T+1 CNC sell proceeds due on or before trade_date & debit prior-FY realized tax on Apr 1
            settle_pending_cash(tr, trade_date)
            settle_fy_tax_if_due(tr, trade_date, events_path=events_path)

            # 0b. Corporate-action split/bonus protection against official NSE Bhavcopy prev_close
            apply_corporate_action_adjustments(tr, exchange_prev_close, trade_date, events_path=events_path)

            # 0c. EOD Sync (19:00 IST): mark positions to official close & snapshot NAV — ZERO trades!
            if cycle_mode == "eod_sync":
                for sym, p in tr.get("positions", {}).items():
                    if sym in bhav_prices:
                        p["last_price"] = round(float(bhav_prices[sym]), 2)
                summaries[track_id] = compute_track_valuation(tr, prices, trade_date)
                continue

            # 0d. Safety: exit any strictly prior-day overnight Pod 3 position BEFORE rebalancing,
            # EXCEPT during 09:15 `morning_open` (so Pod 3 waits for its dedicated 09:20 IST exit slot!).
            if (
                cycle_mode != "morning_open"
                and tr.get("pod3_overnight")
                and exec_dt > pd.Timestamp(tr["pod3_overnight"]["entry_date"]).normalize()
            ):
                log_operational_event(
                    "POD3_LATE_FALLBACK_EXIT",
                    {"track": track_id, "trade_date": trade_date, "cycle_mode": cycle_mode, "entry_date": tr["pod3_overnight"]["entry_date"]},
                    severity="WARNING",
                    events_path=events_path,
                )
                all_fills.extend(exit_pod3_overnight(tr, prices, trade_date, b_path))

            # 0.0% fictional yield on idle free MTF cash (no automatic RF credit!)
            val_now = compute_track_valuation(tr, prices, trade_date)
            nav = val_now["nav_inr"]

            targets: dict[str, dict[str, Any]] = {}

            if track_id == "APEX_LTCG_15":
                if cycle_mode == "intraday_close":
                    targets = _preserve_positions_as_targets(tr, prices)
                else:
                    targets = compute_apex_ltcg_15_targets(panel, tr, nav, prices, exec_dt)
            elif track_id == "PASSIVE_80_20":
                targets = compute_passive_80_20_targets(tr, nav, prices)
            elif track_id == "V3_FROZEN":
                if cycle_mode == "intraday_close":
                    # V3 Core (Pod 1 & Pod 2) is NEXT_OPEN only — carry holdings unchanged at 15:20!
                    targets = _preserve_positions_as_targets(tr, prices)
                else:
                    had_prior_v3 = tr.get("shadow_state") is not None
                    rec, new_sh_state = compute_stateful_shadow_signal(
                        panel=panel,
                        nifty=nifty,
                        state=tr.get("shadow_state"),
                        capital_inr=nav,
                        target_trade_date=exec_dt,
                        intraday_index_rets=id_rets,
                        mtf_snapshot=mtf_snap,
                        as_of_utc=dt.datetime(exec_dt.year, exec_dt.month, exec_dt.day, 18, 0, tzinfo=dt.timezone.utc),
                        max_staleness_days=10,
                    )
                    tr["shadow_state"] = new_sh_state
                    v3_cad = rec.get("cadence") or {}
                    v3_p1_rebal = (
                        (not had_prior_v3)
                        or bool(v3_cad.get("monthly_pick_refresh"))
                        or bool(v3_cad.get("weekly_regime_refresh"))
                        or bool(v3_cad.get("weekly_shield_refresh"))
                    )
                    if v3_p1_rebal:
                        for sym, info in rec["pod1_ex_top30_orders"].items():
                            px = float(prices.get(sym, info["ref_price_inr"]))
                            is_eq = sym != "GOLDBEES"
                            targets[sym] = {
                                "qty": int(info["qty"]),
                                "price": px,
                                "pod": "POD1",
                                "is_equity_stt": is_eq,
                                "tax_asset_class": infer_tax_asset_class(sym, is_equity_stt=is_eq),
                            }
                    else:
                        targets.update(_preserve_positions_as_targets(tr, prices, include_pods={"POD1"}))

                    v3_p2_rebal = (not had_prior_v3) or bool(v3_cad.get("sip_entry")) or bool(v3_cad.get("sip_exit")) or (
                        bool(rec["pod2_sip_orders"]) != any(p.get("pod") == "POD2" for p in tr["positions"].values())
                    )
                    if v3_p2_rebal:
                        for sym, info in rec["pod2_sip_orders"].items():
                            px = float(prices.get(sym, info["ref_price_inr"]))
                            targets[sym] = {
                                "qty": int(info["qty"]),
                                "price": px,
                                "pod": "POD2",
                                "is_equity_stt": True,
                                "tax_asset_class": "EQUITY_STT",
                            }
                    else:
                        targets.update(_preserve_positions_as_targets(tr, prices, include_pods={"POD2"}))
            else:
                # V4_4POD: 56% Pod 1 (NEXT_OPEN) + 24% Pod 2 (T-2 15:20) + 20% Pod 4 (15:20) + Tier-2 LIQUIDCASE
                p1_targets: dict[str, dict[str, Any]] = {}
                if cycle_mode == "intraday_close":
                    # Preserve Pod 1 holdings untouched at 15:20 IST (Pod 1 trades at 09:15 NEXT_OPEN!)
                    p1_targets = _preserve_positions_as_targets(tr, prices, include_pods={"POD1"})
                    p1_g_q = int(tr.get("pod1_gold_qty") or 0)
                    if p1_g_q > 0 and "GOLDBEES" in prices:
                        p1_targets["GOLDBEES"] = {
                            "qty": p1_g_q,
                            "price": float(prices["GOLDBEES"]),
                            "pod": "POD1",
                            "is_equity_stt": False,
                            "tax_asset_class": "GOLD_ETF",
                        }
                    else:
                        p1_targets.pop("GOLDBEES", None)
                else:
                    # Direct 56% NAV sizing (0.70 * 0.80 * nav == 0.56 * nav) -> eliminates double-truncation cash drag!
                    had_prior_state = tr.get("shadow_state") is not None
                    rec_v4, new_sh_state = compute_stateful_shadow_signal(
                        panel=panel,
                        nifty=nifty,
                        state=tr.get("shadow_state"),
                        capital_inr=nav * 0.80,
                        target_trade_date=exec_dt,
                        intraday_index_rets=id_rets,
                        mtf_snapshot=mtf_snap,
                        as_of_utc=dt.datetime(exec_dt.year, exec_dt.month, exec_dt.day, 18, 0, tzinfo=dt.timezone.utc),
                        max_staleness_days=10,
                    )
                    tr["shadow_state"] = new_sh_state
                    cadence = rec_v4.get("cadence") or {}
                    p1_is_rebal = (
                        (not had_prior_state)
                        or bool(cadence.get("monthly_pick_refresh"))
                        or bool(cadence.get("weekly_regime_refresh"))
                        or bool(cadence.get("weekly_shield_refresh"))
                    )
                    if p1_is_rebal:
                        tr["pod1_gold_qty"] = 0
                        for sym, info in rec_v4["pod1_ex_top30_orders"].items():
                            px = float(prices.get(sym, info["ref_price_inr"]))
                            qty = int(info["qty"])
                            if qty > 0:
                                is_eq = sym != "GOLDBEES"
                                p1_targets[sym] = {
                                    "qty": qty,
                                    "price": px,
                                    "pod": "POD1",
                                    "is_equity_stt": is_eq,
                                    "tax_asset_class": infer_tax_asset_class(sym, is_equity_stt=is_eq),
                                }
                                if sym == "GOLDBEES":
                                    tr["pod1_gold_qty"] = qty
                    else:
                        # Non-rebalance day (Tue-Fri): carry existing Pod 1 integer shares unchanged (zero DP/STCG micro-churn!)
                        p1_targets = _preserve_positions_as_targets(tr, prices, include_pods={"POD1"})
                        p1_g_q = int(tr.get("pod1_gold_qty") or 0)
                        if p1_g_q > 0 and "GOLDBEES" in prices:
                            p1_targets["GOLDBEES"] = {
                                "qty": p1_g_q,
                                "price": float(prices["GOLDBEES"]),
                                "pod": "POD1",
                                "is_equity_stt": False,
                                "tax_asset_class": "GOLD_ETF",
                            }
                        else:
                            p1_targets.pop("GOLDBEES", None)

                # Compute Pod 1 invested value STRICTLY BEFORE merging Pod 4 Gold (fixes Gold double-count bug!)
                p1_tgt_val = sum(v["qty"] * v["price"] for v in p1_targets.values())
                targets.update(p1_targets)

                if cycle_mode == "morning_open":
                    # Preserve 15:20-scheduled sleeves (Pod 2, Pod 4, treasury) untouched at 09:15 IST
                    non_p1 = _preserve_positions_as_targets(tr, prices, exclude_pods={"POD1"})
                    for sym, info in non_p1.items():
                        if sym == "GOLDBEES":
                            continue  # handled explicitly via pod4_gold_qty below
                        if sym in targets:
                            targets[sym]["qty"] += int(info["qty"])
                        else:
                            targets[sym] = info
                    # Explicitly preserve Pod 4's GOLDBEES shares even when merged under POD1 bear-shield GOLDBEES!
                    p4_g_keep = int(tr.get("pod4_gold_qty", 0))
                    if p4_g_keep <= 0 and "GOLDBEES" in non_p1:
                        p4_g_keep = int(non_p1["GOLDBEES"]["qty"])
                    if p4_g_keep > 0 and "GOLDBEES" in prices:
                        if "GOLDBEES" in targets:
                            targets["GOLDBEES"]["qty"] += p4_g_keep
                        else:
                            targets["GOLDBEES"] = {
                                "qty": p4_g_keep,
                                "price": float(prices["GOLDBEES"]),
                                "pod": "POD4_GOLD",
                                "is_equity_stt": False,
                                "tax_asset_class": "GOLD_ETF",
                            }
                    # Redeem exact shortfall from idle treasury (ARB_FUND_V5 / LIQUIDCASE) so Pod 1 buys never starve
                    cur_pos = tr.get("positions") or {}
                    est_buy_cash = 0.0
                    est_sell_epi = 0.0
                    for sym_k in set(cur_pos.keys()) | set(targets.keys()):
                        if sym_k in ("ARB_FUND_V5", "LIQUIDCASE"):
                            continue
                        cq = int(cur_pos.get(sym_k, {}).get("qty", 0))
                        tq = int(targets.get(sym_k, {}).get("qty", 0))
                        spx = float(targets.get(sym_k, {}).get("price") or prices.get(sym_k) or cur_pos.get(sym_k, {}).get("last_price") or 0.0)
                        if tq > cq:
                            est_buy_cash += (tq - cq) * spx * (1.0 + STOCK_ONE_WAY_COST)
                        elif tq < cq:
                            est_sell_epi += (cq - tq) * spx * 0.795
                    avail_now = max(0.0, float(tr.get("cash_inr") or 0.0) + est_sell_epi)
                    shortfall = est_buy_cash - avail_now
                    if shortfall > 1.0:
                        for treas_sym in ("ARB_FUND_V5", "LIQUIDCASE"):
                            if shortfall <= 1.0:
                                break
                            if treas_sym in targets and int(targets[treas_sym].get("qty", 0)) > 0:
                                tpx = float(targets[treas_sym]["price"])
                                if tpx > 0:
                                    # Account for 80% EPI credit on same-day treasury redemption
                                    need_units = int(math.ceil(shortfall / (tpx * 0.80)))
                                    have_units = int(targets[treas_sym]["qty"])
                                    sell_units = min(have_units, need_units)
                                    rem_units = have_units - sell_units
                                    if rem_units > 0:
                                        targets[treas_sym]["qty"] = rem_units
                                    else:
                                        targets.pop(treas_sym, None)
                                    shortfall -= sell_units * tpx * 0.80
                else:
                    # Dedicated V4 Pod 2 target generator (T-2 15:20 -> T+5 15:20)
                    # Preserve existing integer shares while inside the same SIP window once >= 95% filled
                    jb_px = float(prices.get("JUNIORBEES") or 0.0)
                    p2_v4 = compute_v4_pod2_target(exec_dt, cal, nav, jb_px, weight=0.24) if jb_px > 0 else {}
                    if "JUNIORBEES" in p2_v4:
                        existing_jb = tr.get("positions", {}).get("JUNIORBEES")
                        tgt_jb_q = int(p2_v4["JUNIORBEES"]["qty"])
                        if (
                            existing_jb
                            and str(existing_jb.get("pod", "")) == "POD2"
                            and int(existing_jb.get("qty", 0)) >= int(tgt_jb_q * 0.95)
                        ):
                            p2_v4["JUNIORBEES"]["qty"] = int(existing_jb["qty"])
                    targets.update(p2_v4)

                    # Pod 4 monthly refresh (recompute integer shares ONLY on monthly boundary; carry unchanged mid-month!)
                    prev_p4_dt = pd.Timestamp(tr["pod4_rebalance_date"]) if tr.get("pod4_rebalance_date") else None
                    p4_is_rebal = prev_p4_dt is None or (exec_dt.year, exec_dt.month) != (prev_p4_dt.year, prev_p4_dt.month)
                    if p4_is_rebal:
                        tr["pod4_gold_active"] = bool(gold_diag_up)
                        tr["pod4_rebalance_date"] = trade_date
                        tr["pod4_gold_qty"] = 0
                        g_px_chk = float(prices.get("GOLDBEES") or 0.0)
                        if tr["pod4_gold_active"] and g_px_chk > 0:
                            tr["pod4_gold_qty"] = int(math.floor((nav * 0.20) / g_px_chk))

                    g_q = int(tr.get("pod4_gold_qty", 0)) if tr.get("pod4_gold_active") else 0
                    if g_q > 0 and "GOLDBEES" in prices:
                        g_px = float(prices["GOLDBEES"])
                        if "GOLDBEES" in targets:
                            targets["GOLDBEES"]["qty"] += g_q
                        else:
                            targets["GOLDBEES"] = {
                                "qty": g_q,
                                "price": g_px,
                                "pod": "POD4_GOLD",
                                "is_equity_stt": False,
                                "tax_asset_class": "GOLD_ETF",
                            }

                    # Unified V4_4POD idle-cash sweep disabled by default (0% sweep beats LIQUIDCASE Post-Tax in Unified);
                    # V5A_CORE (0x Leverage, NO Pod 3) sweeps 100% of idle cash (>= ₹5,000) into ARB_FUND_V5 (6.85% equity tax).
                    if track_id == "V5A_CORE":
                        core_inv = p1_tgt_val + sum(float(v["qty"]) * float(v["price"]) for v in p2_v4.values()) + (
                            g_q * float(prices["GOLDBEES"]) if g_q > 0 and "GOLDBEES" in prices else 0.0
                        )
                        arb_budget = max(0.0, nav - core_inv)
                        arb_px = float(prices["ARB_FUND_V5"])
                        cur_arb_q = int(tr["positions"].get("ARB_FUND_V5", {}).get("qty", 0))
                        cur_arb_val = cur_arb_q * arb_px
                        if arb_px > 0:
                            if arb_budget < 5_000.0:
                                aq = 0
                            elif abs(arb_budget - cur_arb_val) < 5_000.0 and cur_arb_q > 0:
                                # Hysteresis band: prevent daily ±1 unit micro-churn on NAV drift
                                aq = cur_arb_q
                            else:
                                aq = int(math.floor(arb_budget / arb_px))
                            if aq > 0:
                                targets["ARB_FUND_V5"] = {
                                    "qty": aq,
                                    "price": arb_px,
                                    "pod": "TREASURY_ARB_MF",
                                    "is_equity_stt": True,
                                    "tax_asset_class": "EQUITY_STT",
                                }
                    elif enable_unified_liquidcase_sweep and "LIQUIDCASE" in prices:
                        p2_tgt_val = sum(float(v["qty"]) * float(v["price"]) for v in p2_v4.values())
                        lc_tgt = compute_tier2_liquidcase_target(
                            nav_inr=nav,
                            pod1_invested_target_inr=p1_tgt_val,
                            pod2_invested_target_inr=p2_tgt_val,
                            pod4_gold_active=bool(tr["pod4_gold_active"]),
                            liquidcase_price=float(prices["LIQUIDCASE"]),
                            mtf_reserve_weight=0.40,
                        )
                        targets.update(lc_tgt)

            # Fetch live Kite LTPs for newly picked target symbols so new buys don't fill at stale T-1 Bhavcopy close
            if cycle_mode != "eod_sync" and live_ltps:
                missing_tgt_syms = sorted(
                    s for s in targets.keys() if s != "ARB_FUND_V5" and s not in live_ltps
                )
                if missing_tgt_syms:
                    extra_ltps = fetch_kite_ltps(missing_tgt_syms, secrets_path)
                    if extra_ltps:
                        live_ltps.update(extra_ltps)
                        prices.update(extra_ltps)
                        for sym_k, ltp_v in extra_ltps.items():
                            if sym_k in targets and float(ltp_v) > 0:
                                targets[sym_k]["price"] = float(ltp_v)

            all_fills.extend(
                _execute_virtual_rebalance(
                    tr,
                    targets,
                    trade_date,
                    b_path,
                    enforce_t1_settlement=True,
                    market_prices=prices,
                    events_path=events_path,
                )
            )

            # Execute 15:20 IST Pod 3 MTF entry ONLY for leveraged tracks (V4_4POD, V3_FROZEN)
            if want_pod3 and id_rets is not None and track_id in ("V4_4POD", "V3_FROZEN"):
                post_val = compute_track_valuation(tr, prices, trade_date)
                p3_eval = evaluate_pod3_ind_on_rip(
                    id_rets[0],
                    id_rets[1],
                    free_cash_inr=post_val["free_cash_inr"],
                    core_invested_inr=post_val["core_invested_inr"],
                    capital_inr=post_val["nav_inr"],
                    overlay_x=1.50,
                    mtf_snapshot=mtf_snap,
                )
                if p3_eval.get("rejected_reason"):
                    log_operational_event(
                        "POD3_TRIGGER_REJECTED",
                        {
                            "track": track_id,
                            "trade_date": trade_date,
                            "reason": p3_eval["rejected_reason"],
                            "settled_cash_inr": post_val["free_cash_inr"],
                            "unsettled_cash_inr": post_val["unsettled_cash_inr"],
                        },
                        severity="INFO",
                        events_path=events_path,
                    )
                all_fills.extend(enter_pod3_overnight(tr, p3_eval, prices, trade_date, b_path))

            tr["last_rebalance_date"] = trade_date
            summaries[track_id] = compute_track_valuation(tr, prices, trade_date)

        save_broker_state(state, state_path)

        # Compute first-class DYNAMIC_2D (V5A Core + Buybacks 2D) NAV for daily forward-test tracking
        d2_nav_inr = summaries["V5A_CORE"]["nav_inr"]
        d2_ret_pct = summaries["V5A_CORE"]["total_return_pct"]
        try:
            from src.dual_demat_2d import build_dual_demat_state

            d2_snap = build_dual_demat_state(
                {"tracks": summaries, "last_bhavcopy_date": trade_date},
                state_path=state_path.parent / "dual_demat_2d_state.json",
                as_of_date=exec_dt.date(),
            )
            comb = d2_snap.get("combined") or {}
            if comb.get("total_nav_inr") is not None:
                d2_nav_inr = round(float(comb["total_nav_inr"]), 2)
                d2_ret_pct = round(float(comb.get("total_return_pct", d2_ret_pct)), 2)
        except Exception as exc:
            log_operational_event(
                "DYNAMIC_2D_NAV_FALLBACK",
                {"trade_date": trade_date, "error": str(exc)},
                severity="WARNING",
                events_path=events_path,
            )

        nav_entry = {
            "date": trade_date,
            "timestamp_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "cycle_mode": cycle_mode,
            "nifty50_close": round(n50_last, 2),
            "nifty50_ret_pct": round(((n50_last / float(state["nifty50_start_close"])) - 1.0) * 100.0, 2),
            "dynamic_2d_nav_inr": d2_nav_inr,
            "dynamic_2d_ret_pct": d2_ret_pct,
            "v4_nav_inr": summaries["V4_4POD"]["nav_inr"],
            "v4_ret_pct": summaries["V4_4POD"]["total_return_pct"],
            "v3_nav_inr": summaries["V3_FROZEN"]["nav_inr"],
            "v3_ret_pct": summaries["V3_FROZEN"]["total_return_pct"],
            "ltcg15_nav_inr": summaries["APEX_LTCG_15"]["nav_inr"],
            "ltcg15_ret_pct": summaries["APEX_LTCG_15"]["total_return_pct"],
            "v5a_nav_inr": summaries["V5A_CORE"]["nav_inr"],
            "v5a_ret_pct": summaries["V5A_CORE"]["total_return_pct"],
            "passive_nav_inr": summaries["PASSIVE_80_20"]["nav_inr"],
            "passive_ret_pct": summaries["PASSIVE_80_20"]["total_return_pct"],
        }
        skip_stale_eod_overwrite = (
            cycle_mode == "eod_sync"
            and execution_date is None
            and cutoff_dt.date() < dt.datetime.now(IST).date()
        )
        if skip_stale_eod_overwrite:
            log_operational_event(
                "EOD_SYNC_BHAVCOPY_DELAYED",
                {"cutoff_date": str(cutoff_dt.date()), "today_ist": dt.datetime.now(IST).date().isoformat()},
                severity="WARNING",
                events_path=events_path,
            )
        else:
            nav_path.parent.mkdir(parents=True, exist_ok=True)
            existing_navs = []
            if nav_path.exists():
                existing_navs = [json.loads(ln) for ln in nav_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
            existing_navs = [x for x in existing_navs if x.get("date") != trade_date]
            existing_navs.append(nav_entry)
            _atomic_write_text(nav_path, "\n".join(canonical_json(x) for x in existing_navs) + "\n")

    log_operational_event(
        "SHADOW_CYCLE_COMPLETED",
        {"trade_date": trade_date, "cycle_mode": cycle_mode, "fills_count": len(all_fills)},
        severity="INFO",
        events_path=events_path,
    )

    tg_res = None
    if send_telegram:
        from src.notification_prefs import load_notification_prefs

        prefs = load_notification_prefs()
        strats = prefs.get("strategies") or {}
        events = prefs.get("events") or {}
        enabled_tracks: list[str] = []
        if strats.get("DUAL_2D"):
            enabled_tracks.append("DYNAMIC_2D")
        if strats.get("V5A_CORE"):
            enabled_tracks.append("V5A_CORE")
        for tk in ("APEX_LTCG_15", "PASSIVE_80_20"):
            if strats.get(tk):
                enabled_tracks.append(tk)

        if enabled_tracks:
            fill_tracks = set(enabled_tracks) | ({"V5A_CORE"} if "DYNAMIC_2D" in enabled_tracks else set())
            relevant_fills = [f for f in all_fills if f.get("track") in fill_tracks]
            if cycle_mode in ("morning_open", "intraday_close") and (not events.get("order_fills", True) or not relevant_fills):
                enabled_tracks = []

        if enabled_tracks:
            track_labels = {
                "DYNAMIC_2D": "V5A + Buybacks (2D)",
                "V5A_CORE": "V5A Core (1D)",
                "APEX_LTCG_15": "LTCG-15",
                "PASSIVE_80_20": "80/20 Passive",
            }
            lines = [f"*APEX-INDIA* (`{trade_date}` · `{cycle_mode}`)"]
            for tk in enabled_tracks:
                if tk == "DYNAMIC_2D":
                    lines.append(f"• *{track_labels[tk]}:* `₹{d2_nav_inr:,.0f}` (`{d2_ret_pct:+.2f}%`)")
                elif tk in summaries:
                    s = summaries[tk]
                    lines.append(f"• *{track_labels.get(tk, tk)}:* `₹{s['nav_inr']:,.0f}` (`{s['total_return_pct']:+.2f}%`)")
            if events.get("order_fills", True) and relevant_fills:
                lines.append("\n*Filled Orders:*")
                for fl in relevant_fills[:12]:
                    lines.append(
                        f"  • `{fl.get('side')}` `{fl.get('qty')}` `{fl.get('symbol')}` @ `₹{float(fl.get('fill_price_inr') or 0):,.2f}`"
                    )
            lines.append(f"\n*Nifty 50:* `{n50_last:,.1f}` (`{nav_entry['nifty50_ret_pct']:+.2f}%`)")
            tg_res = send_telegram_alert("\n".join(lines), secrets_path)

    return {
        "trade_date": trade_date,
        "cycle_mode": cycle_mode,
        "fills_count": len(all_fills),
        "fills": all_fills,
        "summaries": summaries,
        "nav_entry": nav_entry,
        "telegram": tg_res,
    }


def main() -> None:
    """CLI runner so the 24/7 daemon can execute heavy Bhavcopy cycles in isolated short-lived subprocesses."""
    import argparse

    ap = argparse.ArgumentParser(description="APEX-India Virtual Broker Cycle Runner (Paper Only)")
    ap.add_argument(
        "--cycle-mode",
        choices=("full", "morning_open", "intraday_close", "eod_sync", "pod3_exit"),
        required=True,
    )
    ap.add_argument("--refresh-nse", action="store_true")
    ap.add_argument("--evaluate-pod3", action="store_true")
    ap.add_argument("--send-telegram", action="store_true")
    ap.add_argument("--execution-date", default=None)
    args = ap.parse_args()

    if args.cycle_mode == "pod3_exit":
        res = run_pod3_morning_exit_all(exit_date=args.execution_date)
    else:
        res = run_shadow_cycle(
            refresh_nse=args.refresh_nse,
            evaluate_pod3=args.evaluate_pod3,
            send_telegram=args.send_telegram,
            execution_date=args.execution_date,
            cycle_mode=args.cycle_mode,
        )
    print(json.dumps({"ok": True, "cycle_mode": args.cycle_mode, "fills_count": res.get("fills_count", 0)}))


if __name__ == "__main__":
    main()
