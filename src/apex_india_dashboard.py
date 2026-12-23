"""
Project APEX-India — Live Broker-Style Virtual Trading Web Terminal (`http://127.0.0.1:8501` or HTTPS remote).

Zero external web-framework dependencies (uses Python stdlib ThreadingHTTPServer + Chart.js CDN).
Strictly PAPER_SHADOW_ONLY_ZERO_LIVE_ORDERS — zero live order endpoints exist anywhere.

Features:
  - Dual-Track Equity Curve vs Nifty 50 (Upgraded 4-Pod v4.0 vs Frozen v3.0)
  - Live Holdings Table (Symbol, Pod, Qty, Avg, Live Kite LTP, P&L ₹ & %, Holding Days)
  - Zerodha Cash & MTF Margin Meter (Free Cash, Blocked MTF Margin, Pod 3 Overnight MTF, Leverage <= 2.50x)
  - Tamper-Evident SHA-256 Trade Blotter
  - Live Indian FIFO Tax Tab (Section 111A / 112A / 50AA)
  - 1-Click Daily Kite Connect Auth Box + Manual Shadow Cycle & Telegram Alert Triggers
  - Remote/Mobile Login Gate: PBKDF2-SHA256 password auth, HttpOnly HMAC-signed sessions,
    IP brute-force rate limiting, fail-closed non-loopback enforcement, and single-use Telegram magic links.
"""
from __future__ import annotations

import argparse
import base64
import getpass
import hashlib
import hmac
import json
import os
import secrets
import sys
import threading
import time
import urllib.parse
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from src.apex_india_virtual_broker import (
    DEFAULT_EXTERNAL_SECRETS,
    MODE,
    VP_BLOTTER_V3_PATH,
    VP_BLOTTER_V4_PATH,
    VP_EVENTS_PATH,
    VP_NAV_PATH,
    VP_STATE_PATH,
    check_kite_status,
    compute_track_valuation,
    exchange_kite_request_token,
    fetch_kite_ltps,
    get_kite_login_url,
    load_broker_state,
    load_external_secrets,
    run_shadow_cycle,
    save_external_secrets,
    send_telegram_alert,
)

SESSION_COOKIE_NAME = "apex_dash_session"
SESSION_TTL_SECONDS = 7 * 24 * 3600  # 7 days
MAGIC_TOKEN_TTL_SECONDS = 5 * 60     # 5 minutes, single-use
PBKDF2_ITERATIONS = 310_000
LOGIN_MAX_FAILURES = 5
LOGIN_WINDOW_SECONDS = 15 * 60
MAX_REQUEST_BODY_BYTES = 65_536
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def _b64u_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64u_decode(txt: str) -> bytes:
    pad = "=" * (-len(txt) % 4)
    return base64.urlsafe_b64decode((txt + pad).encode("ascii"))


def hash_dashboard_password(password: str, salt_hex: str | None = None, iterations: int = PBKDF2_ITERATIONS) -> str:
    """Hash a dashboard password with PBKDF2-HMAC-SHA256 and a random 16-byte salt."""
    if not password:
        raise ValueError("Dashboard password must not be empty")
    salt = salt_hex or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), int(iterations))
    return f"pbkdf2_sha256${int(iterations)}${salt}${dk.hex()}"


def verify_dashboard_password(password: str, stored_hash: str) -> bool:
    """Constant-time verification of a PBKDF2-HMAC-SHA256 dashboard password hash."""
    try:
        scheme, iters_s, salt_hex, expected_hex = stored_hash.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        iters = int(iters_s)
        if iters < 100_000:
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), iters)
        return hmac.compare_digest(dk.hex(), expected_hex)
    except Exception:
        return False


def configure_dashboard_login(
    username: str,
    password: str,
    secrets_path: Path = DEFAULT_EXTERNAL_SECRETS,
    public_url: str | None = None,
) -> dict[str, Any]:
    """
    Persist hashed dashboard login credentials & session signing secret in external secrets ONLY
    (never committed to Git). Enforces minimum password length >= 10 characters.
    """
    user = (username or "").strip()
    if not user or len(user) > 64:
        raise ValueError("Username must be 1–64 non-whitespace characters")
    if len(password or "") < 10:
        raise ValueError("Password must be at least 10 characters for internet/mobile access")

    sec = load_external_secrets(secrets_path)
    sec["DASHBOARD_USERNAME"] = user
    sec["DASHBOARD_PASSWORD_HASH"] = hash_dashboard_password(password)
    if not sec.get("DASHBOARD_SESSION_SECRET"):
        sec["DASHBOARD_SESSION_SECRET"] = secrets.token_hex(32)
    if public_url is not None:
        cleaned_url = public_url.strip().rstrip("/")
        if cleaned_url:
            sec["DASHBOARD_PUBLIC_URL"] = cleaned_url
    save_external_secrets(sec, secrets_path)
    try:
        os.chmod(secrets_path, 0o600)
    except OSError:
        pass
    return {
        "ok": True,
        "username": user,
        "secrets_path": str(secrets_path),
        "public_url": sec.get("DASHBOARD_PUBLIC_URL", ""),
    }


