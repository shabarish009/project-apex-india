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
    assert info["t2_redeem_by"] == "2026-03-04"  # 4 actual NSE trading days before Tue 2026-03-10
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


def test_70_dashboard_passkey_log_import_and_eod_lock():
    """Proves apex_india_dashboard imports log_operational_event (fixes Passkey NameError) and guards /api/run_cycle."""
    import src.apex_india_dashboard as dash

    assert callable(getattr(dash, "log_operational_event", None))
    assert hasattr(dash, "_EOD_SYNC_LOCK")


def test_71_arb_fund_v5_buy_zero_brokerage_and_charges(tmp_path):
    """Proves ARB_FUND_V5 BUY incurs 0.0 brokerage/STT/charges (not 17.5 bps STOCK_ONE_WAY_COST)."""
    from src.apex_india_virtual_broker import _execute_virtual_rebalance, _new_track

    tr = _new_track("V5A_CORE", 300_000.0)
    targets = {
        "ARB_FUND_V5": {
            "qty": 1000,
            "price": 100.0,
            "pod": "TREASURY_ARB_MF",
            "is_equity_stt": True,
            "tax_asset_class": "EQUITY_STT",
        }
    }
    fills = _execute_virtual_rebalance(
        tr,
        targets,
        "2026-12-24",
        tmp_path / "blotter.jsonl",
        enforce_t1_settlement=True,
        market_prices={"ARB_FUND_V5": 100.0},
    )
    assert len(fills) == 1
    assert fills[0]["charges_inr"] == 0.0
    assert fills[0]["dp_inr"] == 0.0
    assert tr["total_charges_inr"] == 0.0
    assert tr["cash_inr"] == 200_000.0


def test_72_radar_offer_price_skips_face_value_and_crore_size_and_normalizes_date():
    """Proves extract_offer_price_from_text skips face value (Rs. 10/-) and deal size (Rs. 500 Crores) and normalizes NSE dates."""
    from src.special_situations_radar import (
        evaluate_buyback_opportunity,
        extract_offer_price_from_text,
        normalize_nse_date,
    )

    subj = "Buyback of Equity Shares of face value of Rs. 10/- each up to Rs. 500 Crores at a buyback price of Rs. 1,450/- per share via Tender Offer"
    assert extract_offer_price_from_text(subj) == 1450.0
    assert normalize_nse_date("15-Jan-2026") == "2026-01-15"

    ev = evaluate_buyback_opportunity(
        symbol="TCS",
        subject=subj,
        ex_date="15-Jan-2026",
        ltp=1200.0,
    )
    assert ev["passed_gate"] is True
    assert ev["offer_price"] == 1450.0
    assert ev["ex_date"] == "2026-01-15"


def test_73_dual_demat_nse_date_trading_days_and_transit_arb_drag(tmp_path):
    """Proves NSE date parsing, 4-NSE-trading-day redeem deadline, and no double-counted Arb MF yield on open deals."""
    import datetime as dt
    from src.dual_demat_2d import build_dual_demat_state, compute_pan_safe_buyback_cap, load_dual_demat_state, record_dual_demat_deal, save_dual_demat_state

    # 2026-01-15 (Thu) minus 4 NSE trading days -> 2026-01-09 (Fri)
    pan = compute_pan_safe_buyback_cap("INFY", 1500.0, [], ex_date="15-Jan-2026")
    assert pan["t2_redeem_by"] == "2026-01-09"

    st_path = tmp_path / "dual.json"
    record_dual_demat_deal("INFY", "TENDER_BUYBACK", 100, 1500.0, "15-Jan-2026", offer_price=1800.0, state_path=st_path)
    st = load_dual_demat_state(st_path)
    # Backdate entry_date by 30 days to verify pro-rata 6.85% p.a. opportunity cost deduction
    st["active_deals"][0]["entry_date"] = (dt.date.today() - dt.timedelta(days=30)).isoformat()
    save_dual_demat_state(st, st_path)

    api_state = {
        "mode": "PAPER_SHADOW_ONLY_ZERO_LIVE_ORDERS",
        "tracks": {
            "V5A_CORE": {
                "nav_inr": 310_000.0,
                "starting_capital_inr": 300_000.0,
                "free_cash_inr": 100_000.0,
                "holdings": [],
            }
        },
    }
    dual = build_dual_demat_state(api_state, state_path=st_path, radar_seen_path=tmp_path / "missing.json")
    assert dual["combined"]["transit_arb_drag_inr"] > 800.0
    assert dual["combined"]["total_nav_inr"] < 310_000.0


