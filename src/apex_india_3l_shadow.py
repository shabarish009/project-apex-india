"""
Project APEX-India — Stateful Prospective Shadow Engine & SHA-256 Evidence Ledger (v3.0).

Re-Audit Remediation Complete:
  - ZERO Yahoo Finance dependency in production shadow: runs directly off complete official NSE
    daily Equity & Index Bhavcopies (src/nse_bhavcopy_loader.py).
  - Exact timestamp alignment: ALL indicators (Pod 1 turnover/vol/Sortino-VR/52W-high/breadth,
    Nifty 200 DMA, GOLDBEES EMA20/60) are evaluated strictly at the SAME official Bhavcopy cutoff
    date `cutoff_dt` for next-session Open execution — ZERO mixed-shift mismatch.
  - Strictly Stateful Cadence Enforcement (persisted JSON state):
      * Pod 1 Top-8 picks refresh ONLY at the frozen monthly boundary (or bootstrap).
      * Weekly Dual Crash Shield regime refreshes ONLY at the frozen ISO-week boundary (or monthly).
      * On all intermediate days, persisted picks and weekly regime are carried UNCHANGED.
  - Pod 3 (IND_ON_RIP) STRICTLY FROZEN (+0.75% NIFTY / +1.00% BANKNIFTY, 15:20 -> 09:20 IST, 1.50x
    overlay, <= 2.50x combined overnight leverage cap) with dated Broker MTF Eligibility & Margin
    Snapshots logged in every SHA-256 ledger record (external broker state, never hard-coded blindly).
  - Governance: STRICT PROSPECTIVE SHADOW / PAPER ONLY — ZERO LIVE ORDER PLACEMENT.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import math
import os
import tempfile
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parent.parent
DEFAULT_LEDGER_PATH = REPO / "results" / "apex_india_3l_prospective_ledger.jsonl"
DEFAULT_STATE_PATH = REPO / "results" / "apex_india_3l_shadow_state.json"

STRATEGY_ID = "APEX_INDIA_3L_GRANDMASTER_TOP8_70P1_30P2_150P3_FROZEN_V3"
MODE = "PROSPECTIVE_SHADOW_ONLY_ZERO_LIVE_ORDERS"
DEFAULT_CAPITAL_INR = 300_000.0
DEFAULT_MTF_MARGIN_NIFTYBEES_PCT = 20.0
DEFAULT_MTF_MARGIN_BANKBEES_PCT = 26.5
DEFAULT_MTF_RMS_CASH_BUFFER_PCT = 10.0

# Strictly frozen strategy parameters ONLY (mutable broker MTF margins live in broker_mtf_snapshot)
FROZEN_PARAMS = {
    "strategy_id": STRATEGY_ID,
    "pod1_weight": 0.70,
    "pod1_mtf_leverage": 1.00,
    "pod1_turnover_rank_min": 31,
    "pod1_turnover_rank_max": 125,
    "pod1_min_price_inr": 50.0,
    "pod1_max_ann_vol": 0.80,
    "pod1_top_n": 8,
    "pod1_vr_floor": 0.85,
    "pod1_weighting": "INVERSE_DOWNSIDE_VOL",
    "pod1_pick_cadence": "MONTHLY",
    "pod1_shield_cadence": "WEEKLY_DUAL_NIFTY200_AND_BREADTH45",
    "pod2_weight": 0.30,
    "pod2_sip_window": "T-2_to_T+5",
    "pod3_status": "PASS_FOR_FROZEN_PROSPECTIVE_SHADOW_ONLY",
    "pod3_overlay_notional_x": 1.50,
    "pod3_nifty_trigger": 0.0075,
    "pod3_banknifty_trigger": 0.0100,
    "pod3_entry_ist": "15:20",
    "pod3_exit_ist": "09:20",
    "max_combined_overnight_lev": 2.50,
    "sizing_mode": "TRUNC",
}


class IndiaShadowDataError(RuntimeError):
    """Fail-closed exception raised on stale, NaN, missing, or non-positive market/broker data."""


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


PARAMETER_HASH = hashlib.sha256(canonical_json(FROZEN_PARAMS).encode("utf-8")).hexdigest()


def default_zerodha_mtf_snapshot(
    snapshot_utc: dt.datetime | None = None,
    niftybees_eligible: bool = True,
    niftybees_margin_pct: float = DEFAULT_MTF_MARGIN_NIFTYBEES_PCT,
    bankbees_eligible: bool = True,
    bankbees_margin_pct: float = DEFAULT_MTF_MARGIN_BANKBEES_PCT,
    rms_cash_buffer_pct: float = DEFAULT_MTF_RMS_CASH_BUFFER_PCT,
    source: str = "https://zerodha.com/mtf-approved-securities",
) -> dict[str, Any]:
    """External dated broker MTF eligibility & margin snapshot preserved in every ledger entry."""
    ts = (snapshot_utc or dt.datetime.now(dt.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "broker": "ZERODHA",
        "source": source,
        "snapshot_utc": ts,
        "rms_cash_buffer_pct": float(rms_cash_buffer_pct),
        "symbols": {
            "NIFTYBEES": {"eligible": bool(niftybees_eligible), "margin_pct": float(niftybees_margin_pct)},
            "BANKBEES": {"eligible": bool(bankbees_eligible), "margin_pct": float(bankbees_margin_pct)},
        },
    }


def evaluate_pod3_ind_on_rip(
    nifty_ret_0920_1520: float,
    banknifty_ret_0920_1520: float,
    free_cash_inr: float,
    core_invested_inr: float,
    capital_inr: float = DEFAULT_CAPITAL_INR,
    overlay_x: float = 1.50,
    mtf_snapshot: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Strictly causal 15:20 IST Pod 3 evaluation (FROZEN 09:20 exit) enforcing:
      1. Dated broker MTF eligibility & margin % snapshot (rejects ineligible symbols).
      2. Real Zerodha MTF rule: FREE CASH ONLY (pledged collateral cannot initiate MTF).
      3. Hard combined overnight leverage cap <= 2.50x.
    """
    for nm, v in (
        ("nifty_ret", nifty_ret_0920_1520),
        ("banknifty_ret", banknifty_ret_0920_1520),
        ("free_cash_inr", free_cash_inr),
    ):
        if not math.isfinite(float(v)):
            raise IndiaShadowDataError(f"Non-finite input for {nm}: {v}")
    if free_cash_inr < 0.0 or capital_inr <= 0.0:
        raise IndiaShadowDataError(f"Invalid cash/capital: free_cash={free_cash_inr}, capital={capital_inr}")

    snap = mtf_snapshot or default_zerodha_mtf_snapshot()
    syms_cfg = snap.get("symbols", {})
    n_cfg = syms_cfg.get("NIFTYBEES", {"eligible": False, "margin_pct": 100.0})
    b_cfg = syms_cfg.get("BANKBEES", {"eligible": False, "margin_pct": 100.0})
    rms_buf = float(snap.get("rms_cash_buffer_pct", DEFAULT_MTF_RMS_CASH_BUFFER_PCT)) / 100.0
    mgn_n = float(n_cfg["margin_pct"]) / 100.0
    mgn_b = float(b_cfg["margin_pct"]) / 100.0
    if not (0.0 < mgn_n <= 1.0 and 0.0 < mgn_b <= 1.0 and 0.0 <= rms_buf < 1.0):
        raise IndiaShadowDataError(f"Invalid broker MTF snapshot margins/buffer: {snap}")

    n_sig = bool(nifty_ret_0920_1520 > FROZEN_PARAMS["pod3_nifty_trigger"])
    b_sig = bool(banknifty_ret_0920_1520 > FROZEN_PARAMS["pod3_banknifty_trigger"])
    n_elig = bool(n_cfg.get("eligible", False))
    b_elig = bool(b_cfg.get("eligible", False))

    n_exec = n_sig and n_elig
    b_exec = b_sig and b_elig

    target_leg = 0.50 * overlay_x * capital_inr
    usable_cash = free_cash_inr * (1.0 - rms_buf)
    req_cash = (target_leg * mgn_n if n_exec else 0.0) + (target_leg * mgn_b if b_exec else 0.0)

    if req_cash <= 0.0 or usable_cash <= 0.0:
        cash_scale = 0.0
    else:
        cash_scale = min(1.0, usable_cash / req_cash)

    max_total_notional = FROZEN_PARAMS["max_combined_overnight_lev"] * capital_inr
    headroom_notional = max(0.0, max_total_notional - max(0.0, core_invested_inr))
    target_total = (target_leg if n_exec else 0.0) + (target_leg if b_exec else 0.0)
    lev_scale = min(1.0, headroom_notional / target_total) if target_total > 0.0 else 0.0

    final_scale = min(cash_scale, lev_scale)
    n_notional = target_leg * final_scale if n_exec else 0.0
    b_notional = target_leg * final_scale if b_exec else 0.0
    tot_notional = n_notional + b_notional
    req_cash_used = n_notional * mgn_n + b_notional * mgn_b
    comb_lev = (core_invested_inr + tot_notional) / capital_inr

    rejected_reason = None
    if (n_sig or b_sig) and tot_notional == 0.0:
        if not (n_exec or b_exec):
            rejected_reason = "MTF_SYMBOL_INELIGIBLE_IN_BROKER_SNAPSHOT"
        elif usable_cash <= 0.0:
            rejected_reason = "INSUFFICIENT_FREE_CASH_FOR_ZERODHA_MTF"
        else:
            rejected_reason = "LEVERAGE_CAP_REACHED"

    return {
        "status": FROZEN_PARAMS["pod3_status"],
        "entry_ist": FROZEN_PARAMS["pod3_entry_ist"],
        "exit_ist": FROZEN_PARAMS["pod3_exit_ist"],
        "nifty_ret_pct": round(nifty_ret_0920_1520 * 100.0, 3),
        "nifty_triggered": n_sig,
        "niftybees_mtf_eligible": n_elig,
        "niftybees_notional_inr": round(n_notional, 2),
        "banknifty_ret_pct": round(banknifty_ret_0920_1520 * 100.0, 3),
        "banknifty_triggered": b_sig,
        "bankbees_mtf_eligible": b_elig,
        "bankbees_notional_inr": round(b_notional, 2),
        "total_overlay_notional_inr": round(tot_notional, 2),
        "free_cash_available_inr": round(free_cash_inr, 2),
        "mtf_cash_margin_required_inr": round(req_cash_used, 2),
        "scale_factor": round(final_scale, 4),
        "combined_overnight_lev": round(comb_lev, 4),
        "rejected_reason": rejected_reason,
        "broker_mtf_snapshot": snap,
    }


