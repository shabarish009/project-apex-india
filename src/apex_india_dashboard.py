"""
Project APEX-India — Live Broker-Style Virtual Trading Web Terminal (`http://127.0.0.1:8501`).

Zero external web-framework dependencies (uses Python stdlib ThreadingHTTPServer + Chart.js CDN).
Strictly PAPER_SHADOW_ONLY_ZERO_LIVE_ORDERS — zero live order endpoints exist anywhere.

Features:
  - Dual-Track Equity Curve vs Nifty 50 (Upgraded 4-Pod v4.0 vs Frozen v3.0)
  - Live Holdings Table (Symbol, Pod, Qty, Avg, Live Kite LTP, P&L ₹ & %, Holding Days)
  - Zerodha Cash & MTF Margin Meter (Free Cash, Core Invested, Pod 3 Overnight MTF, Leverage <= 2.50x)
  - Tamper-Evident SHA-256 Trade Blotter
  - Live Indian FIFO Tax Tab (Section 111A 20.8% STCG / 112A 13.0% LTCG / 31.2% Non-Equity Slab)
  - 1-Click Daily Kite Connect Auth Box + Manual Shadow Cycle & Telegram Alert Triggers
"""
from __future__ import annotations

import argparse
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from src.apex_india_virtual_broker import (
    MODE,
    VP_BLOTTER_V3_PATH,
    VP_BLOTTER_V4_PATH,
    VP_NAV_PATH,
    VP_STATE_PATH,
    check_kite_status,
    compute_track_valuation,
    exchange_kite_request_token,
    fetch_kite_ltps,
    get_kite_login_url,
    load_broker_state,
    run_shadow_cycle,
    send_telegram_alert,
)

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
    padding: 8px 10px; border-radius: 7px; font-size: 12px; width: 280px;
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
  <div style="display:flex;align-items:center;gap:12px;">
    <span class="brand">APEX-INDIA VIRTUAL TERMINAL</span>
    <span class="badge badge-paper">PAPER SHADOW ONLY · ZERO LIVE ORDERS</span>
    <span id="kiteBadge" class="badge badge-kite-off">KITE: CHECKING...</span>
  </div>
  <div class="toolbar">
    <a id="kiteLoginLink" href="#" target="_blank" class="btn btn-outline" style="text-decoration:none;">1. Kite Login</a>
    <input id="reqTokenInput" type="text" placeholder="Paste request_token or redirect URL..." />
    <button class="btn" onclick="submitToken()">2. Connect Kite</button>
    <button class="btn btn-green" onclick="runCycle(false)">Run Shadow Cycle</button>
    <button class="btn btn-outline" onclick="runCycle(true)">Send Telegram</button>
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
      <h3>Free Cash (MTF Fuel)</h3>
      <div id="kpiCash" class="kpi-val">₹0</div>
      <div id="kpiInv" class="kpi-sub">Core Invested: ₹0</div>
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
  latestData = await res.json();
  render(latestData);
}

function render(data) {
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
  document.getElementById('kpiInv').textContent = 'Core Invested: ' + fmtINR(tr.core_invested_inr);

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
}

async function submitToken() {
  const val = document.getElementById('reqTokenInput').value.trim();
  if (!val) return;
  document.getElementById('toast').textContent = 'Exchanging Kite token...';
  const res = await fetch('/api/kite_token', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({request_token: val}) });
  const j = await res.json();
  document.getElementById('toast').textContent = j.ok ? 'Kite Connected!' : ('Error: ' + j.error);
  document.getElementById('reqTokenInput').value = '';
  fetchState();
}

async function runCycle(sendTg) {
  document.getElementById('toast').textContent = sendTg ? 'Running cycle + Telegram...' : 'Running shadow cycle...';
  const res = await fetch('/api/run_cycle', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({send_telegram: sendTg}) });
  const j = await res.json();
  document.getElementById('toast').textContent = `Done (${j.trade_date}, ${j.fills_count} fills)`;
  fetchState();
}

fetchState();
setInterval(fetchState, 30000);
</script>
</body>
</html>
"""


def build_api_state() -> dict[str, Any]:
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

    return {
        "mode": MODE,
        "kite": kite,
        "login_url": get_kite_login_url(),
        "last_bhavcopy_date": state.get("last_bhavcopy_date"),
        "tracks": tracks_out,
        "blotter": blotter,
        "nav_history": nav_history,
    }


class DashboardHandler(BaseHTTPRequestHandler):
    def _send_json(self, obj: Any, code: int = 200) -> None:
        raw = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, format: str, *args: Any) -> None:
        return  # quiet server logs

    def do_GET(self) -> None:
        if self.path == "/" or self.path.startswith("/?"):
            raw = DASHBOARD_HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        elif self.path == "/api/state":
            self._send_json(build_api_state())
        else:
            self.send_error(404)

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length).decode("utf-8")) if length > 0 else {}
        if self.path == "/api/kite_token":
            self._send_json(exchange_kite_request_token(body.get("request_token", "")))
        elif self.path == "/api/run_cycle":
            res = run_shadow_cycle(
                refresh_nse=bool(body.get("refresh_nse", False)),
                evaluate_pod3=bool(body.get("evaluate_pod3", False)),
                send_telegram=bool(body.get("send_telegram", False)),
            )
            self._send_json(res)
        else:
            self.send_error(404)


def main() -> None:
    ap = argparse.ArgumentParser(description="APEX-India Virtual Trading Web Terminal (Paper Only)")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8501)
    args = ap.parse_args()
    srv = ThreadingHTTPServer((args.host, args.port), DashboardHandler)
    print(f"APEX-India Virtual Trading Terminal LIVE at http://{args.host}:{args.port} ({MODE})")
    srv.serve_forever()


if __name__ == "__main__":
    main()
