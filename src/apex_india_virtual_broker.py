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

import datetime as dt
import hashlib
import json
import math
import os
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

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

REPO = Path(__file__).resolve().parent.parent
VP_DIR = REPO / "results" / "virtual_platform"
VP_STATE_PATH = VP_DIR / "virtual_broker_state.json"
VP_BLOTTER_V4_PATH = VP_DIR / "virtual_blotter_v4.jsonl"
VP_BLOTTER_V3_PATH = VP_DIR / "virtual_blotter_v3.jsonl"
VP_NAV_PATH = VP_DIR / "virtual_nav_history.jsonl"

DEFAULT_EXTERNAL_SECRETS = Path(
    os.environ.get(
        "APEX_SECRETS_PATH",
        str(Path.home() / ".gemini" / "antigravity" / "scratch" / ".apex_india_secrets.json"),
    )
)

MODE = "PAPER_SHADOW_ONLY_ZERO_LIVE_ORDERS"
STOCK_ONE_WAY_COST = 0.00175
ETF_ONE_WAY_COST = 0.0005
DP_CHARGE_INR = 15.93
MTF_BROK_PER_SIDE_INR = 20.0
MTF_DAILY_RATE = 0.0004
ETF_POD3_HALF_SPREAD = 0.00025  # 2.5 bps per side = 5 bps RT
FREE_MTF_CASH_DAILY_YIELD = 0.0  # Strict 0% yield on immediately usable MTF cash
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


def blotter_path_for_track(track_id: str, base_dir: Path = VP_DIR) -> Path:
    return base_dir / ("virtual_blotter_v4.jsonl" if track_id == "V4_4POD" else "virtual_blotter_v3.jsonl")


# --- EXTERNAL SECRETS & READ-ONLY KITE CONNECT v3 CLIENT ---

def load_external_secrets(path: Path = DEFAULT_EXTERNAL_SECRETS) -> dict[str, str]:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_external_secrets(obj: dict[str, str], path: Path = DEFAULT_EXTERNAL_SECRETS) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2), encoding="utf-8")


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
    except Exception:
        return {}


def fetch_live_intraday_0920_1520_returns(secrets_path: Path = DEFAULT_EXTERNAL_SECRETS) -> tuple[float, float] | None:
    sec = load_external_secrets(secrets_path)
    api_key = sec.get("ZERODHA_API_KEY", "")
    access_token = sec.get("ZERODHA_ACCESS_TOKEN", "")
    if not api_key or not access_token:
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
                if hhmm <= "15:20":
                    c1520 = float(c[4])
            if o920 and c1520 and o920 > 0:
                rets.append(c1520 / o920 - 1.0)
            else:
                return None
        except Exception:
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
) -> dict[str, dict[str, Any]]:
    """
    Two-Tier Zerodha Treasury Tranching (V4_4POD):
      - Tier 1 (Pod 2 24% idle cash): strictly preserved as 0.0% settled Zerodha free MTF cash.
      - Tier 2 (Structural multi-week idle cash from Pod 1 Bear Shield + Pod 4 off-trend Gold):
        invested in actual integer shares of unpledged NSE:LIQUIDCASE (growth-NAV TREPS ETF,
        non-equity slab tax, 5 bps ETF cost, ₹15.93 DP on sell).
    """
    if not np.isfinite(liquidcase_price) or liquidcase_price <= 0.0:
        raise IndiaShadowDataError(f"Invalid LIQUIDCASE price: {liquidcase_price}")
    pod1_idle = max(0.0, nav_inr * pod1_weight - pod1_invested_target_inr)
    # Only deploy Pod 1 idle cash if Bear Shield actually freed >= 10% of Pod 1 (avoid tiny truncation noise)
    if pod1_idle < nav_inr * 0.05:
        pod1_idle = 0.0
    pod4_idle = (nav_inr * pod4_weight) if not pod4_gold_active else 0.0
    budget = pod1_idle + pod4_idle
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
        "last_rebalance_date": None,
    }


