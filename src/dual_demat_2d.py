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

from contextlib import contextmanager
import datetime as dt
import fcntl
import hashlib
import json
import math
from pathlib import Path
from typing import Any, Iterator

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
LIFECYCLE_ALERTS_SEEN_PATH = VP_DIR / "dual_demat_lifecycle_alerts_seen.json"
SEBI_PAN_HARD_LIMIT_INR = 200_000.0
PAN_SAFETY_BUFFER_INR = 195_000.0  # ₹5k buffer against pre-record-date rallies
ARB_MF_ANNUAL_YIELD = 0.0685       # 6.85% p.a. opportunity cost while capital is in Demat 2 transit
VALID_FUNDING_SOURCES = frozenset({"DEMAT1_ARB_MF", "DEMAT1_POD2_YIELD", "BANK_SETTLED_CASH"})


@contextmanager
def advisory_file_lock(target_path: Path) -> Iterator[None]:
    """Cross-process exclusive advisory flock on a sibling .lock file for atomic Read-Modify-Write."""
    lock_path = target_path.parent / f"{target_path.name}.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+", encoding="utf-8") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def _indian_fy_date(d: dt.date) -> str:
    start_yr = d.year if d.month >= 4 else d.year - 1
    return f"FY{start_yr}-{(start_yr + 1) % 100:02d}"


def _require_finite_float(val: Any, name: str) -> float:
    f = float(val)
    if not math.isfinite(f):
        raise ValueError(f"{name} must be a finite number")
    return f


def _subtract_nse_trading_days(ref_dt: dt.date, n_days: int = 4) -> dt.date:
    cur = ref_dt
    rem = max(0, int(n_days))
    while rem > 0:
        cur -= dt.timedelta(days=1)
        if cur.weekday() < 5 and is_nse_trading_day(cur.isoformat()):
            rem -= 1
    return cur


def _add_nse_trading_days(ref_dt: dt.date, n_days: int = 1) -> dt.date:
    cur = ref_dt
    rem = max(0, int(n_days))
    while rem > 0:
        cur += dt.timedelta(days=1)
        if cur.weekday() < 5 and is_nse_trading_day(cur.isoformat()):
            rem -= 1
    return cur


