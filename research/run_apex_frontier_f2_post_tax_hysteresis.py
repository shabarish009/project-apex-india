"""
Project APEX-FRONTIER — Frontier #2: Exact 10.5-Year Path-Dependent Indian FIFO Post-Tax Simulation
(Section 111A 20.8% STCG / Section 112A 13.0% LTCG above ₹1.25L/FY + 8-FY Carry-Forward)
AND Hold-Buffer / Hysteresis Turnover & Tax Engineering on 5.07M Complete Official NSE EQ Rows.

STRICT GOVERNANCE:
  - ZERO edits to Frozen Core v3.0 files.
  - Uses our pytest-verified `IndiaFIFOTaxLedger` (`src/india_tax_ledger.py`) with exact FIFO lot
    matching on actual split-adjusted synthetic prices (`tr_px`, scale-invariant P&L!) and deducts
    each Indian Financial Year's exact tax liability from account equity at March 31 (FY close) so
    after-tax compounding is 100% path-dependent!
  - Tests pure Turnover/Tax Hysteresis on Pod 1 (Buy Top-8, ONLY sell an existing holding if its
    rank drops outside `hold_rank` = 16 or 20, or fails eligibility) — ZERO new alpha parameters!
  - Verifies 0.00e+00 causality perturbation drift on Hysteresis Pod 1.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from src.india_tax_ledger import IndiaFIFOTaxLedger, indian_fy
from src.nse_bhavcopy_loader import load_complete_bhavcopy_panel, load_nifty50_official
from research.run_apex_diagonal_round1 import (
    DP_CHARGE_INR,
    ETF_ONE_WAY_COST,
    RF_DAILY,
    START_CAPITAL_INR,
    calc_metrics,
)

OUT_CSV = REPO / "results" / "apex_frontier_f2_post_tax_hysteresis.csv"
STOCK_ONE_WAY_COST = 0.00175


def simulate_pod1_with_fifo_tax(
    panel: dict[str, Any],
    nifty: pd.Series,
    hold_rank: int | None = None,
    start_capital_inr: float = 210_000.0,
) -> dict[str, Any]:
    """
    Exact NEXT_OPEN Pod 1 simulation on 5.07M-row complete NSE Bhavcopy with:
      - Optional rank hysteresis (`hold_rank`: keep existing picks if still in top `hold_rank`)
      - Concurrent exact FIFO Indian Tax Ledger (Section 111A 20.8% STCG, Section 112A 13% LTCG > ₹1.25L,
        GOLDBEES conservatively taxed as non-equity slab 31.2%)
      - Path-dependent tax outflow deducted from account equity at each Indian FY end (March 31).
    """
    cal = panel["cal"]
    r_cc = panel["r_cc"]
    r_co = panel["r_co"]
    r_oc = panel["r_oc"]
    tr_px = panel["tr_px"]
    raw_c = panel["raw_c"]
    tval = panel["tval"]
    gold = panel["etfs"]["GOLDBEES"]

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
    gold_tr = gold["tr_px"].reindex(cal).ffill()
    gold_co = gold["r_co"].reindex(cal).fillna(0.0).values
    gold_oc = gold["r_oc"].reindex(cal).fillna(0.0).values
    gold_open_tr = (gold_tr.shift(1) * (1.0 + gold["r_co"].reindex(cal).fillna(0.0))).ffill().values

    nifty_ok = nifty_aligned.shift(1) > nifty_aligned.rolling(200).mean().shift(1)
    gold_up = (
        gold_tr.ewm(span=20, adjust=False).mean().shift(1)
        > gold_tr.ewm(span=60, adjust=False).mean().shift(1)
    )

    m_chg = cal.to_series().dt.month.ne(cal.to_series().dt.month.shift(1)).fillna(False).values
    wk_chg = cal.to_series().dt.isocalendar().week.ne(cal.to_series().dt.isocalendar().week.shift(1)).fillna(False).values

    syms = list(r_cc.columns)
    sym_idx = {s: j for j, s in enumerate(syms)}
    n_syms = len(syms)
    co_mat = r_co.fillna(0.0).values
    oc_mat = r_oc.fillna(0.0).values
    # Split-adjusted execution price at Open[i]: tr_px[i-1] * (1 + r_co[i])
    tr_open_mat = (tr_px.shift(1).ffill() * (1.0 + r_co.fillna(0.0))).ffill().values

    W_prev = np.zeros(n_syms + 1, dtype=np.float64)
    cur_picks: list[str] = []
    eq_pre = float(start_capital_inr)
    eq_post = float(start_capital_inr)
    daily_pre = np.zeros(len(cal), dtype=np.float64)
    daily_post = np.zeros(len(cal), dtype=np.float64)

    ledger = IndiaFIFOTaxLedger()
    qty_held: dict[str, float] = {}
    paid_fys: set[str] = set()
    total_sells = 0
    total_turnover = 0.0

    for i in range(255, len(cal)):
        dt_i = cal[i]
        # Check if Indian FY just rolled over (April 1st+ -> deduct previous FY tax in cash!)
        cur_fy = indian_fy(dt_i)
        prev_fy = indian_fy(cal[i - 1])
        tax_drag_ratio = 0.0
        if cur_fy != prev_fy and prev_fy not in paid_fys:
            paid_fys.add(prev_fy)
            sched = {r["fy"]: r["total_tax_inr"] for r in ledger.compute_fy_tax_schedule()}
            tax_due = float(sched.get(prev_fy, 0.0))
            if tax_due > 0.0 and eq_post > 10_000.0:
                tax_drag_ratio = min(0.50, tax_due / eq_post)
                eq_post -= tax_due

        r_on = float(np.dot(W_prev[:-1], co_mat[i])) + float(W_prev[-1] * gold_co[i])
        W_new = W_prev.copy()

        if m_chg[i] or wk_chg[i]:
            b = float(breadth.iloc[i])
            n_ok = bool(nifty_ok.iloc[i])
            if n_ok and b >= 0.45:
                eq_alloc, g_alloc = 1.0, 0.0
            elif n_ok or b >= 0.35:
                eq_alloc, g_alloc = 0.50, (0.25 if bool(gold_up.iloc[i]) else 0.0)
            else:
                eq_alloc, g_alloc = 0.0, (0.50 if bool(gold_up.iloc[i]) else 0.0)

            if m_chg[i] or (eq_alloc > 0.0 and len(cur_picks) == 0):
                sc = sc_master.iloc[i].where(elig_ex30.iloc[i]).dropna().sort_values(ascending=False)
                if len(sc) >= 8:
                    if hold_rank is None or not cur_picks:
                        cur_picks = sc.index[:8].tolist()
                    else:
                        # Pure Hysteresis: keep existing picks still in top `hold_rank`, fill remaining to 8
                        keep_pool = set(sc.index[:hold_rank].tolist())
                        kept = [s for s in cur_picks if s in keep_pool]
                        for cand in sc.index.tolist():
                            if len(kept) >= 8:
                                break
                            if cand not in kept:
                                kept.append(cand)
                        cur_picks = kept[:8]
                else:
                    cur_picks = []

            W_new = np.zeros(n_syms + 1, dtype=np.float64)
            if eq_alloc > 0.0 and cur_picks:
                iv = 1.0 / down_vol60.loc[dt_i, cur_picks].clip(lower=0.10)
                wt = (iv / iv.sum()) * eq_alloc
                for s, wv in wt.items():
                    W_new[sym_idx[s]] = float(wv)
            W_new[-1] = g_alloc

        dW = W_new - W_prev
        stock_to = float(np.abs(dW[:-1]).sum())
        gold_to = float(abs(dW[-1]))
        n_sells = int((dW < -1e-6).sum())
        total_sells += n_sells
        total_turnover += stock_to + gold_to

        cost_pre = stock_to * STOCK_ONE_WAY_COST + gold_to * ETF_ONE_WAY_COST + (n_sells * DP_CHARGE_INR) / max(eq_pre, 50_000.0)
        cost_post = stock_to * STOCK_ONE_WAY_COST + gold_to * ETF_ONE_WAY_COST + (n_sells * DP_CHARGE_INR) / max(eq_post, 50_000.0)

        # Record exact FIFO buys/sells on post-tax equity at Open[i]
        eq_at_open = eq_post * (1.0 + r_on)
        if stock_to + gold_to > 1e-6:
            # Stocks
            changed_idx = np.where(np.abs(dW[:-1]) > 1e-6)[0]
            for sj in changed_idx:
                sym = syms[sj]
                px_o = float(tr_open_mat[i, sj])
                if not np.isfinite(px_o) or px_o <= 0:
                    continue
                target_q = (eq_at_open * float(W_new[sj])) / px_o
                prev_q = qty_held.get(sym, 0.0)
                if target_q < prev_q - 1e-9:
                    ledger.record_sell(sym, dt_i, prev_q - target_q, px_o)
                elif target_q > prev_q + 1e-9:
                    ledger.record_buy(sym, dt_i, target_q - prev_q, px_o, is_equity_stt=True)
                qty_held[sym] = target_q
            # Gold
            if abs(dW[-1]) > 1e-6:
                px_g = float(gold_open_tr[i])
                if np.isfinite(px_g) and px_g > 0:
                    target_g = (eq_at_open * float(W_new[-1])) / px_g
                    prev_g = qty_held.get("GOLDBEES", 0.0)
                    if target_g < prev_g - 1e-9:
                        ledger.record_sell("GOLDBEES", dt_i, prev_g - target_g, px_g)
                    elif target_g > prev_g + 1e-9:
                        ledger.record_buy("GOLDBEES", dt_i, target_g - prev_g, px_g, is_equity_stt=False)
                    qty_held["GOLDBEES"] = target_g

        cash_w = max(0.0, 1.0 - float(W_new.sum()))
        r_id = float(np.dot(W_new[:-1], oc_mat[i])) + float(W_new[-1] * gold_oc[i]) + cash_w * RF_DAILY

        r_day_pre = (1.0 + r_on) * (1.0 - cost_pre) * (1.0 + r_id) - 1.0
        r_day_post_raw = (1.0 + r_on) * (1.0 - cost_post) * (1.0 + r_id) - 1.0
        r_day_post = (1.0 - tax_drag_ratio) * (1.0 + r_day_post_raw) - 1.0

        daily_pre[i] = r_day_pre
        daily_post[i] = r_day_post
        eq_pre *= (1.0 + r_day_pre)
        eq_post *= (1.0 + r_day_post_raw)
        W_prev = W_new

    # Settle final partial FY accrued tax at end of backtest (honest liquidation/accrual)
    last_fy = indian_fy(cal[-1])
    sched_list = ledger.compute_fy_tax_schedule()
    total_tax_inr = sum(r["total_tax_inr"] for r in sched_list)
    if last_fy not in paid_fys:
        last_tax = sum(r["total_tax_inr"] for r in sched_list if r["fy"] == last_fy)
        if last_tax > 0 and eq_post > 0:
            daily_post[-1] = (1.0 + daily_post[-1]) * (1.0 - min(0.5, last_tax / eq_post)) - 1.0
            eq_post -= last_tax

    ev_df = pd.DataFrame([e.__dict__ for e in ledger.realised_events]) if ledger.realised_events else pd.DataFrame()
    ltcg_share = 0.0
    if not ev_df.empty:
        pos_ev = ev_df[ev_df["realised_pnl_inr"] > 0]
        if len(pos_ev) > 0:
            ltcg_share = float(pos_ev[pos_ev["bucket"] == "LTCG_112A"]["realised_pnl_inr"].sum() / pos_ev["realised_pnl_inr"].sum() * 100.0)

    return {
        "r_pre": pd.Series(daily_pre, index=cal).iloc[255:],
        "r_post": pd.Series(daily_post, index=cal).iloc[255:],
        "eq_pre": eq_pre,
        "eq_post": eq_post,
        "total_tax_inr": total_tax_inr,
        "total_sells": total_sells,
        "ann_turnover": total_turnover / (len(cal[255:]) / 252.0),
        "ltcg_share%": ltcg_share,
    }


def main() -> None:
    print("Loading 5.07M-row complete official NSE EQ Bhavcopy panel...")
    panel = load_complete_bhavcopy_panel()
    nifty = load_nifty50_official(panel["cal"])

    # Causality check on Hold-16 Hysteresis
    res_h16 = simulate_pod1_with_fifo_tax(panel, nifty, hold_rank=16)
    pert = {k: (v.copy() if isinstance(v, pd.DataFrame) else v) for k, v in panel.items()}
    mask = pert["cal"] >= "2022-01-01"
    for k in ("r_cc", "r_co", "r_oc", "tr_px", "raw_c", "raw_o", "tval"):
        pert[k] = pert[k].copy()
        pert[k].loc[mask] = pert[k].loc[mask] * 1.39
    n_pert = nifty.copy()
    n_pert.loc[n_pert.index >= "2022-01-01"] *= 1.39
    res_h16_pert = simulate_pod1_with_fifo_tax(pert, n_pert, hold_rank=16)
    drift = float((res_h16["r_pre"].loc[:"2021-12-31"] - res_h16_pert["r_pre"].loc[:"2021-12-31"]).abs().max())
    print(f"POD1_HYSTERESIS_HOLD16 Causality Perturbation Drift: {drift:.2e} (PASS={drift == 0.0})")

    rows = []
    for label, hr in [
        ("POD1_FROZEN_TOP8 (No Buffer)", None),
        ("POD1_HYSTERESIS_TOP8_HOLD16", 16),
        ("POD1_HYSTERESIS_TOP8_HOLD20", 20),
    ]:
        res = res_h16 if hr == 16 else simulate_pod1_with_fifo_tax(panel, nifty, hold_rank=hr)
        mp = calc_metrics(res["r_pre"])
        mt = calc_metrics(res["r_post"])
        rows.append({
            "strategy": label,
            "pre_cagr%": mp["cagr"],
            "pre_exSh": mp["sh_ex"],
            "pre_mdd%": mp["mdd"],
            "post_cagr%": mt["cagr"],
            "post_exSh": mt["sh_ex"],
            "post_mdd%": mt["mdd"],
            "tax_drag%yr": round(mp["cagr"] - mt["cagr"], 2),
            "2.1L_pre_L": round(res["eq_pre"] / 1e5, 2),
            "2.1L_post_L": round(res["eq_post"] / 1e5, 2),
            "tax_paid_L": round(res["total_tax_inr"] / 1e5, 2),
            "sells_10y": res["total_sells"],
            "ann_to_x": round(res["ann_turnover"], 2),
            "ltcg_share%": round(res["ltcg_share%"], 1),
        })

    out = pd.DataFrame(rows)
    out.to_csv(OUT_CSV, index=False)
    pd.set_option("display.max_columns", 30)
    pd.set_option("display.width", 260)
    print("\n=== FRONTIER #2: EXACT PATH-DEPENDENT INDIAN FIFO POST-TAX & HYSTERESIS AUDIT (10.5y 2016-2026) ===")
    print(out.to_string(index=False))
    print(f"\nSaved -> {OUT_CSV}")


if __name__ == "__main__":
    main()
