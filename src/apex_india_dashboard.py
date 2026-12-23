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
<meta name="theme-color" content="#030712" />
<meta name="apple-mobile-web-app-capable" content="yes" />
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent" />
<title>MaaghaWon · J.A.R.V.I.S. Auth</title>
<link rel="preconnect" href="https://fonts.googleapis.com" />
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
<link href="https://fonts.googleapis.com/css2?family=Orbitron:wght@500;700;800&family=Rajdhani:wght@500;600;700&family=JetBrains+Mono:wght@400;600&display=swap" rel="stylesheet" />
<style>
  :root {
    --bg: #030712; --panel: rgba(8, 17, 32, 0.86); --cyan: #22d3ee; --cyan-dim: rgba(34, 211, 238, 0.22);
    --blue: #3b82f6; --green: #10b981; --red: #f43f5e; --text: #e2f1ff; --muted: #7da2c4;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; min-height: 100vh; background: var(--bg); color: var(--text);
    font-family: 'Rajdhani', -apple-system, BlinkMacSystemFont, sans-serif;
    display: flex; align-items: center; justify-content: center; padding: 20px; overflow: hidden;
    background-image:
      radial-gradient(circle at 50% 30%, rgba(34, 211, 238, 0.14), transparent 55%),
      linear-gradient(rgba(34, 211, 238, 0.04) 1px, transparent 1px),
      linear-gradient(90deg, rgba(34, 211, 238, 0.04) 1px, transparent 1px);
    background-size: 100% 100%, 34px 34px, 34px 34px;
  }
  .hud-card {
    position: relative; width: 100%; max-width: 420px; background: var(--panel);
    border: 1px solid rgba(34, 211, 238, 0.35); border-radius: 14px; padding: 30px 26px;
    box-shadow: 0 0 40px rgba(34, 211, 238, 0.12), inset 0 0 24px rgba(34, 211, 238, 0.05);
    backdrop-filter: blur(14px);
  }
  .hud-card::before, .hud-card::after {
    content: ""; position: absolute; width: 16px; height: 16px; border: 2px solid var(--cyan);
  }
  .hud-card::before { top: -1px; left: -1px; border-right: 0; border-bottom: 0; border-radius: 14px 0 0 0; }
  .hud-card::after { bottom: -1px; right: -1px; border-left: 0; border-top: 0; border-radius: 0 0 14px 0; }
  .reactor-wrap { display: flex; justify-content: center; margin-bottom: 14px; }
  .reactor { width: 78px; height: 78px; filter: drop-shadow(0 0 14px rgba(34, 211, 238, 0.65)); }
  .spin-cw { transform-origin: 50px 50px; animation: spinCW 14s linear infinite; }
  .spin-ccw { transform-origin: 50px 50px; animation: spinCCW 9s linear infinite; }
  @keyframes spinCW { from { transform: rotate(0deg); } to { transform: rotate(360deg); } }
  @keyframes spinCCW { from { transform: rotate(360deg); } to { transform: rotate(0deg); } }
  .brand {
    font-family: 'Orbitron', monospace; text-align: center; font-size: 20px; font-weight: 800;
    letter-spacing: 2.5px; color: #f0fdff; margin: 0; text-shadow: 0 0 12px rgba(34, 211, 238, 0.55);
  }
  .sub {
    text-align: center; font-family: 'JetBrains Mono', monospace; font-size: 10.5px;
    color: var(--cyan); letter-spacing: 1.4px; margin: 6px 0 16px 0; opacity: 0.9;
  }
  .shield {
    display: flex; align-items: center; justify-content: center; gap: 6px;
    font-family: 'JetBrains Mono', monospace; font-size: 10px; letter-spacing: 0.9px;
    padding: 5px 10px; border-radius: 999px; margin: 0 auto 20px auto; width: fit-content;
    background: rgba(16, 185, 129, 0.12); color: #34d399; border: 1px solid rgba(16, 185, 129, 0.4);
  }
  label {
    display: block; font-family: 'JetBrains Mono', monospace; font-size: 10.5px;
    color: var(--muted); text-transform: uppercase; letter-spacing: 1.2px; margin: 12px 0 6px 0;
  }
  input {
    width: 100%; background: rgba(3, 10, 22, 0.92); border: 1px solid rgba(34, 211, 238, 0.28);
    color: var(--text); padding: 12px 14px; border-radius: 9px; font-size: 15px;
    font-family: 'JetBrains Mono', monospace; transition: border-color 0.2s, box-shadow 0.2s;
  }
  input:focus { outline: none; border-color: var(--cyan); box-shadow: 0 0 16px rgba(34, 211, 238, 0.24); }
  button {
    width: 100%; margin-top: 20px; padding: 13px; border-radius: 9px; border: 1px solid var(--cyan);
    background: linear-gradient(135deg, rgba(34, 211, 238, 0.22), rgba(59, 130, 246, 0.35));
    color: #f0fdff; font-family: 'Orbitron', monospace; font-size: 13px; font-weight: 700;
    letter-spacing: 1.8px; cursor: pointer; text-transform: uppercase;
    box-shadow: 0 0 20px rgba(34, 211, 238, 0.22); transition: all 0.2s;
  }
  button:hover { background: linear-gradient(135deg, rgba(34, 211, 238, 0.36), rgba(59, 130, 246, 0.5)); box-shadow: 0 0 28px rgba(34, 211, 238, 0.4); }
  #err { margin-top: 12px; font-family: 'JetBrains Mono', monospace; font-size: 11.5px; color: var(--red); min-height: 18px; text-align: center; }
  .hint { margin-top: 14px; font-size: 12px; color: var(--muted); line-height: 1.45; text-align: center; }
  .hint code { color: var(--cyan); font-family: 'JetBrains Mono', monospace; }
</style>
</head>
<body>
<div class="hud-card">
  <div class="reactor-wrap">
    <svg class="reactor" viewBox="0 0 100 100" aria-hidden="true">
      <circle cx="50" cy="50" r="44" fill="none" stroke="rgba(34,211,238,0.22)" stroke-width="2" />
      <circle class="spin-cw" cx="50" cy="50" r="38" fill="none" stroke="#22d3ee" stroke-width="2.5" stroke-dasharray="16 8 6 8" />
      <circle class="spin-ccw" cx="50" cy="50" r="28" fill="none" stroke="#38bdf8" stroke-width="2" stroke-dasharray="10 6" />
      <circle cx="50" cy="50" r="14" fill="rgba(34,211,238,0.2)" stroke="#22d3ee" stroke-width="2" />
      <circle cx="50" cy="50" r="5" fill="#e0faff" />
    </svg>
  </div>
  <h1 class="brand">MAAGHAWON</h1>
  <div class="sub">APEX-INDIA · J.A.R.V.I.S. TACTICAL HUD</div>
  <div class="shield">● PAPER SHADOW ONLY · ZERO LIVE ORDERS</div>
  <form id="loginForm" method="post" action="/api/login" onsubmit="doLogin(event)">
    <label for="username">Operator ID</label>
    <input id="username" name="username" type="text" autocomplete="username" autocapitalize="none" spellcheck="false" required />
    <label for="password">Passphrase</label>
    <input id="password" name="password" type="password" autocomplete="current-password" required />
    <button id="submitBtn" type="submit">Initialize HUD</button>
    <div id="err"></div>
  </form>
  <div class="hint">
    Save credentials in iPhone Keychain / Password Manager for 1-tap <strong>Face ID</strong> entry, or send <code>/dashboard</code> on Telegram.
  </div>
