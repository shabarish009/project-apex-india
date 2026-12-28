"""
Project APEX-India — Hardened 24/7 Continuous Prospective Shadow Daemon & Telegram Auth Listener.

Strictly PAPER_SHADOW_ONLY_ZERO_LIVE_ORDERS.
Runs continuously on Oracle Cloud VM (systemd) with ~30 MB idle RAM by executing heavy NSE
Bhavcopy cycles in isolated short-lived subprocesses (`python -m src.apex_india_virtual_broker`):
  - Skips weekends & official NSE trading holidays (logging `MARKET_HOLIDAY_SKIP` honestly).
  - Persists fired slot state on disk (`daemon_schedule_state.json`) with catch-up windows so
    Telegram long-polls or systemd restarts NEVER miss or double-fire a slot:
      * 08:45–08:59 IST : Sends daily 1-click Zerodha Kite Connect login URL to Telegram.
      * 09:15–09:19 IST : Pod 1 (both tracks) & V3 Pod 2 `NEXT_OPEN` rebalance (`morning_open`).
      * 09:20–09:30 IST : Exits any active overnight Pod 3 MTF legs at live 09:20 LTP (`pod3_exit`).
      * 15:20–15:28 IST : V4 Pod 2 / Pod 4 / LIQUIDCASE + Pod 3 MTF trigger/entry (`intraday_close`).
      * 19:00–19:30 IST : Read-only NSE Bhavcopy refresh + EOD mark-to-market (`eod_sync`, ZERO trades).
  - Continuous Telegram Listener (authorized chat_id ONLY):
      * Paste the full Zerodha redirect URL (containing `request_token=...`) OR `/token <token>`
      * `/login`     : sends the 1-click Kite login link immediately.
      * `/dashboard` : sends a 5-minute single-use signed login link for the live paper dashboard.
      * `/status`    : replies with live V4 & V3 virtual NAV, settled/unsettled cash, MTF status, and Kite status.
"""
from __future__ import annotations

import datetime as dt
import json
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from src.apex_india_dashboard import create_signed_magic_token
from src.apex_india_virtual_broker import (
    DEFAULT_EXTERNAL_SECRETS,
    IST,
    MODE,
    VP_DIR,
    VP_EVENTS_PATH,
    VP_STATE_PATH,
    _atomic_write_text,
    check_kite_status,
    compute_track_valuation,
    exchange_kite_request_token,
    extract_kite_request_token,
    fetch_kite_ltps,
    get_kite_login_url,
    load_broker_state,
    load_external_secrets,
    log_operational_event,
    send_telegram_alert,
)
from src.nse_holidays import is_nse_trading_day
from src.pit_data_collector import collect_daily_pit_snapshots
from src.special_situations_radar import run_special_situations_scan, scan_asba_ipo_radar

SCHEDULE_STATE_PATH = VP_DIR / "daemon_schedule_state.json"

# (slot_id, start_hhmm, end_hhmm) inclusive catch-up windows in IST
SCHEDULE_WINDOWS: tuple[tuple[str, str, str], ...] = (
    ("06:05", "06:05", "06:20"),
    ("08:45", "08:45", "08:59"),
    ("09:15", "09:15", "09:19"),
    ("09:20", "09:20", "09:30"),
    ("14:30", "14:30", "14:45"),
    ("15:20", "15:20", "15:28"),
    ("19:00", "19:00", "19:30"),
    ("19:10", "19:10", "19:40"),
    ("19:20", "19:20", "19:50"),
)


def load_fired_state(path: Path = SCHEDULE_STATE_PATH) -> dict[str, list[str]]:
    if not path.exists():
        return {}
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def save_fired_state(fired: dict[str, list[str]], path: Path = SCHEDULE_STATE_PATH) -> None:
    # Keep only the latest 30 dates to keep the state file tiny
    trimmed = {k: fired[k] for k in sorted(fired.keys())[-30:]}
    _atomic_write_text(path, json.dumps(trimmed, indent=2, sort_keys=True) + "\n")


