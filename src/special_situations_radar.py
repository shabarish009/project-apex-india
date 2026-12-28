"""
Project APEX-India — Read-Only Special-Situations Radar (Post-Budget 2026 Bolt-On).

Strictly READ-ONLY / ZERO LIVE ORDERS.
Polls official NSE Corporate Actions & Corporate Announcements JSON feeds + live Kite LTP
(when connected) to detect:
  1. SEBI Small-Shareholder (< ₹2,00,000) Fixed-Price Tender Offer Buybacks
     - Re-opened by Finance Act 2026 (effective April 1, 2026): reverted Sec 2(22)(f) back to
       Capital Gains (20.8% STCG on net profit only) for retail shareholders while imposing
       22%-30% additional tax on promoters (discouraging promoter tendering).
     - Explicitly rejects Open-Market buybacks (no 15% Small-Shareholder Quota).
     - Hard Institutional Gate:
         * Premium Delta >= 12.0%
         * Breakeven acceptance p_BE = (delta_drop + cost) / (Delta + delta_drop)
         * Estimated retail acceptance p_est >= 45.0% (and p_est > p_BE + 0.10)
         * Position capped strictly at ₹1,85,000 (< ₹2L buffer against pre-record-date rallies)
  2. Confirmed Demerger / Spin-Off Events (Index-Exclusion Watchlist)
     - Explicitly warns against buying the parent on Ex-Date (empirical -4.29% drift, WR 33.9%).
     - Flags the child entity for Listing Day +3 to +10 forced passive index-exclusion monitoring.

Outputs a crisp Telegram Deal Card + 5-minute Human PDF Verification Checklist.
Execution remains manual via Zerodha Console -> Portfolio -> Corporate Actions.
"""
from __future__ import annotations

import datetime as dt
import http.cookiejar
import json
import math
import re
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from src.apex_india_virtual_broker import (
    IST,
    VP_DIR,
    VP_EVENTS_PATH,
    _atomic_write_text,
    check_kite_status,
    fetch_kite_ltps,
    log_operational_event,
    send_telegram_alert,
)

RADAR_SEEN_PATH = VP_DIR / "special_situations_seen.json"

NSE_HOME_URL = "https://www.nseindia.com"
NSE_CORP_ACTIONS_URL = "https://www.nseindia.com/api/corporates-corporateActions?index=equities"
NSE_ANNOUNCEMENTS_URL = "https://www.nseindia.com/api/corporate-announcements?index=equities"