def compute_buyback_lifecycle(ex_date_str: str, today_ist: dt.date | None = None) -> dict[str, Any]:
    """
    Compute SEBI Buyback Regulations (2023 Amendment) 4-stage statutory timeline from Ex-Date:
      - Stage 1 (HOLD_FOR_RECORD_DATE): today < ex_date
      - Stage 2 (TENDER_WINDOW):        ex_date + 4 .. + 9 NSE trading days (5-day tendering window)
      - Stage 3 (AWAITING_SETTLEMENT):  ex_date + 10 .. + 13 NSE trading days (RTA processing)
      - Stage 4 (READY_TO_SETTLE):      >= ex_date + 14 NSE trading days (RTA payout + unaccepted share credit)
    """
    today = today_ist or dt.datetime.now(IST).date()
    try:
        ex_dt = dt.date.fromisoformat(str(ex_date_str or "")[:10])
    except ValueError:
        return {
            "stage": "READY_TO_SETTLE",
            "stage_index": 4,
            "can_settle": True,
            "est_tender_open": None,
            "est_tender_close": None,
            "est_settlement_date": None,
            "next_action": "Verify RTA credit & settle deal.",
        }

    tender_open = _add_nse_trading_days(ex_dt, 4)
    tender_close = _add_nse_trading_days(ex_dt, 9)
    settle_dt = _add_nse_trading_days(ex_dt, 14)

    if today < ex_dt:
        stage = "HOLD_FOR_RECORD_DATE"
        idx = 1
        can_settle = False
        next_action = f"Hold through {ex_dt.isoformat()} for Record Date. Do not sell or settle yet."
    elif today < tender_open:
        stage = "AWAITING_TENDER_OPEN"
        idx = 2
        can_settle = False
        next_action = f"Ex-Date passed. Tender Window opens ~{tender_open.isoformat()} on Account 2 Broker Console."
    elif today <= tender_close:
        stage = "TENDER_WINDOW"
        idx = 2
        can_settle = False
        next_action = f"Tender 100% of shares on Account 2 Broker Console before {tender_close.isoformat()}."
    elif today < settle_dt:
        stage = "AWAITING_SETTLEMENT"
        idx = 3
        can_settle = False
        next_action = f"Tender closed. Awaiting RTA payout & unaccepted share credit (~{settle_dt.isoformat()})."
    else:
        stage = "READY_TO_SETTLE"
        idx = 4
        can_settle = True
        next_action = "Sell 100% of unaccepted shares at 09:15 open, sweep cash to Account 1, then Settle."

    return {
        "stage": stage,
        "stage_index": idx,
        "can_settle": can_settle,
        "est_tender_open": tender_open.isoformat(),
        "est_tender_close": tender_close.isoformat(),
        "est_settlement_date": settle_dt.isoformat(),
        "next_action": next_action,
    }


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
            fy_boundary_warning = _indian_fy_date(ex_dt) != _indian_fy_date(est_settle)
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
    disallow_past_ex_date: bool = False,
) -> dict[str, Any]:
    """Log a new paper/tracking Radar deal with strict symbol, date, spread, finite-number, idle-cash, and PAN-level ₹2L validation."""
    import re

    sym_u = (symbol or "").strip().upper()
    if not sym_u or not re.fullmatch(r"[A-Z0-9&\-]{1,20}", sym_u):
        raise ValueError("Valid NSE symbol is required (letters/numbers only, e.g. TCS)")
    buy_px = _require_finite_float(buy_price, "buy_price")
    qty_i = int(qty)
    if qty_i <= 0 or buy_px <= 0:
        raise ValueError("Quantity and buy price must be positive")
    dtype = (deal_type or "TENDER_BUYBACK").strip().upper()
    if dtype not in ("TENDER_BUYBACK", "DEMERGER_SPINOFF"):
        raise ValueError("deal_type must be TENDER_BUYBACK or DEMERGER_SPINOFF")
    fsrc = str(funding_source or "DEMAT1_ARB_MF").strip().upper()
    if fsrc not in VALID_FUNDING_SOURCES:
        raise ValueError(f"funding_source must be one of {sorted(VALID_FUNDING_SOURCES)}")
    ex_str = normalize_nse_date(ex_date)[:10]
    try:
        ex_dt = dt.date.fromisoformat(ex_str)
    except ValueError as exc:
        raise ValueError("Valid Ex-Date (YYYY-MM-DD) is required") from exc
    now_ist = dt.datetime.now(IST)
    if disallow_past_ex_date and ex_dt < now_ist.date():
        raise ValueError(f"Ex-Date ({ex_str}) has already passed (today is {now_ist.date().isoformat()})")

    offer_px = _require_finite_float(offer_price, "offer_price") if offer_price is not None else None
    if dtype == "TENDER_BUYBACK" and offer_px is not None and offer_px <= buy_px:
        raise ValueError("Tender Buyback Offer Price must be higher than Buy Price")
    est_acc = _require_finite_float(est_acceptance, "est_acceptance") if est_acceptance is not None else None
    if est_acc is not None and not (0.0 <= est_acc <= 1.0):
        raise ValueError("Estimated acceptance must be between 0.0 and 1.0")

    deployed_inr = round(qty_i * buy_px, 2)
    avail_cash = _require_finite_float(available_cash_inr, "available_cash_inr") if available_cash_inr is not None else None
    if avail_cash is not None and deployed_inr > avail_cash + 1.0:
        raise ValueError(
            f"Insufficient idle cash in Account 1! Available idle cash is ₹{avail_cash:,.2f}, "
            f"but this order requires ₹{deployed_inr:,.2f}. Never force-sell V5A Core equities to fund a buyback."
        )

    with advisory_file_lock(state_path):
        state = load_dual_demat_state(state_path)
        existing_d2_sym_inr = sum(
            float(d.get("deployed_inr") or 0.0)
            for d in (state.get("active_deals") or [])
            if str(d.get("symbol", "")).strip().upper() == sym_u
        )
        pan_check = compute_pan_safe_buyback_cap(
            sym_u,
            buy_px,
            demat1_holdings or [],
            ex_date=ex_str,
            available_cash_inr=avail_cash,
            existing_d2_symbol_inr=existing_d2_sym_inr,
        )
        total_pan_inr = deployed_inr + pan_check["demat1_overlap_inr"] + existing_d2_sym_inr
        if dtype == "TENDER_BUYBACK" and total_pan_inr >= SEBI_PAN_HARD_LIMIT_INR:
            raise ValueError(
                f"PAN-level SEBI ₹2,00,000 limit breached! Demat 1 holds ₹{pan_check['demat1_overlap_inr']:,.0f} "
                f"+ existing Demat 2 ₹{existing_d2_sym_inr:,.0f} + new ₹{deployed_inr:,.0f} >= ₹2,00,000."
            )
        deal_id = f"D2-{sym_u}-{now_ist.strftime('%Y%m%d%H%M%S%f')}"
        deal = {
            "deal_id": deal_id,
            "symbol": sym_u,
            "deal_type": dtype,
            "qty": qty_i,
            "buy_price": round(buy_px, 2),
            "deployed_inr": deployed_inr,
            "offer_price": round(offer_px, 2) if offer_px is not None else None,
            "est_acceptance": round(est_acc, 4) if est_acc is not None else None,
            "ex_date": ex_str,
            "entry_date": now_ist.date().isoformat(),
            "funding_source": fsrc,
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
                "qty": qty_i,
                "price_inr": round(buy_px, 2),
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
    with advisory_file_lock(state_path):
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
    compute Post-Budget 2026 20.8% STCG on net profit, persist accrued Arb MF opportunity drag,
    and return principal + net profit.
    """
    acc_px = _require_finite_float(accepted_price, "accepted_price")
    unacc_px = _require_finite_float(unaccepted_exit_price, "unaccepted_exit_price")
    chg = _require_finite_float(charges_inr, "charges_inr")

    with advisory_file_lock(state_path):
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
        if acc_px < 0 or unacc_px < 0 or chg < 0:
            raise ValueError("Settlement prices and charges must be non-negative")
        if acc_q > 0 and acc_px <= 0:
            raise ValueError("Accepted Offer Price must be positive when accepted_qty > 0")
        if unacc_q > 0 and unacc_px <= 0:
            raise ValueError("Unaccepted Exit Price must be positive when unaccepted shares > 0")
        deal = state["active_deals"].pop(idx)

        settled_dt = dt.datetime.now(IST).date()
        try:
            entry_dt = dt.date.fromisoformat(str(deal.get("entry_date") or settled_dt.isoformat())[:10])
            hold_days = max(0, (settled_dt - entry_dt).days)
        except ValueError:
            hold_days = 0
        settled_arb_drag = round(float(deal["deployed_inr"]) * ARB_MF_ANNUAL_YIELD * (hold_days / 365.0), 2)

        gross_proceeds = acc_q * acc_px + unacc_q * unacc_px
        net_pre_tax_pnl = gross_proceeds - float(deal["deployed_inr"]) - chg
        tax_inr = round(max(0.0, net_pre_tax_pnl) * POST_BUDGET_2026_STCG_RATE, 2)
        net_post_tax_pnl = round(net_pre_tax_pnl - tax_inr, 2)
        returned_to_demat1_inr = round(float(deal["deployed_inr"]) + net_post_tax_pnl, 2)

        settled = dict(deal)
        settled.update(
            {
                "status": "SETTLED",
                "settled_date": settled_dt.isoformat(),
                "accepted_qty": acc_q,
                "unaccepted_qty": unacc_q,
                "accepted_price": round(acc_px, 2),
                "unaccepted_exit_price": round(unacc_px, 2),
                "charges_inr": round(chg, 2),
                "settled_arb_drag_inr": settled_arb_drag,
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
        state["total_settled_arb_drag_inr"] = round(
            float(state.get("total_settled_arb_drag_inr") or 0.0) + settled_arb_drag, 2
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
                "settled_arb_drag_inr": settled_arb_drag,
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
    lots separated) grouped strictly by Indian Financial Year (Sec 70 intra-year STCL set-off + Sec 74
    forward-only STCL carry-forward; never carries losses backward across FYs).
    """
    fy_buckets: dict[str, dict[str, float]] = {}

    def _bucket(fy: str) -> dict[str, float]:
        return fy_buckets.setdefault(
            fy,
            {
                "d1_stcg": 0.0,
                "d1_stcl": 0.0,
                "d2_acc_gain": 0.0,
                "d2_acc_loss": 0.0,
                "d2_unacc_gain": 0.0,
                "d2_unacc_loss": 0.0,
                "d2_charges": 0.0,
            },
        )

    default_fy = _indian_fy_date(dt.datetime.now(IST).date())
    for r in v5a_tax_schedule or []:
        fy = str(r.get("fy") or default_fy)
        b = _bucket(fy)
        val = float(r.get("gross_stcg_inr") or 0.0)
        if val >= 0:
            b["d1_stcg"] += val
        else:
            b["d1_stcl"] += abs(val)

    for d in settled_deals or []:
        s_date_raw = str(d.get("settled_date") or d.get("entry_date") or "")[:10]
        try:
            fy = _indian_fy_date(dt.date.fromisoformat(s_date_raw))
        except ValueError:
            fy = default_fy
        b = _bucket(fy)
        buy_px = float(d.get("buy_price") or 0.0)
        acc_qty = int(d.get("accepted_qty") or 0)
        unacc_qty = int(d.get("unaccepted_qty") or 0)
        acc_px = float(d.get("accepted_price") or buy_px)
        unacc_px = float(d.get("unaccepted_exit_price") or buy_px)
        chg = max(0.0, float(d.get("charges_inr") or 0.0))
        b["d2_charges"] += chg
        acc_pnl = acc_qty * (acc_px - buy_px)
        unacc_pnl = unacc_qty * (unacc_px - buy_px)
        if acc_pnl >= 0:
            b["d2_acc_gain"] += acc_pnl
        else:
            b["d2_acc_loss"] += abs(acc_pnl)
        if unacc_pnl >= 0:
            b["d2_unacc_gain"] += unacc_pnl
        else:
            b["d2_unacc_loss"] += abs(unacc_pnl)

    # Process FYs in strict chronological order (forward-only Sec 74 STCL carry-forward, zero carry-back)
    cf_stcl = 0.0
    tot_d1_stcg = tot_d1_stcl = tot_d2_acc_gain = tot_d2_unacc_loss = 0.0
    tot_pan_stcg = tot_pan_stcl = tot_sec70_offset = tot_net_taxable = tot_tax = 0.0
    by_fy: list[dict[str, Any]] = []

    for fy in sorted(fy_buckets.keys()):
        b = fy_buckets[fy]
        fy_stcg = max(0.0, b["d1_stcg"] + b["d2_acc_gain"] + b["d2_unacc_gain"] - b["d2_charges"])
        fy_stcl = b["d1_stcl"] + b["d2_acc_loss"] + b["d2_unacc_loss"]
        avail_loss = fy_stcl + cf_stcl
        offset = min(fy_stcg, avail_loss)
        net_taxable = max(0.0, fy_stcg - offset)
        cf_stcl = max(0.0, avail_loss - offset)
        fy_tax = round(net_taxable * stcg_rate, 2)

        tot_d1_stcg += b["d1_stcg"]
        tot_d1_stcl += b["d1_stcl"]
        tot_d2_acc_gain += b["d2_acc_gain"]
        tot_d2_unacc_loss += b["d2_unacc_loss"]
        tot_pan_stcg += fy_stcg
        tot_pan_stcl += fy_stcl
        tot_sec70_offset += offset
        tot_net_taxable += net_taxable
        tot_tax += fy_tax

        by_fy.append(
            {
                "fy": fy,
                "pan_gross_stcg_inr": round(fy_stcg, 2),
                "pan_gross_stcl_inr": round(fy_stcl, 2),
                "sec70_stcl_offset_inr": round(offset, 2),
                "net_taxable_stcg_inr": round(net_taxable, 2),
                "est_stcg_tax_inr": fy_tax,
                "cf_stcl_eoy_inr": round(cf_stcl, 2),
            }
        )

    return {
        "demat1_gross_stcg_inr": round(tot_d1_stcg, 2),
        "demat1_gross_stcl_inr": round(tot_d1_stcl, 2),
        "demat2_accepted_gain_inr": round(tot_d2_acc_gain, 2),
        "demat2_unaccepted_loss_inr": round(tot_d2_unacc_loss, 2),
        "pan_gross_stcg_inr": round(tot_pan_stcg, 2),
        "pan_gross_stcl_inr": round(tot_pan_stcl, 2),
        "sec70_stcl_offset_inr": round(tot_sec70_offset, 2),
        "net_taxable_stcg_inr": round(tot_net_taxable, 2),
        "est_pan_stcg_tax_inr": round(tot_tax, 2),
        "tax_saved_via_sec70_inr": round(tot_sec70_offset * stcg_rate, 2),
        "cf_stcl_eoy_inr": round(cf_stcl, 2),
        "by_fy": by_fy,
        "stcg_rate_assumption_pct": round(stcg_rate * 100.0, 2),
        "scenario_note": "Scenario assumption: 20.8% STCG (20% + 4% cess, Post-Budget 2026), FY-grouped Sec 70/74; consult CA for final ITR.",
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
    amt = round(_require_finite_float(amount_inr, "amount_inr"), 2)
    if amt <= 0:
        raise ValueError("Transfer amount must be positive")
    with advisory_file_lock(state_path):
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
        _append_blotter_entry(
            st,
            {
                "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
                "action": "CASH_TRANSFER",
                "deal_id": entry["transfer_id"],
                "symbol": d,
                "amount_inr": amt,
                "note": entry["note"],
            },
        )
        save_dual_demat_state(st, state_path)
        return entry


def build_dual_demat_state(
    api_state: dict[str, Any],
    state_path: Path = DUAL_DEMAT_STATE_PATH,
    radar_seen_path: Path = RADAR_SEEN_PATH,
    as_of_date: dt.date | None = None,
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
    today_ist = as_of_date or dt.datetime.now(IST).date()
    sip_active = _is_sip_window_approx(today_ist) or (pod2_val > 0)

    active_deals = dual.get("active_deals") or []
    settled_deals = dual.get("settled_deals") or []
    capital_in_transit = round(sum(float(d.get("deployed_inr") or 0.0) for d in active_deals), 2)
    radar_net_profit = float(dual.get("total_radar_net_profit_inr") or 0.0)
    radar_tax = float(dual.get("total_radar_tax_inr") or 0.0)
    transit_arb_drag = _compute_transit_arb_drag_inr(active_deals, today_ist)
    settled_arb_drag = float(dual.get("total_settled_arb_drag_inr") or 0.0)
    total_arb_drag = round(transit_arb_drag + settled_arb_drag, 2)
    capital_overallocated = bool(capital_in_transit > 0 and available_arb_pool + 1.0 < capital_in_transit)

    combined_nav = round(v5a_nav + radar_net_profit - total_arb_drag, 2)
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
        is_logged = len(sym_deals) > 0
        # Prune expired unlogged events whose Ex-Date has already passed
        if ex_iso and not is_logged:
            try:
                if dt.date.fromisoformat(ex_iso[:10]) < today_ist:
                    continue
            except ValueError:
                pass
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
                "already_logged": is_logged,
                "logged_deployed_inr": existing_sym_inr,
                "logged_qty": sum(int(d.get("qty") or 0) for d in sym_deals),
                "pan_check": pan_info,
            }
        )

    active_deals_enriched = [
        {**d, "lifecycle": compute_buyback_lifecycle(str(d.get("ex_date") or ""), today_ist)}
        for d in active_deals
    ]

    unsettled_cash = round(float(v5a.get("unsettled_cash_inr") or 0.0), 2)

    capital_flow = build_capital_routing_plan(
        v5a=v5a,
        active_deals=active_deals_enriched,
        radar_opps=radar_opps,
        free_cash_inr=round(free_cash, 2),
        unsettled_cash_inr=unsettled_cash,
        arb_mf_inr=round(arb_mf_val, 2),
        effective_idle_cash_inr=effective_idle_cash,
        capital_in_transit_inr=capital_in_transit,
        capital_overallocated=capital_overallocated,
        sip_window_active=sip_active,
        pod2_sip_inr=round(pod2_val, 2),
        today_ist=today_ist,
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
            "total_arb_drag_inr": total_arb_drag,
            "capital_overallocated": capital_overallocated,
            "radar_net_profit_inr": round(radar_net_profit, 2),
            "radar_tax_inr": round(radar_tax, 2),
            "advance_tax": compute_quarterly_advance_tax_info(today_ist),
        },
        "pan_tax": pan_tax,
        "cash_transfers": (dual.get("cash_transfers") or [])[-20:],
        "capital_flow": capital_flow,
        "demat1": {
            "label": "Demat 1 · Zerodha (V5A Core)",
            "nav_inr": round(v5a_nav, 2),
            "total_return_pct": round(float(v5a.get("total_return_pct") or 0.0), 2),
            "pod1_equity_inr": round(pod1_val, 2),
            "pod2_sip_inr": round(pod2_val, 2),
            "pod4_gold_inr": round(gold_val, 2),
            "free_cash_inr": round(free_cash, 2),
            "unsettled_cash_inr": unsettled_cash,
            "arb_mf_only_inr": round(arb_mf_val, 2),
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
            "active_deals": active_deals_enriched,
            "settled_deals": (dual.get("settled_deals") or [])[:25],
            "total_deals_settled": len(dual.get("settled_deals") or []),
            "blotter_count": len(dual.get("blotter") or []),
            "blotter": list(reversed((dual.get("blotter") or [])[-50:])),
        },
        "radar_opportunities": radar_opps,
    }


