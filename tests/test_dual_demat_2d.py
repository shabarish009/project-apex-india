"""Regression & invariant tests for Dual Demat (Dynamic 2D) architecture."""
from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.dual_demat_2d import (
    build_dual_demat_state,
    compute_pan_safe_buyback_cap,
    compute_quarterly_advance_tax_info,
    load_dual_demat_state,
    record_dual_demat_deal,
    settle_dual_demat_deal,
)


def test_63_dual_demat_pan_overlap_cap_and_rejection(tmp_path):
    """SEBI ₹2L quota is PAN-level: Demat 1 overlap must reduce Demat 2 cap and reject breaches."""
    d1_holdings = [{"symbol": "TCS", "pod": "POD1_EQ", "value_inr": 35_000.0}]
    info = compute_pan_safe_buyback_cap("TCS", 4000.0, d1_holdings, ex_date="2026-03-10")
    assert info["pan_overlap_detected"] is True
    assert info["demat1_overlap_inr"] == 35_000.0
    assert info["max_safe_cap_inr"] == 160_000.0  # 195k - 35k
    assert info["max_safe_qty"] == 40
    assert info["t2_redeem_by"] == "2026-03-05"
    assert info["fy_boundary_warning"] is True  # Mar 10 + 40d crosses Mar 31

    state_p = tmp_path / "dual_state.json"
    # Trying to buy ₹1,70,000 in Demat 2 while Demat 1 holds ₹35,000 (total ₹2,05,000 >= ₹2L) must fail
    with pytest.raises(ValueError, match="PAN-level SEBI"):
        record_dual_demat_deal(
            symbol="TCS",
            deal_type="TENDER_BUYBACK",
            qty=43,
            buy_price=4000.0,
            ex_date="2026-03-10",
            demat1_holdings=d1_holdings,
            state_path=state_p,
        )


def test_64_dual_demat_lifecycle_stcg_and_sha256_blotter(tmp_path):
    """Open + settle a Tender Buyback: verify 20.8% Post-Budget 2026 STCG, cash return & SHA-256 chain."""
    state_p = tmp_path / "dual_state.json"
    deal = record_dual_demat_deal(
        symbol="INFY",
        deal_type="TENDER_BUYBACK",
        qty=100,
        buy_price=1500.0,
        ex_date="2026-07-15",
        offer_price=1800.0,
        est_acceptance=0.50,
        demat1_holdings=[],
        state_path=state_p,
    )
    assert deal["deployed_inr"] == 150_000.0
    assert deal["fy_boundary_warning"] is False

    # 50 accepted @ 1800 (90,000) + 50 unaccepted sold immediately @ 1420 (71,000) = 161,000
    # Pre-tax PnL = 161,000 - 150,000 - 120 = 10,880; 20.8% STCG = 2,263.04; Net = 8,616.96
    settled = settle_dual_demat_deal(
        deal_id=deal["deal_id"],
        accepted_qty=50,
        accepted_price=1800.0,
        unaccepted_exit_price=1420.0,
        charges_inr=120.0,
        state_path=state_p,
    )
    assert settled["pre_tax_pnl_inr"] == pytest.approx(10_880.0, abs=0.01)
    assert settled["tax_inr"] == pytest.approx(2_263.04, abs=0.01)
    assert settled["net_post_tax_pnl_inr"] == pytest.approx(8_616.96, abs=0.01)
    assert settled["returned_to_demat1_inr"] == pytest.approx(158_616.96, abs=0.01)

    st = load_dual_demat_state(state_p)
    assert len(st["active_deals"]) == 0
    assert len(st["settled_deals"]) == 1
    assert len(st["blotter"]) == 2
    assert st["blotter"][0]["prev_hash"] == "GENESIS_DUAL_2D"
    assert st["blotter"][1]["prev_hash"] == st["blotter"][0]["entry_hash"]


def test_65_dual_demat_state_and_advance_tax(tmp_path):
    """Verify build_dual_demat_state combines V5A_CORE + Radar profit & quarterly advance tax."""
    adv = compute_quarterly_advance_tax_info(dt.date(2026, 12, 24))
    assert adv["next_due_date"] == "2027-03-15"
    assert adv["cumulative_pct"] == 100

    api_state = {
        "mode": "PAPER_SHADOW_ONLY_ZERO_LIVE_ORDERS",
        "tracks": {
            "V5A_CORE": {
                "nav_inr": 310_000.0,
                "starting_capital_inr": 300_000.0,
                "total_return_pct": 3.33,
                "free_cash_inr": 20_000.0,
                "holdings": [
                    {"symbol": "ARB_MF", "pod": "TREASURY_ARB_MF", "value_inr": 70_000.0},
                    {"symbol": "JUNIORBEES", "pod": "POD2_SIP", "value_inr": 72_000.0},
                ],
            }
        },
    }
    res = build_dual_demat_state(
        api_state,
        state_path=tmp_path / "dual.json",
        radar_seen_path=tmp_path / "seen.json",
    )
    assert res["ok"] is True
    assert res["demat1"]["available_arb_mf_inr"] == 90_000.0
    assert res["demat1"]["sip_window_active"] is True
    assert res["demat1"]["pod2_yieldable_inr"] == 72_000.0
    assert res["combined"]["total_nav_inr"] == 310_000.0