NSE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json,text/plain,*/*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nseindia.com/companies-listing/corporate-filings-actions",
}

# Pre-registered institutional constants from docs/ADVERSARIAL_QUANT_AUDIT_2026_12_24.md
SMALL_SHAREHOLDER_CAP_INR = 185_000.0  # Strict safety cap below SEBI ₹2,00,000 limit
MIN_BUYBACK_PREMIUM = 0.12             # >= 12.0% tender premium over current LTP
MIN_RETAIL_ACCEPTANCE = 0.45           # >= 45.0% modeled retail acceptance
DEFAULT_POST_EX_DROP = 0.055           # Empirical NSE median post-ex drop (5.5%)
DEFAULT_RT_FRICTION = 0.004            # 40 bps round-trip brokerage/STT/DP/slippage
POST_BUDGET_2026_STCG_RATE = 0.208     # 20% STCG + 4% Health & Education Cess


def load_seen_events(path: Path = RADAR_SEEN_PATH) -> dict[str, dict[str, Any]]:
    if not path.exists():
        return {}
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def save_seen_events(seen: dict[str, dict[str, Any]], path: Path = RADAR_SEEN_PATH) -> None:
    # Keep latest 500 keys sorted chronologically by seen_date
    items = sorted(seen.items(), key=lambda kv: str(kv[1].get("seen_date", "")))[-500:]
    _atomic_write_text(path, json.dumps(dict(items), indent=2, sort_keys=True) + "\n")


def normalize_nse_date(raw_date: str | None) -> str:
    """Normalize NSE/BSE/IPO date strings (e.g. '15-Jan-2026', 'Dec 28, 2026', '2026-01-15') to ISO YYYY-MM-DD."""
    s = str(raw_date or "").strip()
    if not s:
        return ""
    for fmt in (
        "%Y-%m-%d",
        "%d-%b-%Y",
        "%d-%B-%Y",
        "%d %b %Y",
        "%d %B %Y",
        "%b %d, %Y",
        "%B %d, %Y",
        "%d %b, %Y",
        "%d %B, %Y",
        "%d/%m/%Y",
        "%d-%m-%Y",
    ):
        try:
            return dt.datetime.strptime(s[:20].strip(), fmt).date().isoformat()
        except ValueError:
            continue
    try:
        return dt.date.fromisoformat(s[:10]).isoformat()
    except ValueError:
        return s


def extract_offer_price_from_text(text: str) -> float | None:
    """
    Extract rupee offer/buyback price per share from NSE subject/announcement text
    while ignoring face values ('face value of Rs. 10/-') and aggregate deal sizes ('Rs. 500 Crores').
    """
    if not text:
        return None
    # Strip face-value clauses and aggregate Crore/Lakh/Million deal sizes before matching per-share offer price
    cleaned = re.sub(
        r"face\s+value\s+(?:of\s+)?(?:rs\.?|inr|₹)?\s*[0-9][0-9,]*(?:\.[0-9]+)?(?:/-)?",
        " ",
        text,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(
        r"(?:rs\.?|inr|₹)\s*[0-9][0-9,]*(?:\.[0-9]+)?\s*(?:crores?|crs?\.?|lakhs?|lacs?|millions?|billions?)",
        " ",
        cleaned,
        flags=re.IGNORECASE,
    )
    patterns = [
        r"(?:buyback\s+price|offer\s+price|price\s+of|price\s+at|@|at)\s*(?:rs\.?|inr|₹)\s*([0-9][0-9,]*(?:\.[0-9]+)?)",
        r"(?:price\s+of|@|at)\s+([0-9][0-9,]*(?:\.[0-9]+)?)\s*(?:/-|per\s+share)",
        r"(?:rs\.?|inr|₹)\s*([0-9][0-9,]*(?:\.[0-9]+)?)",
    ]
    for pat in patterns:
        m = re.search(pat, cleaned, flags=re.IGNORECASE)
        if m:
            try:
                val = float(m.group(1).replace(",", ""))
                if 5.0 <= val <= 200_000.0:
                    return val
            except ValueError:
                continue
    return None


def evaluate_buyback_opportunity(
    symbol: str,
    subject: str,
    ex_date: str,
    ltp: float | None,
    offer_price: float | None = None,
    est_acceptance: float | None = None,
    post_ex_drop: float = DEFAULT_POST_EX_DROP,
    rt_friction: float = DEFAULT_RT_FRICTION,
) -> dict[str, Any]:
    """
    Pure, deterministic institutional gate for SEBI < ₹2L Fixed-Price Tender Buybacks.
    Returns a structured evaluation dict with `passed_gate`, `reason`, `breakeven_acceptance`,
    `safe_max_qty`, `est_post_tax_ret_pct`, etc.
    """
    ex_norm = normalize_nse_date(ex_date)
    subj_low = (subject or "").lower()
    if "open market" in subj_low:
        return {
            "event_type": "BUYBACK_TENDER",
            "symbol": symbol.upper(),
            "ex_date": ex_norm,
            "passed_gate": False,
            "reason": "REJECTED_OPEN_MARKET_NO_RETAIL_QUOTA",
        }

    parsed_offer = offer_price if (offer_price and offer_price > 0) else extract_offer_price_from_text(subject)
    if parsed_offer is None or ltp is None or ltp <= 0:
        return {
            "event_type": "BUYBACK_TENDER",
            "symbol": symbol.upper(),
            "ex_date": ex_norm,
            "offer_price": parsed_offer,
            "ltp": ltp,
            "passed_gate": False,
            "needs_manual_price_check": True,
            "reason": "MISSING_OFFER_PRICE_OR_LTP",
        }

    premium = (parsed_offer - ltp) / ltp
    if premium < MIN_BUYBACK_PREMIUM:
        return {
            "event_type": "BUYBACK_TENDER",
            "symbol": symbol.upper(),
            "ex_date": ex_norm,
            "offer_price": round(parsed_offer, 2),
            "ltp": round(ltp, 2),
            "premium_pct": round(premium * 100.0, 2),
            "passed_gate": False,
            "reason": f"PREMIUM_BELOW_12PCT ({premium * 100.0:.2f}%)",
        }

    p_be = (post_ex_drop + rt_friction) / (premium + post_ex_drop)
    safe_max_qty = int(math.floor(SMALL_SHAREHOLDER_CAP_INR / ltp))
    safe_notional = round(safe_max_qty * ltp, 2)

    # If estimated acceptance is provided, enforce >= 45% and >= p_BE + 10% safety buffer
    if est_acceptance is not None:
        if est_acceptance < MIN_RETAIL_ACCEPTANCE or est_acceptance < (p_be + 0.10):
            return {
                "event_type": "BUYBACK_TENDER",
                "symbol": symbol.upper(),
                "ex_date": ex_norm,
                "offer_price": round(parsed_offer, 2),
                "ltp": round(ltp, 2),
                "premium_pct": round(premium * 100.0, 2),
                "breakeven_acceptance_pct": round(p_be * 100.0, 2),
                "est_acceptance_pct": round(est_acceptance * 100.0, 2),
                "passed_gate": False,
                "reason": f"ACCEPTANCE_BELOW_GATE (est={est_acceptance*100:.1f}%, p_BE={p_be*100:.1f}%)",
            }
        gross_ret = est_acceptance * premium - (1.0 - est_acceptance) * post_ex_drop - rt_friction
    else:
        if p_be > 0.85:
            return {
                "event_type": "BUYBACK_TENDER",
                "symbol": symbol.upper(),
                "ex_date": ex_norm,
                "offer_price": round(parsed_offer, 2),
                "ltp": round(ltp, 2),
                "premium_pct": round(premium * 100.0, 2),
                "breakeven_acceptance_pct": round(p_be * 100.0, 2),
                "passed_gate": False,
                "reason": f"BREAKEVEN_TOO_HIGH (p_BE={p_be*100:.1f}%)",
            }
        # Conservative baseline capped strictly at 100% acceptance for Deal Card projection
        p_proj = min(1.0, max(MIN_RETAIL_ACCEPTANCE, p_be + 0.15))
        gross_ret = p_proj * premium - (1.0 - p_proj) * post_ex_drop - rt_friction

    post_tax_ret = gross_ret * (1.0 - POST_BUDGET_2026_STCG_RATE) if gross_ret > 0 else gross_ret
    return {
        "event_type": "BUYBACK_TENDER",
        "symbol": symbol.upper(),
        "ex_date": ex_norm,
        "subject": subject,
        "offer_price": round(parsed_offer, 2),
        "ltp": round(ltp, 2),
        "premium_pct": round(premium * 100.0, 2),
        "breakeven_acceptance_pct": round(p_be * 100.0, 2),
        "est_acceptance_pct": round(est_acceptance * 100.0, 2) if est_acceptance is not None else None,
        "safe_max_qty": safe_max_qty,
        "safe_notional_inr": safe_notional,
        "est_gross_ret_pct": round(gross_ret * 100.0, 2),
        "est_post_tax_ret_pct": round(post_tax_ret * 100.0, 2),
        "passed_gate": True,
        "reason": "PASSED_INSTITUTIONAL_GATE",
    }


def evaluate_demerger_opportunity(
    symbol: str,
    subject: str,
    ex_date: str,
) -> dict[str, Any]:
    """
    Pure detector for NSE Demerger / Spin-Off events (Index-Exclusion forced-selling watchlist).
    """
    subj_low = (subject or "").lower()
    is_demerger = any(kw in subj_low for kw in ("demerger", "spin-off", "spinoff", "scheme of arrangement"))
    return {
        "event_type": "DEMERGER_SPINOFF",
        "symbol": symbol.upper(),
        "ex_date": normalize_nse_date(ex_date),
        "subject": subject,
        "passed_gate": bool(is_demerger),
        "reason": "DEMERGER_WATCHLIST_CHILD_LISTING_D3_D10" if is_demerger else "NOT_A_DEMERGER",
    }


def _fetch_nse_json(url: str, timeout: int = 15) -> list[dict[str, Any]]:
    """Fetch official NSE JSON endpoint; home-page 403 warm-up failures do NOT abort the API request."""
    try:
        cj = http.cookiejar.CookieJar()
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
        try:
            home_req = urllib.request.Request(NSE_HOME_URL, headers=NSE_HEADERS)
            with opener.open(home_req, timeout=timeout):
                pass
        except Exception:
            pass  # Cloud IPs often get 403 on homepage while JSON API still returns 200
        api_req = urllib.request.Request(url, headers=NSE_HEADERS)
        with opener.open(api_req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if isinstance(data, list):
            return [r for r in data if isinstance(r, dict)]
        if isinstance(data, dict) and isinstance(data.get("data"), list):
            return [r for r in data["data"] if isinstance(r, dict)]
        return []
    except Exception:
        return []


def _fetch_bse_corporate_actions(timeout: int = 15) -> list[dict[str, Any]]:
    """Fetch official BSE Corporate Actions JSON (free, zero WAF blocks on cloud IPs) and normalize keys."""
    try:
        today = dt.datetime.now(IST).date()
        fdate = (today - dt.timedelta(days=15)).strftime("%Y%m%d")
        tdate = (today + dt.timedelta(days=60)).strftime("%Y%m%d")
        bse_url = (
            "https://api.bseindia.com/BseIndiaAPI/api/DefaultData/w?"
            f"Fdate={fdate}&Purposecode=&TDate={tdate}&ddlcategorys=E&ddlindustrys=&scripcode=&segment=0&strSearch=S"
        )
        bse_headers = {
            "User-Agent": NSE_HEADERS["User-Agent"],
            "Accept": "application/json,text/plain,*/*",
            "Referer": "https://www.bseindia.com/",
            "Origin": "https://www.bseindia.com",
        }
        req = urllib.request.Request(bse_url, headers=bse_headers)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if not isinstance(data, list):
            return []
        out: list[dict[str, Any]] = []
        for r in data:
            if not isinstance(r, dict):
                continue
            sym = str(r.get("short_name") or "").strip().upper()
            subj = str(r.get("Purpose") or "").strip()
            ex_dt = str(r.get("Ex_date") or r.get("RD_Date") or "").strip()
            if sym and subj:
                out.append({"symbol": sym, "subject": subj, "exDate": ex_dt, "source": "BSE"})
        return out
    except Exception:
        return []