def build_capital_routing_plan(
    *,
    v5a: dict[str, Any],
    active_deals: list[dict[str, Any]],
    radar_opps: list[dict[str, Any]],
    free_cash_inr: float,
    unsettled_cash_inr: float = 0.0,
    arb_mf_inr: float,
    effective_idle_cash_inr: float,
    capital_in_transit_inr: float,
    capital_overallocated: bool = False,
    sip_window_active: bool = False,
    pod2_sip_inr: float = 0.0,
    today_ist: dt.date | None = None,
) -> dict[str, Any]:
    """
    Build a deterministic, mathematically reconciled strategy-by-strategy capital routing plan:
      - Reconciles unencumbered Arb MF + Free Cash so buckets add up to effective_idle_cash_inr exactly.
      - Handles liquidity conflicts, upcoming buyback funding (2-leg), in-transit deals, settlement returns (2-leg),
        T+1 unsettled Zerodha proceeds, Pod 2 Monthly SIP window, and idle-cash Arb MF sweeps.
      - Includes exact Indian execution cut-offs (Coin 15:00 IST, Console 21:30 IST, NSE 15:30 IST).
    """
    today = today_ist or dt.datetime.now(IST).date()
    routes: list[dict[str, Any]] = []

    # Reconcile unencumbered Account 1 buckets (deduct capital_in_transit from Arb MF first, then Free Cash)
    transit_from_arb = min(max(0.0, arb_mf_inr), max(0.0, capital_in_transit_inr))
    rem_transit = max(0.0, capital_in_transit_inr - transit_from_arb)
    unencumbered_arb_mf = round(max(0.0, arb_mf_inr - transit_from_arb), 2)
    unencumbered_free_cash = round(max(0.0, free_cash_inr - rem_transit), 2)
    reconciled_idle = round(unencumbered_arb_mf + unencumbered_free_cash, 2)

    # 0. Critical Liquidity Conflict Alert (if Account 2 transit exceeds Account 1 Arb+Cash pool)
    if capital_overallocated:
        deficit = round(max(0.0, capital_in_transit_inr - (arb_mf_inr + free_cash_inr)), 2)
        routes.append({
            "id": "CONFLICT_OVERALLOCATED",
            "category": "V5A",
            "strategy": "Liquidity Guard · Over-Allocated",
            "urgency": "CRITICAL",
            "status_label": f"Shortfall ₹{deficit:,.0f}",
            "amount_inr": deficit,
            "source": "Account 1 Buffer",
            "via": "Pause New Buys",
            "destination": "Await Buyback Return",
            "timeline": "Until RTA Settlement",
            "transfer_presets": [],
            "steps": [
                {"where": "Hold Active Buyback", "action": "Do NOT sell active Account 2 buyback shares early — you would forfeit the tender spread.", "eta": "Rule 1"},
                {"where": "Account 1 (Zerodha)", "action": f"Scale down any new V5A Core buys by ₹{deficit:,.0f} until Account 2 cash returns.", "eta": "Temporary"},
            ],
        })

    # 1. Upcoming Qualifying Buybacks (not yet logged) -> Fund Account 2 from Account 1 unencumbered cash
    for opp in radar_opps:
        if opp.get("already_logged") or not opp.get("passed_gate"):
            continue
        sym = str(opp.get("symbol") or "").upper()
        pan = opp.get("pan_check") or {}
        needed = round(float(pan.get("max_safe_deploy_inr") or 0.0), 2)
        max_qty = int(pan.get("max_safe_qty") or 0)
        ex_iso = str(opp.get("ex_date") or "")
        redeem_by = pan.get("t2_redeem_by")
        redeem_missed = bool(pan.get("redeem_window_missed", False))
        if needed <= 0 or max_qty <= 0:
            continue

        from_free = round(min(unencumbered_free_cash, needed), 2)
        from_arb = round(max(0.0, needed - from_free), 2)
        steps: list[dict[str, str]] = []
        if from_arb > 0:
            steps.append({
                "where": "Zerodha Coin",
                "action": f"Redeem ₹{from_arb:,.0f} from Arbitrage MF before 15:00 IST" + (f" (by {redeem_by})" if redeem_by else ""),
                "eta": "T+2 to Bank",
            })
        if from_free > 0:
            steps.append({
                "where": "Zerodha Console",
                "action": f"Withdraw ₹{from_free:,.0f} free cash to Bank (before 21:30 IST batch)",
                "eta": "T+1 to Bank",
            })
        steps.append({
            "where": "Bank → Account 2",
            "action": f"Transfer ₹{needed:,.0f} via UPI / IMPS to Account 2",
            "eta": "Instant · ₹0",
        })
        steps.append({
            "where": "Account 2 Broker",
            "action": f"Buy {max_qty} sh of {sym} before 15:30 IST (Ex-Date {ex_iso})",
            "eta": "Before Ex-Date",
        })

        routes.append({
            "id": f"FUND_BUYBACK_{sym}",
            "category": "BUYBACK",
            "strategy": f"SEBI Buyback · {sym}",
            "urgency": "WARNING" if redeem_missed else "ACTION_REQUIRED",
            "status_label": "Tight T+2 Window" if redeem_missed else "Fund Account 2",
            "amount_inr": needed,
            "source": "Zerodha Arb MF + Cash" if (from_arb > 0 and from_free > 0) else ("Zerodha Arb MF" if from_arb > 0 else "Zerodha Free Cash"),
            "via": "Linked Bank (UPI)",
            "destination": f"Account 2 ({sym})",
            "timeline": "T+2 Coin + UPI" if from_arb > 0 else "T+1 Console + UPI",
            "transfer_presets": [
                {"label": "Log Leg 1 (Acct 1 → Bank)", "direction": "DEMAT1_TO_BANK", "amount_inr": needed, "note": f"Fund {sym} buyback ({max_qty} sh)"},
                {"label": "Log Leg 2 (Bank → Acct 2)", "direction": "BANK_TO_DEMAT2", "amount_inr": needed, "note": f"Deposit for {sym} buyback ({max_qty} sh)"},
            ],
            "steps": steps,
        })

    # 2. Active Buyback Deals -> Return cash to Account 1 when Ready, or show In-Transit schedule
    for d in active_deals:
        sym = str(d.get("symbol") or "").upper()
        deployed = round(float(d.get("deployed_inr") or 0.0), 2)
        qty = int(d.get("qty") or 0)
        lc = d.get("lifecycle") or {}
        can_settle = bool(lc.get("can_settle", False))
        est_settle = lc.get("est_settlement_date") or "TBD"

        if can_settle:
            routes.append({
                "id": f"RETURN_BUYBACK_{sym}",
                "category": "BUYBACK",
                "strategy": f"Buyback Return · {sym}",
                "urgency": "ACTION_REQUIRED",
                "status_label": "Sweep Back to Account 1",
                "amount_inr": deployed,
                "source": f"Account 2 ({sym})",
                "via": "Linked Bank (UPI)",
                "destination": "Zerodha Arb MF",
                "timeline": "T+1 Broker + Instant UPI",
                "transfer_presets": [
                    {"label": "Log Leg 1 (Acct 2 → Bank)", "direction": "DEMAT2_TO_BANK", "amount_inr": deployed, "note": f"Withdraw {sym} unaccepted sale proceeds"},
                    {"label": "Log Leg 2 (Bank → Acct 1)", "direction": "BANK_TO_DEMAT1", "amount_inr": deployed, "note": f"Sweep {sym} buyback proceeds to Zerodha"},
                ],
                "steps": [
                    {"where": "Account 2 Broker", "action": f"Sell 100% of returned unaccepted {sym} shares at 09:15 IST open", "eta": "T+1 cash"},
                    {"where": "Account 2 → Bank", "action": "Withdraw sale proceeds (accepted RTA payout arrives directly in Bank)", "eta": "T+1 to Bank"},
                    {"where": "Bank → Zerodha", "action": "Transfer full proceeds (principal + profit) via UPI to Zerodha", "eta": "Instant · ₹0"},
                    {"where": "Zerodha Coin", "action": "Buy Arbitrage MF before 15:00 IST (~6.85% p.a.), then tap Settle", "eta": "T+1 NAV"},
                ],
            })
        else:
            routes.append({
                "id": f"TRANSIT_BUYBACK_{sym}",
                "category": "BUYBACK",
                "strategy": f"Buyback In Transit · {sym}",
                "urgency": "IN_TRANSIT",
                "status_label": f"Stage {lc.get('stage_index', 1)}/4 · Est. {est_settle}",
                "amount_inr": deployed,
                "source": f"Account 2 ({qty} sh {sym})",
                "via": "SEBI RTA Escrow",
                "destination": "Account 1 (Auto-Return)",
                "timeline": f"Est. Return ~{est_settle}",
                "transfer_presets": [],
                "steps": [
                    {"where": "Current Stage", "action": str(lc.get("next_action") or "Hold for SEBI timeline."), "eta": f"Stage {lc.get('stage_index', 1)}/4"},
                    {"where": "Conflict Guard", "action": f"If V5A Core needs cash now, draw from the ₹{reconciled_idle:,.0f} unencumbered buffer in Zerodha first — never sell {sym} early.", "eta": "Protected"},
                ],
            })

    # 3. V5A Core · Unsettled T+1 Sell Proceeds in Zerodha
    if unsettled_cash_inr >= 500.0:
        routes.append({
            "id": "V5A_UNSETTLED_T1",
            "category": "V5A",
            "strategy": "V5A Core · T+1 Settlement",
            "urgency": "IN_TRANSIT",
            "status_label": "Settling in Kite",
            "amount_inr": unsettled_cash_inr,
            "source": "NSE Clearing",
            "via": "Zerodha T+1",
            "destination": "Account 1 Free Cash",
            "timeline": "Next Trading Day 09:00",
            "transfer_presets": [],
            "steps": [
                {"where": "Zerodha Kite", "action": f"₹{unsettled_cash_inr:,.0f} from recent equity sells is settling T+1 (80% usable for equity buys today, 100% tomorrow).", "eta": "T+1"},
                {"where": "Next Step", "action": "Once settled, idle cash ≥ ₹5,000 sweeps into Arbitrage MF on Zerodha Coin.", "eta": "Automatic"},
            ],
        })

    # 4. V5A Core · Pod 2 Monthly SIP Window (JUNIORBEES, [T-2, T+5])
    if sip_window_active:
        routes.append({
            "id": "V5A_POD2_SIP",
            "category": "V5A",
            "strategy": "V5A Core · Monthly SIP Window",
            "urgency": "IN_TRANSIT" if pod2_sip_inr > 0 else "OPTIMIZE",
            "status_label": "Deployed in JUNIORBEES" if pod2_sip_inr > 0 else "Window Active [T-2, T+5]",
            "amount_inr": pod2_sip_inr if pod2_sip_inr > 0 else round(min(reconciled_idle, 72_000.0), 2),
            "source": "Zerodha Arb MF",
            "via": "Zerodha Kite (15:20 IST)",
            "destination": "JUNIORBEES (Pod 2)",
            "timeline": "Hold T-2 → T+5",
            "transfer_presets": [],
            "steps": [
                {"where": "Entry (T-2 15:20 IST)", "action": "Redeem Pod 2 slice from Arbitrage MF (T-4 before 15:00 IST) and buy JUNIORBEES at 15:20 IST.", "eta": "T-2"},
                {"where": "Exit (T+5 15:20 IST)", "action": "Sell JUNIORBEES on T+5 and sweep proceeds back into Arbitrage MF (~6.85% p.a.).", "eta": "T+5"},
            ],
        })

    # 5. V5A Core · Idle Cash Sweep or Standby
    if unencumbered_free_cash >= 5_000.0:
        routes.append({
            "id": "SWEEP_V5A_IDLE",
            "category": "V5A",
            "strategy": "V5A Core · Cash Sweep",
            "urgency": "OPTIMIZE",
            "status_label": "Park Idle Cash (6.85%)",
            "amount_inr": unencumbered_free_cash,
            "source": "Zerodha Free Cash",
            "via": "Zerodha Coin (≤15:00 IST)",
            "destination": "Arbitrage MF Sleeve",
            "timeline": "T+1 NAV · ₹0 Lock-In",
            "transfer_presets": [],
            "steps": [
                {"where": "Zerodha Coin", "action": f"Invest ₹{unencumbered_free_cash:,.0f} idle cash into Arbitrage MF before 15:00 IST (6.85% p.a., equity taxation).", "eta": "T+1 NAV"},
                {"where": "Why", "action": "Earns ~6.85% p.a. instead of 0% in Kite while staying liquid for V5A Core rebalances or SEBI Buybacks.", "eta": "Continuous"},
            ],
        })
    else:
        routes.append({
            "id": "V5A_STANDBY",
            "category": "V5A",
            "strategy": "V5A Core · Standby",
            "urgency": "STANDBY",
            "status_label": "No Transfer Needed Today",
            "amount_inr": reconciled_idle,
            "source": "Zerodha Arb MF",
            "via": "Earning ~6.85% p.a.",
            "destination": "Ready for V5A / Buybacks",
            "timeline": "T+2 on demand",
            "transfer_presets": [],
            "steps": [
                {"where": "Account 1 (Zerodha)", "action": f"₹{reconciled_idle:,.0f} unencumbered cash is parked in Arbitrage MF (₹{unencumbered_arb_mf:,.0f}) + Free Cash (₹{unencumbered_free_cash:,.0f}).", "eta": "Active"},
                {"where": "Next Trigger", "action": "No manual movement needed until a V5A rebalance, Monthly SIP window, or new SEBI Buyback fires.", "eta": "Auto-monitored"},
            ],
        })

    return {
        "as_of_date": today.isoformat(),
        "priority_rule": "Priority 1: V5A Core (Equities + SIP) → Priority 2: SEBI Buybacks (Idle Cash Only) → Priority 3: ASBA IPO (₹15k Bank Mandate) → Priority 4: Arb MF Sweep",
        "buckets": {
            "account1_free_cash_inr": unencumbered_free_cash,
            "account1_unsettled_cash_inr": unsettled_cash_inr,
            "account1_arb_mf_inr": unencumbered_arb_mf,
            "account1_effective_idle_inr": reconciled_idle,
            "account2_in_transit_inr": round(capital_in_transit_inr, 2),
        },
        "routes": routes,
    }