def evaluate_due_slots(
    now_ist: dt.datetime,
    fired_by_date: dict[str, list[str]],
) -> tuple[list[str], bool]:
    """
    Pure scheduling evaluator: returns (due_slot_ids, is_holiday_weekday).
    Uses catch-up windows so a 10s poll or brief restart never skips a scheduled slot.
    """
    dstr = now_ist.strftime("%Y-%m-%d")
    if now_ist.weekday() >= 5:
        return [], False
    if not is_nse_trading_day(dstr):
        return [], True
    hhmm = now_ist.strftime("%H:%M")
    already = set(fired_by_date.get(dstr, []))
    due = [
        slot_id
        for slot_id, start_hm, end_hm in SCHEDULE_WINDOWS
        if start_hm <= hhmm <= end_hm and slot_id not in already
    ]
    return due, False


def run_broker_subprocess(args: list[str], timeout_seconds: int = 480) -> tuple[bool, str]:
    """
    Execute a virtual-broker cycle in a short-lived subprocess so the 5M-row NSE Bhavcopy
    pandas DataFrame is immediately returned to the OS on exit (keeps VPS idle RAM ~30 MB!).
    """
    cmd = [sys.executable, "-m", "src.apex_india_virtual_broker", *args]
    try:
        res = subprocess.run(cmd, cwd=str(REPO), capture_output=True, text=True, timeout=timeout_seconds)
        if res.returncode == 0:
            return True, (res.stdout or "").strip()[-400:]
        err = (res.stderr or res.stdout or f"exit code {res.returncode}").strip()
        return False, err[-400:]
    except Exception as e:
        return False, str(e)[:300]


def poll_telegram_updates(bot_token: str, offset: int | None) -> tuple[list[dict[str, Any]], int | None]:
    params = {"timeout": 10}
    if offset is not None:
        params["offset"] = offset
    url = f"https://api.telegram.org/bot{bot_token}/getUpdates?" + urllib.parse.urlencode(params)
    try:
        with urllib.request.urlopen(urllib.request.Request(url), timeout=15) as resp:
            j = json.loads(resp.read().decode("utf-8"))
        if not j.get("ok"):
            return [], offset
        updates = j.get("result", [])
        next_off = (updates[-1]["update_id"] + 1) if updates else offset
        return updates, next_off
    except Exception:
        return [], offset


