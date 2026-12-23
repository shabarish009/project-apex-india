import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Activity,
  Command,
  ExternalLink,
  FileCheck2,
  Layers,
  LogOut,
  RefreshCw,
  Scale,
  Server,
  ShieldCheck,
  Wallet,
} from 'lucide-react';
import type { ApiState, TrackKey, ViewKey } from './types';
import { EquityChart } from './components/EquityChart';
import { CommandPalette } from './components/CommandPalette';

const inr = (v: number, digits = 0) =>
  '₹' + Number(v || 0).toLocaleString('en-IN', { minimumFractionDigits: digits, maximumFractionDigits: digits });

const pct = (v: number) => `${v >= 0 ? '+' : ''}${Number(v || 0).toFixed(2)}%`;

const podBadgeClass = (pod: string) => {
  if (pod.includes('POD1')) return 'badge badge-pod1';
  if (pod.includes('POD2')) return 'badge badge-pod2';
  if (pod.includes('POD4') || pod.includes('GOLD')) return 'badge badge-pod4';
  if (pod.includes('LIQUID')) return 'badge badge-liq';
  return 'badge';
};

export const App: React.FC = () => {
  const [data, setData] = useState<ApiState | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [track, setTrack] = useState<TrackKey>('V4_4POD');
  const [view, setView] = useState<ViewKey>('overview');
  const [cmdOpen, setCmdOpen] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [tokenInput, setTokenInput] = useState('');
  const [toast, setToast] = useState<string | null>(null);
  const [blotterFilter, setBlotterFilter] = useState('');

  const showToast = (msg: string) => {
    setToast(msg);
    setTimeout(() => setToast(null), 4000);
  };

  const fetchState = useCallback(async () => {
    try {
      const r = await fetch('/api/state', { credentials: 'same-origin' });
      if (r.status === 401) {
        window.location.href = '/login';
        return;
      }
      const j = await r.json();
      setData(j);
      setErr(null);
    } catch (e) {
      setErr(String(e));
    }
  }, []);

  useEffect(() => {
    fetchState();
    const id = setInterval(fetchState, 20_000);
    return () => clearInterval(id);
  }, [fetchState]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setCmdOpen((o) => !o);
      } else if (e.key === 'Escape') {
        setCmdOpen(false);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  const handleSyncEod = async () => {
    setSyncing(true);
    try {
      const r = await fetch('/api/run_cycle', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ cycle_mode: 'eod_sync', refresh_nse: false }),
      });
      const j = await r.json();
      if (j.ok) {
        showToast(`Read-only EOD sync complete (${j.trade_date || 'OK'})`);
        await fetchState();
      } else {
        showToast(`Sync failed: ${j.error}`);
      }
    } catch (e) {
      showToast(`Sync error: ${String(e)}`);
    } finally {
      setSyncing(false);
    }
  };

  const handleKiteToken = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!tokenInput.trim()) return;
    const r = await fetch('/api/kite_token', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ request_token: tokenInput.trim() }),
    });
    const j = await r.json();
    if (j.ok) {
      setTokenInput('');
      showToast('Kite Connect authenticated for today!');
      await fetchState();
    } else {
      showToast(`Kite auth failed: ${j.error}`);
    }
  };

  const handleLogout = async () => {
    await fetch('/api/logout', { method: 'POST' });
    window.location.href = '/login';
  };

  const activeTrack = data?.tracks[track];
  const otherTrack = data?.tracks[track === 'V4_4POD' ? 'V3_FROZEN' : 'V4_4POD'];

  const filteredBlotter = useMemo(() => {
    const list = data?.blotter || [];
    const q = blotterFilter.trim().toLowerCase();
    return list.filter((b) => {
      if (b.track !== track) return false;
      if (!q) return true;
      return b.symbol.toLowerCase().includes(q) || b.side.toLowerCase().includes(q) || b.pod.toLowerCase().includes(q);
    });
  }, [data, track, blotterFilter]);

  const navItems: { id: ViewKey; label: string; icon: React.ReactNode }[] = [
    { id: 'overview', label: 'Mission Control', icon: <Activity size={16} /> },
    { id: 'positions', label: 'Positions', icon: <Layers size={16} /> },
    { id: 'blotter', label: 'SHA-256 Blotter', icon: <FileCheck2 size={16} /> },
    { id: 'tax', label: 'FIFO Tax & Costs', icon: <Scale size={16} /> },
    { id: 'system', label: 'Kite & Ops', icon: <Server size={16} /> },
  ];

  const istNow = new Date().toLocaleTimeString('en-IN', {
    timeZone: 'Asia/Kolkata',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  });

  return (
    <div className="app-shell">
      {/* Desktop Sidebar */}
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark">AX</div>
          <div>
            <div className="brand-title">APEX-INDIA</div>
            <div className="brand-sub">MaaghaWon Terminal v2</div>
          </div>
        </div>

        <nav className="nav-list">
          {navItems.map((it) => (
            <button key={it.id} className={`nav-btn ${view === it.id ? 'active' : ''}`} onClick={() => setView(it.id)}>
              {it.icon}
              <span>{it.label}</span>
            </button>
          ))}
        </nav>

        <div className="sidebar-footer">
          <div className="pill pill-shadow" style={{ justifyContent: 'center' }}>
            <ShieldCheck size={13} />
            <span>PAPER SHADOW ONLY</span>
          </div>
          <div className="kpi-sub mono" style={{ justifyContent: 'space-between', padding: '0 4px', fontSize: 11 }}>
            <span>IST {istNow}</span>
            <span>Bhav {data?.last_bhavcopy_date || '—'}</span>
          </div>
          {data?.auth_enabled && (
            <button className="btn" onClick={handleLogout} style={{ width: '100%' }}>
              <LogOut size={14} /> Sign Out
            </button>
          )}
        </div>
      </aside>

      {/* Main Column */}
      <div className="main-col">
        <header className="topbar">
          <div className="topbar-left">
            <div className="track-switch">
              <button className={track === 'V4_4POD' ? 'active-v4' : ''} onClick={() => setTrack('V4_4POD')}>
                V4 · 4-Pod
              </button>
              <button className={track === 'V3_FROZEN' ? 'active-v3' : ''} onClick={() => setTrack('V3_FROZEN')}>
                V3 · Control
              </button>
            </div>
            <span className={`pill ${data?.kite.connected ? 'pill-shadow' : 'pill-warn'}`}>
              <span className="dot" />
              {data?.kite.connected ? `KITE LIVE · NIFTY ${data.kite.nifty50_ltp ?? ''}` : 'KITE DISCONNECTED'}
            </span>
          </div>

          <div className="topbar-right">
            <button className="cmd-trigger" onClick={() => setCmdOpen(true)}>
              <Command size={13} />
              <span>Command</span>
              <span className="kbd">⌘K</span>
            </button>
            <button className="btn btn-primary" onClick={handleSyncEod} disabled={syncing}>
              <RefreshCw size={13} className={syncing ? 'spin' : ''} />
              <span>{syncing ? 'Syncing…' : 'EOD Sync'}</span>
            </button>
          </div>
        </header>

        <main className="content">
          {toast && (
            <div className="pill pill-cyan" style={{ alignSelf: 'flex-start', padding: '7px 14px' }}>
              {toast}
            </div>
          )}
          {err && (
            <div className="pill pill-err" style={{ alignSelf: 'flex-start', padding: '7px 14px' }}>
              API Error: {err}
            </div>
          )}

          {!activeTrack ? (
            <div className="card" style={{ padding: 40, textAlign: 'center', color: 'var(--text-muted)' }}>
              Loading live virtual broker state…
            </div>
          ) : (
            <>
              {/* VIEW 1: MISSION CONTROL */}
              {view === 'overview' && (
                <>
                  <div className="grid-4">
                    <div className="card">
                      <div className="card-title">Total Portfolio NAV ({track === 'V4_4POD' ? 'V4' : 'V3'})</div>
                      <div className="kpi-val">{inr(activeTrack.nav_inr, 2)}</div>
                      <div className="kpi-sub mono">
                        <span className={activeTrack.total_pnl_inr >= 0 ? 'pos' : 'neg'}>
                          {activeTrack.total_pnl_inr >= 0 ? '+' : ''}
                          {inr(activeTrack.total_pnl_inr, 2)} ({pct(activeTrack.total_return_pct)})
                        </span>
                      </div>
                    </div>

                    <div className="card">
                      <div className="card-title">Settled Free Cash (MTF-Ready)</div>
                      <div className="kpi-val">{inr(activeTrack.free_cash_inr, 2)}</div>
                      <div className="kpi-sub mono">
                        <span>T+1 Unsettled: {inr(activeTrack.unsettled_cash_inr)}</span>
                      </div>
                    </div>

                    <div className="card">
                      <div className="card-title">Blocked MTF & Leverage</div>
                      <div className="kpi-val">{activeTrack.combined_leverage.toFixed(2)}×</div>
                      <div className="kpi-sub mono">
                        <span>Blocked: {inr(activeTrack.blocked_mtf_margin_inr)}</span>
                        <span>Cap ≤ 2.50×</span>
                      </div>
                    </div>

                    <div className="card">
                      <div className="card-title">Accrued FIFO Tax & Fees</div>
                      <div className="kpi-val">{inr(activeTrack.total_tax_accrued_inr, 2)}</div>
                      <div className="kpi-sub mono">
                        <span>Fees+DP: {inr(activeTrack.total_charges_inr + activeTrack.total_dp_inr, 2)}</span>
                      </div>
                    </div>
                  </div>

                  <div className="grid-2">
                    <EquityChart history={data.nav_history} />

                    <div className="card">
                      <div className="card-header">
                        <div className="card-title">Market Regime & Dual Crash Shield</div>
                        <span className="pill pill-cyan">{activeTrack.regime?.label || 'BOOTSTRAP'}</span>
                      </div>
                      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10, marginTop: 4 }}>
                        <div style={{ background: 'var(--surface-2)', padding: 12, borderRadius: 8 }}>
                          <div className="card-title">Nifty 50 &gt; 200 DMA</div>
                          <div className={`mono ${activeTrack.regime?.nifty_above_200dma ? 'pos' : 'neg'}`} style={{ fontSize: 16, fontWeight: 700, marginTop: 4 }}>
                            {activeTrack.regime?.nifty_above_200dma ? 'BULLISH' : 'BEARISH'}
                          </div>
                        </div>
                        <div style={{ background: 'var(--surface-2)', padding: 12, borderRadius: 8 }}>
                          <div className="card-title">Ex-Top30 Breadth</div>
                          <div className="mono" style={{ fontSize: 16, fontWeight: 700, marginTop: 4 }}>
                            {activeTrack.regime?.ex_top30_breadth_pct ?? '—'}%
                          </div>
                        </div>
                        <div style={{ background: 'var(--surface-2)', padding: 12, borderRadius: 8 }}>
                          <div className="card-title">Pod 4 Gold Trend</div>
                          <div className={`mono ${activeTrack.pod4_gold_active ? 'pos' : 'warn'}`} style={{ fontSize: 16, fontWeight: 700, marginTop: 4 }}>
                            {activeTrack.pod4_gold_active ? 'ACTIVE (20%)' : 'CASH / LIQUIDCASE'}
                          </div>
                        </div>
                        <div style={{ background: 'var(--surface-2)', padding: 12, borderRadius: 8 }}>
                          <div className="card-title">Peer Track ({otherTrack?.track_id === 'V4_4POD' ? 'V4' : 'V3'})</div>
                          <div className="mono" style={{ fontSize: 16, fontWeight: 700, marginTop: 4 }}>
                            {otherTrack ? inr(otherTrack.nav_inr) : '—'}
                          </div>
                        </div>
                      </div>

                      <div style={{ marginTop: 8 }}>
                        <div className="card-header" style={{ marginBottom: 6 }}>
                          <span className="card-title">Capital Allocation Bar</span>
                          <span className="mono" style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                            Invested {((activeTrack.core_invested_inr / Math.max(activeTrack.nav_inr, 1)) * 100).toFixed(1)}%
                          </span>
                        </div>
                        <div className="bar-track">
                          <div className="bar-seg" style={{ width: `${(activeTrack.core_invested_inr / Math.max(activeTrack.nav_inr, 1)) * 100}%`, background: 'var(--cyan)' }} />
                          <div className="bar-seg" style={{ width: `${(activeTrack.blocked_mtf_margin_inr / Math.max(activeTrack.nav_inr, 1)) * 100}%`, background: 'var(--amber)' }} />
                          <div className="bar-seg" style={{ width: `${(activeTrack.free_cash_inr / Math.max(activeTrack.nav_inr, 1)) * 100}%`, background: 'var(--emerald)' }} />
                        </div>
                      </div>
                    </div>
                  </div>
                </>
              )}

              {/* VIEW 2: POSITIONS */}
              {view === 'positions' && (
                <div className="card">
                  <div className="card-header">
                    <div className="card-title">Live Holdings ({activeTrack.holdings.length} Symbols)</div>
                    <span className="mono" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                      Invested: {inr(activeTrack.core_invested_inr, 2)} · Unrealised:{' '}
                      <span className={activeTrack.unrealised_pnl_inr >= 0 ? 'pos' : 'neg'}>
                        {inr(activeTrack.unrealised_pnl_inr, 2)}
                      </span>
                    </span>
                  </div>
                  <div className="table-wrap">
                    <table>
                      <thead>
                        <tr>
                          <th>Symbol</th>
                          <th>Pod</th>
                          <th className="num">Qty</th>
                          <th className="num">Avg Price</th>
                          <th className="num">Live LTP</th>
                          <th className="num">Value (₹)</th>
                          <th className="num">P&amp;L (₹ / %)</th>
                          <th className="num">Held (Days)</th>
                        </tr>
                      </thead>
                      <tbody>
                        {activeTrack.holdings.map((h) => (
                          <tr key={h.symbol}>
                            <td className="mono" style={{ fontWeight: 700 }}>
                              {h.symbol} {h.suspended && <span className="pill pill-err">SUSPENDED</span>}
                            </td>
                            <td>
                              <span className={podBadgeClass(h.pod)}>{h.pod}</span>
                            </td>
                            <td className="num">{h.qty}</td>
                            <td className="num">{inr(h.avg_price, 2)}</td>
                            <td className="num">{inr(h.ltp, 2)}</td>
                            <td className="num">{inr(h.value_inr, 2)}</td>
                            <td className={`num ${h.pnl_inr >= 0 ? 'pos' : 'neg'}`}>
                              {h.pnl_inr >= 0 ? '+' : ''}
                              {inr(h.pnl_inr, 2)} ({pct(h.pnl_pct)})
                            </td>
                            <td className="num">{h.holding_days}d</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              {/* VIEW 3: SHA-256 BLOTTER */}
              {view === 'blotter' && (
                <div className="card">
                  <div className="card-header">
                    <div className="card-title">Tamper-Evident SHA-256 Trade Blotter ({filteredBlotter.length})</div>
                    <div style={{ width: 240 }}>
                      <input
                        className="input"
                        placeholder="Filter symbol, side, pod…"
                        value={blotterFilter}
                        onChange={(e) => setBlotterFilter(e.target.value)}
                      />
                    </div>
                  </div>
                  <div className="table-wrap">
                    <table>
                      <thead>
                        <tr>
                          <th>Date</th>
                          <th>Side</th>
                          <th>Symbol</th>
                          <th>Pod</th>
                          <th className="num">Qty</th>
                          <th className="num">Fill ₹</th>
                          <th className="num">Gross ₹</th>
                          <th className="num">Fees+DP</th>
                          <th>SHA-256 Hash</th>
                        </tr>
                      </thead>
                      <tbody>
                        {filteredBlotter.map((b) => (
                          <tr key={b.entry_hash}>
                            <td className="mono">{b.trade_date}</td>
                            <td>
                              <span className={`badge ${b.side.includes('BUY') ? 'badge-liq' : 'badge-pod4'}`}>{b.side}</span>
                            </td>
                            <td className="mono" style={{ fontWeight: 700 }}>{b.symbol}</td>
                            <td><span className={podBadgeClass(b.pod)}>{b.pod}</span></td>
                            <td className="num">{b.qty}</td>
                            <td className="num">{inr(b.fill_price_inr, 2)}</td>
                            <td className="num">{inr(b.gross_inr, 2)}</td>
                            <td className="num">{inr(b.charges_inr + b.dp_inr, 2)}</td>
                            <td className="mono" style={{ color: 'var(--text-dim)', fontSize: 11 }} title={b.entry_hash}>
                              {b.entry_hash.slice(0, 12)}…
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              {/* VIEW 4: FIFO TAX & COSTS */}
              {view === 'tax' && (
                <div className="grid-2-eq">
                  <div className="card">
                    <div className="card-title">Indian FIFO Tax Schedule (Sec 111A / 112A / 50AA)</div>
                    {activeTrack.tax_schedule.length === 0 ? (
                      <div style={{ padding: 24, color: 'var(--text-dim)' }}>No realised sales in this Financial Year yet.</div>
                    ) : (
                      <div className="table-wrap">
                        <table>
                          <thead>
                            <tr>
                              <th>FY</th>
                              <th className="num">STCG</th>
                              <th className="num">LTCG</th>
                              <th className="num">Slab/50AA</th>
                              <th className="num">Total Tax</th>
                            </tr>
                          </thead>
                          <tbody>
                            {activeTrack.tax_schedule.map((t) => (
                              <tr key={t.fy}>
                                <td className="mono" style={{ fontWeight: 700 }}>{t.fy}</td>
                                <td className="num">{inr(t.gross_stcg_inr, 2)}</td>
                                <td className="num">{inr(t.gross_ltcg_inr, 2)}</td>
                                <td className="num">{inr(t.gross_slab_inr, 2)}</td>
                                <td className="num warn">{inr(t.total_tax_inr, 2)}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </div>

                  <div className="card">
                    <div className="card-title">Cumulative Zerodha &amp; Statutory Friction</div>
                    <div style={{ display: 'grid', gap: 10, marginTop: 6 }}>
                      <div className="card-header">
                        <span style={{ color: 'var(--text-muted)' }}>Brokerage, STT, Stamp, Exchange &amp; GST</span>
                        <span className="mono">{inr(activeTrack.total_charges_inr, 2)}</span>
                      </div>
                      <div className="card-header">
                        <span style={{ color: 'var(--text-muted)' }}>CDSL DP &amp; MTF Unpledge Charges</span>
                        <span className="mono">{inr(activeTrack.total_dp_inr, 2)}</span>
                      </div>
                      <div className="card-header">
                        <span style={{ color: 'var(--text-muted)' }}>Zerodha MTF Funded Interest (0.04%/night)</span>
                        <span className="mono">{inr(activeTrack.total_mtf_interest_inr, 2)}</span>
                      </div>
                      <div className="card-header" style={{ borderTop: '1px solid var(--border)', paddingTop: 10 }}>
                        <span style={{ fontWeight: 600 }}>Total Accrued Indian Income Tax</span>
                        <span className="mono warn" style={{ fontWeight: 700 }}>{inr(activeTrack.total_tax_accrued_inr, 2)}</span>
                      </div>
                    </div>
                  </div>
                </div>
              )}

              {/* VIEW 5: SYSTEM & KITE OPS */}
              {view === 'system' && (
                <div className="grid-2-eq">
                  <div className="card">
                    <div className="card-header">
                      <div className="card-title">Zerodha Kite Connect v3 (Read-Only Quotes)</div>
                      <span className={`pill ${data.kite.connected ? 'pill-shadow' : 'pill-warn'}`}>
                        {data.kite.connected ? 'CONNECTED' : 'EXPIRED'}
                      </span>
                    </div>
                    <p style={{ fontSize: 12.5, color: 'var(--text-muted)' }}>
                      Zerodha resets API tokens daily at 06:00 IST. Log in via Kite, copy the redirect URL, and paste it below.
                      Zero live order APIs exist in this platform.
                    </p>
                    {data.login_url && (
                      <a href={data.login_url} target="_blank" rel="noreferrer" className="btn btn-primary" style={{ textDecoration: 'none' }}>
                        <ExternalLink size={14} /> Open Zerodha Kite Login
                      </a>
                    )}
                    <form onSubmit={handleKiteToken} style={{ display: 'flex', gap: 8, marginTop: 4 }}>
                      <input
                        className="input"
                        placeholder="Paste redirect URL or request_token…"
                        value={tokenInput}
                        onChange={(e) => setTokenInput(e.target.value)}
                      />
                      <button className="btn btn-primary" type="submit">Connect</button>
                    </form>
                  </div>

                  <div className="card">
                    <div className="card-title">Operational Incident &amp; Audit Stream ({data.events.length})</div>
                    <div style={{ maxHeight: 280, overflowY: 'auto', display: 'flex', flexDirection: 'column', gap: 8 }}>
                      {data.events.length === 0 ? (
                        <div style={{ color: 'var(--text-dim)', padding: 12 }}>No operational incidents recorded.</div>
                      ) : (
                        data.events.slice(0, 25).map((ev, i) => (
                          <div key={i} style={{ background: 'var(--surface-2)', padding: '8px 10px', borderRadius: 8, fontSize: 12 }}>
                            <div className="card-header">
                              <span className="mono" style={{ fontWeight: 600 }}>{ev.event_type}</span>
                              <span className="mono" style={{ fontSize: 10.5, color: 'var(--text-dim)' }}>{ev.timestamp_utc}</span>
                            </div>
                          </div>
                        ))
                      )}
                    </div>
                  </div>
                </div>
              )}
            </>
          )}
        </main>
      </div>

      {/* Mobile Bottom Navigation */}
      <nav className="mobile-nav">
        {navItems.map((it) => (
          <button key={it.id} className={view === it.id ? 'active' : ''} onClick={() => setView(it.id)}>
            {it.icon}
            <span>{it.label.split(' ')[0]}</span>
          </button>
        ))}
      </nav>

      <CommandPalette
        open={cmdOpen}
        onClose={() => setCmdOpen(false)}
        onNavigate={setView}
        onTrack={setTrack}
        onSyncEod={handleSyncEod}
      />
    </div>
  );
};