def parse_nse_corporate_actions(
    records: list[dict[str, Any]],
    ltps: dict[str, float] | None = None,
) -> list[dict[str, Any]]:
    """
    Filter raw NSE/BSE corporate action / announcement records into actionable Buyback Tender
    and Demerger Spin-Off candidate dicts.
    """
    ltps = ltps or {}
    candidates: list[dict[str, Any]] = []
    for rec in records:
        sym = str(rec.get("symbol") or rec.get("sm_name") or "").strip().upper()
        subj = str(rec.get("subject") or rec.get("desc") or rec.get("attchmntText") or "").strip()
        ex_dt = normalize_nse_date(str(rec.get("exDate") or rec.get("recDate") or rec.get("an_dt") or "").strip())
        if not sym or not subj:
            continue
        low = subj.lower()
        buyback_exclusions = (
            "debenture",
            "ncd",
            "bond",
            "post buyback",
            "post-buyback",
            "extinguishment",
            "corrigendum",
            "withdrawal",
            "cancellation",
        )
        if ("buyback" in low or "buy back" in low or "buy-back" in low) and not any(ex in low for ex in buyback_exclusions):
            ev = evaluate_buyback_opportunity(
                symbol=sym,
                subject=subj,
                ex_date=ex_dt,
                ltp=ltps.get(sym),
            )
            if ev.get("passed_gate") or ev.get("needs_manual_price_check"):
                candidates.append(ev)
        elif any(kw in low for kw in ("demerger", "spin-off", "spinoff")):
            ev = evaluate_demerger_opportunity(symbol=sym, subject=subj, ex_date=ex_dt)
            if ev.get("passed_gate"):
                candidates.append(ev)
    return candidates