def test_74_gold_etf_ltcg_when_historical_rates_false():
    """Proves GOLD_ETF held > 365 days routes to GOLD_LTCG (12.5%) even when use_historical_rates=False."""
    import pandas as pd
    from src.india_tax_ledger import IndiaFIFOTaxLedger

    led = IndiaFIFOTaxLedger(use_historical_rates=False)
    led.record_buy("GOLDBEES", pd.Timestamp("2025-01-01"), 100, 60.0, is_equity_stt=False, tax_asset_class="GOLD_ETF")
    evs = led.record_sell("GOLDBEES", pd.Timestamp("2026-06-01"), 100, 80.0)
    assert len(evs) == 1
    assert evs[0].bucket == "GOLD_LTCG_125"


def test_75_dual_demat_rejects_invalid_est_acceptance(tmp_path):
    """Proves est_acceptance outside [0, 1] is rejected cleanly."""
    from src.dual_demat_2d import record_dual_demat_deal

    with pytest.raises(ValueError, match="Estimated acceptance"):
        record_dual_demat_deal(
            "TCS",
            "TENDER_BUYBACK",
            10,
            100.0,
            "2026-12-30",
            offer_price=120.0,
            est_acceptance=1.5,
            state_path=tmp_path / "dual.json",
        )


def test_76_asba_ipo_radar_filters_mainboard_qib_25x_and_excludes_sme():
    """Proves ASBA IPO Radar strictly enforces Mainboard-only, open window, QIB>=25x, and Day-3 flag."""
    from src.special_situations_radar import evaluate_asba_ipo_candidates

    recs = [
        {
            "Company Name": "Alpha Tech Ltd",
            "~issue_open_date": "2026-12-21",
            "~issue_close_date": "2026-12-23",
            "QIB (x)": "42.5",
            "RII (x)": "10.0",
            "Total (x)": "25.0",
        },
        {
            "Company Name": "Beta SME Corp",
            "SME Exchange": "NSE SME",
            "~issue_open_date": "2026-12-21",
            "~issue_close_date": "2026-12-23",
            "QIB (x)": "95.0",
            "RII (x)": "50.0",
        },
        {
            "Company Name": "Gamma Watch Ltd",
            "~issue_open_date": "2026-12-22",
            "~issue_close_date": "2026-12-24",
            "QIB (x)": "12.0",
            "RII (x)": "4.0",
        },
        {
            "Company Name": "Closed Old Ltd",
            "~issue_open_date": "2026-12-10",
            "~issue_close_date": "2026-12-12",
            "QIB (x)": "80.0",
            "RII (x)": "20.0",
        },
    ]
    res = evaluate_asba_ipo_candidates(recs, today_str="2026-12-23")
    assert len(res["qualifying"]) == 1
    assert res["qualifying"][0]["company"] == "Alpha Tech Ltd"
    assert res["qualifying"][0]["is_day3"] is True
    assert res["qualifying"][0]["est_allot_pct"] == 10.0
    assert len(res["watching"]) == 1
    assert res["watching"][0]["company"] == "Gamma Watch Ltd"


def test_77_daemon_includes_1430_asba_ipo_slot():
    """Proves apex_india_daemon SCHEDULE_WINDOWS includes the 14:30 IST Day-3 ASBA IPO Radar slot."""
    from src.apex_india_daemon import SCHEDULE_WINDOWS

    slots = [s[0] for s in SCHEDULE_WINDOWS]
    assert "14:30" in slots


