"""
Deterministic, zero-lookahead forward-test alignment & backfill from 2026-12-23.

Ensures ALL active forward-test tracks (DYNAMIC_2D, V5A_CORE, APEX_LTCG_15, PASSIVE_80_20)
start on the exact same date (`2026-12-23`) from ₹3,00,000.00 with:
  - Strict causal Bhavcopy slicing per replay date (zero future price leakage)
  - Clean genesis SHA-256 hash-chained blotters starting on `2026-12-23`
  - First-class `dynamic_2d_nav_inr` and `dynamic_2d_ret_pct` in `virtual_nav_history.jsonl`
  - Explicit `forward_test_start_date = "2026-12-23"` in `virtual_broker_state.json`
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import shutil
import sys
from pathlib import Path

import pandas as pd

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from src import apex_india_virtual_broker as vb
from src.nse_bhavcopy_loader import load_complete_bhavcopy_panel, load_nifty50_official


def _slice_panel(panel: dict, cutoff_date: str) -> dict:
    ts = pd.Timestamp(cutoff_date)
    cal = panel["cal"]
    mask = cal <= ts
    sub_cal = cal[mask]
    out = {
        "cal": sub_cal,
        "r_cc": panel["r_cc"].loc[sub_cal],
        "r_co": panel["r_co"].loc[sub_cal],
        "r_oc": panel["r_oc"].loc[sub_cal],
        "tr_px": panel["tr_px"].loc[sub_cal],
        "raw_c": panel["raw_c"].loc[sub_cal],
        "raw_o": panel["raw_o"].loc[sub_cal],
        "tval": panel["tval"].loc[sub_cal],
        "etfs": {},
    }
    for sym, ed in panel["etfs"].items():
        if isinstance(ed, (pd.Series, pd.DataFrame)):
            out["etfs"][sym] = ed.loc[ed.index <= ts]
        elif isinstance(ed, dict):
            out["etfs"][sym] = {
                k: v.loc[v.index <= ts] if isinstance(v, (pd.Series, pd.DataFrame)) else v
                for k, v in ed.items()
            }
        else:
            out["etfs"][sym] = ed
    return out


def run_backfill(
    state_dir: Path,
    start_date: str = "2026-12-23",
    backup_dir: Path | None = None,
) -> dict:
    state_dir = state_dir.resolve()
    if backup_dir is not None and state_dir.exists():
        backup_dir.parent.mkdir(parents=True, exist_ok=True)
        if backup_dir.exists():
            shutil.rmtree(backup_dir)
        shutil.copytree(state_dir, backup_dir)
        print(f"[BACKFILL] Backed up existing state -> {backup_dir}")

    # Load complete NSE Bhavcopy panel and determine trading dates >= start_date
    full_panel = load_complete_bhavcopy_panel()
    full_nifty = load_nifty50_official(full_panel["cal"])
    cal = full_panel["cal"]
    replay_dates = [
        d.strftime("%Y-%m-%d")
        for d in cal
        if d >= pd.Timestamp(start_date)
    ]
    if not replay_dates:
        raise RuntimeError(f"No NSE Bhavcopy trading dates found >= {start_date}")

    print(f"[BACKFILL] Replay trading dates from {start_date}: {replay_dates}")

    # Remove old broker state, nav history, and blotters so every track starts cleanly on start_date
    state_path = state_dir / "virtual_broker_state.json"
    nav_path = state_dir / "virtual_nav_history.jsonl"
    events_path = state_dir / "operational_events.jsonl"
    for p in [state_path, nav_path]:
        if p.exists():
            p.unlink()
    for p in state_dir.glob("virtual_blotter_*.jsonl"):
        p.unlink()

    # Monkeypatch loader inside vb so each replay date sees ONLY Bhavcopy <= d (strict causality)
    orig_load_panel = vb.load_complete_bhavcopy_panel
    orig_load_nifty = vb.load_nifty50_official
    orig_refresh = getattr(vb, "update_official_nse_cache", None)

    results = []
    try:
        if orig_refresh is not None:
            vb.update_official_nse_cache = lambda *a, **kw: {"status": "REPLAY_CACHE_FROZEN", "new_dates": 0}
        for d in replay_dates:
            sub_panel = _slice_panel(full_panel, d)
            sub_nifty = full_nifty.loc[sub_panel["cal"]]
            vb.load_complete_bhavcopy_panel = lambda _p=sub_panel: _p
            vb.load_nifty50_official = lambda _cal, _n=sub_nifty: _n.reindex(_cal).ffill()

            res = vb.run_shadow_cycle(
                refresh_nse=False,
                evaluate_pod3=False,
                send_telegram=False,
                state_path=state_path,
                blotter_dir=state_dir,
                nav_path=nav_path,
                execution_date=d,
                cycle_mode="full",
            )
            results.append(res)
            s = res["summaries"]
            print(
                f"  [{d}] V5A=₹{s['V5A_CORE']['nav_inr']:,.2f} ({s['V5A_CORE']['total_return_pct']:+.2f}%) | "
                f"LTCG15=₹{s['APEX_LTCG_15']['nav_inr']:,.2f} ({s['APEX_LTCG_15']['total_return_pct']:+.2f}%) | "
                f"80/20=₹{s['PASSIVE_80_20']['nav_inr']:,.2f} ({s['PASSIVE_80_20']['total_return_pct']:+.2f}%)"
            )
    finally:
        vb.load_complete_bhavcopy_panel = orig_load_panel
        vb.load_nifty50_official = orig_load_nifty
        if orig_refresh is not None:
            vb.update_official_nse_cache = orig_refresh

    # Stamp explicit forward_test_start_date in virtual_broker_state.json
    st = vb.load_broker_state(state_path)
    st["forward_test_start_date"] = start_date
    vb.save_broker_state(st, state_path)

    # Verify SHA-256 hash chain integrity across all blotters
    chain_checks = {}
    for tid in vb.TRACK_BLOTTERS:
        bp = vb.blotter_path_for_track(tid, state_dir)
        if bp.exists():
            ok, n = vb.verify_blotter_hash_chain(bp)
            chain_checks[tid] = {"ok": ok, "rows": n}
            if not ok:
                raise RuntimeError(f"Blotter hash chain verification failed for {tid}")

    # Verify NAV history starts on start_date and includes dynamic_2d_nav_inr
    nav_rows = [json.loads(ln) for ln in nav_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert nav_rows and nav_rows[0]["date"] == start_date, f"Expected first NAV date {start_date}, got {nav_rows[0]['date'] if nav_rows else None}"
    for r in nav_rows:
        assert "dynamic_2d_nav_inr" in r and "dynamic_2d_ret_pct" in r, f"Missing dynamic_2d fields in {r}"

    print(f"[BACKFILL] SUCCESS — {len(nav_rows)} days aligned from {start_date}; SHA-256 chains verified: {chain_checks}")
    return {"replay_dates": replay_dates, "nav_rows": nav_rows, "chain_checks": chain_checks}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--state-dir", type=Path, default=vb.VP_DIR)
    ap.add_argument("--start-date", type=str, default="2026-12-23")
    ap.add_argument("--backup-dir", type=Path, default=None)
    args = ap.parse_args()
    run_backfill(args.state_dir, start_date=args.start_date, backup_dir=args.backup_dir)


if __name__ == "__main__":
    main()
