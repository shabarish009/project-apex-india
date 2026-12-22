"""
Project APEX-India — Hardened Prospective Shadow Engine & SHA-256 Evidence Ledger (Post-Audit v2.1).

Audit Status (Independent Adversarial Review):
  - Pod 1 (70%): HOLD pending full 2015-2026 official NSE Bhavcopy security-master reconstruction.
                 NEXT_OPEN execution + ₹15.93 DP charges + 0.00e+00 causality verified.
  - Pod 2 (30%): PROVISIONAL PASS (P4_SIP_CALENDAR [T-2, T+5] JUNIORBEES / Free Cash).
  - Pod 3 (Overlay): RESEARCH-ONLY / PROSPECTIVE FREEZE (in-sample reversal discovery; zero further tuning;
                     enforces real Zerodha FREE-CASH MTF margins: 20.0% NIFTYBEES, 26.5% BANKBEES).

Governance:
- STRICT PROSPECTIVE SHADOW / PAPER ONLY — ZERO LIVE ORDER PLACEMENT.
- ZERO hardcoded broker credentials or PII.
- Hard fail-closed guards: stale data (>5d), NaN/non-positive prices, real Zerodha free-cash MTF check,
  and enforced <= 2.50x combined overnight leverage ceiling.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import math
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parent.parent
DEFAULT_LEDGER_PATH = REPO / "results" / "apex_india_3l_prospective_ledger.jsonl"

STRATEGY_ID = "APEX_INDIA_3L_GRANDMASTER_TOP8_70P1_30P2_150P3_AUDITED"
MODE = "PROSPECTIVE_SHADOW_ONLY_ZERO_LIVE_ORDERS"
DEFAULT_CAPITAL_INR = 300_000.0
MTF_MARGIN_NIFTYBEES = 0.20
MTF_MARGIN_BANKBEES = 0.265
MTF_RMS_CASH_BUFFER = 0.10  # Keep 10% of free cash untouched as RMS buffer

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
    "pod1_shield_cadence": "WEEKLY_DUAL_NIFTY200_AND_BREADTH45",
    "pod2_weight": 0.30,
    "pod2_sip_window": "T-2_to_T+5",
    "pod3_status": "RESEARCH_ONLY_PROSPECTIVE_FREEZE",
    "pod3_overlay_notional_x": 1.50,
    "pod3_nifty_trigger": 0.0075,
    "pod3_banknifty_trigger": 0.0100,
    "pod3_mtf_margin_niftybees": MTF_MARGIN_NIFTYBEES,
    "pod3_mtf_margin_bankbees": MTF_MARGIN_BANKBEES,
    "pod3_entry_ist": "15:20",
    "pod3_exit_ist": "09:20",
    "max_combined_overnight_lev": 2.50,
    "sizing_mode": "TRUNC",
}


class IndiaShadowDataError(RuntimeError):
    """Fail-closed exception raised on stale, NaN, or non-positive market data."""


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


PARAMETER_HASH = hashlib.sha256(canonical_json(FROZEN_PARAMS).encode("utf-8")).hexdigest()


def evaluate_pod3_ind_on_rip(
    nifty_ret_0920_1520: float,
    banknifty_ret_0920_1520: float,
    free_cash_inr: float,
    core_invested_inr: float,
    capital_inr: float = DEFAULT_CAPITAL_INR,
    overlay_x: float = 1.50,
) -> dict[str, Any]:
    """
    Strictly causal 15:20 IST Pod 3 evaluation enforcing:
      1. Real Zerodha MTF rule: FREE CASH ONLY (20.0% NIFTYBEES, 26.5% BANKBEES, 10% RMS buffer).
         Pledged equity / LIQUIDBEES collateral CANNOT be used to initiate MTF.
      2. Hard combined overnight leverage cap <= 2.50x.
    """
    for nm, v in (("nifty_ret", nifty_ret_0920_1520), ("banknifty_ret", banknifty_ret_0920_1520), ("free_cash_inr", free_cash_inr)):
        if not math.isfinite(float(v)):
            raise IndiaShadowDataError(f"Non-finite input for {nm}: {v}")
    if free_cash_inr < 0.0 or capital_inr <= 0.0:
        raise IndiaShadowDataError(f"Invalid cash/capital: free_cash={free_cash_inr}, capital={capital_inr}")

    n_trig = bool(nifty_ret_0920_1520 > FROZEN_PARAMS["pod3_nifty_trigger"])
    b_trig = bool(banknifty_ret_0920_1520 > FROZEN_PARAMS["pod3_banknifty_trigger"])
    target_leg = 0.50 * overlay_x * capital_inr

    usable_cash = free_cash_inr * (1.0 - MTF_RMS_CASH_BUFFER)
    req_cash = (target_leg * MTF_MARGIN_NIFTYBEES if n_trig else 0.0) + (target_leg * MTF_MARGIN_BANKBEES if b_trig else 0.0)

    # 1. Enforce FREE CASH MTF feasibility
    if req_cash <= 0.0 or usable_cash <= 0.0:
        cash_scale = 0.0
    else:
        cash_scale = min(1.0, usable_cash / req_cash)

    # 2. Enforce hard <= 2.50x combined overnight leverage cap
    max_total_notional = FROZEN_PARAMS["max_combined_overnight_lev"] * capital_inr
    headroom_notional = max(0.0, max_total_notional - max(0.0, core_invested_inr))
    target_total = (target_leg if n_trig else 0.0) + (target_leg if b_trig else 0.0)
    lev_scale = min(1.0, headroom_notional / target_total) if target_total > 0.0 else 0.0

    final_scale = min(cash_scale, lev_scale)
    n_notional = target_leg * final_scale if n_trig else 0.0
    b_notional = target_leg * final_scale if b_trig else 0.0
    tot_notional = n_notional + b_notional
    req_cash_used = n_notional * MTF_MARGIN_NIFTYBEES + b_notional * MTF_MARGIN_BANKBEES
    comb_lev = (core_invested_inr + tot_notional) / capital_inr

    rejected_reason = None
    if (n_trig or b_trig) and tot_notional == 0.0:
        rejected_reason = "INSUFFICIENT_FREE_CASH_FOR_ZERODHA_MTF" if usable_cash <= 0.0 else "LEVERAGE_CAP_REACHED"

    return {
        "status": FROZEN_PARAMS["pod3_status"],
        "entry_ist": FROZEN_PARAMS["pod3_entry_ist"],
        "exit_ist": FROZEN_PARAMS["pod3_exit_ist"],
        "nifty_ret_pct": round(nifty_ret_0920_1520 * 100.0, 3),
        "nifty_triggered": n_trig,
        "niftybees_notional_inr": round(n_notional, 2),
        "banknifty_ret_pct": round(banknifty_ret_0920_1520 * 100.0, 3),
        "banknifty_triggered": b_trig,
        "bankbees_notional_inr": round(b_notional, 2),
        "total_overlay_notional_inr": round(tot_notional, 2),
        "free_cash_available_inr": round(free_cash_inr, 2),
        "mtf_cash_margin_required_inr": round(req_cash_used, 2),
        "scale_factor": round(final_scale, 4),
        "combined_overnight_lev": round(comb_lev, 4),
        "rejected_reason": rejected_reason,
    }


def compute_apex_india_3l_signal(
    macro: pd.DataFrame,
    stk_c: pd.DataFrame,
    stk_v: pd.DataFrame,
    capital_inr: float = DEFAULT_CAPITAL_INR,
    intraday_index_rets: tuple[float, float] | None = None,
    as_of_utc: dt.datetime | None = None,
    max_staleness_days: int = 5,
) -> dict[str, Any]:
    """Strictly causal signal + exact integer-share TRUNC order sheet with fail-closed data/cash/leverage guards."""
    if capital_inr <= 0.0 or not math.isfinite(capital_inr):
        raise IndiaShadowDataError(f"capital_inr must be positive, got {capital_inr}")
    for col in ("NIFTY", "GOLDBEES", "JUNIORBEES"):
        if col not in macro.columns or macro[col].iloc[-1] <= 0.0 or not math.isfinite(float(macro[col].iloc[-1])):
            raise IndiaShadowDataError(f"Invalid or NaN macro price in {col}")

    now_utc = as_of_utc or dt.datetime.now(dt.timezone.utc)
    idx = macro.index
    last_dt = pd.Timestamp(idx[-1])
    age_days = (now_utc.date() - last_dt.date()).days
    if age_days > max_staleness_days:
        raise IndiaShadowDataError(f"Stale market data: last bar {last_dt.date()} is {age_days}d old (> {max_staleness_days}d)")

    rets = stk_c.pct_change().fillna(0.0)
    vol60 = rets.rolling(60).std().shift(1) * np.sqrt(252.0)
    turnover = (stk_c * stk_v).rolling(60).median().shift(1)
    base_ok = (stk_c.shift(1) >= 50.0) & (vol60 <= 0.80) & (vol60 > 0.05)
    liq_rank = turnover.where(base_ok).rank(axis=1, ascending=False)
    elig_ex30 = (liq_rank >= 31) & (liq_rank <= 125)

    stk_above_200 = (stk_c.shift(1) > stk_c.rolling(200).mean().shift(1))
    breadth = float(stk_above_200.where(elig_ex30).mean(axis=1).iloc[-1])

    neg_rets = rets.clip(upper=0.0)
    down_vol60 = np.sqrt((neg_rets ** 2).rolling(60).mean()).shift(1) * np.sqrt(252.0)
    r6 = (stk_c.shift(10) / stk_c.shift(126) - 1.0)
    r12 = (stk_c.shift(10) / stk_c.shift(252) - 1.0)
    r5 = stk_c.pct_change(5).fillna(0.0)
    vr5 = (r5.rolling(126).var().shift(1) / (5.0 * rets.rolling(126).var().shift(1).replace(0, np.nan))).clip(0.2, 2.5)
    vr_gate = (vr5 - 0.85).clip(lower=0.0)
    near_52w = (stk_c.shift(1) / stk_c.rolling(252).max().shift(1)).clip(0.0, 1.0)
    sc_master = ((near_52w ** 2) * ((0.5 * r6 + 0.5 * r12) / down_vol60.replace(0, np.nan)) * vr_gate).where(r6 > 0.0, np.nan)

    nifty = macro["NIFTY"]
    nifty_ok = bool(nifty.iloc[-1] > nifty.rolling(200).mean().iloc[-1])
    gold_up = bool(macro["GOLDBEES"].ewm(span=20, adjust=False).mean().iloc[-1] > macro["GOLDBEES"].ewm(span=60, adjust=False).mean().iloc[-1])

    if nifty_ok and breadth >= 0.45:
        eq_frac, gold_frac, regime_label = 1.0, 0.0, "RISK_ON_FULL"
    elif nifty_ok or breadth >= 0.35:
        eq_frac, gold_frac, regime_label = 0.50, (0.25 if gold_up else 0.0), "HALF_DEFENSIVE"
    else:
        eq_frac, gold_frac, regime_label = 0.0, (0.50 if gold_up else 0.0), "BEAR_SHIELD_GOLD_LIQUID"

    p1_budget = capital_inr * FROZEN_PARAMS["pod1_weight"]
    p2_budget = capital_inr * FROZEN_PARAMS["pod2_weight"]

    p1_orders = {}
    p1_spent = 0.0
    if eq_frac > 0.0:
        sc = sc_master.iloc[-1].where(elig_ex30.iloc[-1]).dropna()
        top = sc.nlargest(FROZEN_PARAMS["pod1_top_n"]).index.tolist()
        if top:
            iv = 1.0 / down_vol60.loc[idx[-1], top].clip(lower=0.10)
            wt = (iv / iv.sum()) * (p1_budget * eq_frac)
            for sym, alloc_inr in wt.items():
                px = float(stk_c[sym].iloc[-1])
                if not math.isfinite(px) or px <= 0.0:
                    raise IndiaShadowDataError(f"Invalid price for {sym}: {px}")
                qty = int(np.trunc(alloc_inr / px))
                val = qty * px
                p1_spent += val
                p1_orders[sym] = {"qty": qty, "ref_price_inr": round(px, 2), "value_inr": round(val, 2)}

    if gold_frac > 0.0:
        px = float(macro["GOLDBEES"].iloc[-1])
        qty = int(np.trunc((p1_budget * gold_frac) / px))
        val = qty * px
        p1_spent += val
        p1_orders["GOLDBEES.NS"] = {"qty": qty, "ref_price_inr": round(px, 2), "value_inr": round(val, 2)}

    ym = idx.to_period("M")
    td_in_m = int((idx.to_series().groupby(ym).cumcount() + 1).iloc[-1])
    td_from_end = int(idx.to_series().groupby(ym).cumcount(ascending=False).iloc[-1])
    in_sip = (td_from_end <= 1) or (td_in_m <= 5)

    p2_orders = {}
    p2_spent = 0.0
    if in_sip:
        px = float(macro["JUNIORBEES"].iloc[-1])
        qty = int(np.trunc(p2_budget / px))
        val = qty * px
        p2_spent += val
        p2_orders["JUNIORBEES.NS"] = {"qty": qty, "ref_price_inr": round(px, 2), "value_inr": round(val, 2)}

    free_cash_inr = round(capital_inr - p1_spent - p2_spent, 2)
    core_invested_inr = round(p1_spent + p2_spent, 2)

    pod3_block = (
        evaluate_pod3_ind_on_rip(
            intraday_index_rets[0],
            intraday_index_rets[1],
            free_cash_inr=free_cash_inr,
            core_invested_inr=core_invested_inr,
            capital_inr=capital_inr,
        )
        if intraday_index_rets is not None
        else None
    )

    return {
        "schema_version": "apex_india_3l_grandmaster_v2_1_audited",
        "mode": MODE,
        "strategy_id": STRATEGY_ID,
        "parameter_hash": PARAMETER_HASH,
        "timestamp_utc": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "data_cutoff_date": str(last_dt.date()),
        "capital_inr": round(float(capital_inr), 2),
        "regime": {
            "label": regime_label,
            "nifty_above_200dma": nifty_ok,
            "ex_top30_breadth_pct": round(breadth * 100.0, 1),
            "gold_uptrend": gold_up,
            "in_sip_window": in_sip,
        },
        "pod1_ex_top30_orders": p1_orders,
        "pod2_sip_orders": p2_orders,
        "free_cash_inr": free_cash_inr,
        "pod3_ind_on_rip": pod3_block,
    }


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

    core = {k: v for k, v in record.items() if k not in ("timestamp_utc", "prev_sha256", "record_sha256")}
    if existing:
        last_core = {k: v for k, v in existing[-1].items() if k not in ("timestamp_utc", "prev_sha256", "record_sha256")}
        if canonical_json(core) == canonical_json(last_core):
            return existing[-1]

    entry = dict(record)
    entry["prev_sha256"] = prev_hash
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
    parser = argparse.ArgumentParser(description="APEX-INDIA-3L Hardened Shadow Engine (Post-Audit v2.1)")
    parser.add_argument("--capital-inr", type=float, default=DEFAULT_CAPITAL_INR)
    parser.add_argument("--nifty-id-ret", type=float, default=None)
    parser.add_argument("--bn-id-ret", type=float, default=None)
    parser.add_argument("--allow-stale", action="store_true")
    parser.add_argument("--write-ledger", action="store_true")
    args = parser.parse_args()

    from src.data_loader import download_and_cache
    from research.run_india_championship_round4_mathematical import load_dynamic_pool

    macro, _, _ = download_and_cache()
    stk_c, _, stk_v = load_dynamic_pool(macro.index)
    id_rets = (args.nifty_id_ret, args.bn_id_ret) if (args.nifty_id_ret is not None and args.bn_id_ret is not None) else None
    rec = compute_apex_india_3l_signal(
        macro, stk_c, stk_v,
        capital_inr=args.capital_inr,
        intraday_index_rets=id_rets,
        max_staleness_days=36500 if args.allow_stale else 5,
    )
    if args.write_ledger:
        rec = append_ledger(rec)
    print(json.dumps(rec, indent=2))


if __name__ == "__main__":
    main()
