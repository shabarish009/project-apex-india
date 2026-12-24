"""
Project APEX-India — CANONICAL 4-POD v5.0 AUDIT (Zero-Overfit Equity Arbitrage Idle-Cash Sweep).

Builds cleanly on Canonical 4-Pod v4.0 (zero edits to Frozen v3.0 or Canonical v4.0, zero signal edits):
  - 56% Pod 1 (Frozen Top-8 + Weekly Dual Crash Shield, NEXT_OPEN)
  - 24% Pod 2 (Canonical T-2 15:20 -> T+5 15:20 clean VWAP JUNIORBEES)
  - 20% Pod 4 (DIAG_5A Pure Domestic Gold-INR: GOLDBEES > SMA126 else cash, NEXT_CLOSE)
  - V5 Idle-Cash Sweep: Sweeps idle cash above `mtf_reserve_w` (0% in Core, 25% in Unified) into an
    Equity Arbitrage Mutual Fund (Direct Growth, e.g. Invesco/Mirae Arbitrage Fund) with:
      * Exact 0.005% mutual fund purchase stamp duty on buys
      * Exact FIFO lot-level 15-day 0.25% exit load on redemptions held < 15 calendar days
      * ₹5,000 minimum sweep rebalance threshold to avoid dust churn
      * ONE unified account-level historical-rate `IndiaFIFOTaxLedger(use_historical_rates=True)`
        across ALL 4 pods + Pod 3 lots + Arbitrage MF lots (Sec 111A STCG / Sec 112A LTCG for
        Equity Arbitrage MF; Sec 50AA slab rate for LIQUIDCASE control)
  - Zero Double-Counting in Unified (+ Pod 3 MTF):
      * Only liquid un-swept cash (`free_cash_w - actual_arb_w`) is passed as `free_cash_inr` to
        `evaluate_pod3_ind_on_rip`, enforcing Zerodha's strict Free-Cash-Only MTF margin rule.

Outputs:
  - results/india_canonical_4pod_v5_audit.csv
  - results/india_canonical_4pod_v5_daily_returns.csv
  - results/india_canonical_4pod_v5_yoy.csv
"""
from __future__ import annotations

import argparse
from collections import deque
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from src.apex_india_3l_shadow import DEFAULT_CAPITAL_INR, default_zerodha_mtf_snapshot, evaluate_pod3_ind_on_rip
from src.india_tax_ledger import IndiaFIFOTaxLedger, indian_fy
from src.nse_bhavcopy_loader import load_complete_bhavcopy_panel, load_nifty50_official
from research.run_apex_diagonal_round1 import (
    CORE_DAILY,
    DP_CHARGE_INR,
    ETF_ONE_WAY_COST,
    KITE_DAILY,
    block_bootstrap_p_beat,
    calc_metrics,
)
from research.run_india_canonical_4pod_v4_audit import (
    CACHE_5M,
    ETF_POD3_SPREAD_RT,
    MTF_BROK_RT_INR,
    MTF_DAILY_RATE,
    STOCK_ONE_WAY_COST,
    sanitize_panel_goldbees,
)
from research.run_india_final_frozen_unified_audit import simulate_pod1_complete_next_open

OUT_AUDIT = REPO / "results" / "india_canonical_4pod_v5_audit.csv"
OUT_DAILY = REPO / "results" / "india_canonical_4pod_v5_daily_returns.csv"
OUT_YOY = REPO / "results" / "india_canonical_4pod_v5_yoy.csv"

ARB_STAMP_DUTY_RATE = 0.00005   # 0.005% Indian MF purchase stamp duty
ARB_EXIT_LOAD_RATE = 0.0025     # 0.25% exit load for short-term redemptions
ARB_MIN_TRADE_INR = 5_000.0     # Avoid dust churn below ₹5,000

# Real Zerodha MTF statutory & CDSL charges (matching src/apex_india_virtual_broker.py)
MTF_PLEDGE_CHARGE_INR = 17.70   # CDSL MTF pledge fee: ₹15 + 18% GST per ISIN
MTF_UNPLEDGE_DP_INR = 15.93     # CDSL MTF unpledge / DP charge on exit
MTF_STAMP_DUTY_RATE = 0.00015   # 0.015% Indian stamp duty on MTF buy notional
MTF_EXIT_STATUTORY_RATE = 0.00005  # 0.001% ETF sell STT + 0.004% NSE/SEBI/GST