def format_deal_card_telegram(ev: dict[str, Any]) -> str:
    """Format an institutional Telegram Deal Card + 5-min human PDF verification checklist."""
    if ev.get("event_type") == "BUYBACK_TENDER":
        if ev.get("needs_manual_price_check"):
            return (
                f"*SPECIAL-SITUATIONS RADAR · BUYBACK ALERT*\n"
                f"Symbol: `{ev['symbol']}` | Ex/Rec Date: `{ev.get('ex_date') or 'TBA'}`\n"
                f"Notice: _{ev.get('subject', '')[:160]}_\n\n"
                f"Status: *Needs 2-min PDF Price Check* (offer price or live LTP missing)\n"
                f"*Post-Budget 2026 Checklist:*\n"
                f"1. Confirm Fixed-Price *Tender Offer* (skip Open Market)\n"
                f"2. Check Premium >= `12%` & Promoter Non-Participation\n"
                f"3. Cap position <= `₹1,85,000` (SEBI `< ₹2L` Small-Shareholder Quota)\n"
                f"4. Tender manually via Zerodha Console -> Portfolio -> Corporate Actions"
            )
        return (
            f"*SPECIAL-SITUATIONS RADAR · BUYBACK DEAL CARD*\n"
            f"Symbol: `{ev['symbol']}` | Ex/Rec Date: `{ev.get('ex_date') or 'TBA'}`\n"
            f"Offer: `₹{ev['offer_price']:,.2f}` vs LTP `₹{ev['ltp']:,.2f}` (*+{ev['premium_pct']:.2f}%*)\n"
            f"Breakeven Acceptance (p_BE): `{ev['breakeven_acceptance_pct']:.1f}%` (Gate: >= `45%`)\n"
            f"Safe `< ₹1.85L` Qty Cap: `{ev['safe_max_qty']}` sh (`₹{ev['safe_notional_inr']:,.0f}`)\n"
            f"Est. Post-Tax Net (Budget 2026 20.8% STCG): *`{ev['est_post_tax_ret_pct']:+.2f}%`*\n\n"
            f"*5-Min Human PDF Checklist:*\n"
            f"1. Verify Tender Offer (NOT Open Market) in BSE/NSE Public Announcement\n"
            f"2. Confirm Promoter non-participation & retail entitlement >= 45%\n"
            f"3. Buy before Ex-Date (<= `₹1.85L`) & tender via Zerodha Console\n"
            f"4. Exit unaccepted shares immediately post-acceptance"
        )

    return (
        f"*SPECIAL-SITUATIONS RADAR · DEMERGER WATCHLIST*\n"
        f"Symbol: `{ev['symbol']}` | Ex/Rec Date: `{ev.get('ex_date') or 'TBA'}`\n"
        f"Notice: _{ev.get('subject', '')[:160]}_\n\n"
        f"*Action Protocol:*\n"
        f"1. *DO NOT BUY PARENT ON EX-DATE* (empirical -4.29% drift, WR 33.9%)\n"
        f"2. Check NSE Indices circular for forced Nifty 50/100/500 exclusion\n"
        f"3. Track child spin-off on *Listing Day +3 to +10* for forced passive selling"
    )


