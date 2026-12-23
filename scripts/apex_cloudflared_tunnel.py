"""
Project APEX-India — Zero-Port HTTPS Tunnel Runner (`cloudflared`) for Live Paper Dashboard.

Runs `cloudflared tunnel --no-autoupdate --url http://127.0.0.1:8501` (or a named tunnel if
`APEX_CLOUDFLARED_TUNNEL_NAME` is set), captures the live `https://*.trycloudflare.com` URL
from cloudflared's output, and atomically updates `DASHBOARD_PUBLIC_URL` in the external
secrets file (`APEX_SECRETS_PATH`, `chmod 600`, strictly outside Git) so Telegram `/dashboard`
always mints working 5-minute single-use login links even after a VPS reboot.

Strictly PAPER_SHADOW_ONLY_ZERO_LIVE_ORDERS.
"""
from __future__ import annotations

import argparse
import os
import re
import signal
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from src.apex_india_virtual_broker import (
    DEFAULT_EXTERNAL_SECRETS,
    load_external_secrets,
    save_external_secrets,
)

TRYCLOUDFLARE_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com", re.IGNORECASE)


def extract_tunnel_url(line: str) -> str | None:
    """Extract a trycloudflare HTTPS URL from a cloudflared log line."""
    m = TRYCLOUDFLARE_RE.search(line or "")
    return m.group(0).rstrip("/") if m else None


def persist_dashboard_public_url(url: str, secrets_path: Path = DEFAULT_EXTERNAL_SECRETS) -> str:
    """Persist DASHBOARD_PUBLIC_URL in external secrets (chmod 600, never Git)."""
    cleaned = url.strip().rstrip("/")
    sec = load_external_secrets(secrets_path)
    if sec.get("DASHBOARD_PUBLIC_URL") != cleaned:
        sec["DASHBOARD_PUBLIC_URL"] = cleaned
        save_external_secrets(sec, secrets_path)
        try:
            os.chmod(secrets_path, 0o600)
        except OSError:
            pass
    return cleaned


def main() -> None:
    ap = argparse.ArgumentParser(description="APEX-India Cloudflare HTTPS Tunnel Runner")
    ap.add_argument("--origin", default="http://127.0.0.1:8501")
    ap.add_argument("--cloudflared-bin", default="cloudflared")
    ap.add_argument("--secrets-path", type=Path, default=DEFAULT_EXTERNAL_SECRETS)
    args = ap.parse_args()

    cmd = [
        args.cloudflared_bin,
        "tunnel",
        "--no-autoupdate",
        "--url",
        args.origin,
    ]
    print(f"[APEX-TUNNEL] Launching: {' '.join(cmd)}", flush=True)
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )

    def _shutdown(signum, _frame):
        if proc.poll() is None:
            proc.terminate()
        sys.exit(0)

    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT, _shutdown)

    assert proc.stdout is not None
    for line in proc.stdout:
        sys.stdout.write(line)
        sys.stdout.flush()
        url = extract_tunnel_url(line)
        if url:
            saved = persist_dashboard_public_url(url, secrets_path=args.secrets_path)
            print(f"[APEX-TUNNEL] Synced DASHBOARD_PUBLIC_URL -> {saved}", flush=True)

    sys.exit(proc.wait())


if __name__ == "__main__":
    main()