def simulate_unified_account_v5(
    panel: dict[str, Any],
    nifty: pd.Series,
    kite_gold: pd.Series,
    k5m: pd.DataFrame | None = None,
    include_pod3: bool = False,
    start_date: str = "2016-01-12",
    start_capital_inr: float = DEFAULT_CAPITAL_INR,
    arb_annual_yield: float = 0.0685,
    arb_exit_load_days: int = 15,
    arb_exit_load_rate: float = ARB_EXIT_LOAD_RATE,
    arb_stamp_duty_rate: float = ARB_STAMP_DUTY_RATE,
    arb_is_equity_tax: bool = True,
    mtf_reserve_w: float = 0.0,
    realistic_mtf_costs: bool = False,
    enforce_t1_mtf_settlement: bool = False,
    simulate_weight_drift: bool = False,
) -> dict[str, Any]:
    """
    SINGLE UNIFIED ACCOUNT-LEVEL SIMULATION OF 4-POD v5.0:
      - Identical signal & execution engine to Canonical v4.0 (zero signal changes).
      - Adds causal FIFO idle-cash sweep into Equity Arbitrage MF (or LIQUIDCASE control)
        for idle cash exceeding `mtf_reserve_w`.
      - When `arb_annual_yield == 0.0`, reproduces Canonical v4.0 identically.
      - When `include_pod3=True`, passes ONLY un-swept liquid cash (`free_cash_w - actual_arb_w`)
        to Zerodha MTF (`evaluate_pod3_ind_on_rip`) so no rupee is ever double-counted.
    """
    cal = panel["cal"]
    r_cc = panel["r_cc"]
    r_co = panel["r_co"]
    r_oc = panel["r_oc"]
    tr_px = panel["tr_px"]
    raw_c = panel["raw_c"]
    tval = panel["tval"]
    gold = panel["etfs"]["GOLDBEES"]
    jb = panel["etfs"]["JUNIORBEES"]

    # --- Pod 1 strictly causal indicators (exact v3.0 / v4.0 frozen formulas) ---
    vol60 = r_cc.rolling(60, min_periods=40).std().shift(1) * np.sqrt(252.0)
    med_tval = tval.rolling(60, min_periods=40).median().shift(1)
    traded_prev = raw_c.shift(1).notna()
    base_ok = traded_prev & (raw_c.shift(1) >= 50.0) & (vol60 <= 0.80) & (vol60 > 0.05)
    liq_rank = med_tval.where(base_ok).rank(axis=1, ascending=False)
    elig_ex30 = (liq_rank >= 31) & (liq_rank <= 125)

    sma200 = tr_px.rolling(200, min_periods=120).mean().shift(1)
    breadth = (tr_px.shift(1) > sma200).where(elig_ex30).mean(axis=1).fillna(0.5)

    neg_r = r_cc.clip(upper=0.0)
    down_vol60 = np.sqrt((neg_r ** 2).rolling(60, min_periods=40).mean()).shift(1) * np.sqrt(252.0)
    r6 = tr_px.shift(10) / tr_px.shift(126) - 1.0
    r12 = tr_px.shift(10) / tr_px.shift(252) - 1.0
    r5 = tr_px / tr_px.shift(5) - 1.0
    vr5 = (
        r5.rolling(126, min_periods=60).var().shift(1)
        / (5.0 * r_cc.rolling(126, min_periods=60).var().shift(1).replace(0, np.nan))
    ).clip(0.2, 2.5)
    vr_gate = (vr5 - 0.85).clip(lower=0.0)
    near_52w = (tr_px.shift(1) / tr_px.rolling(252, min_periods=120).max().shift(1)).clip(0.0, 1.0)
    sc_master = (
        (near_52w ** 2) * ((0.5 * r6 + 0.5 * r12) / down_vol60.replace(0, np.nan)) * vr_gate
    ).where(r6 > 0.0, np.nan)

    nifty_aligned = nifty.reindex(cal).ffill()
    gold_tr = kite_gold.reindex(cal).ffill()
    gold_cc = gold_tr.pct_change(fill_method=None).fillna(0.0).values
    gold_co = gold["r_co"].reindex(cal).fillna(0.0).values
    gold_oc = gold["r_oc"].reindex(cal).fillna(0.0).values
    gold_px = gold_tr.values
    gold_open_px = (gold_tr.shift(1) * (1.0 + gold["r_co"].reindex(cal).fillna(0.0))).ffill().values

    jb_tr = jb["tr_px"].reindex(cal).ffill()
    jb_cc = jb_tr.pct_change(fill_method=None).fillna(0.0).values
    jb_px = jb_tr.values

    nifty_ok = nifty_aligned.shift(1) > nifty_aligned.rolling(200).mean().shift(1)
    gold_up = (
        gold_tr.ewm(span=20, adjust=False).mean().shift(1)
        > gold_tr.ewm(span=60, adjust=False).mean().shift(1)
    )
    gold_sma126 = gold_tr.rolling(126, min_periods=126).mean()

    m_chg = cal.to_series().dt.month.ne(cal.to_series().dt.month.shift(1)).fillna(False).values
    wk_chg = cal.to_series().dt.isocalendar().week.ne(cal.to_series().dt.isocalendar().week.shift(1)).fillna(False).values

    # Canonical Pod 2 [T-2, T+5] exact T-2 15:20 entry (NO T-3 roll)
    ym = cal.to_period("M")
    td_in_m = cal.to_series().groupby(ym).cumcount() + 1
    td_from_end = cal.to_series().groupby(ym).cumcount(ascending=False)
    in_sip_t2 = ((td_from_end <= 1) | (td_in_m <= 5)).values

    # Pod 4 strictly causal NEXT_CLOSE signal (computed at Close[i], executed at Close[i+1])
    p4_sig = np.zeros(len(cal), dtype=np.float64)
    cur_p4 = 0.0
    for i in range(len(cal)):
        if m_chg[i] or i == 254:
            if pd.notna(gold_tr.iloc[i]) and pd.notna(gold_sma126.iloc[i]):
                cur_p4 = 1.0 if float(gold_tr.iloc[i]) > float(gold_sma126.iloc[i]) else 0.0
        p4_sig[i] = cur_p4

    # Pod 3 Kite 5m preparation (if enabled)
    n_id = b_id = nb_e1520 = nb_x0920 = bb_e1520 = bb_x0920 = None
    if include_pod3 and k5m is not None:
        p_o920 = k5m[k5m["hhmm"] == "09:20"].pivot(index="date", columns="symbol", values="open").sort_index()
        p_c920 = k5m[k5m["hhmm"] == "09:20"].pivot(index="date", columns="symbol", values="close").sort_index()
        p_c1520 = k5m[k5m["hhmm"] == "15:20"].pivot(index="date", columns="symbol", values="close").sort_index()
        n_id = (p_c1520["NIFTY50"] / p_o920["NIFTY50"] - 1.0).reindex(cal)
        b_id = (p_c1520["BANKNIFTY"] / p_o920["BANKNIFTY"] - 1.0).reindex(cal)
        nb_e1520 = p_c1520["NIFTYBEES"].reindex(cal)
        nb_x0920 = p_c920["NIFTYBEES"].shift(-1).reindex(cal)
        bb_e1520 = p_c1520["BANKBEES"].reindex(cal)
        bb_x0920 = p_c920["BANKBEES"].shift(-1).reindex(cal)

    syms = list(r_cc.columns)
    sym_idx = {s: j for j, s in enumerate(syms)}
    n_syms = len(syms)
    co_mat = r_co.fillna(0.0).values
    oc_mat = r_oc.fillna(0.0).values
    tr_open_mat = (tr_px.shift(1).ffill() * (1.0 + r_co.fillna(0.0))).ffill().values

    start_i = max(255, int(np.searchsorted(cal.values, np.datetime64(pd.Timestamp(start_date)), side="left")))

    # State variables (ALL weights as fraction of total account equity)
    W_p1_prev = np.zeros(n_syms + 1, dtype=np.float64)  # 0.56 budget
    w_p2_prev = 0.0                                     # 0.24 budget
    w_p4_prev = 0.0                                     # 0.20 budget
    cur_picks: list[str] = []

    eq_pre = float(start_capital_inr)
    eq_post = float(start_capital_inr)
    r_pre_arr = np.zeros(len(cal), dtype=np.float64)
    r_post_arr = np.zeros(len(cal), dtype=np.float64)

    # ONE SINGLE ACCOUNT-WIDE FIFO TAX LEDGER ACROSS ALL 4 PODS + POD 3 + ARBITRAGE SWEEP LOTS
    ledger = IndiaFIFOTaxLedger(use_historical_rates=True)
    qty_held: dict[str, float] = {}
    paid_fys: set[str] = set()
    snap = default_zerodha_mtf_snapshot()
    p3_stats = {"triggered": 0, "executed": 0, "rejected": 0, "scaled": 0}

    # V5 Idle-Cash Arbitrage Sweep FIFO state
    arb_lots: deque[list[Any]] = deque()
    arb_nav = 100.0
    arb_qty_held = 0.0
    arb_exit_load_inr = 0.0
    arb_stamp_inr = 0.0
    arb_w_sum = 0.0
    arb_sym = "ARB_FUND_V5" if arb_is_equity_tax else "LIQUIDCASE_V5"

    for i in range(start_i, len(cal)):
        dt_i = cal[i]
        # 0. Indian FY tax settlement at April 1 rollover (single unified cash account)
        cur_fy, prev_fy = indian_fy(dt_i), indian_fy(cal[i - 1])
        tax_drag = 0.0
        if i > start_i and cur_fy != prev_fy and prev_fy not in paid_fys:
            paid_fys.add(prev_fy)
            sched = {r["fy"]: r["total_tax_inr"] for r in ledger.compute_fy_tax_schedule()}
            due = float(sched.get(prev_fy, 0.0))
            if due > 0.0 and eq_post > 10_000.0:
                tax_drag = min(0.50, due / eq_post)
                eq_post -= due

        # 1. Pod 1 NEXT_OPEN leg (56% of account)
        r_p1_on = float(np.dot(W_p1_prev[:-1], co_mat[i])) + float(W_p1_prev[-1] * gold_co[i])
        W_p1_new = W_p1_prev.copy()
        if m_chg[i] or wk_chg[i] or i == start_i:
            b = float(breadth.iloc[i])
            n_ok = bool(nifty_ok.iloc[i])
            if n_ok and b >= 0.45:
                eq_alloc, g_alloc = 0.56, 0.0
            elif n_ok or b >= 0.35:
                eq_alloc, g_alloc = 0.28, (0.14 if bool(gold_up.iloc[i]) else 0.0)
            else:
                eq_alloc, g_alloc = 0.0, (0.28 if bool(gold_up.iloc[i]) else 0.0)

            if m_chg[i] or i == start_i or (eq_alloc > 0.0 and len(cur_picks) == 0):
                sc = sc_master.iloc[i].where(elig_ex30.iloc[i]).dropna()
                cur_picks = sc.nlargest(8).index.tolist() if len(sc) >= 8 else []

            W_p1_new = np.zeros(n_syms + 1, dtype=np.float64)
            if eq_alloc > 0.0 and cur_picks:
                iv = 1.0 / down_vol60.loc[dt_i, cur_picks].clip(lower=0.10)
                wt = (iv / iv.sum()) * eq_alloc
                for s, wv in wt.items():
                    W_p1_new[sym_idx[s]] = float(wv)
            W_p1_new[-1] = g_alloc

        dW1 = W_p1_new - W_p1_prev
        p1_sells = int((dW1 < -1e-6).sum())
        p1_cost_pre = float(np.abs(dW1[:-1]).sum()) * STOCK_ONE_WAY_COST + abs(dW1[-1]) * ETF_ONE_WAY_COST + (p1_sells * DP_CHARGE_INR) / max(eq_pre, 50_000.0)
        p1_cost_post = float(np.abs(dW1[:-1]).sum()) * STOCK_ONE_WAY_COST + abs(dW1[-1]) * ETF_ONE_WAY_COST + (p1_sells * DP_CHARGE_INR) / max(eq_post, 50_000.0)

        # Record Pod 1 FIFO lots in unified account ledger
        eq_open = eq_post * (1.0 + r_p1_on)
        for sj in np.where(np.abs(dW1[:-1]) > 1e-6)[0]:
            sym = syms[sj]
            px_o = float(tr_open_mat[i, sj])
            if np.isfinite(px_o) and px_o > 0:
                tgt_q = (eq_open * float(W_p1_new[sj])) / px_o
                prv_q = qty_held.get(sym, 0.0)
                if tgt_q < prv_q - 1e-9:
                    ledger.record_sell(sym, dt_i, prv_q - tgt_q, px_o)
                elif tgt_q > prv_q + 1e-9:
                    ledger.record_buy(sym, dt_i, tgt_q - prv_q, px_o, is_equity_stt=True)
                qty_held[sym] = tgt_q
        if abs(dW1[-1]) > 1e-6:
            px_g = float(gold_open_px[i])
            if np.isfinite(px_g) and px_g > 0:
                tgt_g = (eq_open * float(W_p1_new[-1])) / px_g
                prv_g = qty_held.get("GOLDBEES_P1", 0.0)
                if tgt_g < prv_g - 1e-9:
                    ledger.record_sell("GOLDBEES_P1", dt_i, prv_g - tgt_g, px_g)
                elif tgt_g > prv_g + 1e-9:
                    ledger.record_buy("GOLDBEES_P1", dt_i, tgt_g - prv_g, px_g, is_equity_stt=False)
                qty_held["GOLDBEES_P1"] = tgt_g

        r_p1_id = float(np.dot(W_p1_new[:-1], oc_mat[i])) + float(W_p1_new[-1] * gold_oc[i])
        r_p1_day_pre = (1.0 + r_p1_on) * (1.0 - p1_cost_pre) * (1.0 + r_p1_id) - 1.0
        r_p1_day_post = (1.0 + r_p1_on) * (1.0 - p1_cost_post) * (1.0 + r_p1_id) - 1.0

        # 2. Pod 2 Canonical T-2 15:20 VWAP (24% of account) + Pod 4 Gold-INR NEXT_CLOSE (20% of account)
        r_p2_gross = w_p2_prev * float(jb_cc[i])
        r_p4_gross = w_p4_prev * float(gold_cc[i])

        w_p2_new = 0.24 if bool(in_sip_t2[i]) else 0.0
        w_p4_new = 0.20 * float(p4_sig[i - 1])

        dw2 = w_p2_new - w_p2_prev
        dw4 = w_p4_new - w_p4_prev
        p24_sells = int(dw2 < -1e-6) + int(dw4 < -1e-6)
        p24_cost_pre = (abs(dw2) + abs(dw4)) * ETF_ONE_WAY_COST + (p24_sells * DP_CHARGE_INR) / max(eq_pre, 50_000.0)
        p24_cost_post = (abs(dw2) + abs(dw4)) * ETF_ONE_WAY_COST + (p24_sells * DP_CHARGE_INR) / max(eq_post, 50_000.0)

        # Record Pod 2 & Pod 4 FIFO lots in THE SAME unified account ledger
        if abs(dw2) > 1e-6 and np.isfinite(jb_px[i]) and jb_px[i] > 0:
            tgt_j = (eq_post * w_p2_new) / float(jb_px[i])
            prv_j = qty_held.get("JUNIORBEES", 0.0)
            if tgt_j < prv_j - 1e-9:
                ledger.record_sell("JUNIORBEES", dt_i, prv_j - tgt_j, float(jb_px[i]))
            elif tgt_j > prv_j + 1e-9:
                ledger.record_buy("JUNIORBEES", dt_i, tgt_j - prv_j, float(jb_px[i]), is_equity_stt=True)
            qty_held["JUNIORBEES"] = tgt_j

        if abs(dw4) > 1e-6 and np.isfinite(gold_px[i]) and gold_px[i] > 0:
            tgt_g4 = (eq_post * w_p4_new) / float(gold_px[i])
            prv_g4 = qty_held.get("GOLDBEES_P4", 0.0)
            if tgt_g4 < prv_g4 - 1e-9:
                ledger.record_sell("GOLDBEES_P4", dt_i, prv_g4 - tgt_g4, float(gold_px[i]))
            elif tgt_g4 > prv_g4 + 1e-9:
                ledger.record_buy("GOLDBEES_P4", dt_i, tgt_g4 - prv_g4, float(gold_px[i]), is_equity_stt=False)
            qty_held["GOLDBEES_P4"] = tgt_g4

        # 3. V5 Idle-Cash Sweep into Equity Arbitrage MF (retaining `mtf_reserve_w` as liquid free cash)
        core_inv_w = float(W_p1_new.sum()) + w_p2_new + w_p4_new
        free_cash_w = max(0.0, 1.0 - core_inv_w)

        arb_day_ret = 0.0
        arb_cost_pre = 0.0
        arb_cost_post = 0.0
        arb_sell_w_t0 = 0.0
        if arb_annual_yield > 0.0:
            arb_daily_r = arb_annual_yield / 252.0
            arb_prev_val_pre = arb_qty_held * arb_nav
            arb_nav *= (1.0 + arb_daily_r)
            if arb_qty_held > 0.0:
                arb_w_prev = min(1.0, arb_prev_val_pre / max(eq_pre, 1.0))
                arb_day_ret = arb_w_prev * arb_daily_r

            tgt_arb_w = max(0.0, free_cash_w - mtf_reserve_w)
            tgt_arb_qty = (eq_pre * tgt_arb_w) / arb_nav
            delta_qty = tgt_arb_qty - arb_qty_held
            if abs(delta_qty * arb_nav) >= ARB_MIN_TRADE_INR:
                if delta_qty > 0.0:
                    buy_val = delta_qty * arb_nav
                    # LIQUIDCASE is an NSE-listed ETF (5 bps one-way); Arbitrage MF is 0.005% MF stamp duty
                    buy_fee = buy_val * (arb_stamp_duty_rate if arb_is_equity_tax else ETF_ONE_WAY_COST)
                    arb_stamp_inr += buy_fee
                    arb_cost_pre += buy_fee / max(eq_pre, 1.0)
                    arb_cost_post += buy_fee / max(eq_post, 1.0)
                    arb_lots.append([dt_i, delta_qty])
                    q_post = delta_qty * (eq_post / max(eq_pre, 1.0))
                    ledger.record_buy(arb_sym, dt_i, q_post, arb_nav, is_equity_stt=arb_is_equity_tax)
                    arb_qty_held = tgt_arb_qty
                else:
                    sell_qty = -delta_qty
                    sell_val = sell_qty * arb_nav
                    arb_sell_w_t0 = sell_val / max(eq_pre, 1.0)
                    rem = sell_qty
                    load_inr = 0.0
                    while rem > 1e-9 and arb_lots:
                        b_dt, b_q = arb_lots[0]
                        take = min(rem, b_q)
                        held_days = int((dt_i - b_dt).days)
                        if held_days < arb_exit_load_days:
                            load_inr += (take * arb_nav) * arb_exit_load_rate
                        if take >= b_q - 1e-9:
                            arb_lots.popleft()
                        else:
                            arb_lots[0][1] = b_q - take
                        rem -= take
                    if not arb_is_equity_tax:
                        # LIQUIDCASE ETF sell: 5 bps ETF cost + ₹15.93 DP charge (₹0 exit load)
                        load_inr += sell_val * ETF_ONE_WAY_COST + DP_CHARGE_INR
                    arb_exit_load_inr += load_inr
                    arb_cost_pre += load_inr / max(eq_pre, 1.0)
                    arb_cost_post += load_inr / max(eq_post, 1.0)
                    q_post = sell_qty * (eq_post / max(eq_pre, 1.0))
                    ledger.record_sell(arb_sym, dt_i, q_post, arb_nav)
                    arb_qty_held = tgt_arb_qty

        actual_arb_w = min(free_cash_w, (arb_qty_held * arb_nav) / max(eq_pre, 1.0)) if arb_qty_held > 0.0 else 0.0
        arb_w_sum += actual_arb_w
        # Strict Zerodha Free-Cash-Only MTF: ONLY un-swept liquid cash can fund Pod 3 MTF!
        liquid_free_cash_w = max(0.0, free_cash_w - actual_arb_w)
        if enforce_t1_mtf_settlement:
            # SEBI T+1 settlement: T+0 CNC sale proceeds from Pod 1/2/4/LIQUIDCASE cannot fund same-day 15:20 MTF!
            t0_cnc_sells_w = (
                float(np.maximum(0.0, -dW1).sum())
                + max(0.0, -dw2)
                + max(0.0, -dw4)
                + arb_sell_w_t0
            )
            settled_free_cash_w = max(0.0, liquid_free_cash_w - t0_cnc_sells_w)
        else:
            settled_free_cash_w = liquid_free_cash_w

        # 4. Optional Frozen 09:20 Real-ETF Pod 3 under Exact Zerodha Free-Cash MTF
        r_p3_pre = 0.0
        r_p3_post = 0.0
        if include_pod3 and n_id is not None and pd.notna(n_id.iloc[i]) and pd.notna(b_id.iloc[i]):
            res = evaluate_pod3_ind_on_rip(
                float(n_id.iloc[i]),
                float(b_id.iloc[i]),
                free_cash_inr=eq_pre * settled_free_cash_w,
                core_invested_inr=eq_pre * core_inv_w,
                capital_inr=eq_pre,
                overlay_x=1.50,
                mtf_snapshot=snap,
            )
            if res["nifty_triggered"] or res["banknifty_triggered"]:
                p3_stats["triggered"] += 1
                if res["total_overlay_notional_inr"] > 0.0:
                    p3_stats["executed"] += 1
                    if res["scale_factor"] < 0.9999:
                        p3_stats["scaled"] += 1
                    n_not = float(res["niftybees_notional_inr"])
                    b_not = float(res["bankbees_notional_inr"])
                    mgn_used = float(res["mtf_cash_margin_required_inr"])
                    tot_not = n_not + b_not
                    funded = max(0.0, tot_not - mgn_used)
                    n_legs = int(n_not > 0) + int(b_not > 0)

                    pnl_pre = 0.0
                    next_dt = cal[min(i + 1, len(cal) - 1)]
                    if n_not > 0 and pd.notna(nb_e1520.iloc[i]) and pd.notna(nb_x0920.iloc[i]):
                        ep, xp = float(nb_e1520.iloc[i]), float(nb_x0920.iloc[i])
                        pnl_pre += n_not * (xp / ep - 1.0)
                        q_post = (n_not * (eq_post / max(eq_pre, 1.0))) / ep
                        ledger.record_buy("NIFTYBEES_P3", dt_i, q_post, ep, is_equity_stt=True)
                        ledger.record_sell("NIFTYBEES_P3", next_dt, q_post, xp)
                    if b_not > 0 and pd.notna(bb_e1520.iloc[i]) and pd.notna(bb_x0920.iloc[i]):
                        ep, xp = float(bb_e1520.iloc[i]), float(bb_x0920.iloc[i])
                        pnl_pre += b_not * (xp / ep - 1.0)
                        q_post = (b_not * (eq_post / max(eq_pre, 1.0))) / ep
                        ledger.record_buy("BANKBEES_P3", dt_i, q_post, ep, is_equity_stt=True)
                        ledger.record_sell("BANKBEES_P3", next_dt, q_post, xp)

                    if realistic_mtf_costs:
                        nights = max(1, int((next_dt - dt_i).days))
                        fixed_leg_inr = n_legs * (MTF_BROK_RT_INR + MTF_PLEDGE_CHARGE_INR + MTF_UNPLEDGE_DP_INR)
                        prop_cost_pre = (
                            tot_not * (ETF_POD3_SPREAD_RT + MTF_STAMP_DUTY_RATE + MTF_EXIT_STATUTORY_RATE)
                            + funded * MTF_DAILY_RATE * nights
                        )
                        r_p3_pre = (pnl_pre - prop_cost_pre - fixed_leg_inr) / max(eq_pre, 50_000.0)
                        r_p3_post = (pnl_pre - prop_cost_pre) / max(eq_pre, 50_000.0) - fixed_leg_inr / max(eq_post, 50_000.0)
                    else:
                        cost_inr = tot_not * ETF_POD3_SPREAD_RT + funded * MTF_DAILY_RATE + n_legs * MTF_BROK_RT_INR
                        r_p3_pre = (pnl_pre - cost_inr) / max(eq_pre, 50_000.0)
                        r_p3_post = r_p3_pre
                else:
                    p3_stats["rejected"] += 1

        # 5. Combine total daily return (0% yield on un-swept liquid cash; net arb return on swept cash)
        rf_part_pre = arb_day_ret - arb_cost_pre
        rf_part_post = arb_day_ret - arb_cost_post
        r_tot_pre = r_p1_day_pre + r_p2_gross + r_p4_gross - p24_cost_pre + rf_part_pre + r_p3_pre
        r_tot_post_raw = r_p1_day_post + r_p2_gross + r_p4_gross - p24_cost_post + rf_part_post + r_p3_post
        r_tot_post = (1.0 - tax_drag) * (1.0 + r_tot_post_raw) - 1.0

        r_pre_arr[i] = r_tot_pre
        r_post_arr[i] = r_tot_post
        eq_pre *= (1.0 + r_tot_pre)
        eq_post *= (1.0 + r_tot_post_raw)

        if simulate_weight_drift:
            denom = max(0.25, 1.0 + r_tot_pre)
            rebal_p1 = bool(m_chg[i] or wk_chg[i] or i == start_i)
            W_p1_drifted = W_p1_new.copy()
            if rebal_p1:
                W_p1_drifted[:-1] = W_p1_new[:-1] * (1.0 + oc_mat[i]) / denom
                W_p1_drifted[-1] = W_p1_new[-1] * (1.0 + gold_oc[i]) / denom
            else:
                W_p1_drifted[:-1] = W_p1_new[:-1] * (1.0 + co_mat[i]) * (1.0 + oc_mat[i]) / denom
                W_p1_drifted[-1] = W_p1_new[-1] * (1.0 + gold_co[i]) * (1.0 + gold_oc[i]) / denom
            W_p1_prev = W_p1_drifted
            w_p2_prev = (w_p2_new * (1.0 + float(jb_cc[i])) / denom) if (w_p2_new > 0 and abs(dw2) <= 1e-6) else w_p2_new
            w_p4_prev = (w_p4_new * (1.0 + float(gold_cc[i])) / denom) if (w_p4_new > 0 and abs(dw4) <= 1e-6) else w_p4_new
        else:
            W_p1_prev = W_p1_new
            w_p2_prev = w_p2_new
            w_p4_prev = w_p4_new

    # Final FY accrual settlement
    last_fy = indian_fy(cal[-1])
    sched_all = ledger.compute_fy_tax_schedule()
    total_tax = sum(r["total_tax_inr"] for r in sched_all)
    if last_fy not in paid_fys:
        due = sum(r["total_tax_inr"] for r in sched_all if r["fy"] == last_fy)
        if due > 0 and eq_post > 0:
            r_post_arr[-1] = (1.0 + r_post_arr[-1]) * (1.0 - min(0.5, due / eq_post)) - 1.0
            eq_post -= due

    n_days = max(1, len(cal) - start_i)
    return {
        "r_pre": pd.Series(r_pre_arr, index=cal).iloc[start_i:],
        "r_post": pd.Series(r_post_arr, index=cal).iloc[start_i:],
        "eq_pre": eq_pre,
        "eq_post": eq_post,
        "total_tax_inr": total_tax,
        "arb_exit_load_inr": arb_exit_load_inr,
        "arb_stamp_inr": arb_stamp_inr,
        "arb_avg_w": arb_w_sum / n_days,
        "p3_stats": p3_stats,
        "tax_schedule": sched_all,
    }


