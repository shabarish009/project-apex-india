"""
Project APEX-India — Live-Verified Zerodha Reality Master Audit (V3, V4, V5, Pod 2 MTF, Dual Metals).

Enforces 100% live-verified Zerodha MTF, CDSL, and SEBI settlement rules simultaneously:
  1. MTF Interest = 0.04%/day * exact calendar days (including weekends & public holidays).
  2. CDSL MTF Pledge ₹17.70 + Unpledge ₹17.70 = ₹35.40/leg + ₹40 RT brok + 0.015% buy stamp
     + 0.005% sell STT/exchange/SEBI/GST + 5 bps RT spread.
  3. CNC -> MTF same-day funding ALLOWED at 80% EPI (20% settles T+1).
  4. MTF -> MTF same-day sell/buy BLOCKED on the same symbol + MTF exit margin locked until T+1.
  5. Daily weight drift between rebalances (zero silent daily zero-cost rebalancing).
  6. Exact unified account-level FIFO IndiaFIFOTaxLedger(use_historical_rates=True) with Sec 70-74 setoff.

Zero edits to Frozen v3.0 or Canonical v4.0. Strict 0.00e+00 causality perturbation gate enforced.

Outputs:
  - results/india_zerodha_reality_audit.csv
  - results/india_zerodha_reality_yoy.csv
"""
from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from src.apex_india_3l_shadow import DEFAULT_CAPITAL_INR, default_zerodha_mtf_snapshot, evaluate_pod3_ind_on_rip
from src.india_tax_ledger import IndiaFIFOTaxLedger, indian_fy
from src.nse_bhavcopy_loader import load_complete_bhavcopy_panel, load_nifty50_official
from research.run_apex_diagonal_round1 import ETF_ONE_WAY_COST, KITE_DAILY, block_bootstrap_p_beat, calc_metrics
from research.run_india_canonical_4pod_v4_audit import (
    CACHE_5M,
    ETF_POD3_SPREAD_RT,
    MTF_BROK_RT_INR,
    MTF_DAILY_RATE,
    STOCK_ONE_WAY_COST,
    sanitize_panel_goldbees,
)
from research.run_india_canonical_4pod_v5_audit import _n50_post, _row, build_yoy_table

OUT_AUDIT = REPO / "results" / "india_zerodha_reality_audit.csv"
OUT_YOY = REPO / "results" / "india_zerodha_reality_yoy.csv"

MTF_PLEDGE_UNPLEDGE_INR = 35.40    # ₹17.70 pledge + ₹17.70 unpledge (verified live Zerodha)
MTF_STAMP_AND_EXIT_RATE = 0.00020  # 0.015% buy stamp + 0.005% sell STT/exchange/SEBI/GST
CNC_DP_CHARGE_INR = 15.34          # ₹13 + 18% GST verified live Zerodha CNC DP
JUNIORBEES_MTF_MARGIN = 0.20       # 20.00% verified live Zerodha MTF margin for JUNIORBEES
LIQ_ANNUAL_YIELD = 0.0625
LIQ_MIN_TRADE_INR = 5_000.0


