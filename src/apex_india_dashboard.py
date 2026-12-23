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
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover" />
<meta name="theme-color" content="#0A0B0E" />
<meta name="apple-mobile-web-app-capable" content="yes" />
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent" />
<title>Sign in · MaaghaWon</title>
<link rel="preconnect" href="https://fonts.googleapis.com" />
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;600&display=swap" rel="stylesheet" />
<style>
  :root {
    --bg: #0A0B0E; --surface: #111318; --surface-2: #171A21;
    --border: rgba(255, 255, 255, 0.08); --border-hi: rgba(255, 255, 255, 0.16);
    --text: #F3F4F6; --text-2: #9CA3AF; --muted: #6B7280;
    --accent: #38BDF8; --green: #10B981; --red: #F43F5E;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; min-height: 100vh; background: var(--bg); color: var(--text);
    font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif;
    display: flex; align-items: center; justify-content: center; padding: 24px;
    -webkit-font-smoothing: antialiased;
  }
  .card {
    width: 100%; max-width: 396px; background: var(--surface);
    border: 1px solid var(--border); border-radius: 14px; padding: 32px 28px;
    box-shadow: 0 24px 48px rgba(0, 0, 0, 0.45);
  }
  .mark {
    display: flex; align-items: center; gap: 10px; margin-bottom: 20px;
  }
  .mark-icon {
    width: 32px; height: 32px; border-radius: 8px; background: var(--surface-2);
    border: 1px solid var(--border-hi); display: flex; align-items: center; justify-content: center;
    color: var(--text); font-weight: 700; font-size: 14px; letter-spacing: -0.02em;
  }
  .brand { font-size: 17px; font-weight: 600; letter-spacing: -0.02em; margin: 0; color: var(--text); }
  .sub { font-family: 'JetBrains Mono', monospace; font-size: 11px; color: var(--muted); margin-top: 2px; }
  .mode-pill {
    display: inline-flex; align-items: center; gap: 7px;
    font-family: 'JetBrains Mono', monospace; font-size: 10.5px; font-weight: 500;
    color: #34D399; background: rgba(16, 185, 129, 0.09); border: 1px solid rgba(16, 185, 129, 0.22);
    padding: 4px 10px; border-radius: 6px; margin-bottom: 22px;
  }
  .dot { width: 6px; height: 6px; border-radius: 50%; background: var(--green); }
  label {
    display: block; font-size: 12px; font-weight: 500; color: var(--text-2); margin: 14px 0 6px 0;
  }
  input {
    width: 100%; background: var(--surface-2); border: 1px solid var(--border);
    color: var(--text); padding: 11px 12px; border-radius: 8px; font-size: 14px;
    font-family: 'Inter', sans-serif; transition: border-color 0.15s, background 0.15s;
  }
  input:focus { outline: none; border-color: var(--accent); background: #1B1F28; }
  button {
    width: 100%; margin-top: 22px; padding: 11px 16px; border-radius: 8px; border: none;
    background: #F3F4F6; color: #0A0B0E; font-family: 'Inter', sans-serif;
    font-size: 13.5px; font-weight: 600; cursor: pointer; transition: opacity 0.15s, transform 0.1s;
  }
  button:hover { opacity: 0.92; }
  button:active { transform: translateY(0.5px); }
  button:disabled { opacity: 0.55; cursor: not-allowed; }
  #err {
    margin-top: 12px; font-size: 12px; color: var(--red); min-height: 18px; line-height: 1.4;
  }
  .hint {
    margin-top: 18px; padding-top: 16px; border-top: 1px solid var(--border);
    font-size: 12px; color: var(--muted); line-height: 1.5;
  }
  .hint code {
    font-family: 'JetBrains Mono', monospace; font-size: 11px; color: var(--text-2);
    background: var(--surface-2); padding: 1px 5px; border-radius: 4px;
  }
</style>
</head>
<body>
<div class="card">
  <div class="mark">
    <div class="mark-icon">M</div>
    <div>
      <h1 class="brand">MaaghaWon</h1>
      <div class="sub">APEX-INDIA VIRTUAL TERMINAL</div>
    </div>
  </div>
  <div class="mode-pill"><span class="dot"></span>PAPER SHADOW · ZERO LIVE ORDERS</div>
  <form id="loginForm" method="post" action="/api/login" onsubmit="doLogin(event)">
    <label for="username">Username</label>
    <input id="username" name="username" type="text" autocomplete="username" autocapitalize="none" spellcheck="false" required />
    <label for="password">Password</label>
    <input id="password" name="password" type="password" autocomplete="current-password" required />
    <button id="submitBtn" type="submit">Sign in</button>
    <div id="err"></div>
  </form>
  <div class="hint">
    Save credentials in your device password manager for one-tap Face ID sign-in, or request a single-use link via <code>/dashboard</code> on Telegram.
  </div>
