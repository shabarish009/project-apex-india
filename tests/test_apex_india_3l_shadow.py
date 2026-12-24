"""
Institutional Automated Test Suite for Project APEX-India (v3.0 Re-Audit Remediation).

12 Institutional Invariants Tested:
  01. Exact ₹3,00,000 integer-share TRUNC budget conservation on official NSE Bhavcopy data
  02. Real Zerodha Free-Cash MTF rejection (₹0 cash) & pro-rata scaling (10% RMS buffer)
  03. Hard <= 2.50x combined overnight leverage ceiling
  04. Dated Broker MTF Eligibility Snapshot preservation & fail-closed ineligible symbol rejection
  05. Simultaneous future-perturbation causality gate (0.00e+00 drift) on complete NSE Bhavcopy
  06. Fail-closed stale (>5d) and NaN/non-positive official NSE data guards
  07. SHA-256 hash-chained prospective ledger idempotency & tamper detection
  08. Stateful cadence enforcement: monthly Top-8 pick persistence & weekly Dual Crash Shield persistence
  09. Exact timestamp alignment parity: shadow engine == canonical backtest at same cutoff date
  10. NEXT_OPEN transition accounting for GOLDBEES and Pod 2 JUNIORBEES (no close-to-close phantom fill)
  11. Complete-history NSE EQ Bhavcopy zero Top-500 truncation invariant (JUNIORBEES/GOLDBEES continuity)
  12. Exact FIFO Indian Section 111A (20% STCG) / 112A (12.5% LTCG) tax ledger with setoff & carry-forward
"""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.apex_india_3l_shadow import (
    DEFAULT_CAPITAL_INR,
    PARAMETER_HASH,
    IndiaShadowDataError,
    append_ledger,
    compute_stateful_shadow_signal,
    default_zerodha_mtf_snapshot,
    evaluate_pod3_ind_on_rip,
    load_shadow_state,
    save_shadow_state,
    verify_ledger,
)
from src.india_tax_ledger import IndiaFIFOTaxLedger
from src.nse_bhavcopy_loader import load_complete_bhavcopy_panel, load_nifty50_official
from research.run_india_final_frozen_unified_audit import (
    simulate_pod1_complete_next_open,
    simulate_pod2_next_open,
)


@pytest.fixture(scope="module")
def official_nse_data():
    panel = load_complete_bhavcopy_panel()
    nifty = load_nifty50_official(panel["cal"])
    return panel, nifty


def _slice_panel(panel: dict, end_idx: int) -> dict:
    """Slice all panel DataFrames strictly through index `end_idx` (exclusive)."""
    cal_sub = panel["cal"][:end_idx]
    return {
        "cal": cal_sub,
        "r_cc": panel["r_cc"].iloc[:end_idx],
        "r_co": panel["r_co"].iloc[:end_idx],
        "r_oc": panel["r_oc"].iloc[:end_idx],
        "tr_px": panel["tr_px"].iloc[:end_idx],
        "raw_c": panel["raw_c"].iloc[:end_idx],
        "raw_o": panel["raw_o"].iloc[:end_idx],
        "tval": panel["tval"].iloc[:end_idx],
        "etfs": {k: v.iloc[:end_idx] for k, v in panel["etfs"].items()},
        "total_eq_symbols_on_disk": panel["total_eq_symbols_on_disk"],
        "total_eq_rows_on_disk": panel["total_eq_rows_on_disk"],
        "retained_candidate_symbols": panel["retained_candidate_symbols"],
    }


def test_01_exact_3l_trunc_budget_conservation(official_nse_data):
    panel, nifty = official_nse_data
    last_dt = pd.Timestamp(panel["cal"][-1])
    rec, state = compute_stateful_shadow_signal(
        panel,
        nifty,
        capital_inr=DEFAULT_CAPITAL_INR,
        as_of_utc=dt.datetime(last_dt.year, last_dt.month, last_dt.day, 18, 0, tzinfo=dt.timezone.utc),
    )
    assert rec["parameter_hash"] == PARAMETER_HASH
    assert rec["data_source"] == "OFFICIAL_NSE_EQ_AND_INDEX_BHAVCOPY_ZERO_YAHOO"
    assert rec["free_cash_inr"] >= 0.0
    spent = sum(v["value_inr"] for v in rec["pod1_ex_top30_orders"].values()) + sum(
        v["value_inr"] for v in rec["pod2_sip_orders"].values()
    )
    assert abs((spent + rec["free_cash_inr"]) - DEFAULT_CAPITAL_INR) < 1.0
    assert state["parameter_hash"] == PARAMETER_HASH


def test_02_zerodha_mtf_free_cash_rejection_and_scaling():
    # Case A: ₹0 free cash (Pod 2 in JUNIORBEES) -> MUST REJECT Pod 3
    r_rej = evaluate_pod3_ind_on_rip(0.009, 0.012, free_cash_inr=0.0, core_invested_inr=300_000.0)
    assert r_rej["total_overlay_notional_inr"] == 0.0
    assert r_rej["rejected_reason"] == "INSUFFICIENT_FREE_CASH_FOR_ZERODHA_MTF"

    # Case B: ₹90,000 free cash (10% RMS buffer = ₹81,000 usable) vs ₹104,625 required for double trigger -> scales down!
    r_sc = evaluate_pod3_ind_on_rip(0.009, 0.012, free_cash_inr=90_000.0, core_invested_inr=210_000.0)
    assert 0.0 < r_sc["scale_factor"] < 1.0
    assert r_sc["mtf_cash_margin_required_inr"] <= 81_000.01
    assert r_sc["combined_overnight_lev"] <= 2.5001


def test_03_hard_250x_combined_overnight_leverage_cap():
    r_cap = evaluate_pod3_ind_on_rip(
        0.010, 0.015, free_cash_inr=200_000.0, core_invested_inr=300_000.0, capital_inr=300_000.0, overlay_x=3.0
    )
    assert r_cap["combined_overnight_lev"] <= 2.5001


def test_04_broker_mtf_eligibility_snapshot_and_ineligible_rejection():
    snap_inelig = default_zerodha_mtf_snapshot(niftybees_eligible=False, bankbees_eligible=False)
    r_in = evaluate_pod3_ind_on_rip(
        0.012, 0.015, free_cash_inr=120_000.0, core_invested_inr=180_000.0, mtf_snapshot=snap_inelig
    )
    assert r_in["total_overlay_notional_inr"] == 0.0
    assert r_in["rejected_reason"] == "MTF_SYMBOL_INELIGIBLE_IN_BROKER_SNAPSHOT"
    assert r_in["broker_mtf_snapshot"]["symbols"]["NIFTYBEES"]["eligible"] is False

    # Partial eligibility: BANKBEES ineligible, NIFTYBEES eligible at 25% margin
    snap_part = default_zerodha_mtf_snapshot(niftybees_eligible=True, niftybees_margin_pct=25.0, bankbees_eligible=False)
    r_pt = evaluate_pod3_ind_on_rip(
        0.012, 0.015, free_cash_inr=100_000.0, core_invested_inr=200_000.0, mtf_snapshot=snap_part
    )
    assert r_pt["niftybees_notional_inr"] > 0.0
    assert r_pt["bankbees_notional_inr"] == 0.0
    assert r_pt["broker_mtf_snapshot"]["symbols"]["NIFTYBEES"]["margin_pct"] == 25.0


def test_05_simultaneous_future_perturbation_causality_on_complete_bhavcopy(official_nse_data):
    panel, nifty = official_nse_data
    _, W0, _ = simulate_pod1_complete_next_open(panel, nifty)
    p2 = dict(panel)
    p2["r_cc"] = panel["r_cc"].copy()
    p2["tr_px"] = panel["tr_px"].copy()
    p2["raw_c"] = panel["raw_c"].copy()
    p2["tval"] = panel["tval"].copy()
    p2["r_cc"].loc["2022-01-03":] = -p2["r_cc"].loc["2022-01-03":]
    p2["tr_px"].loc["2022-01-03":] = p2["tr_px"].loc["2022-01-03":] * 2.9 + 15.0
    p2["raw_c"].loc["2022-01-03":] = p2["raw_c"].loc["2022-01-03":] * 2.9 + 15.0
    p2["tval"].loc["2022-01-03":] = p2["tval"].loc["2022-01-03":] * 3.0
    _, W1, _ = simulate_pod1_complete_next_open(p2, nifty)
    assert float((W0.loc[:"2021-12-31"] - W1.loc[:"2021-12-31"]).abs().max().max()) == 0.0


def test_06_fail_closed_stale_and_nan_data(official_nse_data):
    panel, nifty = official_nse_data
    future_utc = dt.datetime(2027, 6, 1, tzinfo=dt.timezone.utc)
    with pytest.raises(IndiaShadowDataError, match="Stale official NSE Bhavcopy"):
        compute_stateful_shadow_signal(panel, nifty, as_of_utc=future_utc, max_staleness_days=5)

    bad_nifty = nifty.copy()
    bad_nifty.iloc[-1] = float("nan")
    last_dt = pd.Timestamp(panel["cal"][-1])
    with pytest.raises(IndiaShadowDataError, match="Invalid or NaN official Nifty 50"):
        compute_stateful_shadow_signal(
            panel,
            bad_nifty,
            as_of_utc=dt.datetime(last_dt.year, last_dt.month, last_dt.day, 18, 0, tzinfo=dt.timezone.utc),
        )


