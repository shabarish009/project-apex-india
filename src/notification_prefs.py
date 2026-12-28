"""
Project APEX-India — Per-Strategy Notification Preferences Engine.

Stores user notification toggles in VP_DIR / "notification_prefs.json" so both
apex-india-daemon.service and apex-india-dashboard.service respect which
strategies and event types should send Telegram push alerts.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

from src.apex_india_virtual_broker import VP_DIR, _atomic_write_text

NOTIFICATION_PREFS_PATH = VP_DIR / "notification_prefs.json"

VALID_STRATEGIES = (
    "DUAL_2D",
    "APEX_LTCG_15",
    "V5A_CORE",
    "V4_4POD",
    "V3_FROZEN",
    "PASSIVE_80_20",
)

VALID_EVENTS = (
    "order_fills",
    "buyback_alerts",
    "critical_deadlines",
)


def default_notification_prefs() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "strategies": {
            "DUAL_2D": True,
            "APEX_LTCG_15": False,
            "V5A_CORE": False,
            "V4_4POD": False,
            "V3_FROZEN": False,
            "PASSIVE_80_20": False,
        },
        "events": {
            "order_fills": True,
            "buyback_alerts": True,
            "critical_deadlines": True,
        },
        "updated_utc": None,
    }


def load_notification_prefs(path: Path = NOTIFICATION_PREFS_PATH) -> dict[str, Any]:
    base = default_notification_prefs()
    if not path.exists():
        return base
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            if isinstance(raw.get("strategies"), dict):
                for k in VALID_STRATEGIES:
                    if k in raw["strategies"]:
                        base["strategies"][k] = bool(raw["strategies"][k])
            if isinstance(raw.get("events"), dict):
                for k in VALID_EVENTS:
                    if k in raw["events"]:
                        base["events"][k] = bool(raw["events"][k])
            if raw.get("updated_utc"):
                base["updated_utc"] = str(raw["updated_utc"])
    except Exception:
        pass
    return base


def save_notification_prefs(
    update: dict[str, Any],
    path: Path = NOTIFICATION_PREFS_PATH,
) -> dict[str, Any]:
    from src.dual_demat_2d import advisory_file_lock

    with advisory_file_lock(path):
        prefs = load_notification_prefs(path)
        if isinstance(update.get("strategies"), dict):
            for k in VALID_STRATEGIES:
                if k in update["strategies"]:
                    prefs["strategies"][k] = bool(update["strategies"][k])
        if isinstance(update.get("events"), dict):
            for k in VALID_EVENTS:
                if k in update["events"]:
                    prefs["events"][k] = bool(update["events"][k])
        prefs["updated_utc"] = dt.datetime.now(dt.timezone.utc).isoformat()
        _atomic_write_text(path, json.dumps(prefs, indent=2, sort_keys=True) + "\n")
        return prefs


def should_notify(
    strategy: str,
    event_type: str,
    path: Path = NOTIFICATION_PREFS_PATH,
) -> bool:
    """Return True iff both the strategy and event_type are enabled in user prefs."""
    prefs = load_notification_prefs(path)
    norm_strat = "DUAL_2D" if strategy == "DYNAMIC_2D" else strategy
    strat_ok = bool(prefs["strategies"].get(norm_strat, False))
    event_ok = bool(prefs["events"].get(event_type, True))
    return strat_ok and event_ok