def test_66_dual_demat_multi_deal_pan_cap_and_settle_validation(tmp_path):
    """Logging the same symbol twice in Demat 2 must enforce combined PAN ₹2L cap; settle must reject invalid qty/prices."""
    state_p = tmp_path / "dual_multi.json"
    d1 = record_dual_demat_deal(
        symbol="WIPRO",
        deal_type="TENDER_BUYBACK",
        qty=200,
        buy_price=550.0,
        ex_date="2026-08-10",
        demat1_holdings=[],
        state_path=state_p,
    )
    assert d1["deployed_inr"] == 110_000.0

    # Second deal in WIPRO for ₹95,000 pushes Demat 2 total to ₹2,05,000 >= ₹2L -> must fail
    with pytest.raises(ValueError, match="PAN-level SEBI"):
        record_dual_demat_deal(
            symbol="WIPRO",
            deal_type="TENDER_BUYBACK",
            qty=173,
            buy_price=550.0,
            ex_date="2026-08-10",
            demat1_holdings=[],
            state_path=state_p,
        )

    # Settle validation must reject out-of-range accepted_qty or negative prices
    with pytest.raises(ValueError, match="accepted_qty"):
        settle_dual_demat_deal(d1["deal_id"], accepted_qty=250, accepted_price=600.0, unaccepted_exit_price=500.0, state_path=state_p)
    with pytest.raises(ValueError, match="non-negative"):
        settle_dual_demat_deal(d1["deal_id"], accepted_qty=100, accepted_price=-10.0, unaccepted_exit_price=500.0, state_path=state_p)


def test_67_nse_holidays_override_auto_loaded(tmp_path):
    """Verify get_nse_holidays loads custom override JSON cleanly."""
    import json
    from src.nse_holidays import get_nse_holidays

    ov = tmp_path / "custom_hols.json"
    ov.write_text(json.dumps(["2027-03-22"]), encoding="utf-8")
    hols = get_nse_holidays(override_path=ov)
    assert any(str(d.date()) == "2027-03-22" for d in hols)


def test_68_notification_prefs_defaults_and_persistence(tmp_path):
    """Per-strategy notification preferences default safely and persist atomically."""
    from src.notification_prefs import load_notification_prefs, save_notification_prefs, should_notify

    p = tmp_path / "notification_prefs.json"
    prefs = load_notification_prefs(p)
    assert prefs["strategies"]["DUAL_2D"] is True
    assert prefs["strategies"]["V4_4POD"] is False
    assert should_notify("DUAL_2D", "order_fills", p) is True
    assert should_notify("V4_4POD", "order_fills", p) is False

    save_notification_prefs({"strategies": {"V4_4POD": True}, "events": {"order_fills": False}}, p)
    assert should_notify("V4_4POD", "order_fills", p) is False
    assert should_notify("V4_4POD", "buyback_alerts", p) is True


def test_69_void_deal_and_validation_guards(tmp_path):
    """Rejects invalid symbols/dates/negative buyback spreads and cleanly voids mistaken open deals."""
    from src.dual_demat_2d import load_dual_demat_state, record_dual_demat_deal, void_dual_demat_deal

    st_path = tmp_path / "dual_state.json"
    with pytest.raises(ValueError, match="Valid NSE symbol"):
        record_dual_demat_deal("BAD SYMBOL!", "TENDER_BUYBACK", 10, 100.0, "2026-12-30", state_path=st_path)
    with pytest.raises(ValueError, match="Valid Ex-Date"):
        record_dual_demat_deal("TCS", "TENDER_BUYBACK", 10, 100.0, "not-a-date", state_path=st_path)
    with pytest.raises(ValueError, match="Offer Price must be higher"):
        record_dual_demat_deal("TCS", "TENDER_BUYBACK", 10, 100.0, "2026-12-30", offer_price=95.0, state_path=st_path)

    deal = record_dual_demat_deal("TCS", "TENDER_BUYBACK", 10, 100.0, "2026-12-30", offer_price=120.0, state_path=st_path)
    voided = void_dual_demat_deal(deal["deal_id"], state_path=st_path)
    assert voided["status"] == "VOIDED"
    st = load_dual_demat_state(st_path)
    assert len(st["active_deals"]) == 0
    assert st["blotter"][-1]["action"] == "VOID_DEAL"