def check_dual_demat_lifecycle_alerts(
    today_ist: dt.date | None = None,
    state_path: Path = DUAL_DEMAT_STATE_PATH,
    radar_seen_path: Path = RADAR_SEEN_PATH,
    alerts_seen_path: Path = LIFECYCLE_ALERTS_SEEN_PATH,
) -> list[dict[str, str]]:
    """
    Generate deduplicated critical lifecycle alerts for the daemon:
      1. T-4 Arb MF redemption deadline for upcoming qualifying buybacks
      2. T-1 last day to buy before Ex-Date
      3. Ex-Date passed on an active deal -> Tender on Broker Console & prepare 09:15 unaccepted exit
      4. March 31 FY-boundary STCL harvest warning (active deal with fy_boundary_warning in March)
      5. Quarterly Advance Tax countdown (<= 5 days remaining)
    """
    today = today_ist or dt.datetime.now(IST).date()
    today_s = today.isoformat()
    dual = load_dual_demat_state(state_path)
    seen_opps = load_seen_events(radar_seen_path)

    with advisory_file_lock(alerts_seen_path):
        sent_map: dict[str, str] = {}
        if alerts_seen_path.exists():
            try:
                raw = json.loads(alerts_seen_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    sent_map = raw
            except Exception:
                sent_map = {}

        alerts: list[dict[str, str]] = []

        def _emit(key: str, title: str, body: str) -> None:
            if key in sent_map:
                return
            sent_map[key] = today_s
            alerts.append({"key": key, "title": title, "message": f"*{title}*\n{body}"})

        # 1 & 2: Upcoming buyback opportunities (T-4 Arb MF redeem & T-1 buy cutoff)
        active_syms = {str(d.get("symbol") or "").upper() for d in (dual.get("active_deals") or [])}
        for okey, ev in seen_opps.items():
            sym = str(ev.get("symbol") or "").upper()
            ex_iso = normalize_nse_date(ev.get("ex_date"))
            if not sym or not ex_iso or sym in active_syms:
                continue
            try:
                ex_dt = dt.date.fromisoformat(ex_iso[:10])
            except ValueError:
                continue
            if ex_dt < today:
                continue
            redeem_dt = _subtract_nse_trading_days(ex_dt, 4)
            buy_cutoff_dt = _subtract_nse_trading_days(ex_dt, 1)
            if today == redeem_dt:
                _emit(
                    f"REDEEM_T4|{okey}|{today_s}",
                    f"APEX-INDIA: Redeem Arbitrage MF Today ({sym})",
                    f"`{sym}` Buyback Ex-Date is `{ex_iso}`.\nRedeem Arbitrage MF on Zerodha Coin today so T+2 bank cash clears before `{buy_cutoff_dt.isoformat()}`.",
                )
            elif today == buy_cutoff_dt:
                _emit(
                    f"BUY_T1|{okey}|{today_s}",
                    f"APEX-INDIA: Last Day to Buy {sym} for Buyback",
                    f"`{sym}` goes Ex-Buyback tomorrow (`{ex_iso}`).\nBuy within your Account 1 idle-cash & SEBI ₹1.85L PAN cap in Account 2 before `15:30 IST` today.",
                )

        # 3 & 4: Active Demat 2 deals (Ex-Date, SEBI Tender Open/Close, 09:15 Unaccepted Exit & Settle, Mar-31 FY)
        for d in dual.get("active_deals") or []:
            did = str(d.get("deal_id") or "")
            sym = str(d.get("symbol") or "").upper()
            ex_iso = str(d.get("ex_date") or "")[:10]
            try:
                ex_dt = dt.date.fromisoformat(ex_iso)
            except ValueError:
                continue
            lc = compute_buyback_lifecycle(ex_iso, today)
            if today == ex_dt:
                _emit(
                    f"EX_DATE|{did}",
                    f"APEX-INDIA: {sym} Ex-Buyback Today",
                    f"`{sym}` (`{d.get('qty')} sh`) is Ex-Buyback today (`{ex_iso}`).\nHold — SEBI Tender Window opens ~`{lc['est_tender_open']}`.",
                )
            if lc.get("est_tender_open") == today_s:
                _emit(
                    f"TENDER_OPEN|{did}",
                    f"APEX-INDIA: Tender {sym} on Broker Console",
                    f"SEBI Tender Window for `{sym}` (`{d.get('qty')} sh`) opens around today (`{today_s}`).\nTender 100% of shares on your Account 2 Broker Console before `{lc['est_tender_close']}`.",
                )
            if lc.get("est_tender_close") == today_s:
                _emit(
                    f"TENDER_CLOSE|{did}",
                    f"APEX-INDIA: Final Day to Tender {sym}",
                    f"Estimated final day of `{sym}` Tender Window (`{today_s}`). Confirm 100% tendered on Account 2 Console before `15:30 IST`.",
                )
            if lc.get("est_settlement_date") == today_s:
                _emit(
                    f"SETTLE_EXIT|{did}",
                    f"APEX-INDIA: Sell Unaccepted {sym} at 09:15 & Settle",
                    f"SEBI Settlement Window reached for `{sym}` (`{today_s}`).\n1. Check Account 2 for returned unaccepted shares & sell 100% at `09:15 IST` open.\n2. Sweep cash back to Account 1 and tap *Settle & Return Cash* in MaghaWon.",
                )
            if d.get("fy_boundary_warning") and today.month == 3 and today.day >= 20:
                _emit(
                    f"MAR31_FY|{did}|{today.year}",
                    f"APEX-INDIA: March 31 Tax Boundary Warning ({sym})",
                    f"Active buyback `{sym}` crosses the March 31 FY boundary.\nSell unaccepted shares before March 31 if possible so STCL offsets same-year STCG under Section 70.",
                )

        # 5: Advance Tax countdown (<= 5 days)
        adv = compute_quarterly_advance_tax_info(today)
        if adv["days_remaining"] <= 5:
            _emit(
                f"ADV_TAX|{adv['next_due_date']}",
                f"APEX-INDIA: Advance Tax Due in {adv['days_remaining']}d",
                f"Quarterly Advance Tax `{adv['quarter_label']}` due on `{adv['next_due_date']}` (`{adv['cumulative_pct']}%` cumulative).",
            )

        if alerts:
            # Keep last 200 alert keys
            trimmed = dict(list(sent_map.items())[-200:])
            _atomic_write_text(alerts_seen_path, json.dumps(trimmed, indent=2))
        return alerts