</div>
<script>
const params = new URLSearchParams(window.location.search);
if (params.get('err') === 'expired') {
  document.getElementById('err').textContent = 'Magic link expired or already used. Sign in below or send /dashboard on Telegram.';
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
      err.textContent = j.error || 'Invalid credentials.';
      btn.disabled = false;
      btn.textContent = 'Sign in';
    }
  } catch (e) {
    err.textContent = 'Connection failed. Please retry.';
    btn.disabled = false;
    btn.textContent = 'Sign in';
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
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover" />
<meta name="theme-color" content="#0A0B0E" />
<meta name="apple-mobile-web-app-capable" content="yes" />
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent" />
<title>MaaghaWon · APEX-INDIA VIRTUAL TERMINAL</title>
<link rel="preconnect" href="https://fonts.googleapis.com" />
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;600&display=swap" rel="stylesheet" />
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.3/dist/chart.umd.min.js"></script>
<style>
  :root {
    --bg: #0A0B0E;
    --surface: #111318;
    --surface-2: #171A21;
    --surface-3: #1E222B;
    --border: rgba(255, 255, 255, 0.08);
    --border-hi: rgba(255, 255, 255, 0.15);
    --text: #F3F4F6;
    --text-2: #9CA3AF;
    --muted: #6B7280;
    --accent: #38BDF8;
    --green: #10B981;
    --green-bg: rgba(16, 185, 129, 0.10);
    --red: #F43F5E;
    --red-bg: rgba(244, 63, 94, 0.10);
    --amber: #F59E0B;
    --amber-bg: rgba(245, 158, 11, 0.10);
    --sky-bg: rgba(56, 189, 248, 0.10);
  }
  * { box-sizing: border-box; }
  html, body {
    margin: 0; background: var(--bg); color: var(--text);
    font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif;
    -webkit-font-smoothing: antialiased;
  }
  body { min-height: 100vh; padding-bottom: 48px; }
  .mono { font-family: 'JetBrains Mono', ui-monospace, monospace; font-variant-numeric: tabular-nums; }
  .num { text-align: right; font-family: 'JetBrains Mono', ui-monospace, monospace; font-variant-numeric: tabular-nums; }
  .pos { color: var(--green); }
  .neg { color: var(--red); }
  .amber { color: var(--amber); }
  .sky { color: var(--accent); }
  .muted { color: var(--muted); }

  /* Top Utility Header */
  .topbar {
    position: sticky; top: 0; z-index: 50;
    background: rgba(10, 11, 14, 0.88); backdrop-filter: blur(14px);
    border-bottom: 1px solid var(--border);
  }
  .topbar-inner {
    max-width: 1360px; margin: 0 auto; padding: 0 20px; height: 56px;
    display: flex; align-items: center; justify-content: space-between; gap: 16px;
  }
  .sync-bar {
    height: 2px; width: 100%; background: transparent; overflow: hidden;
  }
  .sync-bar.active::after {
    content: ""; display: block; height: 100%; width: 35%; background: var(--accent);
    animation: syncSlide 0.8s ease-in-out infinite;
  }
  @keyframes syncSlide { 0% { transform: translateX(-100%); } 100% { transform: translateX(380%); } }

  .brand-group { display: flex; align-items: center; gap: 10px; min-width: 0; }
  .brand-mark {
    width: 28px; height: 28px; border-radius: 7px; background: var(--surface-2);
    border: 1px solid var(--border-hi); display: flex; align-items: center; justify-content: center;
    font-weight: 700; font-size: 13px; color: var(--text); flex-shrink: 0;
  }
  .brand-name { font-size: 15px; font-weight: 600; letter-spacing: -0.02em; color: var(--text); white-space: nowrap; }
  .brand-sep { color: var(--border-hi); margin: 0 2px; }
  .brand-sub { font-family: 'JetBrains Mono', monospace; font-size: 10.5px; color: var(--muted); white-space: nowrap; }
  .badge {
    display: inline-flex; align-items: center; gap: 6px; padding: 3px 8px; border-radius: 6px;
    font-family: 'JetBrains Mono', monospace; font-size: 10.5px; font-weight: 500; white-space: nowrap;
  }
  .badge-paper { background: var(--green-bg); color: #34D399; border: 1px solid rgba(16, 185, 129, 0.22); }
  .badge-live { background: var(--green-bg); color: #34D399; border: 1px solid rgba(16, 185, 129, 0.25); cursor: pointer; }
  .badge-warn { background: var(--amber-bg); color: #FBBF24; border: 1px solid rgba(245, 158, 11, 0.25); cursor: pointer; }
  .badge-dot { width: 6px; height: 6px; border-radius: 50%; background: currentColor; }

  .top-right { display: flex; align-items: center; gap: 10px; flex-shrink: 0; }
  .clock-pill {
    display: flex; align-items: center; gap: 8px; padding: 5px 10px; border-radius: 7px;
    background: var(--surface); border: 1px solid var(--border); font-size: 11.5px; color: var(--text-2);
  }
  .clock-pill strong { color: var(--text); font-weight: 500; }

  /* Segmented Track Switcher */
  .seg-ctrl {
    display: inline-flex; background: var(--surface); border: 1px solid var(--border);
    border-radius: 8px; padding: 2px; gap: 2px;
  }
  .seg-btn {
    border: none; background: transparent; color: var(--text-2); font-family: 'Inter', sans-serif;
    font-size: 12px; font-weight: 500; padding: 5px 11px; border-radius: 6px; cursor: pointer;
    transition: background 0.15s, color 0.15s; white-space: nowrap;
  }
  .seg-btn:hover { color: var(--text); }
  .seg-btn.active { background: var(--surface-3); color: var(--text); box-shadow: 0 1px 2px rgba(0,0,0,0.3); }

  .icon-btn {
    display: inline-flex; align-items: center; gap: 6px; padding: 6px 10px; border-radius: 7px;
    background: var(--surface); border: 1px solid var(--border); color: var(--text-2);
    font-family: 'Inter', sans-serif; font-size: 12px; font-weight: 500; cursor: pointer;
    transition: border-color 0.15s, color 0.15s, background 0.15s; text-decoration: none;
  }
  .icon-btn:hover { border-color: var(--border-hi); color: var(--text); background: var(--surface-2); }
  .icon-btn.primary { background: #F3F4F6; color: #0A0B0E; border-color: #F3F4F6; font-weight: 600; }
  .icon-btn.primary:hover { opacity: 0.9; background: #F3F4F6; color: #0A0B0E; }

  /* Primary Tab Navigation */
  .nav-strip {
    background: var(--bg); border-bottom: 1px solid var(--border);
    position: sticky; top: 58px; z-index: 40;
  }
  .nav-inner {
    max-width: 1360px; margin: 0 auto; padding: 0 20px;
    display: flex; align-items: center; justify-content: space-between; gap: 16px;
    overflow-x: auto; scrollbar-width: none;
  }
  .nav-inner::-webkit-scrollbar { display: none; }
  .nav-tabs { display: flex; align-items: center; gap: 4px; }
  .nav-tab {
    position: relative; display: inline-flex; align-items: center; gap: 7px;
    padding: 12px 14px; border: none; background: transparent; color: var(--text-2);
    font-family: 'Inter', sans-serif; font-size: 13px; font-weight: 500; cursor: pointer;
    white-space: nowrap; transition: color 0.15s;
  }
  .nav-tab:hover { color: var(--text); }
  .nav-tab.active { color: var(--text); }
  .nav-tab.active::after {
    content: ""; position: absolute; left: 10px; right: 10px; bottom: 0; height: 2px;
    background: var(--text); border-radius: 2px 2px 0 0;
  }
  .tab-count {
    font-family: 'JetBrains Mono', monospace; font-size: 10.5px; padding: 1px 6px;
    border-radius: 999px; background: var(--surface-2); color: var(--text-2);
  }
  .nav-tab.active .tab-count { background: var(--surface-3); color: var(--text); }
  .nav-meta {
    display: flex; align-items: center; gap: 14px; font-size: 11.5px; color: var(--muted); white-space: nowrap;
  }

  /* Main Workspace */
  .main { max-width: 1360px; margin: 0 auto; padding: 20px; }
  .view { display: none; animation: fadeUp 0.16s ease-out; }
  .view.active { display: block; }
  @keyframes fadeUp { from { opacity: 0; transform: translateY(4px); } to { opacity: 1; transform: translateY(0); } }

  /* Cards & Grids */
  .card {
    background: var(--surface); border: 1px solid var(--border); border-radius: 12px;
    padding: 18px 20px;
  }
  .card-hd {
    display: flex; align-items: center; justify-content: space-between; gap: 12px;
    margin-bottom: 14px; flex-wrap: wrap;
  }
  .card-title { font-size: 13px; font-weight: 600; color: var(--text); letter-spacing: -0.01em; margin: 0; }
  .card-sub { font-size: 12px; color: var(--muted); }

  .grid-4 { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 14px; margin-bottom: 16px; }
  .grid-main { display: grid; grid-template-columns: 1.85fr 1fr; gap: 16px; margin-bottom: 16px; }
  .grid-2 { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; margin-bottom: 16px; }
  .grid-pods { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 14px; }

  .kpi-label { font-size: 12px; font-weight: 500; color: var(--text-2); display: flex; justify-content: space-between; align-items: center; }
  .kpi-val {
    font-family: 'JetBrains Mono', monospace; font-variant-numeric: tabular-nums;
    font-size: 24px; font-weight: 600; letter-spacing: -0.02em; color: var(--text); margin: 8px 0 6px 0;
  }
  .kpi-foot { font-size: 12px; color: var(--muted); line-height: 1.45; }
  .delta-pill {
    font-family: 'JetBrains Mono', monospace; font-size: 11px; font-weight: 600;
    padding: 2px 7px; border-radius: 5px;
  }
  .delta-pos { background: var(--green-bg); color: var(--green); }
  .delta-neg { background: var(--red-bg); color: var(--red); }

  /* Pod Cards */
  .pod-card {
    background: var(--surface); border: 1px solid var(--border); border-radius: 10px;
    padding: 14px 16px; display: flex; flex-direction: column; gap: 8px;
  }
  .pod-top { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
  .pod-name { font-size: 12.5px; font-weight: 600; color: var(--text); }
  .pod-status {
    font-family: 'JetBrains Mono', monospace; font-size: 10.5px; font-weight: 500;
    padding: 2px 7px; border-radius: 5px; background: var(--surface-2); color: var(--text-2);
  }
  .pod-status.on { background: var(--green-bg); color: var(--green); }
  .pod-status.hot { background: var(--sky-bg); color: var(--accent); }
  .pod-status.warn { background: var(--amber-bg); color: var(--amber); }
  .pod-desc { font-size: 12px; color: var(--muted); line-height: 1.4; }
  .pod-metric { font-family: 'JetBrains Mono', monospace; font-size: 13px; font-weight: 600; color: var(--text); }

  /* Segmented Allocation & Leverage Bars */
  .alloc-bar {
    display: flex; height: 10px; width: 100%; border-radius: 999px; overflow: hidden;
    background: var(--surface-2); gap: 2px; margin: 10px 0 12px 0;
  }
  .alloc-seg { height: 100%; transition: width 0.35s ease; }
  .alloc-legend { display: flex; flex-wrap: wrap; gap: 14px; font-size: 12px; color: var(--text-2); }
  .legend-item { display: inline-flex; align-items: center; gap: 6px; }
  .legend-swatch { width: 8px; height: 8px; border-radius: 2px; }

  .meter-track {
    position: relative; height: 10px; width: 100%; border-radius: 999px;
    background: var(--surface-2); overflow: hidden; margin: 12px 0 8px 0;
  }
  .meter-fill {
    height: 100%; border-radius: 999px; background: var(--accent); transition: width 0.4s ease, background 0.3s ease;
  }
  .meter-ticks {
    display: flex; justify-content: space-between; font-family: 'JetBrains Mono', monospace;
    font-size: 10.5px; color: var(--muted);
  }

  /* Tables */
  .toolbar { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; margin-bottom: 14px; }
  .filter-pills { display: flex; gap: 6px; flex-wrap: wrap; }
  .pill-btn {
    padding: 5px 10px; border-radius: 6px; border: 1px solid var(--border); background: var(--surface-2);
    color: var(--text-2); font-size: 12px; font-weight: 500; cursor: pointer; transition: all 0.15s;
  }
  .pill-btn:hover { color: var(--text); border-color: var(--border-hi); }
  .pill-btn.active { background: var(--text); color: var(--bg); border-color: var(--text); font-weight: 600; }

  .search-input {
    background: var(--surface-2); border: 1px solid var(--border); color: var(--text);
    padding: 7px 11px; border-radius: 7px; font-size: 12.5px; width: 220px;
    font-family: 'Inter', sans-serif;
  }
  .search-input:focus { outline: none; border-color: var(--accent); }

  .table-wrap { overflow-x: auto; }
  table { width: 100%; border-collapse: collapse; font-size: 12.5px; }
  th {
    text-align: left; padding: 10px 12px; font-size: 11px; font-weight: 600; color: var(--muted);
    text-transform: uppercase; letter-spacing: 0.04em; border-bottom: 1px solid var(--border);
    white-space: nowrap; user-select: none;
  }
  th.sortable { cursor: pointer; }
  th.sortable:hover { color: var(--text); }
  td {
    padding: 11px 12px; border-bottom: 1px solid var(--border); color: var(--text); white-space: nowrap;
  }
  tbody tr:last-child td { border-bottom: none; }
  tbody tr:hover { background: rgba(255, 255, 255, 0.025); }
  .flash-up { animation: flashGreen 0.7s ease; }
  .flash-dn { animation: flashRed 0.7s ease; }
  @keyframes flashGreen { 0% { background: rgba(16, 185, 129, 0.22); } 100% { background: transparent; } }
  @keyframes flashRed { 0% { background: rgba(244, 63, 94, 0.22); } 100% { background: transparent; } }

  .pod-tag {
    font-family: 'JetBrains Mono', monospace; font-size: 10.5px; font-weight: 500;
    padding: 2px 7px; border-radius: 5px; display: inline-block;
  }
  .POD1 { background: rgba(56, 189, 248, 0.12); color: #38BDF8; }
  .POD2 { background: rgba(167, 139, 250, 0.12); color: #C4B5FD; }
  .POD4_GOLD { background: rgba(245, 158, 11, 0.12); color: #FBBF24; }
  .TREASURY_LIQUIDCASE { background: rgba(16, 185, 129, 0.12); color: #34D399; }

  .hash-btn {
    background: transparent; border: none; color: var(--muted); font-family: 'JetBrains Mono', monospace;
    font-size: 11.5px; cursor: pointer; padding: 2px 4px; border-radius: 4px;
  }
  .hash-btn:hover { color: var(--text); background: var(--surface-2); }

  /* Key-Value List */
  .kv-list { display: flex; flex-direction: column; }
  .kv-row {
    display: flex; justify-content: space-between; align-items: center; gap: 12px;
    padding: 10px 0; border-bottom: 1px solid var(--border); font-size: 13px;
  }
  .kv-row:last-child { border-bottom: none; }
  .kv-k { color: var(--text-2); }
  .kv-v { font-family: 'JetBrains Mono', monospace; font-weight: 500; color: var(--text); text-align: right; }

  /* Schedule Timeline */
  .timeline { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 10px; margin-bottom: 16px; }
  .slot {
    padding: 12px; border-radius: 9px; background: var(--surface-2); border: 1px solid var(--border);
  }
  .slot.next { border-color: var(--accent); background: rgba(56, 189, 248, 0.06); }
  .slot-time { font-family: 'JetBrains Mono', monospace; font-size: 13px; font-weight: 600; color: var(--text); }
  .slot-name { font-size: 12px; font-weight: 500; color: var(--text-2); margin-top: 4px; }
  .slot-desc { font-size: 11px; color: var(--muted); margin-top: 3px; line-height: 1.35; }

  /* Form Row */
  .form-row { display: flex; gap: 10px; flex-wrap: wrap; align-items: center; margin-top: 12px; }
  .form-row input {
    flex: 1; min-width: 220px; background: var(--surface-2); border: 1px solid var(--border);
    color: var(--text); padding: 9px 12px; border-radius: 8px; font-family: 'JetBrains Mono', monospace; font-size: 12.5px;
  }
  .form-row input:focus { outline: none; border-color: var(--accent); }

  /* Toast Notification */
  .toast {
    position: fixed; bottom: 20px; right: 20px; z-index: 100;
    background: var(--surface-3); border: 1px solid var(--border-hi); color: var(--text);
    padding: 10px 14px; border-radius: 9px; font-size: 12.5px;
    box-shadow: 0 12px 32px rgba(0,0,0,0.45); opacity: 0; pointer-events: none;
    transform: translateY(8px); transition: opacity 0.2s, transform 0.2s;
  }
  .toast.show { opacity: 1; transform: translateY(0); }

  /* Responsive */
  @media (max-width: 1080px) {
    .grid-4, .grid-pods { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    .grid-main, .grid-2 { grid-template-columns: 1fr; }
    .timeline { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  }
  @media (max-width: 720px) {
    .topbar-inner { padding: 0 14px; height: auto; padding-top: 10px; padding-bottom: 10px; flex-wrap: wrap; }
    .brand-sub, .clock-next-wrap, .nav-meta { display: none; }
    .nav-strip { top: 0; position: sticky; }
    .nav-inner { padding: 0 10px; }
    .main { padding: 14px; }
    .grid-4, .grid-pods, .timeline { grid-template-columns: 1fr; }
    .kpi-val { font-size: 21px; }
    .search-input { width: 100%; }
  }
</style>
</head>
<body>

<div class="topbar">
  <div class="topbar-inner">
    <div class="brand-group">
      <div class="brand-mark">M</div>
      <div style="min-width:0;">
        <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
          <span class="brand-name">MaaghaWon</span>
          <span class="brand-sep">/</span>
          <span class="brand-sub">APEX-INDIA VIRTUAL TERMINAL</span>
        </div>
      </div>
      <span class="badge badge-paper"><span class="badge-dot"></span>PAPER SHADOW</span>
      <button id="kiteBadge" class="badge badge-warn" onclick="switchTab('ops')" title="Open Kite Connect settings"><span class="badge-dot"></span>Kite: Connecting</button>
    </div>

    <div class="top-right">
      <div class="clock-pill mono">
        <span id="istClock">--:--:-- IST</span>
        <span class="clock-next-wrap muted">· <strong id="nextEvent">--</strong></span>
      </div>
      <div class="seg-ctrl" role="tablist" aria-label="Portfolio Track">
        <button id="btnTrackV4" class="seg-btn active" onclick="selectTrack('V4_4POD')">V4 Challenger</button>
        <button id="btnTrackV3" class="seg-btn" onclick="selectTrack('V3_FROZEN')">V3 Control</button>
      </div>
      <button id="btnLogout" class="icon-btn" style="display:none;" onclick="doLogout()" title="Sign out">
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><polyline points="16 17 21 12 16 7"/><line x1="21" y1="12" x2="9" y2="12"/></svg>
        <span>Sign out</span>
      </button>
    </div>
  </div>
  <div id="syncBar" class="sync-bar"></div>
</div>

<nav class="nav-strip" aria-label="Terminal sections">
  <div class="nav-inner">
    <div class="nav-tabs">
      <button class="nav-tab active" data-tab="overview" onclick="switchTab('overview')">Overview</button>
      <button class="nav-tab" data-tab="positions" onclick="switchTab('positions')">Positions <span id="tabPosCount" class="tab-count">0</span></button>
      <button class="nav-tab" data-tab="mtf" onclick="switchTab('mtf')">MTF &amp; Margin <span id="tabLevCount" class="tab-count">0.00×</span></button>
      <button class="nav-tab" data-tab="blotter" onclick="switchTab('blotter')">Blotter &amp; Tax</button>
      <button class="nav-tab" data-tab="ops" onclick="switchTab('ops')">Operations <span id="tabOpsCount" class="tab-count">0</span></button>
    </div>
    <div class="nav-meta mono">
      <span>Bhavcopy <strong id="bhavDate" style="color:var(--text-2);">—</strong></span>
      <span id="syncAge">Syncing...</span>
      <span id="pollRate">30s</span>
    </div>
  </div>
</nav>

<main class="main">
  <!-- TAB 1: OVERVIEW -->
  <section id="view-overview" class="view active">
    <div class="grid-4">
      <div class="card">
        <div class="kpi-label">
          <span>Account NAV</span>
          <span id="kpiRetBadge" class="delta-pill delta-pos">+0.00%</span>
        </div>
        <div id="kpiNav" class="kpi-val">₹3,00,000.00</div>
        <div id="kpiPnl" class="kpi-foot">P&amp;L ₹0.00 · Capital ₹3,00,000</div>
      </div>

      <div class="card">
        <div class="kpi-label">
          <span>Settled Free Cash</span>
          <span class="mono muted" style="font-size:11px;">MTF READY</span>
        </div>
        <div id="kpiCash" class="kpi-val">₹0.00</div>
        <div id="kpiInv" class="kpi-foot">Invested ₹0 · T+1 Unsettled ₹0</div>
      </div>

      <div class="card">
        <div class="kpi-label">
          <span>Combined Leverage</span>
          <span id="kpiRegime" class="mono sky" style="font-size:11px;">—</span>
        </div>
        <div id="kpiLev" class="kpi-val">0.00×</div>
        <div class="meter-track" style="height:5px;margin:6px 0;"><div id="kpiLevBar" class="meter-fill" style="width:0%"></div></div>
        <div id="kpiLevSub" class="kpi-foot">Cap 2.50× · Blocked MTF ₹0</div>
      </div>

      <div class="card">
        <div class="kpi-label">
          <span>Accrued Tax &amp; Friction</span>
          <span class="mono muted" style="font-size:11px;">FIFO</span>
        </div>
        <div id="kpiTax" class="kpi-val">₹0.00</div>
        <div id="kpiCosts" class="kpi-foot">Charges+DP ₹0 · MTF Int ₹0</div>
      </div>
    </div>

    <div class="grid-main">
      <div class="card">
        <div class="card-hd">
          <div>
            <h2 class="card-title">Equity Curve vs. Nifty 50</h2>
            <div class="card-sub">Cumulative percentage return since inception</div>
          </div>
          <button class="icon-btn" onclick="fetchState(true)" title="Refresh live telemetry (R)">
            <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><polyline points="23 4 23 10 17 10"/><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/></svg>
            <span>Refresh</span>
          </button>
        </div>
        <div style="position:relative;height:300px;width:100%;">
          <canvas id="navChart"></canvas>
        </div>
      </div>

      <div class="card">
        <div class="card-hd">
          <div>
            <h2 class="card-title">V4 Challenger vs. V3 Control</h2>
            <div class="card-sub">Live prospective head-to-head</div>
          </div>
          <span id="h2hSpreadBadge" class="delta-pill delta-pos">₹0.00</span>
        </div>
        <div class="table-wrap">
          <table>
            <thead>
              <tr><th>Metric</th><th class="num">V4 (4-Pod)</th><th class="num">V3 (Frozen)</th></tr>
            </thead>
            <tbody id="h2hBody"></tbody>
          </table>
        </div>
      </div>
    </div>

    <div class="grid-pods">
      <div class="pod-card">
        <div class="pod-top"><span class="pod-name">Pod 1 · Core Equity</span><span id="pod1Status" class="pod-status">—</span></div>
        <div id="pod1Val" class="pod-metric">₹0.00</div>
        <div id="pod1Desc" class="pod-desc">Ex-Top30 monthly Top-8 momentum with weekly crash shield.</div>
      </div>
      <div class="pod-card">
        <div class="pod-top"><span class="pod-name">Pod 2 · SIP / MTF Sleeve</span><span id="pod2Status" class="pod-status">—</span></div>
        <div id="pod2Val" class="pod-metric">₹0.00</div>
        <div id="pod2Desc" class="pod-desc">JUNIORBEES T-2 to T+5 window; settled free cash for MTF when flat.</div>
      </div>
      <div class="pod-card">
        <div class="pod-top"><span class="pod-name">Pod 3 · Conditional MTF</span><span id="pod3Status" class="pod-status">—</span></div>
        <div id="pod3Val" class="pod-metric">₹0.00</div>
        <div id="pod3Desc" class="pod-desc">1.5× overnight NIFTYBEES / BANKBEES overlay (15:20 to 09:20 IST).</div>
      </div>
      <div class="pod-card">
        <div class="pod-top"><span class="pod-name">Pod 4 · Gold &amp; Treasury</span><span id="pod4Status" class="pod-status">—</span></div>
        <div id="pod4Val" class="pod-metric">₹0.00</div>
        <div id="pod4Desc" class="pod-desc">GOLDBEES above SMA126; structural idle cash parked in LIQUIDCASE.</div>
      </div>
    </div>
  </section>

  <!-- TAB 2: POSITIONS -->
  <section id="view-positions" class="view">
    <div class="card" style="margin-bottom:16px;">
      <div class="card-hd" style="margin-bottom:6px;">
        <div>
          <h2 class="card-title">Capital Deployment</h2>
          <div id="allocSummary" class="card-sub">Breakdown of total virtual NAV across pods and cash</div>
        </div>
      </div>
      <div id="allocBar" class="alloc-bar"></div>
      <div id="allocLegend" class="alloc-legend"></div>
    </div>

    <div class="card">
      <div class="toolbar">
        <div class="filter-pills" id="podFilterPills">
          <button class="pill-btn active" onclick="setPodFilter('ALL', this)">All</button>
          <button class="pill-btn" onclick="setPodFilter('POD1', this)">Pod 1</button>
          <button class="pill-btn" onclick="setPodFilter('POD2', this)">Pod 2</button>
          <button class="pill-btn" onclick="setPodFilter('POD4_GOLD', this)">Pod 4 Gold</button>
          <button class="pill-btn" onclick="setPodFilter('TREASURY_LIQUIDCASE', this)">LIQUIDCASE</button>
        </div>
        <input id="posSearch" class="search-input" type="search" placeholder="Filter symbol..." oninput="renderPositions()" />
      </div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th class="sortable" onclick="sortPositions('symbol')">Symbol</th>
              <th class="sortable" onclick="sortPositions('pod')">Pod</th>
              <th class="num sortable" onclick="sortPositions('qty')">Qty</th>
              <th class="num sortable" onclick="sortPositions('avg_price')">Avg ₹</th>
              <th class="num sortable" onclick="sortPositions('ltp')">LTP ₹</th>
              <th class="num sortable" onclick="sortPositions('value_inr')">Value ₹</th>
              <th class="num sortable" onclick="sortPositions('weight')">Weight</th>
              <th class="num sortable" onclick="sortPositions('pnl_inr')">P&amp;L ₹</th>
              <th class="num sortable" onclick="sortPositions('pnl_pct')">P&amp;L %</th>
              <th class="num sortable" onclick="sortPositions('holding_days')">Days</th>
            </tr>
          </thead>
          <tbody id="holdingsBody"></tbody>
        </table>
      </div>
    </div>
  </section>

  <!-- TAB 3: MTF & MARGIN -->
  <section id="view-mtf" class="view">
    <div class="card" style="margin-bottom:16px;">
      <div class="card-hd">
        <div>
          <h2 class="card-title">Combined Portfolio Leverage Ceiling</h2>
          <div class="card-sub">Core invested equity + Pod 3 overnight MTF notional divided by NAV</div>
        </div>
        <div id="mtfLevBig" class="mono" style="font-size:22px;font-weight:600;">0.00×</div>
      </div>
      <div class="meter-track"><div id="mtfLevBar" class="meter-fill" style="width:0%"></div></div>
      <div class="meter-ticks"><span>0.00×</span><span>0.75×</span><span>1.50×</span><span>2.00×</span><span>2.50× Hard Cap</span></div>
    </div>

    <div class="grid-2">
      <div class="card">
        <div class="card-hd">
          <div>
            <h2 class="card-title">Zerodha Cash &amp; T+1 Settlement Waterfall</h2>
            <div class="card-sub">SEBI peak margin &amp; 90% usable MTF RMS rules</div>
          </div>
        </div>
        <div class="kv-list" id="cashWaterfall"></div>
      </div>

      <div class="card">
        <div class="card-hd">
          <div>
            <h2 class="card-title">Pod 3 Overnight MTF Overlay</h2>
            <div class="card-sub">IND_ON_RIP · NIFTY &gt; +0.75% / BANKNIFTY &gt; +1.00%</div>
          </div>
          <span id="p3StateBadge" class="pod-status">FLAT</span>
        </div>
        <div class="kv-list" id="p3Details"></div>
      </div>
    </div>
  </section>

  <!-- TAB 4: BLOTTER & TAX -->
  <section id="view-blotter" class="view">
    <div class="card" style="margin-bottom:16px;">
      <div class="card-hd">
        <div>
          <h2 class="card-title">Tamper-Evident SHA-256 Trade Blotter</h2>
          <div class="card-sub">Append-only hash-chained virtual fills (click hash to copy)</div>
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
          <div class="filter-pills">
            <button class="pill-btn active" onclick="setBlotterFilter('ALL', this)">All Tracks</button>
            <button class="pill-btn" onclick="setBlotterFilter('V4_4POD', this)">V4</button>
            <button class="pill-btn" onclick="setBlotterFilter('V3_FROZEN', this)">V3</button>
          </div>
          <input id="blotterSearch" class="search-input" type="search" placeholder="Search symbol..." oninput="renderBlotter()" />
        </div>
      </div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr><th>Date</th><th>Track</th><th>Side</th><th>Symbol</th><th class="num">Qty</th><th class="num">Fill ₹</th><th class="num">Cost+DP</th><th>SHA-256</th></tr>
          </thead>
          <tbody id="blotterBody"></tbody>
        </table>
      </div>
    </div>

    <div class="card">
      <div class="card-hd">
        <div>
          <h2 class="card-title">Indian FIFO Tax Ledger (<span id="taxTrackLabel">V4_4POD</span>)</h2>
          <div class="card-sub">Sec 111A STCG · Sec 112A LTCG (pre/post Jul 23, 2024) · Sec 50AA Debt/LIQUIDCASE at slab</div>
        </div>
      </div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr><th>Financial Year</th><th class="num">Taxable STCG (111A)</th><th class="num">Taxable LTCG (112A)</th><th class="num">Slab / 50AA</th><th class="num">Total Tax Due</th></tr>
          </thead>
          <tbody id="taxBody"></tbody>
        </table>
      </div>
    </div>
  </section>

  <!-- TAB 5: OPERATIONS -->
  <section id="view-ops" class="view">
    <div class="card" style="margin-bottom:16px;">
      <div class="card-hd">
        <div>
          <h2 class="card-title">Zerodha Kite Connect (Read-Only Market Data)</h2>
          <div id="kiteDetailSub" class="card-sub">Checking session status...</div>
        </div>
        <a id="kiteLoginLink" href="#" target="_blank" rel="noopener" class="icon-btn primary">
          <span>1. Open Kite Login</span>
          <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/><polyline points="15 3 21 3 21 9"/><line x1="10" y1="14" x2="21" y2="3"/></svg>
        </a>
      </div>
      <div class="form-row">
        <input id="reqTokenInput" type="text" placeholder="Paste Zerodha redirect URL (or 32-character request_token)..." />
        <button class="icon-btn primary" onclick="submitToken()">2. Connect Kite</button>
      </div>
    </div>

    <div class="card" style="margin-bottom:16px;">
      <div class="card-hd">
        <div>
          <h2 class="card-title">Daily Automated Daemon Schedule (IST)</h2>
          <div class="card-sub">Manual controls below run read-only mark-to-market only — zero trades</div>
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <button class="icon-btn" onclick="runEodSync(false)">Run EOD Mark</button>
          <button class="icon-btn" onclick="runEodSync(true)">Send Telegram Summary</button>
        </div>
      </div>
      <div class="timeline" id="scheduleTimeline">
        <div class="slot" data-min="525"><div class="slot-time">08:45</div><div class="slot-name">Auth Check</div><div class="slot-desc">Kite session reminder if expired</div></div>
        <div class="slot" data-min="555"><div class="slot-time">09:15</div><div class="slot-name">Morning Open</div><div class="slot-desc">Pod 1 NEXT_OPEN rebalance</div></div>
        <div class="slot" data-min="560"><div class="slot-time">09:20</div><div class="slot-name">Pod 3 Exit</div><div class="slot-desc">Overnight MTF exit &amp; margin release</div></div>
        <div class="slot" data-min="920"><div class="slot-time">15:20</div><div class="slot-name">Close &amp; MTF</div><div class="slot-desc">Pod 2/4 fills &amp; Pod 3 entry check</div></div>
        <div class="slot" data-min="1140"><div class="slot-time">19:00</div><div class="slot-name">EOD Sync</div><div class="slot-desc">NSE Bhavcopy refresh &amp; NAV log</div></div>
      </div>
    </div>

    <div class="card">
      <div class="card-hd">
        <div>
          <h2 class="card-title">Operational &amp; Incident Audit Log (Rule #11)</h2>
          <div class="card-sub">Honest record of every cycle, warning, and outage</div>
        </div>
        <div class="filter-pills">
          <button class="pill-btn active" onclick="setEventFilter('ALL', this)">All</button>
          <button class="pill-btn" onclick="setEventFilter('ERROR', this)">Errors</button>
          <button class="pill-btn" onclick="setEventFilter('WARNING', this)">Warnings</button>
          <button class="pill-btn" onclick="setEventFilter('INFO', this)">Info</button>
        </div>
      </div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr><th>UTC Timestamp</th><th>Severity</th><th>Event</th><th>Details</th></tr>
          </thead>
          <tbody id="eventsBody"></tbody>
        </table>
      </div>
    </div>
  </section>
</main>

<div id="toast" class="toast" role="status" aria-live="polite"></div>

<script>
const VALID_TABS = ['overview', 'positions', 'mtf', 'blotter', 'ops'];
let currentTab = 'overview';
let currentTrack = 'V4_4POD';
let latestData = null;
let chart = null;
let lastSyncTs = null;
let pollTimer = null;
let podFilter = 'ALL';
let blotterFilter = 'ALL';
let eventFilter = 'ALL';
let sortCol = 'value_inr';
let sortDir = -1;
const prevLtp = {};
let toastTimer = null;

function showToast(msg) {
  const el = document.getElementById('toast');
  el.textContent = msg;
  el.classList.add('show');
  if (toastTimer) clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove('show'), 3200);
}

function fmtINR(x) {
  return '₹' + Number(x || 0).toLocaleString('en-IN', {minimumFractionDigits: 2, maximumFractionDigits: 2});
}

function fmtPct(x) {
  const n = Number(x || 0);
  return (n >= 0 ? '+' : '') + n.toFixed(2) + '%';
}

function switchTab(tab, pushHash = true) {
  if (!VALID_TABS.includes(tab)) tab = 'overview';
  currentTab = tab;
  document.querySelectorAll('.nav-tab').forEach(b => b.classList.toggle('active', b.dataset.tab === tab));
  document.querySelectorAll('.view').forEach(v => v.classList.toggle('active', v.id === 'view-' + tab));
  if (pushHash && window.location.hash !== '#' + tab) {
    history.replaceState(null, '', '#' + tab);
  }
  if (tab === 'overview' && chart) {
    setTimeout(() => chart.resize(), 30);
  }
}

function selectTrack(t) {
  currentTrack = t;
  document.getElementById('btnTrackV4').classList.toggle('active', t === 'V4_4POD');
  document.getElementById('btnTrackV3').classList.toggle('active', t === 'V3_FROZEN');
  if (latestData) render(latestData);
}

function updateIstClock() {
  const now = new Date();
  const ist = new Date(now.getTime() + (now.getTimezoneOffset() * 60000) + (5.5 * 3600000));
  const hh = String(ist.getHours()).padStart(2, '0');
  const mm = String(ist.getMinutes()).padStart(2, '0');
  const ss = String(ist.getSeconds()).padStart(2, '0');
  document.getElementById('istClock').textContent = `${hh}:${mm}:${ss} IST`;

  const day = ist.getDay();
  const mins = ist.getHours() * 60 + ist.getMinutes();
  const isWknd = (day === 0 || day === 6);
  const slots = [
    { m: 525, label: '08:45 Auth' },
    { m: 555, label: '09:15 Open' },
    { m: 560, label: '09:20 P3 Exit' },
    { m: 920, label: '15:20 Close' },
    { m: 1140, label: '19:00 EOD' }
  ];
  const curSec = ist.getHours() * 3600 + ist.getMinutes() * 60 + ist.getSeconds();
  let nxt = null;
  if (!isWknd) {
    for (const s of slots) {
      if (s.m * 60 > curSec) { nxt = { diff: s.m * 60 - curSec, label: s.label, m: s.m }; break; }
    }
  }
  if (!nxt) {
    const daysAhead = (day === 5) ? 3 : (day === 6 ? 2 : 1);
    nxt = { diff: (daysAhead * 86400) - curSec + (525 * 60), label: '08:45 Auth', m: 525 };
  }
  const dh = String(Math.floor(nxt.diff / 3600)).padStart(2, '0');
  const dm = String(Math.floor((nxt.diff % 3600) / 60)).padStart(2, '0');
  const ds = String(nxt.diff % 60).padStart(2, '0');
  document.getElementById('nextEvent').textContent = `${nxt.label} in ${dh}:${dm}:${ds}`;

  document.querySelectorAll('#scheduleTimeline .slot').forEach(el => {
    el.classList.toggle('next', Number(el.dataset.min) === nxt.m);
  });

  if (lastSyncTs) {
    const age = Math.max(0, Math.floor((Date.now() - lastSyncTs) / 1000));
    document.getElementById('syncAge').textContent = `Updated ${age}s ago`;
  }
  return (!isWknd && mins >= 550 && mins <= 935);
}

async function fetchState(manual = false) {
  const bar = document.getElementById('syncBar');
  bar.classList.add('active');
  try {
    const res = await fetch('/api/state');
    if (res.status === 401) { window.location.replace('/login'); return; }
    latestData = await res.json();
    lastSyncTs = Date.now();
    render(latestData);
    if (manual) showToast('Telemetry refreshed.');
    scheduleNextPoll();
  } catch (e) {
    document.getElementById('syncAge').textContent = 'Reconnecting...';
  } finally {
    bar.classList.remove('active');
  }
}

function scheduleNextPoll() {
  if (pollTimer) clearTimeout(pollTimer);
  const liveMarket = updateIstClock();
  const kiteLive = Boolean(latestData?.kite?.connected);
  const ms = (liveMarket && kiteLive) ? 5000 : 30000;
  document.getElementById('pollRate').textContent = (ms / 1000) + 's poll';
  pollTimer = setTimeout(() => fetchState(false), ms);
}

function render(data) {
  const lb = document.getElementById('btnLogout');
  if (lb) lb.style.display = data.auth_enabled ? 'inline-flex' : 'none';

  const k = data.kite || {};
  const kb = document.getElementById('kiteBadge');
  if (k.connected) {
    kb.innerHTML = `<span class="badge-dot"></span>Kite Live · ${k.nifty50_ltp || 'OK'}`;
    kb.className = 'badge badge-live';
    document.getElementById('kiteDetailSub').textContent = `Connected (read-only) · Nifty 50 LTP: ${k.nifty50_ltp || '—'}`;
  } else {
    kb.innerHTML = '<span class="badge-dot"></span>Kite Offline';
    kb.className = 'badge badge-warn';
    document.getElementById('kiteDetailSub').textContent = 'Session expired or not authenticated today. Using latest NSE Bhavcopy prices.';
  }
  if (data.login_url) document.getElementById('kiteLoginLink').href = data.login_url;
  document.getElementById('bhavDate').textContent = data.last_bhavcopy_date || '—';

  const tr = data.tracks?.[currentTrack];
  const v4 = data.tracks?.V4_4POD;
  const v3 = data.tracks?.V3_FROZEN;
  if (!tr) return;

  // Tab Badges
  document.getElementById('tabPosCount').textContent = tr.holdings.length;
  document.getElementById('tabLevCount').textContent = Number(tr.combined_leverage || 0).toFixed(2) + '×';
  document.getElementById('tabOpsCount').textContent = (data.events || []).length;

  // Overview KPIs
  document.getElementById('kpiNav').textContent = fmtINR(tr.nav_inr);
  const pnlPos = tr.total_pnl_inr >= 0;
  const retBadge = document.getElementById('kpiRetBadge');
  retBadge.textContent = fmtPct(tr.total_return_pct);
  retBadge.className = 'delta-pill ' + (pnlPos ? 'delta-pos' : 'delta-neg');
  document.getElementById('kpiPnl').innerHTML = `P&amp;L <span class="mono ${pnlPos ? 'pos' : 'neg'}">${fmtINR(tr.total_pnl_inr)}</span> · Start ₹3,00,000`;

  document.getElementById('kpiCash').textContent = fmtINR(tr.free_cash_inr);
  document.getElementById('kpiInv').textContent = `Invested ${fmtINR(tr.core_invested_inr)} · T+1 Unsettled ${fmtINR(tr.unsettled_cash_inr || 0)}`;

  const lev = Number(tr.combined_leverage || 0);
  const levPct = Math.min(100, (lev / 2.5) * 100);
  document.getElementById('kpiLev').textContent = lev.toFixed(2) + '×';
  document.getElementById('kpiRegime').textContent = tr.regime ? tr.regime.label : 'INITIALIZING';
  document.getElementById('kpiLevBar').style.width = levPct + '%';
  document.getElementById('kpiLevBar').style.background = lev > 2.0 ? 'var(--amber)' : 'var(--accent)';
  document.getElementById('kpiLevSub').textContent = `Cap 2.50× · Blocked MTF ${fmtINR(tr.blocked_mtf_margin_inr)}`;

  document.getElementById('kpiTax').textContent = fmtINR(tr.total_tax_accrued_inr);
  document.getElementById('kpiCosts').textContent = `Charges+DP ${fmtINR(tr.total_charges_inr + tr.total_dp_inr)} · MTF Int ${fmtINR(tr.total_mtf_interest_inr)}`;

  // Head-to-Head Table
  if (v4 && v3) {
    const sp = v4.nav_inr - v3.nav_inr;
    const spPct = v4.total_return_pct - v3.total_return_pct;
    const sb = document.getElementById('h2hSpreadBadge');
    sb.textContent = `${sp >= 0 ? '+' : ''}${fmtINR(sp)} (${fmtPct(spPct)})`;
    sb.className = 'delta-pill ' + (sp >= 0 ? 'delta-pos' : 'delta-neg');
    document.getElementById('h2hBody').innerHTML = `
      <tr><td class="muted">NAV</td><td class="num">${fmtINR(v4.nav_inr)}</td><td class="num">${fmtINR(v3.nav_inr)}</td></tr>
      <tr><td class="muted">Return</td><td class="num ${v4.total_return_pct>=0?'pos':'neg'}">${fmtPct(v4.total_return_pct)}</td><td class="num ${v3.total_return_pct>=0?'pos':'neg'}">${fmtPct(v3.total_return_pct)}</td></tr>
      <tr><td class="muted">Invested</td><td class="num">${fmtINR(v4.core_invested_inr)}</td><td class="num">${fmtINR(v3.core_invested_inr)}</td></tr>
      <tr><td class="muted">Settled Cash</td><td class="num">${fmtINR(v4.free_cash_inr)}</td><td class="num">${fmtINR(v3.free_cash_inr)}</td></tr>
      <tr><td class="muted">Positions</td><td class="num">${v4.holdings.length}</td><td class="num">${v3.holdings.length}</td></tr>
      <tr><td class="muted">Leverage</td><td class="num">${Number(v4.combined_leverage||0).toFixed(2)}×</td><td class="num">${Number(v3.combined_leverage||0).toFixed(2)}×</td></tr>
      <tr><td class="muted">Tax Accrued</td><td class="num">${fmtINR(v4.total_tax_accrued_inr)}</td><td class="num">${fmtINR(v3.total_tax_accrued_inr)}</td></tr>
    `;
  }

  // 4-Pod Summary Cards
  const sumPod = p => tr.holdings.filter(h => h.pod === p).reduce((a, b) => a + Number(b.value_inr || 0), 0);
  const p1Val = sumPod('POD1'), p1Cnt = tr.holdings.filter(h => h.pod === 'POD1').length;
  const p2Val = sumPod('POD2');
  const p4GoldVal = sumPod('POD4_GOLD'), p4LcVal = sumPod('TREASURY_LIQUIDCASE');
  const p3Val = Number(tr.pod3_overnight_notional_inr || 0);

  const setPod = (id, statusTxt, cls, valTxt, descTxt) => {
    const s = document.getElementById(id + 'Status');
    s.textContent = statusTxt;
    s.className = 'pod-status ' + cls;
    document.getElementById(id + 'Val').textContent = valTxt;
    if (descTxt) document.getElementById(id + 'Desc').textContent = descTxt;
  };
  setPod('pod1', p1Cnt > 0 ? `${p1Cnt} STOCKS` : 'SHIELD', p1Cnt > 0 ? 'on' : 'warn', fmtINR(p1Val),
    p1Cnt > 0 ? 'Active NSE Top-8 Ex-Top30 momentum sleeve.' : 'Bear Shield engaged; equity exposure parked defensively.');
  setPod('pod2', p2Val > 0 ? 'IN WINDOW' : 'MTF CASH', p2Val > 0 ? 'hot' : '', p2Val > 0 ? fmtINR(p2Val) : fmtINR(tr.free_cash_inr),
    p2Val > 0 ? 'JUNIORBEES T-2 to T+5 SIP window active.' : 'Flat; settled cash held available for Pod 3 MTF margin.');
  setPod('pod3', p3Val > 0 ? 'OPEN' : 'FLAT', p3Val > 0 ? 'hot' : '', p3Val > 0 ? fmtINR(p3Val) : '₹0.00',
    p3Val > 0 ? `Blocked margin ${fmtINR(tr.blocked_mtf_margin_inr)} · P&L ${fmtINR(tr.pod3_unrealised_pnl_inr)}` : 'Standby until 15:20 IST intraday trigger check.');
  if (currentTrack === 'V4_4POD') {
    setPod('pod4', tr.pod4_gold_active ? 'GOLD ON' : (p4LcVal > 0 ? 'LIQUIDCASE' : 'CASH'),
      (tr.pod4_gold_active || p4LcVal > 0) ? 'on' : '', fmtINR(p4GoldVal + p4LcVal),
      tr.pod4_gold_active ? 'GOLDBEES above SMA126 (20% diversifier active).' : (p4LcVal > 0 ? 'Structural idle cash earning yield in LIQUIDCASE.' : 'Gold inactive; structural cash uninvested.'));
  } else {
    setPod('pod4', 'DISABLED', '', '—', 'Not part of Frozen V3 Control (70/30 + Pod 3 only).');
  }

  // Render Other Tabs
  renderPositions();
  renderMtf(tr);
  renderBlotter();
  renderTax(tr);
  renderEvents();
  renderChart(data.nav_history || []);
}

function setPodFilter(f, btn) {
  podFilter = f;
  document.querySelectorAll('#podFilterPills .pill-btn').forEach(b => b.classList.remove('active'));
  if (btn) btn.classList.add('active');
  renderPositions();
}

function sortPositions(col) {
  if (sortCol === col) sortDir *= -1;
  else { sortCol = col; sortDir = (col === 'symbol' || col === 'pod') ? 1 : -1; }
  renderPositions();
}

function renderPositions() {
  const tr = latestData?.tracks?.[currentTrack];
  if (!tr) return;
  const nav = Math.max(1, Number(tr.nav_inr || 1));

  // Allocation Bar
  const segs = [
    { label: 'Pod 1 Equity', val: tr.holdings.filter(h => h.pod === 'POD1').reduce((a,b) => a + b.value_inr, 0), color: '#38BDF8' },
    { label: 'Pod 2 SIP', val: tr.holdings.filter(h => h.pod === 'POD2').reduce((a,b) => a + b.value_inr, 0), color: '#A78BFA' },
    { label: 'Pod 4 Gold', val: tr.holdings.filter(h => h.pod === 'POD4_GOLD').reduce((a,b) => a + b.value_inr, 0), color: '#F59E0B' },
    { label: 'LIQUIDCASE', val: tr.holdings.filter(h => h.pod === 'TREASURY_LIQUIDCASE').reduce((a,b) => a + b.value_inr, 0), color: '#10B981' },
    { label: 'Blocked MTF', val: Number(tr.blocked_mtf_margin_inr || 0), color: '#F43F5E' },
    { label: 'Free Cash', val: Math.max(0, Number(tr.free_cash_inr || 0)), color: '#4B5563' }
  ].filter(s => s.val > 0.01);

  document.getElementById('allocBar').innerHTML = segs.map(s =>
    `<div class="alloc-seg" style="width:${(s.val / nav * 100).toFixed(2)}%;background:${s.color};" title="${s.label}: ${fmtINR(s.val)}"></div>`
  ).join('');
  document.getElementById('allocLegend').innerHTML = segs.map(s =>
    `<span class="legend-item"><span class="legend-swatch" style="background:${s.color};"></span>${s.label} <strong class="mono">${(s.val / nav * 100).toFixed(1)}%</strong></span>`
  ).join('');

  const q = (document.getElementById('posSearch')?.value || '').trim().toLowerCase();
  let rows = tr.holdings.map(h => ({ ...h, weight: (Number(h.value_inr || 0) / nav) * 100 }));
  if (podFilter !== 'ALL') rows = rows.filter(h => h.pod === podFilter);
  if (q) rows = rows.filter(h => h.symbol.toLowerCase().includes(q));
  rows.sort((a, b) => {
    const va = a[sortCol], vb = b[sortCol];
    if (typeof va === 'string') return va.localeCompare(vb) * sortDir;
    return (Number(va || 0) - Number(vb || 0)) * sortDir;
  });

  document.getElementById('holdingsBody').innerHTML = rows.map(h => {
    const c = h.pnl_inr >= 0 ? 'pos' : 'neg';
    const key = currentTrack + ':' + h.symbol;
    let flash = '';
    if (prevLtp[key] !== undefined && prevLtp[key] !== h.ltp) {
      flash = h.ltp > prevLtp[key] ? 'flash-up' : 'flash-dn';
    }
    prevLtp[key] = h.ltp;
    const susp = h.suspended ? ' <span class="amber mono" style="font-size:10px;">SUSP</span>' : '';
    return `<tr class="${flash}">
      <td><strong>${h.symbol}</strong>${susp}</td>
      <td><span class="pod-tag ${h.pod}">${h.pod}</span></td>
      <td class="num">${h.qty}</td>
      <td class="num">${fmtINR(h.avg_price)}</td>
      <td class="num">${fmtINR(h.ltp)}</td>
      <td class="num">${fmtINR(h.value_inr)}</td>
      <td class="num muted">${h.weight.toFixed(1)}%</td>
      <td class="num ${c}">${fmtINR(h.pnl_inr)}</td>
      <td class="num ${c}">${fmtPct(h.pnl_pct)}</td>
      <td class="num muted">${h.holding_days}d</td>
    </tr>`;
  }).join('') || '<tr><td colspan="10" style="text-align:center;color:var(--muted);padding:24px;">No positions match the current filter.</td></tr>';
}

function renderMtf(tr) {
  const lev = Number(tr.combined_leverage || 0);
  const pct = Math.min(100, (lev / 2.5) * 100);
  document.getElementById('mtfLevBig').textContent = lev.toFixed(2) + '×';
  const bar = document.getElementById('mtfLevBar');
  bar.style.width = pct + '%';
  bar.style.background = lev > 2.0 ? 'var(--amber)' : 'var(--accent)';

  document.getElementById('cashWaterfall').innerHTML = `
    <div class="kv-row"><span class="kv-k">Settled Free Cash</span><span class="kv-v pos">${fmtINR(tr.free_cash_inr)}</span></div>
    <div class="kv-row"><span class="kv-k">Usable MTF Margin Cash (90% RMS)</span><span class="kv-v">${fmtINR(tr.free_cash_inr * 0.90)}</span></div>
    <div class="kv-row"><span class="kv-k">Blocked MTF Cash Margin</span><span class="kv-v amber">${fmtINR(tr.blocked_mtf_margin_inr)}</span></div>
    <div class="kv-row"><span class="kv-k">T+1 Unsettled Proceeds (80% CNC / 0% MTF)</span><span class="kv-v">${fmtINR(tr.unsettled_cash_inr || 0)}</span></div>
    <div class="kv-row"><span class="kv-k">Core Invested Market Value</span><span class="kv-v">${fmtINR(tr.core_invested_inr)}</span></div>
  `;

  const open = tr.pod3_overnight_notional_inr > 0;
  const badge = document.getElementById('p3StateBadge');
  badge.textContent = open ? 'OPEN OVERNIGHT' : 'FLAT';
  badge.className = 'pod-status ' + (open ? 'hot' : '');
  const p3c = tr.pod3_unrealised_pnl_inr >= 0 ? 'pos' : 'neg';
  document.getElementById('p3Details').innerHTML = `
    <div class="kv-row"><span class="kv-k">Overnight MTF Notional</span><span class="kv-v">${fmtINR(tr.pod3_overnight_notional_inr)}</span></div>
    <div class="kv-row"><span class="kv-k">Unrealised Pod 3 P&amp;L</span><span class="kv-v ${p3c}">${fmtINR(tr.pod3_unrealised_pnl_inr)}</span></div>
    <div class="kv-row"><span class="kv-k">Cumulative MTF Interest Paid</span><span class="kv-v">${fmtINR(tr.total_mtf_interest_inr)}</span></div>
    <div class="kv-row"><span class="kv-k">Entry / Exit Schedule</span><span class="kv-v">15:20 IST → 09:20 IST</span></div>
    <div class="kv-row"><span class="kv-k">Hard Leverage Ceiling</span><span class="kv-v">2.50× Combined</span></div>
  `;
}

function setBlotterFilter(f, btn) {
  blotterFilter = f;
  btn.parentElement.querySelectorAll('.pill-btn').forEach(b => b.classList.remove('active'));
  btn.classList.add('active');
  renderBlotter();
}

function copyHash(h) {
  if (navigator.clipboard) {
    navigator.clipboard.writeText(h).then(() => showToast('SHA-256 hash copied.'));
  }
}

function renderBlotter() {
  const q = (document.getElementById('blotterSearch')?.value || '').trim().toLowerCase();
  let rows = (latestData?.blotter || []).slice();
  if (blotterFilter !== 'ALL') rows = rows.filter(b => b.track === blotterFilter);
  if (q) rows = rows.filter(b => (b.symbol || '').toLowerCase().includes(q));
  document.getElementById('blotterBody').innerHTML = rows.slice(0, 40).map(b => {
    const fullHash = b.entry_hash || '';
    return `<tr>
      <td class="mono muted">${b.trade_date}</td>
      <td class="mono">${b.track}</td>
      <td class="mono ${(b.side || '').startsWith('BUY') ? 'pos' : 'neg'}"><strong>${b.side}</strong></td>
      <td><strong>${b.symbol}</strong></td>
      <td class="num">${b.qty}</td>
      <td class="num">${fmtINR(b.fill_price_inr)}</td>
      <td class="num">${fmtINR((b.charges_inr || 0) + (b.dp_inr || 0))}</td>
      <td><button class="hash-btn" onclick="copyHash('${fullHash}')" title="${fullHash}">${fullHash.slice(0, 10)}…</button></td>
    </tr>`;
  }).join('') || '<tr><td colspan="8" style="text-align:center;color:var(--muted);padding:24px;">No virtual fills recorded yet.</td></tr>';
}

function renderTax(tr) {
  document.getElementById('taxTrackLabel').textContent = currentTrack;
  document.getElementById('taxBody').innerHTML = (tr.tax_schedule || []).map(r => `<tr>
    <td class="mono">${r.fy}</td>
    <td class="num">${fmtINR(r.taxable_stcg_inr || 0)}</td>
    <td class="num">${fmtINR(r.taxable_ltcg_inr || 0)}</td>
    <td class="num">${fmtINR(r.gross_slab_inr || 0)}</td>
    <td class="num"><strong>${fmtINR(r.total_tax_inr || 0)}</strong></td>
  </tr>`).join('') || '<tr><td colspan="5" style="text-align:center;color:var(--muted);padding:24px;">No realised financial-year tax events yet.</td></tr>';
}

function setEventFilter(f, btn) {
  eventFilter = f;
  btn.parentElement.querySelectorAll('.pill-btn').forEach(b => b.classList.remove('active'));
  btn.classList.add('active');
  renderEvents();
}

function renderEvents() {
  let rows = (latestData?.events || []).slice();
  if (eventFilter !== 'ALL') rows = rows.filter(e => (e.severity || 'INFO') === eventFilter);
  document.getElementById('eventsBody').innerHTML = rows.slice(0, 25).map(e => {
    const sev = e.severity || 'INFO';
    const cls = sev === 'ERROR' ? 'neg' : (sev === 'WARNING' ? 'amber' : 'muted');
    const det = JSON.stringify(e.details || {}).slice(0, 140);
    return `<tr>
      <td class="mono muted">${(e.timestamp_utc || '').replace('T', ' ').replace('Z', '')}</td>
      <td class="mono ${cls}"><strong>${sev}</strong></td>
      <td class="mono">${e.event_type || ''}</td>
      <td class="mono muted" style="white-space:normal;max-width:460px;">${det}</td>
    </tr>`;
  }).join('') || '<tr><td colspan="4" style="text-align:center;color:var(--muted);padding:24px;">No operational events logged.</td></tr>';
}

function renderChart(navs) {
  const ctx = document.getElementById('navChart').getContext('2d');
  const grad = ctx.createLinearGradient(0, 0, 0, 280);
  grad.addColorStop(0, 'rgba(56, 189, 248, 0.16)');
  grad.addColorStop(1, 'rgba(56, 189, 248, 0.0)');
  if (chart) chart.destroy();
  chart = new Chart(ctx, {
    type: 'line',
    data: {
      labels: navs.map(n => n.date),
      datasets: [
        { label: 'V4 Challenger (%)', data: navs.map(n => n.v4_ret_pct), borderColor: '#38BDF8', backgroundColor: grad, fill: true, tension: 0.2, borderWidth: 2, pointRadius: 2.5, pointHoverRadius: 5 },
        { label: 'V3 Control (%)', data: navs.map(n => n.v3_ret_pct), borderColor: '#F59E0B', tension: 0.2, borderWidth: 1.8, pointRadius: 2, pointHoverRadius: 4 },
        { label: 'Nifty 50 (%)', data: navs.map(n => n.nifty50_ret_pct), borderColor: '#6B7280', borderDash: [4, 4], tension: 0.2, borderWidth: 1.4, pointRadius: 0 }
      ]
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      interaction: { mode: 'index', intersect: false },
      plugins: {
        legend: { align: 'end', labels: { color: '#9CA3AF', boxWidth: 10, boxHeight: 10, usePointStyle: true, font: { family: 'Inter', size: 11.5 } } },
        tooltip: {
          backgroundColor: '#171A21', borderColor: 'rgba(255,255,255,0.12)', borderWidth: 1,
          titleColor: '#F3F4F6', bodyColor: '#D1D5DB', padding: 10,
          titleFont: { family: 'JetBrains Mono', size: 11 }, bodyFont: { family: 'JetBrains Mono', size: 11.5 }
        }
      },
      scales: {
        x: { ticks: { color: '#6B7280', font: { family: 'JetBrains Mono', size: 10.5 } }, grid: { color: 'rgba(255,255,255,0.04)' } },
        y: { ticks: { color: '#6B7280', font: { family: 'JetBrains Mono', size: 10.5 }, callback: v => v + '%' }, grid: { color: 'rgba(255,255,255,0.05)' } }
      }
    }
  });
}

async function submitToken() {
  const val = document.getElementById('reqTokenInput').value.trim();
  if (!val) { showToast('Paste the Zerodha redirect URL or token first.'); return; }
  showToast('Exchanging Kite request token...');
  const res = await fetch('/api/kite_token', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({request_token: val}) });
  if (res.status === 401) { window.location.replace('/login'); return; }
  const j = await res.json();
  showToast(j.ok ? 'Kite read-only session connected.' : ('Kite auth failed: ' + j.error));
  document.getElementById('reqTokenInput').value = '';
  fetchState(false);
}

async function runEodSync(sendTg) {
  const label = sendTg ? 'Refresh EOD mark-to-market snapshot and send Telegram summary (zero trades)?' : 'Refresh EOD mark-to-market snapshot (zero trades)?';
  if (!window.confirm(label)) return;
  showToast(sendTg ? 'Running EOD sync + Telegram...' : 'Running EOD sync...');
  const res = await fetch('/api/run_cycle', {
    method: 'POST',
    headers: {'Content-Type':'application/json'},
    body: JSON.stringify({cycle_mode: 'eod_sync', send_telegram: sendTg})
  });
  if (res.status === 401) { window.location.replace('/login'); return; }
  const j = await res.json();
  showToast(j.ok ? `EOD mark updated (${j.trade_date || 'latest'}).` : ('Sync failed: ' + j.error));
  fetchState(false);
}

async function doLogout() {
  await fetch('/api/logout', { method: 'POST' });
  window.location.replace('/login');
}

/* Keyboard shortcuts: 1-5 tabs, V toggle track, R refresh */
document.addEventListener('keydown', (e) => {
  if (['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement.tagName) || e.metaKey || e.ctrlKey || e.altKey) return;
  if (e.key >= '1' && e.key <= '5') switchTab(VALID_TABS[Number(e.key) - 1]);
  else if (e.key.toLowerCase() === 'v') selectTrack(currentTrack === 'V4_4POD' ? 'V3_FROZEN' : 'V4_4POD');
  else if (e.key.toLowerCase() === 'r') fetchState(true);
});

const initHash = (window.location.hash || '').replace('#', '');
if (VALID_TABS.includes(initHash)) switchTab(initHash, false);
updateIstClock();
setInterval(updateIstClock, 1000);
fetchState(false);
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