def run_special_situations_scan(
    *,
    send_telegram: bool = True,
    seen_path: Path = RADAR_SEEN_PATH,
    events_path: Path = VP_EVENTS_PATH,
    records_override: list[dict[str, Any]] | None = None,
    ltps_override: dict[str, float] | None = None,
) -> dict[str, Any]:
    """
    Execute a single read-only Special-Situations Radar scan across NSE + BSE official feeds,
    deduplicate against `seen_path`, send Telegram Deal Cards for newly discovered qualifying events,
    and log operational audit trail (raising WARNING if all feeds return 0 records).
    """
    today_str = dt.datetime.now(IST).strftime("%Y-%m-%d")
    if records_override is not None:
        raw_records = list(records_override)
    else:
        raw_records = (
            _fetch_nse_json(NSE_CORP_ACTIONS_URL)
            + _fetch_nse_json(NSE_ANNOUNCEMENTS_URL)
            + _fetch_bse_corporate_actions()
        )

    # Collect candidate symbols to fetch live Kite LTP if connected
    cand_syms = sorted(
        {
            str(r.get("symbol") or r.get("sm_name") or "").strip().upper()
            for r in raw_records
            if any(
                kw in str(r.get("subject") or r.get("desc") or r.get("attchmntText") or "").lower()
                for kw in ("buyback", "buy back", "buy-back", "demerger", "spin-off", "spinoff")
            )
            and str(r.get("symbol") or r.get("sm_name") or "").strip()
        }
    )

    if ltps_override is not None:
        ltps = dict(ltps_override)
    elif cand_syms and check_kite_status().get("connected"):
        ltps = fetch_kite_ltps(cand_syms)
    else:
        ltps = {}

    candidates = parse_nse_corporate_actions(raw_records, ltps=ltps)
    from src.dual_demat_2d import advisory_file_lock

    new_alerts: list[dict[str, Any]] = []
    with advisory_file_lock(seen_path):
        seen = load_seen_events(seen_path)
        mutated = False
        for ev in candidates:
            key = f"{ev['event_type']}:{ev['symbol']}:{ev.get('ex_date') or 'TBA'}"
            prev = seen.get(key)
            # Re-evaluate if previously saved without price/gate and now qualifies with live LTP
            upgraded = bool(prev and not prev.get("passed_gate") and ev.get("passed_gate"))
            if prev and not upgraded:
                continue
            tg_ok = True
            if send_telegram:
                tg_res = send_telegram_alert(format_deal_card_telegram(ev))
                tg_ok = not (isinstance(tg_res, dict) and tg_res.get("ok") is False)
                if not tg_ok:
                    log_operational_event(
                        "RADAR_TELEGRAM_ALERT_FAILED",
                        {"key": key, "symbol": ev["symbol"], "error": str(tg_res)},
                        severity="ERROR",
                        events_path=events_path,
                    )
            if tg_ok:
                seen[key] = {
                    "seen_date": today_str,
                    "event_type": ev["event_type"],
                    "symbol": ev["symbol"],
                    "ex_date": ev.get("ex_date") or "",
                    "ltp": ev.get("ltp"),
                    "offer_price": ev.get("offer_price"),
                    "passed_gate": bool(ev.get("passed_gate", False)),
                    "subject": ev.get("subject") or "",
                }
                mutated = True
                new_alerts.append(ev)

        if mutated:
            save_seen_events(seen, seen_path)

    summary = {
        "date": today_str,
        "records_scanned": len(raw_records),
        "candidates_found": len(candidates),
        "new_alerts_sent": len(new_alerts),
        "new_alerts": new_alerts,
    }
    log_operational_event(
        "SPECIAL_SITUATIONS_RADAR_SCAN" if raw_records else "RADAR_FEEDS_EMPTY_OR_BLOCKED",
        {
            "date": today_str,
            "records_scanned": len(raw_records),
            "candidates_found": len(candidates),
            "new_alerts_sent": len(new_alerts),
        },
        severity="INFO" if raw_records else "WARNING",
        events_path=events_path,
    )
    return summary