def _n50_post(r_s: pd.Series) -> tuple[float, float]:
    eq_p = DEFAULT_CAPITAL_INR * float((1.0 + r_s).prod())
    tax = max(0.0, (eq_p - DEFAULT_CAPITAL_INR) - 125_000.0) * 0.13
    eq_t = eq_p - tax
    return round(((eq_t / DEFAULT_CAPITAL_INR) ** (252.0 / len(r_s)) - 1.0) * 100.0, 2), round(eq_t / 1e5, 2)


def _row(
    name: str,
    r_pre: pd.Series,
    r_post: pd.Series | None,
    post_ovr: tuple[float, float] | None = None,
    total_tax: float = np.nan,
    exit_load: float = np.nan,
    stamp_inr: float = np.nan,
    arb_avg_w: float = np.nan,
    note: str = "",
) -> dict[str, Any]:
    mp = calc_metrics(r_pre)
    m3p = round(3.0 * float((1.0 + r_pre).prod()), 2)
    if r_post is not None:
        mt = calc_metrics(r_post)
        pc, psh, pmdd, m3t = mt["cagr"], mt["sh_ex"], mt["mdd"], round(3.0 * float((1.0 + r_post).prod()), 2)
    elif post_ovr is not None:
        pc, m3t = post_ovr
        psh, pmdd = np.nan, mp["mdd"]
    else:
        pc = psh = pmdd = m3t = np.nan
    return {
        "portfolio": name,
        "pre_cagr%": mp["cagr"],
        "pre_vol%": mp["vol"],
        "pre_exSh": mp["sh_ex"],
        "pre_rawSh": mp["sh_raw"],
        "pre_mdd%": mp["mdd"],
        "pre_3L_L": m3p,
        "post_cagr%": pc,
        "post_exSh": psh,
        "post_mdd%": pmdd,
        "post_3L_L": m3t,
        "total_tax_inr": round(total_tax, 2) if pd.notna(total_tax) else np.nan,
        "arb_exit_load_inr": round(exit_load, 2) if pd.notna(exit_load) else np.nan,
        "arb_stamp_inr": round(stamp_inr, 2) if pd.notna(stamp_inr) else np.nan,
        "arb_avg_w%": round(arb_avg_w * 100.0, 2) if pd.notna(arb_avg_w) else np.nan,
        "note": note,
    }


