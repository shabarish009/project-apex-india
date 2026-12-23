"""
Project APEX-India — 24/7 Continuous Prospective Shadow Daemon & Interactive Telegram Auth Listener.

Strictly PAPER_SHADOW_ONLY_ZERO_LIVE_ORDERS.
Runs continuously on Oracle Cloud VM (systemd) and executes:
  - 08:45 IST (Mon–Fri) : Sends daily 1-click Zerodha Kite Connect login URL to Telegram.
  - 09:20 IST (Mon–Fri) : Exits any active overnight Pod 3 MTF legs at live 09:20 LTP.
  - 15:20 IST (Mon–Fri) : Evaluates Frozen Pod 3 (IND_ON_RIP) + Pod 2/Pod 4 VWAP & sends Daily Briefing.
  - 19:00 IST (Mon–Fri) : Refreshes official NSE EQ & Index Bhavcopies and updates next-session targets.
  - Continuous Telegram Listener (authorized chat_id ONLY):
      * Paste the full Zerodha redirect URL (containing `request_token=...`) OR `/token <token>`:
        automatically exchanges it for today's live Kite access_token on Oracle VM and confirms!
      * `/login`     : sends the 1-click Kite login link immediately.
      * `/dashboard` : sends a 5-minute single-use signed login link for the live paper dashboard.
      * `/status`    : replies with live V4 & V3 virtual NAV, free cash, MTF status, and Kite status.
"""
from __future__ import annotations

import datetime as dt
import json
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
    VP_STATE_PATH,
    check_kite_status,
    compute_track_valuation,
    exchange_kite_request_token,
    extract_kite_request_token,
    fetch_kite_ltps,
    get_kite_login_url,
    load_broker_state,
    load_external_secrets,
    run_pod3_morning_exit_all,
    run_shadow_cycle,
    send_telegram_alert,
)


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
        k_txt = f"LIVE (`NIFTY {ks.get('nifty50_ltp')}`)" if ks.get("connected") else "EXPIRED (send `/login`)"
        send_telegram_alert(
            f"*APEX-INDIA LIVE STATUS* (`{as_of}`)\n"
            f"Kite API: {k_txt}\n\n"
            f"*4-Pod v4.0:* `₹{v4['nav_inr']:,.0f}` (`{v4['total_return_pct']:+.2f}%`)\n"
            f"  • Free Cash: `₹{v4['free_cash_inr']:,.0f}` | Blocked MTF: `₹{v4['blocked_mtf_margin_inr']:,.0f}`\n"
            f"  • Holdings ({len(v4['holdings'])}): "
            + ", ".join(f"{h['symbol']}({h['qty']})" for h in v4["holdings"][:10])
            + f"\n\n*Frozen v3.0:* `₹{v3['nav_inr']:,.0f}` (`{v3['total_return_pct']:+.2f}%`)"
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


def main() -> None:
    print(f"[APEX-DAEMON] Started in {MODE} (with Telegram URL auto-auth listener)")
    fired: set[tuple[str, str]] = set()
    sec = load_external_secrets(DEFAULT_EXTERNAL_SECRETS)
    bot_token = sec.get("TELEGRAM_BOT_TOKEN", "")
    auth_chat_id = str(sec.get("TELEGRAM_AUTHORIZED_CHAT_ID", "")).strip()

    # Flush old pending updates at startup so stale tokens aren't re-processed
    offset: int | None = None
    if bot_token:
        _, offset = poll_telegram_updates(bot_token, None)

    while True:
        now = dt.datetime.now(IST)
        dstr = now.strftime("%Y-%m-%d")
        hhmm = now.strftime("%H:%M")

        # 1. Scheduled Mon-Fri IST market events
        if now.weekday() < 5:
            if hhmm == "08:45" and (dstr, "08:45") not in fired:
                fired.add((dstr, "08:45"))
                url = get_kite_login_url()
                send_telegram_alert(
                    f"*APEX-INDIA Morning Auth* (`{dstr} 08:45 IST`)\n"
                    f"Zerodha daily token reset complete.\n"
                    f"1. Tap to log in: {url}\n"
                    f"2. Copy the entire redirect URL and paste it right back in this chat — Oracle will connect automatically!"
                )
            elif hhmm == "09:20" and (dstr, "09:20") not in fired:
                fired.add((dstr, "09:20"))
                try:
                    ex = run_pod3_morning_exit_all(exit_date=dstr)
                    if ex["fills_count"] > 0:
                        send_telegram_alert(
                            f"*APEX-INDIA 09:20 IST Pod 3 Exit* (`{dstr}`)\n"
                            f"Closed `{ex['fills_count']}` overnight MTF leg(s) at live 09:20 LTP."
                        )
                except Exception as e:
                    send_telegram_alert(f"*APEX-INDIA 09:20 IST Pod 3 Exit Error:* `{e}`")
            elif hhmm == "15:20" and (dstr, "15:20") not in fired:
                fired.add((dstr, "15:20"))
                try:
                    run_shadow_cycle(refresh_nse=False, evaluate_pod3=True, send_telegram=True, execution_date=dstr)
                except Exception as e:
                    send_telegram_alert(f"*APEX-INDIA 15:20 IST Error:* `{e}`")
            elif hhmm == "19:00" and (dstr, "19:00") not in fired:
                fired.add((dstr, "19:00"))
                try:
                    run_shadow_cycle(refresh_nse=True, evaluate_pod3=False, send_telegram=True, execution_date=dstr)
                except Exception as e:
                    send_telegram_alert(f"*APEX-INDIA 19:00 IST Bhavcopy Sync Error:* `{e}`")

        # 2. Poll Telegram for incoming redirect URL / /login / /status (10s long-poll)
        if bot_token and auth_chat_id:
            updates, offset = poll_telegram_updates(bot_token, offset)
            for upd in updates:
                msg = upd.get("message") or {}
                chat_id = str((msg.get("chat") or {}).get("id", "")).strip()
                txt = msg.get("text") or ""
                if chat_id == auth_chat_id and txt:
                    handle_telegram_message(txt)
        else:
            time.sleep(15)


if __name__ == "__main__":
    main()