def handle_telegram_message(text: str) -> None:
    raw = text.strip()
    low = raw.lower()

    # 1. Smart auto-detection: full URL, iOS/Android double-encoded error URL, /token, or bare 32-char token
    tok = extract_kite_request_token(raw)
    if tok or low.startswith("/token"):
        res = exchange_kite_request_token(tok or raw)
        if res.get("ok"):
            ks = check_kite_status()
            ltp_str = f" (`NIFTY 50: ₹{ks.get('nifty50_ltp')}`)" if ks.get("connected") else ""
            send_telegram_alert(
                f"*Kite Connected Automatically!*{ltp_str}\n"
                f"Live quotes & Pod 3 (`15:20 -> 09:20 IST`) are now active on your Oracle Virtual Trading Platform."
            )
        else:
            send_telegram_alert(
                f"*Kite Token Exchange Failed:* `{res.get('error')}`\n"
                f"Tap `/login` to generate a fresh link and paste the redirect URL again."
            )
        return

    # 2. On-demand /login link
    if low.startswith("/login"):
        url = get_kite_login_url()
        send_telegram_alert(
            f"*Zerodha Kite Connect Login*\n"
            f"1. Tap to log in: {url}\n"
            f"2. Copy the entire redirect URL and paste it right back here."
        )
        return

    # 3. On-demand /status snapshot
    if low.startswith("/status"):
        state = load_broker_state(VP_STATE_PATH)
        ks = check_kite_status()
        watch = set(["NIFTY50", "GOLDBEES", "JUNIORBEES", "NIFTYBEES", "BANKBEES", "LIQUIDCASE"])
        for tr in state["tracks"].values():
            watch.update(tr["positions"].keys())
        ltps = fetch_kite_ltps(sorted(watch)) if ks.get("connected") else {}
        as_of = state.get("last_bhavcopy_date") or dt.datetime.now(IST).strftime("%Y-%m-%d")
        v4 = compute_track_valuation(state["tracks"]["V4_4POD"], ltps, as_of)
        v3 = compute_track_valuation(state["tracks"]["V3_FROZEN"], ltps, as_of)
        extra_lines: list[str] = []
        for tk_key, tk_lbl in (
            ("APEX_LTCG_15", "#1 APEX-LTCG-15 (0×)"),
            ("V5A_CORE", "#2 V5A Core (0× Arb)"),
            ("PASSIVE_80_20", "Passive 80/20 B&H"),
        ):
            if tk_key in state["tracks"]:
                val = compute_track_valuation(state["tracks"][tk_key], ltps, as_of)
                extra_lines.append(f"*{tk_lbl}:* `₹{val['nav_inr']:,.0f}` (`{val['total_return_pct']:+.2f}%`)")
        extra_block = ("\n" + "\n".join(extra_lines)) if extra_lines else ""
        k_txt = f"LIVE (`NIFTY {ks.get('nifty50_ltp')}`)" if ks.get("connected") else "EXPIRED (send `/login`)"
        send_telegram_alert(
            f"*APEX-INDIA LIVE STATUS* (`{as_of}`)\n"
            f"Kite API: {k_txt}{extra_block}\n\n"
            f"*4-Pod v4.0:* `₹{v4['nav_inr']:,.0f}` (`{v4['total_return_pct']:+.2f}%`)\n"
            f"  • Settled Cash: `₹{v4['free_cash_inr']:,.0f}` | T+1 Unsettled: `₹{v4['unsettled_cash_inr']:,.0f}`\n"
            f"  • Blocked MTF: `₹{v4['blocked_mtf_margin_inr']:,.0f}`\n"
            f"  • Holdings ({len(v4['holdings'])}): "
            + ", ".join(f"{h['symbol']}({h['qty']})" for h in v4["holdings"][:10])
            + f"\n\n*Frozen v3.0:* `₹{v3['nav_inr']:,.0f}` (`{v3['total_return_pct']:+.2f}%`)"
        )
        return

    # 3b. On-demand /radar Special-Situations scan
    if low.startswith("/radar"):
        res = run_special_situations_scan(send_telegram=True)
        if res["new_alerts_sent"] == 0:
            send_telegram_alert(
                f"*Special-Situations Radar* (`{res['date']}`)\n"
                f"Scanned `{res['records_scanned']}` NSE corporate notices — `0` new qualifying Tender Buyback or Demerger alerts."
            )
        return

    # 4. On-demand /dashboard 1-tap 5-min single-use login link for phone / remote browser
    if low.startswith("/dashboard"):
        sec = load_external_secrets(DEFAULT_EXTERNAL_SECRETS)
        pub_url = (sec.get("DASHBOARD_PUBLIC_URL") or "").strip().rstrip("/")
        tok = create_signed_magic_token(DEFAULT_EXTERNAL_SECRETS)
        if not pub_url or not tok:
            send_telegram_alert(
                "Dashboard remote login is not configured yet.\n"
                "Run on your server: python3 -m src.apex_india_dashboard --set-password --public-url https://<your-domain>"
            )
            return
        magic_url = f"{pub_url}/auth/magic?token={urllib.parse.quote(tok, safe='')}"
        send_telegram_alert(
            f"APEX-INDIA Live Paper Dashboard (5-min single-use link):\n{magic_url}\n\n"
            f"Or open {pub_url}/login on any browser and sign in with your username & password."
        )


