"""
Project APEX-India — 24/7 Continuous Prospective Shadow Daemon (Mon–Fri IST, Zero Live Orders).

Runs continuously in the background (Windows Task Scheduler or Linux systemd) and executes:
  - 08:45 IST : Sends daily 1-click Zerodha Kite Connect login URL to Telegram.
  - 15:20 IST : Evaluates Frozen Pod 3 (IND_ON_RIP) + Pod 2/Pod 4 clean VWAP & sends Daily Briefing.
  - 19:00 IST : Refreshes official NSE EQ & Index Bhavcopies and updates stateful next-session targets.
"""
from __future__ import annotations

import datetime as dt
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from src.apex_india_virtual_broker import (
    IST,
    MODE,
    get_kite_login_url,
    run_pod3_morning_exit_all,
    run_shadow_cycle,
    send_telegram_alert,
)


def main() -> None:
    print(f"[APEX-DAEMON] Started in {MODE}")
    fired: set[tuple[str, str]] = set()
    while True:
        now = dt.datetime.now(IST)
        dstr = now.strftime("%Y-%m-%d")
        hhmm = now.strftime("%H:%M")

        if now.weekday() < 5:  # Mon-Fri
            if hhmm == "08:45" and (dstr, "08:45") not in fired:
                fired.add((dstr, "08:45"))
                url = get_kite_login_url()
                send_telegram_alert(
                    f"*APEX-INDIA Morning Auth* (`{dstr} 08:45 IST`)\n"
                    f"Tap to refresh today's read-only Kite session:\n{url}\n"
                    f"Then paste your `request_token` in the Virtual Terminal (`http://127.0.0.1:8501`)."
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
                    run_shadow_cycle(refresh_nse=False, evaluate_pod3=True, send_telegram=True)
                except Exception as e:
                    send_telegram_alert(f"*APEX-INDIA 15:20 IST Error:* `{e}`")
            elif hhmm == "19:00" and (dstr, "19:00") not in fired:
                fired.add((dstr, "19:00"))
                try:
                    run_shadow_cycle(refresh_nse=True, evaluate_pod3=False, send_telegram=True)
                except Exception as e:
                    send_telegram_alert(f"*APEX-INDIA 19:00 IST Bhavcopy Sync Error:* `{e}`")
        time.sleep(20)


if __name__ == "__main__":
    main()
