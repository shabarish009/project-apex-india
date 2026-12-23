# Remote & Mobile Access Guide — APEX-India Live Paper Dashboard

> **Governance:** `PAPER_SHADOW_ONLY_ZERO_LIVE_ORDERS` · Zero credentials or private hostnames committed to Git.

The virtual trading terminal ([`src/apex_india_dashboard.py`](../src/apex_india_dashboard.py)) now includes a built-in, zero-dependency authentication layer so you can securely log in from your **phone, tablet, or any browser with internet access** — identical to your laptop experience.

## Security Model

- **Password Storage:** Salted `PBKDF2-HMAC-SHA256` (`310,000` iterations) stored **only** in your external secrets file (`~/.gemini/antigravity/scratch/.apex_india_secrets.json`, `chmod 600`, outside Git). Plaintext passwords are never stored.
- **Sessions:** `HttpOnly; SameSite=Lax` HMAC-SHA256 signed cookies (`7-day` TTL, automatic `Secure` flag over HTTPS) with immediate server-side revocation on **Logout**.
- **Brute-Force Protection:** Max `5` failed login attempts per `15 minutes` per IP (`HTTP 429`).
- **Fail-Closed Startup:** Refuses to start on any non-loopback host (`0.0.0.0`, etc.) or with `--require-auth` unless a password hash is configured.
- **1-Tap Phone Login:** Send `/dashboard` to your authorized private Telegram bot for a **5-minute single-use** signed login link (or save your username/password in iOS Keychain / Android Password Manager for FaceID autofill).

---

## Step 1 — Set Your Dashboard Login (Laptop or 24/7 Oracle Cloud VM)

Run once on the machine hosting the dashboard (recommended: your 24/7 Oracle Cloud VM so your phone works even when your laptop is asleep):

```bash
python3 -m src.apex_india_dashboard \
  --set-password \
  --username shabarish \
  --public-url https://apex.yourdomain.com
```

*(If you don't have a custom domain yet, omit `--public-url` for now and add it later once your HTTPS URL is ready.)*

## Step 2 — Run the Dashboard with Auth Enforced

Keep the dashboard bound safely to `127.0.0.1:8501` (zero open inbound ports!) and enforce login on every request:

```bash
python3 -m src.apex_india_dashboard --host 127.0.0.1 --port 8501 --require-auth
```

## Step 3 — Expose Over HTTPS to Your Phone & Any Internet Device

### Option A (Recommended): Cloudflare Tunnel — Works on Oracle VM 24/7 or Laptop

Zero firewall ports to open, automatic HTTPS TLS, works on any phone/browser anywhere on the internet.

**Quick test (instant HTTPS URL, no domain required):**
```bash
cloudflared tunnel --url http://127.0.0.1:8501
```
Open the printed `https://*.trycloudflare.com` URL on your phone and sign in at `/login`.

**Permanent 24/7 URL on Oracle Cloud VM (with your own domain in Cloudflare):**
```bash
cloudflared tunnel login
cloudflared tunnel create apex-india-dashboard
cloudflared tunnel route dns apex-india-dashboard apex.yourdomain.com
cloudflared tunnel run --url http://127.0.0.1:8501 apex-india-dashboard
```

### Option B (Zero Public Exposure): Tailscale Private HTTPS

Only your own authenticated Tailscale devices (phone + laptop + Oracle VM) can even reach the login screen:

```bash
tailscale serve --bg 8501
```
Then open `https://<machine-name>.<tailnet>.ts.net` on your phone and sign in.

### Optional: Oracle Cloud VM `systemd` Service for 24/7 Dashboard

```ini
[Unit]
Description=APEX-India Live Paper Dashboard (Auth Required, Paper Only)
After=network-online.target

[Service]
Type=simple
WorkingDirectory=/path/to/project-apex-india
ExecStart=/usr/bin/python3 -m src.apex_india_dashboard --host 127.0.0.1 --port 8501 --require-auth --secure-cookie
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

---

## Daily Phone Workflow

1. Open `https://<your-url>` on your phone (or tap `/dashboard` in your private Telegram bot) and sign in with FaceID / Password Manager.
2. Monitor V4 vs V3 NAV, Free Cash, Blocked MTF Margin, Holdings, SHA-256 Blotter, and Indian FIFO Tax Schedule live.
3. For daily Zerodha Kite read-only auth from your phone: tap **1. Kite Login**, copy the redirect URL from the browser bar (iOS/Android encoded error URLs are handled automatically), paste it into the dashboard box (or paste it directly into your private Telegram bot), and tap **2. Connect Kite**.
