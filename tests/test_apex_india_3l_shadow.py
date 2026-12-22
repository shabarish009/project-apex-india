"""Automated Test Suite for APEX-INDIA-3L Grandmaster Production Shadow Engine."""
from __future__ import annotations

import json
import sys
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.apex_india_3l_shadow import (
    DEFAULT_CAPITAL_INR,
    PARAMETER_HASH,
    append_ledger,
    compute_apex_india_3l_signal,
    evaluate_pod3_ind_on_rip,
    verify_ledger,
)
from src.data_loader import download_and_cache
from research.run_india_championship_round4_mathematical import load_dynamic_pool


@pytest.fixture(scope="module")
def data():
    macro, _, _ = download_and_cache()
    stk_c, _, stk_v = load_dynamic_pool(macro.index)
    return macro, stk_c, stk_v


def test_01_exact_3l_trunc_budget_conservation(data):
    macro, stk_c, stk_v = data
    rec = compute_apex_india_3l_signal(macro, stk_c, stk_v, capital_inr=DEFAULT_CAPITAL_INR)
    assert rec["parameter_hash"] == PARAMETER_HASH
    assert rec["liquid_bees_cash_inr"] >= 0.0
    spent = sum(v["value_inr"] for v in rec["pod1_ex_top30_orders"].values()) + sum(
        v["value_inr"] for v in rec["pod2_sip_orders"].values()
    )
    assert abs((spent + rec["liquid_bees_cash_inr"]) - DEFAULT_CAPITAL_INR) < 1.0


def test_02_pod3_ind_on_rip_triggers():
    # Below threshold -> 0 notional
    r0 = evaluate_pod3_ind_on_rip(0.0050, 0.0080, capital_inr=300_000.0, overlay_x=1.5)
    assert r0["nifty_triggered"] is False
    assert r0["banknifty_triggered"] is False
    assert r0["total_overlay_notional_inr"] == 0.0

    # Both above threshold -> 1.5x * 3L = 4.5L split 50/50
    r1 = evaluate_pod3_ind_on_rip(0.0090, 0.0120, capital_inr=300_000.0, overlay_x=1.5)
    assert r1["nifty_triggered"] is True
    assert r1["banknifty_triggered"] is True
    assert r1["total_overlay_notional_inr"] == 450_000.0


def test_03_sha256_ledger_idempotency_and_tamper_detection(data, tmp_path):
    macro, stk_c, stk_v = data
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