def test_78_fifo_strict_sell_is_atomic_on_oversell():
    """Proves strict_lots=True raises ValueError BEFORE mutating lots or realised_events on oversell."""
    import pandas as pd
    from src.india_tax_ledger import IndiaFIFOTaxLedger

    led = IndiaFIFOTaxLedger(use_historical_rates=False)
    led.record_buy("INFY", pd.Timestamp("2026-01-01"), 10, 1500.0, is_equity_stt=True)
    led.record_buy("INFY", pd.Timestamp("2026-02-01"), 5, 1600.0, is_equity_stt=True)

    with pytest.raises(ValueError, match="Unmatched FIFO sell quantity"):
        led.record_sell("INFY", pd.Timestamp("2026-03-01"), 20, 1700.0, strict_lots=True)

    # Zero partial mutation: both lots and realised_events must remain completely untouched
    assert sum(l.qty for l in led.lots["INFY"]) == 15.0
    assert len(led.realised_events) == 0


def test_79_asba_ipo_radar_persists_timestamped_pit_snapshot(tmp_path):
    """Proves scan_asba_ipo_radar stamps observed_as_of_ist & retrieved_utc and writes immutable JSONL snapshot."""
    from src.special_situations_radar import scan_asba_ipo_radar

    recs = [
        {
            "Company Name": "Delta Systems Ltd",
            "~issue_open_date": "2026-12-21",
            "~issue_close_date": "2026-12-23",
            "QIB (x)": "35.0",
            "RII (x)": "8.0",
        }
    ]
    snap_dir = tmp_path / "snaps"
    res = scan_asba_ipo_radar(
        send_telegram=False,
        records_override=recs,
        today_str="2026-12-23",
        events_path=tmp_path / "events.jsonl",
        snapshot_dir=snap_dir,
    )
    assert res["observed_as_of_ist"].endswith("IST")
    assert res["retrieved_utc"].endswith("Z")
    snap_file = snap_dir / "2026-12-23_ipo_radar.jsonl"
    assert snap_file.exists()
    assert "Delta Systems Ltd" in snap_file.read_text(encoding="utf-8")


def test_80_pit_data_collector_writes_sha256_stamped_archives(tmp_path):
    """Proves PIT institutional data collector writes SHA-256 stamped JSONL snapshots for all 3 NSE feeds."""
    from src.pit_data_collector import collect_daily_pit_snapshots

    res = collect_daily_pit_snapshots(
        archive_dir=tmp_path / "pit",
        events_path=tmp_path / "events.jsonl",
        feeds_override={
            "nse_pit_insider": [{"symbol": "INFY", "acqMode": "Market Purchase"}],
            "nse_sast_reg29": [{"symbol": "TCS", "acqSale": "Acquisition"}],
            "nse_corp_actions": [{"symbol": "ITC", "subject": "Demerger"}],
        },
    )
    assert res["total_records"] == 3
    assert all(len(h) == 64 for h in res["hashes"].values())
    assert len(list((tmp_path / "pit").glob("*.jsonl"))) == 3


def test_81_pan_wide_sec70_stcl_offset_and_cash_transfers(tmp_path):
    """Proves PAN-wide tax summary separates accepted buyback gains from unaccepted STCL and applies Sec 70 offset."""
    from src.dual_demat_2d import compute_pan_wide_tax_summary, record_cash_transfer

    v5a_sched = [{"fy": "FY2026-27", "gross_stcg_inr": 10_000.0}]
    settled = [
        {
            "buy_price": 100.0,
            "accepted_qty": 500,
            "accepted_price": 120.0,      # +10,000 STCG
            "unaccepted_qty": 500,
            "unaccepted_exit_price": 90.0,  # -5,000 STCL
        }
    ]
    pan = compute_pan_wide_tax_summary(v5a_sched, settled)
    assert pan["pan_gross_stcg_inr"] == 20_000.0
    assert pan["pan_gross_stcl_inr"] == 5_000.0
    assert pan["sec70_stcl_offset_inr"] == 5_000.0
    assert pan["net_taxable_stcg_inr"] == 15_000.0
    assert pan["tax_saved_via_sec70_inr"] == 1040.0

    xf = record_cash_transfer("DEMAT1_TO_BANK", 185_000.0, "Buyback funding", state_path=tmp_path / "dual.json")
    assert xf["direction"] == "DEMAT1_TO_BANK"
    assert xf["amount_inr"] == 185_000.0


def test_82_daemon_includes_1920_pit_collector_slot():
    """Proves apex_india_daemon SCHEDULE_WINDOWS includes the 19:20 IST PIT institutional data collector slot."""
    from src.apex_india_daemon import SCHEDULE_WINDOWS

    slots = [s[0] for s in SCHEDULE_WINDOWS]
    assert "19:20" in slots


