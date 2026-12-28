"""
Project APEX-India — Zero-Cost Point-in-Time (PIT) Institutional Data Collector.

Snapshots official NSE public regulatory disclosures on the exact day they are published
into immutable, SHA-256 stamped append-only JSONL archives under `VP_DIR / "pit_archive"`:
  1. SEBI PIT Insider Trading (`nse_pit_insider`)
  2. SEBI SAST Substantial Acquisition / Takeover Reg 29 (`nse_sast_reg29`)
  3. NSE Corporate Actions — Demergers, Buybacks, Splits (`nse_corp_actions`)

Strictly read-only, fails closed cleanly on HTTP/network errors, zero lookahead bias.
Designed to accumulate a survivorship-free, unrestated Indian institutional dataset over
6-24 months for Stage-2 orthogonal strategies.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import urllib.request
from pathlib import Path
from typing import Any

from src.apex_india_virtual_broker import IST, VP_DIR, VP_EVENTS_PATH, log_operational_event

PIT_ARCHIVE_DIR = VP_DIR / "pit_archive"

NSE_HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/126.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nseindia.com/",
}

PIT_FEEDS: dict[str, str] = {
    "nse_pit_insider": "https://www.nseindia.com/api/corporates-pit?index=equities",
    "nse_sast_reg29": "https://www.nseindia.com/api/corporate-sast-reg29?index=equities",
    "nse_corp_actions": "https://www.nseindia.com/api/corporates-corporateActions?index=equities",
}


def _fetch_nse_feed(url: str, timeout: int = 12) -> tuple[list[dict[str, Any]], str]:
    """Fetch an official NSE JSON feed with cookie warm-up; returns (rows, status)."""
    try:
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor())
        try:
            home_req = urllib.request.Request("https://www.nseindia.com/", headers=NSE_HEADERS)
            with opener.open(home_req, timeout=8):
                pass
        except Exception:
            pass
        req = urllib.request.Request(url, headers=NSE_HEADERS)
        with opener.open(req, timeout=timeout) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
        if isinstance(raw, list):
            return ([r for r in raw if isinstance(r, dict)], "OK")
        if isinstance(raw, dict):
            for key in ("data", "rows", "records"):
                val = raw.get(key)
                if isinstance(val, list):
                    return ([r for r in val if isinstance(r, dict)], "OK")
        return ([], "OK_EMPTY")
    except Exception as exc:
        return ([], f"ERROR:{type(exc).__name__}")


def collect_daily_pit_snapshots(
    *,
    archive_dir: Path = PIT_ARCHIVE_DIR,
    events_path: Path = VP_EVENTS_PATH,
    feeds_override: dict[str, list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """
    Collect and archive today's immutable Point-in-Time regulatory snapshots.
    Each feed writes a single SHA-256 stamped JSON line to `<archive_dir>/<feed>_YYYY-MM.jsonl`.
    Deduplicates same-day OK snapshots and tags WAF/timeout errors without poisoning the archive.
    """
    now_ist = dt.datetime.now(IST)
    now_utc = dt.datetime.now(dt.timezone.utc)
    dstr = now_ist.strftime("%Y-%m-%d")
    ym = now_ist.strftime("%Y-%m")
    observed_ist = now_ist.strftime("%Y-%m-%d %H:%M:%S IST")
    retrieved_utc = now_utc.strftime("%Y-%m-%dT%H:%M:%SZ")

    archive_dir.mkdir(parents=True, exist_ok=True)
    counts: dict[str, int] = {}
    hashes: dict[str, str] = {}
    statuses: dict[str, str] = {}

    for feed_name, url in PIT_FEEDS.items():
        if feeds_override is not None:
            rows = list(feeds_override.get(feed_name, []))
            status = "OK"
        else:
            rows, status = _fetch_nse_feed(url)

        payload_bytes = json.dumps(rows, sort_keys=True, separators=(",", ":")).encode("utf-8")
        digest = hashlib.sha256(payload_bytes).hexdigest()
        counts[feed_name] = len(rows)
        hashes[feed_name] = digest
        statuses[feed_name] = status

        out_file = archive_dir / f"{feed_name}_{ym}.jsonl"
        already_ok_today = False
        if out_file.exists():
            try:
                for ln in out_file.read_text(encoding="utf-8").splitlines():
                    if not ln.strip():
                        continue
                    rec = json.loads(ln)
                    if rec.get("date") == dstr and str(rec.get("fetch_status", "OK")).startswith("OK"):
                        already_ok_today = True
                        break
            except Exception:
                pass
        if already_ok_today or status.startswith("ERROR:"):
            continue

        entry = {
            "date": dstr,
            "feed": feed_name,
            "fetch_status": status,
            "observed_as_of_ist": observed_ist,
            "retrieved_utc": retrieved_utc,
            "record_count": len(rows),
            "sha256": digest,
            "records": rows,
        }
        with out_file.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, sort_keys=True) + "\n")

    total_records = sum(counts.values())
    summary = {
        "date": dstr,
        "observed_as_of_ist": observed_ist,
        "retrieved_utc": retrieved_utc,
        "counts": counts,
        "hashes": hashes,
        "statuses": statuses,
        "total_records": total_records,
    }
    log_operational_event(
        "PIT_DATA_COLLECTION_OK" if total_records > 0 else "PIT_DATA_COLLECTION_EMPTY",
        {"date": dstr, "counts": counts, "total_records": total_records},
        severity="INFO" if total_records > 0 else "WARNING",
        events_path=events_path,
    )
    return summary


if __name__ == "__main__":
    print(json.dumps(collect_daily_pit_snapshots(), indent=2))