def _execute_slot(slot_id: str, dstr: str) -> None:
    if slot_id == "06:05":
        from src.notification_prefs import load_notification_prefs

        prefs = load_notification_prefs()
        any_strat = any(bool(v) for v in (prefs.get("strategies") or {}).values())
        if any_strat and (prefs.get("events") or {}).get("critical_deadlines", True):
            url = get_kite_login_url()
            res = send_telegram_alert(
                f"*MaghaWon · Zerodha API Reset* (`{dstr} 06:05 IST`)\n"
                f"Zerodha daily token reset is complete.\n"
                f"1. Tap to log in: {url}\n"
                f"2. Paste the redirect URL right back here to connect for today's session."
            )
            if isinstance(res, dict) and not res.get("ok"):
                log_operational_event(
                    "TELEGRAM_AUTH_REMINDER_FAILED",
                    {"date": dstr, "slot": "06:05", "error": str(res.get("error", ""))[:200]},
                    severity="ERROR",
                    events_path=VP_EVENTS_PATH,
                )
        log_operational_event("DAEMON_TOKEN_RESET_AUTH_REMINDER", {"date": dstr}, events_path=VP_EVENTS_PATH)
        return

    if slot_id == "08:45":
        # 1. Fire deduplicated Dual Demat lifecycle alerts (T-4 Arb MF redeem, T-1 buy, Ex-Date, Mar 31 FY, Advance Tax)
        try:
            from src.dual_demat_2d import check_dual_demat_lifecycle_alerts
            from src.notification_prefs import should_notify

            if should_notify("DUAL_2D", "critical_deadlines"):
                for alert in check_dual_demat_lifecycle_alerts(dt.date.fromisoformat(dstr)):
                    send_telegram_alert(alert["message"])
                    log_operational_event(
                        "DUAL_DEMAT_LIFECYCLE_ALERT",
                        {"date": dstr, "key": alert["key"], "title": alert["title"]},
                        events_path=VP_EVENTS_PATH,
                    )
        except Exception as exc:
            log_operational_event(
                "DAEMON_0845_LIFECYCLE_ALERT_ERROR",
                {"date": dstr, "error": str(exc)[:200]},
                severity="WARNING",
                events_path=VP_EVENTS_PATH,
            )

        ks = check_kite_status()
        if ks.get("connected"):
            log_operational_event("DAEMON_0845_AUTH_OK", {"date": dstr}, events_path=VP_EVENTS_PATH)
            return
        from src.notification_prefs import load_notification_prefs

        prefs = load_notification_prefs()
        any_strat = any(bool(v) for v in (prefs.get("strategies") or {}).values())
        if any_strat and (prefs.get("events") or {}).get("critical_deadlines", True):
            url = get_kite_login_url()
            res = send_telegram_alert(
                f"*MaghaWon · Pre-Open Auth Reminder* (`{dstr} 08:45 IST`)\n"
                f"Kite is still disconnected before 09:15 IST open.\n"
                f"1. Tap to log in: {url}\n"
                f"2. Paste the redirect URL right back here."
            )
            if isinstance(res, dict) and not res.get("ok"):
                log_operational_event(
                    "TELEGRAM_AUTH_REMINDER_FAILED",
                    {"date": dstr, "slot": "08:45", "error": str(res.get("error", ""))[:200]},
                    severity="ERROR",
                    events_path=VP_EVENTS_PATH,
                )
        log_operational_event("DAEMON_MORNING_AUTH_REMINDER", {"date": dstr}, events_path=VP_EVENTS_PATH)
        return

    if slot_id == "09:15":
        # If any track holds an overnight Pod 3 MTF position, defer morning_open until immediately after
        # 09:20 pod3_exit so blocked_mtf_margin_inr is released BEFORE Pod 1 buys execute!
        st_cur = load_broker_state()
        has_open_p3 = any(t.get("pod3_overnight") is not None for t in st_cur.get("tracks", {}).values())
        if has_open_p3:
            log_operational_event("DAEMON_0915_DEFERRED_FOR_POD3_EXIT", {"date": dstr}, events_path=VP_EVENTS_PATH)
            return
        ok, out = run_broker_subprocess(["--cycle-mode", "morning_open", "--send-telegram", "--execution-date", dstr])
        if not ok:
            log_operational_event("DAEMON_0915_ERROR", {"date": dstr, "error": out}, severity="ERROR", events_path=VP_EVENTS_PATH)
            raise RuntimeError(f"09:15 morning_open failed: {out[:200]}")
        return

    if slot_id == "09:20":
        st_pre = load_broker_state()
        had_open_p3 = any(t.get("pod3_overnight") is not None for t in st_pre.get("tracks", {}).values())
        ok, out = run_broker_subprocess(["--cycle-mode", "pod3_exit", "--execution-date", dstr])
        if ok:
            try:
                from src.notification_prefs import should_notify

                j = json.loads(out.splitlines()[-1])
                if int(j.get("fills_count", 0)) > 0 and (
                    should_notify("V4_4POD", "order_fills")
                    or should_notify("V3_FROZEN", "order_fills")
                    or should_notify("DUAL_2D", "critical_deadlines")
                ):
                    send_telegram_alert(
                        f"*APEX-INDIA 09:20 IST Pod 3 Exit* (`{dstr}`)\n"
                        f"Closed `{j['fills_count']}` overnight MTF leg(s) at live 09:20 LTP."
                    )
            except Exception:
                pass
            if had_open_p3:
                ok_m, out_m = run_broker_subprocess(["--cycle-mode", "morning_open", "--send-telegram", "--execution-date", dstr])
                if not ok_m:
                    log_operational_event("DAEMON_0921_MORNING_OPEN_ERROR", {"date": dstr, "error": out_m}, severity="ERROR", events_path=VP_EVENTS_PATH)
                    raise RuntimeError(f"09:21 post-pod3 morning_open failed: {out_m[:200]}")
        else:
            log_operational_event("DAEMON_0920_ERROR", {"date": dstr, "error": out}, severity="ERROR", events_path=VP_EVENTS_PATH)
            raise RuntimeError(f"09:20 pod3_exit failed: {out[:200]}")
        return

    if slot_id == "15:20":
        ok, out = run_broker_subprocess(
            ["--cycle-mode", "intraday_close", "--evaluate-pod3", "--send-telegram", "--execution-date", dstr]
        )
        if not ok:
            log_operational_event("DAEMON_1520_ERROR", {"date": dstr, "error": out}, severity="ERROR", events_path=VP_EVENTS_PATH)
            raise RuntimeError(f"15:20 intraday_close failed: {out[:200]}")
        return

    if slot_id == "19:00":
        ok, out = run_broker_subprocess(
            ["--cycle-mode", "eod_sync", "--refresh-nse", "--send-telegram", "--execution-date", dstr],
            timeout_seconds=420,
        )
        if not ok:
            log_operational_event("DAEMON_1900_ERROR", {"date": dstr, "error": out}, severity="ERROR", events_path=VP_EVENTS_PATH)
            raise RuntimeError(f"19:00 eod_sync failed: {out[:200]}")
        else:
            # Off-box WORM-like backup of paper state, SHA-256 blotters & organized YYYY-MM daily snapshot to GitHub
            try:
                from src.apex_india_virtual_broker import VP_BLOTTER_V3_PATH, VP_BLOTTER_V4_PATH, verify_blotter

                ym = dstr[:7]
                snap_dir = VP_DIR / "daily_snapshots" / ym
                snap_dir.mkdir(parents=True, exist_ok=True)
                snap_file = snap_dir / f"{dstr}_eod_snapshot.json"
                st_obj = load_broker_state(VP_STATE_PATH)
                snap_payload = {
                    "date": dstr,
                    "mode": MODE,
                    "last_bhavcopy_date": st_obj.get("last_bhavcopy_date"),
                    "blotter_v4_verification": verify_blotter(VP_BLOTTER_V4_PATH),
                    "blotter_v3_verification": verify_blotter(VP_BLOTTER_V3_PATH),
                    "v4_nav_inr": compute_track_valuation(st_obj["tracks"]["V4_4POD"], {}, dstr)["nav_inr"],
                    "v3_nav_inr": compute_track_valuation(st_obj["tracks"]["V3_FROZEN"], {}, dstr)["nav_inr"],
                    "track_navs_inr": {
                        tk: compute_track_valuation(tv, {}, dstr)["nav_inr"]
                        for tk, tv in (st_obj.get("tracks") or {}).items()
                    },
                }
                _atomic_write_text(snap_file, json.dumps(snap_payload, indent=2, sort_keys=True) + "\n")

                import shutil as _shutil

                repo_vp = REPO / "results" / "virtual_platform"
                rel_names = [
                    "virtual_broker_state.json",
                    "virtual_blotter_v3.jsonl",
                    "virtual_blotter_v4.jsonl",
                    "virtual_blotter_apex_ltcg_15.jsonl",
                    "virtual_blotter_v5a_core.jsonl",
                    "virtual_blotter_passive_80_20.jsonl",
                    "virtual_nav_history.jsonl",
                    "dual_demat_2d_state.json",
                    "notification_prefs.json",
                    f"daily_snapshots/{ym}/{dstr}_eod_snapshot.json",
                ]
                vp_files = []
                for rel in rel_names:
                    src_f = VP_DIR / rel
                    dst_f = repo_vp / rel
                    if src_f.exists():
                        if src_f.resolve() != dst_f.resolve():
                            dst_f.parent.mkdir(parents=True, exist_ok=True)
                            _shutil.copy2(src_f, dst_f)
                        vp_files.append(f"results/virtual_platform/{rel}")
                subprocess.run(["git", "add", *vp_files], cwd=str(REPO), capture_output=True, text=True, timeout=30)
                st = subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=str(REPO), timeout=15)
                if st.returncode != 0:
                    subprocess.run(
                        ["git", "commit", "-m", f"EOD paper state & SHA-256 blotter snapshot ({dstr})"],
                        cwd=str(REPO),
                        capture_output=True,
                        text=True,
                        timeout=30,
                    )
                    push = subprocess.run(["git", "push", "origin", "main"], cwd=str(REPO), capture_output=True, text=True, timeout=60)
                    if push.returncode == 0:
                        log_operational_event("EOD_GITHUB_BACKUP_OK", {"date": dstr, "snapshot": str(snap_file.name)}, severity="INFO", events_path=VP_EVENTS_PATH)
                    else:
                        log_operational_event("EOD_GITHUB_BACKUP_FAIL", {"date": dstr, "error": (push.stderr or "")[-200:]}, severity="WARNING", events_path=VP_EVENTS_PATH)
            except Exception as e:
                log_operational_event("EOD_GITHUB_BACKUP_ERROR", {"date": dstr, "error": str(e)[:200]}, severity="WARNING", events_path=VP_EVENTS_PATH)
        return

    if slot_id == "14:30":
        try:
            from src.notification_prefs import should_notify

            scan_asba_ipo_radar(send_telegram=should_notify("DUAL_2D", "buyback_alerts"))
        except Exception as e:
            log_operational_event("DAEMON_1430_IPO_RADAR_ERROR", {"date": dstr, "error": str(e)[:200]}, severity="WARNING", events_path=VP_EVENTS_PATH)
        return

    if slot_id == "19:10":
        try:
            from src.notification_prefs import should_notify

            run_special_situations_scan(send_telegram=should_notify("DUAL_2D", "buyback_alerts"))
        except Exception as e:
            log_operational_event("DAEMON_1910_RADAR_ERROR", {"date": dstr, "error": str(e)[:200]}, severity="WARNING", events_path=VP_EVENTS_PATH)
        return

    if slot_id == "19:20":
        try:
            collect_daily_pit_snapshots()
        except Exception as e:
            log_operational_event("DAEMON_1920_PIT_ERROR", {"date": dstr, "error": str(e)[:200]}, severity="WARNING", events_path=VP_EVENTS_PATH)
        return