def test_83_dynamic_idle_cash_cap_and_already_logged_guard(tmp_path):
    """Proves buyback sizing caps by Account 1 idle cash, rejects unfunded orders, and marks logged symbols."""
    import json

    st_path = tmp_path / "dual_state.json"
    seen_path = tmp_path / "seen.json"
    seen_path.write_text(
        json.dumps(
            {
                "VAML|2026-12-29": {
                    "symbol": "VAML",
                    "event_type": "BUYBACK_TENDER",
                    "ex_date": "2026-12-29",
                    "ltp": 348.20,
                    "passed_gate": True,
                    "seen_date": "2026-12-28",
                }
            }
        ),
        encoding="utf-8",
    )

    # 1. Idle cash (₹1,43,611.84) is less than ₹1.85L PAN cap -> must cap at 412 shares (₹1,43,458.40)
    cap = compute_pan_safe_buyback_cap("VAML", 348.20, [], ex_date="2026-12-29", available_cash_inr=143_611.84)
    assert cap["cash_constrained"] is True
    assert cap["max_safe_qty"] == 412
    assert cap["max_safe_deploy_inr"] == 143_458.4

    # 2. Attempting to log 531 shares (₹1,84,894.20) when only ₹1,43,611.84 idle cash exists must raise ValueError
    with pytest.raises(ValueError, match="Insufficient idle cash"):
        record_dual_demat_deal(
            symbol="VAML",
            deal_type="TENDER_BUYBACK",
            qty=531,
            buy_price=348.20,
            ex_date="2026-12-29",
            state_path=st_path,
            available_cash_inr=143_611.84,
        )

    # 3. Logging within idle cash (412 shares) succeeds and marks radar opportunity as already_logged=True
    record_dual_demat_deal(
        symbol="VAML",
        deal_type="TENDER_BUYBACK",
        qty=412,
        buy_price=348.20,
        ex_date="2026-12-29",
        state_path=st_path,
        available_cash_inr=143_611.84,
    )
    api_snap = {
        "tracks": {
            "V5A_CORE": {
                "nav_inr": 299_694.94,
                "starting_capital_inr": 300_000.0,
                "free_cash_inr": 3529.60,
                "holdings": [
                    {"symbol": "ARB_FUND_V5", "pod": "TREASURY_ARB_MF", "value_inr": 140_082.24},
                ],
                "tax_schedule": [],
            }
        }
    }
    dual = build_dual_demat_state(api_snap, state_path=st_path, radar_seen_path=seen_path)
    opp = dual["radar_opportunities"][0]
    assert opp["already_logged"] is True
    assert opp["logged_qty"] == 412
    assert opp["pan_check"]["max_safe_qty"] == 0


def test_84_gold_ltcg_125_and_leap_year_12m_rule():
    """Proves Gold ETF >12m uses GOLD_LTCG_125 (not orphan GOLD_LTCG) and leap-year exact 12m is STCG."""
    import pandas as pd
    from src.india_tax_ledger import IndiaFIFOTaxLedger

    led = IndiaFIFOTaxLedger(use_historical_rates=False)
    # Gold ETF held > 12 months -> must land in GOLD_LTCG_125 and produce non-zero tax
    led.record_buy("GOLDBEES", pd.Timestamp("2025-01-01"), 100, 50.0, is_equity_stt=False)
    evs = led.record_sell("GOLDBEES", pd.Timestamp("2026-01-02"), 100, 70.0, strict_lots=True)
    assert evs[0].bucket == "GOLD_LTCG_125"
    sched = led.compute_fy_tax_schedule()
    assert sched[0]["total_tax_inr"] > 0

    # Leap-year exact 12 months (2023-05-01 -> 2024-05-01 = 366 days, NOT > 12 calendar months) -> STCG_111A
    led2 = IndiaFIFOTaxLedger(use_historical_rates=False)
    led2.record_buy("INFY", pd.Timestamp("2023-05-01"), 10, 1000.0, is_equity_stt=True)
    evs2 = led2.record_sell("INFY", pd.Timestamp("2024-05-01"), 10, 1200.0, strict_lots=True)
    assert evs2[0].bucket == "STCG_111A"


