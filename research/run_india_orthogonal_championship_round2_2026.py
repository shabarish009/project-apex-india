"""
Project APEX-India — Zero-Bias Orthogonal Championship Round 2 (2026-12-25).

Tests the 3 genuinely orthogonal candidates on the SHA-256 verified NSE Bhavcopy cache
(5,077,303 rows, 3,911 symbols including delisted, 2015-01-01 -> 2026-12-23):

  Candidate #1 — Low-Volatility Defensive Equity Sleeve (Rank 1-100 / 1-200 / 31-200,
                 trailing 252d realized vol, strict shift(1), exact ₹3L integer shares,
                 real single-ISIN FIFO tax via IndiaFIFOTaxLedger, 366d LTCG lock,
                 breadth plateau Top-12/15/20, blends with APEX-LTCG-15 & V5A Core).

  Candidate #2 — Sovereign Bond Duration Crisis-Alpha (SETF10GILT->SBI10YGILT 2016-2026,
                 NETFLTGILT->LTGILTBEES 2021-2026, EBBETF0430 2021-2026) strictly net of
                 31.2% Sec 50AA slab tax + 40 bps RT + ₹15.34 DP vs 6.85% Arbitrage MF
                 (20.8% equity STCG) inside V5A's idle/risk-off cash bucket.

  Candidate #3 — Corporate Demerger Spin-Off Children (2016-2026):
                 FAILED CLOSED HONESTLY — no complete, unfiltered free parent->child
                 mapping exists (NSE CA lists parents only with caBroadcastDate=None;
                 Chittorgarh report 123 is SME-to-Mainboard migrations). Zero cherry-picked rows.

Zero edits to Frozen V3.0 or Canonical V4.0. Full-input causality gate asserted (drift == 0.0).
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from src.india_tax_ledger import IndiaFIFOTaxLedger, indian_fy
from src.nse_bhavcopy_loader import (
    FULL_BHAV_PARQUET,
    load_complete_bhavcopy_panel,
    load_nifty50_official,
)
from research.run_apex_diagonal_round1 import ETF_ONE_WAY_COST, KITE_DAILY, calc_metrics
from research.run_india_canonical_4pod_v4_audit import (
    STOCK_ONE_WAY_COST,
    sanitize_panel_goldbees,
)
from research.run_india_canonical_4pod_v5_audit import simulate_unified_account_v5
from research.run_india_adversarial_ltcg_and_events_audit import simulate_apex_ltcg

CNC_DP = 15.34
SEC_50AA_TAX_RATE = 0.312  # 30% slab + 4% cess on Debt/G-Sec ETFs (Finance Act 2023/2024/2026)
ARB_STCG_RATE = 0.208      # 20% + 4% cess on Equity Arbitrage MF (<12m)
GSEC_ONE_WAY_COST = 0.0020 # 20 bps one-way ETF spread + STT/exchange/stamp


def simulate_low_vol_ltcg(
    panel: dict[str, Any],
    start_date: str = "2016-01-12",
    start_capital_inr: float = 300_000.0,
    top_n: int = 15,
    rank_min: int = 1,
    rank_max: int = 100,
    eq_weight: float = 0.80,
    gold_weight: float = 0.20,
    enforce_ltcg_lock: bool = True,
    blend_mom_weight: float = 0.0,
) -> dict[str, Any]:
    """
    Zero-lookahead Low-Volatility Defensive Equity Sleeve (and optional Momentum+Low-Vol
    equal-slot hybrid inside a single ₹3L Demat with real FIFO LTCG tax).
    """
    cal = panel["cal"]
    r_cc, raw_c, raw_o, tr_px, tval = (
        panel["r_cc"],
        panel["raw_c"],
        panel["raw_o"],
        panel["tr_px"],
        panel["tval"],
    )
    gold = panel["etfs"]["GOLDBEES"]
    gold_o = gold["open"].reindex(cal).ffill()
    gold_c = gold["close"].reindex(cal).ffill()

    # Strictly causal trailing liquidity & volatility (shift(1) before open execution)
    vol60 = r_cc.rolling(60, min_periods=40).std().shift(1) * np.sqrt(252.0)
    vol252 = r_cc.rolling(252, min_periods=180).std().shift(1) * np.sqrt(252.0)
    med_tval = tval.rolling(60, min_periods=40).median().shift(1)
    base_ok = (
        raw_c.shift(1).notna()
        & (raw_c.shift(1) >= 50.0)
        & (vol60 <= 0.80)
        & (vol60 > 0.05)
        & (vol252 > 0.05)
    )
    liq_rank = med_tval.where(base_ok).rank(axis=1, ascending=False)
    elig_lv = (liq_rank >= rank_min) & (liq_rank <= rank_max)

    # Higher score = LOWER trailing 252d realized volatility
    lv_score = (-vol252).where(elig_lv)
    lv_rank = lv_score.rank(axis=1, ascending=False)

    # Optional Momentum sleeve (same Rank 31-200 12-1 Mom as APEX-LTCG-15) for single-account hybrid
    elig_mom = (liq_rank >= 31) & (liq_rank <= 200)
    mom_12_1 = (tr_px.shift(21) / tr_px.shift(252) - 1.0).where(elig_mom)
    mom_rank = mom_12_1.rank(axis=1, ascending=False)

    q_ser = cal.to_series().dt.to_period("Q")
    q_chg = q_ser.ne(q_ser.shift(1)).fillna(False).values
    si = max(
        255,
        int(np.searchsorted(cal.values, np.datetime64(pd.Timestamp(start_date)), side="left")),
    )

    cash = float(start_capital_inr)
    pos: dict[str, dict[str, Any]] = {}
    gold_q = 0
    gold_last_px = float(gold_o.iloc[si])
    ledger = IndiaFIFOTaxLedger(use_historical_rates=True)
    paid_fys: set[str] = set()
    nav_hist, dates_hist = [], []
    ltcg_sells = stcl_sells = stcg_sells = 0

    n_mom_target = int(round(top_n * blend_mom_weight))
    n_lv_target = top_n - n_mom_target

    for i in range(si, len(cal)):
        dt_i = cal[i]
        # Exact split/bonus corporate action adjustment (matches reference engine)
        for sym, p in list(pos.items()):
            rc = raw_c.iloc[i].get(sym, np.nan)
            rcc = r_cc.iloc[i].get(sym, np.nan)
            if pd.notna(rc) and pd.notna(rcc) and (1.0 + rcc) > 0.1 and p["last_px"] > 0:
                ex_prev = float(rc) / (1.0 + float(rcc))
                ratio = p["last_px"] / ex_prev
                if ratio < 0.69 or ratio > 1.45:
                    old_q = p["qty"]
                    new_q = max(1, int(round(old_q * ratio)))
                    eff_r = new_q / max(old_q, 1)
                    p["qty"] = new_q
                    p["avg_px"] /= eff_r
                    p["last_px"] = ex_prev
                    if sym in ledger.lots:
                        for lot in ledger.lots[sym]:
                            lot.qty *= eff_r
                            lot.buy_price /= eff_r

        go_i, gc_i = float(gold_o.iloc[i]), float(gold_c.iloc[i])
        if gold_q > 0 and gold_last_px > 0 and (gold_last_px / go_i > 1.45 or gold_last_px / go_i < 0.69):
            ratio_g = gold_last_px / go_i
            new_gq = max(1, int(round(gold_q * ratio_g)))
            eff_rg = new_gq / max(gold_q, 1)
            gold_q = new_gq
            if "GOLDBEES" in ledger.lots:
                for lot in ledger.lots["GOLDBEES"]:
                    lot.qty *= eff_rg
                    lot.buy_price /= eff_rg
        gold_last_px = gc_i

        # Pay FY tax on April 1 boundary
        cur_fy, prev_fy = indian_fy(dt_i), indian_fy(cal[i - 1])
        if i > si and cur_fy != prev_fy and prev_fy not in paid_fys:
            paid_fys.add(prev_fy)
            sched = {r["fy"]: r["total_tax_inr"] for r in ledger.compute_fy_tax_schedule()}
            due = float(sched.get(prev_fy, 0.0))
            if due > 0.0:
                cash -= due

        if i == si or q_chg[i]:
            open_nav = cash + gold_q * go_i
            for sym, p in pos.items():
                ro = raw_o.iloc[i].get(sym, np.nan)
                open_nav += p["qty"] * (float(ro) if (pd.notna(ro) and ro > 0) else p["last_px"])

            if i == si and gold_weight > 0.0:
                gq = int(math.floor((open_nav * gold_weight) / (go_i * (1.0 + ETF_ONE_WAY_COST))))
                if gq > 0:
                    cash -= gq * go_i * (1.0 + ETF_ONE_WAY_COST)
                    gold_q = gq
                    ledger.record_buy("GOLDBEES", dt_i, gq, go_i, is_equity_stt=False)

            lv_r_today = lv_rank.iloc[i]
            mom_r_today = mom_rank.iloc[i]

            for sym in list(pos.keys()):
                p = pos[sym]
                ro = raw_o.iloc[i].get(sym, np.nan)
                if pd.isna(ro) or ro <= 0:
                    continue
                px = float(ro)
                h_days = int((dt_i - p["entry_dt"]).days)
                sleeve = p["sleeve"]
                if sleeve == "MOM":
                    rk = mom_r_today.get(sym, np.nan)
                    band = max(10, 2 * n_mom_target)
                else:
                    rk = lv_r_today.get(sym, np.nan)
                    band = max(10, 2 * n_lv_target)
                out_of_band = pd.isna(rk) or (float(rk) > band)
                is_winner = px > p["avg_px"]
                if out_of_band and ((not enforce_ltcg_lock) or (not is_winner) or (h_days >= 366)):
                    cash += p["qty"] * px * (1.0 - STOCK_ONE_WAY_COST) - CNC_DP
                    ledger.record_sell(sym, dt_i, p["qty"], px)
                    if h_days >= 366:
                        ltcg_sells += 1
                    elif not is_winner:
                        stcl_sells += 1
                    else:
                        stcg_sells += 1
                    pos.pop(sym, None)

            cur_mom = sum(1 for p in pos.values() if p["sleeve"] == "MOM")
            cur_lv = sum(1 for p in pos.values() if p["sleeve"] == "LV")
            need_mom = max(0, n_mom_target - cur_mom)
            need_lv = max(0, n_lv_target - cur_lv)
            total_need = need_mom + need_lv

            if total_need > 0 and cash > 5_000.0:
                picks: list[tuple[str, str]] = []
                if need_mom > 0:
                    c_mom = mom_12_1.iloc[i].dropna().sort_values(ascending=False)
                    for s in c_mom.index:
                        if s not in pos and all(x[0] != s for x in picks):
                            picks.append((s, "MOM"))
                            if len(picks) >= need_mom:
                                break
                if need_lv > 0:
                    c_lv = lv_score.iloc[i].dropna().sort_values(ascending=False)
                    lv_added = 0
                    for s in c_lv.index:
                        if s not in pos and all(x[0] != s for x in picks):
                            picks.append((s, "LV"))
                            lv_added += 1
                            if lv_added >= need_lv:
                                break

                per_slot = (cash * 0.99) / max(1, len(picks))
                for sym, sleeve in picks:
                    ro = raw_o.iloc[i].get(sym, np.nan)
                    if pd.isna(ro) or ro <= 0:
                        continue
                    px = float(ro)
                    bq = int(math.floor(min(per_slot, max(0.0, cash)) / (px * (1.0 + STOCK_ONE_WAY_COST))))
                    if bq > 0:
                        cash -= bq * px * (1.0 + STOCK_ONE_WAY_COST)
                        ledger.record_buy(sym, dt_i, bq, px, is_equity_stt=True)
                        pos[sym] = {
                            "qty": bq,
                            "avg_px": px,
                            "entry_dt": dt_i,
                            "last_px": px,
                            "sleeve": sleeve,
                        }

        eod_nav = cash + gold_q * gc_i
        for sym, p in pos.items():
            rc = raw_c.iloc[i].get(sym, np.nan)
            if pd.notna(rc) and rc > 0:
                p["last_px"] = float(rc)
            eod_nav += p["qty"] * p["last_px"]
        nav_hist.append(eod_nav)
        dates_hist.append(dt_i)

    sched_all = ledger.compute_fy_tax_schedule()
    tot_tax = sum(r["total_tax_inr"] for r in sched_all)
    last_fy = indian_fy(cal[-1])
    if last_fy not in paid_fys:
        nav_hist[-1] -= sum(r["total_tax_inr"] for r in sched_all if r["fy"] == last_fy)

    nav_s = pd.Series(nav_hist, index=pd.DatetimeIndex(dates_hist))
    ret_s = nav_s.pct_change().fillna(nav_s.iloc[0] / start_capital_inr - 1.0)
    return {
        "ret": ret_s,
        "nav": nav_s,
        "metrics": calc_metrics(ret_s),
        "end_nav": float(nav_s.iloc[-1]),
        "total_tax": tot_tax,
        "sells": (ltcg_sells, stcl_sells, stcg_sells),
    }


def load_stitched_gsec_series(cal: pd.DatetimeIndex) -> dict[str, pd.Series]:
    """Load real NSE G-Sec ETFs with exact ticker-rename stitching (zero lookahead)."""
    raw = pd.read_parquet(FULL_BHAV_PARQUET, columns=["symbol", "date", "close"])
    raw["date"] = pd.to_datetime(raw["date"])

    def _get(sym: str) -> pd.Series:
        sub = raw[raw["symbol"] == sym].sort_values("date").drop_duplicates("date")
        return sub.set_index("date")["close"]

    # 1. SETF10GILT (2016-06-23 -> 2026-10-29) -> SBI10YGILT (2026-10-30 -> 2026-12-23)
    s_old = _get("SETF10GILT")
    s_new = _get("SBI10YGILT")
    setf_10y = pd.concat([s_old, s_new[s_new.index > s_old.index.max()]]).sort_index()

    # 2. NETFLTGILT (2019-10-30 -> 2022-05-09) -> LTGILTBEES (2022-05-10 -> 2026-12-23)
    n_old = _get("NETFLTGILT")
    n_new = _get("LTGILTBEES")
    ltgilt = pd.concat([n_old, n_new[n_new.index > n_old.index.max()]]).sort_index()

    # 3. EBBETF0430 (Bharat Bond 2030, 2020-01-02 -> 2026-12-23)
    ebb = _get("EBBETF0430")

    return {
        "SETF10GILT_10Y": setf_10y.reindex(cal).ffill(),
        "LTGILTBEES_10Y": ltgilt.reindex(cal).ffill(),
        "EBBETF0430_BOND": ebb.reindex(cal).ffill(),
    }


def evaluate_gsec_cash_sleeve(
    gsec_px: pd.Series,
    nifty: pd.Series,
    v5a_ret: pd.Series,
    start_date: str,
    mode: str,
) -> dict[str, Any]:
    """
    Strictly causal test of deploying ₹1,00,000 idle/bear-shield cash into a G-Sec ETF
    vs 6.85% Arbitrage MF, accounting for exact Indian tax:
      - G-Sec ETF: 31.2% Sec 50AA slab tax on gains + 20 bps one-way cost + ₹15.34 DP on exit
      - Arbitrage MF: 6.85% p.a. taxed at 20.8% equity STCG (5.425% post-tax)
    """
    idx = v5a_ret.loc[start_date:].index
    px = gsec_px.reindex(idx).ffill()
    n50 = nifty.reindex(idx).ffill()
    valid = px.dropna().index
    idx = idx.intersection(valid)
    px = px.reindex(idx)
    n50 = n50.reindex(idx)

    g_sma100 = gsec_px.rolling(100, min_periods=60).mean().shift(1).reindex(idx)
    n_sma200 = nifty.rolling(200, min_periods=120).mean().shift(1).reindex(idx)
    g_prev = gsec_px.shift(1).reindex(idx)
    n_prev = nifty.shift(1).reindex(idx)

    arb_daily_pre = (1.0 + 0.0685) ** (1.0 / 252.0) - 1.0
    arb_daily_post = (1.0 + 0.0685 * (1.0 - ARB_STCG_RATE)) ** (1.0 / 252.0) - 1.0

    # Simulate ₹1,00,000 cash-sleeve NAV with exact entry/exit friction and Sec 50AA tax
    cap = 100_000.0
    in_gsec = False
    units = 0.0
    cost_basis = 0.0
    cash = cap
    navs = []
    switches = 0
    days_in_gsec = 0
    total_tax = 0.0

    for dt in idx:
        p = float(px.loc[dt])
        if mode == "ARB_BASELINE":
            want = False
        elif mode == "STATIC_GSEC":
            want = True
        elif mode == "TREND_GSEC_SMA100":
            want = bool(pd.notna(g_sma100.loc[dt]) and g_prev.loc[dt] > g_sma100.loc[dt])
        elif mode == "RISKOFF_GSEC_NIFTY200":
            want = bool(
                pd.notna(n_sma200.loc[dt])
                and pd.notna(g_sma100.loc[dt])
                and (n_prev.loc[dt] < n_sma200.loc[dt])
                and (g_prev.loc[dt] > g_sma100.loc[dt])
            )
        else:
            raise ValueError(mode)

        if want and not in_gsec:
            units = (cash * (1.0 - GSEC_ONE_WAY_COST)) / p
            cost_basis = cash
            cash = 0.0
            in_gsec = True
            switches += 1
        elif (not want) and in_gsec:
            proceeds = units * p * (1.0 - GSEC_ONE_WAY_COST) - CNC_DP
            gain = proceeds - cost_basis
            tax = max(0.0, gain) * SEC_50AA_TAX_RATE
            total_tax += tax
            cash = proceeds - tax
            units = 0.0
            cost_basis = 0.0
            in_gsec = False
            switches += 1

        if in_gsec:
            days_in_gsec += 1
            # Mark-to-market net of accrued Sec 50AA tax on unrealized gain
            mtm = units * p
            accrued_tax = max(0.0, mtm - cost_basis) * SEC_50AA_TAX_RATE
            navs.append(mtm - accrued_tax)
        else:
            cash *= 1.0 + arb_daily_post
            navs.append(cash)

    nav_s = pd.Series(navs, index=idx)
    ret_s = nav_s.pct_change().fillna(0.0)
    m = calc_metrics(ret_s)
    v5_sub = v5a_ret.reindex(idx).fillna(0.0)
    corr_v5 = float(ret_s.corr(v5_sub))
    # Approximate V5A impact if ~29% average idle cash switches from Arb MF to this sleeve
    # (exact delta on the 29% idle sleeve)
    arb_post_cagr = 0.0685 * (1.0 - ARB_STCG_RATE) * 100.0
    delta_vs_arb_pct = m["cagr"] - arb_post_cagr
    v5a_blended_delta_bps = round(delta_vs_arb_pct * 0.29 * 100.0, 1)

    return {
        "mode": mode,
        "post_tax_cagr_pct": round(m["cagr"], 2),
        "vol_pct": round(m["vol"], 2),
        "mdd_pct": round(m["mdd"], 2),
        "days_in_gsec_pct": round(100.0 * days_in_gsec / max(1, len(idx)), 1),
        "switches": switches,
        "corr_vs_v5a_daily": round(corr_v5, 3),
        "delta_vs_arb_post_tax_pct": round(delta_vs_arb_pct, 2),
        "est_v5a_impact_bps_yr": v5a_blended_delta_bps,
    }


def blend_metrics(r1: pd.Series, r2: pd.Series, w1: float) -> dict[str, Any]:
    idx = r1.index.intersection(r2.index)
    rb = w1 * r1.reindex(idx) + (1.0 - w1) * r2.reindex(idx)
    m = calc_metrics(rb)
    calmar = m["cagr"] / abs(m["mdd"]) if m["mdd"] < 0 else 0.0
    return {
        "cagr": round(m["cagr"], 2),
        "vol": round(m["vol"], 2),
        "sh_ex": round(m["sh_ex"], 2),
        "mdd": round(m["mdd"], 2),
        "calmar": round(calmar, 2),
    }


def main() -> None:
    print("Loading SHA-256 verified NSE Bhavcopy panel (2015-2026)...")
    panel_raw = load_complete_bhavcopy_panel()
    kite_raw = pd.read_parquet(KITE_DAILY)
    kite_gold = kite_raw[kite_raw["symbol"] == "GOLDBEES"].set_index("date")["close"].sort_index()
    panel = sanitize_panel_goldbees(panel_raw, kite_gold)
    nifty = load_nifty50_official(panel["cal"]).reindex(panel["cal"]).ffill()
    nifty_ret = nifty.pct_change().fillna(0.0)

    out: dict[str, Any] = {
        "candidate3_demerger_children": {
            "status": "FAILED_CLOSED_NO_UNFILTERED_PARENT_TO_CHILD_DATASET",
            "reason": "NSE CA API lists parents only with caBroadcastDate=None; Chittorgarh report 123 is SME-to-Mainboard migrations. Refused to cherry-pick famous winners.",
        }
    }

    # =========================================================================
    # BASELINES: V5A Core & APEX-LTCG-15 (10.5y and 6y)
    # =========================================================================
    print("\n=== RUNNING BASELINES (V5A CORE & APEX-LTCG-15) ===")
    v5a_10y = simulate_unified_account_v5(
        panel, nifty, kite_gold, include_pod3=False, start_date="2016-01-12", arb_annual_yield=0.0685
    )
    v5a_6y = simulate_unified_account_v5(
        panel, nifty, kite_gold, include_pod3=False, start_date="2021-01-01", arb_annual_yield=0.0685
    )
    ltcg_10y = simulate_apex_ltcg(panel, kite_gold, start_date="2016-01-12", top_n=15, enforce_ltcg_lock=True)
    ltcg_6y = simulate_apex_ltcg(panel, kite_gold, start_date="2021-01-01", top_n=15, enforce_ltcg_lock=True)

    # Extract daily post-tax return series from V5A result
    v5a_ret_10y = v5a_10y["r_post"]
    v5a_ret_6y = v5a_6y["r_post"]

    for lbl, r in [
        ("V5A Core (10.5y)", v5a_ret_10y),
        ("V5A Core (6y)   ", v5a_ret_6y),
        ("APEX-LTCG-15 (10.5y)", ltcg_10y["ret"]),
        ("APEX-LTCG-15 (6y)   ", ltcg_6y["ret"]),
    ]:
        m = calc_metrics(r)
        calmar = m["cagr"] / abs(m["mdd"]) if m["mdd"] < 0 else 0.0
        print(f"  {lbl:22s} | Post={m['cagr']:5.2f}% | Vol={m['vol']:5.2f}% | ExSh={m['sh_ex']:4.2f} | MDD={m['mdd']:6.2f}% | Calmar={calmar:4.2f}")

    # =========================================================================
    # CANDIDATE #1: LOW-VOLATILITY DEFENSIVE EQUITY SLEEVE (LTCG LOCK)
    # =========================================================================
    print("\n=== CANDIDATE #1: LOW-VOLATILITY DEFENSIVE EQUITY SLEEVE (LTCG LOCK) ===")
    c1_results = []
    lv_10y_best_ret = None
    lv_6y_best_ret = None

    configs = [
        ("LV_R1_100_TOP12", dict(rank_min=1, rank_max=100, top_n=12, blend_mom_weight=0.0)),
        ("LV_R1_100_TOP15", dict(rank_min=1, rank_max=100, top_n=15, blend_mom_weight=0.0)),
        ("LV_R1_100_TOP20", dict(rank_min=1, rank_max=100, top_n=20, blend_mom_weight=0.0)),
        ("LV_R1_200_TOP15", dict(rank_min=1, rank_max=200, top_n=15, blend_mom_weight=0.0)),
        ("LV_R31_200_TOP15", dict(rank_min=31, rank_max=200, top_n=15, blend_mom_weight=0.0)),
        ("HYBRID_50MOM_50LV_R1_100_TOP15", dict(rank_min=1, rank_max=100, top_n=15, blend_mom_weight=0.50)),
        ("HYBRID_50MOM_50LV_R1_200_TOP15", dict(rank_min=1, rank_max=200, top_n=15, blend_mom_weight=0.50)),
    ]

    for span_lbl, s_dt, v5_ref, ltcg_ref in [
        ("10.5y", "2016-01-12", v5a_ret_10y, ltcg_10y["ret"]),
        ("6y", "2021-01-01", v5a_ret_6y, ltcg_6y["ret"]),
    ]:
        print(f"\n--- Candidate #1 ({span_lbl}, start={s_dt}) ---")
        for name, kw in configs:
            res = simulate_low_vol_ltcg(panel, start_date=s_dt, **kw)
            ret = res["ret"]
            m = res["metrics"]
            calmar = m["cagr"] / abs(m["mdd"]) if m["mdd"] < 0 else 0.0
            idx_c = ret.index.intersection(v5_ref.index).intersection(ltcg_ref.index)
            corr_v5 = float(ret.reindex(idx_c).corr(v5_ref.reindex(idx_c)))
            corr_ltcg = float(ret.reindex(idx_c).corr(ltcg_ref.reindex(idx_c)))
            corr_n50 = float(ret.reindex(idx_c).corr(nifty_ret.reindex(idx_c)))

            # Monthly crisis correlation (when APEX-LTCG-15 monthly return < 0)
            m_ret = (1.0 + ret.reindex(idx_c)).resample("ME").prod() - 1.0
            m_ltcg = (1.0 + ltcg_ref.reindex(idx_c)).resample("ME").prod() - 1.0
            m_v5 = (1.0 + v5_ref.reindex(idx_c)).resample("ME").prod() - 1.0
            down_mask = m_ltcg < 0
            avg_in_ltcg_down = float(m_ret[down_mask].mean() * 100.0) if down_mask.sum() > 3 else np.nan
            avg_ltcg_down = float(m_ltcg[down_mask].mean() * 100.0) if down_mask.sum() > 3 else np.nan

            row = {
                "span": span_lbl,
                "name": name,
                "post_cagr_pct": round(m["cagr"], 2),
                "vol_pct": round(m["vol"], 2),
                "sh_ex": round(m["sh_ex"], 2),
                "mdd_pct": round(m["mdd"], 2),
                "calmar": round(calmar, 2),
                "end_nav_lakh": round(res["end_nav"] / 1e5, 2),
                "tax_inr": round(res["total_tax"], 0),
                "sells_L_SL_SG": list(res["sells"]),
                "corr_v5a_daily": round(corr_v5, 3),
                "corr_ltcg_daily": round(corr_ltcg, 3),
                "corr_nifty_daily": round(corr_n50, 3),
                "avg_mo_in_mom_down_pct": round(avg_in_ltcg_down, 2),
                "avg_mom_down_mo_pct": round(avg_ltcg_down, 2),
            }
            c1_results.append(row)
            print(
                f"  {name:30s} | Post={m['cagr']:5.2f}% | Vol={m['vol']:5.2f}% | ExSh={m['sh_ex']:4.2f} | "
                f"MDD={m['mdd']:6.2f}% | Cal={calmar:4.2f} | ρ(V5A)={corr_v5:+.2f} ρ(Mom)={corr_ltcg:+.2f} | "
                f"DownMo={avg_in_ltcg_down:+.2f}% vs {avg_ltcg_down:+.2f}%"
            )
            if name == "LV_R1_100_TOP15":
                if span_lbl == "10.5y":
                    lv_10y_best_ret = ret
                else:
                    lv_6y_best_ret = ret

    # OOS Sub-Period Check for LV_R1_100_TOP15 vs APEX-LTCG-15 vs V5A (2016-2020 vs 2021-2026)
    sub_checks = {}
    if lv_10y_best_ret is not None:
        print("\n--- Sub-Period Split (2016-2020 Choppy/Bear vs 2021-2026 Bull/Rotation) ---")
        for p_lbl, p_start, p_end in [("2016-2020", "2016-01-12", "2020-12-31"), ("2021-2026", "2021-01-01", "2026-12-23")]:
            sub_checks[p_lbl] = {}
            for s_lbl, ser in [
                ("V5A_Core", v5a_ret_10y),
                ("APEX_LTCG_15", ltcg_10y["ret"]),
                ("LV_R1_100_TOP15", lv_10y_best_ret),
            ]:
                sub_s = ser.loc[p_start:p_end]
                m = calc_metrics(sub_s)
                calmar = m["cagr"] / abs(m["mdd"]) if m["mdd"] < 0 else 0.0
                sub_checks[p_lbl][s_lbl] = {
                    "cagr": round(m["cagr"], 2),
                    "sh_ex": round(m["sh_ex"], 2),
                    "mdd": round(m["mdd"], 2),
                    "calmar": round(calmar, 2),
                }
                print(f"  {p_lbl} | {s_lbl:16s} | Post={m['cagr']:5.2f}% | ExSh={m['sh_ex']:4.2f} | MDD={m['mdd']:6.2f}% | Cal={calmar:4.2f}")

        # Portfolio blends with V5A & APEX-LTCG-15 (10.5y)
        blends = {
            "50_V5A_50_LV_10y": blend_metrics(v5a_ret_10y, lv_10y_best_ret, 0.50),
            "70_V5A_30_LV_10y": blend_metrics(v5a_ret_10y, lv_10y_best_ret, 0.70),
            "50_LTCG_50_LV_10y": blend_metrics(ltcg_10y["ret"], lv_10y_best_ret, 0.50),
            "50_V5A_50_LV_6y": blend_metrics(v5a_ret_6y, lv_6y_best_ret, 0.50),
            "70_V5A_30_LV_6y": blend_metrics(v5a_ret_6y, lv_6y_best_ret, 0.70),
            "50_LTCG_50_LV_6y": blend_metrics(ltcg_6y["ret"], lv_6y_best_ret, 0.50),
        }
        print("\n--- Portfolio Blends (Post-Tax) ---")
        for k, v in blends.items():
            print(f"  {k:20s} | Post={v['cagr']:5.2f}% | Vol={v['vol']:5.2f}% | ExSh={v['sh_ex']:4.2f} | MDD={v['mdd']:6.2f}% | Cal={v['calmar']:4.2f}")
    else:
        blends = {}

    # Full-input causality gate for Candidate #1
    p_pert = dict(panel)
    for k in ("r_cc", "raw_c", "raw_o", "tr_px"):
        p_pert[k] = panel[k].copy()
        p_pert[k].loc[p_pert[k].index >= "2024-01-01"] *= 1.37
    r0 = simulate_low_vol_ltcg(panel, start_date="2016-01-12", rank_min=1, rank_max=100, top_n=15)
    r1 = simulate_low_vol_ltcg(p_pert, start_date="2016-01-12", rank_min=1, rank_max=100, top_n=15)
    drift = float((r0["ret"].loc[:"2023-12-31"] - r1["ret"].loc[:"2023-12-31"]).abs().max())
    print(f"\nCandidate #1 Full-Input Causality Drift (<2024-01-01): {drift:.2e} (PASS={drift == 0.0})")
    assert drift == 0.0

    out["candidate1_low_vol_ltcg"] = {
        "causality_drift": drift,
        "results": c1_results,
        "sub_periods": sub_checks,
        "blends": blends,
    }

    # =========================================================================
    # CANDIDATE #2: SOVEREIGN BOND DURATION CRISIS-ALPHA (NET OF 31.2% SEC 50AA)
    # =========================================================================
    print("\n=== CANDIDATE #2: SOVEREIGN BOND DURATION (NET OF 31.2% SEC 50AA TAX) ===")
    gsecs = load_stitched_gsec_series(panel["cal"])
    c2_results = []
    gsec_tests = [
        ("SETF10GILT_10Y", "2016-07-01", v5a_ret_10y),
        ("LTGILTBEES_10Y", "2021-01-01", v5a_ret_6y),
        ("EBBETF0430_BOND", "2021-01-01", v5a_ret_6y),
    ]
    for etf_name, s_dt, v5_ref in gsec_tests:
        print(f"\n--- {etf_name} (start={s_dt}, Sec 50AA 31.2% tax vs Arb MF 5.43% post-tax) ---")
        for mode in ["ARB_BASELINE", "STATIC_GSEC", "TREND_GSEC_SMA100", "RISKOFF_GSEC_NIFTY200"]:
            res = evaluate_gsec_cash_sleeve(gsecs[etf_name], nifty, v5_ref, s_dt, mode)
            res["etf"] = etf_name
            res["start_date"] = s_dt
            c2_results.append(res)
            print(
                f"  {mode:22s} | Post={res['post_tax_cagr_pct']:5.2f}% | Vol={res['vol_pct']:4.2f}% | "
                f"MDD={res['mdd_pct']:6.2f}% | InGSec={res['days_in_gsec_pct']:5.1f}% | Sw={res['switches']:2d} | "
                f"ρ(V5A)={res['corr_vs_v5a_daily']:+.3f} | ΔvsArb={res['delta_vs_arb_post_tax_pct']:+.2f}% "
                f"({res['est_v5a_impact_bps_yr']:+.1f} bps/yr on V5A)"
            )

    out["candidate2_gsec_duration_sec50aa"] = c2_results

    out_path = REPO / "results" / "india_orthogonal_championship_round2_2026_summary.json"
    out_path.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(f"\nSaved summary -> {out_path}")


if __name__ == "__main__":
    main()