def main() -> None:
    print(f"[APEX-DAEMON] Started in {MODE} (subprocess-isolated scheduler + Telegram listener)", flush=True)
    fired = load_fired_state(SCHEDULE_STATE_PATH)
    sec = load_external_secrets(DEFAULT_EXTERNAL_SECRETS)
    bot_token = sec.get("TELEGRAM_BOT_TOKEN", "")
    auth_chat_id = str(sec.get("TELEGRAM_AUTHORIZED_CHAT_ID", "")).strip()

    # Flush old pending updates at startup so stale tokens aren't re-processed
    offset: int | None = None
    if bot_token:
        _, offset = poll_telegram_updates(bot_token, None)

    slot_attempts: dict[tuple[str, str], int] = {}
    max_slot_retries = 2

    while True:
        now = dt.datetime.now(IST)
        dstr = now.strftime("%Y-%m-%d")

        due_slots, is_holiday = evaluate_due_slots(now, fired)
        if is_holiday and "HOLIDAY_LOGGED" not in fired.get(dstr, []):
            fired.setdefault(dstr, []).append("HOLIDAY_LOGGED")
            save_fired_state(fired, SCHEDULE_STATE_PATH)
            log_operational_event("MARKET_HOLIDAY_SKIP", {"date": dstr}, severity="INFO", events_path=VP_EVENTS_PATH)
        else:
            for slot_id in due_slots:
                key = (dstr, slot_id)
                attempt = slot_attempts.get(key, 0) + 1
                slot_attempts[key] = attempt
                try:
                    _execute_slot(slot_id, dstr)
                    fired.setdefault(dstr, []).append(slot_id)
                    save_fired_state(fired, SCHEDULE_STATE_PATH)
                except Exception as exc:
                    log_operational_event(
                        "DAEMON_SLOT_EXECUTION_FAILED",
                        {"date": dstr, "slot": slot_id, "attempt": attempt, "error": str(exc)[:250]},
                        severity="ERROR",
                        events_path=VP_EVENTS_PATH,
                    )
                    if attempt >= max_slot_retries:
                        fired.setdefault(dstr, []).append(slot_id)
                        save_fired_state(fired, SCHEDULE_STATE_PATH)
                        send_telegram_alert(
                            f"*APEX-INDIA Daemon Slot Failed* (`{dstr} {slot_id} IST`)\n"
                            f"Failed after `{attempt}` attempts: `{str(exc)[:200]}`"
                        )

        # Poll Telegram for incoming redirect URL / /login / /status / /dashboard (10s long-poll)
        if bot_token and auth_chat_id:
            updates, offset = poll_telegram_updates(bot_token, offset)
            for upd in updates:
                msg = upd.get("message") or {}
                chat_id = str((msg.get("chat") or {}).get("id", "")).strip()
                txt = msg.get("text") or ""
                if chat_id == auth_chat_id and txt:
                    try:
                        handle_telegram_message(txt)
                    except Exception as tg_exc:
                        log_operational_event(
                            "TELEGRAM_HANDLER_ERROR",
                            {"error": str(tg_exc)[:250]},
                            severity="ERROR",
                            events_path=VP_EVENTS_PATH,
                        )
        else:
            time.sleep(15)


if __name__ == "__main__":
    main()
