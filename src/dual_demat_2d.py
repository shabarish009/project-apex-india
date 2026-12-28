"""
Project APEX-India — Dual Demat (Dynamic 2D) Ledger & State Engine.

Strictly PAPER_SHADOW_ONLY_ZERO_LIVE_ORDERS — zero live broker order endpoints exist.
Coordinates:
  - Demat 1 (Zerodha): 100% V5A Core (0x Lev + 6.85% Arbitrage MF sweep)
  - Demat 2 (Zero-AMC): Special-Situations Radar (₹0 permanent idle cash;
    dynamically borrows from Demat 1's Arbitrage MF sleeve on qualifying
    < ₹1.85L Post-Budget 2026 Fixed-Price Tender Buybacks & Demerger Spin-Offs).

Enforces all institutional guardrails:
  1. PAN-level SEBI ₹2,00,000 Small-Shareholder Quota check across Demat 1 + Demat 2
  2. T+2/T+3 Arbitrage MF redemption lead-time deadline (4 trading days before Ex-Date)
  3. [T-2, T+5] SIP window detection (flags Pod 2 JUNIORBEES yieldability)
  4. March 31 FY-boundary STCG/STCL mismatch warning
  5. Quarterly Indian Advance Tax countdown (15 Jun / 15 Sep / 15 Dec / 15 Mar)
  6. SHA-256 hash-chained blotter for every logged & settled Dual Demat deal
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
from pathlib import Path
from typing import Any

from src.apex_india_virtual_broker import IST, VP_DIR, _atomic_write_text
from src.nse_holidays import is_nse_trading_day
from src.special_situations_radar import (
    POST_BUDGET_2026_STCG_RATE,
    RADAR_SEEN_PATH,
    SMALL_SHAREHOLDER_CAP_INR,
    load_seen_events,
    normalize_nse_date,
)

DUAL_DEMAT_STATE_PATH = VP_DIR / "dual_demat_2d_state.json"
SEBI_PAN_HARD_LIMIT_INR = 200_000.0
PAN_SAFETY_BUFFER_INR = 195_000.0  # ₹5k buffer against pre-record-date rallies
ARB_MF_ANNUAL_YIELD = 0.0685       # 6.85% p.a. opportunity cost while capital is in Demat 2 transit


def _subtract_nse_trading_days(ref_dt: dt.date, n_days: int = 4) -> dt.date:
    cur = ref_dt
    rem = max(0, int(n_days))
    while rem > 0:
        cur -= dt.timedelta(days=1)
        if cur.weekday() < 5 and is_nse_trading_day(cur.isoformat()):
            rem -= 1
    return cur


def _default_dual_state() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "architecture": "DYNAMIC_2D_V5A_PLUS_RADAR",
        "demat1_label": "Zerodha (V5A Core)",
        "demat2_label": "Zero-AMC (Special-Situations Radar)",
        "active_deals": [],
        "settled_deals": [],
        "blotter": [],
        "total_radar_net_profit_inr": 0.0,
        "total_radar_tax_inr": 0.0,
        "updated_utc": None,
    }


def load_dual_demat_state(path: Path = DUAL_DEMAT_STATE_PATH) -> dict[str, Any]:
    if not path.exists():
        return _default_dual_state()
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(obj, dict):
            base = _default_dual_state()
            base.update(obj)
            return base
    except Exception:
        pass
    return _default_dual_state()


def save_dual_demat_state(state: dict[str, Any], path: Path = DUAL_DEMAT_STATE_PATH) -> None:
    state["updated_utc"] = dt.datetime.now(dt.timezone.utc).isoformat()
    _atomic_write_text(path, json.dumps(state, indent=2, sort_keys=True) + "\n")


def _append_blotter_entry(state: dict[str, Any], entry: dict[str, Any]) -> dict[str, Any]:
    blotter = state.setdefault("blotter", [])
    prev_hash = blotter[-1]["entry_hash"] if blotter else "GENESIS_DUAL_2D"
    payload = dict(entry)
    payload["prev_hash"] = prev_hash
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    payload["entry_hash"] = hashlib.sha256(canonical).hexdigest()
    blotter.append(payload)
    return payload


def compute_quarterly_advance_tax_info(as_of: dt.date | None = None) -> dict[str, Any]:
    """Return next Indian Quarterly Advance Tax installment date (Sec 234B/234C)."""
    today = as_of or dt.datetime.now(IST).date()
    # Installments in a Financial Year: 15 Jun (15%), 15 Sep (45%), 15 Dec (75%), 15 Mar (100%)
    candidates = [
        (dt.date(today.year, 3, 15), 100, "Q4 (100%)"),
        (dt.date(today.year, 6, 15), 15, "Q1 (15%)"),
        (dt.date(today.year, 9, 15), 45, "Q2 (45%)"),
        (dt.date(today.year, 12, 15), 75, "Q3 (75%)"),
        (dt.date(today.year + 1, 3, 15), 100, "Q4 (100%)"),
    ]
    for due_dt, pct, label in candidates:
        if due_dt >= today:
            return {
                "next_due_date": due_dt.isoformat(),
                "days_remaining": int((due_dt - today).days),
                "cumulative_pct": pct,
                "quarter_label": label,
            }
    return {
        "next_due_date": dt.date(today.year + 1, 3, 15).isoformat(),
        "days_remaining": 90,
        "cumulative_pct": 100,
        "quarter_label": "Q4 (100%)",
    }


def compute_pan_safe_buyback_cap(
    symbol: str,
    ltp: float,
    demat1_holdings: list[dict[str, Any]],
    ex_date: str | None = None,
    lockup_days: int = 40,
    available_cash_inr: float | None = None,
    existing_d2_symbol_inr: float = 0.0,
) -> dict[str, Any]:
    """
    Enforce PAN-level SEBI ₹2,00,000 Small-Shareholder Quota across Demat 1 + Demat 2
    AND cap by Account 1's actual unencumbered idle cash (Arb MF + Free Cash) so we
    never force-sell V5A Core equities to fund a buyback.
    Also checks T+2/T+3 Arbitrage MF redemption lead time (4 actual NSE trading days) and March 31 FY boundary.
    """
    sym_u = (symbol or "").strip().upper()
    demat1_overlap_inr = 0.0
    for h in demat1_holdings or []:
        if str(h.get("symbol", "")).strip().upper() == sym_u:
            demat1_overlap_inr += float(h.get("value_inr") or 0.0)

    pan_cap_inr = min(
        SMALL_SHAREHOLDER_CAP_INR,
        max(0.0, PAN_SAFETY_BUFFER_INR - demat1_overlap_inr - max(0.0, float(existing_d2_symbol_inr or 0.0))),
    )
    if available_cash_inr is not None:
        cash_cap_inr = max(0.0, float(available_cash_inr))
        raw_cap = min(pan_cap_inr, cash_cap_inr)
        cash_constrained = cash_cap_inr < pan_cap_inr
    else:
        cash_cap_inr = pan_cap_inr
        raw_cap = pan_cap_inr
        cash_constrained = False

    safe_qty = int(math.floor(raw_cap / ltp)) if (ltp and ltp > 0) else 0
    safe_deploy_inr = round(safe_qty * ltp, 2) if safe_qty > 0 else 0.0

    t2_redeem_by = None
    redeem_window_missed = False
    fy_boundary_warning = False
    norm_ex = normalize_nse_date(ex_date) if ex_date else ""
    today_ist = dt.datetime.now(IST).date()
    if norm_ex:
        try:
            ex_dt = dt.date.fromisoformat(norm_ex[:10])
            # 4 actual NSE trading days before Ex-Date for Coin/SoA T+2/T+3 bank transfer
            redeem_dt = _subtract_nse_trading_days(ex_dt, 4)
            t2_redeem_by = redeem_dt.isoformat()
            redeem_window_missed = today_ist > redeem_dt
            est_settle = ex_dt + dt.timedelta(days=int(lockup_days))
            # Check if Ex-Date is in Feb/Mar and settlement crosses March 31
            if ex_dt.month in (2, 3) and est_settle.month >= 4 and est_settle.year == ex_dt.year:
                fy_boundary_warning = True
            elif ex_dt.month == 3 and est_settle.day <= 15 and est_settle.month == 4:
                fy_boundary_warning = True
        except ValueError:
            pass

    return {
        "symbol": sym_u,
        "demat1_overlap_inr": round(demat1_overlap_inr, 2),
        "pan_overlap_detected": demat1_overlap_inr > 0.0,
        "pan_cap_inr": round(pan_cap_inr, 2),
        "cash_cap_inr": round(cash_cap_inr, 2),
        "cash_constrained": cash_constrained,
        "max_safe_cap_inr": round(raw_cap, 2),
        "max_safe_qty": safe_qty,
        "max_safe_deploy_inr": safe_deploy_inr,
        "t2_redeem_by": t2_redeem_by,
        "redeem_window_missed": redeem_window_missed,
        "fy_boundary_warning": fy_boundary_warning,
    }


def _is_sip_window_approx(today: dt.date) -> bool:
    """True during approximate monthly [T-2, T+5] SIP window (last 3 days or first 7 days of month)."""
    if today.day <= 7:
        return True
    nxt = today + dt.timedelta(days=4)
    return nxt.month != today.month


def record_dual_demat_deal(
    symbol: str,
    deal_type: str,
    qty: int,
    buy_price: float,
    ex_date: str,
    offer_price: float | None = None,
    est_acceptance: float | None = None,
    funding_source: str = "DEMAT1_ARB_MF",
    demat1_holdings: list[dict[str, Any]] | None = None,
    state_path: Path = DUAL_DEMAT_STATE_PATH,
    available_cash_inr: float | None = None,
) -> dict[str, Any]:
    """Log a new paper/tracking Radar deal with strict symbol, date, spread, idle-cash, and PAN-level ₹2L validation."""
    import re

    sym_u = (symbol or "").strip().upper()
    if not sym_u or not re.fullmatch(r"[A-Z0-9&\-]{1,20}", sym_u):
        raise ValueError("Valid NSE symbol is required (letters/numbers only, e.g. TCS)")
    if qty <= 0 or buy_price <= 0:
        raise ValueError("Quantity and buy price must be positive")
    dtype = (deal_type or "TENDER_BUYBACK").strip().upper()
    if dtype not in ("TENDER_BUYBACK", "DEMERGER_SPINOFF"):
        raise ValueError("deal_type must be TENDER_BUYBACK or DEMERGER_SPINOFF")
    ex_str = normalize_nse_date(ex_date)[:10]
    try:
        dt.date.fromisoformat(ex_str)
    except ValueError as exc:
        raise ValueError("Valid Ex-Date (YYYY-MM-DD) is required") from exc
    if dtype == "TENDER_BUYBACK" and offer_price is not None and float(offer_price) <= float(buy_price):
        raise ValueError("Tender Buyback Offer Price must be higher than Buy Price")
    if est_acceptance is not None and not (0.0 <= float(est_acceptance) <= 1.0):
        raise ValueError("Estimated acceptance must be between 0.0 and 1.0")

    deployed_inr = round(qty * buy_price, 2)
    if available_cash_inr is not None and deployed_inr > float(available_cash_inr) + 1.0:
        raise ValueError(
            f"Insufficient idle cash in Account 1! Available idle cash is ₹{float(available_cash_inr):,.2f}, "
            f"but this order requires ₹{deployed_inr:,.2f}. Never force-sell V5A Core equities to fund a buyback."
        )

    state = load_dual_demat_state(state_path)
    existing_d2_sym_inr = sum(
        float(d.get("deployed_inr") or 0.0)
        for d in (state.get("active_deals") or [])
        if str(d.get("symbol", "")).strip().upper() == sym_u
    )
    pan_check = compute_pan_safe_buyback_cap(
        sym_u,
        buy_price,
        demat1_holdings or [],
        ex_date=ex_str,
        available_cash_inr=available_cash_inr,
        existing_d2_symbol_inr=existing_d2_sym_inr,
    )
    total_pan_inr = deployed_inr + pan_check["demat1_overlap_inr"] + existing_d2_sym_inr
    if dtype == "TENDER_BUYBACK" and total_pan_inr >= SEBI_PAN_HARD_LIMIT_INR:
        raise ValueError(
            f"PAN-level SEBI ₹2,00,000 limit breached! Demat 1 holds ₹{pan_check['demat1_overlap_inr']:,.0f} "
            f"+ existing Demat 2 ₹{existing_d2_sym_inr:,.0f} + new ₹{deployed_inr:,.0f} >= ₹2,00,000."
        )
    now_ist = dt.datetime.now(IST)
    deal_id = f"D2-{sym_u}-{now_ist.strftime('%Y%m%d%H%M%S%f')}"
    deal = {
        "deal_id": deal_id,
        "symbol": sym_u,
        "deal_type": dtype,
        "qty": int(qty),
        "buy_price": round(float(buy_price), 2),
        "deployed_inr": deployed_inr,
        "offer_price": round(float(offer_price), 2) if offer_price else None,
        "est_acceptance": round(float(est_acceptance), 4) if est_acceptance is not None else None,
        "ex_date": ex_str,
        "entry_date": now_ist.date().isoformat(),
        "funding_source": funding_source,
        "demat1_overlap_inr": pan_check["demat1_overlap_inr"],
        "fy_boundary_warning": pan_check["fy_boundary_warning"],
        "status": "OPEN",
    }
    state["active_deals"].append(deal)
    _append_blotter_entry(
        state,
        {
            "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
            "action": "OPEN_DEAL",
            "deal_id": deal_id,
            "symbol": sym_u,
            "deal_type": dtype,
            "qty": int(qty),
            "price_inr": round(float(buy_price), 2),
            "amount_inr": deployed_inr,
        },
    )
    save_dual_demat_state(state, state_path)
    return deal


def void_dual_demat_deal(
    deal_id: str,
    reason: str = "USER_VOID",
    state_path: Path = DUAL_DEMAT_STATE_PATH,
) -> dict[str, Any]:
    """Cancel/void a mistakenly logged open deal while preserving a SHA-256 VOID_DEAL audit record."""
    state = load_dual_demat_state(state_path)
    idx = next((i for i, d in enumerate(state["active_deals"]) if d.get("deal_id") == deal_id), None)
    if idx is None:
        raise ValueError(f"Active deal '{deal_id}' not found")
    deal = state["active_deals"].pop(idx)
    deal["status"] = "VOIDED"
    _append_blotter_entry(
        state,
        {
            "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
            "action": "VOID_DEAL",
            "deal_id": deal_id,
            "symbol": deal["symbol"],
            "qty": int(deal.get("qty") or 0),
            "amount_inr": float(deal.get("deployed_inr") or 0.0),
            "reason": str(reason or "USER_VOID")[:80],
        },
    )
    save_dual_demat_state(state, state_path)
    return deal


def settle_dual_demat_deal(
    deal_id: str,
    accepted_qty: int,
    accepted_price: float,
    unaccepted_exit_price: float,
    charges_inr: float = 120.0,
    state_path: Path = DUAL_DEMAT_STATE_PATH,
) -> dict[str, Any]:
    """
    Settle an open Radar deal (accepted shares + immediate morning exit of unaccepted shares),
    compute Post-Budget 2026 20.8% STCG on net profit, and return principal + net profit.
    """
    state = load_dual_demat_state(state_path)
    idx = next((i for i, d in enumerate(state["active_deals"]) if d.get("deal_id") == deal_id), None)
    if idx is None:
        raise ValueError(f"Active deal '{deal_id}' not found")

    deal = state["active_deals"][idx]
    total_qty = int(deal["qty"])
    acc_q = int(accepted_qty)
    if acc_q < 0 or acc_q > total_qty:
        raise ValueError(f"accepted_qty ({acc_q}) must be between 0 and {total_qty}")
    unacc_q = total_qty - acc_q
    if float(accepted_price) < 0 or float(unaccepted_exit_price) < 0 or float(charges_inr) < 0:
        raise ValueError("Settlement prices and charges must be non-negative")
    if acc_q > 0 and float(accepted_price) <= 0:
        raise ValueError("Accepted Offer Price must be positive when accepted_qty > 0")
    if unacc_q > 0 and float(unaccepted_exit_price) <= 0:
        raise ValueError("Unaccepted Exit Price must be positive when unaccepted shares > 0")
    deal = state["active_deals"].pop(idx)

    gross_proceeds = acc_q * float(accepted_price) + unacc_q * float(unaccepted_exit_price)
    net_pre_tax_pnl = gross_proceeds - float(deal["deployed_inr"]) - float(charges_inr)
    tax_inr = round(max(0.0, net_pre_tax_pnl) * POST_BUDGET_2026_STCG_RATE, 2)
    net_post_tax_pnl = round(net_pre_tax_pnl - tax_inr, 2)
    returned_to_demat1_inr = round(float(deal["deployed_inr"]) + net_post_tax_pnl, 2)

    settled = dict(deal)
    settled.update(
        {
            "status": "SETTLED",
            "settled_date": dt.datetime.now(IST).date().isoformat(),
            "accepted_qty": acc_q,
            "unaccepted_qty": unacc_q,
            "accepted_price": round(float(accepted_price), 2),
            "unaccepted_exit_price": round(float(unaccepted_exit_price), 2),
            "charges_inr": round(float(charges_inr), 2),
            "pre_tax_pnl_inr": round(net_pre_tax_pnl, 2),
            "tax_inr": tax_inr,
            "net_post_tax_pnl_inr": net_post_tax_pnl,
            "returned_to_demat1_inr": returned_to_demat1_inr,
        }
    )
    state["settled_deals"].insert(0, settled)
    state["total_radar_net_profit_inr"] = round(
        float(state.get("total_radar_net_profit_inr") or 0.0) + net_post_tax_pnl, 2
    )
    state["total_radar_tax_inr"] = round(
        float(state.get("total_radar_tax_inr") or 0.0) + tax_inr, 2
    )
    _append_blotter_entry(
        state,
        {
            "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
            "action": "SETTLE_DEAL",
            "deal_id": deal_id,
            "symbol": deal["symbol"],
            "accepted_qty": acc_q,
            "unaccepted_qty": unacc_q,
            "net_post_tax_pnl_inr": net_post_tax_pnl,
            "tax_inr": tax_inr,
            "returned_to_demat1_inr": returned_to_demat1_inr,
        },
    )
    save_dual_demat_state(state, state_path)
    return settled


def _compute_transit_arb_drag_inr(active_deals: list[dict[str, Any]], as_of: dt.date) -> float:
    """
    Deduct pro-rata 6.85% p.a. Arbitrage MF opportunity cost on capital currently locked in Demat 2
    so combined NAV does not double-count Demat 1's ARB_FUND_V5 yield on borrowed principal.
    """
    drag = 0.0
    for d in active_deals or []:
        dep = float(d.get("deployed_inr") or 0.0)
        if dep <= 0:
            continue
        try:
            entry_dt = dt.date.fromisoformat(str(d.get("entry_date") or as_of.isoformat())[:10])
            days = max(0, (as_of - entry_dt).days)
        except ValueError:
            days = 0
        if days > 0:
            drag += dep * ARB_MF_ANNUAL_YIELD * (days / 365.0)
    return round(drag, 2)


def compute_pan_wide_tax_summary(
    v5a_tax_schedule: list[dict[str, Any]],
    settled_deals: list[dict[str, Any]],
    stcg_rate: float = 0.208,
) -> dict[str, Any]:
    """
    PAN-wide unified tax summary across Demat 1 (V5A Core) + Demat 2 (Buybacks: accepted vs unaccepted
    lots separated) applying Indian Income Tax Act Sec 70 intra-year STCL set-off against STCG.
    """
    d1_stcg = sum(max(0.0, float(r.get("gross_stcg_inr") or 0.0)) for r in (v5a_tax_schedule or []))
    d1_stcl = sum(abs(min(0.0, float(r.get("gross_stcg_inr") or 0.0))) for r in (v5a_tax_schedule or []))

    d2_acc_gain = 0.0
    d2_acc_loss = 0.0
    d2_unacc_gain = 0.0
    d2_unacc_loss = 0.0

    for d in settled_deals or []:
        buy_px = float(d.get("buy_price") or 0.0)
        acc_qty = int(d.get("accepted_qty") or 0)
        unacc_qty = int(d.get("unaccepted_qty") or 0)
        acc_px = float(d.get("accepted_price") or buy_px)
        unacc_px = float(d.get("unaccepted_exit_price") or buy_px)
        acc_pnl = acc_qty * (acc_px - buy_px)
        unacc_pnl = unacc_qty * (unacc_px - buy_px)
        if acc_pnl >= 0:
            d2_acc_gain += acc_pnl
        else:
            d2_acc_loss += abs(acc_pnl)
        if unacc_pnl >= 0:
            d2_unacc_gain += unacc_pnl
        else:
            d2_unacc_loss += abs(unacc_pnl)

    pan_gross_stcg = round(d1_stcg + d2_acc_gain + d2_unacc_gain, 2)
    pan_gross_stcl = round(d1_stcl + d2_acc_loss + d2_unacc_loss, 2)
    sec70_offset = round(min(pan_gross_stcg, pan_gross_stcl), 2)
    net_taxable_stcg = round(max(0.0, pan_gross_stcg - sec70_offset), 2)
    tax_saved_sec70 = round(sec70_offset * stcg_rate, 2)
    est_pan_stcg_tax = round(net_taxable_stcg * stcg_rate, 2)

    return {
        "demat1_gross_stcg_inr": round(d1_stcg, 2),
        "demat1_gross_stcl_inr": round(d1_stcl, 2),
        "demat2_accepted_gain_inr": round(d2_acc_gain, 2),
        "demat2_unaccepted_loss_inr": round(d2_unacc_loss, 2),
        "pan_gross_stcg_inr": pan_gross_stcg,
        "pan_gross_stcl_inr": pan_gross_stcl,
        "sec70_stcl_offset_inr": sec70_offset,
        "net_taxable_stcg_inr": net_taxable_stcg,
        "est_pan_stcg_tax_inr": est_pan_stcg_tax,
        "tax_saved_via_sec70_inr": tax_saved_sec70,
        "stcg_rate_assumption_pct": round(stcg_rate * 100.0, 2),
        "scenario_note": "Scenario assumption: 20.8% STCG (20% + 4% cess, Post-Budget 2026); consult CA for final ITR.",
    }


def record_cash_transfer(
    direction: str,
    amount_inr: float,
    note: str = "",
    state_path: Path = DUAL_DEMAT_STATE_PATH,
) -> dict[str, Any]:
    """Record an explicit Demat 1 <-> Bank <-> Demat 2 cash transfer for daily NAV reconciliation."""
    valid_dirs = ("DEMAT1_TO_BANK", "BANK_TO_DEMAT2", "DEMAT2_TO_BANK", "BANK_TO_DEMAT1")
    d = str(direction or "").strip().upper()
    if d not in valid_dirs:
        raise ValueError(f"Transfer direction must be one of {valid_dirs}")
    amt = round(float(amount_inr), 2)
    if amt <= 0:
        raise ValueError("Transfer amount must be positive")
    st = load_dual_demat_state(state_path)
    now_ist = dt.datetime.now(IST)
    entry = {
        "transfer_id": f"XFER_{now_ist.strftime('%Y%m%d_%H%M%S_%f')}",
        "date": now_ist.date().isoformat(),
        "direction": d,
        "amount_inr": amt,
        "note": str(note or "")[:160],
    }
    st.setdefault("cash_transfers", []).append(entry)
    save_dual_demat_state(st, state_path)
    return entry


def build_dual_demat_state(
    api_state: dict[str, Any],
    state_path: Path = DUAL_DEMAT_STATE_PATH,
    radar_seen_path: Path = RADAR_SEEN_PATH,
) -> dict[str, Any]:
    """Assemble full Dual Demat (Dynamic 2D) cockpit payload from live V5A_CORE + Demat 2 ledger."""
    dual = load_dual_demat_state(state_path)
    tracks = api_state.get("tracks") or {}
    v5a = tracks.get("V5A_CORE") or tracks.get("V4_4POD") or {}
    holdings = v5a.get("holdings") or []

    v5a_nav = float(v5a.get("nav_inr") or 300_000.0)
    v5a_start = float(v5a.get("starting_capital_inr") or 300_000.0)
    free_cash = float(v5a.get("free_cash_inr") or 0.0)

    arb_mf_val = sum(float(h.get("value_inr") or 0.0) for h in holdings if "ARB" in str(h.get("pod", "")).upper() or str(h.get("symbol", "")).upper() == "ARB_FUND_V5")
    pod2_val = sum(float(h.get("value_inr") or 0.0) for h in holdings if "POD2" in str(h.get("pod", "")).upper())
    gold_val = sum(float(h.get("value_inr") or 0.0) for h in holdings if "GOLD" in str(h.get("pod", "")).upper() or str(h.get("symbol", "")).upper() == "GOLDBEES")
    pod1_val = sum(
        float(h.get("value_inr") or 0.0)
        for h in holdings
        if "POD1" in str(h.get("pod", "")).upper() and str(h.get("symbol", "")).upper() != "GOLDBEES"
    )

    available_arb_pool = round(free_cash + arb_mf_val, 2)
    today_ist = dt.datetime.now(IST).date()
    sip_active = _is_sip_window_approx(today_ist) or (pod2_val > 0)

    active_deals = dual.get("active_deals") or []
    settled_deals = dual.get("settled_deals") or []
    capital_in_transit = round(sum(float(d.get("deployed_inr") or 0.0) for d in active_deals), 2)
    radar_net_profit = float(dual.get("total_radar_net_profit_inr") or 0.0)
    radar_tax = float(dual.get("total_radar_tax_inr") or 0.0)
    transit_arb_drag = _compute_transit_arb_drag_inr(active_deals, today_ist)

    combined_nav = round(v5a_nav + radar_net_profit - transit_arb_drag, 2)
    combined_pnl = round(combined_nav - v5a_start, 2)
    combined_ret_pct = round((combined_pnl / v5a_start) * 100.0, 2) if v5a_start > 0 else 0.0
    pan_tax = compute_pan_wide_tax_summary(v5a.get("tax_schedule") or [], settled_deals)

    # Enrich live Radar events with PAN-level overlap check + Account 1 idle-cash cap + already_logged guard
    effective_idle_cash = round(max(0.0, available_arb_pool - capital_in_transit), 2)
    active_by_symbol: dict[str, list[dict[str, Any]]] = {}
    for d in active_deals:
        dsym = str(d.get("symbol") or "").strip().upper()
        if dsym:
            active_by_symbol.setdefault(dsym, []).append(d)

    seen = load_seen_events(radar_seen_path)
    radar_opps = []
    for key, ev in sorted(seen.items(), key=lambda kv: str(kv[1].get("seen_date", "")), reverse=True)[:12]:
        sym = str(ev.get("symbol") or "").upper()
        ltp = float(ev.get("ltp") or 0.0)
        ex_iso = normalize_nse_date(ev.get("ex_date"))
        sym_deals = active_by_symbol.get(sym, [])
        existing_sym_inr = round(sum(float(d.get("deployed_inr") or 0.0) for d in sym_deals), 2)
        pan_info = compute_pan_safe_buyback_cap(
            sym,
            ltp,
            holdings,
            ex_date=ex_iso,
            available_cash_inr=effective_idle_cash,
            existing_d2_symbol_inr=existing_sym_inr,
        )
        radar_opps.append(
            {
                "key": key,
                "symbol": sym,
                "event_type": ev.get("event_type") or "BUYBACK",
                "ex_date": ex_iso,
                "ltp": ltp,
                "offer_price": ev.get("offer_price"),
                "passed_gate": bool(ev.get("passed_gate", False)),
                "seen_date": ev.get("seen_date") or "",
                "already_logged": len(sym_deals) > 0,
                "logged_deployed_inr": existing_sym_inr,
                "logged_qty": sum(int(d.get("qty") or 0) for d in sym_deals),
                "pan_check": pan_info,
            }
        )

    return {
        "ok": True,
        "mode": api_state.get("mode", "PAPER_SHADOW_ONLY_ZERO_LIVE_ORDERS"),
        "architecture": "DYNAMIC_2D_V5A_PLUS_RADAR",
        "combined": {
            "total_nav_inr": combined_nav,
            "starting_capital_inr": v5a_start,
            "total_pnl_inr": combined_pnl,
            "total_return_pct": combined_ret_pct,
            "capital_in_transit_inr": capital_in_transit,
            "transit_arb_drag_inr": transit_arb_drag,
            "radar_net_profit_inr": round(radar_net_profit, 2),
            "radar_tax_inr": round(radar_tax, 2),
            "advance_tax": compute_quarterly_advance_tax_info(today_ist),
        },
        "pan_tax": pan_tax,
        "cash_transfers": (dual.get("cash_transfers") or [])[-20:],
        "demat1": {
            "label": "Demat 1 · Zerodha (V5A Core)",
            "nav_inr": round(v5a_nav, 2),
            "total_return_pct": round(float(v5a.get("total_return_pct") or 0.0), 2),
            "pod1_equity_inr": round(pod1_val, 2),
            "pod2_sip_inr": round(pod2_val, 2),
            "pod4_gold_inr": round(gold_val, 2),
            "available_arb_mf_inr": available_arb_pool,
            "available_arb_mf_pct": round((available_arb_pool / v5a_nav) * 100.0, 1) if v5a_nav > 0 else 0.0,
            "sip_window_active": sip_active,
            "pod2_yieldable_inr": round(pod2_val, 2) if sip_active else 0.0,
            "holdings_count": len(holdings),
            "holdings": holdings,
        },
        "demat2": {
            "label": "Demat 2 · Zero-AMC (Special-Situations Radar)",
            "idle_cash_inr": 0.0,
            "active_deals": active_deals,
            "settled_deals": (dual.get("settled_deals") or [])[:25],
            "total_deals_settled": len(dual.get("settled_deals") or []),
            "blotter_count": len(dual.get("blotter") or []),
            "blotter": list(reversed((dual.get("blotter") or [])[-50:])),
        },
        "radar_opportunities": radar_opps,
    }