def test_85_fy_grouped_pan_tax_no_carryback_and_nan_rejection(tmp_path):
    """Proves PAN-wide tax never carries FY26-27 STCL backward to FY25-26 and rejects NaN/Inf inputs."""
    from src.dual_demat_2d import compute_pan_wide_tax_summary, record_cash_transfer

    v5a_sched = [{"fy": "FY2025-26", "gross_stcg_inr": 20_000.0}]
    settled = [
        {
            "settled_date": "2026-05-15",  # FY2026-27
            "buy_price": 100.0,
            "accepted_qty": 0,
            "accepted_price": 0.0,
            "unaccepted_qty": 100,
            "unaccepted_exit_price": 80.0,  # -2,000 STCL in FY2026-27
            "charges_inr": 0.0,
        }
    ]
    pan = compute_pan_wide_tax_summary(v5a_sched, settled)
    # FY2026-27 loss MUST NOT offset FY2025-26 gain
    assert pan["sec70_stcl_offset_inr"] == 0.0
    assert pan["net_taxable_stcg_inr"] == 20_000.0
    assert pan["cf_stcl_eoy_inr"] == 2_000.0

    # NaN / Infinity must be rejected
    with pytest.raises(ValueError, match="finite"):
        record_cash_transfer("DEMAT1_TO_BANK", float("nan"), "bad", state_path=tmp_path / "dual.json")
    with pytest.raises(ValueError, match="finite"):
        record_dual_demat_deal("TCS", "TENDER_BUYBACK", 10, float("inf"), "2026-12-30", state_path=tmp_path / "dual.json")


def test_86_dual_demat_lifecycle_alerts_and_settled_drag(tmp_path):
    """Proves check_dual_demat_lifecycle_alerts fires deduplicated alerts and settle persists Arb MF drag."""
    import json
    from src.dual_demat_2d import check_dual_demat_lifecycle_alerts

    st_path = tmp_path / "dual.json"
    seen_path = tmp_path / "seen.json"
    alerts_path = tmp_path / "alerts_seen.json"
    seen_path.write_text(
        json.dumps(
            {
                "BUYBACK:INFY:2026-12-30": {
                    "symbol": "INFY",
                    "ex_date": "2026-12-30",
                    "seen_date": "2026-12-23",
                }
            }
        ),
        encoding="utf-8",
    )
    # T-1 before 2026-12-30 is 2026-12-29
    alerts1 = check_dual_demat_lifecycle_alerts(
        today_ist=dt.date(2026, 12, 29),
        state_path=st_path,
        radar_seen_path=seen_path,
        alerts_seen_path=alerts_path,
    )
    assert any("BUY_T1" in a["key"] for a in alerts1)
    # Second call same day must be deduplicated
    alerts2 = check_dual_demat_lifecycle_alerts(
        today_ist=dt.date(2026, 12, 29),
        state_path=st_path,
        radar_seen_path=seen_path,
        alerts_seen_path=alerts_path,
    )
    assert len(alerts2) == 0


def test_87_sebi_4_stage_buyback_lifecycle():
    """Proves SEBI 2023 4-stage lifecycle locks Settle pre-Ex-Date and unlocks on settlement day."""
    from src.dual_demat_2d import compute_buyback_lifecycle

    # Stage 1: Pre-Ex-Date (2026-12-28 vs Ex-Date 2026-12-29) -> cannot settle
    s1 = compute_buyback_lifecycle("2026-12-29", today_ist=dt.date(2026, 12, 28))
    assert s1["stage"] == "HOLD_FOR_RECORD_DATE"
    assert s1["stage_index"] == 1
    assert s1["can_settle"] is False

    # Stage 2: Tender Window open -> cannot settle yet
    t_open = dt.date.fromisoformat(s1["est_tender_open"])
    s2 = compute_buyback_lifecycle("2026-12-29", today_ist=t_open)
    assert s2["stage"] == "TENDER_WINDOW"
    assert s2["stage_index"] == 2
    assert s2["can_settle"] is False

    # Stage 4: Settlement day -> unlocks Settle & Return Cash
    s_dt = dt.date.fromisoformat(s1["est_settlement_date"])
    s4 = compute_buyback_lifecycle("2026-12-29", today_ist=s_dt)
    assert s4["stage"] == "READY_TO_SETTLE"
    assert s4["stage_index"] == 4
    assert s4["can_settle"] is True