def create_signed_magic_token(
    secrets_path: Path = DEFAULT_EXTERNAL_SECRETS,
    ttl_seconds: int = MAGIC_TOKEN_TTL_SECONDS,
) -> str | None:
    """
    Mint a short-lived (5 min) HMAC-signed single-use magic login token using the shared
    external DASHBOARD_SESSION_SECRET (callable from the 24/7 Telegram daemon).
    """
    sec = load_external_secrets(secrets_path)
    secret = os.environ.get("APEX_DASHBOARD_SESSION_SECRET") or sec.get("DASHBOARD_SESSION_SECRET", "")
    user = os.environ.get("APEX_DASHBOARD_USER") or sec.get("DASHBOARD_USERNAME", "admin")
    if not secret:
        return None
    payload = {
        "u": user,
        "exp": int(time.time()) + int(ttl_seconds),
        "jti": secrets.token_hex(12),
        "typ": "magic",
    }
    p_b64 = _b64u_encode(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    sig = hmac.new(secret.encode("utf-8"), p_b64.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{p_b64}.{sig}"


class DashboardAuthManager:
    """Stateless HMAC session verifier + server-side logout revocation, single-use magic links, and IP rate limiting."""

    def __init__(
        self,
        username: str,
        password_hash: str,
        session_secret: str,
        enabled: bool = True,
        secure_cookie: bool = False,
        session_ttl: int = SESSION_TTL_SECONDS,
    ) -> None:
        self.username = username
        self.password_hash = password_hash
        self.session_secret = session_secret
        self.enabled = bool(enabled)
        self.secure_cookie = bool(secure_cookie)
        self.session_ttl = int(session_ttl)
        self._lock = threading.Lock()
        self._failed_by_ip: dict[str, list[float]] = {}
        self._revoked_sids: dict[str, float] = {}
        self._used_magic_jtis: dict[str, float] = {}

    @classmethod
    def from_config(
        cls,
        host: str = "127.0.0.1",
        require_auth: bool = False,
        no_auth_local: bool = False,
        secure_cookie: bool = False,
        secrets_path: Path = DEFAULT_EXTERNAL_SECRETS,
    ) -> "DashboardAuthManager":
        sec = load_external_secrets(secrets_path)
        username = (os.environ.get("APEX_DASHBOARD_USER") or sec.get("DASHBOARD_USERNAME") or "admin").strip()
        pw_hash = (os.environ.get("APEX_DASHBOARD_PASSWORD_HASH") or sec.get("DASHBOARD_PASSWORD_HASH") or "").strip()
        sess_secret = (os.environ.get("APEX_DASHBOARD_SESSION_SECRET") or sec.get("DASHBOARD_SESSION_SECRET") or "").strip()

        is_loopback = host in LOOPBACK_HOSTS
        must_auth = bool(require_auth or (not is_loopback))
        if must_auth and not pw_hash:
            raise RuntimeError(
                "Refusing to expose APEX-India dashboard without authentication! "
                "Run `python3 -m src.apex_india_dashboard --set-password` first."
            )

        enabled = bool(pw_hash) and (must_auth or not no_auth_local)
        if enabled and not sess_secret:
            sess_secret = secrets.token_hex(32)
            if secrets_path.exists() or sec:
                sec["DASHBOARD_SESSION_SECRET"] = sess_secret
                try:
                    save_external_secrets(sec, secrets_path)
                    os.chmod(secrets_path, 0o600)
                except OSError:
                    pass
        return cls(
            username=username,
            password_hash=pw_hash,
            session_secret=sess_secret,
            enabled=enabled,
            secure_cookie=secure_cookie,
        )

    def _sign(self, payload: dict[str, Any]) -> str:
        p_b64 = _b64u_encode(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
        sig = hmac.new(self.session_secret.encode("utf-8"), p_b64.encode("ascii"), hashlib.sha256).hexdigest()
        return f"{p_b64}.{sig}"

    def _verify_token(self, token: str, expected_typ: str) -> dict[str, Any] | None:
        if not token or "." not in token or not self.session_secret:
            return None
        try:
            p_b64, sig = token.split(".", 1)
            expected_sig = hmac.new(
                self.session_secret.encode("utf-8"), p_b64.encode("ascii"), hashlib.sha256
            ).hexdigest()
            if not hmac.compare_digest(sig, expected_sig):
                return None
            payload = json.loads(_b64u_decode(p_b64).decode("utf-8"))
            if payload.get("typ") != expected_typ:
                return None
            if float(payload.get("exp", 0)) < time.time():
                return None
            if not hmac.compare_digest(str(payload.get("u", "")), self.username):
                return None
            return payload
        except Exception:
            return None

    def create_session_token(self) -> str:
        return self._sign(
            {
                "u": self.username,
                "exp": int(time.time()) + self.session_ttl,
                "sid": secrets.token_hex(12),
                "typ": "session",
            }
        )

    def verify_session_token(self, token: str) -> dict[str, Any] | None:
        payload = self._verify_token(token, "session")
        if not payload:
            return None
        sid = str(payload.get("sid", ""))
        now = time.time()
        with self._lock:
            self._revoked_sids = {k: v for k, v in self._revoked_sids.items() if v > now}
            if sid in self._revoked_sids:
                return None
        return payload

    def revoke_session_token(self, token: str) -> None:
        payload = self._verify_token(token, "session")
        if not payload:
            return
        sid = str(payload.get("sid", ""))
        exp = float(payload.get("exp", time.time() + self.session_ttl))
        if sid:
            with self._lock:
                self._revoked_sids[sid] = exp

    def consume_magic_token(self, token: str) -> str | None:
        """Verify & consume a single-use magic token; returns a new session token or None."""
        payload = self._verify_token(token, "magic")
        if not payload:
            return None
        jti = str(payload.get("jti", ""))
        exp = float(payload.get("exp", 0))
        if not jti:
            return None
        now = time.time()
        with self._lock:
            self._used_magic_jtis = {k: v for k, v in self._used_magic_jtis.items() if v > now}
            if jti in self._used_magic_jtis:
                return None
            self._used_magic_jtis[jti] = exp
        return self.create_session_token()

    def check_rate_limit(self, client_ip: str) -> tuple[bool, int]:
        """Return (allowed, retry_after_seconds) for login attempts from client_ip."""
        now = time.time()
        cutoff = now - LOGIN_WINDOW_SECONDS
        with self._lock:
            hist = [t for t in self._failed_by_ip.get(client_ip, []) if t > cutoff]
            if hist:
                self._failed_by_ip[client_ip] = hist
            else:
                self._failed_by_ip.pop(client_ip, None)
            if len(hist) >= LOGIN_MAX_FAILURES:
                retry_after = max(1, int(hist[0] + LOGIN_WINDOW_SECONDS - now))
                return False, retry_after
        return True, 0

    def record_login_result(self, client_ip: str, ok: bool) -> None:
        now = time.time()
        with self._lock:
            if ok:
                self._failed_by_ip.pop(client_ip, None)
            else:
                hist = self._failed_by_ip.setdefault(client_ip, [])
                hist.append(now)

    def authenticate_credentials(self, username: str, password: str, client_ip: str) -> tuple[bool, int, str]:
        """Return (ok, http_status, session_token_or_error)."""
        allowed, retry_after = self.check_rate_limit(client_ip)
        if not allowed:
            return False, 429, f"Too many failed attempts. Retry in {retry_after}s."
        user_ok = hmac.compare_digest((username or "").strip(), self.username)
        pw_ok = verify_dashboard_password(password or "", self.password_hash)
        if user_ok and pw_ok:
            self.record_login_result(client_ip, True)
            return True, 200, self.create_session_token()
        self.record_login_result(client_ip, False)
        return False, 401, "Invalid username or password."


LOGIN_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>APEX-India Terminal · Sign In</title>
<style>
  :root {
    --bg: #0b0f17; --card: #121826; --border: #1e293b; --text: #e2e8f0;
    --muted: #94a3b8; --green: #10b981; --red: #ef4444; --blue: #3b82f6;
  }
  * { box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, monospace; }
  body {
    margin: 0; min-height: 100vh; background: var(--bg); color: var(--text);
    display: flex; align-items: center; justify-content: center; padding: 20px;
  }
  .box {
    width: 100%; max-width: 400px; background: var(--card); border: 1px solid var(--border);
    border-radius: 12px; padding: 28px 24px;
  }
  .title { font-size: 18px; font-weight: 700; margin: 0 0 6px 0; letter-spacing: 0.4px; }
  .pill {
    display: inline-block; font-size: 10.5px; padding: 3px 9px; border-radius: 999px; font-weight: 600;
    background: rgba(16,185,129,0.15); color: var(--green); border: 1px solid rgba(16,185,129,0.4);
    margin-bottom: 18px;
  }
  label { display: block; font-size: 11.5px; color: var(--muted); text-transform: uppercase; margin: 12px 0 6px 0; }
  input {
    width: 100%; background: #0b0f17; border: 1px solid var(--border); color: var(--text);
    padding: 12px; border-radius: 8px; font-size: 15px;
  }
  input:focus { outline: none; border-color: var(--blue); }
  button {
    width: 100%; margin-top: 18px; background: var(--blue); color: #fff; border: none;
    padding: 12px; border-radius: 8px; font-size: 14px; font-weight: 700; cursor: pointer;
  }
  button:hover { opacity: 0.92; }
  #err { margin-top: 12px; font-size: 12.5px; color: var(--red); min-height: 18px; }
  .hint { margin-top: 14px; font-size: 11.5px; color: var(--muted); line-height: 1.45; }
</style>
</head>
<body>
<div class="box">
  <h1 class="title">APEX-INDIA VIRTUAL TERMINAL</h1>
  <div class="pill">PAPER SHADOW ONLY · ZERO LIVE ORDERS</div>
  <form id="loginForm" onsubmit="doLogin(event)">
    <label for="username">Username</label>
    <input id="username" name="username" type="text" autocomplete="username" autocapitalize="none" required />
    <label for="password">Password</label>
    <input id="password" name="password" type="password" autocomplete="current-password" required />
    <button id="submitBtn" type="submit">Sign In</button>
    <div id="err"></div>
  </form>
  <div class="hint">
    Tip: Save credentials in your phone's password manager for 1-tap FaceID / biometric login, or send
    <code>/dashboard</code> in your private Telegram bot for a 5-minute single-use login link.
  </div>
</div>
<script>
const params = new URLSearchParams(window.location.search);
if (params.get('err') === 'expired') {
  document.getElementById('err').textContent = 'Magic link expired or already used. Sign in below or request a new /dashboard link.';
}
async function doLogin(ev) {
  ev.preventDefault();
  const btn = document.getElementById('submitBtn');
  const err = document.getElementById('err');
  err.textContent = '';
  btn.disabled = true;
  btn.textContent = 'Signing in...';
  try {
    const res = await fetch('/api/login', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        username: document.getElementById('username').value.trim(),
        password: document.getElementById('password').value
      })
    });
    const j = await res.json();
    if (res.ok && j.ok) {
      window.location.replace('/');
    } else {
      err.textContent = j.error || 'Authentication failed.';
    }
  } catch (e) {
    err.textContent = 'Network error. Please retry.';
  } finally {
    btn.disabled = false;
    btn.textContent = 'Sign In';
  }
}
</script>
</body>
</html>
"""

DASHBOARD_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>APEX-India Virtual Trading Terminal</title>
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.3/dist/chart.umd.min.js"></script>
<style>
  :root {
    --bg: #0b0f17; --card: #121826; --border: #1e293b; --text: #e2e8f0;
    --muted: #94a3b8; --green: #10b981; --red: #ef4444; --blue: #3b82f6; --amber: #f59e0b;
  }
  * { box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, monospace; }
  body { margin: 0; background: var(--bg); color: var(--text); }
  header {
    display: flex; justify-content: space-between; align-items: center; padding: 14px 24px;
    background: #0f1523; border-bottom: 1px solid var(--border); flex-wrap: wrap; gap: 12px;
  }
  .brand { font-size: 18px; font-weight: 700; letter-spacing: 0.5px; }
  .badge { font-size: 11px; padding: 4px 10px; border-radius: 999px; font-weight: 600; }
  .badge-paper { background: rgba(16,185,129,0.15); color: var(--green); border: 1px solid rgba(16,185,129,0.4); }
  .badge-kite-on { background: rgba(59,130,246,0.15); color: var(--blue); border: 1px solid rgba(59,130,246,0.4); }
  .badge-kite-off { background: rgba(245,158,11,0.15); color: var(--amber); border: 1px solid rgba(245,158,11,0.4); }
  .container { max-width: 1440px; margin: 0 auto; padding: 20px 24px; }
  .grid-4 { display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 14px; margin-bottom: 18px; }
  .grid-2 { display: grid; grid-template-columns: 2fr 1fr; gap: 16px; margin-bottom: 18px; }
  @media (max-width: 1000px) { .grid-2 { grid-template-columns: 1fr; } }
  .card { background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 16px; }
  .card h3 { margin: 0 0 12px 0; font-size: 13px; text-transform: uppercase; color: var(--muted); letter-spacing: 0.6px; }
  .kpi-val { font-size: 26px; font-weight: 700; margin: 4px 0; }
  .kpi-sub { font-size: 12px; color: var(--muted); }
  .pos { color: var(--green); } .neg { color: var(--red); }
  .tabs { display: flex; gap: 8px; margin-bottom: 14px; flex-wrap: wrap; }
  .tab {
    background: var(--card); border: 1px solid var(--border); color: var(--muted);
    padding: 8px 16px; border-radius: 8px; cursor: pointer; font-size: 13px; font-weight: 600;
  }
  .tab.active { background: var(--blue); color: #fff; border-color: var(--blue); }
  .btn {
    background: var(--blue); color: #fff; border: none; padding: 8px 14px; border-radius: 7px;
    cursor: pointer; font-size: 12px; font-weight: 600;
  }
  .btn-outline { background: transparent; border: 1px solid var(--border); color: var(--text); }
  .btn-green { background: var(--green); color: #052e16; }
  .btn:hover { opacity: 0.9; }
  input[type="text"] {
    background: #0b0f17; border: 1px solid var(--border); color: var(--text);
    padding: 8px 10px; border-radius: 7px; font-size: 12px; width: 280px; max-width: 100%;
  }
  @media (max-width: 720px) {
    header { padding: 12px 14px; }
    .container { padding: 14px; }
    .toolbar { width: 100%; }
    input[type="text"] { width: 100%; font-size: 14px; padding: 10px; }
    .btn { padding: 9px 12px; font-size: 12.5px; }
  }
  table { width: 100%; border-collapse: collapse; font-size: 12.5px; }
  th, td { text-align: left; padding: 9px 10px; border-bottom: 1px solid var(--border); }
  th { color: var(--muted); font-weight: 600; font-size: 11px; text-transform: uppercase; }
  .num { text-align: right; font-variant-numeric: tabular-nums; }
  .pod-pill { font-size: 10px; padding: 2px 7px; border-radius: 5px; font-weight: 700; }
  .POD1 { background: rgba(59,130,246,0.2); color: #60a5fa; }
  .POD2 { background: rgba(168,85,247,0.2); color: #c084fc; }
  .POD4_GOLD { background: rgba(245,158,11,0.2); color: #fbbf24; }
  .TREASURY_LIQUIDCASE { background: rgba(16,185,129,0.2); color: #34d399; }
  .bar-bg { background: #1e293b; height: 10px; border-radius: 99px; overflow: hidden; margin: 8px 0; }
  .bar-fill { height: 100%; background: linear-gradient(90deg, var(--green), var(--amber)); transition: width 0.3s; }
  .mono { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 11px; color: var(--muted); }
  .toolbar { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
  #toast { font-size: 12px; color: var(--amber); margin-left: 8px; }
</style>
</head>
<body>
<header>
  <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
    <span class="brand">APEX-INDIA VIRTUAL TERMINAL</span>
    <span class="badge badge-paper">PAPER SHADOW ONLY · ZERO LIVE ORDERS</span>
    <span id="kiteBadge" class="badge badge-kite-off">KITE: CHECKING...</span>
  </div>
  <div class="toolbar">
    <a id="kiteLoginLink" href="#" target="_blank" class="btn btn-outline" style="text-decoration:none;">1. Kite Login</a>
    <input id="reqTokenInput" type="text" placeholder="Paste Kite redirect URL or token..." />
    <button class="btn" onclick="submitToken()">2. Connect Kite</button>
    <button class="btn btn-green" onclick="runEodSync(false)">Refresh EOD Mark</button>
    <button class="btn btn-outline" onclick="runEodSync(true)">Send Telegram</button>
    <button id="btnLogout" class="btn btn-outline" style="display:none;" onclick="doLogout()">Logout</button>
    <span id="toast"></span>
  </div>
</header>

<div class="container">
  <div class="tabs">
    <button id="btnTrackV4" class="tab active" onclick="selectTrack('V4_4POD')">Upgraded 4-Pod v4.0 (56/24/20 + P3)</button>
    <button id="btnTrackV3" class="tab" onclick="selectTrack('V3_FROZEN')">Frozen v3.0 Benchmark (70/30 + P3)</button>
  </div>

  <div class="grid-4">
    <div class="card">
      <h3>Virtual Account NAV</h3>
      <div id="kpiNav" class="kpi-val">₹3,00,000</div>
      <div id="kpiPnl" class="kpi-sub">Total P&L: ₹0 (0.00%)</div>
    </div>
    <div class="card">
      <h3>Settled Free Cash (MTF Fuel)</h3>
      <div id="kpiCash" class="kpi-val">₹0</div>
      <div id="kpiInv" class="kpi-sub">Core Invested: ₹0 | T+1 Unsettled: ₹0</div>
    </div>
    <div class="card">
      <h3>Active Regime & Pod 4</h3>
      <div id="kpiRegime" class="kpi-val" style="font-size:18px;">—</div>
      <div id="kpiGold" class="kpi-sub">Pod 4 Gold-INR: —</div>
    </div>
    <div class="card">
      <h3>Accrued FIFO Tax & Costs</h3>
      <div id="kpiTax" class="kpi-val">₹0</div>
      <div id="kpiCosts" class="kpi-sub">Charges + DP: ₹0</div>
    </div>
  </div>

  <div class="grid-2">
    <div class="card">
      <h3>Live Equity Curve vs. Nifty 50 (% Return Since Inception)</h3>
      <canvas id="navChart" height="105"></canvas>
    </div>
    <div class="card">
      <h3>Zerodha Cash & MTF Leverage Meter</h3>
      <div style="font-size:13px;margin-bottom:6px;">Combined Overnight Leverage: <strong id="levVal">0.00×</strong> / 2.50× cap</div>
      <div class="bar-bg"><div id="levBar" class="bar-fill" style="width:0%"></div></div>
      <div class="kpi-sub" style="margin-top:10px;">
        <div>Pod 3 Overnight MTF Notional: <strong id="p3Notional">₹0</strong></div>
        <div>Pod 3 Blocked MTF Margin: <strong id="p3Blocked">₹0</strong></div>
        <div>Pod 3 Unrealised P&L: <strong id="p3Pnl">₹0</strong></div>
        <div>Usable MTF Cash (90% RMS rule): <strong id="usableCash">₹0</strong></div>
        <div>Last Official Bhavcopy Cutoff: <strong id="bhavDate">—</strong></div>
      </div>
    </div>
  </div>

  <div class="card" style="margin-bottom:18px;">
    <h3>Live Virtual Holdings (<span id="holdCount">0</span> Positions)</h3>
    <div style="overflow-x:auto;">
      <table>
        <thead>
          <tr>
            <th>Symbol</th><th>Pod</th><th class="num">Qty</th><th class="num">Avg Price</th>
            <th class="num">LTP</th><th class="num">Value (₹)</th><th class="num">P&L (₹)</th>
            <th class="num">P&L (%)</th><th class="num">Days</th>
          </tr>
        </thead>
        <tbody id="holdingsBody"></tbody>
      </table>
    </div>
  </div>

  <div class="grid-2">
    <div class="card">
      <h3>Tamper-Evident SHA-256 Trade Blotter (Latest 25 Fills)</h3>
      <div style="overflow-x:auto;">
        <table>
          <thead>
            <tr><th>Date</th><th>Track</th><th>Side</th><th>Symbol</th><th class="num">Qty</th><th class="num">Fill ₹</th><th class="num">Cost+DP</th><th>SHA-256</th></tr>
          </thead>
          <tbody id="blotterBody"></tbody>
        </table>
      </div>
    </div>
    <div class="card">
      <h3>Live Indian FIFO Tax Ledger (Sec 111A / 112A / 50AA)</h3>
      <div style="overflow-x:auto;">
        <table>
          <thead>
            <tr><th>FY</th><th class="num">Taxable STCG</th><th class="num">Taxable LTCG</th><th class="num">Slab / 50AA</th><th class="num">Tax Due (₹)</th></tr>
          </thead>
          <tbody id="taxBody"></tbody>
        </table>
      </div>
    </div>
  </div>

  <div class="card" style="margin-bottom:18px;">
    <h3>Operational Audit & Incident Log (Rule #11 · Latest 15 Events)</h3>
    <div style="overflow-x:auto;">
      <table>
        <thead>
          <tr><th>UTC Time</th><th>Severity</th><th>Event</th><th>Details</th></tr>
        </thead>
        <tbody id="eventsBody"></tbody>
      </table>
    </div>
  </div>
</div>

<script>
let currentTrack = 'V4_4POD';
let latestData = null;
let chart = null;

function fmtINR(x) {
  return '₹' + Number(x || 0).toLocaleString('en-IN', {minimumFractionDigits: 2, maximumFractionDigits: 2});
}

function selectTrack(t) {
  currentTrack = t;
  document.getElementById('btnTrackV4').classList.toggle('active', t === 'V4_4POD');
  document.getElementById('btnTrackV3').classList.toggle('active', t === 'V3_FROZEN');
  if (latestData) render(latestData);
}

async function fetchState() {
  const res = await fetch('/api/state');
  if (res.status === 401) {
    window.location.replace('/login');
    return;
  }
  latestData = await res.json();
  render(latestData);
}

function render(data) {
  const lb = document.getElementById('btnLogout');
  if (lb) lb.style.display = data.auth_enabled ? 'inline-block' : 'none';
  const k = data.kite || {};
  const kb = document.getElementById('kiteBadge');
  if (k.connected) {
    kb.textContent = 'KITE LIVE · NIFTY ' + (k.nifty50_ltp || '');
    kb.className = 'badge badge-kite-on';
  } else {
    kb.textContent = 'KITE EXPIRED · BHAVCOPY MODE';
    kb.className = 'badge badge-kite-off';
  }
  if (data.login_url) document.getElementById('kiteLoginLink').href = data.login_url;
  document.getElementById('bhavDate').textContent = data.last_bhavcopy_date || '—';

  const tr = data.tracks[currentTrack];
  if (!tr) return;

  document.getElementById('kpiNav').textContent = fmtINR(tr.nav_inr);
  const pnlCls = tr.total_pnl_inr >= 0 ? 'pos' : 'neg';
  document.getElementById('kpiPnl').innerHTML = `Total P&L: <span class="${pnlCls}">${fmtINR(tr.total_pnl_inr)} (${tr.total_return_pct >= 0 ? '+' : ''}${tr.total_return_pct}%)</span>`;
  document.getElementById('kpiCash').textContent = fmtINR(tr.free_cash_inr);
  document.getElementById('kpiInv').textContent = 'Core Invested: ' + fmtINR(tr.core_invested_inr) + ' | T+1 Unsettled: ' + fmtINR(tr.unsettled_cash_inr || 0);

  const reg = tr.regime ? tr.regime.label : 'INITIALIZING';
  document.getElementById('kpiRegime').textContent = reg;
  document.getElementById('kpiGold').textContent = currentTrack === 'V4_4POD'
    ? ('Pod 4 Gold-INR: ' + (tr.pod4_gold_active ? 'ACTIVE (20% GOLDBEES)' : 'TIER-2 TREASURY (LIQUIDCASE)'))
    : 'Frozen v3.0 (No Pod 4)';

  document.getElementById('kpiTax').textContent = fmtINR(tr.total_tax_accrued_inr);
  document.getElementById('kpiCosts').textContent = 'Charges + DP: ' + fmtINR(tr.total_charges_inr + tr.total_dp_inr);

  document.getElementById('levVal').textContent = tr.combined_leverage.toFixed(2) + '×';
  document.getElementById('levBar').style.width = Math.min(100, (tr.combined_leverage / 2.5) * 100) + '%';
  document.getElementById('p3Notional').textContent = fmtINR(tr.pod3_overnight_notional_inr);
  document.getElementById('p3Blocked').textContent = fmtINR(tr.blocked_mtf_margin_inr);
  document.getElementById('p3Pnl').textContent = fmtINR(tr.pod3_unrealised_pnl_inr);
  document.getElementById('usableCash').textContent = fmtINR(tr.free_cash_inr * 0.90);

  document.getElementById('holdCount').textContent = tr.holdings.length;
  const hb = document.getElementById('holdingsBody');
  hb.innerHTML = tr.holdings.map(h => {
    const c = h.pnl_inr >= 0 ? 'pos' : 'neg';
    return `<tr>
      <td><strong>${h.symbol}</strong></td>
      <td><span class="pod-pill ${h.pod}">${h.pod}</span></td>
      <td class="num">${h.qty}</td>
      <td class="num">${fmtINR(h.avg_price)}</td>
      <td class="num">${fmtINR(h.ltp)}</td>
      <td class="num">${fmtINR(h.value_inr)}</td>
      <td class="num ${c}">${fmtINR(h.pnl_inr)}</td>
      <td class="num ${c}">${h.pnl_pct >= 0 ? '+' : ''}${h.pnl_pct}%</td>
      <td class="num">${h.holding_days}d</td>
    </tr>`;
  }).join('') || '<tr><td colspan="9" style="text-align:center;color:var(--muted);">No active positions yet — click Run Shadow Cycle.</td></tr>';

  const bb = document.getElementById('blotterBody');
  bb.innerHTML = (data.blotter || []).slice(0, 25).map(b => `<tr>
    <td>${b.trade_date}</td>
    <td>${b.track}</td>
    <td class="${(b.side || '').startsWith('BUY') ? 'pos' : 'neg'}"><strong>${b.side}</strong></td>
    <td>${b.symbol}</td>
    <td class="num">${b.qty}</td>
    <td class="num">${fmtINR(b.fill_price_inr)}</td>
    <td class="num">${fmtINR((b.charges_inr || 0) + (b.dp_inr || 0))}</td>
    <td class="mono">${(b.entry_hash || '').slice(0, 10)}…</td>
  </tr>`).join('') || '<tr><td colspan="8" style="text-align:center;color:var(--muted);">No virtual fills recorded yet.</td></tr>';

  const tb = document.getElementById('taxBody');
  tb.innerHTML = (tr.tax_schedule || []).map(r => `<tr>
    <td>${r.fy}</td>
    <td class="num">${fmtINR(r.taxable_stcg_inr || 0)}</td>
    <td class="num">${fmtINR(r.taxable_ltcg_inr || 0)}</td>
    <td class="num">${fmtINR(r.gross_slab_inr || 0)}</td>
    <td class="num"><strong>${fmtINR(r.total_tax_inr || 0)}</strong></td>
  </tr>`).join('') || '<tr><td colspan="5" style="text-align:center;color:var(--muted);">No realised FY tax events yet.</td></tr>';

  // Equity curve chart
  const navs = data.nav_history || [];
  const labels = navs.map(n => n.date);
  const v4Series = navs.map(n => n.v4_ret_pct);
  const v3Series = navs.map(n => n.v3_ret_pct);
  const n50Series = navs.map(n => n.nifty50_ret_pct);
  const ctx = document.getElementById('navChart').getContext('2d');
  if (chart) chart.destroy();
  chart = new Chart(ctx, {
    type: 'line',
    data: {
      labels,
      datasets: [
        { label: '4-Pod v4.0 (%)', data: v4Series, borderColor: '#10b981', tension: 0.2, borderWidth: 2 },
        { label: 'Frozen v3.0 (%)', data: v3Series, borderColor: '#3b82f6', tension: 0.2, borderWidth: 2 },
        { label: 'Nifty 50 (%)', data: n50Series, borderColor: '#94a3b8', borderDash: [4,4], tension: 0.2, borderWidth: 1.5 }
      ]
    },
    options: {
      plugins: { legend: { labels: { color: '#cbd5e1' } } },
      scales: {
        x: { ticks: { color: '#94a3b8' }, grid: { color: '#1e293b' } },
        y: { ticks: { color: '#94a3b8' }, grid: { color: '#1e293b' } }
      }
    }
  });
  const eb = document.getElementById('eventsBody');
  if (eb) {
    eb.innerHTML = (data.events || []).slice(0, 15).map(e => {
      const cls = e.severity === 'ERROR' ? 'neg' : (e.severity === 'WARNING' ? 'amber' : 'muted');
      const det = JSON.stringify(e.details || {}).slice(0, 140);
      return `<tr>
        <td class="mono">${(e.timestamp_utc || '').replace('T', ' ').replace('Z', '')}</td>
        <td class="${cls}"><strong>${e.severity || 'INFO'}</strong></td>
        <td>${e.event_type || ''}</td>
        <td class="mono">${det}</td>
      </tr>`;
    }).join('') || '<tr><td colspan="4" style="text-align:center;color:var(--muted);">No operational events logged yet.</td></tr>';
  }
}

async function submitToken() {
  const val = document.getElementById('reqTokenInput').value.trim();
  if (!val) return;
  document.getElementById('toast').textContent = 'Exchanging Kite token...';
  const res = await fetch('/api/kite_token', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({request_token: val}) });
  if (res.status === 401) { window.location.replace('/login'); return; }
  const j = await res.json();
  document.getElementById('toast').textContent = j.ok ? 'Kite Connected!' : ('Error: ' + j.error);
  document.getElementById('reqTokenInput').value = '';
  fetchState();
}

async function runEodSync(sendTg) {
  const label = sendTg ? 'Refresh EOD mark-to-market snapshot & send Telegram briefing (ZERO trades)?' : 'Refresh EOD mark-to-market snapshot (ZERO trades)?';
  if (!window.confirm(label)) return;
  document.getElementById('toast').textContent = sendTg ? 'Refreshing EOD + Telegram...' : 'Refreshing EOD mark...';
  const res = await fetch('/api/run_cycle', {
    method: 'POST',
    headers: {'Content-Type':'application/json'},
    body: JSON.stringify({cycle_mode: 'eod_sync', send_telegram: sendTg})
  });
  if (res.status === 401) { window.location.replace('/login'); return; }
  const j = await res.json();
  document.getElementById('toast').textContent = `EOD Synced (${j.trade_date}, ${j.fills_count} fills)`;
  fetchState();
}

async function doLogout() {
  await fetch('/api/logout', { method: 'POST' });
  window.location.replace('/login');
}

fetchState();
setInterval(fetchState, 30000);
</script>
</body>
</html>
"""


