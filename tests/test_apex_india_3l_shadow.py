"""Institutional Automated Test Suite for APEX-INDIA-3L Hardened Shadow Engine (Post-Audit v2.1)."""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.apex_india_3l_shadow import (
    DEFAULT_CAPITAL_INR,
    PARAMETER_HASH,
    IndiaShadowDataError,
    append_ledger,
    compute_apex_india_3l_signal,
    evaluate_pod3_ind_on_rip,
    verify_ledger,
)
from src.data_loader import download_and_cache
from research.run_india_auditor_remediation_gate import simulate_pod1_next_open
from research.run_india_championship_round4_mathematical import load_dynamic_pool


@pytest.fixture(scope="module")
def data():
    macro, _, _ = download_and_cache()
    stk_c, stk_o, stk_v = load_dynamic_pool(macro.index)
    return macro, stk_c, stk_o, stk_v


def test_01_exact_3l_trunc_budget_conservation(data):
    macro, stk_c, _, stk_v = data
    rec = compute_apex_india_3l_signal(macro, stk_c, stk_v, capital_inr=DEFAULT_CAPITAL_INR)
    assert rec["parameter_hash"] == PARAMETER_HASH
    assert rec["free_cash_inr"] >= 0.0
    spent = sum(v["value_inr"] for v in rec["pod1_ex_top30_orders"].values()) + sum(
        v["value_inr"] for v in rec["pod2_sip_orders"].values()
    )
    assert abs((spent + rec["free_cash_inr"]) - DEFAULT_CAPITAL_INR) < 1.0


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
    # Even with huge free cash, combined overnight leverage MUST stay <= 2.50x
    r_cap = evaluate_pod3_ind_on_rip(
        0.010, 0.015, free_cash_inr=200_000.0, core_invested_inr=300_000.0, capital_inr=300_000.0, overlay_x=3.0
    )
    assert r_cap["combined_overnight_lev"] <= 2.5001


def test_04_simultaneous_future_perturbation_causality(data):
    macro, stk_c, stk_o, stk_v = data
    _, W0 = simulate_pod1_next_open(macro, stk_c, stk_o, stk_v)
    stk_c_p = stk_c.copy()
    stk_c_p.loc["2022-01-03":] = stk_c_p.loc["2022-01-03":] * 2.9 + 15.0
    _, W1 = simulate_pod1_next_open(macro, stk_c_p, stk_o, stk_v)
    assert float((W0.loc[:"2021-12-31"] - W1.loc[:"2021-12-31"]).abs().max().max()) == 0.0


def test_05_fail_closed_stale_and_nan_data(data):
    macro, stk_c, _, stk_v = data
    future_utc = dt.datetime(2027, 6, 1, tzinfo=dt.timezone.utc)
    with pytest.raises(IndiaShadowDataError, match="Stale market data"):
        compute_apex_india_3l_signal(macro, stk_c, stk_v, as_of_utc=future_utc, max_staleness_days=5)

    bad_macro = macro.copy()
    bad_macro.iloc[-1, bad_macro.columns.get_loc("NIFTY")] = float("nan")
    with pytest.raises(IndiaShadowDataError, match="Invalid or NaN macro price"):
        compute_apex_india_3l_signal(bad_macro, stk_c, stk_v)


def test_06_sha256_ledger_idempotency_and_tamper_detection(data, tmp_path):
    macro, stk_c, _, stk_v = data
    ledger = tmp_path / "test_india_ledger.jsonl"
    rec = compute_apex_india_3l_signal(
        macro, stk_c, stk_v, capital_inr=DEFAULT_CAPITAL_INR, intraday_index_rets=(0.009, 0.012)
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