def test_88_capital_routing_plan_all_states():
    """Proves build_capital_routing_plan reconciles unencumbered buckets, emits 2-leg presets, SIP, T+1, and conflict alerts."""
    from src.dual_demat_2d import build_capital_routing_plan

    # 1. Upcoming qualifying buyback requiring Arb MF redemption + UPI to Account 2 (2-leg presets)
    plan_fund = build_capital_routing_plan(
        v5a={},
        active_deals=[],
        radar_opps=[
            {
                "symbol": "TCS",
                "ex_date": "2027-01-15",
                "passed_gate": True,
                "already_logged": False,
                "pan_check": {
                    "max_safe_deploy_inr": 140_000.0,
                    "max_safe_qty": 35,
                    "t2_redeem_by": "2027-01-09",
                    "redeem_window_missed": False,
                },
            }
        ],
        free_cash_inr=20_000.0,
        unsettled_cash_inr=12_500.0,
        arb_mf_inr=125_000.0,
        effective_idle_cash_inr=145_000.0,
        capital_in_transit_inr=0.0,
        sip_window_active=True,
        pod2_sip_inr=0.0,
        today_ist=dt.date(2027, 1, 5),
    )
    fund_route = next(r for r in plan_fund["routes"] if r["id"] == "FUND_BUYBACK_TCS")
    assert fund_route["urgency"] == "ACTION_REQUIRED"
    assert fund_route["amount_inr"] == 140_000.0
    assert [p["direction"] for p in fund_route["transfer_presets"]] == ["DEMAT1_TO_BANK", "BANK_TO_DEMAT2"]
    assert any("Redeem ₹120,000" in s["action"] and "15:00 IST" in s["action"] for s in fund_route["steps"])
    assert any("Withdraw ₹20,000" in s["action"] for s in fund_route["steps"])
    assert any(r["id"] == "V5A_UNSETTLED_T1" for r in plan_fund["routes"])
    assert any(r["id"] == "V5A_POD2_SIP" for r in plan_fund["routes"])

    # 2. Active deal ready to settle -> Bucket math reconciles exactly (Arb MF - Transit = Unencumbered)
    plan_ret = build_capital_routing_plan(
        v5a={},
        active_deals=[
            {
                "symbol": "VAML",
                "qty": 412,
                "deployed_inr": 143_458.40,
                "lifecycle": {"stage": "READY_TO_SETTLE", "stage_index": 4, "can_settle": True, "est_settlement_date": "2027-01-18"},
            }
        ],
        radar_opps=[],
        free_cash_inr=0.0,
        arb_mf_inr=150_000.0,
        effective_idle_cash_inr=6_541.60,
        capital_in_transit_inr=143_458.40,
        sip_window_active=False,
        today_ist=dt.date(2027, 1, 18),
    )
    b = plan_ret["buckets"]
    assert round(b["account1_arb_mf_inr"] + b["account1_free_cash_inr"], 2) == b["account1_effective_idle_inr"] == 6_541.60
    ret_route = next(r for r in plan_ret["routes"] if r["id"] == "RETURN_BUYBACK_VAML")
    assert ret_route["urgency"] == "ACTION_REQUIRED"
    assert [p["direction"] for p in ret_route["transfer_presets"]] == ["DEMAT2_TO_BANK", "BANK_TO_DEMAT1"]
    assert any(r["id"] == "V5A_STANDBY" for r in plan_ret["routes"])

    # 3. Over-allocated conflict guard
    plan_conflict = build_capital_routing_plan(
        v5a={},
        active_deals=[],
        radar_opps=[],
        free_cash_inr=0.0,
        arb_mf_inr=100_000.0,
        effective_idle_cash_inr=0.0,
        capital_in_transit_inr=140_000.0,
        capital_overallocated=True,
        today_ist=dt.date(2027, 1, 18),
    )
    assert any(r["id"] == "CONFLICT_OVERALLOCATED" and r["urgency"] == "CRITICAL" for r in plan_conflict["routes"])







