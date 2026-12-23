"""
Project APEX-India — Automated Virtual Paper Broker, SHA-256 Blotter & Live FIFO Tax Engine.

STRICT GOVERNANCE:
  - MODE: PAPER_SHADOW_ONLY_ZERO_LIVE_ORDERS (ZERO live order placement APIs exist in this module).
  - ZERO credentials committed to git (reads Kite & Telegram secrets strictly from external path).
  - Runs BOTH tracks side-by-side on ₹3,00,000 virtual capital each:
      * V4_4POD   : 56% Pod 1 (Frozen Top-8 + Weekly Dual Crash Shield)
                  + 24% Pod 2 (Clean 15:20 IST VWAP JUNIORBEES [T-2, T+5])
                  + 20% Pod 4 (DIAG_5A Pure Domestic Gold-INR: GOLDBEES > SMA126 else LIQUIDBEES)
                  + 1.5x Frozen 09:20 Real-ETF Pod 3 (Exact Zerodha Free-Cash MTF State Machine)
      * V3_FROZEN : 70% Pod 1 + 30% Pod 2 + 1.5x Frozen Pod 3 (Immutable v3.0 Benchmark)
  - Maintains tamper-evident SHA-256 hash-chained trade blotter, daily NAV curve vs Nifty 50,
    and exact concurrent Indian FIFO Tax Ledger (Section 111A 20.8% STCG / 112A 13.0% LTCG > ₹1.25L).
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
    FROZEN_PARAMS,
    PARAMETER_HASH,
    _is_in_sip_window,
    canonical_json,
    compute_stateful_shadow_signal,
    default_zerodha_mtf_snapshot,
    evaluate_pod3_ind_on_rip,
)
from src.india_tax_ledger import IndiaFIFOTaxLedger, indian_fy
from src.nse_bhavcopy_loader import (
    FULL_BHAV_PARQUET,
    NIFTY_INDEX_PARQUET,
    load_complete_bhavcopy_panel,
    load_nifty50_official,
    update_official_nse_cache,
)

REPO = Path(__file__).resolve().parent.parent
VP_DIR = REPO / "results" / "virtual_platform"
VP_STATE_PATH = VP_DIR / "virtual_broker_state.json"
VP_BLOTTER_PATH = VP_DIR / "virtual_blotter.jsonl"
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
MTF_BROK_RT_INR = 40.0
MTF_DAILY_RATE = 0.0004
RF_DAILY = 0.0625 / 252.0
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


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


def exchange_kite_request_token(request_token: str, secrets_path: Path = DEFAULT_EXTERNAL_SECRETS) -> dict[str, Any]:
    """Exchange a daily Zerodha Kite request_token (or full redirect URL) for a read-only access_token."""
    tok = request_token.strip()
    if "request_token=" in tok:
        parsed = urllib.parse.urlparse(tok)
        qs = urllib.parse.parse_qs(parsed.query)
        tok = (qs.get("request_token") or [""])[0].strip()
    if not tok:
        return {"ok": False, "error": "Empty request_token"}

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
    """Read-only Kite LTP fetch for NSE symbols. Returns {} gracefully if session expired."""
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
    """Fetch today's strictly causal 09:20->15:20 IST NIFTY 50 & BANKNIFTY returns from Kite 5m bars."""
    sec = load_external_secrets(secrets_path)
    api_key = sec.get("ZERODHA_API_KEY", "")
    access_token = sec.get("ZERODHA_ACCESS_TOKEN", "")
    if not api_key or not access_token:
        return None
    hdr = {"X-Kite-Version": "3", "Authorization": f"token {api_key}:{access_token}"}
    today_str = dt.datetime.now(IST).strftime("%Y-%m-%d")
    rets = []
    for tok in ("256265", "260105"):  # NIFTY 50, NIFTY BANK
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
    body = urllib.parse.urlencode({"chat_id": chat_id, "text": text, "parse_mode": "Markdown"}).encode("utf-8")
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=body, method="POST"), timeout=12) as resp:
            j = json.loads(resp.read().decode("utf-8"))
        return {"ok": bool(j.get("ok")), "message_id": j.get("result", {}).get("message_id")}
    except Exception as e:
        return {"ok": False, "error": str(e)}


# --- VIRTUAL PAPER BROKER STATE & EXECUTION ENGINE ---

