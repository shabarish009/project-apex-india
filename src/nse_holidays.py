"""
Project APEX-India — Official NSE Equity Market Trading Holiday Calendar (2025–2027).

Used by:
  1. `src/apex_india_3l_shadow.py` (`_is_in_sip_window`) so live Pod 2 [T-2, T+5] matches
     the exact NSE trading-day calendar even when a month ends or starts on an NSE holiday.
  2. `src/apex_india_daemon.py` so scheduled market slots (09:15, 09:20, 15:20, 19:00 IST)
     cleanly skip NSE holidays and log a `MARKET_HOLIDAY_SKIP` operational event instead of
     recording phantom holiday cycles.

Supports optional external JSON override (`APEX_NSE_HOLIDAYS_PATH` or
`results/virtual_platform/nse_holidays_override.json`) for future years (2028+) without code edits.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import pandas as pd

# Official NSE CM (Equity) full-day trading holidays (Mon–Fri)
NSE_HOLIDAYS_ISO: frozenset[str] = frozenset(
    {
        # 2025
        "2025-02-26",  # Mahashivratri
        "2025-03-14",  # Holi
        "2025-03-31",  # Id-Ul-Fitr (Ramzan Eid)
        "2025-04-10",  # Shri Mahavir Jayanti
        "2025-04-14",  # Dr. Baba Saheb Ambedkar Jayanti
        "2025-04-18",  # Good Friday
        "2025-05-01",  # Maharashtra Day
        "2025-08-15",  # Independence Day
        "2025-08-27",  # Ganesh Chaturthi
        "2025-10-02",  # Mahatma Gandhi Jayanti / Dussehra
        "2025-10-21",  # Diwali Laxmi Pujan
        "2025-10-22",  # Diwali Balipratipada
        "2025-11-05",  # Prakash Gurpurb Sri Guru Nanak Dev
        "2025-12-25",  # Christmas
        # 2026
        "2026-01-26",  # Republic Day
        "2026-03-03",  # Holi
        "2026-03-26",  # Shri Ram Navami
        "2026-03-31",  # Shri Mahavir Jayanti
        "2026-04-03",  # Good Friday
        "2026-04-14",  # Dr. Baba Saheb Ambedkar Jayanti
        "2026-05-01",  # Maharashtra Day
        "2026-05-28",  # Bakri Id
        "2026-06-26",  # Muharram
        "2026-09-14",  # Ganesh Chaturthi
        "2026-10-02",  # Mahatma Gandhi Jayanti
        "2026-10-20",  # Dussehra
        "2026-11-10",  # Diwali Balipratipada
        "2026-11-24",  # Prakash Gurpurb Sri Guru Nanak Dev
        "2026-12-25",  # Christmas
        # 2027 (NSE CM fixed + lunar weekday holidays; overrideable via nse_holidays_override.json)
        "2027-01-26",  # Republic Day
        "2027-03-06",  # Mahashivratri (Sat)
        "2027-03-10",  # Id-Ul-Fitr (Ramzan Id)
        "2027-03-22",  # Holi
        "2027-03-26",  # Good Friday
        "2027-04-14",  # Dr. Baba Saheb Ambedkar Jayanti
        "2027-04-15",  # Shri Ram Navami
        "2027-04-19",  # Shri Mahavir Jayanti
        "2027-05-01",  # Maharashtra Day (Sat)
        "2027-05-17",  # Bakri Id
        "2027-06-15",  # Muharram
        "2027-08-15",  # Independence Day (Sun)
        "2027-09-04",  # Ganesh Chaturthi (Sat)
        "2027-10-02",  # Mahatma Gandhi Jayanti (Sat)
        "2027-10-11",  # Dussehra
        "2027-10-29",  # Diwali Laxmi Pujan
        "2027-10-30",  # Diwali Balipratipada (Sat)
        "2027-11-15",  # Prakash Gurpurb Sri Guru Nanak Dev
        "2027-12-25",  # Christmas (Sat)
    }
)


def get_nse_holidays(override_path: Path | None = None) -> frozenset[pd.Timestamp]:
    """Return all known NSE trading holidays as normalized pandas Timestamps."""
    raw = set(NSE_HOLIDAYS_ISO)
    env_p = os.environ.get("APEX_NSE_HOLIDAYS_PATH", "").strip()
    default_ov = Path(__file__).resolve().parent.parent / "results" / "virtual_platform" / "nse_holidays_override.json"
    path = override_path or (Path(env_p) if env_p else default_ov)
    if path and path.exists():
        try:
            extra = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(extra, list):
                raw.update(str(x).strip() for x in extra if x)
        except Exception:
            pass
    return frozenset(pd.Timestamp(d).normalize() for d in raw)


def is_nse_trading_day(dt: pd.Timestamp | str, override_path: Path | None = None) -> bool:
    """Return True iff `dt` is a Mon–Fri weekday and NOT an NSE market holiday."""
    ts = pd.Timestamp(dt).normalize()
    if ts.weekday() >= 5:
        return False
    return ts not in get_nse_holidays(override_path=override_path)


def next_nse_trading_day(dt: pd.Timestamp | str, override_path: Path | None = None) -> pd.Timestamp:
    """Return the next NSE trading day strictly after `dt` (skipping weekends & NSE holidays)."""
    holidays = get_nse_holidays(override_path=override_path)
    nxt = pd.Timestamp(dt).normalize() + pd.Timedelta(days=1)
    while nxt.weekday() >= 5 or nxt in holidays:
        nxt += pd.Timedelta(days=1)
    return nxt