def simulate_zerodha_reality_unified(
    panel: dict[str, Any],
    nifty: pd.Series,
    kite_gold: pd.Series,
    silver_tr_series: pd.Series,
    k5m: pd.DataFrame | None = None,
    include_pod3: bool = True,
    pod1_w: float = 0.56,
    pod2_w: float = 0.24,
    pod4_w: float = 0.20,
    sweep_mode: str = "none",      # "none", "reserve_40", "jit_0", "core_arb_685", "core_liq_625"
    pod2_mtf_x: float = 1.0,       # 1.0 = CNC, 1.5 or 2.0 = Zerodha MTF during [T-2, T+5]
    use_dual_metals: bool = False, # True = 50/50 GOLDBEES + SILVERBEES (> SMA126)
    weekday_only_pod3: bool = False,  # Mechanical cost filter: skip Fri/pre-holiday MTF (nights >= 2)
    start_date: str = "2021-01-01",
    start_capital_inr: float = DEFAULT_CAPITAL_INR,
) -> dict[str, Any]:
    cal = panel["cal"]
    r_cc, r_co, r_oc = panel["r_cc"], panel["r_co"], panel["r_oc"]
    tr_px, raw_c, tval = panel["tr_px"], panel["raw_c"], panel["tval"]
    gold, jb = panel["etfs"]["GOLDBEES"], panel["etfs"]["JUNIORBEES"]

    vol60 = r_cc.rolling(60, min_periods=40).std().shift(1) * np.sqrt(252.0)
    med_tval = tval.rolling(60, min_periods=40).median().shift(1)
    base_ok = raw_c.shift(1).notna() & (raw_c.shift(1) >= 50.0) & (vol60 <= 0.80) & (vol60 > 0.05)
    liq_rank = med_tval.where(base_ok).rank(axis=1, ascending=False)
    elig_ex30 = (liq_rank >= 31) & (liq_rank <= 125)
    sma200 = tr_px.rolling(200, min_periods=120).mean().shift(1)
    breadth = (tr_px.shift(1) > sma200).where(elig_ex30).mean(axis=1).fillna(0.5)

    neg_r = r_cc.clip(upper=0.0)
    down_vol60 = np.sqrt((neg_r ** 2).rolling(60, min_periods=40).mean()).shift(1) * np.sqrt(252.0)
    r6 = tr_px.shift(10) / tr_px.shift(126) - 1.0
    r12 = tr_px.shift(10) / tr_px.shift(252) - 1.0
    r5 = tr_px / tr_px.shift(5) - 1.0
    vr5 = (r5.rolling(126, min_periods=60).var().shift(1) / (5.0 * r_cc.rolling(126, min_periods=60).var().shift(1).replace(0, np.nan))).clip(0.2, 2.5)
    vr_gate = (vr5 - 0.85).clip(lower=0.0)
    near_52w = (tr_px.shift(1) / tr_px.rolling(252, min_periods=120).max().shift(1)).clip(0.0, 1.0)
    sc_master = ((near_52w ** 2) * ((0.5 * r6 + 0.5 * r12) / down_vol60.replace(0, np.nan)) * vr_gate).where(r6 > 0.0, np.nan)

    nifty_aligned = nifty.reindex(cal).ffill()
    gold_tr = kite_gold.reindex(cal).ffill()
    gold_cc = gold_tr.pct_change(fill_method=None).fillna(0.0).values
    gold_co = gold["r_co"].reindex(cal).fillna(0.0).values
    gold_oc = gold["r_oc"].reindex(cal).fillna(0.0).values
    gold_px = gold_tr.values
    gold_open_px = (gold_tr.shift(1) * (1.0 + gold["r_co"].reindex(cal).fillna(0.0))).ffill().values

    silv_tr = silver_tr_series.reindex(cal)
    silv_cc = silv_tr.pct_change(fill_method=None).fillna(0.0).values
    silv_px = silv_tr.ffill().values
    silv_sma126 = silv_tr.rolling(126, min_periods=126).mean()

    jb_tr = jb["tr_px"].reindex(cal).ffill()
    jb_cc = jb_tr.pct_change(fill_method=None).fillna(0.0).values
    jb_px = jb_tr.values

    nifty_ok = nifty_aligned.shift(1) > nifty_aligned.rolling(200).mean().shift(1)
    gold_up = gold_tr.ewm(span=20, adjust=False).mean().shift(1) > gold_tr.ewm(span=60, adjust=False).mean().shift(1)
    gold_sma126 = gold_tr.rolling(126, min_periods=126).mean()

    m_chg = cal.to_series().dt.month.ne(cal.to_series().dt.month.shift(1)).fillna(False).values
    wk_chg = cal.to_series().dt.isocalendar().week.ne(cal.to_series().dt.isocalendar().week.shift(1)).fillna(False).values
    ym = cal.to_period("M")
    in_sip_t2 = ((cal.to_series().groupby(ym).cumcount(ascending=False) <= 1) | ((cal.to_series().groupby(ym).cumcount() + 1) <= 5)).values

    p4_g_sig = np.zeros(len(cal), dtype=np.float64)
    p4_s_sig = np.zeros(len(cal), dtype=np.float64)
    p4_split_active = np.zeros(len(cal), dtype=bool)
    cur_g, cur_s, cur_split = 0.0, 0.0, False
    for i in range(len(cal)):
        if m_chg[i] or i == 254:
            if pd.notna(gold_tr.iloc[i]) and pd.notna(gold_sma126.iloc[i]):
                cur_g = 1.0 if float(gold_tr.iloc[i]) > float(gold_sma126.iloc[i]) else 0.0
            if use_dual_metals and pd.notna(silv_tr.iloc[i]) and pd.notna(silv_sma126.iloc[i]):
                cur_split = True
                cur_s = 1.0 if float(silv_tr.iloc[i]) > float(silv_sma126.iloc[i]) else 0.0
            else:
                cur_split = False
                cur_s = 0.0
        p4_g_sig[i] = cur_g
        p4_s_sig[i] = cur_s
        p4_split_active[i] = cur_split

    n_id = b_id = nb_e1520 = nb_x0920 = bb_e1520 = bb_x0920 = k5m_exit_dt = None
    if include_pod3 and k5m is not None:
        p_o920 = k5m[k5m["hhmm"] == "09:20"].pivot(index="date", columns="symbol", values="open").sort_index()
        p_c920 = k5m[k5m["hhmm"] == "09:20"].pivot(index="date", columns="symbol", values="close").sort_index()
        p_c1520 = k5m[k5m["hhmm"] == "15:20"].pivot(index="date", columns="symbol", values="close").sort_index()
        n_id = (p_c1520["NIFTY50"] / p_o920["NIFTY50"] - 1.0).reindex(cal)
        b_id = (p_c1520["BANKNIFTY"] / p_o920["BANKNIFTY"] - 1.0).reindex(cal)
        nb_e1520 = p_c1520["NIFTYBEES"].reindex(cal)
        bb_e1520 = p_c1520["BANKBEES"].reindex(cal)
        # Exact next-session exit date alignment (fixes Diwali Muhurat shift(-1) mismatch!)
        exit_dt_s = pd.Series(p_c920.index, index=p_c920.index).shift(-1)
        k5m_exit_dt = exit_dt_s.reindex(cal)
        nb_x0920 = p_c920["NIFTYBEES"].shift(-1).reindex(cal)
        bb_x0920 = p_c920["BANKBEES"].shift(-1).reindex(cal)

    syms = list(r_cc.columns)
    sym_idx = {s: j for j, s in enumerate(syms)}
    n_syms = len(syms)
    co_mat, oc_mat = r_co.fillna(0.0).values, r_oc.fillna(0.0).values
    tr_open_mat = (tr_px.shift(1).ffill() * (1.0 + r_co.fillna(0.0))).ffill().values

    start_i = max(255, int(np.searchsorted(cal.values, np.datetime64(pd.Timestamp(start_date)), side="left")))

    W_p1_prev = np.zeros(n_syms + 1, dtype=np.float64)
    w_p2_prev = 0.0
    w_p4g_prev = 0.0
    w_p4s_prev = 0.0
    cur_picks: list[str] = []

    eq_pre = float(start_capital_inr)
    eq_post = float(start_capital_inr)
    r_pre_arr = np.zeros(len(cal), dtype=np.float64)
    r_post_arr = np.zeros(len(cal), dtype=np.float64)

    ledger = IndiaFIFOTaxLedger(use_historical_rates=True)
    qty_held: dict[str, float] = {}
    paid_fys: set[str] = set()
    snap = default_zerodha_mtf_snapshot()
    p3_stats = {"triggered": 0, "executed": 0, "rejected": 0, "scaled": 0, "blocked_same_day": 0}
    extra_costs_inr = 0.0

    from collections import deque as _deque
    arb_lots: _deque[list[Any]] = _deque()
    liq_nav = 100.0
    liq_qty = 0.0
    liq_w_sum = 0.0
    p1_gold_qty_held = 0.0
    p4_gold_qty_held = 0.0

    prev_mtf_sold_n = False
    prev_mtf_sold_b = False
    prev_mtf_mgn_locked_w = 0.0

    for i in range(start_i, len(cal)):
        dt_i = cal[i]
        cal_days_from_prev = max(1, int((dt_i - cal[i - 1]).days))
        cur_fy, prev_fy = indian_fy(dt_i), indian_fy(cal[i - 1])
        tax_drag = 0.0
        if i > start_i and cur_fy != prev_fy and prev_fy not in paid_fys:
            paid_fys.add(prev_fy)
            sched = {r["fy"]: r["total_tax_inr"] for r in ledger.compute_fy_tax_schedule()}
            due = float(sched.get(prev_fy, 0.0))
            if due > 0.0 and eq_post > 10_000.0:
                tax_drag = min(0.50, due / eq_post)
                eq_post -= due

        # 1. Pod 1 NEXT_OPEN
        r_p1_on = float(np.dot(W_p1_prev[:-1], co_mat[i])) + float(W_p1_prev[-1] * gold_co[i])
        W_p1_new = W_p1_prev.copy()
        rebal_p1 = bool(m_chg[i] or wk_chg[i] or i == start_i)
        if rebal_p1:
            b = float(breadth.iloc[i])
            n_ok = bool(nifty_ok.iloc[i])
            if n_ok and b >= 0.45:
                eq_alloc, g_alloc = pod1_w, 0.0
            elif n_ok or b >= 0.35:
                eq_alloc, g_alloc = pod1_w * 0.5, (pod1_w * 0.25 if bool(gold_up.iloc[i]) else 0.0)
            else:
                eq_alloc, g_alloc = 0.0, (pod1_w * 0.5 if bool(gold_up.iloc[i]) else 0.0)
            if m_chg[i] or i == start_i or (eq_alloc > 0.0 and len(cur_picks) == 0):
                sc = sc_master.iloc[i].where(elig_ex30.iloc[i]).dropna()
                cur_picks = sc.nlargest(8).index.tolist() if len(sc) >= 8 else []
            W_p1_new = np.zeros(n_syms + 1, dtype=np.float64)
            if eq_alloc > 0.0 and cur_picks:
                iv = 1.0 / down_vol60.loc[dt_i, cur_picks].clip(lower=0.10)
                for s, wv in ((iv / iv.sum()) * eq_alloc).items():
                    W_p1_new[sym_idx[s]] = float(wv)
            W_p1_new[-1] = g_alloc

        dW1 = W_p1_new - W_p1_prev
        p1_sells = int((dW1 < -1e-6).sum())
        p1_cost_pre = float(np.abs(dW1[:-1]).sum()) * STOCK_ONE_WAY_COST + abs(dW1[-1]) * ETF_ONE_WAY_COST + (p1_sells * CNC_DP_CHARGE_INR) / max(eq_pre, 50_000.0)
        p1_cost_post = float(np.abs(dW1[:-1]).sum()) * STOCK_ONE_WAY_COST + abs(dW1[-1]) * ETF_ONE_WAY_COST + (p1_sells * CNC_DP_CHARGE_INR) / max(eq_post, 50_000.0)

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
                # CBDT Circular 768: single unified ISIN "GOLDBEES" FIFO queue across Pod 1 + Pod 4!
                tgt_g1 = (eq_open * float(W_p1_new[-1])) / px_g
                dq_g1 = tgt_g1 - p1_gold_qty_held
                if dq_g1 < -1e-9:
                    ledger.record_sell("GOLDBEES", dt_i, -dq_g1, px_g)
                elif dq_g1 > 1e-9:
                    ledger.record_buy("GOLDBEES", dt_i, dq_g1, px_g, is_equity_stt=False)
                p1_gold_qty_held = tgt_g1

        r_p1_id = float(np.dot(W_p1_new[:-1], oc_mat[i])) + float(W_p1_new[-1] * gold_oc[i])
        r_p1_day_pre = (1.0 + r_p1_on) * (1.0 - p1_cost_pre) * (1.0 + r_p1_id) - 1.0
        r_p1_day_post = (1.0 + r_p1_on) * (1.0 - p1_cost_post) * (1.0 + r_p1_id) - 1.0

        # 2. Pod 2 + Pod 4
        r_p2_gross = w_p2_prev * float(jb_cc[i])
        p2_mtf_int_day = 0.0
        if pod2_mtf_x > 1.0 and w_p2_prev > 1e-6:
            p2_mtf_int_day = w_p2_prev * (1.0 - JUNIORBEES_MTF_MARGIN) * MTF_DAILY_RATE * cal_days_from_prev
            extra_costs_inr += eq_pre * p2_mtf_int_day

        r_p4_gross = w_p4g_prev * float(gold_cc[i]) + w_p4s_prev * float(silv_cc[i])
        w_p2_new = (pod2_w * pod2_mtf_x) if bool(in_sip_t2[i]) else 0.0
        if bool(p4_split_active[i - 1]):
            w_p4g_new = (pod4_w * 0.5) * float(p4_g_sig[i - 1])
            w_p4s_new = (pod4_w * 0.5) * float(p4_s_sig[i - 1])
        else:
            w_p4g_new = pod4_w * float(p4_g_sig[i - 1])
            w_p4s_new = 0.0

        dw2, dw4g, dw4s = w_p2_new - w_p2_prev, w_p4g_new - w_p4g_prev, w_p4s_new - w_p4s_prev
        p2_cost_pre = p2_mtf_int_day
        p2_cost_post = p2_mtf_int_day
        p2_mtf_exit_locked_w = 0.0
        if abs(dw2) > 1e-6:
            if pod2_mtf_x > 1.0:
                fix_inr = 20.0 + 17.70
                rate = ETF_ONE_WAY_COST + (0.00015 if dw2 > 0 else 0.00005)
                extra_costs_inr += eq_pre * (abs(dw2) * rate) + fix_inr
                p2_cost_pre += abs(dw2) * rate + fix_inr / max(eq_pre, 50_000.0)
                p2_cost_post += abs(dw2) * rate + fix_inr / max(eq_post, 50_000.0)
                if dw2 < 0.0:
                    p2_mtf_exit_locked_w = (-dw2) * JUNIORBEES_MTF_MARGIN
            else:
                dp = CNC_DP_CHARGE_INR if dw2 < -1e-6 else 0.0
                p2_cost_pre += abs(dw2) * ETF_ONE_WAY_COST + dp / max(eq_pre, 50_000.0)
                p2_cost_post += abs(dw2) * ETF_ONE_WAY_COST + dp / max(eq_post, 50_000.0)

        p4_sells = int(dw4g < -1e-6) + int(dw4s < -1e-6)
        p4_cost_pre = (abs(dw4g) + abs(dw4s)) * ETF_ONE_WAY_COST + (p4_sells * CNC_DP_CHARGE_INR) / max(eq_pre, 50_000.0)
        p4_cost_post = (abs(dw4g) + abs(dw4s)) * ETF_ONE_WAY_COST + (p4_sells * CNC_DP_CHARGE_INR) / max(eq_post, 50_000.0)

        if abs(dw2) > 1e-6 and np.isfinite(jb_px[i]) and jb_px[i] > 0:
            tgt_j = (eq_post * w_p2_new) / float(jb_px[i])
            prv_j = qty_held.get("JUNIORBEES", 0.0)
            if tgt_j < prv_j - 1e-9:
                ledger.record_sell("JUNIORBEES", dt_i, prv_j - tgt_j, float(jb_px[i]))
            elif tgt_j > prv_j + 1e-9:
                ledger.record_buy("JUNIORBEES", dt_i, tgt_j - prv_j, float(jb_px[i]), is_equity_stt=True)
            qty_held["JUNIORBEES"] = tgt_j
        if abs(dw4g) > 1e-6 and np.isfinite(gold_px[i]) and gold_px[i] > 0:
            # CBDT Circular 768: single unified ISIN "GOLDBEES" FIFO queue across Pod 1 + Pod 4!
            tgt_g4 = (eq_post * w_p4g_new) / float(gold_px[i])
            dq_g4 = tgt_g4 - p4_gold_qty_held
            if dq_g4 < -1e-9:
                ledger.record_sell("GOLDBEES", dt_i, -dq_g4, float(gold_px[i]))
            elif dq_g4 > 1e-9:
                ledger.record_buy("GOLDBEES", dt_i, dq_g4, float(gold_px[i]), is_equity_stt=False)
            p4_gold_qty_held = tgt_g4
        if abs(dw4s) > 1e-6 and np.isfinite(silv_px[i]) and silv_px[i] > 0:
            tgt_s4 = (eq_post * w_p4s_new) / float(silv_px[i])
            prv_s4 = qty_held.get("SILVERBEES_P4", 0.0)
            if tgt_s4 < prv_s4 - 1e-9:
                ledger.record_sell("SILVERBEES_P4", dt_i, prv_s4 - tgt_s4, float(silv_px[i]))
            elif tgt_s4 > prv_s4 + 1e-9:
                ledger.record_buy("SILVERBEES_P4", dt_i, tgt_s4 - prv_s4, float(silv_px[i]), is_equity_stt=False)
            qty_held["SILVERBEES_P4"] = tgt_s4

        # 3. Cash, Optional LIQUIDCASE Sweep & Zerodha Settlement
        p2_cash_used_w = (w_p2_new * JUNIORBEES_MTF_MARGIN) if pod2_mtf_x > 1.0 else w_p2_new
        core_cash_used_w = float(W_p1_new.sum()) + p2_cash_used_w + w_p4g_new + w_p4s_new
        core_notional_w = float(W_p1_new.sum()) + w_p2_new + w_p4g_new + w_p4s_new
        free_cash_w = max(0.0, 1.0 - core_cash_used_w)

        t0_cnc_sells_w = (
            float(np.maximum(0.0, -dW1).sum())
            + (max(0.0, -dw2) if pod2_mtf_x <= 1.0 else 0.0)
            + max(0.0, -dw4g)
            + max(0.0, -dw4s)
        )
        cnc_20pct_lock_w = 0.20 * t0_cnc_sells_w

        liq_day_ret = liq_cost_pre = liq_cost_post = liq_sell_w_t0 = 0.0
        is_arb_mf = sweep_mode == "core_arb_685"
        sweep_active = sweep_mode in ("reserve_40", "jit_0", "core_arb_685", "core_liq_625")
        if sweep_active:
            sweep_yield = 0.0685 if is_arb_mf else LIQ_ANNUAL_YIELD
            liq_daily_r = sweep_yield / 252.0
            liq_prev_val = liq_qty * liq_nav
            liq_nav *= (1.0 + liq_daily_r)
            if liq_qty > 0.0:
                liq_day_ret = min(1.0, liq_prev_val / max(eq_pre, 1.0)) * liq_daily_r

        n_raw = float(n_id.iloc[i]) if (include_pod3 and n_id is not None and pd.notna(n_id.iloc[i])) else 0.0
        b_raw = float(b_id.iloc[i]) if (include_pod3 and b_id is not None and pd.notna(b_id.iloc[i])) else 0.0
        # Exact calendar nights to actual next k5m exit session (fixes Diwali Muhurat shift(-1)!)
        actual_exit_dt = (
            k5m_exit_dt.iloc[i]
            if (k5m_exit_dt is not None and pd.notna(k5m_exit_dt.iloc[i]))
            else cal[min(i + 1, len(cal) - 1)]
        )
        nights_to_exit = max(1, int((pd.Timestamp(actual_exit_dt) - dt_i).days))
        skip_wknd = bool(weekday_only_pod3 and nights_to_exit >= 2)
        n_eff = -1.0 if (prev_mtf_sold_n or skip_wknd) else n_raw
        b_eff = -1.0 if (prev_mtf_sold_b or skip_wknd) else b_raw
        n_trig_today = include_pod3 and (n_eff > 0.0075)
        b_trig_today = include_pod3 and (b_eff > 0.0100)
        if include_pod3 and ((n_raw > 0.0075 and prev_mtf_sold_n) or (b_raw > 0.0100 and prev_mtf_sold_b)):
            p3_stats["blocked_same_day"] += 1

        if sweep_mode in ("core_arb_685", "core_liq_625"):
            tgt_liq_w = max(0.0, free_cash_w)
        elif sweep_mode == "reserve_40":
            tgt_liq_w = max(0.0, free_cash_w - prev_mtf_mgn_locked_w - p2_mtf_exit_locked_w - 0.40)
        elif sweep_mode == "jit_0":
            if n_trig_today or b_trig_today:
                req_mgn_w = (0.75 * 0.20 if n_trig_today else 0.0) + (0.75 * 0.265 if b_trig_today else 0.0)
                req_usable_w = req_mgn_w / 0.90
                cur_liq_w = (liq_qty * liq_nav) / max(eq_pre, 1.0)
                cur_unsw_w = max(0.0, free_cash_w - cur_liq_w - cnc_20pct_lock_w - prev_mtf_mgn_locked_w - p2_mtf_exit_locked_w)
                need_sell_w = min(cur_liq_w, max(0.0, req_usable_w - cur_unsw_w) / 0.80)
                tgt_liq_w = max(0.0, cur_liq_w - need_sell_w)
            else:
                tgt_liq_w = max(0.0, free_cash_w - prev_mtf_mgn_locked_w - p2_mtf_exit_locked_w)
        else:
            tgt_liq_w = 0.0

        if sweep_active:
            tgt_liq_qty = (eq_pre * tgt_liq_w) / liq_nav
            dq = tgt_liq_qty - liq_qty
            if abs(dq * liq_nav) >= LIQ_MIN_TRADE_INR or (sweep_mode == "jit_0" and (n_trig_today or b_trig_today) and dq < -1e-6):
                if dq > 0.0:
                    bval = dq * liq_nav
                    fee = bval * (0.00005 if is_arb_mf else ETF_ONE_WAY_COST)
                    extra_costs_inr += fee
                    liq_cost_pre += fee / max(eq_pre, 1.0)
                    liq_cost_post += fee / max(eq_post, 1.0)
                    if is_arb_mf:
                        arb_lots.append([dt_i, dq])
                    ledger.record_buy(
                        "ARB_FUND_V5" if is_arb_mf else "LIQUIDCASE_V5",
                        dt_i,
                        dq * (eq_post / max(eq_pre, 1.0)),
                        liq_nav,
                        is_equity_stt=is_arb_mf,
                    )
                    liq_qty = tgt_liq_qty
                elif dq < 0.0:
                    sell_qty = -dq
                    sval = sell_qty * liq_nav
                    liq_sell_w_t0 = sval / max(eq_pre, 1.0)
                    if is_arb_mf:
                        rem = sell_qty
                        fee = 0.0
                        while rem > 1e-9 and arb_lots:
                            b_dt, b_q = arb_lots[0]
                            take = min(rem, b_q)
                            if int((dt_i - b_dt).days) < 15:
                                fee += (take * liq_nav) * 0.0025
                            if take >= b_q - 1e-9:
                                arb_lots.popleft()
                            else:
                                arb_lots[0][1] = b_q - take
                            rem -= take
                    else:
                        fee = sval * ETF_ONE_WAY_COST + CNC_DP_CHARGE_INR
                    extra_costs_inr += fee
                    liq_cost_pre += fee / max(eq_pre, 1.0)
                    liq_cost_post += fee / max(eq_post, 1.0)
                    ledger.record_sell(
                        "ARB_FUND_V5" if is_arb_mf else "LIQUIDCASE_V5",
                        dt_i,
                        sell_qty * (eq_post / max(eq_pre, 1.0)),
                        liq_nav,
                    )
                    liq_qty = tgt_liq_qty

        actual_liq_w = min(free_cash_w, (liq_qty * liq_nav) / max(eq_pre, 1.0)) if liq_qty > 0.0 else 0.0
        liq_w_sum += actual_liq_w
        usable_mtf_cash_w = max(0.0, free_cash_w - actual_liq_w - cnc_20pct_lock_w - 0.20 * liq_sell_w_t0 - prev_mtf_mgn_locked_w - p2_mtf_exit_locked_w)

        # 4. Pod 3 MTF
        r_p3_pre = r_p3_post = 0.0
        next_mtf_sold_n = next_mtf_sold_b = False
        next_mtf_mgn_locked_w = 0.0
        if include_pod3 and n_id is not None and pd.notna(n_id.iloc[i]) and pd.notna(b_id.iloc[i]):
            res = evaluate_pod3_ind_on_rip(
                n_eff, b_eff,
                free_cash_inr=eq_pre * usable_mtf_cash_w,
                core_invested_inr=eq_pre * core_notional_w,
                capital_inr=eq_pre,
                overlay_x=1.50,
                mtf_snapshot=snap,
            )
            if n_raw > 0.0075 or b_raw > 0.0100:
                p3_stats["triggered"] += 1
                if res["total_overlay_notional_inr"] > 0.0:
                    p3_stats["executed"] += 1
                    if res["scale_factor"] < 0.9999:
                        p3_stats["scaled"] += 1
                    n_not, b_not = float(res["niftybees_notional_inr"]), float(res["bankbees_notional_inr"])
                    mgn_used = float(res["mtf_cash_margin_required_inr"])
                    tot_not = n_not + b_not
                    funded = max(0.0, tot_not - mgn_used)
                    n_legs = int(n_not > 0) + int(b_not > 0)
                    next_mtf_sold_n, next_mtf_sold_b = n_not > 0, b_not > 0
                    next_mtf_mgn_locked_w = mgn_used / max(eq_pre, 1.0)

                    pnl_pre = 0.0
                    next_dt = pd.Timestamp(actual_exit_dt)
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

                    nights = nights_to_exit
                    fixed_leg_inr = n_legs * (MTF_BROK_RT_INR + MTF_PLEDGE_UNPLEDGE_INR)
                    prop_cost = tot_not * (ETF_POD3_SPREAD_RT + MTF_STAMP_AND_EXIT_RATE) + funded * MTF_DAILY_RATE * nights
                    r_p3_pre = (pnl_pre - prop_cost - fixed_leg_inr) / max(eq_pre, 50_000.0)
                    r_p3_post = (pnl_pre - prop_cost) / max(eq_pre, 50_000.0) - fixed_leg_inr / max(eq_post, 50_000.0)
                else:
                    p3_stats["rejected"] += 1

        prev_mtf_sold_n, prev_mtf_sold_b, prev_mtf_mgn_locked_w = next_mtf_sold_n, next_mtf_sold_b, next_mtf_mgn_locked_w

        # 5. Combine & drift weights
        r_tot_pre = r_p1_day_pre + r_p2_gross + r_p4_gross - p2_cost_pre - p4_cost_pre + (liq_day_ret - liq_cost_pre) + r_p3_pre
        r_tot_post_raw = r_p1_day_post + r_p2_gross + r_p4_gross - p2_cost_post - p4_cost_post + (liq_day_ret - liq_cost_post) + r_p3_post
        r_tot_post = (1.0 - tax_drag) * (1.0 + r_tot_post_raw) - 1.0
        r_pre_arr[i], r_post_arr[i] = r_tot_pre, r_tot_post
        eq_pre *= (1.0 + r_tot_pre)
        eq_post *= (1.0 + r_tot_post_raw)

        denom = max(0.25, 1.0 + r_tot_pre)
        W_p1_dr = W_p1_new.copy()
        if rebal_p1:
            W_p1_dr[:-1] = W_p1_new[:-1] * (1.0 + oc_mat[i]) / denom
            W_p1_dr[-1] = W_p1_new[-1] * (1.0 + gold_oc[i]) / denom
        else:
            W_p1_dr[:-1] = W_p1_new[:-1] * (1.0 + co_mat[i]) * (1.0 + oc_mat[i]) / denom
            W_p1_dr[-1] = W_p1_new[-1] * (1.0 + gold_co[i]) * (1.0 + gold_oc[i]) / denom
        W_p1_prev = W_p1_dr
        w_p2_prev = (w_p2_new * (1.0 + float(jb_cc[i])) / denom) if (w_p2_new > 0 and abs(dw2) <= 1e-6) else w_p2_new
        w_p4g_prev = (w_p4g_new * (1.0 + float(gold_cc[i])) / denom) if (w_p4g_new > 0 and abs(dw4g) <= 1e-6) else w_p4g_new
        w_p4s_prev = (w_p4s_new * (1.0 + float(silv_cc[i])) / denom) if (w_p4s_new > 0 and abs(dw4s) <= 1e-6) else w_p4s_new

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
        "total_tax_inr": total_tax,
        "extra_costs_inr": extra_costs_inr,
        "liq_avg_w": liq_w_sum / n_days,
        "p3_stats": p3_stats,
    }