def test_07_sha256_ledger_idempotency_and_tamper_detection(official_nse_data, tmp_path):
    panel, nifty = official_nse_data
    last_dt = pd.Timestamp(panel["cal"][-1])
    ledger = tmp_path / "test_india_ledger.jsonl"
    as_of = dt.datetime(last_dt.year, last_dt.month, last_dt.day, 18, 0, tzinfo=dt.timezone.utc)
    snap = default_zerodha_mtf_snapshot(snapshot_utc=as_of)
    rec, _ = compute_stateful_shadow_signal(
        panel,
        nifty,
        capital_inr=DEFAULT_CAPITAL_INR,
        intraday_index_rets=(0.009, 0.012),
        mtf_snapshot=snap,
        as_of_utc=as_of,
    )
    r1 = append_ledger(rec, ledger)
    r2 = append_ledger(rec, ledger)
    assert r1["record_sha256"] == r2["record_sha256"]
    chk = verify_ledger(ledger)
    assert chk["valid"] is True and chk["record_count"] == 1

    obj = json.loads(ledger.read_text(encoding="utf-8").strip())
    obj["capital_inr"] = 999999.0
    ledger.write_text(json.dumps(obj) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        verify_ledger(ledger)


def test_08_stateful_monthly_pick_and_weekly_regime_cadence_persistence(official_nse_data, tmp_path):
    panel, nifty = official_nse_data
    cal = panel["cal"]
    # Pick a clean month start in 2025 (e.g. first trading day of 2025-05)
    m_start_idx = int(np.searchsorted(cal, pd.Timestamp("2025-05-02")))
    state_path = tmp_path / "state.json"

    # Day 1 (Bootstrap / Month start): refreshes BOTH picks and weekly regime
    p_d1 = _slice_panel(panel, m_start_idx)
    t1 = pd.Timestamp(cal[m_start_idx])
    r1, st1 = compute_stateful_shadow_signal(
        p_d1,
        nifty.iloc[:m_start_idx],
        state=load_shadow_state(state_path),
        target_trade_date=t1,
        as_of_utc=dt.datetime(t1.year, t1.month, t1.day, 9, 0, tzinfo=dt.timezone.utc),
    )
    save_shadow_state(st1, state_path)
    assert r1["cadence"]["monthly_pick_refresh"] is True
    assert r1["cadence"]["weekly_regime_refresh"] is True
    picks_m1 = list(st1["current_picks"])

    # Day 2 (Next day in SAME ISO week & SAME month): MUST NOT refresh picks or regime!
    # Find next day in same ISO week
    same_wk_idx = m_start_idx + 1
    while pd.Timestamp(cal[same_wk_idx]).isocalendar()[:2] != t1.isocalendar()[:2]:
        # If m_start_idx was Friday, advance bootstrap to Monday
        m_start_idx += 1
        t1 = pd.Timestamp(cal[m_start_idx])
        p_d1 = _slice_panel(panel, m_start_idx)
        r1, st1 = compute_stateful_shadow_signal(
            p_d1,
            nifty.iloc[:m_start_idx],
            state=None,
            target_trade_date=t1,
            as_of_utc=dt.datetime(t1.year, t1.month, t1.day, 9, 0, tzinfo=dt.timezone.utc),
        )
        picks_m1 = list(st1["current_picks"])
        same_wk_idx = m_start_idx + 1

    t2 = pd.Timestamp(cal[same_wk_idx])
    r2, st2 = compute_stateful_shadow_signal(
        _slice_panel(panel, same_wk_idx),
        nifty.iloc[:same_wk_idx],
        state=st1,
        target_trade_date=t2,
        as_of_utc=dt.datetime(t2.year, t2.month, t2.day, 9, 0, tzinfo=dt.timezone.utc),
    )
    assert r2["cadence"]["monthly_pick_refresh"] is False
    assert r2["cadence"]["weekly_regime_refresh"] is False
    assert st2["current_picks"] == picks_m1
    assert st2["pick_rebalance_date"] == st1["pick_rebalance_date"]
    assert st2["regime_rebalance_date"] == st1["regime_rebalance_date"]

    # Next ISO week in SAME month: refreshes weekly regime ONLY, carries picks UNCHANGED!
    next_wk_idx = same_wk_idx
    while pd.Timestamp(cal[next_wk_idx]).isocalendar()[:2] == t1.isocalendar()[:2]:
        next_wk_idx += 1
    t3 = pd.Timestamp(cal[next_wk_idx])
    assert t3.month == t1.month
    r3, st3 = compute_stateful_shadow_signal(
        _slice_panel(panel, next_wk_idx),
        nifty.iloc[:next_wk_idx],
        state=st2,
        target_trade_date=t3,
        as_of_utc=dt.datetime(t3.year, t3.month, t3.day, 9, 0, tzinfo=dt.timezone.utc),
    )
    assert r3["cadence"]["monthly_pick_refresh"] is False
    assert r3["cadence"]["weekly_regime_refresh"] is True
    assert st3["current_picks"] == picks_m1
    assert st3["regime_rebalance_date"] == str(t3.date())

    # Next Month: refreshes BOTH picks and weekly regime!
    next_m_idx = next_wk_idx
    while pd.Timestamp(cal[next_m_idx]).month == t1.month:
        next_m_idx += 1
    t4 = pd.Timestamp(cal[next_m_idx])
    r4, st4 = compute_stateful_shadow_signal(
        _slice_panel(panel, next_m_idx),
        nifty.iloc[:next_m_idx],
        state=st3,
        target_trade_date=t4,
        as_of_utc=dt.datetime(t4.year, t4.month, t4.day, 9, 0, tzinfo=dt.timezone.utc),
    )
    assert r4["cadence"]["monthly_pick_refresh"] is True
    assert r4["cadence"]["weekly_regime_refresh"] is True
    assert st4["pick_rebalance_date"] == str(t4.date())


def test_09_exact_timestamp_parity_shadow_vs_canonical_backtest(official_nse_data):
    panel, nifty = official_nse_data
    cal = panel["cal"]
    _, W_bt, _ = simulate_pod1_complete_next_open(panel, nifty)

    # Pick a monthly rebalance date in 2025 where backtest refreshed picks
    m_chg = cal.to_series().dt.month.ne(cal.to_series().dt.month.shift(1)).fillna(False).values
    idxs = [i for i in range(len(cal)) if m_chg[i] and cal[i] >= pd.Timestamp("2025-06-01")]
    i = idxs[0]
    bt_row = W_bt.iloc[i]
    bt_stocks = sorted([s for s in bt_row.index if s != "GOLDBEES" and bt_row[s] > 0.0])

    # Run shadow engine strictly on data through cal[i-1] (panel[:i]) for trade date cal[i]
    t_trade = pd.Timestamp(cal[i])
    rec, st = compute_stateful_shadow_signal(
        _slice_panel(panel, i),
        nifty.iloc[:i],
        state=None,
        target_trade_date=t_trade,
        as_of_utc=dt.datetime(t_trade.year, t_trade.month, t_trade.day, 9, 0, tzinfo=dt.timezone.utc),
    )
    sh_stocks = sorted(st["current_picks"])
    assert sh_stocks == bt_stocks, f"Shadow picks {sh_stocks} != Backtest picks {bt_stocks}"
    assert abs(float(bt_row["GOLDBEES"]) - float(rec["regime"]["gold_frac"])) < 1e-6


def test_10_next_open_gold_and_pod2_transition_accounting():
    """Verify Pod 2 earns jb_oc (NOT jb_co) on SIP entry day and jb_co (NOT jb_oc) on SIP exit day."""
    dates = pd.bdate_range("2025-01-01", "2025-01-15")
    # Day 0..4 are [T+1..T+5] (in_sip=True); Day 5 (index 5) is first day outside SIP (exit at Open[5])
    jb_co = np.zeros(len(dates))
    jb_oc = np.zeros(len(dates))
    jb_co[0] = 0.05   # Overnight gap BEFORE entry on Day 0 -> MUST NOT be earned!
    jb_oc[0] = 0.01   # Intraday AFTER entry on Day 0 -> MUST be earned!
    jb_co[5] = 0.03   # Overnight gap BEFORE exit at Open[5] -> MUST be earned!
    jb_oc[5] = -0.04  # Intraday AFTER exit at Open[5] -> MUST NOT be earned!

    jb_df = pd.DataFrame({"r_co": jb_co, "r_oc": jb_oc}, index=dates)
    panel = {"cal": dates, "etfs": {"JUNIORBEES": jb_df}}
    r_p2, w_p2 = simulate_pod2_next_open(panel)

    # On Day 0 (entry): earned ~+1% minus 5 bps cost, NOT +5% overnight gap
    assert w_p2.iloc[0] == 1.0
    assert abs(r_p2.iloc[0] - ((1.0 - 0.0005) * 1.01 - 1.0)) < 1e-6

    # On Day 5 (exit): earned +3% overnight gap minus 5 bps & DP, NOT -4% intraday drop
    assert w_p2.iloc[5] == 0.0
    assert r_p2.iloc[5] > 0.025


def test_11_complete_bhavcopy_zero_top500_truncation_check(official_nse_data):
    panel, _ = official_nse_data
    n_days = len(panel["cal"])
    # Under the old Top-500 truncated parquet, JUNIORBEES only had ~595/2958 (20%) days!
    # Under complete EQ Bhavcopy, JUNIORBEES and GOLDBEES must have >95% trading-day coverage.
    jb_cov = panel["etfs"]["JUNIORBEES"]["close"].notna().mean()
    gb_cov = panel["etfs"]["GOLDBEES"]["close"].notna().mean()
    assert jb_cov > 0.95, f"JUNIORBEES coverage {jb_cov:.1%} suggests Top-500 truncation!"
    assert gb_cov > 0.95, f"GOLDBEES coverage {gb_cov:.1%} suggests Top-500 truncation!"
    assert panel["total_eq_rows_on_disk"] > 3_500_000, f"Expected full EQ archive (>3.5M rows), got {panel['total_eq_rows_on_disk']}"
    assert n_days >= 2900


def test_12_india_fifo_tax_ledger_section_111a_setoff_and_carryforward():
    tl = IndiaFIFOTaxLedger()
    # FY2024-25: Realise ₹50,000 STCL (carried forward)
    tl.record_buy("STOCKA", pd.Timestamp("2024-06-01"), 100, 1000.0)
    tl.record_sell("STOCKA", pd.Timestamp("2024-09-01"), 100, 500.0)

    # FY2025-26: Realise ₹1,50,000 STCG -> offset by ₹50,000 brought-forward STCL -> ₹1,00,000 taxable @ 20.8% = ₹20,800
    tl.record_buy("STOCKB", pd.Timestamp("2025-05-01"), 100, 1000.0)
    tl.record_sell("STOCKB", pd.Timestamp("2025-08-01"), 100, 2500.0)

    # FY2025-26: Also realise ₹2,25,000 LTCG (>365d) -> ₹1,25,000 exempt -> ₹1,00,000 taxable @ 13.0% = ₹13,000
    tl.record_buy("STOCKC", pd.Timestamp("2024-04-10"), 100, 1000.0)
    tl.record_sell("STOCKC", pd.Timestamp("2025-05-10"), 100, 3250.0)

    sched = {row["fy"]: row for row in tl.compute_fy_tax_schedule()}
    assert sched["FY2024-25"]["total_tax_inr"] == 0.0
    assert sched["FY2024-25"]["cf_stcl_eoy_inr"] == 50_000.0
    assert sched["FY2025-26"]["taxable_stcg_inr"] == 100_000.0
    assert sched["FY2025-26"]["tax_stcg_111a_inr"] == 20_800.0
    assert sched["FY2025-26"]["taxable_ltcg_inr"] == 100_000.0
    assert sched["FY2025-26"]["tax_ltcg_112a_inr"] == 13_000.0
    assert sched["FY2025-26"]["total_tax_inr"] == 33_800.0


def test_13_virtual_broker_pod3_full_entry_overnight_exit_lifecycle(tmp_path):
    """Proves Pod 3 15:20 entry -> persisted pod3_overnight state -> 09:20 exit with exact MTF charges & FIFO tax."""
    from src.apex_india_virtual_broker import (
        _new_track,
        enter_pod3_overnight,
        exit_pod3_overnight,
    )

    tr = _new_track("V4_4POD", capital_inr=300_000.0)
    tr["cash_inr"] = 120_000.0
    blotter = tmp_path / "blotter_v4.jsonl"

    # Trigger both NIFTY (>0.75%) and BANKNIFTY (>1.00%)
    p3_eval = evaluate_pod3_ind_on_rip(0.009, 0.013, free_cash_inr=120_000.0, core_invested_inr=180_000.0)
    assert p3_eval["total_overlay_notional_inr"] > 0.0

    # 1. 15:20 IST Entry
    entry_fills = enter_pod3_overnight(
        tr, p3_eval, prices={"NIFTYBEES": 290.0, "BANKBEES": 650.0}, trade_date="2026-12-22", blotter_path=blotter
    )
    assert len(entry_fills) == 2
    assert tr["pod3_overnight"] is not None
    assert "NIFTYBEES" in tr["pod3_overnight"]["legs"]
    assert "BANKBEES" in tr["pod3_overnight"]["legs"]
    assert all(f["side"] == "BUY_MTF" for f in entry_fills)
    assert tr["total_charges_inr"] > 40.0  # ₹20/leg brokerage + half-spread

    # 2. 09:20 IST Next-Session Exit (+0.5% overnight gain)
    cash_before_exit = tr["cash_inr"]
    exit_fills = exit_pod3_overnight(
        tr, prices={"NIFTYBEES": 291.45, "BANKBEES": 653.25}, exit_date="2026-12-23", blotter_path=blotter
    )
    assert len(exit_fills) == 2
    assert tr["pod3_overnight"] is None
    assert all(f["side"] == "SELL_MTF" for f in exit_fills)
    assert tr["total_mtf_interest_inr"] > 0.0
    assert tr["cash_inr"] > cash_before_exit
    # FIFO realised events must contain both Pod 3 legs in the SAME track tax ledger
    assert len(tr["realised_events"]) == 2
    assert all(ev["bucket"] == "STCG_111A" for ev in tr["realised_events"])


def test_14_dedicated_v4_pod2_t2_target_generator():
    """Proves V4 Pod 2 uses dedicated T-2 15:20 -> T+5 15:20 target generator independent of v3."""
    from src.apex_india_virtual_broker import compute_v4_pod2_target

    cal = pd.bdate_range("2026-01-01", "2026-02-28")
    # 2026-01-29 is T-2 of Jan 2026 (29, 30 are last 2 bdays) -> MUST be active
    t_in = compute_v4_pod2_target(pd.Timestamp("2026-01-29"), cal, nav_inr=300_000.0, juniorbees_price=750.0, weight=0.24)
    assert "JUNIORBEES" in t_in
    assert t_in["JUNIORBEES"]["qty"] == int((300_000.0 * 0.24) // 750.0)
    # 2026-01-28 is T-3 -> MUST NOT be active under canonical T-2 convention!
    t_t3 = compute_v4_pod2_target(pd.Timestamp("2026-01-28"), cal, nav_inr=300_000.0, juniorbees_price=750.0, weight=0.24)
    assert t_t3 == {}
    # 2026-01-15 is mid-month -> MUST be empty
    t_mid = compute_v4_pod2_target(pd.Timestamp("2026-01-15"), cal, nav_inr=300_000.0, juniorbees_price=750.0, weight=0.24)
    assert t_mid == {}


def test_15_pod4_gold_stale_fail_closed_and_zero_mtf_cash_yield():
    """Proves Pod 4 Gold hard-fails on stale data and FREE_MTF_CASH_DAILY_YIELD == 0.0."""
    from src.apex_india_virtual_broker import (
        FREE_MTF_CASH_DAILY_YIELD,
        blotter_path_for_track,
        evaluate_pod4_gold_signal_strict,
    )

    assert FREE_MTF_CASH_DAILY_YIELD == 0.0
    assert blotter_path_for_track("V4_4POD") != blotter_path_for_track("V3_FROZEN")

    dates = pd.bdate_range("2025-01-01", periods=150)
    gold_s = pd.Series(np.linspace(80.0, 100.0, 150), index=dates)
    # Fresh cutoff -> succeeds
    assert evaluate_pod4_gold_signal_strict(gold_s, cutoff_dt=dates[-1]) is True
    # Stale cutoff (1 day beyond gold series) -> MUST hard-fail!
    with pytest.raises(IndiaShadowDataError):
        evaluate_pod4_gold_signal_strict(gold_s, cutoff_dt=dates[-1] + pd.Timedelta(days=1))


def test_16_historical_time_varying_india_tax_rates():
    """Proves historical Indian STCG/LTCG statutory rate transitions (15%->20% STCG, 10%->12.5% LTCG)."""
    tl = IndiaFIFOTaxLedger(use_historical_rates=True)
    # FY2022-23 (pre-Budget 2024): ₹1,00,000 STCG -> 15% * 1.04 = 15.6% = ₹15,600
    tl.record_buy("OLDSTK", pd.Timestamp("2022-05-01"), 100, 1000.0)
    tl.record_sell("OLDSTK", pd.Timestamp("2022-09-01"), 100, 2000.0)
    # FY2025-26 (post-Budget 2024): ₹1,00,000 STCG -> 20% * 1.04 = 20.8% = ₹20,800
    tl.record_buy("NEWSTK", pd.Timestamp("2025-05-01"), 100, 1000.0)
    tl.record_sell("NEWSTK", pd.Timestamp("2025-09-01"), 100, 2000.0)

    sched = {r["fy"]: r for r in tl.compute_fy_tax_schedule()}
    assert abs(sched["FY2022-23"]["tax_stcg_111a_inr"] - 15_600.0) < 0.01
    assert abs(sched["FY2025-26"]["tax_stcg_111a_inr"] - 20_800.0) < 0.01


def test_17_tier2_liquidcase_treasury_tranching():
    """Proves V5D Tier-2 LIQUIDCASE strictly preserves 40% MTF free cash and sweeps ONLY excess idle cash."""
    from src.apex_india_virtual_broker import compute_tier2_liquidcase_target

    # Case A: Pod 1 fully invested (₹1.68L), Pod 2 OFF, Pod 4 Gold OFF -> total idle ₹1.32L;
    # retaining 40% (₹1.20L) MTF reserve sweeps ONLY ₹12,000 into LIQUIDCASE!
    t_a = compute_tier2_liquidcase_target(
        nav_inr=300_000.0, pod1_invested_target_inr=168_000.0, pod4_gold_active=False, liquidcase_price=117.56
    )
    assert "LIQUIDCASE" in t_a
    assert t_a["LIQUIDCASE"]["qty"] == int(12_000.0 // 117.56)
    assert t_a["LIQUIDCASE"]["pod"] == "TREASURY_LIQUIDCASE"
    assert t_a["LIQUIDCASE"]["is_equity_stt"] is False

    # Case B: Pod 1 fully invested AND Pod 4 Gold ON -> total idle ₹72k (< ₹1.20L 40% MTF reserve) -> ZERO LIQUIDCASE!
    t_b = compute_tier2_liquidcase_target(
        nav_inr=300_000.0, pod1_invested_target_inr=168_000.0, pod4_gold_active=True, liquidcase_price=117.56
    )
    assert t_b == {}

    # Case C: Pod 1 in BEAR_SHIELD (₹0 equity) + Pod 2 OFF + Pod 4 Gold OFF -> total idle ₹3.00L;
    # retaining 40% (₹1.20L) MTF reserve sweeps ₹1.80L into LIQUIDCASE!
    t_c = compute_tier2_liquidcase_target(
        nav_inr=300_000.0, pod1_invested_target_inr=0.0, pod4_gold_active=False, liquidcase_price=117.56
    )
    assert t_c["LIQUIDCASE"]["qty"] == int(180_000.0 // 117.56)

    # Case D: Pod 1 in BEAR_SHIELD (₹0) + Pod 2 ACTIVE (₹72k) + Pod 4 OFF -> total idle ₹2.28L;
    # retaining 40% (₹1.20L) MTF reserve sweeps ₹1.08L (NEVER leaves 0% MTF cash during SIP window!).
    t_d = compute_tier2_liquidcase_target(
        nav_inr=300_000.0,
        pod1_invested_target_inr=0.0,
        pod2_invested_target_inr=72_000.0,
        pod4_gold_active=False,
        liquidcase_price=117.56,
    )
    assert t_d["LIQUIDCASE"]["qty"] == int(108_000.0 // 117.56)


def test_18_pod3_margin_cash_blocking_and_no_double_use(tmp_path):
    """Proves Pod 3 blocks MTF margin from cash_inr, prevents 19:00 double-use, and restores margin once at 09:20."""
    from src.apex_india_virtual_broker import (
        _execute_virtual_rebalance,
        _new_track,
        compute_track_valuation,
        enter_pod3_overnight,
        exit_pod3_overnight,
    )

    tr = _new_track("V4_4POD", capital_inr=300_000.0)
    tr["cash_inr"] = 100_000.0
    blotter = tmp_path / "blotter_v4.jsonl"

    # Trigger NIFTY only (>0.75%): 0.75x * ₹3L = ₹2.25L NIFTYBEES @ 20% margin = ~₹45,000 blocked
    p3_eval = evaluate_pod3_ind_on_rip(0.009, 0.002, free_cash_inr=100_000.0, core_invested_inr=200_000.0)
    enter_pod3_overnight(tr, p3_eval, prices={"NIFTYBEES": 300.0, "BANKBEES": 650.0}, trade_date="2026-12-22", blotter_path=blotter)

    blocked = tr["blocked_mtf_margin_inr"]
    assert 44_000.0 <= blocked <= 45_500.0
    assert tr["cash_inr"] < 56_000.0  # ₹100k - ~₹45k blocked - entry cost

    # Valuation: NAV includes blocked margin, free_cash excludes it
    val = compute_track_valuation(tr, {"NIFTYBEES": 300.0}, "2026-12-22")
    assert val["blocked_mtf_margin_inr"] == blocked
    assert abs(val["free_cash_inr"] - tr["cash_inr"]) < 0.01
    assert abs(val["nav_inr"] - (tr["cash_inr"] + blocked)) < 0.01

    # Simulate 19:00 rebalance trying to buy ₹80,000 of LIQUIDCASE while Pod 3 is open -> MUST NOT touch blocked margin!
    _execute_virtual_rebalance(
        tr,
        {"LIQUIDCASE": {"qty": 800, "price": 100.0, "pod": "TREASURY_LIQUIDCASE", "is_equity_stt": False, "tax_asset_class": "SPECIFIED_DEBT_MF_50AA"}},
        trade_date="2026-12-22",
        blotter_path=blotter,
    )
    assert tr["positions"]["LIQUIDCASE"]["qty"] < 560  # strictly capped by ~₹55k unblocked cash!
    assert tr["blocked_mtf_margin_inr"] == blocked
    assert tr["cash_inr"] >= 0.0

    # Next morning 09:20 exit -> blocked margin restored cleanly to cash_inr, positive BTST/MTF profit routed to T+1 unsettled_cash_inr
    cash_before_exit = tr["cash_inr"]
    exit_pod3_overnight(tr, prices={"NIFTYBEES": 303.0}, exit_date="2026-12-23", blotter_path=blotter)
    assert tr["blocked_mtf_margin_inr"] == 0.0
    assert tr["pod3_overnight"] is None
    assert abs(tr["cash_inr"] - (cash_before_exit + blocked)) < 0.02
    assert tr["unsettled_cash_inr"] > 0.0
    assert tr["cash_inr"] + tr["unsettled_cash_inr"] > cash_before_exit + blocked


def test_19_liquidcase_section50aa_tax_classification():
    """Proves 2026 LIQUIDCASE held >365d is taxed under Section 50AA slab rate, NEVER Gold 12.5% LTCG."""
    tl = IndiaFIFOTaxLedger(use_historical_rates=True)
    # Buy LIQUIDCASE in 2026 and hold 400 days (>365d) -> MUST remain SLAB_NON_EQUITY (31.2%), NOT GOLD_LTCG_125!
    tl.record_buy("LIQUIDCASE", pd.Timestamp("2026-01-10"), 1000, 100.0, is_equity_stt=False, tax_asset_class="SPECIFIED_DEBT_MF_50AA")
    evs = tl.record_sell("LIQUIDCASE", pd.Timestamp("2027-02-14"), 1000, 110.0)
    assert len(evs) == 1
    assert evs[0].holding_days == 400
    assert evs[0].bucket == "SLAB_NON_EQUITY"

    sched = {r["fy"]: r for r in tl.compute_fy_tax_schedule()}
    # ₹10,000 gain @ 30% * 1.04 = ₹3,120 (NOT 12.5% * 1.04 = ₹1,300!)
    assert abs(sched["FY2026-27"]["total_tax_inr"] - 3_120.0) < 0.01


def test_20_fy2024_25_intra_year_ltcg_and_stcg_budget_transition():
    """Proves exact FY2024-25 pre-/post-23-Jul-2024 partitioning for BOTH LTCG (10% vs 12.5%) and STCG (15% vs 20%)."""
    # Case A: FY2024-25 with BOTH pre-23-Jul LTCG (₹2,00,000) and post-23-Jul LTCG (₹2,00,000)
    # Total LTCG = ₹4,00,000; ₹1,25,000 exemption applied chronologically to pre-23-Jul first ->
    # taxable_pre = ₹75,000 @ 10% = ₹7,500; taxable_post = ₹2,00,000 @ 12.5% = ₹25,000; total base = ₹32,500 * 1.04 = ₹33,800
    tl = IndiaFIFOTaxLedger(use_historical_rates=True)
    tl.record_buy("PRELT", pd.Timestamp("2022-01-01"), 100, 1000.0, tax_asset_class="EQUITY_STT")
    tl.record_sell("PRELT", pd.Timestamp("2024-06-01"), 100, 3000.0)  # +₹2,00,000 pre-23-Jul LTCG
    tl.record_buy("POSTLT", pd.Timestamp("2022-01-01"), 100, 1000.0, tax_asset_class="EQUITY_STT")
    tl.record_sell("POSTLT", pd.Timestamp("2024-09-01"), 100, 3000.0)  # +₹2,00,000 post-23-Jul LTCG
    sched = {r["fy"]: r for r in tl.compute_fy_tax_schedule()}
    assert abs(sched["FY2024-25"]["tax_ltcg_112a_inr"] - 33_800.0) < 0.01

    # Case B: FY2024-25 with ONLY pre-23-Jul LTCG (₹2,00,000) -> ₹1,00,000 exemption cap, ₹1,00,000 @ 10% * 1.04 = ₹10,400
    tl2 = IndiaFIFOTaxLedger(use_historical_rates=True)
    tl2.record_buy("PREONLY", pd.Timestamp("2022-01-01"), 100, 1000.0, tax_asset_class="EQUITY_STT")
    tl2.record_sell("PREONLY", pd.Timestamp("2024-06-01"), 100, 3000.0)
    sched2 = {r["fy"]: r for r in tl2.compute_fy_tax_schedule()}
    assert abs(sched2["FY2024-25"]["tax_ltcg_112a_inr"] - 10_400.0) < 0.01


def test_21_smart_kite_token_parser():
    from src.apex_india_virtual_broker import extract_kite_request_token

    tok = "1xJ5V6SPiSQ16TPXW2kR4YzLskBV4f3E"
    # 1. Normal desktop redirect URL
    assert extract_kite_request_token(f"http://127.0.0.1:5000/?action=login&status=success&request_token={tok}") == tok
    # 2. iOS Chrome error_page_loaded.html single-encoded
    ios_url = f"file:///private/var/containers/Bundle/Application/XYZ/stable.app/error_page_loaded.html?url=http://127.0.0.1:5000/?action%3Dlogin%26request_token%3D{tok}&dontLoad=true"
    assert extract_kite_request_token(ios_url) == tok
    # 3. Double-encoded mobile wrapper with surrounding prose
    dbl = f"Here is today's token: https://x/?url=http%253A%252F%252F127.0.0.1%252F%253Frequest_token%253D{tok}%2526status%253Dsuccess"
    assert extract_kite_request_token(dbl) == tok
    # 4. Bare 32-char token pasted directly
    assert extract_kite_request_token(tok) == tok
    # 5. /token prefix
    assert extract_kite_request_token(f"/token {tok}") == tok
    # 6. Random chat text must NOT falsely trigger
    assert extract_kite_request_token("hello how is the portfolio doing today?") is None


def _make_synthetic_panel(end_date: str, n_days: int = 280) -> tuple[dict, pd.Series]:
    """Build a self-contained official-format NSE Bhavcopy panel (zero external cache dependency)."""
    cal = pd.bdate_range(end=pd.Timestamp(end_date), periods=n_days)
    rng = np.random.default_rng(42)
    syms = [f"STK{i:03d}" for i in range(1, 131)]
    rets = rng.normal(0.0008, 0.012, size=(n_days, len(syms)))
    r_cc = pd.DataFrame(rets, index=cal, columns=syms)
    r_co = pd.DataFrame(0.0, index=cal, columns=syms)
    r_oc = r_cc.copy()
    tr_px = (1.0 + r_cc).cumprod() * 500.0
    raw_c = tr_px.copy()
    raw_o = tr_px.copy()
    # Deterministic turnover ranks so ranks 31..125 are always populated
    tval_base = np.linspace(1e10, 1e8, len(syms))
    tval = pd.DataFrame(np.tile(tval_base, (n_days, 1)), index=cal, columns=syms)

    etfs = {}
    for etf, base_px in (("GOLDBEES", 100.0), ("JUNIORBEES", 700.0), ("NIFTYBEES", 290.0), ("BANKBEES", 650.0)):
        # Flat/downtrending GOLDBEES so Pod 4 stays inactive (Tier-2 LIQUIDCASE active)
        if etf == "GOLDBEES":
            px_arr = np.linspace(base_px * 1.05, base_px * 0.95, n_days)
        else:
            px_arr = np.linspace(base_px * 0.95, base_px * 1.05, n_days)
        s = pd.Series(px_arr, index=cal)
        er = s.pct_change().fillna(0.0)
        etfs[etf] = pd.DataFrame(
            {"open": s, "close": s, "prev_close": s.shift(1).bfill(), "turnover_inr": 1e9, "r_cc": er, "r_co": 0.0, "r_oc": er, "tr_px": s},
            index=cal,
        )

    panel = {
        "cal": cal,
        "r_cc": r_cc,
        "r_co": r_co,
        "r_oc": r_oc,
        "tr_px": tr_px,
        "raw_c": raw_c,
        "raw_o": raw_o,
        "tval": tval,
        "etfs": etfs,
        "total_eq_symbols_on_disk": len(syms) + 4,
        "total_eq_rows_on_disk": n_days * (len(syms) + 4),
        "retained_candidate_symbols": len(syms),
    }
    nifty = pd.Series(np.linspace(22_000.0, 25_500.0, n_days), index=cal)
    return panel, nifty


def test_22_pod3_1520_to_1900_same_day_cycle_preserves_blocked_margin_and_0920_single_release(tmp_path, monkeypatch):
    """
    End-to-end daemon sequence test through run_shadow_cycle + run_pod3_morning_exit_all:
      1. 15:20 IST on 2026-12-23 (Bhavcopy still at 2026-12-22): opens Pod 3 MTF and blocks margin.
      2. 19:00 IST on 2026-12-23 (Bhavcopy refreshed to 2026-12-23): MUST NOT close Pod 3 or reuse blocked margin!
      3. 09:20 IST on 2026-12-24: closes Pod 3 and releases blocked margin EXACTLY ONCE (idempotent on re-run).
    """
    import src.apex_india_virtual_broker as vb

    panel_d1, nifty_d1 = _make_synthetic_panel("2026-12-22")
    panel_d2, nifty_d2 = _make_synthetic_panel("2026-12-23")
    active = {"panel": panel_d1, "nifty": nifty_d1}

    monkeypatch.setattr(vb, "update_official_nse_cache", lambda *a, **kw: active.update(panel=panel_d2, nifty=nifty_d2))
    monkeypatch.setattr(vb, "load_complete_bhavcopy_panel", lambda *a, **kw: active["panel"])
    monkeypatch.setattr(vb, "load_nifty50_official", lambda *a, **kw: active["nifty"])
    monkeypatch.setattr(vb, "_latest_bhav_symbol_close", lambda sym: 117.56 if sym == "LIQUIDCASE" else None)
    monkeypatch.setattr(vb, "fetch_kite_ltps", lambda syms, *a, **kw: {"NIFTYBEES": 300.0, "BANKBEES": 650.0, "LIQUIDCASE": 117.56})

    state_path = tmp_path / "state.json"
    nav_path = tmp_path / "nav.jsonl"

    # 1. 15:20 IST on 2026-12-23 (Bhavcopy still at 2026-12-22): trigger NIFTY > +0.75%
    r1520 = vb.run_shadow_cycle(
        refresh_nse=False,
        evaluate_pod3=True,
        state_path=state_path,
        blotter_dir=tmp_path,
        nav_path=nav_path,
        override_intraday_rets=(0.009, 0.002),
        execution_date="2026-12-23",
    )
    st_after_1520 = vb.load_broker_state(state_path)
    v4_1520 = st_after_1520["tracks"]["V4_4POD"]
    assert v4_1520["pod3_overnight"] is not None
    assert v4_1520["pod3_overnight"]["entry_date"] == "2026-12-23"
    blocked_1520 = v4_1520["blocked_mtf_margin_inr"]
    assert blocked_1520 > 30_000.0
    assert v4_1520["cash_inr"] >= 0.0
    assert r1520["summaries"]["V4_4POD"]["blocked_mtf_margin_inr"] == blocked_1520

    # 2. 19:00 IST on 2026-12-23 (Bhavcopy refreshes to 2026-12-23): Pod 3 MUST remain open & margin MUST stay blocked!
    vb.run_shadow_cycle(
        refresh_nse=True,
        evaluate_pod3=False,
        state_path=state_path,
        blotter_dir=tmp_path,
        nav_path=nav_path,
        execution_date="2026-12-23",
    )
    st_after_1900 = vb.load_broker_state(state_path)
    v4_1900 = st_after_1900["tracks"]["V4_4POD"]
    assert v4_1900["pod3_overnight"] is not None
    assert v4_1900["pod3_overnight"]["entry_date"] == "2026-12-23"
    assert v4_1900["blocked_mtf_margin_inr"] == blocked_1520
    assert v4_1900["cash_inr"] >= 0.0

    # 3. 09:20 IST on 2026-12-24: exact single margin release + realised P&L + MTF interest
    cash_before_exit = v4_1900["cash_inr"]
    leg = v4_1900["pod3_overnight"]["legs"]["NIFTYBEES"]
    ex1 = vb.run_pod3_morning_exit_all(
        state_path=state_path,
        blotter_dir=tmp_path,
        override_prices={"NIFTYBEES": 303.0, "BANKBEES": 655.0},
        exit_date="2026-12-24",
    )
    assert ex1["fills_count"] >= 2  # V4 + V3 each exit NIFTYBEES
    st_after_0920 = vb.load_broker_state(state_path)
    v4_0920 = st_after_0920["tracks"]["V4_4POD"]
    assert v4_0920["pod3_overnight"] is None
    assert v4_0920["blocked_mtf_margin_inr"] == 0.0

    exp_gross_pnl = leg["qty"] * (303.0 - leg["entry_price"])
    exp_interest = round(leg["funded_inr"] * vb.MTF_DAILY_RATE * 1, 2)
    exp_stt_gst = round(leg["qty"] * 303.0 * (vb.MTF_ETF_SELL_STT_RATE + vb.MTF_EXCHANGE_SEBI_GST_RATE), 2)
    exp_exit_chg = round(vb.MTF_BROK_PER_SIDE_INR + leg["qty"] * 303.0 * vb.ETF_POD3_HALF_SPREAD + exp_stt_gst + vb.MTF_UNPLEDGE_DP_INR, 2)
    exp_net_pnl = round(exp_gross_pnl - exp_exit_chg - exp_interest, 2)
    exp_settled_cash = round(
        cash_before_exit + float(v4_1900.get("unsettled_cash_inr", 0.0)) + blocked_1520 + min(0.0, exp_net_pnl),
        2,
    )
    exp_unsettled_profit = max(0.0, exp_net_pnl)
    assert abs(v4_0920["cash_inr"] - exp_settled_cash) < 0.02
    assert abs(v4_0920["unsettled_cash_inr"] - exp_unsettled_profit) < 0.02
    assert abs((v4_0920["cash_inr"] + v4_0920["unsettled_cash_inr"]) - (exp_settled_cash + exp_unsettled_profit)) < 0.02

    # Second 09:20 exit call MUST be a strict no-op (never releases margin twice!)
    ex2 = vb.run_pod3_morning_exit_all(
        state_path=state_path,
        blotter_dir=tmp_path,
        override_prices={"NIFTYBEES": 303.0, "BANKBEES": 655.0},
        exit_date="2026-12-24",
    )
    assert ex2["fills_count"] == 0
    assert vb.load_broker_state(state_path)["tracks"]["V4_4POD"]["cash_inr"] == v4_0920["cash_inr"]


def test_23_pod3_atomic_price_validation_prevents_partial_margin_leak_or_double_release(tmp_path):
    """Missing price on a second Pod 3 leg must fail atomically with zero cash/margin mutation."""
    from src.apex_india_virtual_broker import _new_track, enter_pod3_overnight, exit_pod3_overnight

    tr = _new_track("V4_4POD", capital_inr=300_000.0)
    tr["cash_inr"] = 120_000.0
    blotter = tmp_path / "blotter_atomic.jsonl"

    p3_eval = evaluate_pod3_ind_on_rip(0.009, 0.013, free_cash_inr=120_000.0, core_invested_inr=180_000.0)
    # Missing BANKBEES price at entry -> MUST NOT deduct NIFTYBEES margin or write blotter!
    with pytest.raises(IndiaShadowDataError, match="BANKBEES"):
        enter_pod3_overnight(tr, p3_eval, prices={"NIFTYBEES": 300.0}, trade_date="2026-12-22", blotter_path=blotter)
    assert tr["cash_inr"] == 120_000.0
    assert tr["blocked_mtf_margin_inr"] == 0.0
    assert tr["pod3_overnight"] is None
    assert not blotter.exists()

    # Valid entry with both prices
    enter_pod3_overnight(
        tr, p3_eval, prices={"NIFTYBEES": 300.0, "BANKBEES": 650.0}, trade_date="2026-12-22", blotter_path=blotter
    )
    cash_open = tr["cash_inr"]
    blocked_open = tr["blocked_mtf_margin_inr"]
    assert blocked_open > 0.0

    # Missing NIFTYBEES exit price -> BANKBEES MUST NOT partially exit or partially release margin!
    with pytest.raises(IndiaShadowDataError, match="NIFTYBEES"):
        exit_pod3_overnight(tr, prices={"BANKBEES": 655.0}, exit_date="2026-12-23", blotter_path=blotter)
    assert tr["cash_inr"] == cash_open
    assert tr["blocked_mtf_margin_inr"] == blocked_open
    assert tr["pod3_overnight"] is not None

    # Complete exit succeeds cleanly and releases blocked margin exactly once
    exit_pod3_overnight(
        tr, prices={"NIFTYBEES": 303.0, "BANKBEES": 655.0}, exit_date="2026-12-23", blotter_path=blotter
    )
    assert tr["blocked_mtf_margin_inr"] == 0.0
    assert tr["pod3_overnight"] is None


def test_24_liquidcase_50aa_vs_gold_etf_and_invalid_tax_class_guard():
    """Proves LIQUIDCASE always routes to Section 50AA (never Gold LTCG), GOLDBEES gets Gold ETF LTCG, and invalid classes fail closed."""
    tl = IndiaFIFOTaxLedger(use_historical_rates=True)

    # Even without explicit tax_asset_class, LIQUIDCASE with is_equity_stt=False must infer SPECIFIED_DEBT_MF_50AA!
    tl.record_buy("LIQUIDCASE", pd.Timestamp("2025-01-10"), 1000, 100.0, is_equity_stt=False)
    lc_evs = tl.record_sell("LIQUIDCASE", pd.Timestamp("2026-06-15"), 1000, 110.0)
    assert lc_evs[0].holding_days > 365
    assert lc_evs[0].bucket == "SLAB_NON_EQUITY"

    # GOLDBEES held >365d post-Budget-2024 must receive Gold ETF 12.5% LTCG (NOT slab!)
    tl.record_buy("GOLDBEES", pd.Timestamp("2025-01-10"), 1000, 100.0, is_equity_stt=False)
    gb_evs = tl.record_sell("GOLDBEES", pd.Timestamp("2026-06-15"), 1000, 110.0)
    assert gb_evs[0].holding_days > 365
    assert gb_evs[0].bucket == "GOLD_LTCG_125"

    sched = {r["fy"]: r for r in tl.compute_fy_tax_schedule()}
    # LIQUIDCASE ₹10,000 @ 30% * 1.04 = ₹3,120; GOLDBEES ₹10,000 @ 12.5% * 1.04 = ₹1,300 -> total ₹4,420
    assert abs(sched["FY2026-27"]["total_tax_inr"] - 4_420.0) < 0.01

    with pytest.raises(ValueError, match="Unknown tax_asset_class"):
        tl.record_buy("LIQUIDCASE", pd.Timestamp("2026-01-01"), 10, 100.0, is_equity_stt=False, tax_asset_class="BAD_CLASS")


def test_25_fy2024_25_ltcg_boundary_dates_and_loss_setoff():
    """Proves exact 2024-07-22 vs 2024-07-23 LTCG cutoff dates and intra-year pre/post loss setoff in FY2024-25."""
    # 1. Exact pre-cutoff boundary (2024-07-22): 10% rate, ₹1,00,000 cap
    tl_pre = IndiaFIFOTaxLedger(use_historical_rates=True)
    tl_pre.record_buy("STK1", pd.Timestamp("2022-01-01"), 100, 1000.0, tax_asset_class="EQUITY_STT")
    tl_pre.record_sell("STK1", pd.Timestamp("2024-07-22"), 100, 1800.0)  # +₹80,000 fully under ₹1L cap
    s_pre = tl_pre.compute_fy_tax_schedule()[0]
    assert s_pre["ltcg_exemption_inr"] == 100_000.0
    assert s_pre["ltcg_rate"] == 0.10
    assert s_pre["tax_ltcg_112a_inr"] == 0.0

    # 2. Exact post-cutoff boundary (2024-07-23): 12.5% rate, ₹1,25,000 exemption
    tl_post = IndiaFIFOTaxLedger(use_historical_rates=True)
    tl_post.record_buy("STK2", pd.Timestamp("2022-01-01"), 100, 1000.0, tax_asset_class="EQUITY_STT")
    tl_post.record_sell("STK2", pd.Timestamp("2024-07-23"), 100, 3000.0)  # +₹2,00,000 -> ₹75k * 12.5% * 1.04 = ₹9,750
    s_post = tl_post.compute_fy_tax_schedule()[0]
    assert s_post["ltcg_exemption_inr"] == 125_000.0
    assert abs(s_post["tax_ltcg_112a_inr"] - 9_750.0) < 0.01

    # 3. Pre-cutoff LTCL (-₹50,000) + Post-cutoff LTCG (+₹2,00,000) -> net ₹1,50,000 post-cutoff -> ₹25k * 12.5% * 1.04 = ₹3,250
    tl_mix1 = IndiaFIFOTaxLedger(use_historical_rates=True)
    tl_mix1.record_buy("LOSS1", pd.Timestamp("2022-01-01"), 100, 1000.0, tax_asset_class="EQUITY_STT")
    tl_mix1.record_sell("LOSS1", pd.Timestamp("2024-06-15"), 100, 500.0)
    tl_mix1.record_buy("GAIN1", pd.Timestamp("2022-01-01"), 100, 1000.0, tax_asset_class="EQUITY_STT")
    tl_mix1.record_sell("GAIN1", pd.Timestamp("2024-09-15"), 100, 3000.0)
    s_mix1 = tl_mix1.compute_fy_tax_schedule()[0]
    assert abs(s_mix1["tax_ltcg_112a_inr"] - 3_250.0) < 0.01

    # 4. Pre-cutoff LTCG (+₹2,00,000) + Post-cutoff LTCL (-₹50,000) -> net ₹1,50,000 pre-cutoff -> ₹50k * 10% * 1.04 = ₹5,200
    tl_mix2 = IndiaFIFOTaxLedger(use_historical_rates=True)
    tl_mix2.record_buy("GAIN2", pd.Timestamp("2022-01-01"), 100, 1000.0, tax_asset_class="EQUITY_STT")
    tl_mix2.record_sell("GAIN2", pd.Timestamp("2024-06-15"), 100, 3000.0)
    tl_mix2.record_buy("LOSS2", pd.Timestamp("2022-01-01"), 100, 1000.0, tax_asset_class="EQUITY_STT")
    tl_mix2.record_sell("LOSS2", pd.Timestamp("2024-09-15"), 100, 500.0)
    s_mix2 = tl_mix2.compute_fy_tax_schedule()[0]
    assert abs(s_mix2["tax_ltcg_112a_inr"] - 5_200.0) < 0.01


def test_26_dashboard_fail_closed_when_exposed_without_password(tmp_path):
    """Dashboard must refuse to start on non-loopback or --require-auth without a configured password hash."""
    from src.apex_india_dashboard import (
        configure_dashboard_login,
        create_dashboard_server,
        verify_dashboard_password,
    )

    sec_path = tmp_path / ".secrets.json"
    with pytest.raises(RuntimeError, match="Refusing to expose"):
        create_dashboard_server(host="0.0.0.0", port=0, secrets_path=sec_path)
    with pytest.raises(RuntimeError, match="Refusing to expose"):
        create_dashboard_server(host="127.0.0.1", port=0, require_auth=True, secrets_path=sec_path)
    with pytest.raises(ValueError, match="at least 10 characters"):
        configure_dashboard_login("shabarish", "shortpw", secrets_path=sec_path)

    res = configure_dashboard_login(
        "shabarish",
        "ApexIndia!2026Strong",
        secrets_path=sec_path,
        public_url="https://apex.example.com/",
    )
    assert res["ok"] is True
    assert res["public_url"] == "https://apex.example.com"
    stored = json.loads(sec_path.read_text(encoding="utf-8"))
    assert "ApexIndia!2026Strong" not in sec_path.read_text(encoding="utf-8")
    assert stored["DASHBOARD_PASSWORD_HASH"].startswith("pbkdf2_sha256$")
    assert verify_dashboard_password("ApexIndia!2026Strong", stored["DASHBOARD_PASSWORD_HASH"]) is True
    assert verify_dashboard_password("WrongPassword123", stored["DASHBOARD_PASSWORD_HASH"]) is False


def test_27_dashboard_http_login_session_cookie_logout_and_https_secure_flag(tmp_path, monkeypatch):
    """End-to-end live HTTP verification of login gate, HttpOnly+Secure cookie, protected APIs, and logout revocation."""
    import http.client
    import threading
    import src.apex_india_dashboard as dash

    sec_path = tmp_path / ".secrets.json"
    dash.configure_dashboard_login("shabarish", "ApexIndia!2026Strong", secrets_path=sec_path)
    monkeypatch.setattr(dash, "build_api_state", lambda auth_enabled=False: {"mode": dash.MODE, "auth_enabled": auth_enabled, "tracks": {}})

    srv = dash.create_dashboard_server(host="127.0.0.1", port=0, require_auth=True, secrets_path=sec_path)
    port = srv.server_address[1]
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        def req(method: str, path: str, body: dict | None = None, headers: dict[str, str] | None = None):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            hdrs = dict(headers or {})
            payload = None
            if body is not None:
                payload = json.dumps(body).encode("utf-8")
                hdrs["Content-Type"] = "application/json"
            conn.request(method, path, body=payload, headers=hdrs)
            resp = conn.getresponse()
            data = resp.read()
            out_hdrs = dict(resp.getheaders())
            conn.close()
            return resp.status, out_hdrs, data

        # 1. Unauthenticated access blocked cleanly
        st_root, hdr_root, _ = req("GET", "/")
        assert st_root == 302 and hdr_root.get("Location") == "/login"
        st_api, _, _ = req("GET", "/api/state")
        assert st_api == 401
        st_post, _, _ = req("POST", "/api/run_cycle", {"send_telegram": False})
        assert st_post == 401

        # 2. /healthz exposes mode only, zero portfolio data
        st_hz, _, raw_hz = req("GET", "/healthz")
        assert st_hz == 200
        hz = json.loads(raw_hz)
        assert hz["ok"] is True and hz["auth_enabled"] is True and "tracks" not in hz

        # 3. Wrong password rejected
        st_bad, _, _ = req("POST", "/api/login", {"username": "shabarish", "password": "wrong-password"})
        assert st_bad == 401

        # 4. Valid password behind HTTPS proxy sets HttpOnly + SameSite=Lax + Secure cookie
        st_ok, hdr_ok, _ = req(
            "POST",
            "/api/login",
            {"username": "shabarish", "password": "ApexIndia!2026Strong"},
            headers={"X-Forwarded-Proto": "https"},
        )
        assert st_ok == 200
        set_cookie = hdr_ok.get("Set-Cookie", "")
        assert "HttpOnly" in set_cookie and "SameSite=Lax" in set_cookie and "Secure" in set_cookie
        cookie_kv = set_cookie.split(";", 1)[0]

        # 5. Authenticated session accesses / and /api/state
        st_dash, hdr_dash, html_dash = req("GET", "/", headers={"Cookie": cookie_kv})
        assert st_dash == 200 and b"APEX-INDIA VIRTUAL TERMINAL" in html_dash
        assert hdr_dash.get("X-Frame-Options") == "DENY"
        st_state, _, raw_state = req("GET", "/api/state", headers={"Cookie": cookie_kv})
        assert st_state == 200 and json.loads(raw_state)["auth_enabled"] is True

        # 6. Logout revokes session token immediately (replaying old cookie fails with 401)
        st_out, _, _ = req("POST", "/api/logout", headers={"Cookie": cookie_kv})
        assert st_out == 200
        st_replay, _, _ = req("GET", "/api/state", headers={"Cookie": cookie_kv})
        assert st_replay == 401
    finally:
        srv.shutdown()
        srv.server_close()


def test_28_dashboard_login_rate_limiting_blocks_brute_force(tmp_path):
    """5 failed login attempts from one IP must trigger HTTP 429 rate limiting."""
    from src.apex_india_dashboard import DashboardAuthManager, configure_dashboard_login

    sec_path = tmp_path / ".secrets.json"
    configure_dashboard_login("shabarish", "ApexIndia!2026Strong", secrets_path=sec_path)
    mgr = DashboardAuthManager.from_config(host="127.0.0.1", require_auth=True, secrets_path=sec_path)

    for _ in range(5):
        ok, code, _ = mgr.authenticate_credentials("shabarish", "BadGuess1234", client_ip="203.0.113.9")
        assert ok is False and code == 401

    # 6th attempt must be rate-limited even with the correct password
    ok6, code6, msg6 = mgr.authenticate_credentials("shabarish", "ApexIndia!2026Strong", client_ip="203.0.113.9")
    assert ok6 is False and code6 == 429 and "Retry" in msg6

    # Different client IP is unaffected
    ok_other, code_other, _ = mgr.authenticate_credentials("shabarish", "ApexIndia!2026Strong", client_ip="198.51.100.7")
    assert ok_other is True and code_other == 200


def test_29_dashboard_single_use_telegram_magic_link(tmp_path, monkeypatch):
    """Telegram /dashboard magic token logs in cleanly once and is rejected on replay or tampering."""
    import http.client
    import threading
    import urllib.parse
    import src.apex_india_dashboard as dash

    sec_path = tmp_path / ".secrets.json"
    dash.configure_dashboard_login("shabarish", "ApexIndia!2026Strong", secrets_path=sec_path)
    monkeypatch.setattr(dash, "build_api_state", lambda auth_enabled=False: {"mode": dash.MODE, "auth_enabled": auth_enabled})

    tok = dash.create_signed_magic_token(secrets_path=sec_path)
    assert tok is not None

    srv = dash.create_dashboard_server(host="127.0.0.1", port=0, require_auth=True, secrets_path=sec_path)
    port = srv.server_address[1]
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        def get(path: str, headers: dict[str, str] | None = None):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("GET", path, headers=headers or {})
            resp = conn.getresponse()
            data = resp.read()
            out_hdrs = dict(resp.getheaders())
            conn.close()
            return resp.status, out_hdrs, data

        magic_path = "/auth/magic?token=" + urllib.parse.quote(tok, safe="")
        # 1. First tap succeeds -> redirects to / and issues HttpOnly session cookie
        st1, hdr1, _ = get(magic_path)
        assert st1 == 302 and hdr1.get("Location") == "/"
        cookie_kv = hdr1.get("Set-Cookie", "").split(";", 1)[0]
        assert cookie_kv.startswith("apex_dash_session=")

        st_api, _, _ = get("/api/state", headers={"Cookie": cookie_kv})
        assert st_api == 200

        # 2. Replay of the SAME magic link MUST fail (single-use!)
        st2, hdr2, _ = get(magic_path)
        assert st2 == 302 and hdr2.get("Location") == "/login?err=expired"
        assert "Set-Cookie" not in hdr2

        # 3. Tampered token MUST fail
        st3, hdr3, _ = get("/auth/magic?token=" + urllib.parse.quote(tok + "tamper", safe=""))
        assert st3 == 302 and hdr3.get("Location") == "/login?err=expired"
    finally:
        srv.shutdown()
        srv.server_close()


def test_30_cloudflared_tunnel_url_sync(tmp_path):
    """Proves cloudflared runner extracts trycloudflare HTTPS URL and updates external secrets cleanly."""
    from scripts.apex_cloudflared_tunnel import extract_tunnel_url, persist_dashboard_public_url

    log_line = "2026-12-23T10:15:00Z INF |  https://alpha-beta-gamma.trycloudflare.com  |"
    url = extract_tunnel_url(log_line)
    assert url == "https://alpha-beta-gamma.trycloudflare.com"
    assert extract_tunnel_url("INF Registered tunnel connection") is None

    sec_path = tmp_path / ".secrets.json"
    sec_path.write_text(json.dumps({"DASHBOARD_USERNAME": "shabarish"}), encoding="utf-8")
    saved = persist_dashboard_public_url(url, secrets_path=sec_path)
    assert saved == "https://alpha-beta-gamma.trycloudflare.com"
    data = json.loads(sec_path.read_text(encoding="utf-8"))
    assert data["DASHBOARD_PUBLIC_URL"] == "https://alpha-beta-gamma.trycloudflare.com"
    assert data["DASHBOARD_USERNAME"] == "shabarish"


def test_31_nse_holiday_calendar_pod2_sip_window():
    """Proves _is_in_sip_window accounts for NSE holidays (e.g. Mar 31, 2026 Mahavir Jayanti) so T-2 shifts accurately."""
    from src.apex_india_3l_shadow import _is_in_sip_window
    from src.nse_holidays import is_nse_trading_day, next_nse_trading_day

    assert is_nse_trading_day("2026-03-31") is False  # Shri Mahavir Jayanti (NSE holiday)
    assert next_nse_trading_day("2026-03-30") == pd.Timestamp("2026-04-01")

    # March 2026 ends on Tue Mar 31 (NSE Holiday). Last 2 NSE trading days are Fri Mar 27 (T-2) & Mon Mar 30 (T-1)!
    cal = pd.bdate_range("2026-01-01", "2026-03-20")
    assert _is_in_sip_window(pd.Timestamp("2026-03-27"), cal) is True
    assert _is_in_sip_window(pd.Timestamp("2026-03-30"), cal) is True
    assert _is_in_sip_window(pd.Timestamp("2026-03-31"), cal) is False  # NSE holiday itself


def test_32_cycle_modes_eliminate_phantom_1900_after_hours_retrades(tmp_path, monkeypatch):
    """Proves 09:15 morning_open -> 15:20 intraday_close -> 19:00 eod_sync executes ZERO trades at 19:00 IST."""
    import src.apex_india_virtual_broker as vb

    panel_d1, nifty_d1 = _make_synthetic_panel("2026-12-22")
    panel_d2, nifty_d2 = _make_synthetic_panel("2026-12-23")
    active = {"panel": panel_d1, "nifty": nifty_d1}

    monkeypatch.setattr(vb, "update_official_nse_cache", lambda *a, **kw: active.update(panel=panel_d2, nifty=nifty_d2))
    monkeypatch.setattr(vb, "load_complete_bhavcopy_panel", lambda *a, **kw: active["panel"])
    monkeypatch.setattr(vb, "load_nifty50_official", lambda *a, **kw: active["nifty"])
    monkeypatch.setattr(vb, "_latest_bhav_symbol_close", lambda sym: 117.56 if sym == "LIQUIDCASE" else None)
    monkeypatch.setattr(vb, "fetch_kite_ltps", lambda syms, *a, **kw: {"NIFTYBEES": 300.0, "BANKBEES": 650.0, "LIQUIDCASE": 117.56})

    state_path = tmp_path / "state.json"
    nav_path = tmp_path / "nav.jsonl"

    # 1. 09:15 IST morning_open: invests Pod 1 ONLY (no Pod 3, no LIQUIDCASE yet)
    r0915 = vb.run_shadow_cycle(
        state_path=state_path, blotter_dir=tmp_path, nav_path=nav_path, execution_date="2026-12-23", cycle_mode="morning_open"
    )
    assert r0915["fills_count"] > 0
    v4_0915 = vb.load_broker_state(state_path)["tracks"]["V4_4POD"]
    assert "LIQUIDCASE" not in v4_0915["positions"]
    assert v4_0915["pod3_overnight"] is None
    p1_syms_0915 = {s: p["qty"] for s, p in v4_0915["positions"].items() if p["pod"] == "POD1"}
    assert len(p1_syms_0915) == 8

    # 2. 15:20 IST intraday_close: deploys LIQUIDCASE (when explicitly enabled) & enters Pod 3 WITHOUT re-trading Pod 1!
    vb.run_shadow_cycle(
        evaluate_pod3=True,
        override_intraday_rets=(0.009, 0.002),
        state_path=state_path,
        blotter_dir=tmp_path,
        nav_path=nav_path,
        execution_date="2026-12-23",
        cycle_mode="intraday_close",
        enable_unified_liquidcase_sweep=True,
    )
    v4_1520 = vb.load_broker_state(state_path)["tracks"]["V4_4POD"]
    assert "LIQUIDCASE" in v4_1520["positions"]
    assert v4_1520["pod3_overnight"] is not None
    p1_syms_1520 = {s: p["qty"] for s, p in v4_1520["positions"].items() if p["pod"] == "POD1"}
    assert p1_syms_1520 == p1_syms_0915

    # 3. 19:00 IST eod_sync: refreshes Bhavcopy & marks NAV with STRICTLY ZERO TRADES and Pod 3 still open!
    r1900 = vb.run_shadow_cycle(
        refresh_nse=True,
        state_path=state_path,
        blotter_dir=tmp_path,
        nav_path=nav_path,
        execution_date="2026-12-23",
        cycle_mode="eod_sync",
    )
    assert r1900["fills_count"] == 0
    v4_1900 = vb.load_broker_state(state_path)["tracks"]["V4_4POD"]
    assert v4_1900["pod3_overnight"] is not None
    assert v4_1900["blocked_mtf_margin_inr"] == v4_1520["blocked_mtf_margin_inr"]


def test_33_corporate_action_2_for_1_split_preserves_nav_and_fifo_lots(tmp_path):
    """Proves a 2:1 stock split on a held stock adjusts qty, avg_price, and FIFO tax lots without fake -50% NAV loss."""
    from src.apex_india_virtual_broker import (
        _new_track,
        apply_corporate_action_adjustments,
        compute_track_valuation,
    )

    tr = _new_track("V4_4POD", capital_inr=300_000.0)
    tr["cash_inr"] = 242_500.0
    tr["positions"]["HAL"] = {
        "qty": 10,
        "avg_price": 5750.0,
        "last_price": 5750.0,
        "pod": "POD1",
        "entry_date": "2026-12-22",
        "is_equity_stt": True,
        "tax_asset_class": "EQUITY_STT",
    }
    tr["tax_lots"]["HAL"] = [
        {"buy_date": "2026-12-22", "qty": 10.0, "buy_price": 5750.0, "is_equity_stt": True, "tax_asset_class": "EQUITY_STT"}
    ]
    nav_before = compute_track_valuation(tr, {"HAL": 5750.0}, "2026-12-22")["nav_inr"]

    # Ex-date 2:1 split: NSE Bhavcopy prev_close is ₹2875.0
    ev_path = tmp_path / "events.jsonl"
    adjs = apply_corporate_action_adjustments(tr, {"HAL": 2875.0}, "2026-12-23", events_path=ev_path)
    assert len(adjs) == 1
    assert tr["positions"]["HAL"]["qty"] == 20
    assert abs(tr["positions"]["HAL"]["avg_price"] - 2875.0) < 0.01
    assert tr["tax_lots"]["HAL"][0]["qty"] == 20.0
    assert abs(tr["tax_lots"]["HAL"][0]["buy_price"] - 2875.0) < 0.01

    nav_after = compute_track_valuation(tr, {"HAL": 2875.0}, "2026-12-23")["nav_inr"]
    assert abs(nav_after - nav_before) < 0.01
    assert "CORPORATE_ACTION_ADJUSTED" in ev_path.read_text(encoding="utf-8")


def test_34_suspended_symbol_is_frozen_not_liquidated_into_fake_cash(tmp_path):
    """If a held stock has no valid market quote (suspended/delisted), rebalance MUST NOT fabricate sell cash."""
    from src.apex_india_virtual_broker import _execute_virtual_rebalance, _new_track

    tr = _new_track("V4_4POD", capital_inr=300_000.0)
    tr["cash_inr"] = 200_000.0
    tr["positions"]["SUSPSTK"] = {
        "qty": 100,
        "avg_price": 1000.0,
        "last_price": 1000.0,
        "pod": "POD1",
        "entry_date": "2026-12-01",
        "is_equity_stt": True,
        "tax_asset_class": "EQUITY_STT",
    }
    ev_path = tmp_path / "events.jsonl"
    fills = _execute_virtual_rebalance(
        tr,
        targets={},
        trade_date="2026-12-23",
        blotter_path=tmp_path / "b.jsonl",
        market_prices={"NIFTYBEES": 300.0},  # SUSPSTK absent from exchange quotes!
        events_path=ev_path,
    )
    assert fills == []
    assert "SUSPSTK" in tr["positions"]
    assert tr["positions"]["SUSPSTK"]["suspended"] is True
    assert tr["cash_inr"] == 200_000.0
    assert "SUSPENDED_SYMBOL_HELD" in ev_path.read_text(encoding="utf-8")


def test_35_t1_unsettled_sell_proceeds_cannot_fund_same_day_mtf_and_settle_t1(tmp_path):
    """Proves SEBI T+1 settlement: CNC sell proceeds stay unsettled on Day T (unusable by Pod 3 MTF) and settle on T+1."""
    from src.apex_india_virtual_broker import (
        _execute_virtual_rebalance,
        _new_track,
        compute_track_valuation,
        settle_pending_cash,
    )

    tr = _new_track("V4_4POD", capital_inr=300_000.0)
    tr["cash_inr"] = 0.0
    tr["positions"]["JUNIORBEES"] = {
        "qty": 100,
        "avg_price": 720.0,
        "last_price": 720.0,
        "pod": "POD2",
        "entry_date": "2026-12-15",
        "is_equity_stt": True,
        "tax_asset_class": "EQUITY_STT",
    }
    tr["tax_lots"]["JUNIORBEES"] = [
        {"buy_date": "2026-12-15", "qty": 100.0, "buy_price": 720.0, "is_equity_stt": True, "tax_asset_class": "EQUITY_STT"}
    ]

    # Sell JUNIORBEES on Tue 2026-12-22 with enforce_t1_settlement=True
    _execute_virtual_rebalance(
        tr,
        targets={},
        trade_date="2026-12-22",
        blotter_path=tmp_path / "b.jsonl",
        enforce_t1_settlement=True,
        market_prices={"JUNIORBEES": 720.0},
    )
    assert tr["cash_inr"] == 0.0  # ZERO settled cash on Day T!
    assert tr["unsettled_cash_inr"] > 71_900.0
    assert tr["unsettled_settlement_date"] == "2026-12-23"

    # Pod 3 MTF on Day T sees free_cash_inr == 0.0 -> MUST REJECT!
    val_t0 = compute_track_valuation(tr, {}, "2026-12-22")
    assert val_t0["free_cash_inr"] == 0.0
    assert val_t0["nav_inr"] > 71_900.0  # NAV still reflects unsettled receivable accurately!
    p3 = evaluate_pod3_ind_on_rip(0.010, 0.012, free_cash_inr=val_t0["free_cash_inr"], core_invested_inr=0.0)
    assert p3["rejected_reason"] == "INSUFFICIENT_FREE_CASH_FOR_ZERODHA_MTF"

    # Next trading day (2026-12-23): unsettled cash settles into cash_inr automatically
    settled = settle_pending_cash(tr, "2026-12-23")
    assert settled > 71_900.0
    assert tr["cash_inr"] == settled
    assert tr["unsettled_cash_inr"] == 0.0


def test_36_pod3_entry_includes_real_zerodha_pledge_and_stamp_duty(tmp_path):
    """Proves Pod 3 MTF entry deducts ₹17.70 CDSL pledge fee + 0.015% buy stamp duty + ₹20 brokerage + spread."""
    from src.apex_india_virtual_broker import (
        ETF_POD3_HALF_SPREAD,
        MTF_BROK_PER_SIDE_INR,
        MTF_PLEDGE_CHARGE_INR,
        MTF_STAMP_DUTY_RATE,
        _new_track,
        enter_pod3_overnight,
    )

    tr = _new_track("V4_4POD", capital_inr=300_000.0)
    tr["cash_inr"] = 100_000.0
    p3_eval = evaluate_pod3_ind_on_rip(0.009, 0.002, free_cash_inr=100_000.0, core_invested_inr=200_000.0)
    fills = enter_pod3_overnight(tr, p3_eval, prices={"NIFTYBEES": 300.0}, trade_date="2026-12-22", blotter_path=tmp_path / "b.jsonl")
    assert len(fills) == 1
    f = fills[0]
    exp_stamp = round(f["gross_inr"] * MTF_STAMP_DUTY_RATE, 2)
    exp_cost = round(MTF_BROK_PER_SIDE_INR + MTF_PLEDGE_CHARGE_INR + exp_stamp + f["gross_inr"] * ETF_POD3_HALF_SPREAD, 2)
    assert f["mtf_pledge_inr"] == MTF_PLEDGE_CHARGE_INR
    assert f["stamp_duty_inr"] == exp_stamp
    assert abs(f["charges_inr"] - exp_cost) < 0.02


def test_37_daemon_catchup_windows_persistent_fired_and_holiday_skip(tmp_path):
    """Proves daemon catch-up windows fire missed minutes once, skip NSE holidays, and persist across restarts."""
    from src.apex_india_daemon import evaluate_due_slots, load_fired_state, save_fired_state
    from src.apex_india_virtual_broker import IST

    # 09:23 IST (3 min after 09:20 due to poll/restart) -> catches up 09:20!
    t_0923 = dt.datetime(2026, 12, 23, 9, 23, tzinfo=IST)
    due, is_hol = evaluate_due_slots(t_0923, {})
    assert due == ["09:20"] and is_hol is False

    # Persist fired state & reload -> MUST NOT double-fire at 09:24!
    st_path = tmp_path / "daemon_state.json"
    fired = {"2026-12-23": ["09:20"]}
    save_fired_state(fired, st_path)
    reloaded = load_fired_state(st_path)
    due2, _ = evaluate_due_slots(dt.datetime(2026, 12, 23, 9, 24, tzinfo=IST), reloaded)
    assert due2 == []

    # Christmas 2026-12-25 (Friday NSE holiday) -> zero due slots & holiday flagged!
    due_hol, is_hol2 = evaluate_due_slots(dt.datetime(2026, 12, 25, 15, 20, tzinfo=IST), {})
    assert due_hol == [] and is_hol2 is True


def test_38_dashboard_csrf_and_readonly_eod_guard(tmp_path):
    """Proves cross-origin POSTs are rejected with 403 and web terminal forbids mutating cycle_mode='full'."""
    import http.client
    import threading
    import src.apex_india_dashboard as dash

    sec_path = tmp_path / ".secrets.json"
    dash.configure_dashboard_login("shabarish", "ApexIndia!2026Strong", secrets_path=sec_path)
    srv = dash.create_dashboard_server(host="127.0.0.1", port=0, require_auth=True, secrets_path=sec_path)
    port = srv.server_address[1]
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        def post(path: str, body: dict, headers: dict[str, str] | None = None):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            hdrs = {"Content-Type": "application/json", **(headers or {})}
            conn.request("POST", path, body=json.dumps(body).encode("utf-8"), headers=hdrs)
            resp = conn.getresponse()
            data = resp.read()
            out_hdrs = dict(resp.getheaders())
            conn.close()
            return resp.status, out_hdrs, data

        # Cross-origin CSRF attempt rejected with 403
        st_csrf, _, _ = post(
            "/api/login",
            {"username": "shabarish", "password": "ApexIndia!2026Strong"},
            headers={"Origin": "https://evil.example.com"},
        )
        assert st_csrf == 403

        # Legitimate login
        st_ok, hdr_ok, _ = post("/api/login", {"username": "shabarish", "password": "ApexIndia!2026Strong"})
        assert st_ok == 200
        cookie_kv = hdr_ok.get("Set-Cookie", "").split(";", 1)[0]

        # Attempting cycle_mode='full' from web terminal is blocked (403)
        st_mut, _, _ = post("/api/run_cycle", {"cycle_mode": "full"}, headers={"Cookie": cookie_kv})
        assert st_mut == 403
    finally:
        srv.shutdown()
        srv.server_close()


def test_39_morning_open_0915_does_not_prematurely_exit_pod3_before_0920(tmp_path, monkeypatch):
    """Proves 09:15 morning_open on Day T+1 leaves overnight Pod 3 open so dedicated 09:20 exit handles it."""
    import src.apex_india_virtual_broker as vb

    panel_d1, nifty_d1 = _make_synthetic_panel("2026-12-23")
    monkeypatch.setattr(vb, "load_complete_bhavcopy_panel", lambda *a, **kw: panel_d1)
    monkeypatch.setattr(vb, "load_nifty50_official", lambda *a, **kw: nifty_d1)
    monkeypatch.setattr(vb, "_latest_bhav_symbol_close", lambda sym: 117.56 if sym == "LIQUIDCASE" else None)
    monkeypatch.setattr(vb, "fetch_kite_ltps", lambda syms, *a, **kw: {"NIFTYBEES": 300.0, "BANKBEES": 650.0, "LIQUIDCASE": 117.56})

    state_path = tmp_path / "state.json"
    nav_path = tmp_path / "nav.jsonl"

    # Day 1 15:20: open Pod 3
    vb.run_shadow_cycle(
        evaluate_pod3=True,
        override_intraday_rets=(0.009, 0.002),
        state_path=state_path,
        blotter_dir=tmp_path,
        nav_path=nav_path,
        execution_date="2026-12-23",
        cycle_mode="intraday_close",
    )
    v4_d1 = vb.load_broker_state(state_path)["tracks"]["V4_4POD"]
    assert v4_d1["pod3_overnight"] is not None
    blocked = v4_d1["blocked_mtf_margin_inr"]
    assert blocked > 0.0

    # Day 2 09:15 morning_open: MUST NOT exit Pod 3 or release blocked margin!
    vb.run_shadow_cycle(
        state_path=state_path,
        blotter_dir=tmp_path,
        nav_path=nav_path,
        execution_date="2026-12-24",
        cycle_mode="morning_open",
    )
    v4_0915 = vb.load_broker_state(state_path)["tracks"]["V4_4POD"]
    assert v4_0915["pod3_overnight"] is not None
    assert v4_0915["blocked_mtf_margin_inr"] == blocked

    # Day 2 09:20 pod3_exit: closes Pod 3 cleanly
    ex = vb.run_pod3_morning_exit_all(
        state_path=state_path,
        blotter_dir=tmp_path,
        override_prices={"NIFTYBEES": 302.0, "BANKBEES": 655.0},
        exit_date="2026-12-24",
    )
    assert ex["fills_count"] >= 2
    assert vb.load_broker_state(state_path)["tracks"]["V4_4POD"]["pod3_overnight"] is None
    assert vb.load_broker_state(state_path)["tracks"]["V4_4POD"]["blocked_mtf_margin_inr"] == 0.0







def test_40_windows_cross_platform_lock_and_blotter_tamper_detection(tmp_path):
    """Proves broker_state_lock works cross-platform (Windows/POSIX) and verify_blotter detects tampering."""
    from src.apex_india_virtual_broker import append_blotter, broker_state_lock, verify_blotter

    blotter = tmp_path / "test_blotter.jsonl"
    with broker_state_lock(tmp_path):
        append_blotter({"trade_date": "2026-12-22", "side": "BUY", "symbol": "GOLDBEES", "qty": 10}, blotter)
        append_blotter({"trade_date": "2026-12-22", "side": "SELL", "symbol": "GOLDBEES", "qty": 5}, blotter)

    res = verify_blotter(blotter)
    assert res["valid"] is True and res["record_count"] == 2

    # Tamper with qty on line 1
    lines = blotter.read_text(encoding="utf-8").splitlines()
    lines[0] = lines[0].replace('"qty":10', '"qty":99')
    blotter.write_text("\n".join(lines) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        verify_blotter(blotter)


def test_41_shadow_same_day_rerun_monthly_boundary_idempotent(tmp_path):
    """Proves a second same-day invocation on a monthly boundary does not append a duplicate ledger record."""
    from src.apex_india_3l_shadow import append_ledger, compute_stateful_shadow_signal, verify_ledger
    from src.nse_bhavcopy_loader import load_complete_bhavcopy_panel, load_nifty50_official

    panel = load_complete_bhavcopy_panel()
    nifty = load_nifty50_official(panel["cal"])
    cutoff = pd.Timestamp(panel["cal"][-1]).normalize()
    as_of = dt.datetime(cutoff.year, cutoff.month, cutoff.day, 18, 0, tzinfo=dt.timezone.utc)
    ledger_p = tmp_path / "shadow_ledger.jsonl"

    rec1, st1 = compute_stateful_shadow_signal(panel=panel, nifty=nifty, state=None, as_of_utc=as_of)
    append_ledger(rec1, ledger_p)
    rec2, _ = compute_stateful_shadow_signal(panel=panel, nifty=nifty, state=st1, as_of_utc=as_of)
    append_ledger(rec2, ledger_p)

    v = verify_ledger(ledger_p)
    assert v["valid"] is True
    assert v["record_count"] == 1, f"Expected 1 idempotent record, got {v['record_count']}"


def test_42_nifty50_official_fails_closed_without_yahoo_fallback(tmp_path):
    """Proves load_nifty50_official fails closed instead of silently falling back to legacy Yahoo cache."""
    from src.nse_bhavcopy_loader import load_nifty50_official

    cal = pd.bdate_range("2026-01-01", "2026-01-10")
    missing_path = tmp_path / "nonexistent_nifty.parquet"
    with pytest.raises(FileNotFoundError):
        load_nifty50_official(cal, nifty_path=missing_path)


def test_43_tax_ledger_8yr_carry_forward_uses_calendar_fy_not_event_index():
    """Proves 8-year STCL carry-forward expires by calendar FY even across silent intervening FYs."""
    from src.india_tax_ledger import IndiaFIFOTaxLedger

    ledger = IndiaFIFOTaxLedger(use_historical_rates=True)
    # Realise ₹10,000 STCL in FY2016-17
    ledger.record_buy("INFY", pd.Timestamp("2016-05-01"), 100, 1000.0, is_equity_stt=True)
    ledger.record_sell("INFY", pd.Timestamp("2016-08-01"), 100, 900.0)
    # Zero sales for 8 intervening FYs; realise ₹10,000 STCG in FY2025-26 (9 calendar FYs later -> expired!)
    ledger.record_buy("TCS", pd.Timestamp("2025-05-01"), 100, 1000.0, is_equity_stt=True)
    ledger.record_sell("TCS", pd.Timestamp("2025-08-01"), 100, 1100.0)

    sched = ledger.compute_fy_tax_schedule()
    fy25 = [r for r in sched if r["fy"] == "FY2025-26"][0]
    assert fy25["taxable_stcg_inr"] == 10000.0, f"Expired FY2016-17 STCL should not offset FY2025-26 gain: {fy25}"


def test_44_pod3_intraday_returns_rejects_partial_morning_candles(tmp_path, monkeypatch):
    """Proves fetch_live_intraday_0920_1520_returns fails closed if candles stop at 10:00 instead of 15:15-15:20."""
    import src.apex_india_virtual_broker as vb

    sec_p = tmp_path / "sec.json"
    sec_p.write_text(json.dumps({"ZERODHA_API_KEY": "k", "ZERODHA_ACCESS_TOKEN": "t"}), encoding="utf-8")

    class _FakeResp:
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def read(self):
            return json.dumps({
                "data": {
                    "candles": [
                        ["2026-12-22T09:20:00+0530", 25000.0, 25050.0, 24990.0, 25020.0, 0],
                        ["2026-12-22T10:00:00+0530", 25020.0, 25300.0, 25010.0, 25250.0, 0],
                    ]
                }
            }).encode("utf-8")

    monkeypatch.setattr(vb.urllib.request, "urlopen", lambda req, timeout=10: _FakeResp())
    assert vb.fetch_live_intraday_0920_1520_returns(secrets_path=sec_p) is None


def test_45_pod3_exit_includes_statutory_stt_exchange_gst_and_unpledge_dp(tmp_path):
    """Proves exit_pod3_overnight deducts statutory ETF sell STT, exchange/SEBI/GST, and CDSL unpledge/DP."""
    import src.apex_india_virtual_broker as vb

    blotter = tmp_path / "b_p3.jsonl"
    tr = vb._new_track("V4_4POD", 300_000.0)
    p3_eval = {
        "niftybees_notional_inr": 100_000.0,
        "bankbees_notional_inr": 0.0,
        "total_overlay_notional_inr": 100_000.0,
        "broker_mtf_snapshot": vb.default_zerodha_mtf_snapshot(),
    }
    vb.enter_pod3_overnight(tr, p3_eval, {"NIFTYBEES": 250.0}, "2026-12-21", blotter)
    ex_fills = vb.exit_pod3_overnight(tr, {"NIFTYBEES": 252.0}, "2026-12-22", blotter)
    assert len(ex_fills) == 1
    f = ex_fills[0]
    exp_stt = round(f["gross_inr"] * (vb.MTF_ETF_SELL_STT_RATE + vb.MTF_EXCHANGE_SEBI_GST_RATE), 2)
    assert f["stt_txn_gst_inr"] == exp_stt
    assert f["dp_inr"] == vb.MTF_UNPLEDGE_DP_INR
    assert "git_commit_sha" in f and len(f["git_commit_sha"]) >= 7
    assert vb.verify_blotter(blotter)["valid"] is True


def test_46_strict_live_quotes_fails_closed_when_kite_expired(tmp_path, monkeypatch):
    """Proves allow_stale_bhavcopy_fallback=False raises IndiaShadowDataError when Kite LTPs are unavailable."""
    import src.apex_india_virtual_broker as vb
    from src.apex_india_3l_shadow import IndiaShadowDataError

    monkeypatch.setattr(vb, "fetch_kite_ltps", lambda syms, sp=None: {})
    with pytest.raises(IndiaShadowDataError, match="stale Bhavcopy fallback disabled"):
        vb.run_shadow_cycle(
            refresh_nse=False,
            evaluate_pod3=False,
            state_path=tmp_path / "st.json",
            blotter_dir=tmp_path,
            nav_path=tmp_path / "nav.jsonl",
            cycle_mode="morning_open",
            execution_date="2026-12-22",
            allow_stale_bhavcopy_fallback=False,
        )


def test_47_tax_ledger_strict_lots_raises_on_unmatched_sell_and_50aa_loss_sets_off():
    """Proves strict_lots=True raises on unmatched sell qty, and Sec 50AA loss offsets STCG."""
    from src.india_tax_ledger import IndiaFIFOTaxLedger

    ledger = IndiaFIFOTaxLedger(use_historical_rates=True)
    with pytest.raises(ValueError, match="Unmatched FIFO sell quantity"):
        ledger.record_sell("INFY", pd.Timestamp("2026-05-01"), 10, 1500.0, strict_lots=True)

    # Sec 50AA loss of -1000 offsets STCG of +5000 -> taxable STCG = 4000
    ledger.record_buy("INFY", pd.Timestamp("2026-04-02"), 10, 1000.0, is_equity_stt=True)
    ledger.record_sell("INFY", pd.Timestamp("2026-05-02"), 10, 1500.0)
    ledger.record_buy("LIQUIDCASE", pd.Timestamp("2026-04-02"), 100, 100.0, is_equity_stt=False, tax_asset_class="SPECIFIED_DEBT_MF_50AA")
    ledger.record_sell("LIQUIDCASE", pd.Timestamp("2026-05-02"), 100, 90.0)
    sched = ledger.compute_fy_tax_schedule()
    assert sched[0]["taxable_stcg_inr"] == 4000.0


def test_48_bhavcopy_fetcher_warns_on_http_403_not_404(monkeypatch):
    """Proves fetch_one_eq_bhav warns on HTTP 403 rate-limit while remaining silent on 404 holidays."""
    import urllib.error
    import src.nse_bhavcopy_loader as nbl

    def _raise_403(*a, **k):
        raise urllib.error.HTTPError("https://example.com", 403, "Forbidden", {}, None)

    monkeypatch.setattr(nbl.urllib.request, "urlopen", _raise_403)
    with pytest.warns(RuntimeWarning, match="HTTP 403"):
        assert nbl.fetch_one_eq_bhav(pd.Timestamp("2026-12-22")) is None


def test_49_daemon_0605_reset_and_0845_conditional_auth(tmp_path, monkeypatch):
    """Proves 06:05 IST Zerodha reset alert fires in window, skips holidays, and 08:45 only alerts if disconnected."""
    import src.apex_india_daemon as daemon
    from src.apex_india_virtual_broker import IST

    # 1. 06:05 IST & 06:18 IST catch-up window on trading day -> fires once; holiday skipped
    due_0605, is_hol = daemon.evaluate_due_slots(dt.datetime(2026, 12, 24, 6, 5, tzinfo=IST), {})
    assert due_0605 == ["06:05"] and is_hol is False
    due_0618, _ = daemon.evaluate_due_slots(dt.datetime(2026, 12, 24, 6, 18, tzinfo=IST), {})
    assert due_0618 == ["06:05"]
    due_already, _ = daemon.evaluate_due_slots(
        dt.datetime(2026, 12, 24, 6, 18, tzinfo=IST), {"2026-12-24": ["06:05"]}
    )
    assert due_already == []
    due_hol, is_hol2 = daemon.evaluate_due_slots(dt.datetime(2026, 12, 25, 6, 5, tzinfo=IST), {})
    assert due_hol == [] and is_hol2 is True

    # 2. _execute_slot("06:05") sends Telegram with Kite URL and logs DAEMON_TOKEN_RESET_AUTH_REMINDER
    sent: list[str] = []
    events: list[tuple[str, dict]] = []
    monkeypatch.setattr(daemon, "get_kite_login_url", lambda: "https://kite.zerodha.com/connect/login?api_key=TEST")
    monkeypatch.setattr(daemon, "send_telegram_alert", lambda msg: sent.append(msg))
    monkeypatch.setattr(
        daemon,
        "log_operational_event",
        lambda event_type, details, **kw: events.append((event_type, details)),
    )

    daemon._execute_slot("06:05", "2026-12-24")
    assert len(sent) == 1
    assert "Zerodha API Reset" in sent[0]
    assert "https://kite.zerodha.com/connect/login?api_key=TEST" in sent[0]
    assert events[-1] == ("DAEMON_TOKEN_RESET_AUTH_REMINDER", {"date": "2026-12-24"})

    # 3. _execute_slot("08:45") when already connected -> zero Telegram alert, logs DAEMON_0845_AUTH_OK
    sent.clear()
    events.clear()
    monkeypatch.setattr(daemon, "check_kite_status", lambda: {"connected": True})
    daemon._execute_slot("08:45", "2026-12-24")
    assert sent == []
    assert events == [("DAEMON_0845_AUTH_OK", {"date": "2026-12-24"})]

    # 4. _execute_slot("08:45") when disconnected -> sends Pre-Open backup reminder & logs event
    sent.clear()
    events.clear()
    monkeypatch.setattr(daemon, "check_kite_status", lambda: {"connected": False})
    daemon._execute_slot("08:45", "2026-12-24")
    assert len(sent) == 1
    assert "Pre-Open Auth Reminder" in sent[0]
    assert "https://kite.zerodha.com/connect/login?api_key=TEST" in sent[0]
    assert events == [("DAEMON_MORNING_AUTH_REMINDER", {"date": "2026-12-24"})]


def test_50_webauthn_passkey_registration_and_faceid_login(tmp_path):
    """Proves native WebAuthn Passkey (Face ID) registration, ECDSA P-256 assertion login, and replay rejection."""
    import hashlib
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    import src.apex_india_dashboard as dash

    sec_path = tmp_path / ".secrets.json"
    dash.configure_dashboard_login("shabarish", "ApexIndia!2026Strong", secrets_path=sec_path)
    auth = dash.DashboardAuthManager.from_config(require_auth=True, secrets_path=sec_path)
    rp_id = "apex-india-vps.tail4fc0e6.ts.net"

    # Generate real P-256 keypair (simulating iPhone Secure Enclave)
    priv = ec.generate_private_key(ec.SECP256R1())
    spki = priv.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    cred_id = dash._b64u_encode(b"iphone-faceid-cred-1")

    # 1. Register Passkey
    reg_opts = auth.create_passkey_register_options(rp_id)
    cd_reg = json.dumps({
        "type": "webauthn.create",
        "challenge": reg_opts["challenge"],
        "origin": f"https://{rp_id}",
    }).encode("utf-8")
    auth_data_reg = hashlib.sha256(rp_id.encode("utf-8")).digest() + bytes([0x05]) + (1).to_bytes(4, "big")
    ok_reg, st_reg, cnt = auth.verify_passkey_registration({
        "id": cred_id,
        "clientDataJSON": dash._b64u_encode(cd_reg),
        "authenticatorData": dash._b64u_encode(auth_data_reg),
        "publicKeySpki": dash._b64u_encode(spki),
        "alg": -7,
        "label": "iPhone Face ID",
    })
    assert ok_reg is True and st_reg == 200 and cnt == "1"

    # 2. Authenticate with Face ID (valid ECDSA signature)
    login_res = auth.create_passkey_login_options(rp_id)
    assert login_res["has_passkeys"] is True
    cd_get = json.dumps({
        "type": "webauthn.get",
        "challenge": login_res["options"]["challenge"],
        "origin": f"https://{rp_id}",
    }).encode("utf-8")
    auth_data_get = hashlib.sha256(rp_id.encode("utf-8")).digest() + bytes([0x05]) + (2).to_bytes(4, "big")
    sig = priv.sign(auth_data_get + hashlib.sha256(cd_get).digest(), ec.ECDSA(hashes.SHA256()))
    payload = {
        "id": cred_id,
        "clientDataJSON": dash._b64u_encode(cd_get),
        "authenticatorData": dash._b64u_encode(auth_data_get),
        "signature": dash._b64u_encode(sig),
    }
    ok_log, st_log, tok = auth.verify_passkey_login(payload, client_ip="127.0.0.1")
    assert ok_log is True and st_log == 200 and auth.verify_session_token(tok) is not None

    # 3. Replay of same challenge MUST be rejected with 401
    ok_rep, st_rep, _ = auth.verify_passkey_login(payload, client_ip="127.0.0.1")
    assert ok_rep is False and st_rep == 401

    # 4. Non-HTTPS origin for non-loopback RP ID MUST be rejected
    bad_opts = auth.create_passkey_login_options(rp_id)
    cd_http = json.dumps({
        "type": "webauthn.get",
        "challenge": bad_opts["options"]["challenge"],
        "origin": f"http://{rp_id}",
    }).encode("utf-8")
    sig_http = priv.sign(auth_data_get + hashlib.sha256(cd_http).digest(), ec.ECDSA(hashes.SHA256()))
    ok_http, st_http, _ = auth.verify_passkey_login({
        "id": cred_id,
        "clientDataJSON": dash._b64u_encode(cd_http),
        "authenticatorData": dash._b64u_encode(auth_data_get),
        "signature": dash._b64u_encode(sig_http),
    }, client_ip="127.0.0.1")
    assert ok_http is False and st_http == 401

    # 5. list_passkeys returns safe metadata only, and revoke_passkey removes it cleanly
    listed = auth.list_passkeys()
    assert len(listed) == 1 and listed[0]["id"] == cred_id and "public_key_spki_b64" not in listed[0]
    removed, rem_cnt = auth.revoke_passkey(cred_id)
    assert removed is True and rem_cnt == 0
    assert auth.create_passkey_login_options(rp_id)["has_passkeys"] is False


def test_51_tax_ledger_stcl_offsets_slab_and_gold_ltcl_carryforward():
    """Proves Sec 70-74 compliance: equity STCL offsets positive SLAB_NON_EQUITY & GOLD_LTCG, and Gold LTCL carries forward."""
    tl = IndiaFIFOTaxLedger(use_historical_rates=True)
    # FY2025-26: Equity STCL (-₹10,000) + LIQUIDCASE Sec 50AA gain (+₹6,000) + Gold LTCG loss (-₹8,000)
    tl.record_buy("RELIANCE", pd.Timestamp("2025-04-10"), 100, 1000.0, is_equity_stt=True)
    tl.record_sell("RELIANCE", pd.Timestamp("2025-06-10"), 100, 900.0)  # -₹10,000 STCL
    tl.record_buy("LIQUIDCASE", pd.Timestamp("2025-04-10"), 1000, 100.0, is_equity_stt=False, tax_asset_class="SPECIFIED_DEBT_MF_50AA")
    tl.record_sell("LIQUIDCASE", pd.Timestamp("2025-08-10"), 1000, 106.0)  # +₹6,000 SLAB_NON_EQUITY
    tl.record_buy("GOLDBEES", pd.Timestamp("2024-04-01"), 100, 100.0, is_equity_stt=False, tax_asset_class="GOLD_ETF")
    tl.record_sell("GOLDBEES", pd.Timestamp("2025-09-01"), 100, 20.0)  # -₹8,000 GOLD_LTCG_125 loss

    # FY2026-27: Gold LTCG gain (+₹12,000) -> must be offset by ₹8,000 cf_ltcl AND ₹4,000 cf_stcl -> ₹0 tax!
    tl.record_buy("GOLDBEES", pd.Timestamp("2025-04-01"), 100, 100.0, is_equity_stt=False, tax_asset_class="GOLD_ETF")
    tl.record_sell("GOLDBEES", pd.Timestamp("2026-06-01"), 100, 220.0)  # +₹12,000 GOLD_LTCG_125 gain

    sched = {r["fy"]: r for r in tl.compute_fy_tax_schedule()}
    assert sched["FY2025-26"]["total_tax_inr"] == 0.0
    assert abs(sched["FY2025-26"]["cf_stcl_eoy_inr"] - 4_000.0) < 0.01
    assert abs(sched["FY2025-26"]["cf_ltcl_eoy_inr"] - 8_000.0) < 0.01
    assert sched["FY2026-27"]["total_tax_inr"] == 0.0
    assert sched["FY2026-27"]["cf_stcl_eoy_inr"] == 0.0
    assert sched["FY2026-27"]["cf_ltcl_eoy_inr"] == 0.0


def test_52_p3_exit_loss_deducts_immediately_while_profit_settles_t1(tmp_path):
    """Proves Pod 3 exit debits realised losses immediately from cash_inr while routing profits to T+1 unsettled_cash_inr."""
    import src.apex_india_virtual_broker as vb

    blotter = tmp_path / "b_p3_t1.jsonl"
    tr = vb._new_track("V4_4POD", 300_000.0)
    p3_eval = {
        "niftybees_notional_inr": 100_000.0,
        "bankbees_notional_inr": 0.0,
        "total_overlay_notional_inr": 100_000.0,
        "broker_mtf_snapshot": vb.default_zerodha_mtf_snapshot(),
    }
    vb.enter_pod3_overnight(tr, p3_eval, {"NIFTYBEES": 250.0}, "2026-12-21", blotter)
    blocked = tr["blocked_mtf_margin_inr"]
    cash_mid = tr["cash_inr"]
    # Losing exit (-2% overnight gap down) -> loss debited immediately, unsettled_cash stays 0.0
    vb.exit_pod3_overnight(tr, {"NIFTYBEES": 245.0}, "2026-12-22", blotter)
    assert tr["blocked_mtf_margin_inr"] == 0.0
    assert tr["unsettled_cash_inr"] == 0.0
    assert tr["cash_inr"] < cash_mid + blocked


def test_53_zerodha_mtf_same_day_sell_buy_restriction(tmp_path):
    """Proves Zerodha MTF same-day sell/buy restriction blocks re-entering a symbol sold from MTF that morning."""
    import src.apex_india_virtual_broker as vb

    blotter = tmp_path / "b_p3_same_day.jsonl"
    tr = vb._new_track("V4_4POD", 300_000.0)
    p3_eval_n = {
        "niftybees_notional_inr": 100_000.0,
        "bankbees_notional_inr": 0.0,
        "total_overlay_notional_inr": 100_000.0,
        "broker_mtf_snapshot": vb.default_zerodha_mtf_snapshot(),
    }
    vb.enter_pod3_overnight(tr, p3_eval_n, {"NIFTYBEES": 250.0}, "2026-12-21", blotter)
    vb.exit_pod3_overnight(tr, {"NIFTYBEES": 252.0}, "2026-12-22", blotter)

    # Same-day 15:20 dual trigger on 2026-12-22: NIFTYBEES MUST be blocked, BANKBEES allowed!
    p3_eval_both = {
        "niftybees_notional_inr": 100_000.0,
        "bankbees_notional_inr": 100_000.0,
        "total_overlay_notional_inr": 200_000.0,
        "broker_mtf_snapshot": vb.default_zerodha_mtf_snapshot(),
    }
    re_fills = vb.enter_pod3_overnight(tr, p3_eval_both, {"NIFTYBEES": 255.0, "BANKBEES": 600.0}, "2026-12-22", blotter)
    assert len(re_fills) == 1
    assert re_fills[0]["symbol"] == "BANKBEES"
    assert "NIFTYBEES" not in tr["pod3_overnight"]["legs"]
    assert "BANKBEES" in tr["pod3_overnight"]["legs"]


def test_54_v4_unified_default_zero_sweep_preserves_mtf_free_cash(tmp_path, monkeypatch):
    """Proves V4_4POD defaults to 0% LIQUIDCASE sweep (preserving 100% idle cash as settled MTF free cash)."""
    import src.apex_india_virtual_broker as vb

    panel, nifty = _make_synthetic_panel("2026-12-22")
    monkeypatch.setattr(vb, "load_complete_bhavcopy_panel", lambda *a, **kw: panel)
    monkeypatch.setattr(vb, "load_nifty50_official", lambda *a, **kw: nifty)
    monkeypatch.setattr(vb, "_latest_bhav_symbol_close", lambda sym: 117.56 if sym == "LIQUIDCASE" else None)
    monkeypatch.setattr(vb, "fetch_kite_ltps", lambda syms, *a, **kw: {"NIFTYBEES": 300.0, "BANKBEES": 650.0, "LIQUIDCASE": 117.56})

    state_path = tmp_path / "st_0sw.json"
    vb.run_shadow_cycle(
        refresh_nse=False,
        evaluate_pod3=False,
        state_path=state_path,
        blotter_dir=tmp_path,
        nav_path=tmp_path / "nav.jsonl",
        execution_date="2026-12-23",
        cycle_mode="full",
    )
    v4 = vb.load_broker_state(state_path)["tracks"]["V4_4POD"]
    assert "LIQUIDCASE" not in v4["positions"]
    assert v4["cash_inr"] > 100_000.0


def test_55_pod3_positive_profit_settles_on_next_trading_day(tmp_path):
    """Proves exit_pod3_overnight sets unsettled_settlement_date so positive profit settles cleanly on T+1."""
    import src.apex_india_virtual_broker as vb

    blotter = tmp_path / "b_p3_settle.jsonl"
    tr = vb._new_track("V4_4POD", 300_000.0)
    p3_eval = {
        "niftybees_notional_inr": 100_000.0,
        "bankbees_notional_inr": 0.0,
        "total_overlay_notional_inr": 100_000.0,
        "broker_mtf_snapshot": vb.default_zerodha_mtf_snapshot(),
    }
    vb.enter_pod3_overnight(tr, p3_eval, {"NIFTYBEES": 250.0}, "2026-12-21", blotter)
    vb.exit_pod3_overnight(tr, {"NIFTYBEES": 255.0}, "2026-12-22", blotter)
    assert tr["unsettled_cash_inr"] > 0.0
    assert tr["unsettled_settlement_date"] == "2026-12-23"

    # Same-day settle_pending_cash MUST NOT settle early
    assert vb.settle_pending_cash(tr, "2026-12-22") == 0.0
    assert tr["unsettled_cash_inr"] > 0.0

    # Next NSE trading day (2026-12-23) MUST settle 100% into cash_inr
    cash_before = tr["cash_inr"]
    unsettled_before = tr["unsettled_cash_inr"]
    settled = vb.settle_pending_cash(tr, "2026-12-23")
    assert abs(settled - unsettled_before) < 0.01
    assert tr["unsettled_cash_inr"] == 0.0
    assert tr["unsettled_settlement_date"] is None
    assert abs(tr["cash_inr"] - (cash_before + unsettled_before)) < 0.01


def test_56_v4_no_daily_micro_rebalancing_on_non_rebalance_days(tmp_path, monkeypatch):
    """Proves V4_4POD executes ZERO micro-rebalance trades on mid-week non-rebalance days despite price drift."""
    import src.apex_india_virtual_broker as vb

    panel_d1, nifty_d1 = _make_synthetic_panel("2026-12-21")  # Monday (bootstrap)
    panel_d2, nifty_d2 = _make_synthetic_panel("2026-12-22")  # Tuesday (same week, same month)
    # Perturb Tuesday prices by +1.5% so naive daily sizing would have triggered +-1 share churn
    panel_d2["raw_c"] = panel_d2["raw_c"] * 1.015
    panel_d2["raw_o"] = panel_d2["raw_o"] * 1.015
    active = {"panel": panel_d1, "nifty": nifty_d1}

    monkeypatch.setattr(vb, "load_complete_bhavcopy_panel", lambda *a, **kw: active["panel"])
    monkeypatch.setattr(vb, "load_nifty50_official", lambda *a, **kw: active["nifty"])
    monkeypatch.setattr(vb, "fetch_kite_ltps", lambda syms, *a, **kw: {"NIFTYBEES": 300.0, "BANKBEES": 650.0})

    state_path = tmp_path / "st_nochurn.json"
    nav_path = tmp_path / "nav.jsonl"

    # Day 1 (Monday): initial bootstrap fills
    r1 = vb.run_shadow_cycle(
        state_path=state_path, blotter_dir=tmp_path, nav_path=nav_path, execution_date="2026-12-22", cycle_mode="full"
    )
    assert r1["fills_count"] > 0
    v4_d1_pos = {s: p["qty"] for s, p in vb.load_broker_state(state_path)["tracks"]["V4_4POD"]["positions"].items()}

    # Day 2 (Wednesday, same ISO week & month): MUST produce ZERO V4_4POD trades!
    active.update(panel=panel_d2, nifty=nifty_d2)
    r2_m = vb.run_shadow_cycle(
        state_path=state_path, blotter_dir=tmp_path, nav_path=nav_path, execution_date="2026-12-23", cycle_mode="morning_open"
    )
    r2_c = vb.run_shadow_cycle(
        state_path=state_path, blotter_dir=tmp_path, nav_path=nav_path, execution_date="2026-12-23", cycle_mode="intraday_close"
    )
    v4_d2_pos = {s: p["qty"] for s, p in vb.load_broker_state(state_path)["tracks"]["V4_4POD"]["positions"].items()}
    assert v4_d2_pos == v4_d1_pos
    assert r2_m["summaries"]["V4_4POD"]["total_dp_inr"] == r1["summaries"]["V4_4POD"]["total_dp_inr"]
    assert r2_c["summaries"]["V4_4POD"]["total_dp_inr"] == r1["summaries"]["V4_4POD"]["total_dp_inr"]


def test_57_daemon_defers_0915_morning_open_until_after_0920_pod3_exit(tmp_path, monkeypatch):
    """Proves daemon defers 09:15 morning_open when pod3_overnight is active, then runs pod3_exit BEFORE morning_open at 09:20."""
    import src.apex_india_daemon as dm

    calls: list[list[str]] = []
    fake_state = {"tracks": {"V4_4POD": {"pod3_overnight": {"entry_date": "2026-12-22", "legs": {"NIFTYBEES": {"qty": 10}}}}}}

    monkeypatch.setattr(dm, "load_broker_state", lambda *a, **kw: fake_state)
    monkeypatch.setattr(dm, "log_operational_event", lambda *a, **kw: None)
    monkeypatch.setattr(dm, "send_telegram_alert", lambda *a, **kw: None)
    monkeypatch.setattr(dm, "run_broker_subprocess", lambda args, **kw: (calls.append(list(args)) or True, '{"fills_count": 1}'))

    dm._execute_slot("09:15", "2026-12-23")
    assert calls == []  # 09:15 deferred cleanly while Pod 3 is open!

    dm._execute_slot("09:20", "2026-12-23")
    assert len(calls) == 2
    assert "--cycle-mode" in calls[0] and "pod3_exit" in calls[0]
    assert "--cycle-mode" in calls[1] and "morning_open" in calls[1]


def test_58_fy_tax_cash_debit_on_april_rollover(tmp_path):
    """Proves settle_fy_tax_if_due debits prior-FY realized tax from cash_inr exactly once on April 1 rollover."""
    import src.apex_india_virtual_broker as vb

    tr = vb._new_track("V4_4POD", 300_000.0)
    ledger = IndiaFIFOTaxLedger(use_historical_rates=True)
    # Realize +₹50,000 equity STCG in FY2025-26 -> 20% + 4% cess = ₹10,400 tax
    ledger.record_buy("RELIANCE", pd.Timestamp("2025-05-01"), 100, 1000.0, is_equity_stt=True)
    ledger.record_sell("RELIANCE", pd.Timestamp("2025-09-01"), 100, 1500.0)
    vb._save_tax_ledger_to_track(tr, ledger)

    events_path = tmp_path / "events.jsonl"
    # Same FY (2026-03-31): MUST NOT debit yet
    assert vb.settle_fy_tax_if_due(tr, "2026-03-31", events_path=events_path) == 0.0
    assert tr["cash_inr"] == 300_000.0
    assert tr["paid_tax_fys"] == []

    # FY rollover (2026-04-01): MUST debit ₹10,400 from cash_inr and mark FY2025-26 paid
    paid = vb.settle_fy_tax_if_due(tr, "2026-04-01", events_path=events_path)
    assert abs(paid - 10_400.0) < 0.01
    assert abs(tr["cash_inr"] - (300_000.0 - 10_400.0)) < 0.01
    assert "FY2025-26" in tr["paid_tax_fys"]
    assert abs(tr["total_tax_paid_inr"] - 10_400.0) < 0.01

    # Idempotent on re-run (same day or next day): MUST NOT double-debit
    assert vb.settle_fy_tax_if_due(tr, "2026-04-02", events_path=events_path) == 0.0
    assert abs(tr["cash_inr"] - (300_000.0 - 10_400.0)) < 0.01


def test_59_apex_ltcg_15_quarterly_ltcg_lock_and_zero_stcg_sells(tmp_path):
    """Proves APEX_LTCG_15 buys 20% GOLDBEES + Top-15 equities, holds mid-quarter, locks winners <366d, and harvests losers."""
    import src.apex_india_virtual_broker as vb

    panel, _ = _make_synthetic_panel("2026-12-22")
    raw_c = panel["raw_c"]
    prices = {str(s): float(raw_c[s].iloc[-1]) for s in raw_c.columns if pd.notna(raw_c[s].iloc[-1])}
    prices["GOLDBEES"] = 100.0

    tr = vb._new_track("APEX_LTCG_15", 300_000.0)
    t0 = vb.compute_apex_ltcg_15_targets(panel, tr, 300_000.0, prices, pd.Timestamp("2026-12-23"))
    assert "GOLDBEES" in t0 and t0["GOLDBEES"]["qty"] > 0
    eq_syms = [s for s, info in t0.items() if info["pod"] == "POD1_LTCG"]
    assert 1 <= len(eq_syms) <= 15

    # Populate track positions as if filled on 2026-12-23
    for sym, info in t0.items():
        tr["positions"][sym] = {
            "qty": info["qty"],
            "avg_price": info["price"],
            "last_price": info["price"],
            "pod": info["pod"],
            "entry_date": "2026-12-23",
            "is_equity_stt": info["is_equity_stt"],
            "tax_asset_class": info["tax_asset_class"],
        }
    tr["cash_inr"] = 2_000.0

    # Same quarter (2026-12-24): MUST preserve positions untouched
    t_mid = vb.compute_apex_ltcg_15_targets(panel, tr, 300_000.0, prices, pd.Timestamp("2026-12-24"))
    assert set(t_mid.keys()) == set(t0.keys())

    # Next quarter (2027-01-04, only 12 days held < 366d):
    # Force sym_win to be a WINNER (+20%) and sym_lose to be a LOSER (-20%), and drop both from momentum
    sym_win, sym_lose = eq_syms[0], eq_syms[1]
    prices_q1 = dict(prices)
    prices_q1[sym_win] = tr["positions"][sym_win]["avg_price"] * 1.20
    prices_q1[sym_lose] = tr["positions"][sym_lose]["avg_price"] * 0.80
    panel_q1 = dict(panel)
    tr_px_q1 = panel["tr_px"].copy()
    tr_px_q1.loc[tr_px_q1.index[-30:], sym_win] = tr_px_q1.loc[tr_px_q1.index[-30:], sym_win] * 0.10  # force bottom momentum rank
    tr_px_q1.loc[tr_px_q1.index[-30:], sym_lose] = tr_px_q1.loc[tr_px_q1.index[-30:], sym_lose] * 0.10
    panel_q1["tr_px"] = tr_px_q1

    t_q1 = vb.compute_apex_ltcg_15_targets(panel_q1, tr, 300_000.0, prices_q1, pd.Timestamp("2027-01-04"))
    assert sym_win in t_q1, "366d LTCG Winner Lock MUST block STCG sale of winning stock <366d"
    assert sym_lose not in t_q1, "Loser dropped out of rank MUST be harvested immediately for STCL"


def test_60_v5a_core_and_passive_80_20_shadow_tracks_zero_pod3_mtf(tmp_path, monkeypatch):
    """Proves V5A_CORE sweeps idle cash into ARB_FUND_V5 with 0x leverage and PASSIVE_80_20 buys 80/20 once with 0 churn."""
    import src.apex_india_virtual_broker as vb

    panel, nifty = _make_synthetic_panel("2026-12-22")
    monkeypatch.setattr(vb, "load_complete_bhavcopy_panel", lambda *a, **kw: panel)
    monkeypatch.setattr(vb, "load_nifty50_official", lambda *a, **kw: nifty)
    monkeypatch.setattr(vb, "fetch_kite_ltps", lambda syms, *a, **kw: {"NIFTYBEES": 300.0, "BANKBEES": 650.0})

    state_path = tmp_path / "st_5tracks.json"
    nav_path = tmp_path / "nav_5tracks.jsonl"

    # Run with rip-day Pod 3 trigger (+0.9% Nifty, +0.9% Bank): ONLY V4_4POD & V3_FROZEN may open MTF!
    r1 = vb.run_shadow_cycle(
        refresh_nse=False,
        evaluate_pod3=True,
        override_intraday_rets=(0.009, 0.009),
        state_path=state_path,
        blotter_dir=tmp_path,
        nav_path=nav_path,
        execution_date="2026-12-23",
        cycle_mode="full",
    )
    st = vb.load_broker_state(state_path)
    assert set(vb.ALL_SHADOW_TRACKS).issubset(set(st["tracks"].keys()))

    # V5A_CORE: 0x leverage (no Pod 3 MTF), sweeps idle cash into ARB_FUND_V5
    v5a = st["tracks"]["V5A_CORE"]
    assert v5a["pod3_overnight"] is None
    assert v5a["blocked_mtf_margin_inr"] == 0.0
    assert "ARB_FUND_V5" in v5a["positions"] and v5a["positions"]["ARB_FUND_V5"]["qty"] > 0

    # APEX_LTCG_15 & PASSIVE_80_20: 0x leverage (no Pod 3 MTF)
    assert st["tracks"]["APEX_LTCG_15"]["pod3_overnight"] is None
    pas = st["tracks"]["PASSIVE_80_20"]
    assert pas["pod3_overnight"] is None
    assert set(pas["positions"].keys()) == {"JUNIORBEES", "GOLDBEES"}
    pas_qty_d1 = {s: p["qty"] for s, p in pas["positions"].items()}

    # Next day run: PASSIVE_80_20 MUST execute ZERO trades
    vb.run_shadow_cycle(
        refresh_nse=False,
        evaluate_pod3=False,
        state_path=state_path,
        blotter_dir=tmp_path,
        nav_path=nav_path,
        execution_date="2026-12-24",
        cycle_mode="full",
    )
    pas_d2 = vb.load_broker_state(state_path)["tracks"]["PASSIVE_80_20"]
    assert {s: p["qty"] for s, p in pas_d2["positions"].items()} == pas_qty_d1
    assert r1["nav_entry"]["ltcg15_nav_inr"] > 0 and r1["nav_entry"]["v5a_nav_inr"] > 0 and r1["nav_entry"]["passive_nav_inr"] > 0


def test_61_special_situations_radar_buyback_gate_and_demerger_detection():
    """Proves Post-Budget 2026 Buyback Tender gate rejects open-market/low-premium deals and computes exact <₹1.85L cap & p_BE."""
    import src.special_situations_radar as ssr

    # 1. Open-Market buyback MUST be rejected
    rej_om = ssr.evaluate_buyback_opportunity("TCS", "Buyback of shares through Open Market route at Rs. 4,500", "2026-08-15", ltp=3600.0)
    assert rej_om["passed_gate"] is False
    assert rej_om["reason"] == "REJECTED_OPEN_MARKET_NO_RETAIL_QUOTA"

    # 2. Low-premium (<12%) Tender Offer MUST be rejected
    rej_low = ssr.evaluate_buyback_opportunity("INFY", "Buyback of Equity Shares via Tender Offer at Rs. 1,620/-", "2026-08-15", ltp=1500.0)
    assert rej_low["passed_gate"] is False
    assert "PREMIUM_BELOW_12PCT" in rej_low["reason"]

    # 3. Qualifying Fixed-Price Tender Buyback (+20% premium, 60% acceptance) MUST pass with safe <₹1.85L qty cap
    ok_bb = ssr.evaluate_buyback_opportunity(
        "WIPRO",
        "Buyback of Equity Shares via Tender Offer at Rs. 1,200/-",
        "2026-09-10",
        ltp=1000.0,
        est_acceptance=0.60,
    )
    assert ok_bb["passed_gate"] is True
    assert ok_bb["premium_pct"] == 20.0
    assert ok_bb["safe_max_qty"] == 185  # floor(185,000 / 1,000)
    assert ok_bb["safe_notional_inr"] <= 185_000.0
    assert ok_bb["breakeven_acceptance_pct"] < 30.0
    assert ok_bb["est_post_tax_ret_pct"] > 5.0
    card = ssr.format_deal_card_telegram(ok_bb)
    assert "WIPRO" in card and "Zerodha Console" in card

    # 4. Demerger detection MUST warn against buying parent on Ex-Date
    dem = ssr.evaluate_demerger_opportunity("ITC", "Demerger of Hotels Business under Scheme of Arrangement", "2026-09-20")
    assert dem["passed_gate"] is True
    dem_card = ssr.format_deal_card_telegram(dem)
    assert "DO NOT BUY PARENT ON EX-DATE" in dem_card


def test_62_special_situations_radar_dedup_and_daemon_slot_1910(tmp_path, monkeypatch):
    """Proves Special-Situations Radar deduplicates alerts across runs and integrates with daemon 19:10 IST slot."""
    import src.apex_india_daemon as dm
    import src.special_situations_radar as ssr

    sent: list[str] = []
    monkeypatch.setattr(ssr, "send_telegram_alert", lambda msg: sent.append(msg))

    fake_records = [
        {"symbol": "WIPRO", "subject": "Buyback of Equity Shares via Tender Offer at Rs. 1,200/-", "exDate": "2026-09-10"},
        {"symbol": "TCS", "subject": "Buyback through Open Market at Rs. 4,800/-", "exDate": "2026-09-11"},
        {"symbol": "ITC", "subject": "Demerger of Hotels Business", "exDate": "2026-09-20"},
    ]
    seen_path = tmp_path / "seen.json"
    events_path = tmp_path / "events.jsonl"

    r1 = ssr.run_special_situations_scan(
        send_telegram=True,
        seen_path=seen_path,
        events_path=events_path,
        records_override=fake_records,
        ltps_override={"WIPRO": 1000.0, "TCS": 3600.0},
    )
    assert r1["candidates_found"] == 2  # WIPRO tender + ITC demerger (TCS open market rejected)
    assert r1["new_alerts_sent"] == 2
    assert len(sent) == 2

    # Second run with same records MUST send 0 duplicate alerts
    r2 = ssr.run_special_situations_scan(
        send_telegram=True,
        seen_path=seen_path,
        events_path=events_path,
        records_override=fake_records,
        ltps_override={"WIPRO": 1000.0, "TCS": 3600.0},
    )
    assert r2["new_alerts_sent"] == 0
    assert len(sent) == 2

    # Daemon 19:10 IST slot calls run_special_situations_scan cleanly
    called: list[bool] = []
    monkeypatch.setattr(dm, "run_special_situations_scan", lambda **kw: called.append(True) or {"new_alerts_sent": 0})
    dm._execute_slot("19:10", "2026-12-24")
    assert called == [True]