def load_broker_state(state_path: Path = VP_STATE_PATH) -> dict[str, Any]:
    if not state_path.exists():
        return {
            "schema_version": "apex_india_virtual_broker_v4_1",
            "mode": MODE,
            "parameter_hash": PARAMETER_HASH,
            "created_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "last_updated_utc": None,
            "last_bhavcopy_date": None,
            "nifty50_start_close": None,
            "tracks": {
                "V4_4POD": _new_track("V4_4POD", DEFAULT_CAPITAL_INR),
                "V3_FROZEN": _new_track("V3_FROZEN", DEFAULT_CAPITAL_INR),
            },
        }
    return json.loads(state_path.read_text(encoding="utf-8"))


def save_broker_state(state: dict[str, Any], state_path: Path = VP_STATE_PATH) -> None:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state["last_updated_utc"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    state_path.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")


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
    rec["entry_hash"] = hashlib.sha256(canonical_json(rec).encode("utf-8")).hexdigest()
    with blotter_path.open("a", encoding="utf-8") as fh:
        fh.write(canonical_json(rec) + "\n")
    return rec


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
    validated_legs: list[tuple[str, float, float]] = []
    for sym, not_key in (("NIFTYBEES", "niftybees_notional_inr"), ("BANKBEES", "bankbees_notional_inr")):
        target_not = float(pod3_eval.get(not_key, 0.0))
        if target_not <= 0.0:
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
        entry_cost = round(MTF_BROK_PER_SIDE_INR + entry_spread, 2)

        # Block MTF margin + deduct entry brokerage & half-spread from free cash (prevents double-use!)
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
        exit_charges = round(MTF_BROK_PER_SIDE_INR + exit_spread, 2)
        mgn_used = float(leg["margin_used_inr"])
        net_pnl = round(gross_pnl - exit_charges - mtf_interest, 2)

        # Release blocked MTF margin back to free cash + apply net realised P&L
        track["cash_inr"] = round(track["cash_inr"] + mgn_used + net_pnl, 2)
        track["blocked_mtf_margin_inr"] = round(max(0.0, float(track.get("blocked_mtf_margin_inr", 0.0)) - mgn_used), 2)
        track["total_charges_inr"] = round(track["total_charges_inr"] + exit_charges, 2)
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
                    "mtf_interest_inr": mtf_interest,
                    "dp_inr": 0.0,
                    "realised_pnl_inr": realised_fifo,
                    "net_cash_pnl_inr": net_pnl,
                },
                blotter_path=blotter_path,
            )
        )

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
    state = load_broker_state(state_path)
    ex_dt = exit_date or dt.datetime.now(IST).strftime("%Y-%m-%d")
    prices = override_prices or fetch_kite_ltps(["NIFTYBEES", "BANKBEES"], secrets_path)
    all_fills: list[dict[str, Any]] = []
    for tid, tr in state["tracks"].items():
        if tr.get("pod3_overnight"):
            fills = exit_pod3_overnight(tr, prices, ex_dt, blotter_path_for_track(tid, blotter_dir))
            all_fills.extend(fills)
    if all_fills:
        save_broker_state(state, state_path)
    return {"exit_date": ex_dt, "fills_count": len(all_fills), "fills": all_fills}