def main() -> None:
    t0 = time.time()
    panel_raw = load_complete_bhavcopy_panel()
    nifty = load_nifty50_official(panel_raw["cal"])
    kite_raw = pd.read_parquet(KITE_DAILY)
    kite_gold = kite_raw[kite_raw["symbol"] == "GOLDBEES"].set_index("date")["close"].sort_index()
    panel = sanitize_panel_goldbees(panel_raw, kite_gold)
    k5m = pd.read_parquet(CACHE_5M)

    bhav = pd.read_parquet(REPO / "data" / "nse_cache" / "nse_eq_bhavcopy_full_2015_2026.parquet", columns=["date", "symbol", "close", "prev_close"])
    silv_df = bhav[bhav["symbol"] == "SILVERBEES"].drop_duplicates("date", keep="last").sort_values("date").set_index("date")
    silv_r = (silv_df["close"] / silv_df["prev_close"] - 1.0).clip(-0.5, 0.5)
    silver_tr = (1.0 + silv_r.fillna(0.0)).cumprod() * float(silv_df["close"].iloc[0])

    cal = panel["cal"]
    n50_10 = nifty.reindex(cal).ffill().pct_change(fill_method=None).fillna(0.0).iloc[255:]
    n50_6 = n50_10.loc["2021-01-01":]

    # 10.5y Core Reality (2016-2026, Single-ISIN GOLDBEES FIFO + Daily Weight Drift)
    c_v4 = simulate_zerodha_reality_unified(panel, nifty, kite_gold, silver_tr, include_pod3=False, start_date="2016-01-12")
    c_v5a = simulate_zerodha_reality_unified(panel, nifty, kite_gold, silver_tr, include_pod3=False, sweep_mode="core_arb_685", start_date="2016-01-12")
    c_v5d = simulate_zerodha_reality_unified(panel, nifty, kite_gold, silver_tr, include_pod3=False, sweep_mode="core_liq_625", start_date="2016-01-12")

    # 6y Apples-to-Apples Reality (2021-2026): Core 0x vs Unified +P3 (All Days & Weekday-Only)
    c6_v4 = simulate_zerodha_reality_unified(panel, nifty, kite_gold, silver_tr, include_pod3=False, start_date="2021-01-01")
    c6_v5a = simulate_zerodha_reality_unified(panel, nifty, kite_gold, silver_tr, include_pod3=False, sweep_mode="core_arb_685", start_date="2021-01-01")
    c6_v5d = simulate_zerodha_reality_unified(panel, nifty, kite_gold, silver_tr, include_pod3=False, sweep_mode="core_liq_625", start_date="2021-01-01")
    u_v4 = simulate_zerodha_reality_unified(panel, nifty, kite_gold, silver_tr, k5m=k5m, start_date="2021-01-01")
    u_v4_wk = simulate_zerodha_reality_unified(panel, nifty, kite_gold, silver_tr, k5m=k5m, weekday_only_pod3=True, start_date="2021-01-01")
    u_v3 = simulate_zerodha_reality_unified(panel, nifty, kite_gold, silver_tr, k5m=k5m, pod1_w=0.70, pod2_w=0.30, pod4_w=0.0, start_date="2021-01-01")
    u_v3_wk = simulate_zerodha_reality_unified(panel, nifty, kite_gold, silver_tr, k5m=k5m, pod1_w=0.70, pod2_w=0.30, pod4_w=0.0, weekday_only_pod3=True, start_date="2021-01-01")
    u_v5d = simulate_zerodha_reality_unified(panel, nifty, kite_gold, silver_tr, k5m=k5m, sweep_mode="reserve_40", start_date="2021-01-01")
    u_v5e = simulate_zerodha_reality_unified(panel, nifty, kite_gold, silver_tr, k5m=k5m, sweep_mode="jit_0", start_date="2021-01-01")
    u_p2_20 = simulate_zerodha_reality_unified(panel, nifty, kite_gold, silver_tr, k5m=k5m, pod2_mtf_x=2.0, start_date="2021-01-01")
    u_dual = simulate_zerodha_reality_unified(panel, nifty, kite_gold, silver_tr, k5m=k5m, use_dual_metals=True, start_date="2021-01-01")

    # Full-Input Causality Perturbation Gate (perturb r_cc, r_co, r_oc, nifty, kite_gold, AND k5m on >= 2024-01-01!)
    p_pert = dict(panel)
    for k in ("r_cc", "r_co", "r_oc"):
        df_k = panel[k].copy()
        df_k.loc[df_k.index >= "2024-01-01"] *= 1.37
        p_pert[k] = df_k
    n_pert = nifty.copy()
    n_pert.loc[n_pert.index >= "2024-01-01"] *= 1.43
    kg_p = kite_gold.copy()
    kg_p.loc[kg_p.index >= "2024-01-01"] *= 1.43
    k5m_p = k5m.copy()
    k5m_p.loc[pd.to_datetime(k5m_p["date"]) >= "2024-01-01", ["open", "close"]] *= 1.29
    u_v4_p = simulate_zerodha_reality_unified(p_pert, n_pert, kg_p, silver_tr, k5m=k5m_p, start_date="2021-01-01")
    drift = float((u_v4["r_pre"].loc[:"2023-12-31"] - u_v4_p["r_pre"].loc[:"2023-12-31"]).abs().max())
    print(f"Full-Input Causality Drift (<2024, r_cc+nifty+gold+k5m): {drift:.2e} (PASS={drift == 0.0})", flush=True)
    assert drift == 0.0

    rows = [
        _row("0_NIFTY50 (10.5y 2016-26)", n50_10, None, _n50_post(n50_10), note="10.5y Benchmark"),
        _row("1_V4_CORE_REALITY (10.5y, 0x)", c_v4["r_pre"], c_v4["r_post"], total_tax=c_v4["total_tax_inr"], note="Single-ISIN GOLDBEES + Drift"),
        _row("2_V5A_CORE_ARB_6.85%_REALITY (10.5y, 0x)", c_v5a["r_pre"], c_v5a["r_post"], total_tax=c_v5a["total_tax_inr"], exit_load=c_v5a["extra_costs_inr"], arb_avg_w=c_v5a["liq_avg_w"], note=f"10.5y CORE CHAMP (Coin MF) | P(>V4)={block_bootstrap_p_beat(c_v5a['r_post'], c_v4['r_post'])}%"),
        _row("3_V5D_CORE_LIQ_6.25%_REALITY (10.5y, 0x)", c_v5d["r_pre"], c_v5d["r_post"], total_tax=c_v5d["total_tax_inr"], exit_load=c_v5d["extra_costs_inr"], arb_avg_w=c_v5d["liq_avg_w"], note=f"10.5y 0d-Lag Kite ETF | P(>V4)={block_bootstrap_p_beat(c_v5d['r_post'], c_v4['r_post'])}%"),
        _row("4_NIFTY50 (6y 2021-26)", n50_6, None, _n50_post(n50_6), note="6y Benchmark"),
        _row("5_V4_CORE_REALITY (6y, 0x, 0% sweep)", c6_v4["r_pre"], c6_v4["r_post"], total_tax=c6_v4["total_tax_inr"], note="6y 0x Baseline"),
        _row("6_V5A_CORE_ARB_6.85%_REALITY (6y, 0x)", c6_v5a["r_pre"], c6_v5a["r_post"], total_tax=c6_v5a["total_tax_inr"], exit_load=c6_v5a["extra_costs_inr"], arb_avg_w=c6_v5a["liq_avg_w"], note=f"6y #1 CHAMP (0x Lev, Coin MF) | P(>V4_Uni)={block_bootstrap_p_beat(c6_v5a['r_post'], u_v4['r_post'])}%"),
        _row("7_V5D_CORE_LIQ_6.25%_REALITY (6y, 0x)", c6_v5d["r_pre"], c6_v5d["r_post"], total_tax=c6_v5d["total_tax_inr"], exit_load=c6_v5d["extra_costs_inr"], arb_avg_w=c6_v5d["liq_avg_w"], note=f"6y #1B 0d-Lag Kite ETF (0x Lev) | P(>V4_Uni)={block_bootstrap_p_beat(c6_v5d['r_post'], u_v4['r_post'])}%"),
        _row("8_V4_UNIFIED_REALITY_ALLDAYS (6y, +P3)", u_v4["r_pre"], u_v4["r_post"], total_tax=u_v4["total_tax_inr"], note=f"P3(ex={u_v4['p3_stats']['executed']},sc={u_v4['p3_stats']['scaled']},blk={u_v4['p3_stats']['blocked_same_day']})"),
        _row("9_V4_UNIFIED_REALITY_WEEKDAY_P3 (6y, +P3)", u_v4_wk["r_pre"], u_v4_wk["r_post"], total_tax=u_v4_wk["total_tax_inr"], note=f"Skip Fri/Hol MTF | P3(ex={u_v4_wk['p3_stats']['executed']},sc={u_v4_wk['p3_stats']['scaled']}) | P(>AllDays)={block_bootstrap_p_beat(u_v4_wk['r_post'], u_v4['r_post'])}%"),
        _row("10_V3_UNIFIED_REALITY_ALLDAYS (6y, +P3)", u_v3["r_pre"], u_v3["r_post"], total_tax=u_v3["total_tax_inr"], note=f"P3(ex={u_v3['p3_stats']['executed']},sc={u_v3['p3_stats']['scaled']},blk={u_v3['p3_stats']['blocked_same_day']})"),
        _row("11_V3_UNIFIED_REALITY_WEEKDAY_P3 (6y, +P3)", u_v3_wk["r_pre"], u_v3_wk["r_post"], total_tax=u_v3_wk["total_tax_inr"], note=f"Skip Fri/Hol MTF | P3(ex={u_v3_wk['p3_stats']['executed']},sc={u_v3_wk['p3_stats']['scaled']}) | P(>AllDays)={block_bootstrap_p_beat(u_v3_wk['r_post'], u_v3['r_post'])}%"),
        _row("12_V5D_UNIFIED_LIQ_40%Res_REALITY (6y)", u_v5d["r_pre"], u_v5d["r_post"], total_tax=u_v5d["total_tax_inr"], exit_load=u_v5d["extra_costs_inr"], arb_avg_w=u_v5d["liq_avg_w"], note=f"KILLED | P(>V4_Uni)={block_bootstrap_p_beat(u_v5d['r_post'], u_v4['r_post'])}%"),
        _row("13_V5E_UNIFIED_JIT_LIQ_REALITY (6y)", u_v5e["r_pre"], u_v5e["r_post"], total_tax=u_v5e["total_tax_inr"], exit_load=u_v5e["extra_costs_inr"], arb_avg_w=u_v5e["liq_avg_w"], note=f"KILLED | P(>V4_Uni)={block_bootstrap_p_beat(u_v5e['r_post'], u_v4['r_post'])}%"),
        _row("14_V4_UNIFIED_P2_MTF_2.0x (6y)", u_p2_20["r_pre"], u_p2_20["r_post"], total_tax=u_p2_20["total_tax_inr"], exit_load=u_p2_20["extra_costs_inr"], note=f"KILLED | P(>V4_Uni)={block_bootstrap_p_beat(u_p2_20['r_post'], u_v4['r_post'])}%"),
        _row("15_V4_UNIFIED_DUAL_METALS (6y)", u_dual["r_pre"], u_dual["r_post"], total_tax=u_dual["total_tax_inr"], note=f"KILLED | P(>V4_Uni)={block_bootstrap_p_beat(u_dual['r_post'], u_v4['r_post'])}%"),
    ]
    out_df = pd.DataFrame(rows)
    out_df.to_csv(OUT_AUDIT, index=False)

    yoy_df = build_yoy_table({
        "nifty50": n50_6,
        "v5a_core_6y_post": c6_v5a["r_post"],
        "v5d_core_6y_post": c6_v5d["r_post"],
        "v4_uni_all_post": u_v4["r_post"],
        "v4_uni_wk_post": u_v4_wk["r_post"],
        "v3_uni_all_post": u_v3["r_post"],
        "v3_uni_wk_post": u_v3_wk["r_post"],
    }, list(range(2021, 2027)))
    yoy_df.to_csv(OUT_YOY, index=False)
    pd.set_option("display.width", 280)
    pd.set_option("display.max_columns", 25)
    print(out_df.to_string(index=False))
    print(f"\nSaved -> {OUT_AUDIT}, {OUT_YOY} in {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