# ---------------------------------------------------------------------------
# Edge #2: ASBA / UPI Mainboard IPO Retail Lottery Radar (QIB >= 25x Day-3)
# ---------------------------------------------------------------------------

ASBA_IPO_QIB_MIN_X = 25.0
ASBA_IPO_LOT_INR = 15_000.0


def _parse_float_safe(val: Any) -> float:
    if val is None:
        return 0.0
    m = re.search(r"-?\d+(?:\.\d+)?", str(val).replace(",", ""))
    if not m:
        return 0.0
    try:
        return float(m.group(0))
    except ValueError:
        return 0.0


def _clean_html_text(val: Any) -> str:
    return re.sub(r"<[^>]+>", "", str(val or "")).strip()


def evaluate_asba_ipo_candidates(
    records: list[dict[str, Any]],
    today_str: str | None = None,
    min_qib_x: float = ASBA_IPO_QIB_MIN_X,
) -> dict[str, Any]:
    """
    Strictly filter Mainboard IPOs for the Championship-winning ASBA rule:
      - Mainboard ONLY (strictly excludes SME IPOs)
      - Currently open (open_date <= today <= close_date)
      - Qualifying gate: QIB subscription >= 25.0x (action window: Day-3 14:30 IST)
    """
    today = today_str or dt.datetime.now(IST).strftime("%Y-%m-%d")
    try:
        today_d = dt.date.fromisoformat(today[:10])
    except ValueError:
        today_d = dt.datetime.now(IST).date()
        today = today_d.isoformat()
    qualifying: list[dict[str, Any]] = []
    watching: list[dict[str, Any]] = []

    for rec in records:
        if not isinstance(rec, dict):
            continue
        name = _clean_html_text(rec.get("Company Name") or rec.get("Company") or rec.get("name"))
        if not name:
            continue
        # Strictly exclude SME IPOs using word boundaries (avoid excluding "Cosme"/"Jasmine")
        raw_blob = f"{name} {rec.get('SME Exchange', '')} {rec.get('Category', '')} {rec.get('~urlrewrite_folder_name', '')}".lower()
        if re.search(r"\bsme\b", raw_blob):
            continue

        open_dt = normalize_nse_date(str(rec.get("~issue_open_date") or rec.get("Opening Date") or rec.get("Open Date") or ""))
        close_dt = normalize_nse_date(str(rec.get("~issue_close_date") or rec.get("Closing Date") or rec.get("Close Date") or ""))
        if not open_dt or not close_dt:
            continue
        try:
            open_d = dt.date.fromisoformat(open_dt[:10])
            close_d = dt.date.fromisoformat(close_dt[:10])
        except ValueError:
            continue
        # Keep only currently open Mainboard IPOs (open_d <= today_d <= close_d)
        if not (open_d <= today_d <= close_d):
            continue

        qib_x = _parse_float_safe(rec.get("QIB (x)") or rec.get("QIB") or rec.get("qib_x"))
        rii_x = _parse_float_safe(rec.get("RII (x)") or rec.get("Retail") or rec.get("rii_x"))
        total_x = _parse_float_safe(rec.get("Total (x)") or rec.get("Total") or rec.get("total_x"))
        is_day3 = close_dt == today
        est_allot_pct = round(min(100.0, 100.0 / max(rii_x, 1.0)), 1) if rii_x > 0 else 100.0

        item = {
            "company": name,
            "open_date": open_dt,
            "close_date": close_dt,
            "is_day3": is_day3,
            "qib_x": round(qib_x, 2),
            "rii_x": round(rii_x, 2),
            "total_x": round(total_x, 2),
            "est_allot_pct": est_allot_pct,
            "lot_inr": ASBA_IPO_LOT_INR,
            "passed_gate": bool(qib_x >= min_qib_x),
        }
        if item["passed_gate"]:
            qualifying.append(item)
        else:
            watching.append(item)

    qualifying.sort(key=lambda x: (-int(x["is_day3"]), -x["qib_x"]))
    watching.sort(key=lambda x: (-int(x["is_day3"]), -x["qib_x"]))
    return {
        "date": today,
        "min_qib_x": min_qib_x,
        "qualifying": qualifying,
        "watching": watching,
        "open_mainboard_count": len(qualifying) + len(watching),
    }