def _execute_virtual_rebalance(
    track: dict[str, Any],
    targets: dict[str, dict[str, Any]],
    trade_date: str,
    blotter_path: Path,
) -> list[dict[str, Any]]:
    ledger = _reconstruct_tax_ledger(track)
    fills: list[dict[str, Any]] = []
    pos = track["positions"]
    all_syms = sorted(set(pos.keys()) | set(targets.keys()))

    # 1. SELLS first
    for sym in all_syms:
        cur_q = int(pos.get(sym, {}).get("qty", 0))
        tgt_q = int(targets.get(sym, {}).get("qty", 0))
        if tgt_q < cur_q:
            sell_q = cur_q - tgt_q
            px = float(targets[sym]["price"]) if sym in targets else float(pos[sym].get("last_price", pos[sym]["avg_price"]))
            is_etf = sym in ("GOLDBEES", "JUNIORBEES", "NIFTYBEES", "BANKBEES", "MON100", "LIQUIDCASE", "LIQUIDBEES")
            rate = ETF_ONE_WAY_COST if is_etf else STOCK_ONE_WAY_COST
            gross = sell_q * px
            txn_cost = gross * rate
            dp = DP_CHARGE_INR

            track["cash_inr"] = round(track["cash_inr"] + (gross - txn_cost - dp), 2)
            track["total_charges_inr"] = round(track["total_charges_inr"] + txn_cost, 2)
            track["total_dp_inr"] = round(track["total_dp_inr"] + dp, 2)

            evs = ledger.record_sell(sym, pd.Timestamp(trade_date), sell_q, px)
            realised = round(sum(e.realised_pnl_inr for e in evs), 2)

            if tgt_q == 0:
                pos.pop(sym, None)
            else:
                pos[sym]["qty"] = tgt_q
                pos[sym]["last_price"] = round(px, 2)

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

    # 2. BUYS within available cash
    for sym in all_syms:
        cur_q = int(pos.get(sym, {}).get("qty", 0))
        tgt_q = int(targets.get(sym, {}).get("qty", 0))
        if tgt_q > cur_q:
            buy_q = tgt_q - cur_q
            px = float(targets[sym]["price"])
            is_etf = sym in ("GOLDBEES", "JUNIORBEES", "NIFTYBEES", "BANKBEES", "MON100", "LIQUIDCASE", "LIQUIDBEES")
            rate = ETF_ONE_WAY_COST if is_etf else STOCK_ONE_WAY_COST
            max_aff = int(math.floor(max(0.0, track["cash_inr"]) / (px * (1.0 + rate))))
            buy_q = min(buy_q, max_aff)
            if buy_q <= 0:
                continue
            gross = buy_q * px
            txn_cost = gross * rate
            track["cash_inr"] = round(track["cash_inr"] - (gross + txn_cost), 2)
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
    blocked_mtf = float(track.get("blocked_mtf_margin_inr", 0.0))
    nav = free_cash + blocked_mtf + invested + p3_pnl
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
) -> dict[str, Any]:
    """
    Execute one complete, strictly causal, stateful virtual paper-trading cycle for BOTH tracks
    (V4_4POD and V3_FROZEN) with:
      - Separate SHA-256 blotters & separate unified FIFO tax ledgers
      - Explicit exit of any prior-session overnight Pod 3 legs BEFORE rebalancing (strictly > entry_date,
        so a same-day 19:00 IST Bhavcopy refresh NEVER prematurely closes a 15:20 IST Pod 3 entry!)
      - Dedicated V4 Pod 2 (`T-2 15:20`) target generator
      - Fail-closed Pod 4 Gold freshness guard
      - 0.0% fictional yield on idle MTF cash
      - Full Pod 3 `15:20` MTF entry execution when `evaluate_pod3=True` (or `override_intraday_rets` provided).
    """
    if refresh_nse:
        update_official_nse_cache()

    panel = load_complete_bhavcopy_panel()
    nifty = load_nifty50_official(panel["cal"])
    cal = panel["cal"]
    cutoff_dt = pd.Timestamp(cal[-1]).normalize()
    if execution_date is not None:
        exec_dt = pd.Timestamp(execution_date).normalize()
    elif evaluate_pod3 and override_intraday_rets is None:
        # Live 15:20 IST session executes on today's IST date even before today's 19:00 Bhavcopy arrives
        exec_dt = pd.Timestamp(dt.datetime.now(IST).date())
    else:
        exec_dt = cutoff_dt
    trade_date = str(exec_dt.date())

    state = load_broker_state(state_path)
    n50_last = float(nifty.reindex(cal).ffill().iloc[-1])
    if state.get("nifty50_start_close") is None:
        state["nifty50_start_close"] = round(n50_last, 2)
    state["last_bhavcopy_date"] = str(cutoff_dt.date())

    # Strict fail-closed Pod 4 Gold signal from official NSE Bhavcopy (auto-advances with cutoff_dt!)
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

    watch_syms = set(["NIFTY50", "BANKNIFTY", "GOLDBEES", "JUNIORBEES", "NIFTYBEES", "BANKBEES", "LIQUIDCASE"])
    for tr in state["tracks"].values():
        watch_syms.update(tr["positions"].keys())
    live_ltps = fetch_kite_ltps(sorted(watch_syms), secrets_path)
    prices = {**bhav_prices, **live_ltps}

    id_rets = (
        override_intraday_rets
        if override_intraday_rets is not None
        else (fetch_live_intraday_0920_1520_returns(secrets_path) if evaluate_pod3 else None)
    )
    mtf_snap = default_zerodha_mtf_snapshot()

    all_fills: list[dict[str, Any]] = []
    summaries: dict[str, Any] = {}

    for track_id, tr in state["tracks"].items():
        b_path = blotter_path_for_track(track_id, blotter_dir)

        # 0. Safety: exit any strictly prior-day overnight Pod 3 position BEFORE rebalancing.
        # Strict `>` guarantees a same-day 19:00 IST cycle (even with refreshed or delayed Bhavcopy)
        # NEVER prematurely exits today's 15:20 IST Pod 3 position or unblocks its MTF margin!
        if tr.get("pod3_overnight") and exec_dt > pd.Timestamp(tr["pod3_overnight"]["entry_date"]).normalize():
            all_fills.extend(exit_pod3_overnight(tr, prices, trade_date, b_path))

        # 0.0% fictional yield on idle free MTF cash (no automatic RF credit!)
        val_now = compute_track_valuation(tr, prices, trade_date)
        nav = val_now["nav_inr"]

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

        targets: dict[str, dict[str, Any]] = {}
        if track_id == "V3_FROZEN":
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
            # V4_4POD: 56% Pod 1 + 24% dedicated V4 Pod 2 (T-2 15:20) + 20% Pod 4 (DIAG_5A Gold)
            for sym, info in rec["pod1_ex_top30_orders"].items():
                px = float(prices.get(sym, info["ref_price_inr"]))
                scaled_q = int(math.floor(info["qty"] * 0.80))
                if scaled_q > 0:
                    is_eq = sym != "GOLDBEES"
                    targets[sym] = {
                        "qty": scaled_q,
                        "price": px,
                        "pod": "POD1",
                        "is_equity_stt": is_eq,
                        "tax_asset_class": infer_tax_asset_class(sym, is_equity_stt=is_eq),
                    }

            # Dedicated V4 Pod 2 target generator (T-2 15:20 -> T+5 15:20)
            p2_v4 = compute_v4_pod2_target(exec_dt, cal, nav, float(prices["JUNIORBEES"]), weight=0.24)
            targets.update(p2_v4)

            # Pod 4 monthly refresh
            prev_p4_dt = pd.Timestamp(tr["pod4_rebalance_date"]) if tr.get("pod4_rebalance_date") else None
            if prev_p4_dt is None or (exec_dt.year, exec_dt.month) != (prev_p4_dt.year, prev_p4_dt.month):
                tr["pod4_gold_active"] = bool(gold_diag_up)
                tr["pod4_rebalance_date"] = trade_date

            if tr["pod4_gold_active"]:
                g_px = float(prices["GOLDBEES"])
                g_q = int(math.floor((nav * 0.20) / g_px))
                if g_q > 0:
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

            # Tier-2 Treasury Tranching: park structural multi-week idle cash (Pod 1 Bear Shield +
            # Pod 4 off-trend Gold) in real unpledged NSE:LIQUIDCASE; keep Pod 2 24% as 0% MTF cash!
            if "LIQUIDCASE" in prices:
                p1_tgt_val = sum(v["qty"] * v["price"] for v in targets.values() if v["pod"] == "POD1")
                lc_tgt = compute_tier2_liquidcase_target(
                    nav_inr=nav,
                    pod1_invested_target_inr=p1_tgt_val,
                    pod4_gold_active=bool(tr["pod4_gold_active"]),
                    liquidcase_price=float(prices["LIQUIDCASE"]),
                )
                targets.update(lc_tgt)

        all_fills.extend(_execute_virtual_rebalance(tr, targets, trade_date, b_path))

        # Execute 15:20 IST Pod 3 MTF entry using ACTUAL post-rebalance free cash & core invested!
        if id_rets is not None:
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
            all_fills.extend(enter_pod3_overnight(tr, p3_eval, prices, trade_date, b_path))

        tr["last_rebalance_date"] = trade_date
        summaries[track_id] = compute_track_valuation(tr, prices, trade_date)

    save_broker_state(state, state_path)

    nav_entry = {
        "date": trade_date,
        "timestamp_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "nifty50_close": round(n50_last, 2),
        "nifty50_ret_pct": round(((n50_last / float(state["nifty50_start_close"])) - 1.0) * 100.0, 2),
        "v4_nav_inr": summaries["V4_4POD"]["nav_inr"],
        "v4_ret_pct": summaries["V4_4POD"]["total_return_pct"],
        "v3_nav_inr": summaries["V3_FROZEN"]["nav_inr"],
        "v3_ret_pct": summaries["V3_FROZEN"]["total_return_pct"],
    }
    nav_path.parent.mkdir(parents=True, exist_ok=True)
    existing_navs = []
    if nav_path.exists():
        existing_navs = [json.loads(ln) for ln in nav_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    existing_navs = [x for x in existing_navs if x.get("date") != trade_date]
    existing_navs.append(nav_entry)
    nav_path.write_text("\n".join(canonical_json(x) for x in existing_navs) + "\n", encoding="utf-8")

    tg_res = None
    if send_telegram:
        v4 = summaries["V4_4POD"]
        v3 = summaries["V3_FROZEN"]
        reg = (v4.get("regime") or {}).get("label", "N/A")
        msg = (
            f"*APEX-INDIA VIRTUAL PLATFORM* (`{trade_date}`)\n"
            f"_Mode: PAPER SHADOW ONLY (Zero Live Orders)_\n\n"
            f"*4-Pod v4.0:* `₹{v4['nav_inr']:,.0f}` (`{v4['total_return_pct']:+.2f}%`)\n"
            f"  • Free Cash: `₹{v4['free_cash_inr']:,.0f}` | Invested: `₹{v4['core_invested_inr']:,.0f}`\n"
            f"  • Pod 3 MTF Notional: `₹{v4['pod3_overnight_notional_inr']:,.0f}` | Lev: `{v4['combined_leverage']:.2f}x`\n"
            f"  • Regime: `{reg}` | Pod 4 Gold: `{'ON' if v4['pod4_gold_active'] else 'CASH'}`\n"
            f"*Frozen v3.0:* `₹{v3['nav_inr']:,.0f}` (`{v3['total_return_pct']:+.2f}%`)\n"
            f"*Nifty 50:* `{n50_last:,.1f}` (`{nav_entry['nifty50_ret_pct']:+.2f}%`) | *Fills:* `{len(all_fills)}`"
        )
        tg_res = send_telegram_alert(msg, secrets_path)

    return {
        "trade_date": trade_date,
        "fills_count": len(all_fills),
        "fills": all_fills,
        "summaries": summaries,
        "nav_entry": nav_entry,
        "telegram": tg_res,
    }