def _new_track(name: str, capital_inr: float = DEFAULT_CAPITAL_INR) -> dict[str, Any]:
    return {
        "track_id": name,
        "starting_capital_inr": float(capital_inr),
        "cash_inr": float(capital_inr),
        "positions": {},  # sym -> {qty, avg_price, pod, entry_date, is_equity_stt}
        "pod3_overnight": None,  # {entry_date, legs: {sym: {qty, entry_price, notional, margin_used}}, ...}
        "shadow_state": None,
        "pod4_gold_active": False,
        "pod4_rebalance_date": None,
        "total_charges_inr": 0.0,
        "total_dp_inr": 0.0,
        "total_mtf_interest_inr": 0.0,
        "total_rf_earned_inr": 0.0,
        "tax_lots": {},  # sym -> list of {buy_date, qty, buy_price, is_equity_stt}
        "realised_events": [],  # list of RealisedGainEvent dicts
        "last_rebalance_date": None,
    }


def load_broker_state(state_path: Path = VP_STATE_PATH) -> dict[str, Any]:
    if not state_path.exists():
        return {
            "schema_version": "apex_india_virtual_broker_v4",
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


def append_blotter(entry: dict[str, Any], blotter_path: Path = VP_BLOTTER_PATH) -> dict[str, Any]:
    """Append a tamper-evident SHA-256 hash-chained virtual trade fill to JSONL."""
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

    ledger = IndiaFIFOTaxLedger()
    for sym, lots in track.get("tax_lots", {}).items():
        ledger.lots[sym] = deque(
            TaxLot(
                symbol=sym,
                buy_date=pd.Timestamp(l["buy_date"]),
                qty=float(l["qty"]),
                buy_price=float(l["buy_price"]),
                is_equity_stt=bool(l.get("is_equity_stt", True)),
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
            }
            for l in q
            if l.qty > 1e-9
        ]
        for sym, q in ledger.lots.items()
        if any(l.qty > 1e-9 for l in q)
    }
    track["realised_events"] = [e.__dict__ for e in ledger.realised_events]