def build_api_state(auth_enabled: bool = False) -> dict[str, Any]:
    state = load_broker_state(VP_STATE_PATH)
    kite = check_kite_status()
    watch = set(["NIFTY50", "GOLDBEES", "JUNIORBEES", "NIFTYBEES", "BANKBEES", "LIQUIDCASE"])
    for tr in state["tracks"].values():
        watch.update(tr["positions"].keys())
    live_ltps = fetch_kite_ltps(sorted(watch)) if kite.get("connected") else {}
    as_of = state.get("last_bhavcopy_date") or "2026-12-22"

    tracks_out = {
        tid: compute_track_valuation(tr, live_ltps, as_of)
        for tid, tr in state["tracks"].items()
    }
    blotter = []
    for bp in (VP_BLOTTER_V4_PATH, VP_BLOTTER_V3_PATH):
        if bp.exists():
            lines = [ln for ln in bp.read_text(encoding="utf-8").splitlines() if ln.strip()]
            blotter.extend(json.loads(ln) for ln in lines[-30:])
    blotter.sort(key=lambda x: x.get("timestamp_utc", ""), reverse=True)
    nav_history = []
    if VP_NAV_PATH.exists():
        nav_history = [json.loads(ln) for ln in VP_NAV_PATH.read_text(encoding="utf-8").splitlines() if ln.strip()]
    events = []
    if VP_EVENTS_PATH.exists():
        ev_lines = [ln for ln in VP_EVENTS_PATH.read_text(encoding="utf-8").splitlines() if ln.strip()]
        events = [json.loads(ln) for ln in ev_lines[-20:]]
        events.reverse()

    return {
        "mode": MODE,
        "auth_enabled": bool(auth_enabled),
        "kite": kite,
        "login_url": get_kite_login_url(),
        "last_bhavcopy_date": state.get("last_bhavcopy_date"),
        "tracks": tracks_out,
        "blotter": blotter,
        "nav_history": nav_history,
        "events": events,
    }