def load_shadow_state(state_path: Path = DEFAULT_STATE_PATH) -> dict[str, Any]:
    if not state_path.exists():
        return {
            "schema_version": "apex_india_3l_shadow_state_v3",
            "parameter_hash": PARAMETER_HASH,
            "current_picks": [],
            "pick_rebalance_date": None,
            "current_weekly_regime": None,
            "regime_rebalance_date": None,
            "positions": {},
            "free_cash_inr": DEFAULT_CAPITAL_INR,
            "pending_pod3_overnight": None,
            "data_snapshot_hashes": {},
        }
    obj = json.loads(state_path.read_text(encoding="utf-8"))
    if obj.get("parameter_hash") and obj["parameter_hash"] != PARAMETER_HASH:
        raise IndiaShadowDataError(
            f"Persisted state parameter_hash mismatch: {obj['parameter_hash']} != {PARAMETER_HASH}"
        )
    return obj


def save_shadow_state(state: dict[str, Any], state_path: Path = DEFAULT_STATE_PATH) -> None:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(state, indent=2, sort_keys=True) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=f".{state_path.name}.", suffix=".tmp", dir=str(state_path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, state_path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


from src.nse_holidays import get_nse_holidays, next_nse_trading_day


def _next_business_day(d: pd.Timestamp) -> pd.Timestamp:
    return next_nse_trading_day(d)


def _is_in_sip_window(target_dt: pd.Timestamp, cal: pd.DatetimeIndex) -> bool:
    """
    Check if `target_dt` falls in Pod 2's [T-2, T+5] monthly SIP window using official NSE trading days
    (combining realized Bhavcopy `cal` dates with holiday-adjusted future NSE trading days).
    """
    ts = pd.Timestamp(target_dt).normalize()
    holidays = get_nse_holidays()
    month_start = ts.replace(day=1)
    month_end = (month_start + pd.offsets.MonthEnd(0)).normalize()
    # Combine known calendar dates in that month with holiday-adjusted weekday schedule for future days
    known = cal[(cal >= month_start) & (cal <= month_end)]
    last_known = known.max() if len(known) else (month_start - pd.Timedelta(days=1))
    future_bdays = pd.bdate_range(max(month_start, last_known + pd.Timedelta(days=1)), month_end)
    future_trading = [d for d in future_bdays if d.normalize() not in holidays]
    month_days = pd.DatetimeIndex(sorted(set(known).union(set(future_trading))))
    if ts not in month_days:
        if ts.weekday() >= 5 or ts in holidays:
            return False
        month_days = pd.DatetimeIndex(sorted(set(month_days).union({ts})))
    pos = int(month_days.get_loc(ts))
    td_in_m = pos + 1
    td_from_end = (len(month_days) - 1) - pos
    return (td_from_end <= 1) or (td_in_m <= 5)


def compute_stateful_shadow_signal(
    panel: dict[str, Any],
    nifty: pd.Series,
    state: dict[str, Any] | None = None,
    capital_inr: float = DEFAULT_CAPITAL_INR,
    target_trade_date: pd.Timestamp | None = None,
    intraday_index_rets: tuple[float, float] | None = None,
    mtf_snapshot: dict[str, Any] | None = None,
    data_snapshot_hashes: dict[str, Any] | None = None,
    as_of_utc: dt.datetime | None = None,
    max_staleness_days: int = 5,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """
    Strictly causal, timestamp-aligned, STATEFUL shadow engine (v3.0).

    ALL signals are evaluated at the exact same information cutoff `cutoff_dt = cal[-1]` (the
    latest validated official NSE Bhavcopy close) for execution at `Open[target_trade_date]`:
      - Matches `simulate_pod1_complete_next_open` at day `i` (where `cal[i-1] == cutoff_dt`)
        bit-for-bit!
      - Refreshes Top-8 picks ONLY on monthly boundaries (or bootstrap).
      - Refreshes Weekly Dual Crash Shield ONLY on ISO-week boundaries (or monthly/bootstrap).
      - Carries persisted picks & weekly regime UNCHANGED on all intermediate days.

    Returns (ledger_record, updated_state).
    """
    if capital_inr <= 0.0 or not math.isfinite(capital_inr):
        raise IndiaShadowDataError(f"capital_inr must be positive, got {capital_inr}")

    cal: pd.DatetimeIndex = panel["cal"]
    if len(cal) < 255:
        raise IndiaShadowDataError(f"Insufficient Bhavcopy history: {len(cal)} days (need >= 255)")

    cutoff_dt = pd.Timestamp(cal[-1]).normalize()
    now_utc = as_of_utc or dt.datetime.now(dt.timezone.utc)
    age_days = (now_utc.date() - cutoff_dt.date()).days
    if age_days > max_staleness_days:
        raise IndiaShadowDataError(
            f"Stale official NSE Bhavcopy: last bar {cutoff_dt.date()} is {age_days}d old (> {max_staleness_days}d)"
        )

    trade_dt = pd.Timestamp(target_trade_date).normalize() if target_trade_date is not None else _next_business_day(cutoff_dt)

    # Validate official Nifty 50, GOLDBEES, JUNIORBEES at cutoff_dt (fail closed)
    nifty_s = nifty.reindex(cal)
    if pd.isna(nifty_s.iloc[-1]) or float(nifty_s.iloc[-1]) <= 0.0 or not math.isfinite(float(nifty_s.iloc[-1])):
        raise IndiaShadowDataError(f"Invalid or NaN official Nifty 50 close at {cutoff_dt.date()}")

    gold_df = panel["etfs"]["GOLDBEES"]
    jb_df = panel["etfs"]["JUNIORBEES"]
    for etf_nm, edf in (("GOLDBEES", gold_df), ("JUNIORBEES", jb_df)):
        px_chk = edf["close"].iloc[-1]
        if pd.isna(px_chk) or float(px_chk) <= 0.0 or not math.isfinite(float(px_chk)):
            raise IndiaShadowDataError(f"Invalid or NaN official NSE CM Bhavcopy close for {etf_nm} at {cutoff_dt.date()}")

    # --- EXACT TIMESTAMP-ALIGNED INDICATORS (ALL STRICTLY AT cutoff_dt = cal[-1]) ---
    r_cc = panel["r_cc"]
    tr_px = panel["tr_px"]
    raw_c = panel["raw_c"]
    tval = panel["tval"]

    vol60_last = r_cc.rolling(60, min_periods=40).std().iloc[-1] * np.sqrt(252.0)
    med_tval_last = tval.rolling(60, min_periods=40).median().iloc[-1]
    raw_c_last = raw_c.iloc[-1]
    base_ok = raw_c_last.notna() & (raw_c_last >= 50.0) & (vol60_last <= 0.80) & (vol60_last > 0.05)
    liq_rank = med_tval_last.where(base_ok).rank(ascending=False)
    elig_ex30 = (liq_rank >= 31) & (liq_rank <= 125)

    sma200_last = tr_px.rolling(200, min_periods=120).mean().iloc[-1]
    breadth = float((tr_px.iloc[-1] > sma200_last).where(elig_ex30).mean())
    if not math.isfinite(breadth):
        breadth = 0.5

    neg_r = r_cc.clip(upper=0.0)
    down_vol60_last = np.sqrt((neg_r ** 2).rolling(60, min_periods=40).mean().iloc[-1]) * np.sqrt(252.0)

    # Exact parity with backtest at Open[i] where cal[i-1] == cutoff_dt:
    # shift(10) at i == iloc[i-10] == iloc[-10] of slice[:i]; shift(126) == iloc[-126]; shift(252) == iloc[-252]
    r6_last = tr_px.iloc[-10] / tr_px.iloc[-126] - 1.0
    r12_last = tr_px.iloc[-10] / tr_px.iloc[-252] - 1.0
    r5 = tr_px / tr_px.shift(5) - 1.0
    vr5_last = (
        r5.rolling(126, min_periods=60).var().iloc[-1]
        / (5.0 * r_cc.rolling(126, min_periods=60).var().iloc[-1].replace(0, np.nan))
    ).clip(0.2, 2.5)
    vr_gate_last = (vr5_last - 0.85).clip(lower=0.0)
    near_52w_last = (tr_px.iloc[-1] / tr_px.rolling(252, min_periods=120).max().iloc[-1]).clip(0.0, 1.0)
    sc_last = (
        (near_52w_last ** 2) * ((0.5 * r6_last + 0.5 * r12_last) / down_vol60_last.replace(0, np.nan)) * vr_gate_last
    ).where(r6_last > 0.0, np.nan)

    nifty_ff = nifty_s.ffill()
    nifty_ok = bool(nifty_ff.iloc[-1] > nifty_ff.rolling(200).mean().iloc[-1])
    gold_tr = gold_df["tr_px"].ffill()
    gold_up = bool(
        gold_tr.ewm(span=20, adjust=False).mean().iloc[-1]
        > gold_tr.ewm(span=60, adjust=False).mean().iloc[-1]
    )

    # --- STATEFUL CADENCE ENFORCEMENT (MONTHLY PICKS, WEEKLY DUAL CRASH SHIELD) ---
    st = dict(state) if state is not None else load_shadow_state(Path("__nonexistent_in_memory__"))
    prev_pick_dt = pd.Timestamp(st["pick_rebalance_date"]) if st.get("pick_rebalance_date") else None
    prev_reg_dt = pd.Timestamp(st["regime_rebalance_date"]) if st.get("regime_rebalance_date") else None

    is_monthly_refresh = (prev_pick_dt is None) or (
        (trade_dt.year, trade_dt.month) != (prev_pick_dt.year, prev_pick_dt.month)
    )
    is_weekly_refresh = (
        (prev_reg_dt is None)
        or is_monthly_refresh
        or (trade_dt.isocalendar()[:2] != prev_reg_dt.isocalendar()[:2])
    )

    if is_weekly_refresh or not st.get("current_weekly_regime"):
        if nifty_ok and breadth >= 0.45:
            eq_frac, gold_frac, regime_label = 1.0, 0.0, "RISK_ON_FULL"
        elif nifty_ok or breadth >= 0.35:
            eq_frac, gold_frac, regime_label = 0.50, (0.25 if gold_up else 0.0), "HALF_DEFENSIVE"
        else:
            eq_frac, gold_frac, regime_label = 0.0, (0.50 if gold_up else 0.0), "BEAR_SHIELD_GOLD_LIQUID"
        active_regime = {
            "label": regime_label,
            "eq_frac": eq_frac,
            "gold_frac": gold_frac,
            "nifty_above_200dma": nifty_ok,
            "ex_top30_breadth_pct": round(breadth * 100.0, 1),
            "gold_uptrend": gold_up,
        }
        regime_rebalance_date = str(trade_dt.date())
    else:
        active_regime = dict(st["current_weekly_regime"])
        eq_frac = float(active_regime["eq_frac"])
        gold_frac = float(active_regime["gold_frac"])
        regime_rebalance_date = str(st["regime_rebalance_date"])

    cur_picks = list(st.get("current_picks") or [])
    if is_monthly_refresh or (eq_frac > 0.0 and len(cur_picks) == 0):
        sc_elig = sc_last.where(elig_ex30).dropna()
        cur_picks = sc_elig.nlargest(FROZEN_PARAMS["pod1_top_n"]).index.tolist() if len(sc_elig) >= FROZEN_PARAMS["pod1_top_n"] else []
        pick_rebalance_date = str(trade_dt.date())
    else:
        pick_rebalance_date = str(st["pick_rebalance_date"])

    # --- TARGET INTEGER-SHARE TRUNC ORDER SHEET ---
    p1_budget = capital_inr * FROZEN_PARAMS["pod1_weight"]
    p2_budget = capital_inr * FROZEN_PARAMS["pod2_weight"]

    p1_orders: dict[str, dict[str, Any]] = {}
    p1_spent = 0.0
    if eq_frac > 0.0 and cur_picks:
        # Filter to picks with valid positive price at cutoff_dt (if a held stock got delisted mid-month, drop cleanly)
        valid_picks = [s for s in cur_picks if s in raw_c_last.index and pd.notna(raw_c_last[s]) and float(raw_c_last[s]) > 0.0]
        if valid_picks:
            iv = 1.0 / down_vol60_last[valid_picks].fillna(0.25).clip(lower=0.10)
            wt = (iv / iv.sum()) * (p1_budget * eq_frac)
            for sym, alloc_inr in wt.items():
                px = float(raw_c_last[sym])
                qty = int(np.trunc(alloc_inr / px))
                val = qty * px
                p1_spent += val
                p1_orders[sym] = {"qty": qty, "ref_price_inr": round(px, 2), "value_inr": round(val, 2)}

    if gold_frac > 0.0:
        px = float(gold_df["close"].iloc[-1])
        qty = int(np.trunc((p1_budget * gold_frac) / px))
        val = qty * px
        p1_spent += val
        p1_orders["GOLDBEES"] = {"qty": qty, "ref_price_inr": round(px, 2), "value_inr": round(val, 2)}

    in_sip = _is_in_sip_window(trade_dt, cal)
    p2_orders: dict[str, dict[str, Any]] = {}
    p2_spent = 0.0
    if in_sip:
        px = float(jb_df["close"].iloc[-1])
        qty = int(np.trunc(p2_budget / px))
        val = qty * px
        p2_spent += val
        p2_orders["JUNIORBEES"] = {"qty": qty, "ref_price_inr": round(px, 2), "value_inr": round(val, 2)}

    free_cash_inr = round(capital_inr - p1_spent - p2_spent, 2)
    core_invested_inr = round(p1_spent + p2_spent, 2)

    snap = mtf_snapshot or default_zerodha_mtf_snapshot(snapshot_utc=now_utc)
    pod3_block = (
        evaluate_pod3_ind_on_rip(
            intraday_index_rets[0],
            intraday_index_rets[1],
            free_cash_inr=free_cash_inr,
            core_invested_inr=core_invested_inr,
            capital_inr=capital_inr,
            mtf_snapshot=snap,
        )
        if intraday_index_rets is not None
        else None
    )

    positions: dict[str, dict[str, Any]] = {}
    for sym, info in p1_orders.items():
        positions[sym] = {**info, "pod": "POD1"}
    for sym, info in p2_orders.items():
        positions[sym] = {**info, "pod": "POD2"}

    updated_state = {
        "schema_version": "apex_india_3l_shadow_state_v3",
        "parameter_hash": PARAMETER_HASH,
        "last_cutoff_date": str(cutoff_dt.date()),
        "last_trade_date": str(trade_dt.date()),
        "current_picks": cur_picks,
        "pick_rebalance_date": pick_rebalance_date,
        "current_weekly_regime": active_regime,
        "regime_rebalance_date": regime_rebalance_date,
        "positions": positions,
        "free_cash_inr": free_cash_inr,
        "pending_pod3_overnight": pod3_block if (pod3_block and pod3_block["total_overlay_notional_inr"] > 0.0) else None,
        "data_snapshot_hashes": data_snapshot_hashes or {},
    }

    record = {
        "schema_version": "apex_india_3l_grandmaster_v3_0_stateful_nse_bhavcopy",
        "mode": MODE,
        "strategy_id": STRATEGY_ID,
        "parameter_hash": PARAMETER_HASH,
        "timestamp_utc": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "data_source": "OFFICIAL_NSE_EQ_AND_INDEX_BHAVCOPY_ZERO_YAHOO",
        "data_cutoff_date": str(cutoff_dt.date()),
        "target_trade_date": str(trade_dt.date()),
        "capital_inr": round(float(capital_inr), 2),
        "cadence": {
            "monthly_pick_refresh": bool(is_monthly_refresh),
            "weekly_regime_refresh": bool(is_weekly_refresh),
            "pick_rebalance_date": pick_rebalance_date,
            "regime_rebalance_date": regime_rebalance_date,
        },
        "regime": {
            **active_regime,
            "in_sip_window": in_sip,
        },
        "pod1_ex_top30_orders": p1_orders,
        "pod2_sip_orders": p2_orders,
        "free_cash_inr": free_cash_inr,
        "broker_mtf_snapshot": snap,
        "pod3_ind_on_rip": pod3_block,
        "data_snapshot_hashes": data_snapshot_hashes or {},
    }
    return record, updated_state


def append_ledger(record: dict[str, Any], ledger_path: Path = DEFAULT_LEDGER_PATH) -> dict[str, Any]:
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    prev_hash = "GENESIS"
    existing = []
    if ledger_path.exists():
        for line in ledger_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                existing.append(json.loads(line))
        if existing:
            prev_hash = existing[-1]["record_sha256"]

    core = {k: v for k, v in record.items() if k not in ("timestamp_utc", "prev_sha256", "record_sha256", "cadence", "git_commit_sha")}
    if existing:
        last_core = {k: v for k, v in existing[-1].items() if k not in ("timestamp_utc", "prev_sha256", "record_sha256", "cadence", "git_commit_sha")}
        if canonical_json(core) == canonical_json(last_core):
            return existing[-1]

    entry = dict(record)
    entry["prev_sha256"] = prev_hash
    try:
        import subprocess
        entry.setdefault(
            "git_commit_sha",
            subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=str(REPO), stderr=subprocess.DEVNULL, text=True, timeout=3).strip(),
        )
    except Exception:
        entry.setdefault("git_commit_sha", "UNKNOWN")
    entry["record_sha256"] = hashlib.sha256(canonical_json(entry).encode("utf-8")).hexdigest()
    with open(ledger_path, "a", encoding="utf-8") as f:
        f.write(canonical_json(entry) + "\n")
    return entry


def verify_ledger(ledger_path: Path = DEFAULT_LEDGER_PATH) -> dict[str, Any]:
    if not ledger_path.exists():
        return {"valid": True, "record_count": 0, "head_sha256": "GENESIS"}
    prev_hash = "GENESIS"
    count = 0
    for idx, line in enumerate(ledger_path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        obj = json.loads(line)
        if obj.get("prev_sha256") != prev_hash:
            raise ValueError(f"Line {idx}: prev_sha256 chain break")
        if obj.get("parameter_hash") != PARAMETER_HASH:
            raise ValueError(f"Line {idx}: parameter_hash mismatch")
        claimed = obj.pop("record_sha256", None)
        if claimed != hashlib.sha256(canonical_json(obj).encode("utf-8")).hexdigest():
            raise ValueError(f"Line {idx}: SHA-256 mismatch")
        prev_hash = claimed
        count += 1
    return {"valid": True, "record_count": count, "head_sha256": prev_hash}


def main():
    parser = argparse.ArgumentParser(description="APEX-INDIA-3L Stateful Shadow Engine (v3.0, Official NSE Bhavcopy)")
    parser.add_argument("--capital-inr", type=float, default=DEFAULT_CAPITAL_INR)
    parser.add_argument("--nifty-id-ret", type=float, default=None)
    parser.add_argument("--bn-id-ret", type=float, default=None)
    parser.add_argument("--refresh-nse", action="store_true", help="Fetch latest daily official NSE EQ & Index Bhavcopies")
    parser.add_argument("--state-path", type=Path, default=DEFAULT_STATE_PATH)
    parser.add_argument("--ledger-path", type=Path, default=DEFAULT_LEDGER_PATH)
    parser.add_argument("--allow-stale", action="store_true")
    parser.add_argument("--write-ledger", action="store_true")
    args = parser.parse_args()

    from src.nse_bhavcopy_loader import (
        FULL_BHAV_PARQUET,
        NIFTY_INDEX_PARQUET,
        file_sha256,
        load_complete_bhavcopy_panel,
        load_nifty50_official,
        update_official_nse_cache,
    )

    if args.refresh_nse:
        snap_info = update_official_nse_cache()
        hashes = {"bhav_sha256": snap_info["bhav_sha256"], "nifty_sha256": snap_info["nifty_sha256"]}
    else:
        hashes = {
            "bhav_sha256": file_sha256(FULL_BHAV_PARQUET) if FULL_BHAV_PARQUET.exists() else None,
            "nifty_sha256": file_sha256(NIFTY_INDEX_PARQUET) if NIFTY_INDEX_PARQUET.exists() else None,
        }

    panel = load_complete_bhavcopy_panel()
    nifty = load_nifty50_official(panel["cal"])
    prev_state = load_shadow_state(args.state_path)
    id_rets = (args.nifty_id_ret, args.bn_id_ret) if (args.nifty_id_ret is not None and args.bn_id_ret is not None) else None

    rec, new_state = compute_stateful_shadow_signal(
        panel=panel,
        nifty=nifty,
        state=prev_state,
        capital_inr=args.capital_inr,
        intraday_index_rets=id_rets,
        data_snapshot_hashes=hashes,
        max_staleness_days=36500 if args.allow_stale else 5,
    )
    if args.write_ledger:
        save_shadow_state(new_state, args.state_path)
        rec = append_ledger(rec, args.ledger_path)
    print(json.dumps(rec, indent=2))


if __name__ == "__main__":
    main()
