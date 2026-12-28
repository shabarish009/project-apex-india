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
    VP_DIR,
    VP_EVENTS_PATH,
    VP_NAV_PATH,
    VP_STATE_PATH,
    arb_fund_nav_as_of,
    blotter_path_for_track,
    check_kite_status,
    compute_track_valuation,
    exchange_kite_request_token,
    fetch_kite_ltps,
    get_kite_login_url,
    load_broker_state,
    load_external_secrets,
    log_operational_event,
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
        secrets_path: Path = DEFAULT_EXTERNAL_SECRETS,
    ) -> None:
        self.username = username
        self.password_hash = password_hash
        self.session_secret = session_secret
        self.enabled = bool(enabled)
        self.secure_cookie = bool(secure_cookie)
        self.session_ttl = int(session_ttl)
        self.secrets_path = Path(secrets_path)
        self._lock = threading.Lock()
        self._failed_by_ip: dict[str, list[float]] = {}
        self._revoked_sids: dict[str, float] = {}
        self._used_magic_jtis: dict[str, float] = {}
        self._webauthn_challenges: dict[str, tuple[str, str, float]] = {}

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
            secrets_path=secrets_path,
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

    # --- WebAuthn / Passkey (Native Face ID / Touch ID) ---

    def _load_passkeys(self) -> list[dict[str, Any]]:
        sec = load_external_secrets(self.secrets_path)
        pks = sec.get("DASHBOARD_PASSKEYS", [])
        return list(pks) if isinstance(pks, list) else []

    def _save_passkeys(self, passkeys: list[dict[str, Any]]) -> None:
        sec = load_external_secrets(self.secrets_path)
        sec["DASHBOARD_PASSKEYS"] = passkeys
        save_external_secrets(sec, self.secrets_path)
        try:
            os.chmod(self.secrets_path, 0o600)
        except OSError:
            pass

    def passkey_count(self) -> int:
        return len(self._load_passkeys())

    def list_passkeys(self) -> list[dict[str, str]]:
        return [
            {
                "id": str(pk.get("id", "")),
                "label": str(pk.get("label", "Passkey")),
                "created_utc": str(pk.get("created_utc", "")),
            }
            for pk in self._load_passkeys()
            if pk.get("id")
        ]

    def revoke_passkey(self, cred_id: str) -> tuple[bool, int]:
        pks = self._load_passkeys()
        kept = [pk for pk in pks if pk.get("id") != cred_id]
        if len(kept) == len(pks):
            return False, len(pks)
        self._save_passkeys(kept)
        return True, len(kept)

    def _issue_webauthn_challenge(self, purpose: str, rp_id: str) -> str:
        ch = _b64u_encode(secrets.token_bytes(32))
        now = time.time()
        with self._lock:
            self._webauthn_challenges = {
                k: v for k, v in self._webauthn_challenges.items() if v[2] > now
            }
            self._webauthn_challenges[ch] = (purpose, rp_id, now + 300.0)
        return ch

    def _consume_webauthn_challenge(self, ch: str, expected_purpose: str) -> str | None:
        now = time.time()
        with self._lock:
            entry = self._webauthn_challenges.pop(ch, None)
        if not entry:
            return None
        purpose, rp_id, exp = entry
        if purpose != expected_purpose or exp < now:
            return None
        return rp_id

    @staticmethod
    def _verify_client_data(client_data_bytes: bytes, expected_type: str, expected_rp_id: str) -> tuple[bool, str, str]:
        try:
            cd = json.loads(client_data_bytes.decode("utf-8"))
        except Exception:
            return False, "", "Malformed clientDataJSON"
        if cd.get("type") != expected_type:
            return False, "", "Unexpected WebAuthn ceremony type"
        origin = str(cd.get("origin", ""))
        parsed = urllib.parse.urlparse(origin)
        if parsed.hostname != expected_rp_id:
            return False, "", f"Origin host mismatch ({parsed.hostname} != {expected_rp_id})"
        if expected_rp_id not in LOOPBACK_HOSTS and parsed.scheme != "https":
            return False, "", "HTTPS origin required for WebAuthn"
        return True, str(cd.get("challenge", "")), ""

    @staticmethod
    def _verify_auth_data(auth_data: bytes, expected_rp_id: str) -> tuple[bool, int, str]:
        if len(auth_data) < 37:
            return False, 0, "authenticatorData too short"
        rp_hash = auth_data[:32]
        expected_hash = hashlib.sha256(expected_rp_id.encode("utf-8")).digest()
        if not hmac.compare_digest(rp_hash, expected_hash):
            return False, 0, "RP ID hash mismatch"
        flags = auth_data[32]
        if not (flags & 0x01):
            return False, 0, "User Present (UP) flag not set"
        if not (flags & 0x04):
            return False, 0, "User Verification (Face ID / biometrics) required"
        sign_count = int.from_bytes(auth_data[33:37], "big")
        return True, sign_count, ""

    def create_passkey_register_options(self, rp_id: str) -> dict[str, Any]:
        challenge = self._issue_webauthn_challenge("register", rp_id)
        existing = self._load_passkeys()
        return {
            "challenge": challenge,
            "rp": {"name": "MaghaWon", "id": rp_id},
            "user": {
                "id": _b64u_encode(self.username.encode("utf-8")),
                "name": self.username,
                "displayName": self.username,
            },
            "pubKeyCredParams": [
                {"type": "public-key", "alg": -7},
                {"type": "public-key", "alg": -257},
            ],
            "authenticatorSelection": {
                "authenticatorAttachment": "platform",
                "userVerification": "required",
                "residentKey": "preferred",
            },
            "excludeCredentials": [{"type": "public-key", "id": pk["id"]} for pk in existing if pk.get("id")],
            "timeout": 60000,
            "attestation": "none",
        }

    def verify_passkey_registration(self, body: dict[str, Any]) -> tuple[bool, int, str]:
        try:
            cred_id = str(body.get("id", "")).strip()
            cd_bytes = _b64u_decode(str(body.get("clientDataJSON", "")))
            auth_data = _b64u_decode(str(body.get("authenticatorData", "")))
            spki_bytes = _b64u_decode(str(body.get("publicKeySpki", "")))
            alg = int(body.get("alg", -7))
        except Exception:
            return False, 400, "Invalid Passkey registration payload."
        if not cred_id or alg not in (-7, -257) or len(spki_bytes) < 32:
            return False, 400, "Unsupported Passkey algorithm or missing public key."
        try:
            cd_preview = json.loads(cd_bytes.decode("utf-8"))
            ch = str(cd_preview.get("challenge", ""))
        except Exception:
            return False, 400, "Invalid clientDataJSON."
        rp_id = self._consume_webauthn_challenge(ch, "register")
        if not rp_id:
            return False, 400, "Expired or invalid Passkey challenge."
        ok_cd, _, err_cd = self._verify_client_data(cd_bytes, "webauthn.create", rp_id)
        if not ok_cd:
            return False, 400, err_cd
        ok_ad, sign_count, err_ad = self._verify_auth_data(auth_data, rp_id)
        if not ok_ad:
            return False, 400, err_ad
        try:
            from cryptography.hazmat.primitives.serialization import load_der_public_key
            load_der_public_key(spki_bytes)
        except Exception:
            return False, 400, "Invalid SPKI public key."
        pks = [pk for pk in self._load_passkeys() if pk.get("id") != cred_id]
        pks.append({
            "id": cred_id,
            "public_key_spki_b64": _b64u_encode(spki_bytes),
            "alg": alg,
            "sign_count": sign_count,
            "label": str(body.get("label", "Face ID / Passkey"))[:60],
            "created_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        })
        self._save_passkeys(pks)
        return True, 200, str(len(pks))

    def create_passkey_login_options(self, rp_id: str) -> dict[str, Any]:
        pks = self._load_passkeys()
        if not pks:
            return {"has_passkeys": False, "options": None}
        challenge = self._issue_webauthn_challenge("login", rp_id)
        return {
            "has_passkeys": True,
            "options": {
                "challenge": challenge,
                "rpId": rp_id,
                "allowCredentials": [{"type": "public-key", "id": pk["id"]} for pk in pks if pk.get("id")],
                "userVerification": "required",
                "timeout": 60000,
            },
        }

    def verify_passkey_login(self, body: dict[str, Any], client_ip: str) -> tuple[bool, int, str]:
        allowed, retry_after = self.check_rate_limit(client_ip)
        if not allowed:
            return False, 429, f"Too many failed attempts. Retry in {retry_after}s."
        try:
            cred_id = str(body.get("id", "")).strip()
            cd_bytes = _b64u_decode(str(body.get("clientDataJSON", "")))
            auth_data = _b64u_decode(str(body.get("authenticatorData", "")))
            sig_bytes = _b64u_decode(str(body.get("signature", "")))
            cd_preview = json.loads(cd_bytes.decode("utf-8"))
            ch = str(cd_preview.get("challenge", ""))
        except Exception:
            self.record_login_result(client_ip, False)
            return False, 400, "Invalid Passkey assertion payload."
        rp_id = self._consume_webauthn_challenge(ch, "login")
        if not rp_id:
            self.record_login_result(client_ip, False)
            return False, 401, "Expired or replayed Passkey challenge."
        ok_cd, _, err_cd = self._verify_client_data(cd_bytes, "webauthn.get", rp_id)
        if not ok_cd:
            self.record_login_result(client_ip, False)
            return False, 401, err_cd
        ok_ad, sign_count, err_ad = self._verify_auth_data(auth_data, rp_id)
        if not ok_ad:
            self.record_login_result(client_ip, False)
            return False, 401, err_ad

        pks = self._load_passkeys()
        pk = next((x for x in pks if x.get("id") == cred_id), None)
        if not pk:
            self.record_login_result(client_ip, False)
            return False, 401, "Unrecognized Passkey."
        prev_cnt = int(pk.get("sign_count", 0))
        if sign_count > 0 and prev_cnt > 0 and sign_count <= prev_cnt:
            self.record_login_result(client_ip, False)
            return False, 401, "Passkey replay counter check failed."

        try:
            from cryptography.hazmat.primitives import hashes
            from cryptography.hazmat.primitives.asymmetric import ec, padding as asym_padding
            from cryptography.hazmat.primitives.serialization import load_der_public_key

            pub = load_der_public_key(_b64u_decode(pk["public_key_spki_b64"]))
            signed_payload = auth_data + hashlib.sha256(cd_bytes).digest()
            alg = int(pk.get("alg", -7))
            if alg == -7:
                pub.verify(sig_bytes, signed_payload, ec.ECDSA(hashes.SHA256()))
            elif alg == -257:
                pub.verify(sig_bytes, signed_payload, asym_padding.PKCS1v15(), hashes.SHA256())
            else:
                raise ValueError("Unsupported algorithm")
        except Exception:
            self.record_login_result(client_ip, False)
            return False, 401, "Passkey cryptographic signature invalid."

        if sign_count > prev_cnt:
            pk["sign_count"] = sign_count
            self._save_passkeys(pks)
        self.record_login_result(client_ip, True)
        return True, 200, self.create_session_token()


LOGIN_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover" />
<meta name="theme-color" content="#0A0B0E" />
<meta name="apple-mobile-web-app-capable" content="yes" />
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent" />
<title>Sign in · MaghaWon</title>
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' rx='8' fill='%23111317' stroke='%23333842'/%3E%3Ctext x='16' y='22' text-anchor='middle' font-family='Inter,sans-serif' font-size='17' font-weight='700' fill='%23F4F5F7'%3EM%3C/text%3E%3C/svg%3E" />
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
      <h1 class="brand">MaghaWon</h1>
      <div class="sub">APEX-INDIA VIRTUAL TERMINAL</div>
    </div>
  </div>
  <div class="mode-pill"><span class="dot"></span>PAPER SHADOW · ZERO LIVE ORDERS</div>
  <div id="passkeyWrap" style="display:none;margin-bottom:14px;">
    <button id="faceIdBtn" type="button" onclick="doFaceIdLogin()" style="width:100%;display:flex;align-items:center;justify-content:center;gap:8px;background:#38BDF8;color:#081018;font-weight:700;">
      <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M7 3H5a2 2 0 0 0-2 2v2"/><path d="M17 3h2a2 2 0 0 1 2 2v2"/><path d="M21 17v2a2 2 0 0 1-2 2h-2"/><path d="M7 21H5a2 2 0 0 1-2-2v-2"/><path d="M9 9v1"/><path d="M15 9v1"/><path d="M12 9v3h-1"/><path d="M9.5 15a3.5 3.5 0 0 0 5 0"/></svg>
      <span>Sign in with Face ID</span>
    </button>
    <div style="display:flex;align-items:center;gap:10px;margin:14px 0 4px;color:#68707E;font-size:11px;text-transform:uppercase;letter-spacing:0.08em;">
      <span style="flex:1;height:1px;background:rgba(255,255,255,0.08);"></span>
      <span>or password</span>
      <span style="flex:1;height:1px;background:rgba(255,255,255,0.08);"></span>
    </div>
  </div>
  <form id="loginForm" method="post" action="/api/login" onsubmit="doLogin(event)">
    <label for="username">Username</label>
    <input id="username" name="username" type="text" autocomplete="username" autocapitalize="none" spellcheck="false" required />
    <label for="password">Password</label>
    <input id="password" name="password" type="password" autocomplete="current-password" required />
    <button id="submitBtn" type="submit">Sign in</button>
    <div id="err"></div>
  </form>
  <div class="hint">
    Enable 1-tap Face ID in <strong>Kite &amp; Ops</strong> after signing in, or request a single-use link via <code>/dashboard</code> on Telegram.
  </div>
</div>
<script>
const params = new URLSearchParams(window.location.search);
if (params.get('err') === 'expired') {
  document.getElementById('err').textContent = 'Magic link expired or already used. Sign in below or send /dashboard on Telegram.';
}
function b64uToBuf(s) {
  const pad = '='.repeat((4 - (s.length % 4)) % 4);
  const bin = atob((s + pad).replace(/-/g, '+').replace(/_/g, '/'));
  const u8 = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) u8[i] = bin.charCodeAt(i);
  return u8.buffer;
}
function bufToB64u(buf) {
  const u8 = new Uint8Array(buf);
  let s = '';
  for (let i = 0; i < u8.length; i++) s += String.fromCharCode(u8[i]);
  return btoa(s).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}
const bioLabel = /iPhone|iPad/i.test(navigator.userAgent)
  ? 'Sign in with Face ID'
  : (/Macintosh/i.test(navigator.userAgent) ? 'Sign in with Touch ID' : 'Sign in with Passkey');
let cachedPkOpts = null;
(async function checkPasskey() {
  if (!window.PublicKeyCredential) return;
  try {
    const r = await fetch('/api/webauthn/login/options', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}' });
    const j = await r.json();
    if (j.ok && j.has_passkeys && j.options) {
      cachedPkOpts = j.options;
      document.querySelector('#faceIdBtn span').textContent = bioLabel;
      document.getElementById('passkeyWrap').style.display = 'block';
    }
  } catch {}
})();
async function doFaceIdLogin() {
  const btn = document.getElementById('faceIdBtn');
  const lbl = btn.querySelector('span');
  const err = document.getElementById('err');
  err.textContent = '';
  btn.disabled = true;
  lbl.textContent = 'Verifying…';
  try {
    let opts = cachedPkOpts;
    if (!opts) {
      const r0 = await fetch('/api/webauthn/login/options', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}' });
      const j0 = await r0.json();
      opts = j0.options;
    }
    cachedPkOpts = null;
    if (!opts) { err.textContent = 'No Passkey registered yet.'; btn.disabled = false; lbl.textContent = bioLabel; return; }
    const cred = await navigator.credentials.get({
      publicKey: {
        challenge: b64uToBuf(opts.challenge),
        rpId: opts.rpId,
        allowCredentials: (opts.allowCredentials || []).map(c => ({ type: 'public-key', id: b64uToBuf(c.id) })),
        userVerification: 'required',
        timeout: opts.timeout || 60000
      }
    });
    const res = await fetch('/api/webauthn/login/verify', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        id: cred.id,
        clientDataJSON: bufToB64u(cred.response.clientDataJSON),
        authenticatorData: bufToB64u(cred.response.authenticatorData),
        signature: bufToB64u(cred.response.signature)
      })
    });
    const j = await res.json();
    if (res.ok && j.ok) {
      window.location.replace('/');
    } else {
      err.textContent = j.error || 'Biometric verification failed.';
      btn.disabled = false;
      lbl.textContent = bioLabel;
    }
  } catch (e) {
    if (e && e.name !== 'NotAllowedError') err.textContent = 'Verification cancelled or failed. Try again or use password.';
    btn.disabled = false;
    lbl.textContent = bioLabel;
  }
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
<meta name="theme-color" content="#090A0D" />
<meta name="apple-mobile-web-app-capable" content="yes" />
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent" />
<title>MaghaWon · APEX-INDIA VIRTUAL TERMINAL</title>
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' rx='8' fill='%23111317' stroke='%23333842'/%3E%3Ctext x='16' y='22' text-anchor='middle' font-family='Inter,sans-serif' font-size='17' font-weight='700' fill='%23F4F5F7'%3EM%3C/text%3E%3C/svg%3E" />
<link rel="preconnect" href="https://fonts.googleapis.com" />
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;600&display=swap" rel="stylesheet" />
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.3/dist/chart.umd.min.js"></script>
<style>
  :root {
    --bg: #090A0D;
    --surface: #111317;
    --surface-2: #171A20;
    --surface-3: #1F232B;
    --border: rgba(255, 255, 255, 0.075);
    --border-hi: rgba(255, 255, 255, 0.14);
    --text: #F4F5F7;
    --text-2: #A1A7B3;
    --muted: #68707E;
    --accent: #38BDF8;
    --accent-bg: rgba(56, 189, 248, 0.10);
    --green: #10B981;
    --green-bg: rgba(16, 185, 129, 0.10);
    --red: #F43F5E;
    --red-bg: rgba(244, 63, 94, 0.10);
    --amber: #F59E0B;
    --amber-bg: rgba(245, 158, 11, 0.10);
    --radius: 12px;
  }
  * { box-sizing: border-box; -webkit-tap-highlight-color: transparent; }
  html, body {
    margin: 0; background: var(--bg); color: var(--text);
    font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif;
    -webkit-font-smoothing: antialiased; text-rendering: optimizeLegibility;
  }
  body { min-height: 100vh; padding-bottom: 64px; }
  .mono { font-family: 'JetBrains Mono', ui-monospace, monospace; font-variant-numeric: tabular-nums; }
  .num { text-align: right; font-family: 'JetBrains Mono', ui-monospace, monospace; font-variant-numeric: tabular-nums; }
  .pos { color: var(--green); }
  .neg { color: var(--red); }
  .amber { color: var(--amber); }
  .sky { color: var(--accent); }
  .muted { color: var(--muted); }

  /* Skeleton Shimmer */
  .skel {
    position: relative; overflow: hidden; color: transparent !important;
    background: var(--surface-2) !important; border-radius: 6px; user-select: none;
  }
  .skel::after {
    content: ""; position: absolute; inset: 0;
    background: linear-gradient(90deg, transparent, rgba(255,255,255,0.045), transparent);
    animation: shimmer 1.4s infinite;
  }
  @keyframes shimmer { 0% { transform: translateX(-100%); } 100% { transform: translateX(100%); } }

  /* Top Utility Header */
  .topbar {
    position: sticky; top: 0; z-index: 50;
    background: rgba(9, 10, 13, 0.86); backdrop-filter: blur(16px); -webkit-backdrop-filter: blur(16px);
    border-bottom: 1px solid var(--border);
  }
  .topbar-inner {
    max-width: 1320px; margin: 0 auto; padding: 0 24px; height: 56px;
    display: flex; align-items: center; justify-content: space-between; gap: 16px;
  }
  .sync-bar { height: 2px; width: 100%; background: transparent; overflow: hidden; }
  .sync-bar.active::after {
    content: ""; display: block; height: 100%; width: 32%; background: var(--accent);
    animation: syncSlide 0.85s ease-in-out infinite;
  }
  @keyframes syncSlide { 0% { transform: translateX(-100%); } 100% { transform: translateX(400%); } }

  .brand-group { display: flex; align-items: center; gap: 10px; min-width: 0; }
  .brand-mark {
    width: 28px; height: 28px; border-radius: 7px; background: var(--surface-2);
    border: 1px solid var(--border-hi); display: flex; align-items: center; justify-content: center;
    font-weight: 700; font-size: 13px; color: var(--text); flex-shrink: 0;
  }
  .brand-stack { display: flex; flex-direction: column; min-width: 0; }
  .brand-row { display: flex; align-items: center; gap: 8px; }
  .brand-name { font-size: 14.5px; font-weight: 600; letter-spacing: -0.02em; color: var(--text); }
  .brand-sub { font-family: 'JetBrains Mono', monospace; font-size: 10px; color: var(--muted); letter-spacing: 0.02em; }

  .top-right { display: flex; align-items: center; gap: 10px; flex-shrink: 0; }

  /* Segmented Control */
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
  .seg-btn.active { background: var(--surface-3); color: var(--text); }

  .status-pill {
    display: inline-flex; align-items: center; gap: 6px; padding: 5px 10px; border-radius: 7px;
    font-family: 'JetBrains Mono', monospace; font-size: 11px; font-weight: 500; white-space: nowrap;
    border: 1px solid var(--border); background: var(--surface); color: var(--text-2); cursor: pointer;
    transition: border-color 0.15s, background 0.15s;
  }
  .status-pill:hover { border-color: var(--border-hi); background: var(--surface-2); }
  .status-pill.live { color: #34D399; border-color: rgba(16, 185, 129, 0.24); background: var(--green-bg); }
  .status-pill.warn { color: #FBBF24; border-color: rgba(245, 158, 11, 0.24); background: var(--amber-bg); }
  .dot { width: 6px; height: 6px; border-radius: 50%; background: currentColor; flex-shrink: 0; }

  .btn {
    display: inline-flex; align-items: center; justify-content: center; gap: 6px;
    padding: 7px 12px; border-radius: 8px; background: var(--surface-2); border: 1px solid var(--border);
    color: var(--text-2); font-family: 'Inter', sans-serif; font-size: 12.5px; font-weight: 500;
    cursor: pointer; transition: border-color 0.15s, color 0.15s, background 0.15s; text-decoration: none;
    white-space: nowrap;
  }
  .btn:hover { border-color: var(--border-hi); color: var(--text); background: var(--surface-3); }
  .btn.primary { background: #F4F5F7; color: #090A0D; border-color: #F4F5F7; font-weight: 600; }
  .btn.primary:hover { opacity: 0.9; background: #F4F5F7; color: #090A0D; }
  .btn-icon-only { padding: 7px; }

  /* Desktop Secondary Tab Bar */
  .nav-strip {
    background: var(--bg); border-bottom: 1px solid var(--border);
    position: sticky; top: 58px; z-index: 40;
  }
  .nav-inner {
    max-width: 1320px; margin: 0 auto; padding: 0 24px;
    display: flex; align-items: center; justify-content: space-between; gap: 16px;
  }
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
    border-radius: 999px; background: var(--surface-2); color: var(--muted);
  }
  .nav-tab.active .tab-count { background: var(--surface-3); color: var(--text-2); }
  .nav-meta {
    display: flex; align-items: center; gap: 14px; font-size: 11.5px; color: var(--muted); white-space: nowrap;
  }
  .nav-meta strong { color: var(--text-2); font-weight: 500; }

  /* Mobile Bottom Tab Bar (Thumb-Zone Native) */
  .mobile-nav {
    display: none; position: fixed; left: 0; right: 0; bottom: 0; z-index: 60;
    background: rgba(12, 14, 18, 0.94); backdrop-filter: blur(18px); -webkit-backdrop-filter: blur(18px);
    border-top: 1px solid var(--border);
    padding: 6px 4px calc(6px + env(safe-area-inset-bottom));
  }
  .mobile-nav-grid { display: grid; grid-template-columns: repeat(5, 1fr); gap: 2px; }
  .m-tab {
    display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 3px;
    padding: 5px 2px; border: none; background: transparent; color: var(--muted);
    font-family: 'Inter', sans-serif; font-size: 10.5px; font-weight: 500; cursor: pointer;
    border-radius: 8px; transition: color 0.15s;
  }
  .m-tab.active { color: var(--text); }
  .m-tab svg { width: 19px; height: 19px; }

  /* Main Canvas */
  .main { max-width: 1320px; margin: 0 auto; padding: 24px; }
  .view { display: none; animation: fadeUp 0.16s ease-out; }
  .view.active { display: block; }
  @keyframes fadeUp { from { opacity: 0; transform: translateY(4px); } to { opacity: 1; transform: translateY(0); } }

  /* Hero Section (Overview) */
  .hero-card {
    background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius);
    padding: 22px 24px; margin-bottom: 16px;
  }
  .hero-top {
    display: flex; justify-content: space-between; align-items: flex-start; gap: 20px; flex-wrap: wrap;
    padding-bottom: 18px; border-bottom: 1px solid var(--border);
  }
  .hero-kicker {
    font-size: 12px; font-weight: 500; color: var(--text-2); display: flex; align-items: center; gap: 8px;
  }
  .hero-nav-row { display: flex; align-items: baseline; gap: 12px; flex-wrap: wrap; margin-top: 6px; }
  .hero-nav {
    font-family: 'JetBrains Mono', monospace; font-variant-numeric: tabular-nums;
    font-size: 34px; font-weight: 600; letter-spacing: -0.03em; color: var(--text); line-height: 1.1;
  }
  .delta-pill {
    display: inline-flex; align-items: center; gap: 5px;
    font-family: 'JetBrains Mono', monospace; font-size: 12px; font-weight: 600;
    padding: 3px 8px; border-radius: 6px;
  }
  .delta-pos { background: var(--green-bg); color: var(--green); }
  .delta-neg { background: var(--red-bg); color: var(--red); }

  .hero-spread {
    text-align: right; display: flex; flex-direction: column; align-items: flex-end; gap: 4px;
  }
  .hero-spread-lbl { font-size: 11.5px; color: var(--muted); }
  .hero-spread-val { font-family: 'JetBrains Mono', monospace; font-size: 16px; font-weight: 600; }

  /* Quiet Secondary Metric Strip inside Hero */
  .metric-strip {
    display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 16px;
    padding-top: 16px;
  }
  .m-item { display: flex; flex-direction: column; gap: 4px; }
  .m-lbl { font-size: 11.5px; color: var(--muted); }
  .m-val { font-family: 'JetBrains Mono', monospace; font-size: 15px; font-weight: 600; color: var(--text); }
  .m-sub { font-size: 11.5px; color: var(--text-2); }

  /* Market Regime Signal Strip */
  .regime-strip {
    display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap;
    background: var(--surface); border: 1px solid var(--border); border-radius: 10px;
    padding: 11px 16px; margin-bottom: 16px; font-size: 12px;
  }
  .regime-signals { display: flex; align-items: center; gap: 18px; flex-wrap: wrap; }
  .sig-item { display: inline-flex; align-items: center; gap: 7px; color: var(--text-2); }
  .sig-badge {
    font-family: 'JetBrains Mono', monospace; font-size: 10.5px; font-weight: 600;
    padding: 2px 7px; border-radius: 5px; background: var(--surface-2); color: var(--text);
  }
  .sig-badge.on { background: var(--green-bg); color: var(--green); }
  .sig-badge.off { background: var(--amber-bg); color: var(--amber); }

  /* Cards & Grids */
  .card {
    background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius);
    padding: 18px 20px; min-width: 0;
  }
  .card-hd {
    display: flex; align-items: center; justify-content: space-between; gap: 12px;
    margin-bottom: 14px; flex-wrap: wrap;
  }
  .card-title { font-size: 13.5px; font-weight: 600; color: var(--text); letter-spacing: -0.01em; margin: 0; }
  .card-sub { font-size: 12px; color: var(--muted); margin-top: 2px; }

  .grid-main { display: grid; grid-template-columns: minmax(0, 1.75fr) minmax(0, 1fr); gap: 16px; margin-bottom: 16px; }
  .grid-2 { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; margin-bottom: 16px; }
  .grid-pods { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 14px; margin-bottom: 16px; }

  /* Holdings Attribution Bars (Overview) */
  .attr-list { display: flex; flex-direction: column; gap: 6px; }
  .attr-row {
    display: grid; grid-template-columns: 92px 1fr 72px 78px; align-items: center; gap: 10px;
    padding: 7px 8px; border-radius: 7px; cursor: pointer; transition: background 0.14s;
  }
  .attr-row:hover { background: var(--surface-2); }
  .attr-sym { font-size: 12.5px; font-weight: 600; color: var(--text); overflow: hidden; text-overflow: ellipsis; }
  .attr-bar-wrap { height: 6px; background: var(--surface-2); border-radius: 99px; overflow: hidden; }
  .attr-bar-fill { height: 100%; border-radius: 99px; transition: width 0.35s ease; }

  /* Pod Cards */
  .pod-card {
    background: var(--surface); border: 1px solid var(--border); border-radius: 10px;
    padding: 15px 16px; display: flex; flex-direction: column; gap: 7px; min-width: 0;
  }
  .pod-top { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
  .pod-name { font-size: 12.5px; font-weight: 600; color: var(--text); }
  .pod-status {
    font-family: 'JetBrains Mono', monospace; font-size: 10px; font-weight: 600;
    padding: 2px 7px; border-radius: 5px; background: var(--surface-2); color: var(--text-2);
  }
  .pod-status.on { background: var(--green-bg); color: var(--green); }
  .pod-status.hot { background: var(--accent-bg); color: var(--accent); }
  .pod-status.warn { background: var(--amber-bg); color: var(--amber); }
  .pod-metric { font-family: 'JetBrains Mono', monospace; font-size: 16px; font-weight: 600; color: var(--text); }
  .pod-desc { font-size: 12px; color: var(--muted); line-height: 1.4; }

  /* Bars & Meters */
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
  .meter-fill { height: 100%; border-radius: 999px; background: var(--accent); transition: width 0.4s ease, background 0.3s ease; }
  .meter-ticks { display: flex; justify-content: space-between; font-family: 'JetBrains Mono', monospace; font-size: 10.5px; color: var(--muted); }

  /* Filters & Search */
  .toolbar { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; margin-bottom: 14px; }
  .filter-pills { display: flex; gap: 5px; flex-wrap: wrap; }
  .pill-btn {
    padding: 5px 10px; border-radius: 6px; border: 1px solid var(--border); background: var(--surface-2);
    color: var(--text-2); font-size: 12px; font-weight: 500; cursor: pointer; transition: all 0.14s;
  }
  .pill-btn:hover { color: var(--text); border-color: var(--border-hi); }
  .pill-btn.active { background: var(--text); color: var(--bg); border-color: var(--text); font-weight: 600; }

  .search-input {
    background: var(--surface-2); border: 1px solid var(--border); color: var(--text);
    padding: 7px 11px; border-radius: 8px; font-size: 12.5px; width: 210px; font-family: 'Inter', sans-serif;
  }
  .search-input:focus { outline: none; border-color: var(--accent); }

  /* Desktop Tables */
  .table-wrap { overflow-x: auto; max-width: 100%; }
  table { width: 100%; border-collapse: collapse; font-size: 12.5px; }
  th {
    text-align: left; padding: 10px 12px; font-size: 11px; font-weight: 600; color: var(--muted);
    text-transform: uppercase; letter-spacing: 0.04em; border-bottom: 1px solid var(--border);
    white-space: nowrap; user-select: none;
  }
  th.sortable { cursor: pointer; }
  th.sortable:hover { color: var(--text); }
  th.sort-active { color: var(--text); }
  td { padding: 11px 12px; border-bottom: 1px solid var(--border); color: var(--text); white-space: nowrap; }
  tbody tr:last-child td { border-bottom: none; }
  tbody tr:hover { background: rgba(255, 255, 255, 0.024); }
  tfoot td { border-top: 1px solid var(--border-hi); border-bottom: none; font-weight: 600; padding-top: 12px; color: var(--text); }
  .flash-up { animation: flashGreen 0.7s ease; }
  .flash-dn { animation: flashRed 0.7s ease; }
  @keyframes flashGreen { 0% { background: rgba(16, 185, 129, 0.20); } 100% { background: transparent; } }
  @keyframes flashRed { 0% { background: rgba(244, 63, 94, 0.20); } 100% { background: transparent; } }

  .pod-tag {
    font-family: 'JetBrains Mono', monospace; font-size: 10px; font-weight: 600;
    padding: 2px 6px; border-radius: 5px; display: inline-block; white-space: nowrap;
  }
  .POD1 { background: rgba(56, 189, 248, 0.12); color: #38BDF8; }
  .POD2 { background: rgba(167, 139, 250, 0.12); color: #C4B5FD; }
  .POD4_GOLD { background: rgba(245, 158, 11, 0.12); color: #FBBF24; }
  .TREASURY_LIQUIDCASE { background: rgba(16, 185, 129, 0.12); color: #34D399; }

  .hash-btn {
    background: transparent; border: none; color: var(--muted); font-family: 'JetBrains Mono', monospace;
    font-size: 11.5px; cursor: pointer; padding: 2px 5px; border-radius: 4px;
  }
  .hash-btn:hover { color: var(--text); background: var(--surface-2); }

  /* Mobile Stacked Card Lists (Hidden on Desktop) */
  .mobile-cards { display: none; flex-direction: column; gap: 8px; }
  .m-card {
    background: var(--surface-2); border: 1px solid var(--border); border-radius: 10px;
    padding: 12px 14px; cursor: pointer; min-width: 0; overflow: hidden;
  }
  .m-card-row { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; min-width: 0; }
  .m-card-sub { font-size: 11.5px; color: var(--muted); margin-top: 5px; }
  .m-card-extra {
    display: none; margin-top: 10px; padding-top: 10px; border-top: 1px solid var(--border);
    grid-template-columns: repeat(3, 1fr); gap: 8px; font-size: 11.5px;
  }
  .m-card.open .m-card-extra { display: grid; }
  .ev-chips { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 7px; }
  .ev-chip {
    display: inline-flex; align-items: center; gap: 4px;
    font-family: 'JetBrains Mono', monospace; font-size: 11px; color: var(--text-2);
    background: var(--surface); border: 1px solid var(--border); border-radius: 5px;
    padding: 2px 7px; white-space: nowrap;
  }
  .ev-chip span { color: var(--muted); }

  /* Key-Value List & Timeline */
  .kv-list { display: flex; flex-direction: column; }
  .kv-row {
    display: flex; justify-content: space-between; align-items: center; gap: 12px;
    padding: 10px 0; border-bottom: 1px solid var(--border); font-size: 13px;
  }
  .kv-row:last-child { border-bottom: none; }
  .kv-k { color: var(--text-2); }
  .kv-v { font-family: 'JetBrains Mono', monospace; font-weight: 500; color: var(--text); text-align: right; }

  .timeline { display: grid; grid-template-columns: repeat(6, minmax(0, 1fr)); gap: 10px; }
  .slot { padding: 12px; border-radius: 9px; background: var(--surface-2); border: 1px solid var(--border); }
  .slot.next { border-color: var(--accent); background: rgba(56, 189, 248, 0.06); }
  .slot-time { font-family: 'JetBrains Mono', monospace; font-size: 13px; font-weight: 600; color: var(--text); }
  .slot-name { font-size: 12px; font-weight: 500; color: var(--text-2); margin-top: 4px; }
  .slot-desc { font-size: 11px; color: var(--muted); margin-top: 3px; line-height: 1.35; }

  .kite-banner {
    display: none; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap;
    background: rgba(245, 158, 11, 0.08); border: 1px solid rgba(245, 158, 11, 0.28);
    border-radius: 10px; padding: 10px 14px; margin-bottom: 14px; font-size: 12.5px; color: #FDE68A;
  }
  .kite-banner.show { display: flex; }
  .kite-banner-left { display: flex; align-items: center; gap: 8px; }

  .form-row { display: flex; gap: 10px; flex-wrap: wrap; align-items: center; margin-top: 12px; }
  .form-row input {
    flex: 1; min-width: 200px; background: var(--surface-2); border: 1px solid var(--border);
    color: var(--text); padding: 9px 12px; border-radius: 8px; font-family: 'JetBrains Mono', monospace; font-size: 12.5px;
  }
  .form-row input:focus { outline: none; border-color: var(--accent); }

  .empty-state {
    text-align: center; padding: 28px 16px; color: var(--muted); font-size: 12.5px; line-height: 1.5; white-space: normal;
  }

  /* Quiet Footer */
  .page-foot {
    max-width: 1320px; margin: 16px auto 0 auto; padding: 0 24px;
    display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap;
    font-family: 'JetBrains Mono', monospace; font-size: 11px; color: var(--muted);
  }

  /* Toast */
  .toast {
    position: fixed; bottom: 24px; right: 24px; z-index: 100;
    background: var(--surface-3); border: 1px solid var(--border-hi); color: var(--text);
    padding: 10px 14px; border-radius: 9px; font-size: 12.5px;
    box-shadow: 0 12px 32px rgba(0,0,0,0.5); opacity: 0; pointer-events: none;
    transform: translateY(8px); transition: opacity 0.2s, transform 0.2s;
  }
  .toast.show { opacity: 1; transform: translateY(0); }

  /* Responsive Breakpoints */
  @media (max-width: 1080px) {
    .grid-main, .grid-2 { grid-template-columns: minmax(0, 1fr); }
    .grid-pods { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    .metric-strip { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    .timeline { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  }
  @media (max-width: 768px) {
    body { padding-bottom: 84px; }
    .topbar-inner { padding: 0 14px; height: 52px; }
    .brand-sub, .nav-strip { display: none; }
    .mobile-nav { display: block; }
    .main { padding: 14px; }
    .hero-card { padding: 16px; }
    .hero-nav { font-size: 27px; }
    .hero-spread { align-items: flex-start; text-align: left; }
    .grid-pods, .timeline { grid-template-columns: minmax(0, 1fr); }
    .desktop-table { display: none; }
    .mobile-cards { display: flex; }
    .search-input { width: 100%; }
    .attr-row { grid-template-columns: 80px 1fr 64px; }
    .attr-pnl-rs, .h2h-delta { display: none; }
    .h2h-table th, .h2h-table td { padding: 9px 6px; font-size: 11.5px; }
    .toast { bottom: 78px; left: 14px; right: 14px; text-align: center; }
    .page-foot { padding: 0 14px; }
  }
</style>
</head>
<body>

<div class="topbar">
  <div class="topbar-inner">
    <div class="brand-group">
      <div class="brand-mark">M</div>
      <div class="brand-stack">
        <div class="brand-row">
          <span class="brand-name">MaghaWon</span>
        </div>
        <span class="brand-sub">APEX-INDIA VIRTUAL TERMINAL · PAPER SHADOW</span>
      </div>
    </div>

    <div class="top-right">
      <div class="seg-ctrl" role="tablist" aria-label="Portfolio Track">
        <button id="btnTrackV4" class="seg-btn active" onclick="selectTrack('V4_4POD')">V4</button>
        <button id="btnTrackV3" class="seg-btn" onclick="selectTrack('V3_FROZEN')">V3</button>
      </div>
      <button id="kiteBadge" class="status-pill warn" onclick="switchTab('ops')" title="Open Kite Connect settings">
        <span class="dot"></span><span id="kiteBadgeTxt">Kite</span>
      </button>
      <button id="btnLogout" class="btn btn-icon-only" style="display:none;" onclick="doLogout()" title="Sign out" aria-label="Sign out">
        <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><polyline points="16 17 21 12 16 7"/><line x1="21" y1="12" x2="9" y2="12"/></svg>
      </button>
    </div>
  </div>
  <div id="syncBar" class="sync-bar"></div>
</div>

<!-- Desktop Navigation Strip -->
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
      <span id="istClock">--:--:-- IST</span>
      <span>Next <strong id="nextEvent">--</strong></span>
      <span id="syncAge">Syncing...</span>
    </div>
  </div>
</nav>

<main class="main">
  <!-- TAB 1: OVERVIEW -->
  <section id="view-overview" class="view active">
    <div id="kiteBanner" class="kite-banner" role="alert">
      <div class="kite-banner-left">
        <span class="dot" style="color:var(--amber);"></span>
        <span>Kite session is disconnected for today's market session. Live quotes &amp; Pod 3 MTF require daily auth.</span>
      </div>
      <div style="display:flex;align-items:center;gap:8px;">
        <button class="btn primary" style="padding:5px 11px;font-size:12px;" onclick="reconnectKite()">Reconnect Kite</button>
        <button class="btn" style="padding:5px 8px;font-size:11.5px;" onclick="dismissKiteBanner()" aria-label="Dismiss">Dismiss</button>
      </div>
    </div>
    <div class="hero-card">
      <div class="hero-top">
        <div>
          <div class="hero-kicker">
            <span id="heroTrackName">V4 Challenger · 4-Pod Portfolio</span>
            <span class="mono muted" style="font-size:11px;">Start ₹3,00,000</span>
          </div>
          <div class="hero-nav-row">
            <div id="kpiNav" class="hero-nav skel">₹3,00,000.00</div>
            <span id="kpiRetBadge" class="delta-pill delta-pos skel">+0.00%</span>
            <span id="kpiPnlInline" class="mono muted" style="font-size:13px;">—</span>
          </div>
        </div>
        <div class="hero-spread">
          <span class="hero-spread-lbl">V4 Challenger vs. V3 Control Spread</span>
          <span id="h2hSpreadHero" class="hero-spread-val skel">+₹0.00 (0.00%)</span>
          <span id="heroBhavSub" class="mono muted" style="font-size:11px;">Bhavcopy —</span>
        </div>
      </div>

      <div class="metric-strip">
        <div class="m-item">
          <span class="m-lbl">Settled Free Cash</span>
          <span id="kpiCash" class="m-val skel">₹0.00</span>
          <span id="kpiUnsettled" class="m-sub">T+1 Unsettled ₹0.00</span>
        </div>
        <div class="m-item">
          <span class="m-lbl">Invested Market Value</span>
          <span id="kpiInv" class="m-val skel">₹0.00</span>
          <span id="kpiPosCntSub" class="m-sub">0 active positions</span>
        </div>
        <div class="m-item">
          <span class="m-lbl">Combined Leverage</span>
          <span id="kpiLev" class="m-val skel">0.00×</span>
          <span id="kpiLevSub" class="m-sub">Cap 2.50× · Blocked MTF ₹0</span>
        </div>
        <div class="m-item">
          <span class="m-lbl">Accrued Tax &amp; Costs</span>
          <span id="kpiTax" class="m-val skel">₹0.00</span>
          <span id="kpiCosts" class="m-sub">Charges+DP ₹0 · MTF Int ₹0</span>
        </div>
      </div>
    </div>

    <!-- Market Regime & Quantitative Signal Transparency Strip -->
    <div class="regime-strip">
      <div class="regime-signals">
        <span class="sig-item">Regime <span id="sigRegime" class="sig-badge on">—</span></span>
        <span class="sig-item">Nifty &gt; 200 DMA <span id="sigNifty" class="sig-badge">—</span></span>
        <span class="sig-item">Ex-Top30 Breadth <span id="sigBreadth" class="sig-badge">—</span></span>
        <span class="sig-item">Gold &gt; SMA126 <span id="sigGold" class="sig-badge">—</span></span>
      </div>
      <button class="btn" style="padding:4px 10px;font-size:11.5px;" onclick="fetchState(true)" title="Refresh live data (R)">
        <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="23 4 23 10 17 10"/><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/></svg>
        <span>Refresh</span>
      </button>
    </div>

    <!-- Equity Curve + Stock Attribution -->
    <div class="grid-main">
      <div class="card">
        <div class="card-hd">
          <div>
            <h2 class="card-title">Equity Curve vs. Nifty 50</h2>
            <div class="card-sub" id="chartSub">Cumulative % return since inception</div>
          </div>
          <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
            <div class="seg-ctrl" aria-label="Chart Mode">
              <button id="btnModePct" class="seg-btn active" onclick="setChartMode('pct')">%</button>
              <button id="btnModeInr" class="seg-btn" onclick="setChartMode('inr')">₹ NAV</button>
              <button id="btnModeDd" class="seg-btn" onclick="setChartMode('dd')">Drawdown</button>
            </div>
            <div class="seg-ctrl" aria-label="Timeframe">
              <button class="seg-btn" data-tf="5" onclick="setTimeframe(5, this)">1W</button>
              <button class="seg-btn" data-tf="22" onclick="setTimeframe(22, this)">1M</button>
              <button class="seg-btn" data-tf="66" onclick="setTimeframe(66, this)">3M</button>
              <button class="seg-btn active" data-tf="0" onclick="setTimeframe(0, this)">ALL</button>
            </div>
          </div>
        </div>
        <div style="position:relative;height:290px;width:100%;">
          <canvas id="navChart"></canvas>
        </div>
      </div>

      <div class="card">
        <div class="card-hd">
          <div>
            <h2 class="card-title">Holdings Attribution</h2>
            <div class="card-sub">Tap any holding to inspect in Positions</div>
          </div>
          <span id="attrTrackPill" class="sig-badge">V4</span>
        </div>
        <div id="attrList" class="attr-list"></div>
      </div>
    </div>

    <!-- 4-Pod Summary + Compact Head-to-Head -->
    <div class="grid-pods">
      <div class="pod-card">
        <div class="pod-top"><span class="pod-name">Pod 1 · Core Equity</span><span id="pod1Status" class="pod-status">—</span></div>
        <div id="pod1Val" class="pod-metric">—</div>
        <div id="pod1Desc" class="pod-desc">Ex-Top30 monthly Top-8 momentum with weekly crash shield.</div>
      </div>
      <div class="pod-card">
        <div class="pod-top"><span class="pod-name">Pod 2 · SIP / MTF Cash</span><span id="pod2Status" class="pod-status">—</span></div>
        <div id="pod2Val" class="pod-metric">—</div>
        <div id="pod2Desc" class="pod-desc">JUNIORBEES T-2 to T+5 window; settled free cash for MTF when flat.</div>
      </div>
      <div class="pod-card">
        <div class="pod-top"><span class="pod-name">Pod 3 · Conditional MTF</span><span id="pod3Status" class="pod-status">—</span></div>
        <div id="pod3Val" class="pod-metric">—</div>
        <div id="pod3Desc" class="pod-desc">1.5× overnight NIFTYBEES / BANKBEES overlay (15:20 to 09:20 IST).</div>
      </div>
      <div class="pod-card">
        <div class="pod-top"><span class="pod-name">Pod 4 · Gold &amp; Treasury</span><span id="pod4Status" class="pod-status">—</span></div>
        <div id="pod4Val" class="pod-metric">—</div>
        <div id="pod4Desc" class="pod-desc">GOLDBEES above SMA126; idle cash preserved as 0% settled MTF free cash.</div>
      </div>
    </div>

    <div class="card">
      <div class="card-hd">
        <div>
          <h2 class="card-title">V4 Challenger vs. V3 Control</h2>
          <div class="card-sub">Direct prospective track comparison</div>
        </div>
      </div>
      <div class="table-wrap">
        <table class="h2h-table">
          <thead>
            <tr><th>Metric</th><th class="num">V4 (4-Pod)</th><th class="num">V3 (Frozen)</th><th class="num h2h-delta">Delta (V4 − V3)</th></tr>
          </thead>
          <tbody id="h2hBody"></tbody>
        </table>
      </div>
    </div>
  </section>

  <!-- TAB 2: POSITIONS -->
  <section id="view-positions" class="view">
    <div class="card" style="margin-bottom:16px;">
      <div class="card-hd" style="margin-bottom:6px;">
        <div>
          <h2 class="card-title">Capital Deployment</h2>
          <div class="card-sub">Percentage of total virtual NAV across sleeves and cash</div>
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

      <!-- Desktop Sortable Table -->
      <div class="table-wrap desktop-table">
        <table>
          <thead>
            <tr>
              <th class="sortable" data-col="symbol" onclick="sortPositions('symbol')">Symbol</th>
              <th class="sortable" data-col="pod" onclick="sortPositions('pod')">Pod</th>
              <th class="num sortable" data-col="qty" onclick="sortPositions('qty')">Qty</th>
              <th class="num sortable" data-col="avg_price" onclick="sortPositions('avg_price')">Avg ₹</th>
              <th class="num sortable" data-col="ltp" onclick="sortPositions('ltp')">LTP ₹</th>
              <th class="num sortable sort-active" data-col="value_inr" onclick="sortPositions('value_inr')">Value ₹</th>
              <th class="num sortable" data-col="weight" onclick="sortPositions('weight')">Weight</th>
              <th class="num sortable" data-col="pnl_inr" onclick="sortPositions('pnl_inr')">P&amp;L ₹</th>
              <th class="num sortable" data-col="pnl_pct" onclick="sortPositions('pnl_pct')">P&amp;L %</th>
              <th class="num sortable" data-col="holding_days" onclick="sortPositions('holding_days')">Days</th>
            </tr>
          </thead>
          <tbody id="holdingsBody"></tbody>
          <tfoot id="holdingsFoot"></tfoot>
        </table>
      </div>

      <!-- Mobile Stacked Position Cards -->
      <div id="holdingsMobile" class="mobile-cards"></div>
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
      <div class="meter-ticks"><span>0.00×</span><span>0.50×</span><span>1.00×</span><span>1.50×</span><span>2.00×</span><span>2.50× Cap</span></div>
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
          <div class="card-sub">Append-only hash-chained virtual fills (tap hash to copy)</div>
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
      <div class="table-wrap desktop-table">
        <table>
          <thead>
            <tr><th>Date</th><th>Track</th><th>Side</th><th>Symbol</th><th class="num">Qty</th><th class="num">Fill ₹</th><th class="num">Cost+DP</th><th>SHA-256</th></tr>
          </thead>
          <tbody id="blotterBody"></tbody>
        </table>
      </div>
      <div id="blotterMobile" class="mobile-cards"></div>
    </div>

    <div class="card">
      <div class="card-hd">
        <div>
          <h2 class="card-title">Indian FIFO Tax Ledger (<span id="taxTrackLabel">V4 Challenger</span>)</h2>
          <div class="card-sub">Sec 111A STCG · Sec 112A LTCG (pre/post Jul 23, 2024) · Sec 50AA LIQUIDCASE at slab</div>
        </div>
      </div>
      <div class="table-wrap desktop-table">
        <table>
          <thead>
            <tr><th>Financial Year</th><th class="num">STCG (111A)</th><th class="num">LTCG (112A)</th><th class="num">Slab / 50AA</th><th class="num">Tax Due</th></tr>
          </thead>
          <tbody id="taxBody"></tbody>
        </table>
      </div>
      <div id="taxMobile" class="mobile-cards"></div>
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
        <a id="kiteLoginLink" href="#" target="_blank" rel="noopener" class="btn primary">
          <span>1. Open Kite Login</span>
          <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/><polyline points="15 3 21 3 21 9"/><line x1="10" y1="14" x2="21" y2="3"/></svg>
        </a>
      </div>
      <div class="form-row">
        <input id="reqTokenInput" type="text" placeholder="Paste Zerodha redirect URL (or 32-char request_token)..." />
        <button class="btn primary" onclick="submitToken()">2. Connect Kite</button>
      </div>
    </div>

    <div class="card" style="margin-bottom:16px;">
      <div class="card-hd">
        <div>
          <h2 class="card-title">Daily Automated Daemon Schedule (IST)</h2>
          <div class="card-sub">Manual controls run read-only mark-to-market only — zero trades</div>
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <button class="btn" onclick="runEodSync(false)">Run EOD Mark</button>
          <button class="btn" onclick="runEodSync(true)">Send Telegram Summary</button>
        </div>
      </div>
      <div class="timeline" id="scheduleTimeline">
        <div class="slot" data-min="365"><div class="slot-time">06:05</div><div class="slot-name">API Reset</div><div class="slot-desc">Telegram Kite login link on reset</div></div>
        <div class="slot" data-min="525"><div class="slot-time">08:45</div><div class="slot-name">Auth Backup</div><div class="slot-desc">Reminder only if still disconnected</div></div>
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
      <div class="table-wrap desktop-table">
        <table>
          <thead>
            <tr><th>Time (IST)</th><th>Severity</th><th>Event</th><th>Details</th></tr>
          </thead>
          <tbody id="eventsBody"></tbody>
        </table>
      </div>
      <div id="eventsMobile" class="mobile-cards"></div>
    </div>
  </section>
</main>

<footer class="page-foot">
  <span>Paper Shadow Mode · Zero Live Orders · Research Frozen</span>
  <span id="footPoll">Poll: 30s · Shortcuts: 1-5 tabs, V track, R refresh</span>
</footer>

<!-- Mobile Native Bottom Navigation -->
<nav class="mobile-nav" aria-label="Mobile navigation">
  <div class="mobile-nav-grid">
    <button class="m-tab active" data-tab="overview" onclick="switchTab('overview')">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/></svg>
      <span>Overview</span>
    </button>
    <button class="m-tab" data-tab="positions" onclick="switchTab('positions')">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/></svg>
      <span>Positions</span>
    </button>
    <button class="m-tab" data-tab="mtf" onclick="switchTab('mtf')">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 2v20M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6"/></svg>
      <span>MTF</span>
    </button>
    <button class="m-tab" data-tab="blotter" onclick="switchTab('blotter')">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="16" y1="13" x2="8" y2="13"/><line x1="16" y1="17" x2="8" y2="17"/></svg>
      <span>Blotter</span>
    </button>
    <button class="m-tab" data-tab="ops" onclick="switchTab('ops')">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg>
      <span>Ops</span>
    </button>
  </div>
</nav>

<div id="toast" class="toast" role="status" aria-live="polite"></div>

<script>
const VALID_TABS = ['overview', 'positions', 'mtf', 'blotter', 'ops'];
let currentTab = 'overview';
let currentTrack = 'V4_4POD';
let latestData = null;
let chart = null;
let chartMode = 'pct';
let chartDays = 0;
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
  toastTimer = setTimeout(() => el.classList.remove('show'), 3000);
}

function fmtINR(x) {
  return '₹' + Number(x || 0).toLocaleString('en-IN', {minimumFractionDigits: 2, maximumFractionDigits: 2});
}

function fmtSignedINR(x) {
  const n = Number(x || 0);
  return (n >= 0 ? '+' : '-') + fmtINR(Math.abs(n));
}

function fmtPct(x) {
  const n = Number(x || 0);
  return (n >= 0 ? '+' : '') + n.toFixed(2) + '%';
}

function clearSkeletons() {
  document.querySelectorAll('.skel').forEach(el => el.classList.remove('skel'));
}

function switchTab(tab, pushHash = true) {
  if (!VALID_TABS.includes(tab)) tab = 'overview';
  currentTab = tab;
  document.querySelectorAll('.nav-tab, .m-tab').forEach(b => b.classList.toggle('active', b.dataset.tab === tab));
  document.querySelectorAll('.view').forEach(v => v.classList.toggle('active', v.id === 'view-' + tab));
  if (pushHash && window.location.hash !== '#' + tab) {
    history.replaceState(null, '', '#' + tab);
  }
  window.scrollTo({ top: 0, behavior: 'instant' });
  if (tab === 'overview' && chart) setTimeout(() => chart.resize(), 30);
}

function jumpToSymbol(sym) {
  podFilter = 'ALL';
  document.querySelectorAll('#podFilterPills .pill-btn').forEach((b, i) => b.classList.toggle('active', i === 0));
  const inp = document.getElementById('posSearch');
  if (inp) inp.value = sym;
  switchTab('positions');
  renderPositions();
}

function selectTrack(t) {
  currentTrack = t;
  document.getElementById('btnTrackV4').classList.toggle('active', t === 'V4_4POD');
  document.getElementById('btnTrackV3').classList.toggle('active', t === 'V3_FROZEN');
  if (latestData) render(latestData);
}

function setChartMode(mode) {
  chartMode = mode;
  document.getElementById('btnModePct').classList.toggle('active', mode === 'pct');
  document.getElementById('btnModeInr').classList.toggle('active', mode === 'inr');
  document.getElementById('btnModeDd').classList.toggle('active', mode === 'dd');
  document.getElementById('chartSub').textContent = mode === 'pct'
    ? 'Cumulative % return since inception'
    : (mode === 'dd' ? 'Underwater curve: % below running NAV peak (closer to 0 is better)'
    : 'Virtual portfolio NAV (₹) vs. ₹3,00,000 start');
  if (latestData) renderChart(latestData.nav_history || []);
}

function setTimeframe(days, btn) {
  chartDays = days;
  btn.parentElement.querySelectorAll('.seg-btn').forEach(b => b.classList.remove('active'));
  btn.classList.add('active');
  if (latestData) renderChart(latestData.nav_history || []);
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
    { m: 365, label: '06:05 Reset' },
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
    nxt = { diff: (daysAhead * 86400) - curSec + (365 * 60), label: '06:05 Reset', m: 365 };
  }
  const dh = String(Math.floor(nxt.diff / 3600)).padStart(2, '0');
  const dm = String(Math.floor((nxt.diff % 3600) / 60)).padStart(2, '0');
  const ds = String(nxt.diff % 60).padStart(2, '0');
  document.getElementById('nextEvent').textContent = `${nxt.label} (${dh}:${dm}:${ds})`;

  document.querySelectorAll('#scheduleTimeline .slot').forEach(el => {
    el.classList.toggle('next', Number(el.dataset.min) === nxt.m);
  });

  if (lastSyncTs) {
    const age = Math.max(0, Math.floor((Date.now() - lastSyncTs) / 1000));
    document.getElementById('syncAge').textContent = `Updated ${age}s ago`;
  }
  updateKiteBanner(!isWknd && mins >= 360 && mins <= 935);
  return (!isWknd && mins >= 550 && mins <= 935);
}

let kiteBannerDismissed = false;
function updateKiteBanner(inAuthWindow) {
  const el = document.getElementById('kiteBanner');
  if (!el || !latestData) return;
  const connected = Boolean(latestData?.kite?.connected);
  el.classList.toggle('show', !connected && inAuthWindow && !kiteBannerDismissed);
}
function dismissKiteBanner() {
  kiteBannerDismissed = true;
  document.getElementById('kiteBanner')?.classList.remove('show');
}
function reconnectKite() {
  switchTab('ops');
  setTimeout(() => document.getElementById('reqTokenInput')?.focus(), 80);
}

async function fetchState(manual = false) {
  const bar = document.getElementById('syncBar');
  bar.classList.add('active');
  try {
    const res = await fetch('/api/state');
    if (res.status === 401) { window.location.replace('/login'); return; }
    latestData = await res.json();
    lastSyncTs = Date.now();
    clearSkeletons();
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
  document.getElementById('footPoll').textContent = `Poll: ${ms / 1000}s · Shortcuts: 1-5 tabs, V track, R refresh`;
  pollTimer = setTimeout(() => fetchState(false), ms);
}

function render(data) {
  const lb = document.getElementById('btnLogout');
  if (lb) lb.style.display = data.auth_enabled ? 'inline-flex' : 'none';

  const k = data.kite || {};
  const kb = document.getElementById('kiteBadge');
  const kbt = document.getElementById('kiteBadgeTxt');
  if (k.connected) {
    kb.className = 'status-pill live';
    kbt.textContent = k.nifty50_ltp ? `Kite ${k.nifty50_ltp}` : 'Kite Live';
    document.getElementById('kiteDetailSub').textContent = `Connected (read-only) · Nifty 50 LTP: ${k.nifty50_ltp || '—'}`;
  } else {
    kb.className = 'status-pill warn';
    kbt.textContent = 'Kite Off';
    document.getElementById('kiteDetailSub').textContent = 'Session expired or not authenticated today. Using latest NSE Bhavcopy prices.';
  }
  if (data.login_url) document.getElementById('kiteLoginLink').href = data.login_url;
  document.getElementById('heroBhavSub').textContent = `Bhavcopy ${data.last_bhavcopy_date || '—'}`;

  const tr = data.tracks?.[currentTrack];
  const v4 = data.tracks?.V4_4POD;
  const v3 = data.tracks?.V3_FROZEN;
  if (!tr) return;

  // Badges
  document.getElementById('tabPosCount').textContent = tr.holdings.length;
  document.getElementById('tabLevCount').textContent = Number(tr.combined_leverage || 0).toFixed(2) + '×';
  document.getElementById('tabOpsCount').textContent = (data.events || []).length;

  // Hero Block
  document.getElementById('heroTrackName').textContent = currentTrack === 'V4_4POD'
    ? 'V4 Challenger · 4-Pod Portfolio'
    : 'V3 Control · Frozen Portfolio';
  document.getElementById('kpiNav').textContent = fmtINR(tr.nav_inr);
  const pnlPos = tr.total_pnl_inr >= 0;
  const rb = document.getElementById('kpiRetBadge');
  rb.textContent = fmtPct(tr.total_return_pct);
  rb.className = 'delta-pill ' + (pnlPos ? 'delta-pos' : 'delta-neg');
  const pi = document.getElementById('kpiPnlInline');
  pi.textContent = fmtSignedINR(tr.total_pnl_inr) + ' net';
  pi.className = 'mono ' + (pnlPos ? 'pos' : 'neg');

  document.getElementById('kpiCash').textContent = fmtINR(tr.free_cash_inr);
  document.getElementById('kpiUnsettled').textContent = `T+1 Unsettled ${fmtINR(tr.unsettled_cash_inr || 0)}`;
  document.getElementById('kpiInv').textContent = fmtINR(tr.core_invested_inr);
  document.getElementById('kpiPosCntSub').textContent = `${tr.holdings.length} active positions`;
  document.getElementById('kpiLev').textContent = Number(tr.combined_leverage || 0).toFixed(2) + '×';
  document.getElementById('kpiLevSub').textContent = `Cap 2.50× · Blocked MTF ${fmtINR(tr.blocked_mtf_margin_inr)}`;
  document.getElementById('kpiTax').textContent = fmtINR(tr.total_tax_accrued_inr);
  document.getElementById('kpiCosts').textContent = `Charges ${fmtINR(tr.total_charges_inr + tr.total_dp_inr)} · MTF Int ${fmtINR(tr.total_mtf_interest_inr)}`;

  // Regime Signal Strip
  const reg = tr.regime || {};
  const regimeMap = {
    RISK_ON_FULL: 'Risk On · Full',
    RISK_ON_PARTIAL: 'Risk On · Partial',
    BEAR_SHIELD: 'Bear Shield',
    RISK_OFF_BEAR: 'Bear Shield',
    INITIALIZING: 'Initializing'
  };
  const sr = document.getElementById('sigRegime');
  sr.textContent = regimeMap[reg.label] || (reg.label || 'Initializing').replace(/_/g, ' ');
  sr.className = 'sig-badge ' + ((reg.label || '').includes('RISK_ON') ? 'on' : 'off');

  const sn = document.getElementById('sigNifty');
  sn.textContent = reg.nifty_above_200dma === undefined ? '—' : (reg.nifty_above_200dma ? 'PASS' : 'BELOW');
  sn.className = 'sig-badge ' + (reg.nifty_above_200dma ? 'on' : 'off');

  const sb = document.getElementById('sigBreadth');
  sb.textContent = reg.ex_top30_breadth_pct !== undefined ? `${Number(reg.ex_top30_breadth_pct).toFixed(1)}%` : '—';
  sb.className = 'sig-badge ' + (Number(reg.ex_top30_breadth_pct || 0) >= 40 ? 'on' : 'off');

  const sg = document.getElementById('sigGold');
  sg.textContent = tr.pod4_gold_active ? 'ON · GOLDBEES' : 'OFF · FREE CASH';
  sg.className = 'sig-badge ' + (tr.pod4_gold_active ? 'on' : 'off');

  // Head-to-Head Spread & Table
  if (v4 && v3) {
    const sp = v4.nav_inr - v3.nav_inr;
    const spPct = v4.total_return_pct - v3.total_return_pct;
    const sh = document.getElementById('h2hSpreadHero');
    sh.textContent = `${fmtSignedINR(sp)} (${fmtPct(spPct)})`;
    sh.className = 'hero-spread-val ' + (sp >= 0 ? 'pos' : 'neg');

    const row = (lbl, a, b, da, clsA='', clsB='', clsD='') =>
      `<tr><td class="muted">${lbl}</td><td class="num ${clsA}">${a}</td><td class="num ${clsB}">${b}</td><td class="num h2h-delta ${clsD}">${da}</td></tr>`;
    document.getElementById('h2hBody').innerHTML = [
      row('Account NAV', fmtINR(v4.nav_inr), fmtINR(v3.nav_inr), fmtSignedINR(sp), '', '', sp>=0?'pos':'neg'),
      row('Net Return', fmtPct(v4.total_return_pct), fmtPct(v3.total_return_pct), fmtPct(spPct), v4.total_return_pct>=0?'pos':'neg', v3.total_return_pct>=0?'pos':'neg', spPct>=0?'pos':'neg'),
      row('Invested Value', fmtINR(v4.core_invested_inr), fmtINR(v3.core_invested_inr), fmtSignedINR(v4.core_invested_inr - v3.core_invested_inr)),
      row('Settled Free Cash', fmtINR(v4.free_cash_inr), fmtINR(v3.free_cash_inr), fmtSignedINR(v4.free_cash_inr - v3.free_cash_inr)),
      row('Combined Leverage', Number(v4.combined_leverage||0).toFixed(2)+'×', Number(v3.combined_leverage||0).toFixed(2)+'×', (Number(v4.combined_leverage||0)-Number(v3.combined_leverage||0)).toFixed(2)+'×'),
      row('Charges Paid', fmtINR(v4.total_charges_inr + v4.total_dp_inr), fmtINR(v3.total_charges_inr + v3.total_dp_inr), fmtSignedINR((v4.total_charges_inr+v4.total_dp_inr)-(v3.total_charges_inr+v3.total_dp_inr)))
    ].join('');
  }

  // Holdings Attribution (Overview)
  document.getElementById('attrTrackPill').textContent = currentTrack === 'V4_4POD' ? 'V4' : 'V3';
  const sortedAttr = tr.holdings.slice().sort((a, b) => Number(b.pnl_pct || 0) - Number(a.pnl_pct || 0));
  const maxAbs = Math.max(0.5, ...sortedAttr.map(h => Math.abs(Number(h.pnl_pct || 0))));
  document.getElementById('attrList').innerHTML = sortedAttr.map(h => {
    const pct = Number(h.pnl_pct || 0);
    const w = Math.max(4, Math.min(100, (Math.abs(pct) / maxAbs) * 100));
    const col = pct >= 0 ? 'var(--green)' : 'var(--red)';
    const cls = pct >= 0 ? 'pos' : 'neg';
    return `<div class="attr-row" onclick="jumpToSymbol('${h.symbol}')">
      <span class="attr-sym">${h.symbol}</span>
      <div class="attr-bar-wrap"><div class="attr-bar-fill" style="width:${w.toFixed(1)}%;background:${col};"></div></div>
      <span class="num ${cls}" style="font-size:12px;">${fmtPct(pct)}</span>
      <span class="num attr-pnl-rs ${cls}" style="font-size:11.5px;">${fmtSignedINR(h.pnl_inr)}</span>
    </div>`;
  }).join('') || '<div class="empty-state">No active holdings to attribute yet.</div>';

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
    p3Val > 0 ? `Blocked margin ${fmtINR(tr.blocked_mtf_margin_inr)} · P&L ${fmtSignedINR(tr.pod3_unrealised_pnl_inr)}` : 'Standby until 15:20 IST intraday trigger check.');
  if (currentTrack === 'V4_4POD') {
    setPod('pod4', tr.pod4_gold_active ? 'GOLD ON' : (p4LcVal > 0 ? 'LIQUIDCASE' : 'CASH'),
      (tr.pod4_gold_active || p4LcVal > 0) ? 'on' : '', fmtINR(p4GoldVal + p4LcVal),
      tr.pod4_gold_active ? 'GOLDBEES above SMA126 (20% diversifier active).' : (p4LcVal > 0 ? 'Structural idle cash earning yield in LIQUIDCASE.' : 'Gold inactive; structural cash uninvested.'));
  } else {
    setPod('pod4', 'DISABLED', '', '—', 'Not part of Frozen V3 Control (70/30 + Pod 3 only).');
  }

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
  document.querySelectorAll('th.sortable').forEach(th => th.classList.toggle('sort-active', th.dataset.col === col));
  renderPositions();
}

function renderPositions() {
  const tr = latestData?.tracks?.[currentTrack];
  if (!tr) return;
  const nav = Math.max(1, Number(tr.nav_inr || 1));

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

  const totVal = rows.reduce((a, h) => a + Number(h.value_inr || 0), 0);
  const totPnl = rows.reduce((a, h) => a + Number(h.pnl_inr || 0), 0);
  const totCost = totVal - totPnl;
  const totPct = totCost > 0 ? (totPnl / totCost) * 100 : 0;

  const podLabel = p => ({ POD1: 'Pod 1', POD2: 'Pod 2', POD4_GOLD: 'Pod 4', TREASURY_LIQUIDCASE: 'Treasury' }[p] || p);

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
      <td><span class="pod-tag ${h.pod}">${podLabel(h.pod)}</span></td>
      <td class="num">${h.qty}</td>
      <td class="num">${fmtINR(h.avg_price)}</td>
      <td class="num">${fmtINR(h.ltp)}</td>
      <td class="num">${fmtINR(h.value_inr)}</td>
      <td class="num muted">${h.weight.toFixed(1)}%</td>
      <td class="num ${c}">${fmtSignedINR(h.pnl_inr)}</td>
      <td class="num ${c}">${fmtPct(h.pnl_pct)}</td>
      <td class="num muted">${h.holding_days}d</td>
    </tr>`;
  }).join('') || '<tr><td colspan="10" class="empty-state">No positions match the current filter.</td></tr>';

  document.getElementById('holdingsFoot').innerHTML = rows.length ? `<tr>
    <td colspan="5">Total (${rows.length} shown)</td>
    <td class="num">${fmtINR(totVal)}</td>
    <td class="num muted">${(totVal / nav * 100).toFixed(1)}%</td>
    <td class="num ${totPnl >= 0 ? 'pos' : 'neg'}">${fmtSignedINR(totPnl)}</td>
    <td class="num ${totPnl >= 0 ? 'pos' : 'neg'}">${fmtPct(totPct)}</td>
    <td></td>
  </tr>` : '';

  // Mobile Stacked Position Cards
  document.getElementById('holdingsMobile').innerHTML = rows.map(h => {
    const c = h.pnl_inr >= 0 ? 'pos' : 'neg';
    return `<div class="m-card" onclick="this.classList.toggle('open')">
      <div class="m-card-row">
        <div style="display:flex;align-items:center;gap:7px;min-width:0;">
          <strong style="font-size:14px;">${h.symbol}</strong>
          <span class="pod-tag ${h.pod}">${podLabel(h.pod)}</span>
        </div>
        <span class="mono" style="font-size:13.5px;font-weight:600;">${fmtINR(h.value_inr)}</span>
      </div>
      <div class="m-card-row m-card-sub">
        <span class="mono">${h.qty} qty · LTP ${fmtINR(h.ltp)}</span>
        <span class="mono ${c}" style="font-weight:600;">${fmtSignedINR(h.pnl_inr)} (${fmtPct(h.pnl_pct)})</span>
      </div>
      <div class="m-card-extra mono">
        <div><span class="muted">Avg</span><br/>${fmtINR(h.avg_price)}</div>
        <div><span class="muted">Weight</span><br/>${h.weight.toFixed(1)}%</div>
        <div><span class="muted">Held</span><br/>${h.holding_days} days</div>
      </div>
    </div>`;
  }).join('') || '<div class="empty-state">No positions match the current filter.</div>';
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
    <div class="kv-row"><span class="kv-k">Unrealised Pod 3 P&amp;L</span><span class="kv-v ${p3c}">${fmtSignedINR(tr.pod3_unrealised_pnl_inr)}</span></div>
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

function fmtIstShort(isoUtc) {
  if (!isoUtc) return '—';
  const d = new Date(isoUtc);
  if (isNaN(d.getTime())) return String(isoUtc).replace('T', ' ').replace('Z', '');
  const ist = new Date(d.getTime() + (d.getTimezoneOffset() * 60000) + (5.5 * 3600000));
  const mon = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'][ist.getMonth()];
  const dd = String(ist.getDate()).padStart(2, '0');
  const hh = String(ist.getHours()).padStart(2, '0');
  const mm = String(ist.getMinutes()).padStart(2, '0');
  return `${dd} ${mon} · ${hh}:${mm} IST`;
}

function fmtEventTitle(raw) {
  const map = {
    SHADOW_CYCLE_COMPLETED: 'Shadow Cycle Completed',
    KITE_TOKEN_EXCHANGED: 'Kite Session Connected',
    KITE_AUTH_REMINDER: 'Kite Auth Reminder',
    DAEMON_STARTED: 'Daemon Started',
    DAEMON_ERROR: 'Daemon Error',
    BHAVCOPY_REFRESHED: 'NSE Bhavcopy Refreshed'
  };
  if (map[raw]) return map[raw];
  return String(raw || 'System Event').toLowerCase().replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase());
}

function fmtDetailChips(details) {
  const obj = details && typeof details === 'object' ? details : {};
  const keyMap = {
    cycle_mode: 'Mode',
    fills_count: 'Fills',
    trade_date: 'Date',
    error: 'Error',
    reason: 'Reason',
    track: 'Track'
  };
  const valMap = {
    eod_sync: 'EOD Sync',
    morning_open: 'Morning Open',
    intraday_close: 'Intraday Close',
    V4_4POD: 'V4',
    V3_FROZEN: 'V3'
  };
  const entries = Object.entries(obj).filter(([, v]) => v !== null && v !== undefined && v !== '');
  if (!entries.length) return '<span class="muted">No additional metadata</span>';
  return entries.map(([k, v]) => {
    const lbl = keyMap[k] || k.replace(/_/g, ' ');
    const txt = valMap[String(v)] || (typeof v === 'object' ? JSON.stringify(v) : String(v)).slice(0, 80);
    return `<span class="ev-chip"><span>${lbl}:</span> ${txt}</span>`;
  }).join('');
}

function renderBlotter() {
  const q = (document.getElementById('blotterSearch')?.value || '').trim().toLowerCase();
  let rows = (latestData?.blotter || []).slice();
  if (blotterFilter !== 'ALL') rows = rows.filter(b => b.track === blotterFilter);
  if (q) rows = rows.filter(b => (b.symbol || '').toLowerCase().includes(q));
  const slice = rows.slice(0, 40);
  const trkLbl = t => t === 'V4_4POD' ? 'V4' : (t === 'V3_FROZEN' ? 'V3' : t);

  document.getElementById('blotterBody').innerHTML = slice.map(b => {
    const fh = b.entry_hash || '';
    const isBuy = (b.side || '').startsWith('BUY');
    const sideTxt = (b.side || '').replace(/_/g, ' ');
    return `<tr>
      <td class="mono muted">${b.trade_date}</td>
      <td class="mono">${trkLbl(b.track)}</td>
      <td class="mono ${isBuy ? 'pos' : 'neg'}"><strong>${sideTxt}</strong></td>
      <td><strong>${b.symbol}</strong></td>
      <td class="num">${b.qty}</td>
      <td class="num">${fmtINR(b.fill_price_inr)}</td>
      <td class="num">${fmtINR((b.charges_inr || 0) + (b.dp_inr || 0))}</td>
      <td><button class="hash-btn" onclick="copyHash('${fh}')" title="${fh}">${fh.slice(0, 10)}…</button></td>
    </tr>`;
  }).join('') || '<tr><td colspan="8" class="empty-state">No virtual fills recorded yet.</td></tr>';

  document.getElementById('blotterMobile').innerHTML = slice.map(b => {
    const fh = b.entry_hash || '';
    const isBuy = (b.side || '').startsWith('BUY');
    const sideTxt = (b.side || '').replace(/_/g, ' ');
    return `<div class="m-card" onclick="copyHash('${fh}')">
      <div class="m-card-row">
        <div><strong class="mono ${isBuy ? 'pos' : 'neg'}">${sideTxt}</strong> <strong>${b.symbol}</strong></div>
        <span class="mono">${b.qty} × ${fmtINR(b.fill_price_inr)}</span>
      </div>
      <div class="m-card-row m-card-sub mono">
        <span>${b.trade_date} · ${trkLbl(b.track)}</span>
        <span>Cost ${fmtINR((b.charges_inr || 0) + (b.dp_inr || 0))}</span>
      </div>
    </div>`;
  }).join('') || '<div class="empty-state">No virtual fills recorded yet.</div>';
}

function renderTax(tr) {
  document.getElementById('taxTrackLabel').textContent = currentTrack === 'V4_4POD' ? 'V4 Challenger' : 'V3 Control';
  const rows = tr.tax_schedule || [];
  document.getElementById('taxBody').innerHTML = rows.map(r => `<tr>
    <td class="mono">${r.fy}</td>
    <td class="num">${fmtINR(r.taxable_stcg_inr || 0)}</td>
    <td class="num">${fmtINR(r.taxable_ltcg_inr || 0)}</td>
    <td class="num">${fmtINR(r.gross_slab_inr || 0)}</td>
    <td class="num"><strong>${fmtINR(r.total_tax_inr || 0)}</strong></td>
  </tr>`).join('') || '<tr><td colspan="5" class="empty-state">No realised disposals yet — FIFO tax lots will appear here after your first sell.</td></tr>';

  document.getElementById('taxMobile').innerHTML = rows.map(r => `<div class="m-card">
    <div class="m-card-row">
      <strong class="mono">${r.fy}</strong>
      <strong class="mono">Tax ${fmtINR(r.total_tax_inr || 0)}</strong>
    </div>
    <div class="ev-chips">
      <span class="ev-chip"><span>STCG:</span> ${fmtINR(r.taxable_stcg_inr || 0)}</span>
      <span class="ev-chip"><span>LTCG:</span> ${fmtINR(r.taxable_ltcg_inr || 0)}</span>
      <span class="ev-chip"><span>Slab/50AA:</span> ${fmtINR(r.gross_slab_inr || 0)}</span>
    </div>
  </div>`).join('') || '<div class="empty-state">No realised disposals yet — FIFO tax lots will appear here after your first sell.</div>';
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
  const slice = rows.slice(0, 25);

  document.getElementById('eventsBody').innerHTML = slice.map(e => {
    const sev = e.severity || 'INFO';
    const cls = sev === 'ERROR' ? 'neg' : (sev === 'WARNING' ? 'amber' : 'muted');
    const istTxt = fmtIstShort(e.timestamp_utc);
    return `<tr>
      <td class="mono muted" title="${e.timestamp_utc || ''}">${istTxt}</td>
      <td class="mono ${cls}"><strong>${sev}</strong></td>
      <td><strong>${fmtEventTitle(e.event_type)}</strong></td>
      <td style="white-space:normal;"><div class="ev-chips" style="margin-top:0;">${fmtDetailChips(e.details)}</div></td>
    </tr>`;
  }).join('') || '<tr><td colspan="4" class="empty-state">No operational events logged.</td></tr>';

  document.getElementById('eventsMobile').innerHTML = slice.map(e => {
    const sev = e.severity || 'INFO';
    const cls = sev === 'ERROR' ? 'neg' : (sev === 'WARNING' ? 'amber' : 'muted');
    const istTxt = fmtIstShort(e.timestamp_utc);
    return `<div class="m-card">
      <div class="m-card-row">
        <strong style="font-size:13px;">${fmtEventTitle(e.event_type)}</strong>
        <span class="sig-badge ${sev === 'ERROR' ? 'off' : ''}" style="${sev === 'ERROR' ? 'color:var(--red);background:var(--red-bg);' : ''}">${sev}</span>
      </div>
      <div class="m-card-sub mono">${istTxt}</div>
      <div class="ev-chips">${fmtDetailChips(e.details)}</div>
    </div>`;
  }).join('') || '<div class="empty-state">No operational events logged.</div>';
}

function renderChart(rawNavs) {
  let navs = (chartDays > 0 && rawNavs.length > chartDays) ? rawNavs.slice(-chartDays) : rawNavs.slice();
  if (navs.length < 2 && latestData?.tracks?.V4_4POD && latestData?.tracks?.V3_FROZEN) {
    const v4 = latestData.tracks.V4_4POD, v3 = latestData.tracks.V3_FROZEN;
    navs = [
      { date: 'Start', v4_ret_pct: 0, v3_ret_pct: 0, nifty50_ret_pct: 0, v4_nav_inr: 300000, v3_nav_inr: 300000 },
      { date: latestData.last_bhavcopy_date || 'Live', v4_ret_pct: v4.total_return_pct, v3_ret_pct: v3.total_return_pct, nifty50_ret_pct: 0, v4_nav_inr: v4.nav_inr, v3_nav_inr: v3.nav_inr }
    ];
  }
  const ctx = document.getElementById('navChart').getContext('2d');
  const grad = ctx.createLinearGradient(0, 0, 0, 270);
  grad.addColorStop(0, 'rgba(56, 189, 248, 0.16)');
  grad.addColorStop(1, 'rgba(56, 189, 248, 0.0)');
  if (chart) chart.destroy();

  const isDd = chartMode === 'dd';
  const isPct = chartMode === 'pct' || isDd;
  const ddSeries = (key, retKey) => {
    const full = (rawNavs.length >= 2 ? rawNavs : navs).map(n => n[key] ?? (300000 * (1 + (n[retKey] || 0) / 100)));
    let peak = 300000; const dd = full.map(v => { peak = Math.max(peak, v); return (v / peak - 1) * 100; });
    return dd.slice(-navs.length);
  };
  const dV4 = isDd ? ddSeries('v4_nav_inr', 'v4_ret_pct') : isPct ? navs.map(n => n.v4_ret_pct) : navs.map(n => n.v4_nav_inr ?? (300000 * (1 + (n.v4_ret_pct || 0) / 100)));
  const dV3 = isDd ? ddSeries('v3_nav_inr', 'v3_ret_pct') : isPct ? navs.map(n => n.v3_ret_pct) : navs.map(n => n.v3_nav_inr ?? (300000 * (1 + (n.v3_ret_pct || 0) / 100)));

  const datasets = [
    { label: 'V4 Challenger', data: dV4, borderColor: '#38BDF8', backgroundColor: grad, fill: true, tension: 0.2, borderWidth: 2, pointRadius: navs.length <= 5 ? 4 : 2, pointHoverRadius: 5 },
    { label: 'V3 Control', data: dV3, borderColor: '#F59E0B', tension: 0.2, borderWidth: 1.8, pointRadius: navs.length <= 5 ? 3.5 : 1.5, pointHoverRadius: 4 }
  ];
  if (chartMode === 'pct' && rawNavs.length >= 2) {
    datasets.push({ label: 'Nifty 50', data: navs.map(n => n.nifty50_ret_pct), borderColor: '#68707E', borderDash: [4, 4], tension: 0.2, borderWidth: 1.4, pointRadius: 0 });
  }

  chart = new Chart(ctx, {
    type: 'line',
    data: { labels: navs.map(n => n.date), datasets },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      layout: { padding: { left: 10, right: 8 } },
      interaction: { mode: 'index', intersect: false },
      plugins: {
        legend: { align: 'end', labels: { color: '#A1A7B3', boxWidth: 10, boxHeight: 10, usePointStyle: true, font: { family: 'Inter', size: 11.5 } } },
        tooltip: {
          backgroundColor: '#171A20', borderColor: 'rgba(255,255,255,0.12)', borderWidth: 1,
          titleColor: '#F4F5F7', bodyColor: '#D1D5DB', padding: 10,
          titleFont: { family: 'JetBrains Mono', size: 11 }, bodyFont: { family: 'JetBrains Mono', size: 11.5 },
          callbacks: {
            label: c => ` ${c.dataset.label}: ${isPct ? fmtPct(c.parsed.y) : fmtINR(c.parsed.y)}`
          }
        }
      },
      scales: {
        x: { ticks: { color: '#68707E', font: { family: 'JetBrains Mono', size: 10.5 } }, grid: { color: 'rgba(255,255,255,0.035)' } },
        y: {
          ticks: {
            color: '#68707E', font: { family: 'JetBrains Mono', size: 10.5 },
            callback: v => isPct ? (Number(v).toFixed(2) + '%') : ('₹' + Math.round(v).toLocaleString('en-IN'))
          },
          grid: { color: 'rgba(255,255,255,0.045)' }
        }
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
        watch.update(s for s in tr["positions"].keys() if s != "ARB_FUND_V5")
    live_ltps = fetch_kite_ltps(sorted(watch)) if kite.get("connected") else {}
    as_of = state.get("last_bhavcopy_date") or dt.datetime.now(IST).date().isoformat()
    live_ltps["ARB_FUND_V5"] = arb_fund_nav_as_of(as_of)

    tracks_out = {
        tid: compute_track_valuation(tr, live_ltps, as_of)
        for tid, tr in state["tracks"].items()
    }
    blotter = []
    for tid in state["tracks"]:
        bp = blotter_path_for_track(tid, VP_DIR)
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

    v5a_fills = [b for b in blotter if b.get("track") == "V5A_CORE"]
    tot_gross = sum(float(b.get("gross_inr") or 0.0) for b in v5a_fills)
    tot_chg = sum(float(b.get("charges_inr") or 0.0) for b in v5a_fills)
    tot_dp = sum(float(b.get("dp_inr") or 0.0) for b in v5a_fills)
    eff_bps = round(((tot_chg + tot_dp) / tot_gross) * 10000.0, 2) if tot_gross > 0 else 0.0

    payload: dict[str, Any] = {
        "mode": MODE,
        "auth_enabled": bool(auth_enabled),
        "kite": kite,
        "login_url": get_kite_login_url(),
        "last_bhavcopy_date": state.get("last_bhavcopy_date"),
        "forward_test_start_date": state.get("forward_test_start_date") or "2026-12-23",
        "active_strategies": ["DYNAMIC_2D", "V5A_CORE", "APEX_LTCG_15", "PASSIVE_80_20"],
        "execution_telemetry": {
            "v5a_fill_count": len(v5a_fills),
            "v5a_gross_volume_inr": round(tot_gross, 2),
            "v5a_charges_inr": round(tot_chg, 2),
            "v5a_dp_inr": round(tot_dp, 2),
            "effective_friction_bps": eff_bps,
        },
        "tracks": tracks_out,
        "blotter": blotter,
        "nav_history": nav_history,
        "events": events,
    }
    try:
        from src.dual_demat_2d import build_dual_demat_state

        d2 = build_dual_demat_state(payload)
        comb = d2.get("combined") or {}
        payload["dual_demat_summary"] = {
            "total_nav_inr": comb.get("total_nav_inr", 300_000.0),
            "total_pnl_inr": comb.get("total_pnl_inr", 0.0),
            "total_return_pct": comb.get("total_return_pct", 0.0),
            "capital_in_transit_inr": comb.get("capital_in_transit_inr", 0.0),
            "radar_net_profit_inr": comb.get("radar_net_profit_inr", 0.0),
            "active_deals_count": len((d2.get("demat2") or {}).get("active_deals") or []),
        }
    except Exception:
        payload["dual_demat_summary"] = None
    return payload


class DashboardHandler(BaseHTTPRequestHandler):
    def _auth_manager(self) -> DashboardAuthManager | None:
        return getattr(self.server, "auth_manager", None)

    def _is_loopback_peer(self) -> bool:
        peer = self.client_address[0] if self.client_address else "unknown"
        return peer in LOOPBACK_HOSTS

    def _effective_host(self) -> str:
        if self._is_loopback_peer():
            xfh = (self.headers.get("X-Forwarded-Host") or "").split(",")[0].strip()
            if xfh:
                return xfh
        return (self.headers.get("Host") or "").split(",")[0].strip()

    def _is_https_request(self) -> bool:
        auth = self._auth_manager()
        if auth and auth.secure_cookie:
            return True
        if self._is_loopback_peer():
            proto = (self.headers.get("X-Forwarded-Proto") or "").split(",")[0].strip().lower()
            return proto == "https"
        return False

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
            spa_index = REPO / "frontend" / "dist" / "index.html"
            if spa_index.exists():
                self._send_html(spa_index.read_text(encoding="utf-8"))
            else:
                self._send_html(DASHBOARD_HTML)
            return

        if path.startswith("/assets/"):
            if not self._is_authenticated():
                self.send_error(401)
                return
            rel = path.lstrip("/")
            asset_p = (REPO / "frontend" / "dist" / rel).resolve()
            dist_root = (REPO / "frontend" / "dist").resolve()
            if dist_root in asset_p.parents and asset_p.is_file():
                ctype = "application/javascript; charset=utf-8" if asset_p.suffix == ".js" else (
                    "text/css; charset=utf-8" if asset_p.suffix == ".css" else "application/octet-stream"
                )
                raw = asset_p.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(raw)))
                self._send_security_headers(no_store=False)
                self.end_headers()
                self.wfile.write(raw)
                return
            self.send_error(404)
            return

        if path == "/api/state":
            if not self._is_authenticated():
                self._send_json({"ok": False, "error": "Authentication required"}, code=401)
                return
            self._send_json(build_api_state(auth_enabled=auth_enabled))
            return

        if path == "/api/dual_demat/state":
            if not self._is_authenticated():
                self._send_json({"ok": False, "error": "Authentication required"}, code=401)
                return
            from src.dual_demat_2d import build_dual_demat_state

            snap = _get_cached_api_state(auth_enabled=auth_enabled, ttl_seconds=5.0)
            self._send_json(build_dual_demat_state(snap))
            return

        if path == "/api/ipo_radar":
            if not self._is_authenticated():
                self._send_json({"ok": False, "error": "Authentication required"}, code=401)
                return
            from src.special_situations_radar import scan_asba_ipo_radar

            now_ts = time.time()
            cache = getattr(self.server, "_ipo_radar_cache", None)
            ttl = 900.0 if (cache and (cache.get("data") or {}).get("feed_ok", True)) else 60.0
            if not cache or (now_ts - float(cache.get("ts", 0.0))) > ttl:
                res = scan_asba_ipo_radar(send_telegram=False)
                cache = {"ts": now_ts, "data": res}
                setattr(self.server, "_ipo_radar_cache", cache)
            self._send_json({"ok": True, "ipo_radar": cache["data"]})
            return

        if path == "/api/notifications/prefs":
            if not self._is_authenticated():
                self._send_json({"ok": False, "error": "Authentication required"}, code=401)
                return
            from src.notification_prefs import load_notification_prefs

            self._send_json({"ok": True, "prefs": load_notification_prefs()})
            return

        if path == "/api/webauthn/passkeys":
            if not self._is_authenticated():
                self._send_json({"ok": False, "error": "Authentication required"}, code=401)
                return
            pks = auth.list_passkeys() if (auth and auth_enabled) else []
            self._send_json({"ok": True, "passkeys": pks})
            return

        if path == "/api/stream":
            if not self._is_authenticated():
                self._send_json({"ok": False, "error": "Authentication required"}, code=401)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache, no-store")
            self.send_header("Connection", "keep-alive")
            self.send_header("X-Accel-Buffering", "no")
            self._send_security_headers(no_store=True)
            self.end_headers()
            try:
                import datetime as _dt
                from src.apex_india_virtual_broker import IST as _IST
                from src.nse_holidays import is_nse_trading_day as _is_td

                for _ in range(120):  # ~6 min max per SSE connection; browser EventSource auto-reconnects cleanly
                    now_ist = _dt.datetime.now(_IST)
                    hhmm = now_ist.strftime("%H:%M")
                    is_mkt = (
                        now_ist.weekday() < 5
                        and _is_td(now_ist.strftime("%Y-%m-%d"))
                        and ("09:15" <= hhmm <= "15:35")
                    )
                    if is_mkt:
                        snap = _get_cached_api_state(auth_enabled=auth_enabled, ttl_seconds=2.5)
                        payload = json.dumps(
                            {
                                "ts_ist": now_ist.strftime("%H:%M:%S"),
                                "market_open": True,
                                "kite": snap.get("kite"),
                                "tracks": snap.get("tracks"),
                            },
                            separators=(",", ":"),
                        )
                        self.wfile.write(f"data: {payload}\n\n".encode("utf-8"))
                        self.wfile.flush()
                        time.sleep(3.0)
                    else:
                        payload = json.dumps(
                            {"ts_ist": now_ist.strftime("%H:%M:%S"), "market_open": False},
                            separators=(",", ":"),
                        )
                        self.wfile.write(f"data: {payload}\n\n".encode("utf-8"))
                        self.wfile.flush()
                        time.sleep(15.0)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                pass
            return

        self.send_error(404)

    def _origin_matches_host(self) -> bool:
        """Verify browser Origin header (when present) matches effective Host to block cross-site POST CSRF."""
        origin = (self.headers.get("Origin") or "").strip()
        if not origin:
            return True
        host = self._effective_host().lower()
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
            try:
                cl = min(int(self.headers.get("Content-Length", "0") or 0), 65536)
                if cl > 0:
                    self.rfile.read(cl)
            except Exception:
                pass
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

        if path == "/api/webauthn/login/options":
            if not auth_enabled or auth is None:
                self._send_json({"ok": True, "has_passkeys": False, "options": None})
                return
            rp_id = (self._effective_host() or "localhost").split(":", 1)[0].strip()
            res = auth.create_passkey_login_options(rp_id)
            self._send_json({"ok": True, **res})
            return

        if path == "/api/webauthn/login/verify":
            body, err_code = self._read_json_body()
            if err_code is not None or body is None:
                self._send_json({"ok": False, "error": "Invalid JSON body"}, code=err_code or 400)
                return
            if not auth_enabled or auth is None:
                self._send_json({"ok": True, "auth_enabled": False})
                return
            ok, status, val = auth.verify_passkey_login(body, client_ip=self._client_ip())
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
            self._read_json_body()
            self._send_json({"ok": False, "error": "Authentication required"}, code=401)
            return

        body, err_code = self._read_json_body()
        if err_code is not None or body is None:
            self._send_json({"ok": False, "error": "Invalid JSON body"}, code=err_code or 400)
            return

        if path == "/api/webauthn/register/options":
            if not auth_enabled or auth is None:
                self._send_json({"ok": False, "error": "Auth is not enabled"}, code=400)
                return
            rp_id = (self._effective_host() or "localhost").split(":", 1)[0].strip()
            self._send_json({"ok": True, "options": auth.create_passkey_register_options(rp_id)})
            return

        if path == "/api/webauthn/register/verify":
            if not auth_enabled or auth is None:
                self._send_json({"ok": False, "error": "Auth is not enabled"}, code=400)
                return
            ok, status, val = auth.verify_passkey_registration(body)
            if not ok:
                self._send_json({"ok": False, "error": val}, code=status)
                return
            log_operational_event("DASHBOARD_PASSKEY_REGISTERED", {"passkey_count": int(val)})
            self._send_json({"ok": True, "passkey_count": int(val), "passkeys": auth.list_passkeys()})
            return

        if path == "/api/webauthn/revoke":
            if not auth_enabled or auth is None:
                self._send_json({"ok": False, "error": "Auth is not enabled"}, code=400)
                return
            cred_id = str(body.get("id", "")).strip()
            removed, remaining = auth.revoke_passkey(cred_id)
            if not removed:
                self._send_json({"ok": False, "error": "Passkey not found"}, code=404)
                return
            log_operational_event("DASHBOARD_PASSKEY_REVOKED", {"passkey_count": remaining})
            self._send_json({"ok": True, "passkey_count": remaining, "passkeys": auth.list_passkeys()})
            return

        if path == "/api/kite_token":
            res = exchange_kite_request_token(str(body.get("request_token", "")))
            if res.get("ok"):
                _invalidate_api_state_cache()
                self._send_json(res, code=200)
            else:
                self._send_json(res, code=400)
        elif path == "/api/dual_demat/deal":
            from src.dual_demat_2d import build_dual_demat_state, record_dual_demat_deal
            from src.notification_prefs import should_notify

            try:
                snap = _get_cached_api_state(auth_enabled=auth_enabled, ttl_seconds=5.0)
                cur_dual = build_dual_demat_state(snap)
                v5a_holdings = cur_dual["demat1"]["holdings"]
                effective_idle_cash = max(
                    0.0,
                    float(cur_dual["demat1"]["available_arb_mf_inr"]) - float(cur_dual["combined"]["capital_in_transit_inr"]),
                )
                raw_offer = body.get("offer_price")
                raw_acc = body.get("est_acceptance")
                deal = record_dual_demat_deal(
                    symbol=str(body.get("symbol", "")),
                    deal_type=str(body.get("deal_type", "TENDER_BUYBACK")),
                    qty=int(body.get("qty", 0)),
                    buy_price=float(body.get("buy_price", 0.0)),
                    ex_date=str(body.get("ex_date", "")),
                    offer_price=float(raw_offer) if raw_offer not in (None, "") else None,
                    est_acceptance=float(raw_acc) if raw_acc not in (None, "") else None,
                    funding_source=str(body.get("funding_source", "DEMAT1_ARB_MF")),
                    demat1_holdings=v5a_holdings,
                    available_cash_inr=effective_idle_cash,
                    disallow_past_ex_date=True,
                )
                _invalidate_api_state_cache()
                if should_notify("DUAL_2D", "order_fills"):
                    try:
                        send_telegram_alert(
                            f"*APEX-INDIA Buyback Logged*\n"
                            f"Stock: `{deal['symbol']}` · `{deal['qty']}` sh @ `₹{deal['buy_price']:,.2f}` "
                            f"(`₹{deal['deployed_inr']:,.0f}`)\nEx-Date: `{deal['ex_date']}`"
                        )
                    except Exception:
                        pass
                self._send_json({"ok": True, "deal": deal, "dual_state": build_dual_demat_state(snap)})
            except (ValueError, TypeError) as exc:
                self._send_json({"ok": False, "error": str(exc)}, code=400)
        elif path == "/api/dual_demat/settle":
            from src.dual_demat_2d import build_dual_demat_state, settle_dual_demat_deal
            from src.notification_prefs import should_notify

            try:
                settled = settle_dual_demat_deal(
                    deal_id=str(body.get("deal_id", "")),
                    accepted_qty=int(body.get("accepted_qty", 0)),
                    accepted_price=float(body.get("accepted_price", 0.0)),
                    unaccepted_exit_price=float(body.get("unaccepted_exit_price", 0.0)),
                    charges_inr=float(body.get("charges_inr", 120.0)),
                )
                _invalidate_api_state_cache()
                if should_notify("DUAL_2D", "order_fills"):
                    try:
                        send_telegram_alert(
                            f"*APEX-INDIA Buyback Settled*\n"
                            f"Stock: `{settled['symbol']}` · Accepted `{settled['accepted_qty']}` / Returned `{settled['unaccepted_qty']}`\n"
                            f"Net Profit (After 20.8% Tax): `₹{settled['net_post_tax_pnl_inr']:+,.2f}`"
                        )
                    except Exception:
                        pass
                snap = _get_cached_api_state(auth_enabled=auth_enabled, ttl_seconds=5.0)
                self._send_json({"ok": True, "settled": settled, "dual_state": build_dual_demat_state(snap)})
            except (ValueError, TypeError) as exc:
                self._send_json({"ok": False, "error": str(exc)}, code=400)
        elif path == "/api/dual_demat/void":
            from src.dual_demat_2d import build_dual_demat_state, void_dual_demat_deal

            try:
                voided = void_dual_demat_deal(
                    deal_id=str(body.get("deal_id", "")),
                    reason=str(body.get("reason", "USER_VOID")),
                )
                _invalidate_api_state_cache()
                snap = _get_cached_api_state(auth_enabled=auth_enabled, ttl_seconds=5.0)
                self._send_json({"ok": True, "voided": voided, "dual_state": build_dual_demat_state(snap)})
            except (ValueError, TypeError) as exc:
                self._send_json({"ok": False, "error": str(exc)}, code=400)
        elif path == "/api/dual_demat/transfer":
            from src.dual_demat_2d import build_dual_demat_state, record_cash_transfer

            try:
                xfer = record_cash_transfer(
                    direction=str(body.get("direction", "")),
                    amount_inr=float(body.get("amount_inr", 0.0)),
                    note=str(body.get("note", "")),
                )
                _invalidate_api_state_cache()
                snap = _get_cached_api_state(auth_enabled=auth_enabled, ttl_seconds=5.0)
                self._send_json({"ok": True, "transfer": xfer, "dual_state": build_dual_demat_state(snap)})
            except (ValueError, TypeError) as exc:
                self._send_json({"ok": False, "error": str(exc)}, code=400)
        elif path == "/api/notifications/prefs":
            from src.notification_prefs import save_notification_prefs

            prefs = save_notification_prefs(body if isinstance(body, dict) else {})
            self._send_json({"ok": True, "prefs": prefs})
        elif path == "/api/notifications/test":
            from src.notification_prefs import load_notification_prefs

            prefs = load_notification_prefs()
            enabled_strats = [k for k, v in prefs["strategies"].items() if v]
            tg_res = send_telegram_alert(
                f"*APEX-INDIA Test Notification*\n"
                f"Notifications are active for: `{', '.join(enabled_strats) or 'None'}`."
            )
            sent_ok = bool(isinstance(tg_res, dict) and tg_res.get("ok"))
            err_msg = (tg_res.get("error") if isinstance(tg_res, dict) else None) or "Telegram credentials not configured on server."
            self._send_json(
                {
                    "ok": sent_ok,
                    "message": "Test notification sent to Telegram!" if sent_ok else f"Telegram error: {err_msg}",
                }
            )
        elif path == "/api/run_cycle":
            # Default to safe read-only eod_sync so UI taps can NEVER trigger accidental off-schedule trades
            req_mode = str(body.get("cycle_mode") or "eod_sync")
            if req_mode not in ("eod_sync",):
                self._send_json(
                    {"ok": False, "error": "Only read-only eod_sync is permitted from the web terminal"},
                    code=403,
                )
                return
            if not _EOD_SYNC_LOCK.acquire(blocking=False):
                self._send_json(
                    {"ok": False, "error": "An EOD sync is already in progress. Please wait a moment."},
                    code=409,
                )
                return
            import subprocess

            try:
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
            except subprocess.TimeoutExpired:
                self._send_json({"ok": False, "error": "EOD sync timed out after 300s"}, code=504)
            finally:
                _EOD_SYNC_LOCK.release()
        else:
            self.send_error(404)


_EOD_SYNC_LOCK = threading.Lock()
_SSE_CACHE_LOCK = threading.Lock()
_SSE_CACHE_TS: float = 0.0
_SSE_CACHE_DATA: dict[str, Any] | None = None


def _invalidate_api_state_cache() -> None:
    """Immediately clear the shared SSE/API state cache after any mutating POST request."""
    global _SSE_CACHE_TS, _SSE_CACHE_DATA
    with _SSE_CACHE_LOCK:
        _SSE_CACHE_TS = 0.0
        _SSE_CACHE_DATA = None


def _get_cached_api_state(auth_enabled: bool, ttl_seconds: float = 2.5) -> dict[str, Any]:
    """Thread-safe shared cache so N open SSE tabs make at most 1 Kite LTP call every 2.5s."""
    global _SSE_CACHE_TS, _SSE_CACHE_DATA
    now = time.monotonic()
    with _SSE_CACHE_LOCK:
        if _SSE_CACHE_DATA is not None and (now - _SSE_CACHE_TS) < ttl_seconds:
            return _SSE_CACHE_DATA
    fresh = build_api_state(auth_enabled=auth_enabled)
    with _SSE_CACHE_LOCK:
        _SSE_CACHE_TS = time.monotonic()
        _SSE_CACHE_DATA = fresh
    return fresh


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
    srv.daemon_threads = True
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