</div>
<script>
const params = new URLSearchParams(window.location.search);
if (params.get('err') === 'expired') {
  document.getElementById('err').textContent = 'Magic link expired or already consumed. Authenticate below or send /dashboard.';
}
async function doLogin(ev) {
  ev.preventDefault();
  const btn = document.getElementById('submitBtn');
  const err = document.getElementById('err');
  err.textContent = '';
  btn.disabled = true;
  btn.textContent = 'VERIFYING...';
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
      btn.textContent = 'ACCESS GRANTED';
      window.location.replace('/');
    } else {
      err.textContent = j.error || 'Authentication denied.';
    }
  } catch (e) {
    err.textContent = 'Telemetry link error. Retry.';
  } finally {
    btn.disabled = false;
    if (btn.textContent === 'VERIFYING...') btn.textContent = 'Initialize HUD';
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
<meta name="theme-color" content="#030712" />
<meta name="apple-mobile-web-app-capable" content="yes" />
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent" />
<title>MaaghaWon · APEX-INDIA VIRTUAL TERMINAL</title>
<link rel="preconnect" href="https://fonts.googleapis.com" />
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
<link href="https://fonts.googleapis.com/css2?family=Orbitron:wght@500;700;800&family=Rajdhani:wght@500;600;700&family=JetBrains+Mono:wght@400;600&display=swap" rel="stylesheet" />
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.3/dist/chart.umd.min.js"></script>
<style>
  :root {
    --bg: #030712; --panel: rgba(8, 17, 32, 0.84); --panel-hi: rgba(12, 26, 48, 0.92);
    --border: rgba(34, 211, 238, 0.24); --border-hi: rgba(34, 211, 238, 0.65);
    --cyan: #22d3ee; --sky: #38bdf8; --blue: #3b82f6; --green: #10b981;
    --amber: #f59e0b; --red: #f43f5e; --purple: #a855f7; --text: #e2f1ff; --muted: #7da2c4;
  }
  * { box-sizing: border-box; }
  html, body { margin: 0; background: var(--bg); color: var(--text); font-family: 'Rajdhani', -apple-system, BlinkMacSystemFont, sans-serif; }
  body {
    min-height: 100vh;
    background-image:
      radial-gradient(ellipse at 18% 0%, rgba(34, 211, 238, 0.13), transparent 45%),
      radial-gradient(ellipse at 82% 10%, rgba(59, 130, 246, 0.12), transparent 45%),
      linear-gradient(rgba(34, 211, 238, 0.035) 1px, transparent 1px),
      linear-gradient(90deg, rgba(34, 211, 238, 0.035) 1px, transparent 1px);
    background-size: 100% 100%, 100% 100%, 36px 36px, 36px 36px;
    padding-bottom: 40px;
  }
  .mono { font-family: 'JetBrains Mono', ui-monospace, monospace; }
  .hud-font { font-family: 'Orbitron', monospace; }

  /* Top Tactical Header */
  header {
    position: sticky; top: 0; z-index: 40;
    display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px;
    padding: 12px 20px; background: rgba(3, 9, 20, 0.9); backdrop-filter: blur(16px);
    border-bottom: 1px solid var(--border); box-shadow: 0 4px 24px rgba(0, 0, 0, 0.55);
  }
  .brand-wrap { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
  .brand-title {
    font-family: 'Orbitron', monospace; font-size: 16px; font-weight: 800; letter-spacing: 2px;
    color: #f0fdff; text-shadow: 0 0 12px rgba(34, 211, 238, 0.5);
  }
  .brand-sub { font-family: 'JetBrains Mono', monospace; font-size: 10px; color: var(--cyan); letter-spacing: 1px; opacity: 0.85; }
  .pill {
    font-family: 'JetBrains Mono', monospace; font-size: 10px; font-weight: 600; letter-spacing: 0.8px;
    padding: 4px 10px; border-radius: 999px; display: inline-flex; align-items: center; gap: 6px;
  }
  .pill-paper { background: rgba(16, 185, 129, 0.14); color: #34d399; border: 1px solid rgba(16, 185, 129, 0.42); }
  .pill-live { background: rgba(34, 211, 238, 0.14); color: var(--cyan); border: 1px solid rgba(34, 211, 238, 0.48); box-shadow: 0 0 12px rgba(34, 211, 238, 0.22); }
  .pill-warn { background: rgba(245, 158, 11, 0.14); color: #fbbf24; border: 1px solid rgba(245, 158, 11, 0.45); }
  .dot { width: 7px; height: 7px; border-radius: 50%; background: currentColor; animation: pulseDot 1.8s infinite; }
  @keyframes pulseDot { 0%, 100% { opacity: 1; transform: scale(1); } 50% { opacity: 0.35; transform: scale(0.8); } }

  .clock-strip {
    display: flex; align-items: center; gap: 12px; flex-wrap: wrap;
    font-family: 'JetBrains Mono', monospace; font-size: 11px; color: var(--text);
  }
  .clock-box {
    background: rgba(12, 26, 48, 0.8); border: 1px solid var(--border); border-radius: 8px;
    padding: 5px 10px; display: flex; align-items: center; gap: 8px;
  }
  .clock-time { color: var(--cyan); font-weight: 600; font-size: 12px; }
  .countdown { color: #fbbf24; font-weight: 600; }

  .hdr-actions { display: flex; align-items: center; gap: 7px; flex-wrap: wrap; }
  .btn {
    font-family: 'JetBrains Mono', monospace; font-size: 11px; font-weight: 600; letter-spacing: 0.5px;
    padding: 7px 12px; border-radius: 8px; cursor: pointer; border: 1px solid var(--border);
    background: rgba(12, 26, 48, 0.85); color: var(--text); text-decoration: none;
    transition: all 0.18s; display: inline-flex; align-items: center; gap: 6px;
  }
  .btn:hover { border-color: var(--cyan); box-shadow: 0 0 14px rgba(34, 211, 238, 0.25); color: #fff; }
  .btn-cyan { background: linear-gradient(135deg, rgba(34, 211, 238, 0.22), rgba(59, 130, 246, 0.28)); border-color: rgba(34, 211, 238, 0.55); color: #e0faff; }
  .btn-green { background: rgba(16, 185, 129, 0.18); border-color: rgba(16, 185, 129, 0.55); color: #6ee7b7; }
  .btn-voice-on { background: rgba(34, 211, 238, 0.28); border-color: var(--cyan); color: #fff; box-shadow: 0 0 16px rgba(34, 211, 238, 0.35); }

  .container { max-width: 1480px; margin: 0 auto; padding: 16px 20px; }

  /* JARVIS Command Bar */
  .jarvis-bar {
    position: relative; background: linear-gradient(135deg, rgba(8, 22, 42, 0.92), rgba(5, 14, 28, 0.92));
    border: 1px solid rgba(34, 211, 238, 0.42); border-radius: 12px; padding: 12px 16px;
    margin-bottom: 16px; box-shadow: 0 0 28px rgba(34, 211, 238, 0.1);
  }
  .jarvis-top { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
  .jarvis-tag {
    font-family: 'Orbitron', monospace; font-size: 11px; font-weight: 700; letter-spacing: 1.5px;
    color: var(--cyan); padding: 4px 8px; border-radius: 6px; background: rgba(34, 211, 238, 0.12);
    border: 1px solid rgba(34, 211, 238, 0.35); white-space: nowrap;
  }
  .jarvis-input {
    flex: 1; min-width: 200px; background: rgba(2, 8, 18, 0.85); border: 1px solid rgba(34, 211, 238, 0.28);
    color: #f0fdff; padding: 9px 12px; border-radius: 8px; font-family: 'JetBrains Mono', monospace; font-size: 12.5px;
  }
  .jarvis-input:focus { outline: none; border-color: var(--cyan); box-shadow: 0 0 16px rgba(34, 211, 238, 0.25); }
  .jarvis-chips { display: flex; gap: 6px; flex-wrap: wrap; margin-top: 9px; }
  .chip {
    font-family: 'JetBrains Mono', monospace; font-size: 10.5px; padding: 4px 9px; border-radius: 6px;
    background: rgba(34, 211, 238, 0.08); border: 1px solid rgba(34, 211, 238, 0.22); color: #bae6fd;
    cursor: pointer; transition: all 0.15s;
  }
  .chip:hover { background: rgba(34, 211, 238, 0.2); border-color: var(--cyan); color: #fff; }
  .jarvis-reply {
    margin-top: 10px; padding: 10px 12px; border-radius: 8px;
    background: rgba(3, 12, 24, 0.88); border-left: 3px solid var(--cyan);
    font-family: 'JetBrains Mono', monospace; font-size: 12px; color: #cffafe; line-height: 1.5;
    display: flex; justify-content: space-between; align-items: flex-start; gap: 10px;
  }

  /* Track Switcher & Head-to-Head Banner */
  .track-row { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px; margin-bottom: 14px; }
  .tabs { display: flex; gap: 8px; flex-wrap: wrap; }
  .tab {
    font-family: 'Orbitron', monospace; font-size: 11.5px; font-weight: 700; letter-spacing: 0.8px;
    padding: 9px 16px; border-radius: 9px; cursor: pointer;
    background: var(--panel); border: 1px solid var(--border); color: var(--muted); transition: all 0.2s;
  }
  .tab.active {
    background: linear-gradient(135deg, rgba(34, 211, 238, 0.24), rgba(59, 130, 246, 0.34));
    border-color: var(--cyan); color: #fff; box-shadow: 0 0 18px rgba(34, 211, 238, 0.25);
  }
  .h2h-strip {
    display: flex; gap: 12px; flex-wrap: wrap; align-items: center;
    font-family: 'JetBrains Mono', monospace; font-size: 11.5px;
    background: var(--panel); border: 1px solid var(--border); border-radius: 9px; padding: 7px 14px;
  }

  /* Tactical HUD Panel */
  .panel {
    position: relative; background: var(--panel); border: 1px solid var(--border);
    border-radius: 12px; padding: 16px; backdrop-filter: blur(10px);
    box-shadow: 0 8px 28px rgba(0, 0, 0, 0.35), inset 0 0 18px rgba(34, 211, 238, 0.03);
    transition: border-color 0.25s, box-shadow 0.25s;
  }
  .panel:hover { border-color: rgba(34, 211, 238, 0.42); }
  .panel.highlight { border-color: var(--cyan); box-shadow: 0 0 28px rgba(34, 211, 238, 0.35); }
  .panel::before, .panel::after {
    content: ""; position: absolute; width: 11px; height: 11px; border: 1.5px solid var(--cyan); pointer-events: none; opacity: 0.7;
  }
  .panel::before { top: -1px; left: -1px; border-right: 0; border-bottom: 0; border-radius: 12px 0 0 0; }
  .panel::after { bottom: -1px; right: -1px; border-left: 0; border-top: 0; border-radius: 0 0 12px 0; }
  .panel h3 {
    margin: 0 0 12px 0; font-family: 'Orbitron', monospace; font-size: 11px; font-weight: 700;
    letter-spacing: 1.4px; text-transform: uppercase; color: var(--cyan);
    display: flex; justify-content: space-between; align-items: center; gap: 8px;
  }

  /* Grids */
  .grid-4 { display: grid; grid-template-columns: repeat(auto-fit, minmax(245px, 1fr)); gap: 14px; margin-bottom: 16px; }
  .grid-hero { display: grid; grid-template-columns: 360px 1fr; gap: 16px; margin-bottom: 16px; }
  .grid-2 { display: grid; grid-template-columns: 1.35fr 1fr; gap: 16px; margin-bottom: 16px; }
  @media (max-width: 1020px) { .grid-hero, .grid-2 { grid-template-columns: 1fr; } }

  .kpi-val { font-family: 'Orbitron', monospace; font-size: 25px; font-weight: 800; color: #f8fafc; letter-spacing: 0.5px; margin: 2px 0 6px 0; }
  .kpi-sub { font-family: 'JetBrains Mono', monospace; font-size: 11.5px; color: var(--muted); line-height: 1.55; }
  .pos { color: #34d399; } .neg { color: #fb7185; } .amber { color: #fbbf24; } .cyan { color: var(--cyan); }

  /* Pod Status Matrix */
  .pod-matrix { display: grid; grid-template-columns: repeat(2, 1fr); gap: 6px; margin-top: 8px; }
  .pod-led {
    font-family: 'JetBrains Mono', monospace; font-size: 10.5px; padding: 5px 8px; border-radius: 6px;
    background: rgba(3, 10, 22, 0.8); border: 1px solid var(--border); display: flex; justify-content: space-between; align-items: center;
  }
  .led-on { color: #34d399; border-color: rgba(16, 185, 129, 0.45); }
  .led-idle { color: var(--muted); }
  .led-hot { color: var(--cyan); border-color: rgba(34, 211, 238, 0.55); box-shadow: 0 0 10px rgba(34, 211, 238, 0.2); }

  /* Arc Reactor Core & Leverage Gauge */
  .reactor-panel { display: flex; flex-direction: column; align-items: center; justify-content: space-between; }
  .reactor-svg { width: 210px; height: 210px; filter: drop-shadow(0 0 18px rgba(34, 211, 238, 0.3)); }
  .spin-slow { transform-origin: 110px 110px; animation: spinCW 24s linear infinite; }
  .spin-rev { transform-origin: 110px 110px; animation: spinCCW 15s linear infinite; }
  @keyframes spinCW { from { transform: rotate(0deg); } to { transform: rotate(360deg); } }
  @keyframes spinCCW { from { transform: rotate(360deg); } to { transform: rotate(0deg); } }
  .bar-bg { width: 100%; background: rgba(15, 23, 42, 0.9); border: 1px solid var(--border); height: 10px; border-radius: 99px; overflow: hidden; margin: 8px 0; }
  .bar-fill { height: 100%; background: linear-gradient(90deg, #10b981, #22d3ee, #f59e0b); transition: width 0.5s ease; }

  /* Kite Auth Drawer */
  .kite-drawer {
    display: flex; gap: 8px; flex-wrap: wrap; align-items: center; margin-bottom: 16px;
    background: rgba(8, 17, 32, 0.78); border: 1px solid var(--border); border-radius: 10px; padding: 10px 14px;
  }
  .kite-drawer input {
    flex: 1; min-width: 210px; background: rgba(2, 8, 18, 0.9); border: 1px solid var(--border);
    color: var(--text); padding: 8px 11px; border-radius: 7px; font-family: 'JetBrains Mono', monospace; font-size: 12px;
  }

  /* Tables */
  table { width: 100%; border-collapse: collapse; font-family: 'JetBrains Mono', monospace; font-size: 11.5px; }
  th, td { text-align: left; padding: 9px 10px; border-bottom: 1px solid rgba(34, 211, 238, 0.12); }
  th { color: var(--muted); font-weight: 600; font-size: 10px; text-transform: uppercase; letter-spacing: 0.8px; }
  tbody tr:hover { background: rgba(34, 211, 238, 0.06); }
  .num { text-align: right; font-variant-numeric: tabular-nums; }
  .pod-pill { font-size: 9.5px; padding: 2px 7px; border-radius: 5px; font-weight: 700; letter-spacing: 0.4px; }
  .POD1 { background: rgba(59, 130, 246, 0.22); color: #60a5fa; border: 1px solid rgba(59, 130, 246, 0.4); }
  .POD2 { background: rgba(168, 85, 247, 0.22); color: #c084fc; border: 1px solid rgba(168, 85, 247, 0.4); }
  .POD4_GOLD { background: rgba(245, 158, 11, 0.22); color: #fbbf24; border: 1px solid rgba(245, 158, 11, 0.4); }
  .TREASURY_LIQUIDCASE { background: rgba(16, 185, 129, 0.22); color: #34d399; border: 1px solid rgba(16, 185, 129, 0.4); }

  /* Mobile Polish */
  @media (max-width: 720px) {
    header { padding: 10px 12px; }
    .container { padding: 12px; }
    .kpi-val { font-size: 21px; }
    .brand-title { font-size: 14px; }
    .clock-strip { width: 100%; justify-content: space-between; }
    .hdr-actions { width: 100%; }
    .btn { flex: 1; justify-content: center; padding: 9px 8px; }
    .reactor-svg { width: 180px; height: 180px; }
  }
</style>
</head>
<body>
<header>
  <div class="brand-wrap">
    <div>
      <div class="brand-title">MAAGHAWON <span style="color:var(--cyan);">//</span> APEX-INDIA VIRTUAL TERMINAL</div>
      <div class="brand-sub">STARK-HUD TELEMETRY · PROSPECTIVE PAPER SHADOW ENGINE</div>
    </div>
    <span class="pill pill-paper"><span class="dot"></span>PAPER SHADOW · ZERO LIVE ORDERS</span>
    <span id="kiteBadge" class="pill pill-warn"><span class="dot"></span>KITE: INITIALIZING</span>
  </div>

  <div class="clock-strip">
    <div class="clock-box">
      <span id="marketPhase" class="cyan">SYNC</span>
      <span id="istClock" class="clock-time">--:--:-- IST</span>
    </div>
    <div class="clock-box">
      <span style="color:var(--muted);">NEXT:</span>
      <span id="nextEvent" class="countdown">--</span>
    </div>
  </div>

  <div class="hdr-actions">
    <button id="btnVoice" class="btn" onclick="toggleVoice()">🔇 VOICE: OFF</button>
    <button class="btn btn-cyan" onclick="jarvisBriefing()">⚡ BRIEFING</button>
    <button class="btn btn-green" onclick="runEodSync(false)">↻ EOD MARK</button>
    <button class="btn" onclick="runEodSync(true)">✈ TELEGRAM</button>
    <button id="btnLogout" class="btn" style="display:none;" onclick="doLogout()">⏻ LOGOUT</button>
  </div>
</header>

<div class="container">
  <!-- J.A.R.V.I.S. Interactive Command & Voice Console -->
  <div class="jarvis-bar">
    <div class="jarvis-top">
      <span class="jarvis-tag">J.A.R.V.I.S.</span>
      <input id="jarvisInput" class="jarvis-input" type="text" placeholder="Ask JARVIS... (press / or type: briefing, compare, mtf, holdings, tax, kite, eod, help)" onkeydown="if(event.key==='Enter') runJarvisCommand();" />
      <button id="btnMic" class="btn btn-cyan" onclick="startVoiceInput()" title="Voice Command">🎤 SPEAK</button>
      <button class="btn btn-cyan" onclick="runJarvisCommand()">EXECUTE</button>
    </div>
    <div class="jarvis-chips">
      <span class="chip" onclick="quickCmd('briefing')">Executive Briefing</span>
      <span class="chip" onclick="quickCmd('compare')">Compare V4 vs V3</span>
      <span class="chip" onclick="quickCmd('mtf')">Pod 3 MTF Fuel</span>
      <span class="chip" onclick="quickCmd('holdings')">Inspect Holdings</span>
      <span class="chip" onclick="quickCmd('tax')">FIFO Tax Status</span>
      <span class="chip" onclick="quickCmd('incidents')">Audit Log</span>
      <span class="chip" onclick="quickCmd('kite')">Kite Auth</span>
    </div>
    <div id="jarvisReply" class="jarvis-reply">
      <span id="jarvisText">J.A.R.V.I.S. online. All systems nominal in PAPER_SHADOW_ONLY_ZERO_LIVE_ORDERS mode. Awaiting telemetry...</span>
      <span id="syncAge" class="mono" style="color:var(--muted);white-space:nowrap;font-size:10.5px;">SYNC --</span>
    </div>
  </div>

  <!-- Collapsible / Inline Kite Auth Strip -->
  <div id="kitePanel" class="kite-drawer">
    <a id="kiteLoginLink" href="#" target="_blank" class="btn btn-cyan">1. KITE LOGIN</a>
    <input id="reqTokenInput" type="text" placeholder="Paste Zerodha redirect URL (iOS/Android/Desktop) or 32-char token..." />
    <button class="btn btn-green" onclick="submitToken()">2. CONNECT KITE</button>
    <span id="toast" class="mono amber" style="font-size:11.5px;"></span>
  </div>

  <!-- Track Switcher + Live Head-to-Head Spread -->
  <div class="track-row">
    <div class="tabs">
      <button id="btnTrackV4" class="tab active" onclick="selectTrack('V4_4POD')">V4_4POD · CHALLENGER (56/24/20 + P3)</button>
      <button id="btnTrackV3" class="tab" onclick="selectTrack('V3_FROZEN')">V3_FROZEN · CONTROL (70/30 + P3)</button>
    </div>
    <div class="h2h-strip">
      <span>V4 vs V3 SPREAD: <strong id="h2hSpread" class="cyan">--</strong></span>
      <span style="color:var(--border);">|</span>
      <span>BHAVCOPY: <strong id="bhavDate" class="cyan">--</strong></span>
      <span style="color:var(--border);">|</span>
      <span>CADENCE: <strong id="pollRate" class="pos">30s</strong></span>
    </div>
  </div>

  <!-- 4 Holographic KPI Pods -->
  <div class="grid-4">
    <div class="panel" id="cardNav">
      <h3>Virtual Account NAV <span id="kpiRetBadge" class="mono">--</span></h3>
      <div id="kpiNav" class="kpi-val">₹3,00,000.00</div>
      <div id="kpiPnl" class="kpi-sub">Total P&L: ₹0.00 (0.00%)</div>
    </div>
    <div class="panel" id="cardCash">
      <h3>Liquidity Matrix <span class="mono cyan">SETTLED</span></h3>
      <div id="kpiCash" class="kpi-val">₹0.00</div>
      <div id="kpiInv" class="kpi-sub">Invested: ₹0 | T+1 Unsettled: ₹0</div>
    </div>
    <div class="panel" id="cardRegime">
      <h3>Regime & 4-Pod Matrix <span id="kpiRegime" class="mono cyan">--</span></h3>
      <div class="pod-matrix">
        <div id="ledP1" class="pod-led led-idle"><span>P1 EQ</span><span>--</span></div>
        <div id="ledP2" class="pod-led led-idle"><span>P2 SIP</span><span>--</span></div>
        <div id="ledP3" class="pod-led led-idle"><span>P3 MTF</span><span>--</span></div>
        <div id="ledP4" class="pod-led led-idle"><span>P4 GOLD</span><span>--</span></div>
      </div>
    </div>
    <div class="panel" id="cardTax">
      <h3>Tax & Friction Ledger <span class="mono">FIFO</span></h3>
      <div id="kpiTax" class="kpi-val">₹0.00</div>
      <div id="kpiCosts" class="kpi-sub">Charges + DP: ₹0 | MTF Int: ₹0</div>
    </div>
  </div>

  <!-- Centerpiece Stark Hero Row: Arc-Reactor Core + Dual-Track Equity Curve -->
  <div class="grid-hero">
    <div class="panel reactor-panel" id="cardMtf">
      <h3 style="width:100%;">Arc-Reactor · MTF Core <span id="levVal" class="mono cyan">0.00×</span></h3>
      <svg class="reactor-svg" viewBox="0 0 220 220" aria-label="MTF Leverage Arc Reactor">
        <defs>
          <linearGradient id="arcGrad" x1="0%" y1="0%" x2="100%" y2="100%">
            <stop offset="0%" stop-color="#10b981" />
            <stop offset="50%" stop-color="#22d3ee" />
            <stop offset="100%" stop-color="#f59e0b" />
          </linearGradient>
        </defs>
        <circle cx="110" cy="110" r="96" fill="none" stroke="rgba(34,211,238,0.14)" stroke-width="2" />
        <circle class="spin-slow" cx="110" cy="110" r="88" fill="none" stroke="rgba(34,211,238,0.45)" stroke-width="2" stroke-dasharray="18 10 5 10" />
        <circle cx="110" cy="110" r="74" fill="none" stroke="rgba(15,23,42,0.9)" stroke-width="11" />
        <circle id="levArc" cx="110" cy="110" r="74" fill="none" stroke="url(#arcGrad)" stroke-width="11"
          stroke-linecap="round" stroke-dasharray="465" stroke-dashoffset="465" transform="rotate(-90 110 110)" style="transition:stroke-dashoffset 0.7s ease;" />
        <circle class="spin-rev" cx="110" cy="110" r="56" fill="none" stroke="rgba(56,189,248,0.45)" stroke-width="1.5" stroke-dasharray="8 8" />
        <circle id="coreGlow" cx="110" cy="110" r="44" fill="rgba(34,211,238,0.10)" stroke="#22d3ee" stroke-width="1.5" />
        <text id="arcLevText" x="110" y="106" text-anchor="middle" fill="#f0fdff" font-family="Orbitron, monospace" font-size="22" font-weight="800">0.00×</text>
        <text x="110" y="124" text-anchor="middle" fill="#7da2c4" font-family="JetBrains Mono, monospace" font-size="9.5" letter-spacing="1.2">CAP 2.50× MTF</text>
      </svg>
      <div style="width:100%;">
        <div class="bar-bg"><div id="levBar" class="bar-fill" style="width:0%"></div></div>
        <div class="kpi-sub">
          <div>Pod 3 Overnight Notional: <strong id="p3Notional" class="cyan">₹0.00</strong></div>
          <div>Blocked MTF Margin: <strong id="p3Blocked" class="amber">₹0.00</strong></div>
          <div>Pod 3 Unrealised P&L: <strong id="p3Pnl">₹0.00</strong></div>
          <div>Usable MTF Cash (90% RMS): <strong id="usableCash" class="pos">₹0.00</strong></div>
        </div>
      </div>
    </div>

    <div class="panel" id="cardChart">
      <h3>Live Equity Curve vs. Nifty 50 <span class="mono muted">% RETURN SINCE INCEPTION</span></h3>
      <div style="position:relative;height:300px;width:100%;">
        <canvas id="navChart"></canvas>
      </div>
    </div>
  </div>

  <!-- Live Virtual Holdings -->
  <div class="panel" id="cardHoldings" style="margin-bottom:16px;">
    <h3>Live Virtual Holdings (<span id="holdCount">0</span> Positions) <span id="kpiGold" class="mono amber">--</span></h3>
    <div style="overflow-x:auto;">
      <table>
        <thead>
          <tr>
            <th>Symbol</th><th>Pod</th><th class="num">Qty</th><th class="num">Avg ₹</th>
            <th class="num">LTP ₹</th><th class="num">Value (₹)</th><th class="num">P&L (₹)</th>
            <th class="num">P&L (%)</th><th class="num">Days</th>
          </tr>
        </thead>
        <tbody id="holdingsBody"></tbody>
      </table>
    </div>
  </div>

  <!-- Blotter + FIFO Tax -->
  <div class="grid-2">
    <div class="panel" id="cardBlotter">
      <h3>Tamper-Evident SHA-256 Blotter <span class="mono pos">CHAIN LOCKED</span></h3>
      <div style="overflow-x:auto;">
        <table>
          <thead>
            <tr><th>Date</th><th>Track</th><th>Side</th><th>Symbol</th><th class="num">Qty</th><th class="num">Fill ₹</th><th class="num">Cost+DP</th><th>SHA-256</th></tr>
          </thead>
          <tbody id="blotterBody"></tbody>
        </table>
      </div>
    </div>
    <div class="panel" id="cardTaxTable">
      <h3>Indian FIFO Tax Ledger <span class="mono cyan">111A / 112A / 50AA</span></h3>
      <div style="overflow-x:auto;">
        <table>
          <thead>
            <tr><th>FY</th><th class="num">STCG</th><th class="num">LTCG</th><th class="num">Slab/50AA</th><th class="num">Tax Due</th></tr>
          </thead>
          <tbody id="taxBody"></tbody>
        </table>
      </div>
    </div>
  </div>

  <!-- Rule #11 Operational Telemetry Feed -->
  <div class="panel" id="cardEvents">
    <h3>Operational Audit & Incident Telemetry <span class="mono">RULE #11 · HONEST LOG</span></h3>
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
let voiceEnabled = false;
let lastSyncTs = null;
let pollTimer = null;
const animState = { nav: 300000, cash: 0, tax: 0 };

function fmtINR(x) {
  return '₹' + Number(x || 0).toLocaleString('en-IN', {minimumFractionDigits: 2, maximumFractionDigits: 2});
}

function animateINR(elId, key, targetVal) {
  const el = document.getElementById(elId);
  if (!el) return;
  const startVal = Number(animState[key] ?? targetVal);
  const endVal = Number(targetVal || 0);
  if (Math.abs(endVal - startVal) < 0.01) {
    el.textContent = fmtINR(endVal);
    animState[key] = endVal;
    return;
  }
  const dur = 520;
  const t0 = performance.now();
  function step(now) {
    const p = Math.min(1, (now - t0) / dur);
    const ease = 1 - Math.pow(1 - p, 3);
    const cur = startVal + (endVal - startVal) * ease;
    el.textContent = fmtINR(cur);
    if (p < 1) requestAnimationFrame(step);
    else animState[key] = endVal;
  }
  requestAnimationFrame(step);
}

/* Live IST Market Clock & Next-Event Countdown */
function updateIstClock() {
  const now = new Date();
  const istMs = now.getTime() + (now.getTimezoneOffset() * 60000) + (5.5 * 3600000);
  const ist = new Date(istMs);
  const hh = String(ist.getHours()).padStart(2, '0');
  const mm = String(ist.getMinutes()).padStart(2, '0');
  const ss = String(ist.getSeconds()).padStart(2, '0');
  document.getElementById('istClock').textContent = `${hh}:${mm}:${ss} IST`;

  const day = ist.getDay();
  const mins = ist.getHours() * 60 + ist.getMinutes();
  const isWknd = (day === 0 || day === 6);
  let phase = 'AFTER HOURS';
  if (isWknd) phase = 'WEEKEND';
  else if (mins >= 525 && mins < 555) phase = 'PRE-OPEN';
  else if (mins >= 555 && mins < 915) phase = 'NSE LIVE';
  else if (mins >= 915 && mins <= 930) phase = 'POD3 WINDOW';
  document.getElementById('marketPhase').textContent = phase;

  const slots = [
    { m: 8*60+45, label: '08:45 AUTH' },
    { m: 9*60+15, label: '09:15 OPEN' },
    { m: 9*60+20, label: '09:20 P3 EXIT' },
    { m: 15*60+20, label: '15:20 CLOSE/MTF' },
    { m: 19*60+0,  label: '19:00 EOD SYNC' }
  ];
  const curSec = ist.getHours()*3600 + ist.getMinutes()*60 + ist.getSeconds();
  let nxt = null;
  if (!isWknd) {
    for (const s of slots) {
      if (s.m * 60 > curSec) { nxt = { diff: s.m * 60 - curSec, label: s.label }; break; }
    }
  }
  if (!nxt) {
    const daysAhead = (day === 5) ? 3 : (day === 6 ? 2 : 1);
    const diff = (daysAhead * 86400) - curSec + (8*3600 + 45*60);
    nxt = { diff, label: '08:45 AUTH' };
  }
  const dh = String(Math.floor(nxt.diff / 3600)).padStart(2, '0');
  const dm = String(Math.floor((nxt.diff % 3600) / 60)).padStart(2, '0');
  const ds = String(nxt.diff % 60).padStart(2, '0');
  document.getElementById('nextEvent').textContent = `T-${dh}:${dm}:${ds} → ${nxt.label}`;

  if (lastSyncTs) {
    const age = Math.max(0, Math.floor((Date.now() - lastSyncTs) / 1000));
    document.getElementById('syncAge').textContent = `SYNC ${age}s AGO`;
  }
  return (!isWknd && mins >= 550 && mins <= 935);
}

function selectTrack(t) {
  currentTrack = t;
  document.getElementById('btnTrackV4').classList.toggle('active', t === 'V4_4POD');
  document.getElementById('btnTrackV3').classList.toggle('active', t === 'V3_FROZEN');
  if (latestData) render(latestData);
}

function jarvisSay(text, speakNow = false) {
  document.getElementById('jarvisText').textContent = text;
  if ((voiceEnabled || speakNow) && 'speechSynthesis' in window) {
    try {
      window.speechSynthesis.cancel();
      const u = new SpeechSynthesisUtterance(text.replace(/[₹]/g, 'Rupees '));
      u.rate = 1.03; u.pitch = 0.95;
      window.speechSynthesis.speak(u);
    } catch (e) {}
  }
}

function toggleVoice() {
  voiceEnabled = !voiceEnabled;
  const b = document.getElementById('btnVoice');
  b.textContent = voiceEnabled ? '🔊 VOICE: ON' : '🔇 VOICE: OFF';
  b.classList.toggle('btn-voice-on', voiceEnabled);
  jarvisSay(voiceEnabled ? 'Voice telemetry engaged, sir. J.A.R.V.I.S. is listening.' : 'Voice output muted.');
}

function focusPanel(id) {
  document.querySelectorAll('.panel.highlight').forEach(p => p.classList.remove('highlight'));
  const el = document.getElementById(id);
  if (el) {
    el.classList.add('highlight');
    el.scrollIntoView({ behavior: 'smooth', block: 'center' });
    setTimeout(() => el.classList.remove('highlight'), 2400);
  }
}

function jarvisBriefing() {
  if (!latestData || !latestData.tracks) { jarvisSay('Telemetry still loading.'); return; }
  const v4 = latestData.tracks.V4_4POD;
  const v3 = latestData.tracks.V3_FROZEN;
  const spread = (v4.nav_inr - v3.nav_inr);
  const k = latestData.kite && latestData.kite.connected ? `Kite live, Nifty at ${latestData.kite.nifty50_ltp}` : 'Kite offline in Bhavcopy mode';
  const reg = (v4.regime && v4.regime.label) ? v4.regime.label : 'INITIALIZING';
  const p3 = v4.pod3_overnight_notional_inr > 0
    ? `Pod 3 MTF active at ${fmtINR(v4.pod3_overnight_notional_inr)} with ${fmtINR(v4.blocked_mtf_margin_inr)} blocked margin.`
    : `Pod 3 MTF flat, ${fmtINR(v4.free_cash_inr)} settled cash ready.`;
  const msg = `Executive briefing: V4 Challenger NAV is ${fmtINR(v4.nav_inr)} (${v4.total_return_pct >= 0 ? '+' : ''}${v4.total_return_pct}%), ${spread >= 0 ? 'ahead of' : 'behind'} V3 Control by ${fmtINR(Math.abs(spread))}. Regime is ${reg}. ${p3} ${k}.`;
  jarvisSay(msg);
}

function quickCmd(cmd) {
  document.getElementById('jarvisInput').value = cmd;
  runJarvisCommand();
}

function runJarvisCommand() {
  const inp = document.getElementById('jarvisInput');
  const q = (inp.value || '').trim().toLowerCase();
  if (!q) { jarvisBriefing(); return; }

  if (q.includes('brief') || q.includes('status') || q.includes('report')) {
    jarvisBriefing();
  } else if (q.includes('v4')) {
    selectTrack('V4_4POD');
    jarvisSay('Switched HUD telemetry to V4_4POD Challenger track.');
  } else if (q.includes('v3')) {
    selectTrack('V3_FROZEN');
    jarvisSay('Switched HUD telemetry to V3_FROZEN Control track.');
  } else if (q.includes('compare') || q.includes('spread') || q.includes('alpha')) {
    if (!latestData) return;
    const v4 = latestData.tracks.V4_4POD, v3 = latestData.tracks.V3_FROZEN;
    const d = v4.nav_inr - v3.nav_inr;
    jarvisSay(`Head-to-head: V4 ${fmtINR(v4.nav_inr)} (${v4.total_return_pct}%) vs V3 ${fmtINR(v3.nav_inr)} (${v3.total_return_pct}%). Net spread: ${d >= 0 ? '+' : ''}${fmtINR(d)}. V4 holdings: ${v4.holdings.length}, V3 holdings: ${v3.holdings.length}.`);
    focusPanel('cardChart');
  } else if (q.includes('mtf') || q.includes('margin') || q.includes('leverage') || q.includes('pod 3') || q.includes('pod3')) {
    const tr = latestData?.tracks?.[currentTrack];
    if (tr) jarvisSay(`${currentTrack} MTF telemetry: Settled fuel ${fmtINR(tr.free_cash_inr)}, T+1 unsettled ${fmtINR(tr.unsettled_cash_inr || 0)}, blocked MTF margin ${fmtINR(tr.blocked_mtf_margin_inr)}, overnight notional ${fmtINR(tr.pod3_overnight_notional_inr)}, combined leverage ${tr.combined_leverage.toFixed(2)}x of 2.50x cap.`);
    focusPanel('cardMtf');
  } else if (q.includes('hold') || q.includes('pos') || q.includes('stock')) {
    const tr = latestData?.tracks?.[currentTrack];
    if (tr) jarvisSay(`${currentTrack} holds ${tr.holdings.length} positions totaling ${fmtINR(tr.core_invested_inr)} (${tr.holdings.map(h => h.symbol).join(', ')}).`);
    focusPanel('cardHoldings');
  } else if (q.includes('tax') || q.includes('fifo') || q.includes('50aa')) {
    const tr = latestData?.tracks?.[currentTrack];
    if (tr) jarvisSay(`${currentTrack} FIFO tax accrued: ${fmtINR(tr.total_tax_accrued_inr)}. Cumulative charges + DP: ${fmtINR(tr.total_charges_inr + tr.total_dp_inr)}. MTF interest: ${fmtINR(tr.total_mtf_interest_inr)}.`);
    focusPanel('cardTaxTable');
  } else if (q.includes('blotter') || q.includes('fill') || q.includes('trade')) {
    jarvisSay(`Displaying tamper-evident SHA-256 blotter (${(latestData?.blotter || []).length} recent fills).`);
    focusPanel('cardBlotter');
  } else if (q.includes('incident') || q.includes('audit') || q.includes('event') || q.includes('log')) {
    jarvisSay(`Rule #11 operational log active: ${(latestData?.events || []).length} recent telemetry events recorded.`);
    focusPanel('cardEvents');
  } else if (q.includes('kite') || q.includes('token') || q.includes('auth')) {
    const k = latestData?.kite;
    jarvisSay(k?.connected ? `Kite Connect is LIVE (Nifty 50: ${k.nifty50_ltp}).` : 'Kite session expired. Tap 1. KITE LOGIN above and paste the redirect URL.');
    document.getElementById('reqTokenInput').focus();
  } else if (q.includes('eod') || q.includes('sync') || q.includes('refresh')) {
    runEodSync(false);
  } else if (q.includes('voice') || q.includes('mute')) {
    toggleVoice();
  } else if (q.includes('help')) {
    jarvisSay('Commands: briefing, v4, v3, compare, mtf, holdings, tax, blotter, incidents, kite, eod, voice. Press / anywhere to focus J.A.R.V.I.S.');
  } else {
    jarvisSay(`Command "${q}" not recognized. Try: briefing, compare, mtf, holdings, tax, blotter, incidents, kite, or help.`);
  }
  inp.value = '';
}

function startVoiceInput() {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) {
    jarvisSay('Browser speech recognition unavailable here. Type any command or tap the chips below.');
    return;
  }
  const btn = document.getElementById('btnMic');
  const rec = new SR();
  rec.lang = 'en-IN';
  rec.interimResults = false;
  btn.textContent = '● LISTENING...';
  rec.onresult = (ev) => {
    const said = ev.results[0][0].transcript;
    document.getElementById('jarvisInput').value = said;
    if (!voiceEnabled) toggleVoice();
    runJarvisCommand();
  };
  rec.onerror = () => { jarvisSay('Voice capture timed out. Tap SPEAK again or type a command.'); };
  rec.onend = () => { btn.textContent = '🎤 SPEAK'; };
  rec.start();
}

/* Global keyboard shortcut: press / or Cmd+K to summon JARVIS */
document.addEventListener('keydown', (e) => {
  if ((e.key === '/' || ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k')) && document.activeElement.tagName !== 'INPUT') {
    e.preventDefault();
    document.getElementById('jarvisInput').focus();
  }
});

async function fetchState() {
  try {
    const res = await fetch('/api/state');
    if (res.status === 401) {
      window.location.replace('/login');
      return;
    }
    latestData = await res.json();
    lastSyncTs = Date.now();
    render(latestData);
    scheduleNextPoll();
  } catch (e) {
    document.getElementById('syncAge').textContent = 'LINK RETRYING...';
  }
}

function scheduleNextPoll() {
  if (pollTimer) clearTimeout(pollTimer);
  const liveMarket = updateIstClock();
  const kiteLive = Boolean(latestData?.kite?.connected);
  const ms = (liveMarket && kiteLive) ? 5000 : 30000;
  document.getElementById('pollRate').textContent = (ms / 1000) + 's';
  pollTimer = setTimeout(fetchState, ms);
}

function render(data) {
  const lb = document.getElementById('btnLogout');
  if (lb) lb.style.display = data.auth_enabled ? 'inline-block' : 'none';

  const k = data.kite || {};
  const kb = document.getElementById('kiteBadge');
  if (k.connected) {
    kb.innerHTML = '<span class="dot"></span>KITE LIVE · NIFTY ' + (k.nifty50_ltp || '');
    kb.className = 'pill pill-live';
  } else {
    kb.innerHTML = '<span class="dot"></span>KITE STANDBY · BHAVCOPY';
    kb.className = 'pill pill-warn';
  }
  if (data.login_url) document.getElementById('kiteLoginLink').href = data.login_url;
  document.getElementById('bhavDate').textContent = data.last_bhavcopy_date || '—';

  const v4 = data.tracks?.V4_4POD;
  const v3 = data.tracks?.V3_FROZEN;
  if (v4 && v3) {
    const sp = v4.nav_inr - v3.nav_inr;
    const spEl = document.getElementById('h2hSpread');
    spEl.textContent = `${sp >= 0 ? '+' : ''}${fmtINR(sp)} (${(v4.total_return_pct - v3.total_return_pct >= 0 ? '+' : '')}${(v4.total_return_pct - v3.total_return_pct).toFixed(2)}%)`;
    spEl.className = sp >= 0 ? 'pos' : 'neg';
  }

  const tr = data.tracks[currentTrack];
  if (!tr) return;

  animateINR('kpiNav', 'nav', tr.nav_inr);
  const pnlCls = tr.total_pnl_inr >= 0 ? 'pos' : 'neg';
  const retBadge = document.getElementById('kpiRetBadge');
  retBadge.textContent = `${tr.total_return_pct >= 0 ? '+' : ''}${tr.total_return_pct}%`;
  retBadge.className = 'mono ' + pnlCls;
  document.getElementById('kpiPnl').innerHTML = `Total P&L: <span class="${pnlCls}">${fmtINR(tr.total_pnl_inr)}</span> · Start: ₹3,00,000`;

  animateINR('kpiCash', 'cash', tr.free_cash_inr);
  document.getElementById('kpiInv').textContent = `Invested: ${fmtINR(tr.core_invested_inr)} | T+1 Unsettled: ${fmtINR(tr.unsettled_cash_inr || 0)}`;

  const reg = tr.regime ? tr.regime.label : 'INITIALIZING';
  document.getElementById('kpiRegime').textContent = reg;
  document.getElementById('kpiGold').textContent = currentTrack === 'V4_4POD'
    ? ('POD 4: ' + (tr.pod4_gold_active ? 'ACTIVE (20% GOLDBEES)' : 'TIER-2 TREASURY (LIQUIDCASE)'))
    : 'FROZEN V3 CONTROL (NO POD 4)';

  /* 4-Pod LED Matrix */
  const hasP1 = tr.holdings.some(h => h.pod === 'POD1');
  const hasP2 = tr.holdings.some(h => h.pod === 'POD2');
  const hasP3 = tr.pod3_overnight_notional_inr > 0;
  const hasLC = tr.holdings.some(h => h.pod === 'TREASURY_LIQUIDCASE');
  const setLed = (id, label, txt, cls) => {
    const el = document.getElementById(id);
    el.className = 'pod-led ' + cls;
    el.innerHTML = `<span>${label}</span><span>${txt}</span>`;
  };
  setLed('ledP1', 'P1 EQ', hasP1 ? 'ACTIVE' : 'SHIELD', hasP1 ? 'led-on' : 'led-idle');
  setLed('ledP2', 'P2 SIP', hasP2 ? 'IN WINDOW' : 'MTF CASH', hasP2 ? 'led-hot' : 'led-idle');
  setLed('ledP3', 'P3 MTF', hasP3 ? 'OPEN' : 'FLAT', hasP3 ? 'led-hot' : 'led-idle');
  setLed('ledP4', currentTrack === 'V4_4POD' ? 'P4 GOLD' : 'P4 N/A',
    currentTrack === 'V4_4POD' ? (tr.pod4_gold_active ? 'GOLD ON' : (hasLC ? 'LIQUIDCASE' : 'CASH')) : 'DISABLED',
    currentTrack === 'V4_4POD' && (tr.pod4_gold_active || hasLC) ? 'led-on' : 'led-idle');

  animateINR('kpiTax', 'tax', tr.total_tax_accrued_inr);
  document.getElementById('kpiCosts').textContent = `Charges+DP: ${fmtINR(tr.total_charges_inr + tr.total_dp_inr)} | MTF Int: ${fmtINR(tr.total_mtf_interest_inr)}`;

  /* Arc-Reactor Leverage Ring */
  const lev = Number(tr.combined_leverage || 0);
  const pct = Math.min(1, lev / 2.5);
  document.getElementById('levVal').textContent = lev.toFixed(2) + '×';
  document.getElementById('arcLevText').textContent = lev.toFixed(2) + '×';
  document.getElementById('levArc').setAttribute('stroke-dashoffset', String(Math.round(465 * (1 - pct))));
  document.getElementById('levBar').style.width = (pct * 100) + '%';
  document.getElementById('p3Notional').textContent = fmtINR(tr.pod3_overnight_notional_inr);
  document.getElementById('p3Blocked').textContent = fmtINR(tr.blocked_mtf_margin_inr);
  const p3p = document.getElementById('p3Pnl');
  p3p.textContent = fmtINR(tr.pod3_unrealised_pnl_inr);
  p3p.className = tr.pod3_unrealised_pnl_inr >= 0 ? 'pos' : 'neg';
  document.getElementById('usableCash').textContent = fmtINR(tr.free_cash_inr * 0.90);

  /* Holdings Table */
  document.getElementById('holdCount').textContent = tr.holdings.length;
  document.getElementById('holdingsBody').innerHTML = tr.holdings.map(h => {
    const c = h.pnl_inr >= 0 ? 'pos' : 'neg';
    const susp = h.suspended ? ' <span class="amber">[SUSP]</span>' : '';
    return `<tr>
      <td><strong>${h.symbol}</strong>${susp}</td>
      <td><span class="pod-pill ${h.pod}">${h.pod}</span></td>
      <td class="num">${h.qty}</td>
      <td class="num">${fmtINR(h.avg_price)}</td>
      <td class="num">${fmtINR(h.ltp)}</td>
      <td class="num">${fmtINR(h.value_inr)}</td>
      <td class="num ${c}">${fmtINR(h.pnl_inr)}</td>
      <td class="num ${c}">${h.pnl_pct >= 0 ? '+' : ''}${h.pnl_pct}%</td>
      <td class="num">${h.holding_days}d</td>
    </tr>`;
  }).join('') || '<tr><td colspan="9" style="text-align:center;color:var(--muted);">No active positions recorded.</td></tr>';

  /* Blotter Table */
  document.getElementById('blotterBody').innerHTML = (data.blotter || []).slice(0, 25).map(b => `<tr>
    <td>${b.trade_date}</td>
    <td>${b.track}</td>
    <td class="${(b.side || '').startsWith('BUY') ? 'pos' : 'neg'}"><strong>${b.side}</strong></td>
    <td>${b.symbol}</td>
    <td class="num">${b.qty}</td>
    <td class="num">${fmtINR(b.fill_price_inr)}</td>
    <td class="num">${fmtINR((b.charges_inr || 0) + (b.dp_inr || 0))}</td>
    <td class="mono" style="color:var(--muted);">${(b.entry_hash || '').slice(0, 10)}…</td>
  </tr>`).join('') || '<tr><td colspan="8" style="text-align:center;color:var(--muted);">No virtual fills recorded yet.</td></tr>';

  /* FIFO Tax Table */
  document.getElementById('taxBody').innerHTML = (tr.tax_schedule || []).map(r => `<tr>
    <td>${r.fy}</td>
    <td class="num">${fmtINR(r.taxable_stcg_inr || 0)}</td>
    <td class="num">${fmtINR(r.taxable_ltcg_inr || 0)}</td>
    <td class="num">${fmtINR(r.gross_slab_inr || 0)}</td>
    <td class="num"><strong>${fmtINR(r.total_tax_inr || 0)}</strong></td>
  </tr>`).join('') || '<tr><td colspan="5" style="text-align:center;color:var(--muted);">No realised FY tax events yet.</td></tr>';

  /* Rule #11 Operational Telemetry Feed */
  document.getElementById('eventsBody').innerHTML = (data.events || []).slice(0, 15).map(e => {
    const cls = e.severity === 'ERROR' ? 'neg' : (e.severity === 'WARNING' ? 'amber' : 'cyan');
    const det = JSON.stringify(e.details || {}).slice(0, 140);
    return `<tr>
      <td style="color:var(--muted);">${(e.timestamp_utc || '').replace('T', ' ').replace('Z', '')}</td>
      <td class="${cls}"><strong>${e.severity || 'INFO'}</strong></td>
      <td>${e.event_type || ''}</td>
      <td style="color:var(--muted);">${det}</td>
    </tr>`;
  }).join('') || '<tr><td colspan="4" style="text-align:center;color:var(--muted);">No operational incidents logged yet.</td></tr>';

  /* Glowing Stark Equity Curve */
  const navs = data.nav_history || [];
  const ctx = document.getElementById('navChart').getContext('2d');
  const gCyan = ctx.createLinearGradient(0, 0, 0, 280);
  gCyan.addColorStop(0, 'rgba(34, 211, 238, 0.28)');
  gCyan.addColorStop(1, 'rgba(34, 211, 238, 0.0)');
  if (chart) chart.destroy();
  chart = new Chart(ctx, {
    type: 'line',
    data: {
      labels: navs.map(n => n.date),
      datasets: [
        { label: 'V4_4POD (%)', data: navs.map(n => n.v4_ret_pct), borderColor: '#22d3ee', backgroundColor: gCyan, fill: true, tension: 0.25, borderWidth: 2.4, pointRadius: 3 },
        { label: 'V3_FROZEN (%)', data: navs.map(n => n.v3_ret_pct), borderColor: '#3b82f6', tension: 0.25, borderWidth: 2, pointRadius: 2.5 },
        { label: 'Nifty 50 (%)', data: navs.map(n => n.nifty50_ret_pct), borderColor: '#64748b', borderDash: [5, 5], tension: 0.25, borderWidth: 1.5, pointRadius: 0 }
      ]
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { labels: { color: '#cbd5e1', font: { family: 'JetBrains Mono', size: 11 } } } },
      scales: {
        x: { ticks: { color: '#7da2c4', font: { family: 'JetBrains Mono', size: 10 } }, grid: { color: 'rgba(34,211,238,0.08)' } },
        y: { ticks: { color: '#7da2c4', font: { family: 'JetBrains Mono', size: 10 } }, grid: { color: 'rgba(34,211,238,0.08)' } }
      }
    }
  });
}

async function submitToken() {
  const val = document.getElementById('reqTokenInput').value.trim();
  if (!val) return;
  document.getElementById('toast').textContent = 'Exchanging Kite token...';
  const res = await fetch('/api/kite_token', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({request_token: val}) });
  if (res.status === 401) { window.location.replace('/login'); return; }
  const j = await res.json();
  const msg = j.ok ? 'Kite telemetry link established.' : ('Kite auth failed: ' + j.error);
  document.getElementById('toast').textContent = msg;
  jarvisSay(msg);
  document.getElementById('reqTokenInput').value = '';
  fetchState();
}

async function runEodSync(sendTg) {
  const label = sendTg ? 'Refresh EOD mark-to-market snapshot & dispatch Telegram briefing (ZERO trades)?' : 'Refresh EOD mark-to-market snapshot (ZERO trades)?';
  if (!window.confirm(label)) return;
  document.getElementById('toast').textContent = sendTg ? 'Syncing EOD + Telegram...' : 'Syncing EOD mark...';
  const res = await fetch('/api/run_cycle', {
    method: 'POST',
    headers: {'Content-Type':'application/json'},
    body: JSON.stringify({cycle_mode: 'eod_sync', send_telegram: sendTg})
  });
  if (res.status === 401) { window.location.replace('/login'); return; }
  const j = await res.json();
  const msg = `EOD mark synchronized (${j.trade_date || 'latest'}, ${j.fills_count || 0} fills).`;
  document.getElementById('toast').textContent = msg;
  jarvisSay(msg);
  fetchState();
}

async function doLogout() {
  await fetch('/api/logout', { method: 'POST' });
  window.location.replace('/login');
}

updateIstClock();
setInterval(updateIstClock, 1000);
fetchState();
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