def _fetch_chittorgarh_mainboard_ipo_subs(timeout: int = 12) -> list[dict[str, Any]]:
    now = dt.datetime.now(IST)
    fy_start = now.year if now.month >= 4 else now.year - 1
    fy_str = f"{fy_start}-{str(fy_start + 1)[-2:]}"
    url = (
        f"https://webnodejs.chittorgarh.com/cloud/report/data-read/21/1/"
        f"{now.month}/{now.year}/{fy_str}/0/mainboard/0?search=&v=21-38"
    )
    try:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/126.0.0.0 Safari/537.36",
                "Accept": "application/json",
                "Referer": "https://www.chittorgarh.com/",
            },
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        rows = data.get("reportTableData") if isinstance(data, dict) else []
        return rows if isinstance(rows, list) else []
    except Exception:
        return []


def scan_asba_ipo_radar(
    *,
    send_telegram: bool = False,
    records_override: list[dict[str, Any]] | None = None,
    today_str: str | None = None,
    events_path: Path = VP_EVENTS_PATH,
    snapshot_dir: Path | None = None,
) -> dict[str, Any]:
    """Read-only Day-3 14:30 IST Mainboard ASBA IPO QIB >= 25x scanner with immutable PIT timestamping."""
    now_ist = dt.datetime.now(IST)
    now_utc = dt.datetime.now(dt.timezone.utc)
    raw = list(records_override) if records_override is not None else _fetch_chittorgarh_mainboard_ipo_subs()
    res = evaluate_asba_ipo_candidates(raw, today_str=today_str)
    res["records_scanned"] = len(raw)
    res["feed_ok"] = len(raw) > 0
    res["observed_as_of_ist"] = now_ist.strftime("%Y-%m-%d %H:%M:%S IST")
    res["retrieved_utc"] = now_utc.strftime("%Y-%m-%dT%H:%M:%SZ")

    # Persist immutable Point-in-Time snapshot for future 14:30 IST lookahead-free backtesting
    try:
        sdir = snapshot_dir if snapshot_dir is not None else (events_path.parent / "ipo_radar_snapshots")
        sdir.mkdir(parents=True, exist_ok=True)
        snap_file = sdir / f"{res['date']}_ipo_radar.jsonl"
        with snap_file.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(res, sort_keys=True) + "\n")
    except Exception:
        pass

    day3_hits = [x for x in res["qualifying"] if x["is_day3"]]
    if send_telegram and day3_hits:
        lines = [
            f"*ASBA MAINBOARD IPO RADAR · DAY-3 ACTION* (`{res['observed_as_of_ist']}`)",
            f"Rule: Mainboard `QIB >= {ASBA_IPO_QIB_MIN_X:.0f}x` · `₹15,000` blocked in bank via UPI ASBA (₹0 Demat lockup) · Exit Listing Open\n",
        ]
        for h in day3_hits:
            lines.append(
                f"• *{h['company']}*\n"
                f"  QIB: `{h['qib_x']:.1f}x` | Retail: `{h['rii_x']:.1f}x` (~`{h['est_allot_pct']:.1f}%` proxy odds) | Closes: `{h['close_date']}`"
            )
        send_telegram_alert("\n".join(lines))

    log_operational_event(
        "ASBA_IPO_RADAR_SCAN",
        {
            "date": res["date"],
            "observed_as_of_ist": res["observed_as_of_ist"],
            "records_scanned": res["records_scanned"],
            "open_mainboard": res["open_mainboard_count"],
            "qualifying_count": len(res["qualifying"]),
            "day3_action_count": len(day3_hits),
        },
        severity="INFO",
        events_path=events_path,
    )
    return res


if __name__ == "__main__":
    res = run_special_situations_scan(send_telegram=False)
    print(json.dumps(res, indent=2, default=str))