def build_yoy_table(series_map: dict[str, pd.Series], years: list[int]) -> pd.DataFrame:
    yoy_rows = []
    for yr in years:
        row: dict[str, Any] = {"year": yr}
        for col, s in series_map.items():
            sub = s.loc[s.index.year == yr].dropna()
            if len(sub) == 0:
                row[col] = np.nan
            else:
                row[col] = round((float((1.0 + sub).prod()) - 1.0) * 100.0, 2)
        yoy_rows.append(row)
    return pd.DataFrame(yoy_rows)


def main() -> None:
    parser = argparse.ArgumentParser(description="Project APEX-India Canonical 4-Pod v5.0 Audit")
    parser.add_argument("--core-only", action="store_true", help="Skip 6y Unified Pod 3 MTF if 5m cache unavailable")
    args = parser.parse_args()

    print("1. Loading 5.08M-row complete official NSE EQ Bhavcopy panel...", flush=True)
    panel_raw = load_complete_bhavcopy_panel()
    nifty = load_nifty50_official(panel_raw["cal"])
    kite_raw = pd.read_parquet(KITE_DAILY)
    kite_gold = kite_raw[kite_raw["symbol"] == "GOLDBEES"].set_index("date")["close"].sort_index()
    panel = sanitize_panel_goldbees(panel_raw, kite_gold)

    k5m = None
    if not args.core_only:
        if not CACHE_5M.exists():
            raise FileNotFoundError(
                f"Missing 5m Kite ETF parquet: {CACHE_5M}. Fetch it first or pass --core-only."
            )
        k5m = pd.read_parquet(CACHE_5M)
        print(f"2. Loaded 5m Kite ETF cache: {len(k5m):,} rows, symbols={sorted(k5m['symbol'].unique().tolist())}", flush=True)

    cal = panel["cal"]
    idx10 = cal[255:]
    n50_r = nifty.reindex(cal).ffill().pct_change(fill_method=None).fillna(0.0).reindex(idx10)

    # Immutable V3 benchmarks (read-only)
    r_p1_v3fix, _, _ = simulate_pod1_complete_next_open(panel, nifty, start_capital_inr=210_000.0)
    v3_df = pd.read_csv(CORE_DAILY, parse_dates=[0], index_col=0)
    core_v3_orig = v3_df["core_70_30"].reindex(idx10).fillna(0.0)
    r_p2_v3 = v3_df["pod2"].reindex(idx10).fillna(0.0)
    core_v3_datafix = 0.70 * r_p1_v3fix.reindex(idx10).fillna(0.0) + 0.30 * r_p2_v3
    uni_v3_orig = v3_df["unified_frozen_0920"].loc["2021-01-01":].dropna()

    # 10.5y Core (0x Leverage): V4 Baseline + V5 Variants
    print("3. Running 10.5y Core (0x Lev): V4 Baseline & V5 Arbitrage Sweep variants...", flush=True)
    v4_core = simulate_unified_account_v5(
        panel, nifty, kite_gold, include_pod3=False, start_date="2016-01-12",
        arb_annual_yield=0.0, mtf_reserve_w=0.0,
    )
    v5a_core = simulate_unified_account_v5(
        panel, nifty, kite_gold, include_pod3=False, start_date="2016-01-12",
        arb_annual_yield=0.0685, arb_exit_load_days=15, arb_is_equity_tax=True, mtf_reserve_w=0.0,
    )
    v5b_core = simulate_unified_account_v5(
        panel, nifty, kite_gold, include_pod3=False, start_date="2016-01-12",
        arb_annual_yield=0.0625, arb_exit_load_days=15, arb_is_equity_tax=True, mtf_reserve_w=0.0,
    )
    v5c_core = simulate_unified_account_v5(
        panel, nifty, kite_gold, include_pod3=False, start_date="2016-01-12",
        arb_annual_yield=0.0685, arb_exit_load_days=30, arb_is_equity_tax=True, mtf_reserve_w=0.0,
    )
    v5d_core = simulate_unified_account_v5(
        panel, nifty, kite_gold, include_pod3=False, start_date="2016-01-12",
        arb_annual_yield=0.0625, arb_exit_load_days=0, arb_is_equity_tax=False, mtf_reserve_w=0.0,
    )

    # Causality perturbation check on Canonical V5A Core (must be strictly 0.00e+00)
    kg_pert = kite_gold.copy()
    kg_pert.loc[kg_pert.index >= "2022-01-01"] *= 1.43
    v5_pert = simulate_unified_account_v5(
        panel, nifty, kg_pert, include_pod3=False, start_date="2016-01-12",
        arb_annual_yield=0.0685, arb_exit_load_days=15, arb_is_equity_tax=True, mtf_reserve_w=0.0,
    )
    drift = float((v5a_core["r_pre"].loc[:"2021-12-31"] - v5_pert["r_pre"].loc[:"2021-12-31"]).abs().max())
    print(f"Canonical v5.0 Core Causality Drift: {drift:.2e} (PASS={drift == 0.0})", flush=True)
    assert drift == 0.0, f"CAUSALITY DRIFT DETECTED: {drift}"

    p_v5_vs_v4_10 = block_bootstrap_p_beat(v5a_core["r_pre"], v4_core["r_pre"])
    p_v5_vs_v3_10 = block_bootstrap_p_beat(v5a_core["r_pre"], core_v3_datafix)

    rows = [
        _row("0_NIFTY50 (10.5y 2016-26)", n50_r, None, _n50_post(n50_r), note="Buy&Hold 13% LTCG >1.25L"),
        _row("1_V3_FROZEN_ORIG (10.5y, 0x)", core_v3_orig, None, note="Immutable v3.0 Artifact"),
        _row("2_V3_FROZEN_CORRECTED (10.5y, 0x)", core_v3_datafix, None, note="GOLDBEES 2019-12-23 split fixed"),
        _row(
            "3_V4_CORE_T2 (10.5y, 0x, 0% cash)",
            v4_core["r_pre"], v4_core["r_post"],
            total_tax=v4_core["total_tax_inr"], arb_avg_w=0.0,
            note="Canonical v4.0 Baseline",
        ),
        _row(
            "4_V5A_CORE_ARB_6.85%_15d (10.5y, 0x)",
            v5a_core["r_pre"], v5a_core["r_post"],
            total_tax=v5a_core["total_tax_inr"],
            exit_load=v5a_core["arb_exit_load_inr"],
            stamp_inr=v5a_core["arb_stamp_inr"],
            arb_avg_w=v5a_core["arb_avg_w"],
            note=f"CANONICAL V5 CORE | P(>v4)={p_v5_vs_v4_10}% P(>v3)={p_v5_vs_v3_10}%",
        ),
        _row(
            "5_V5B_CORE_ARB_6.25%_15d (10.5y, 0x)",
            v5b_core["r_pre"], v5b_core["r_post"],
            total_tax=v5b_core["total_tax_inr"],
            exit_load=v5b_core["arb_exit_load_inr"],
            stamp_inr=v5b_core["arb_stamp_inr"],
            arb_avg_w=v5b_core["arb_avg_w"],
            note="Zero Yield Premium Stress",
        ),
        _row(
            "6_V5C_CORE_ARB_6.85%_30d (10.5y, 0x)",
            v5c_core["r_pre"], v5c_core["r_post"],
            total_tax=v5c_core["total_tax_inr"],
            exit_load=v5c_core["arb_exit_load_inr"],
            stamp_inr=v5c_core["arb_stamp_inr"],
            arb_avg_w=v5c_core["arb_avg_w"],
            note="Harsh 30-day Exit Load Stress",
        ),
        _row(
            "7_V5D_CORE_LIQUIDCASE_6.25%_50AA (10.5y)",
            v5d_core["r_pre"], v5d_core["r_post"],
            total_tax=v5d_core["total_tax_inr"],
            exit_load=v5d_core["arb_exit_load_inr"],
            stamp_inr=v5d_core["arb_stamp_inr"],
            arb_avg_w=v5d_core["arb_avg_w"],
            note="Sec 50AA Slab-Tax Control",
        ),
    ]

    daily_cols: dict[str, pd.Series] = {
        "nifty50": n50_r,
        "v3_orig": core_v3_orig,
        "v3_datafix": core_v3_datafix,
        "v4_core_pre": v4_core["r_pre"],
        "v4_core_post": v4_core["r_post"],
        "v5a_core_pre": v5a_core["r_pre"],
        "v5a_core_post": v5a_core["r_post"],
    }

    if k5m is not None:
        print("4. Running 6y Unified (+ Pod 3 MTF): V4, Canonical V5D LIQUIDCASE 40%Res, V5A comparison & Brutal Reality...", flush=True)
        n50_6 = n50_r.loc["2021-01-01":]
        v4_uni = simulate_unified_account_v5(
            panel, nifty, kite_gold, k5m=k5m, include_pod3=True, start_date="2021-01-01",
            arb_annual_yield=0.0, mtf_reserve_w=0.0,
        )
        v5d_uni_40 = simulate_unified_account_v5(
            panel, nifty, kite_gold, k5m=k5m, include_pod3=True, start_date="2021-01-01",
            arb_annual_yield=0.0625, arb_exit_load_days=0, arb_is_equity_tax=False, mtf_reserve_w=0.40,
        )
        v5a_uni_40 = simulate_unified_account_v5(
            panel, nifty, kite_gold, k5m=k5m, include_pod3=True, start_date="2021-01-01",
            arb_annual_yield=0.0685, arb_exit_load_days=15, arb_is_equity_tax=True, mtf_reserve_w=0.40,
        )
        v5a_uni_25 = simulate_unified_account_v5(
            panel, nifty, kite_gold, k5m=k5m, include_pod3=True, start_date="2021-01-01",
            arb_annual_yield=0.0685, arb_exit_load_days=15, arb_is_equity_tax=True, mtf_reserve_w=0.25,
        )
        # Brutal Reality Audit: ALL 5 Zerodha MTF charges (pledge/unpledge/stamp/STT/weekend nights) + T+1 settlement + weight drift
        v4_uni_real = simulate_unified_account_v5(
            panel, nifty, kite_gold, k5m=k5m, include_pod3=True, start_date="2021-01-01",
            arb_annual_yield=0.0, mtf_reserve_w=0.0,
            realistic_mtf_costs=True, enforce_t1_mtf_settlement=True, simulate_weight_drift=True,
        )
        v5d_uni_40_real = simulate_unified_account_v5(
            panel, nifty, kite_gold, k5m=k5m, include_pod3=True, start_date="2021-01-01",
            arb_annual_yield=0.0625, arb_exit_load_days=0, arb_is_equity_tax=False, mtf_reserve_w=0.40,
            realistic_mtf_costs=True, enforce_t1_mtf_settlement=True, simulate_weight_drift=True,
        )

        # Causality check on Brutal Reality V5D Unified 40%Res
        kg_pert_u = kite_gold.copy()
        kg_pert_u.loc[kg_pert_u.index >= "2024-01-01"] *= 1.43
        v5d_real_pert = simulate_unified_account_v5(
            panel, nifty, kg_pert_u, k5m=k5m, include_pod3=True, start_date="2021-01-01",
            arb_annual_yield=0.0625, arb_exit_load_days=0, arb_is_equity_tax=False, mtf_reserve_w=0.40,
            realistic_mtf_costs=True, enforce_t1_mtf_settlement=True, simulate_weight_drift=True,
        )
        drift_u = float((v5d_uni_40_real["r_pre"].loc[:"2023-12-31"] - v5d_real_pert["r_pre"].loc[:"2023-12-31"]).abs().max())
        print(f"Canonical v5.0 Unified Brutal-Reality Causality Drift: {drift_u:.2e} (PASS={drift_u == 0.0})", flush=True)
        assert drift_u == 0.0, f"UNIFIED CAUSALITY DRIFT DETECTED: {drift_u}"

        p_v5d_vs_v4_pre = block_bootstrap_p_beat(v5d_uni_40["r_pre"], v4_uni["r_pre"])
        p_v5d_vs_v4_post = block_bootstrap_p_beat(v5d_uni_40["r_post"], v4_uni["r_post"])
        p_real_vs_v4_post = block_bootstrap_p_beat(v5d_uni_40_real["r_post"], v4_uni_real["r_post"])

        rows.extend([
            _row("8_NIFTY50 (6y 2021-26)", n50_6, None, _n50_post(n50_6), note="6y Benchmark"),
            _row("9_V3_FROZEN_UNIFIED (+P3, 6y)", uni_v3_orig, None, note="Immutable v3.0 6y"),
            _row(
                "10_V4_UNIFIED_T2 (+P3, 6y, 0% cash)",
                v4_uni["r_pre"], v4_uni["r_post"],
                total_tax=v4_uni["total_tax_inr"], arb_avg_w=0.0,
                note=f"P3(ex={v4_uni['p3_stats']['executed']}/{v4_uni['p3_stats']['triggered']},sc={v4_uni['p3_stats']['scaled']})",
            ),
            _row(
                "11_V5D_UNIFIED_LIQUIDCASE_40%Res (+P3, 6y)",
                v5d_uni_40["r_pre"], v5d_uni_40["r_post"],
                total_tax=v5d_uni_40["total_tax_inr"],
                exit_load=v5d_uni_40["arb_exit_load_inr"],
                stamp_inr=v5d_uni_40["arb_stamp_inr"],
                arb_avg_w=v5d_uni_40["arb_avg_w"],
                note=f"CANONICAL V5 UNIFIED (Kite ETF, 0d lag) | P3(ex={v5d_uni_40['p3_stats']['executed']}/{v5d_uni_40['p3_stats']['triggered']},sc={v5d_uni_40['p3_stats']['scaled']}) | P(>v4 pre={p_v5d_vs_v4_pre}%,post={p_v5d_vs_v4_post}%)",
            ),
            _row(
                "12_V5A_UNIFIED_ARB_6.85%_40%Res (+P3, 6y)",
                v5a_uni_40["r_pre"], v5a_uni_40["r_post"],
                total_tax=v5a_uni_40["total_tax_inr"],
                exit_load=v5a_uni_40["arb_exit_load_inr"],
                stamp_inr=v5a_uni_40["arb_stamp_inr"],
                arb_avg_w=v5a_uni_40["arb_avg_w"],
                note=f"Coin MF Ref (T+2 lag caveat) | P3(ex={v5a_uni_40['p3_stats']['executed']}/{v5a_uni_40['p3_stats']['triggered']},sc={v5a_uni_40['p3_stats']['scaled']})",
            ),
            _row(
                "13_V5A_UNIFIED_ARB_6.85%_25%Res (+P3, 6y)",
                v5a_uni_25["r_pre"], v5a_uni_25["r_post"],
                total_tax=v5a_uni_25["total_tax_inr"],
                exit_load=v5a_uni_25["arb_exit_load_inr"],
                stamp_inr=v5a_uni_25["arb_stamp_inr"],
                arb_avg_w=v5a_uni_25["arb_avg_w"],
                note=f"Prior 25% Res (Scales P3) | P3(ex={v5a_uni_25['p3_stats']['executed']}/{v5a_uni_25['p3_stats']['triggered']},sc={v5a_uni_25['p3_stats']['scaled']})",
            ),
            _row(
                "14_V4_UNIFIED_BRUTAL_REALITY (+P3, 6y)",
                v4_uni_real["r_pre"], v4_uni_real["r_post"],
                total_tax=v4_uni_real["total_tax_inr"], arb_avg_w=0.0,
                note=f"Full MTF+T1+Drift | P3(ex={v4_uni_real['p3_stats']['executed']}/{v4_uni_real['p3_stats']['triggered']},sc={v4_uni_real['p3_stats']['scaled']})",
            ),
            _row(
                "15_V5D_UNIFIED_LIQ_40%_BRUTAL_REALITY (+P3, 6y)",
                v5d_uni_40_real["r_pre"], v5d_uni_40_real["r_post"],
                total_tax=v5d_uni_40_real["total_tax_inr"],
                exit_load=v5d_uni_40_real["arb_exit_load_inr"],
                stamp_inr=v5d_uni_40_real["arb_stamp_inr"],
                arb_avg_w=v5d_uni_40_real["arb_avg_w"],
                note=f"Full MTF+T1+Drift | P3(ex={v5d_uni_40_real['p3_stats']['executed']}/{v5d_uni_40_real['p3_stats']['triggered']},sc={v5d_uni_40_real['p3_stats']['scaled']}) | P(>v4_real post={p_real_vs_v4_post}%)",
            ),
        ])

        daily_cols.update({
            "v3_uni": uni_v3_orig.reindex(idx10),
            "v4_uni_pre": v4_uni["r_pre"].reindex(idx10),
            "v4_uni_post": v4_uni["r_post"].reindex(idx10),
            "v5d_uni_40_pre": v5d_uni_40["r_pre"].reindex(idx10),
            "v5d_uni_40_post": v5d_uni_40["r_post"].reindex(idx10),
            "v4_uni_real_pre": v4_uni_real["r_pre"].reindex(idx10),
            "v4_uni_real_post": v4_uni_real["r_post"].reindex(idx10),
            "v5d_uni_40_real_pre": v5d_uni_40_real["r_pre"].reindex(idx10),
            "v5d_uni_40_real_post": v5d_uni_40_real["r_post"].reindex(idx10),
        })

    out = pd.DataFrame(rows)
    out.to_csv(OUT_AUDIT, index=False)

    daily = pd.DataFrame(daily_cols)
    daily.to_csv(OUT_DAILY)

    years = list(range(2016, 2027))
    yoy = build_yoy_table(daily_cols, years)
    yoy.to_csv(OUT_YOY, index=False)

    pd.set_option("display.max_columns", 25)
    pd.set_option("display.width", 280)
    print("\n=== CANONICAL 4-POD v5.0 AUDIT SUMMARY ===")
    print(out.to_string(index=False))
    print("\n=== YEAR-ON-YEAR COMPARISON (2016-2026, %) ===")
    print(yoy.to_string(index=False))
    print(f"\nSaved -> {OUT_AUDIT}, {OUT_DAILY}, {OUT_YOY}")


if __name__ == "__main__":
    main()