class DashboardHandler(BaseHTTPRequestHandler):
    def _auth_manager(self) -> DashboardAuthManager | None:
        return getattr(self.server, "auth_manager", None)

    def _is_https_request(self) -> bool:
        auth = self._auth_manager()
        if auth and auth.secure_cookie:
            return True
        proto = (self.headers.get("X-Forwarded-Proto") or "").split(",")[0].strip().lower()
        return proto == "https"

    def _client_ip(self) -> str:
        peer = self.client_address[0] if self.client_address else "unknown"
        # Only trust proxy-forwarded client IP headers when the reverse proxy/tunnel connects via loopback
        if peer in LOOPBACK_HOSTS:
            cf_ip = (self.headers.get("CF-Connecting-IP") or "").strip()
            if cf_ip:
                return cf_ip
            xff = (self.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
            if xff:
                return xff
        return peer

    def _get_session_cookie(self) -> str:
        raw = self.headers.get("Cookie", "")
        if not raw:
            return ""
        c = SimpleCookie()
        try:
            c.load(raw)
        except Exception:
            return ""
        morsel = c.get(SESSION_COOKIE_NAME)
        return morsel.value if morsel else ""

    def _is_authenticated(self) -> bool:
        auth = self._auth_manager()
        if not auth or not auth.enabled:
            return True
        tok = self._get_session_cookie()
        return auth.verify_session_token(tok) is not None

    def _format_session_cookie(self, token: str, max_age: int) -> str:
        parts = [
            f"{SESSION_COOKIE_NAME}={token}",
            "Path=/",
            "HttpOnly",
            "SameSite=Lax",
            f"Max-Age={int(max_age)}",
        ]
        if self._is_https_request():
            parts.append("Secure")
        return "; ".join(parts)

    def _send_security_headers(self, no_store: bool = True) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        if no_store:
            self.send_header("Cache-Control", "no-store")

    def _send_html(self, html: str, code: int = 200, extra_headers: list[tuple[str, str]] | None = None) -> None:
        raw = html.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self._send_security_headers(no_store=True)
        for k, v in (extra_headers or []):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)

    def _send_json(self, obj: Any, code: int = 200, extra_headers: list[tuple[str, str]] | None = None) -> None:
        raw = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self._send_security_headers(no_store=True)
        for k, v in (extra_headers or []):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)

    def _send_redirect(self, location: str, extra_headers: list[tuple[str, str]] | None = None) -> None:
        self.send_response(302)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self._send_security_headers(no_store=True)
        for k, v in (extra_headers or []):
            self.send_header(k, v)
        self.end_headers()

    def _read_json_body(self) -> tuple[dict[str, Any] | None, int | None]:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return None, 400
        if length < 0 or length > MAX_REQUEST_BODY_BYTES:
            return None, 413
        if length == 0:
            return {}, None
        try:
            data = json.loads(self.rfile.read(length).decode("utf-8"))
            if not isinstance(data, dict):
                return None, 400
            return data, None
        except Exception:
            return None, 400

    def log_message(self, format: str, *args: Any) -> None:
        return  # quiet server logs

    def do_GET(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path
        auth = self._auth_manager()
        auth_enabled = bool(auth and auth.enabled)

        if path == "/healthz":
            self._send_json({"ok": True, "mode": MODE, "auth_enabled": auth_enabled})
            return

        if path == "/login":
            if not auth_enabled or self._is_authenticated():
                self._send_redirect("/")
                return
            self._send_html(LOGIN_HTML)
            return

        if path == "/auth/magic":
            if not auth_enabled:
                self._send_redirect("/")
                return
            qs = urllib.parse.parse_qs(parsed.query)
            tok = (qs.get("token") or [""])[0].strip()
            sess_tok = auth.consume_magic_token(tok) if auth else None
            if not sess_tok:
                self._send_redirect("/login?err=expired")
                return
            cookie = self._format_session_cookie(sess_tok, auth.session_ttl)
            self._send_redirect("/", extra_headers=[("Set-Cookie", cookie)])
            return

        if path == "/":
            if not self._is_authenticated():
                self._send_redirect("/login")
                return
            self._send_html(DASHBOARD_HTML)
            return

        if path == "/api/state":
            if not self._is_authenticated():
                self._send_json({"ok": False, "error": "Authentication required"}, code=401)
                return
            self._send_json(build_api_state(auth_enabled=auth_enabled))
            return

        self.send_error(404)

    def _origin_matches_host(self) -> bool:
        """Verify browser Origin header (when present) matches Host to block cross-site POST CSRF."""
        origin = (self.headers.get("Origin") or "").strip()
        if not origin:
            return True
        host = (self.headers.get("X-Forwarded-Host") or self.headers.get("Host") or "").split(",")[0].strip().lower()
        if not host:
            return False
        parsed_o = urllib.parse.urlsplit(origin)
        return parsed_o.netloc.lower() == host

    def do_POST(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path
        auth = self._auth_manager()
        auth_enabled = bool(auth and auth.enabled)

        if not self._origin_matches_host():
            self._send_json({"ok": False, "error": "Cross-origin request rejected"}, code=403)
            return

        if path == "/api/login":
            body, err_code = self._read_json_body()
            if err_code is not None or body is None:
                self._send_json({"ok": False, "error": "Invalid JSON body"}, code=err_code or 400)
                return
            if not auth_enabled or auth is None:
                self._send_json({"ok": True, "auth_enabled": False})
                return
            ok, status, val = auth.authenticate_credentials(
                str(body.get("username", "")),
                str(body.get("password", "")),
                client_ip=self._client_ip(),
            )
            if not ok:
                extra = []
                if status == 429:
                    _, retry_after = auth.check_rate_limit(self._client_ip())
                    extra.append(("Retry-After", str(retry_after)))
                self._send_json({"ok": False, "error": val}, code=status, extra_headers=extra)
                return
            cookie = self._format_session_cookie(val, auth.session_ttl)
            self._send_json({"ok": True, "username": auth.username}, code=200, extra_headers=[("Set-Cookie", cookie)])
            return

        if path == "/api/logout":
            if auth and auth.enabled:
                tok = self._get_session_cookie()
                if tok:
                    auth.revoke_session_token(tok)
            cookie = self._format_session_cookie("", 0)
            self._send_json({"ok": True}, code=200, extra_headers=[("Set-Cookie", cookie)])
            return

        if not self._is_authenticated():
            self._send_json({"ok": False, "error": "Authentication required"}, code=401)
            return

        body, err_code = self._read_json_body()
        if err_code is not None or body is None:
            self._send_json({"ok": False, "error": "Invalid JSON body"}, code=err_code or 400)
            return

        if path == "/api/kite_token":
            self._send_json(exchange_kite_request_token(str(body.get("request_token", ""))))
        elif path == "/api/run_cycle":
            # Default to safe read-only eod_sync so UI taps can NEVER trigger accidental off-schedule trades
            req_mode = str(body.get("cycle_mode") or "eod_sync")
            if req_mode not in ("eod_sync",):
                self._send_json(
                    {"ok": False, "error": "Only read-only eod_sync is permitted from the web terminal"},
                    code=403,
                )
                return
            import subprocess

            cmd = [sys.executable, "-m", "src.apex_india_virtual_broker", "--cycle-mode", "eod_sync"]
            if bool(body.get("refresh_nse", False)):
                cmd.append("--refresh-nse")
            if bool(body.get("send_telegram", False)):
                cmd.append("--send-telegram")
            proc = subprocess.run(cmd, cwd=str(REPO), capture_output=True, text=True, timeout=300)
            if proc.returncode != 0:
                self._send_json({"ok": False, "error": (proc.stderr or proc.stdout or "eod_sync failed")[-300:]}, code=500)
                return
            st = load_broker_state(VP_STATE_PATH)
            self._send_json({"ok": True, "cycle_mode": "eod_sync", "trade_date": st.get("last_bhavcopy_date"), "fills_count": 0})
        else:
            self.send_error(404)


def create_dashboard_server(
    host: str = "127.0.0.1",
    port: int = 8501,
    require_auth: bool = False,
    no_auth_local: bool = False,
    secure_cookie: bool = False,
    secrets_path: Path = DEFAULT_EXTERNAL_SECRETS,
) -> ThreadingHTTPServer:
    """Create a configured ThreadingHTTPServer with fail-closed remote authentication."""
    auth_mgr = DashboardAuthManager.from_config(
        host=host,
        require_auth=require_auth,
        no_auth_local=no_auth_local,
        secure_cookie=secure_cookie,
        secrets_path=secrets_path,
    )
    srv = ThreadingHTTPServer((host, port), DashboardHandler)
    srv.auth_manager = auth_mgr  # type: ignore[attr-defined]
    return srv


def main() -> None:
    ap = argparse.ArgumentParser(description="APEX-India Virtual Trading Web Terminal (Paper Only)")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8501)
    ap.add_argument("--require-auth", action="store_true", help="Require login even on loopback (recommended behind Cloudflare Tunnel)")
    ap.add_argument("--no-auth-local", action="store_true", help="Disable login on 127.0.0.1 only (ignored on non-loopback hosts)")
    ap.add_argument("--secure-cookie", action="store_true", help="Always set Secure flag on session cookies (auto-enabled on X-Forwarded-Proto: https)")
    ap.add_argument("--set-password", action="store_true", help="Interactively set dashboard username & password hash in external secrets")
    ap.add_argument("--username", default="admin", help="Username for --set-password (default: admin)")
    ap.add_argument("--public-url", default=None, help="Optional HTTPS dashboard URL to store for Telegram /dashboard magic links")
    ap.add_argument("--secrets-path", type=Path, default=DEFAULT_EXTERNAL_SECRETS)
    args = ap.parse_args()

    if args.set_password:
        pw1 = getpass.getpass(f"New dashboard password for '{args.username}' (min 10 chars): ")
        pw2 = getpass.getpass("Confirm dashboard password: ")
        if pw1 != pw2:
            print("Error: passwords do not match.", file=sys.stderr)
            sys.exit(1)
        res = configure_dashboard_login(args.username, pw1, secrets_path=args.secrets_path, public_url=args.public_url)
        print(f"Saved PBKDF2-SHA256 dashboard login for '{res['username']}' -> {res['secrets_path']} (outside Git)")
        if res["public_url"]:
            print(f"Saved DASHBOARD_PUBLIC_URL -> {res['public_url']} (Telegram /dashboard magic links enabled)")
        return

    srv = create_dashboard_server(
        host=args.host,
        port=args.port,
        require_auth=args.require_auth,
        no_auth_local=args.no_auth_local,
        secure_cookie=args.secure_cookie,
        secrets_path=args.secrets_path,
    )
    auth_state = "AUTH REQUIRED" if srv.auth_manager.enabled else "LOCAL-ONLY (NO AUTH)"  # type: ignore[attr-defined]
    print(f"APEX-India Virtual Trading Terminal LIVE at http://{args.host}:{args.port} ({MODE} | {auth_state})")
    srv.serve_forever()


if __name__ == "__main__":
    main()