def _execute_virtual_rebalance(
    track: dict[str, Any],
    targets: dict[str, dict[str, Any]],  # sym -> {qty, price, pod, is_equity_stt}
    trade_date: str,
    blotter_path: Path = VP_BLOTTER_PATH,
) -> list[dict[str, Any]]:
    """Diff current positions vs target integer quantities, apply exact Zerodha charges/DP & FIFO tax lots."""
    ledger = _reconstruct_tax_ledger(track)
    fills: list[dict[str, Any]] = []
    pos = track["positions"]

    all_syms = sorted(set(pos.keys()) | set(targets.keys()))

    # 1. Process SELLS first to free cash cleanly
    for sym in all_syms:
        cur_q = int(pos.get(sym, {}).get("qty", 0))
        tgt_q = int(targets.get(sym, {}).get("qty", 0))
        if tgt_q < cur_q:
            sell_q = cur_q - tgt_q
            px = float(targets[sym]["price"]) if sym in targets else float(pos[sym].get("last_price", pos[sym]["avg_price"]))
            is_etf = sym in ("GOLDBEES", "JUNIORBEES", "NIFTYBEES", "BANKBEES", "MON100")
            rate = ETF_ONE_WAY_COST if is_etf else STOCK_ONE_WAY_COST
            gross = sell_q * px
            txn_cost = gross * rate
            dp = DP_CHARGE_INR
            net_proceeds = gross - txn_cost - dp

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

            fill = append_blotter(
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
            fills.append(fill)

    # 2. Process BUYS within available cash
    for sym in all_syms:
        cur_q = int(pos.get(sym, {}).get("qty", 0))
        tgt_q = int(targets.get(sym, {}).get("qty", 0))
        if tgt_q > cur_q:
            buy_q = tgt_q - cur_q
            px = float(targets[sym]["price"])
            is_etf = sym in ("GOLDBEES", "JUNIORBEES", "NIFTYBEES", "BANKBEES", "MON100")
            rate = ETF_ONE_WAY_COST if is_etf else STOCK_ONE_WAY_COST
            # Enforce exact cash conservation (never negative cash on Core!)
            max_aff = int(math.floor(max(0.0, track["cash_inr"]) / (px * (1.0 + rate))))
            buy_q = min(buy_q, max_aff)
            if buy_q <= 0:
                continue
            gross = buy_q * px
            txn_cost = gross * rate
            total_out = gross + txn_cost
            track["cash_inr"] = round(track["cash_inr"] - total_out, 2)
            track["total_charges_inr"] = round(track["total_charges_inr"] + txn_cost, 2)

            is_eq_stt = bool(targets[sym].get("is_equity_stt", sym != "GOLDBEES"))
            ledger.record_buy(sym, pd.Timestamp(trade_date), buy_q, px, is_equity_stt=is_eq_stt)

            if sym in pos:
                old_q = int(pos[sym]["qty"])
                old_avg = float(pos[sym]["avg_price"])
                new_q = old_q + buy_q
                new_avg = (old_q * old_avg + buy_q * px) / new_q
                pos[sym]["qty"] = new_q
                pos[sym]["avg_price"] = round(new_avg, 2)
                pos[sym]["last_price"] = round(px, 2)
            else:
                pos[sym] = {
                    "qty": buy_q,
                    "avg_price": round(px, 2),
                    "last_price": round(px, 2),
                    "pod": targets[sym]["pod"],
                    "entry_date": trade_date,
                    "is_equity_stt": is_eq_stt,
                }

            fill = append_blotter(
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
            fills.append(fill)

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

    # Add Pod 3 overnight mark-to-market if active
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
    nav = free_cash + invested + p3_pnl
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


def run_shadow_cycle(
    refresh_nse: bool = False,
    evaluate_pod3: bool = False,
    send_telegram: bool = False,
    state_path: Path = VP_STATE_PATH,
    blotter_path: Path = VP_BLOTTER_PATH,
    nav_path: Path = VP_NAV_PATH,
    secrets_path: Path = DEFAULT_EXTERNAL_SECRETS,
) -> dict[str, Any]:
    """
    Execute one complete, strictly causal, stateful virtual paper-trading cycle for BOTH tracks
    (V4_4POD and V3_FROZEN), record SHA-256 blotter fills, update daily NAV history, and optionally
    dispatch a Telegram briefing. ZERO live orders.
    """
    if refresh_nse:
        update_official_nse_cache()

    panel = load_complete_bhavcopy_panel()
    nifty = load_nifty50_official(panel["cal"])
    cal = panel["cal"]
    cutoff_dt = pd.Timestamp(cal[-1]).normalize()
    trade_date = str(cutoff_dt.date())

    state = load_broker_state(state_path)
    n50_last = float(nifty.reindex(cal).ffill().iloc[-1])
    if state.get("nifty50_start_close") is None:
        state["nifty50_start_close"] = round(n50_last, 2)
    state["last_bhavcopy_date"] = trade_date

    # Compute Pod 4 (DIAG_5A Pure Gold-INR) signal strictly causal at cutoff_dt
    # Use official Kite split-adjusted GOLDBEES if cached, else official NSE CM Bhavcopy
    kite_daily_p = REPO / "data" / "nse_cache" / "kite_diagonal_daily_2015_2026.parquet"
    if kite_daily_p.exists():
        kd = pd.read_parquet(kite_daily_p)
        gb_s = kd[kd["symbol"] == "GOLDBEES"].set_index("date")["close"].sort_index()
        gb_last = float(gb_s.iloc[-1])
        gb_sma126 = float(gb_s.rolling(126, min_periods=126).mean().iloc[-1])
        gold_diag_up = gb_last > gb_sma126
    else:
        gb_tr = panel["etfs"]["GOLDBEES"]["tr_px"].ffill()
        gold_diag_up = float(gb_tr.iloc[-1]) > float(gb_tr.rolling(126, min_periods=126).mean().iloc[-1])

    # Collect latest Bhavcopy closes + live Kite LTPs (if Kite token active)
    raw_c_last = panel["raw_c"].iloc[-1].dropna().to_dict()
    bhav_prices = {k: float(v) for k, v in raw_c_last.items() if float(v) > 0}
    for etf in ("GOLDBEES", "JUNIORBEES", "NIFTYBEES", "BANKBEES"):
        px = panel["etfs"][etf]["close"].iloc[-1]
        if pd.notna(px) and float(px) > 0:
            bhav_prices[etf] = float(px)

    # Fetch live Kite LTPs for currently held + ETF symbols
    watch_syms = set(["NIFTY50", "BANKNIFTY", "GOLDBEES", "JUNIORBEES", "NIFTYBEES", "BANKBEES"])
    for tr in state["tracks"].values():
        watch_syms.update(tr["positions"].keys())
    live_ltps = fetch_kite_ltps(sorted(watch_syms), secrets_path)
    prices = {**bhav_prices, **live_ltps}

    # Optional intraday Pod 3 returns (live Kite 5m)
    id_rets = fetch_live_intraday_0920_1520_returns(secrets_path) if evaluate_pod3 else None
    mtf_snap = default_zerodha_mtf_snapshot()

    all_fills: list[dict[str, Any]] = []
    summaries: dict[str, Any] = {}

    for track_id, tr in state["tracks"].items():
        # Accrue 1 day of LIQUIDBEES RF yield on idle cash if new date
        if tr.get("last_rebalance_date") and tr["last_rebalance_date"] != trade_date and tr["cash_inr"] > 0:
            rf_inr = round(tr["cash_inr"] * RF_DAILY, 2)
            tr["cash_inr"] = round(tr["cash_inr"] + rf_inr, 2)
            tr["total_rf_earned_inr"] = round(tr["total_rf_earned_inr"] + rf_inr, 2)

        # Compute current total NAV to size targets accurately
        val_now = compute_track_valuation(tr, prices, trade_date)
        nav = val_now["nav_inr"]

        # Run stateful v3.0 shadow signal (strictly monthly picks, weekly Dual Crash Shield!)
        rec, new_sh_state = compute_stateful_shadow_signal(
            panel=panel,
            nifty=nifty,
            state=tr.get("shadow_state"),
            capital_inr=nav,
            target_trade_date=cutoff_dt,
            intraday_index_rets=id_rets,
            mtf_snapshot=mtf_snap,
            as_of_utc=dt.datetime(cutoff_dt.year, cutoff_dt.month, cutoff_dt.day, 18, 0, tzinfo=dt.timezone.utc),
            max_staleness_days=10,
        )
        tr["shadow_state"] = new_sh_state

        # Build target integer shares per track
        targets: dict[str, dict[str, Any]] = {}
        if track_id == "V3_FROZEN":
            # 70% Pod 1 + 30% Pod 2 (exact v3.0 weights)
            for sym, info in rec["pod1_ex_top30_orders"].items():
                px = float(prices.get(sym, info["ref_price_inr"]))
                targets[sym] = {
                    "qty": int(info["qty"]),
                    "price": px,
                    "pod": "POD1",
                    "is_equity_stt": sym != "GOLDBEES",
                }
            for sym, info in rec["pod2_sip_orders"].items():
                px = float(prices.get(sym, info["ref_price_inr"]))
                targets[sym] = {"qty": int(info["qty"]), "price": px, "pod": "POD2", "is_equity_stt": True}
        else:
            # V4_4POD: 80% Core (56% P1 + 24% P2 Clean VWAP) + 20% Pod 4 (DIAG_5A Gold > SMA126)
            for sym, info in rec["pod1_ex_top30_orders"].items():
                px = float(prices.get(sym, info["ref_price_inr"]))
                scaled_q = int(math.floor(info["qty"] * 0.80))
                if scaled_q > 0:
                    targets[sym] = {
                        "qty": scaled_q,
                        "price": px,
                        "pod": "POD1",
                        "is_equity_stt": sym != "GOLDBEES",
                    }
            for sym, info in rec["pod2_sip_orders"].items():
                px = float(prices.get(sym, info["ref_price_inr"]))
                scaled_q = int(math.floor(info["qty"] * 0.80))
                if scaled_q > 0:
                    targets[sym] = {"qty": scaled_q, "price": px, "pod": "POD2", "is_equity_stt": True}

            # Pod 4 monthly refresh check
            prev_p4_dt = pd.Timestamp(tr["pod4_rebalance_date"]) if tr.get("pod4_rebalance_date") else None
            if prev_p4_dt is None or (cutoff_dt.year, cutoff_dt.month) != (prev_p4_dt.year, prev_p4_dt.month):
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
                        }

        fills = _execute_virtual_rebalance(tr, targets, trade_date, blotter_path=blotter_path)
        all_fills.extend(fills)
        tr["last_rebalance_date"] = trade_date
        summaries[track_id] = compute_track_valuation(tr, prices, trade_date)

    save_broker_state(state, state_path)

    # Append daily NAV snapshot (idempotent per trade_date)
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
            f"  • Regime: `{reg}` | Pod 4 Gold: `{'ON' if v4['pod4_gold_active'] else 'CASH'}`\n"
            f"  • Holdings ({len(v4['holdings'])}): "
            + ", ".join(f"{h['symbol']}({h['qty']})" for h in v4["holdings"][:10])
            + f"\n\n*Frozen v3.0:* `₹{v3['nav_inr']:,.0f}` (`{v3['total_return_pct']:+.2f}%`)\n"
            f"*Nifty 50:* `{n50_last:,.1f}` (`{nav_entry['nifty50_ret_pct']:+.2f}%`)\n"
            f"*Fills Today:* `{len(all_fills)}` | *Tax Accrued (v4):* `₹{v4['total_tax_accrued_inr']:,.0f}`"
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
