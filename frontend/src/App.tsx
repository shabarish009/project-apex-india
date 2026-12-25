import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Activity,
  Briefcase,
  Command,
  ExternalLink,
  FileCheck2,
  FlaskConical,
  Layers,
  LogOut,
  RefreshCw,
  Scale,
  Server,
  ShieldCheck,
} from 'lucide-react';
import type { ApiState, Holding, TrackKey, ViewKey } from './types';
import { EquityChart } from './components/EquityChart';
import { CommandPalette } from './components/CommandPalette';
import { PositionDrawer } from './components/PositionDrawer';
import { SessionTimeline } from './components/SessionTimeline';
import { Pod3Radar } from './components/Pod3Radar';
import { DualDematCockpit } from './components/DualDematCockpit';
import { NotificationSettingsCard } from './components/NotificationSettingsCard';

const inr = (v: number, digits = 0) =>
  '₹' + Number(v || 0).toLocaleString('en-IN', { minimumFractionDigits: digits, maximumFractionDigits: digits });

const pct = (v: number) => `${v >= 0 ? '+' : ''}${Number(v || 0).toFixed(2)}%`;

const humanRegime = (label?: string) => {
  if (!label) return 'Bootstrapping';
  if (label === 'RISK_ON_FULL') return 'Full Risk-On';
  if (label === 'HALF_DEFENSIVE') return 'Half Defensive';
  if (label.includes('BEAR')) return 'Bear Shield';
  return label.replace(/_/g, ' ');
};

const humanPod = (pod: string) => {
  if (pod === 'TREASURY_LIQUIDCASE') return 'LIQUID';
  if (pod === 'TREASURY_ARB_MF') return 'ARB MF';
  if (pod === 'POD1_LTCG') return 'LTCG-15';
  if (pod === 'POD4_GOLD' || pod === 'PASSIVE_GOLD') return 'GOLD';
  if (pod === 'PASSIVE_EQ') return 'PASSIVE';
  return pod;
};

const podBadgeClass = (pod: string) => {
  if (pod.includes('POD1') || pod.includes('PASSIVE_EQ')) return 'badge badge-pod1';
  if (pod.includes('POD2')) return 'badge badge-pod2';
  if (pod.includes('POD4') || pod.includes('GOLD')) return 'badge badge-pod4';
  if (pod.includes('LIQUID') || pod.includes('ARB')) return 'badge badge-liq';
  return 'badge';
};

export const App: React.FC = () => {
  const [data, setData] = useState<ApiState | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [appMode, setAppMode] = useState<'single' | 'dual'>(() => {
    try {
      return localStorage.getItem('maghawon_app_mode') === 'single' ? 'single' : 'dual';
    } catch {
      return 'dual';
    }
  });
  const handleModeChange = (m: 'single' | 'dual') => {
    setAppMode(m);
    try {
      localStorage.setItem('maghawon_app_mode', m);
    } catch {
      // ignore storage errors
    }
  };
  const [track, setTrack] = useState<TrackKey>('APEX_LTCG_15');
  const [clockNow, setClockNow] = useState(() => new Date());
  const [view, setView] = useState<ViewKey>('overview');
  const [cmdOpen, setCmdOpen] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [tokenInput, setTokenInput] = useState('');
  const [toast, setToast] = useState<string | null>(null);
  const [blotterFilter, setBlotterFilter] = useState('');
  const [portfolioTab, setPortfolioTab] = useState<'open' | 'closed'>('open');
  const [ledgerTab, setLedgerTab] = useState<'all' | 'cnc' | 'mtf'>('all');
  const [selectedHolding, setSelectedHolding] = useState<Holding | null>(null);
  const prevLtpsRef = useRef<Record<string, number>>({});
  const [tickMap, setTickMap] = useState<Record<string, 'up' | 'down'>>({});
  const [streamLive, setStreamLive] = useState(false);
  const [marketOpen, setMarketOpen] = useState(false);
  const [refreshNonce, setRefreshNonce] = useState(0);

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
      const j: ApiState = await r.json();
      const nextTicks: Record<string, 'up' | 'down'> = {};
      for (const tr of Object.values(j.tracks || {})) {
        for (const h of tr.holdings || []) {
          const prev = prevLtpsRef.current[h.symbol];
          if (prev !== undefined && h.ltp !== prev) {
            nextTicks[h.symbol] = h.ltp > prev ? 'up' : 'down';
          }
          prevLtpsRef.current[h.symbol] = h.ltp;
        }
      }
      if (Object.keys(nextTicks).length) {
        setTickMap(nextTicks);
        setTimeout(() => setTickMap({}), 1200);
      }
      setData(j);
      setErr(null);
    } catch (e) {
      setErr(String(e));
    }
  }, []);

  useEffect(() => {
    fetchState();
    const es = new EventSource('/api/stream');
    es.onopen = () => setStreamLive(true);
    es.onerror = () => setStreamLive(false);
    es.onmessage = (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        setMarketOpen(Boolean(msg.market_open));
        if (msg.tracks) {
          const nextTicks: Record<string, 'up' | 'down'> = {};
          for (const tr of Object.values(msg.tracks) as any[]) {
            for (const h of tr.holdings || []) {
              const prev = prevLtpsRef.current[h.symbol];
              if (prev !== undefined && h.ltp !== prev) {
                nextTicks[h.symbol] = h.ltp > prev ? 'up' : 'down';
              }
              prevLtpsRef.current[h.symbol] = h.ltp;
            }
          }
          if (Object.keys(nextTicks).length) {
            setTickMap(nextTicks);
            setTimeout(() => setTickMap({}), 1100);
          }
          setData((prev) => (prev ? { ...prev, kite: msg.kite || prev.kite, tracks: msg.tracks } : prev));
        }
      } catch {
        // ignore malformed heartbeat
      }
    };
    const id = setInterval(fetchState, 60_000);
    return () => {
      es.close();
      clearInterval(id);
    };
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
        setRefreshNonce((n) => n + 1);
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

  const [confirmLogout, setConfirmLogout] = useState(false);
  const [enrollingPasskey, setEnrollingPasskey] = useState(false);
  const [passkeys, setPasskeys] = useState<Array<{ id: string; label: string; created_utc: string }>>([]);
  const [confirmRevokeId, setConfirmRevokeId] = useState<string | null>(null);

  useEffect(() => {
    if (view !== 'system' || !data?.auth_enabled) return;
    fetch('/api/webauthn/passkeys')
      .then((r) => (r.ok ? r.json() : null))
      .then((j) => {
        if (j?.ok && Array.isArray(j.passkeys)) setPasskeys(j.passkeys);
      })
      .catch(() => {});
  }, [view, data?.auth_enabled]);

  const handleLogout = async () => {
    if (!confirmLogout) {
      setConfirmLogout(true);
      setTimeout(() => setConfirmLogout(false), 4000);
      return;
    }
    await fetch('/api/logout', { method: 'POST' });
    window.location.href = '/login';
  };

  const handleRevokePasskey = async (id: string) => {
    if (confirmRevokeId !== id) {
      setConfirmRevokeId(id);
      setTimeout(() => setConfirmRevokeId((cur) => (cur === id ? null : cur)), 4000);
      return;
    }
    setConfirmRevokeId(null);
    const r = await fetch('/api/webauthn/revoke', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ id }),
    });
    const j = await r.json();
    if (r.ok && j.ok) {
      setPasskeys(j.passkeys || []);
      showToast('Passkey revoked.');
    } else {
      showToast(j.error || 'Could not revoke Passkey.');
    }
  };

  const handleRegisterPasskey = async () => {
    if (!window.PublicKeyCredential) {
      showToast('Face ID / Passkey is not supported in this browser.');
      return;
    }
    setEnrollingPasskey(true);
    const b64uToBuf = (s: string) => {
      const pad = '='.repeat((4 - (s.length % 4)) % 4);
      const bin = atob((s + pad).replace(/-/g, '+').replace(/_/g, '/'));
      const u8 = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) u8[i] = bin.charCodeAt(i);
      return u8.buffer;
    };
    const bufToB64u = (buf: ArrayBuffer) => {
      const u8 = new Uint8Array(buf);
      let s = '';
      for (let i = 0; i < u8.length; i++) s += String.fromCharCode(u8[i]);
      return btoa(s).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
    };
    try {
      const r0 = await fetch('/api/webauthn/register/options', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: '{}',
      });
      const j0 = await r0.json();
      if (!r0.ok || !j0.ok || !j0.options) {
        showToast(j0.error || 'Could not start Passkey setup.');
        return;
      }
      const opts = j0.options;
      const cred = (await navigator.credentials.create({
        publicKey: {
          ...opts,
          challenge: b64uToBuf(opts.challenge),
          user: { ...opts.user, id: b64uToBuf(opts.user.id) },
          excludeCredentials: (opts.excludeCredentials || []).map((c: { id: string }) => ({
            type: 'public-key' as const,
            id: b64uToBuf(c.id),
          })),
        },
      })) as PublicKeyCredential | null;
      if (!cred) return;
      const resp = cred.response as AuthenticatorAttestationResponse;
      const spki = resp.getPublicKey?.();
      const authData = resp.getAuthenticatorData?.();
      const alg = resp.getPublicKeyAlgorithm?.() ?? -7;
      if (!spki || !authData) {
        showToast('Browser did not return Passkey public key.');
        return;
      }
      const deviceLabel = /iPhone|iPad/i.test(navigator.userAgent)
        ? 'iPhone Face ID'
        : /Macintosh/i.test(navigator.userAgent)
        ? 'Mac Touch ID'
        : 'Device Passkey';
      const r1 = await fetch('/api/webauthn/register/verify', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          id: cred.id,
          clientDataJSON: bufToB64u(resp.clientDataJSON),
          authenticatorData: bufToB64u(authData),
          publicKeySpki: bufToB64u(spki),
          alg,
          label: deviceLabel,
        }),
      });
      const j1 = await r1.json();
      if (r1.ok && j1.ok) {
        if (Array.isArray(j1.passkeys)) setPasskeys(j1.passkeys);
        showToast(`${deviceLabel} enabled! Next login is 1-tap.`);
      } else {
        showToast(j1.error || 'Passkey registration failed.');
      }
    } catch (e: unknown) {
      const name = (e as { name?: string })?.name;
      if (name !== 'NotAllowedError') showToast('Passkey setup cancelled or unavailable.');
    } finally {
      setEnrollingPasskey(false);
    }
  };

  const activeTrack = data?.tracks[track] ?? data?.tracks.V4_4POD;
  const otherTrack = data?.tracks[track === 'APEX_LTCG_15' ? 'PASSIVE_80_20' : track === 'V4_4POD' ? 'V3_FROZEN' : 'V4_4POD'];

  const trackBlotter = useMemo(() => (data?.blotter || []).filter((b) => b.track === track), [data, track]);
  const closedTrades = useMemo(() => trackBlotter.filter((b) => b.side.includes('SELL')), [trackBlotter]);
  const cncCount = useMemo(() => trackBlotter.filter((b) => !b.side.includes('MTF')).length, [trackBlotter]);
  const mtfCount = useMemo(() => trackBlotter.filter((b) => b.side.includes('MTF')).length, [trackBlotter]);

  const filteredLedger = useMemo(() => {
    const q = blotterFilter.trim().toLowerCase();
    return trackBlotter.filter((b) => {
      if (ledgerTab === 'cnc' && b.side.includes('MTF')) return false;
      if (ledgerTab === 'mtf' && !b.side.includes('MTF')) return false;
      if (!q) return true;
      return b.symbol.toLowerCase().includes(q) || b.side.toLowerCase().includes(q) || b.pod.toLowerCase().includes(q);
    });
  }, [trackBlotter, ledgerTab, blotterFilter]);

  const portfolioTabs: { id: ViewKey; label: string; mobileLabel: string; icon: React.ReactNode }[] = [
    { id: 'overview', label: 'Daily View', mobileLabel: 'Daily', icon: <Activity size={16} /> },
    { id: 'positions', label: 'Holdings', mobileLabel: 'Holdings', icon: <Layers size={16} /> },
    { id: 'blotter', label: 'Buyback History', mobileLabel: 'History', icon: <FileCheck2 size={16} /> },
    { id: 'tax', label: 'Tax & Rules', mobileLabel: 'Tax', icon: <Scale size={16} /> },
    { id: 'system', label: 'Kite & Ops', mobileLabel: 'Kite', icon: <Server size={16} /> },
  ];

  const labTabs: { id: ViewKey; label: string; mobileLabel: string; icon: React.ReactNode }[] = [
    { id: 'overview', label: 'Overview', mobileLabel: 'Overview', icon: <Activity size={16} /> },
    { id: 'positions', label: 'Holdings', mobileLabel: 'Holdings', icon: <Layers size={16} /> },
    { id: 'blotter', label: 'SHA-256 Ledger', mobileLabel: 'Ledger', icon: <FileCheck2 size={16} /> },
    { id: 'tax', label: 'Tax & Costs', mobileLabel: 'Tax', icon: <Scale size={16} /> },
    { id: 'system', label: 'Kite & Ops', mobileLabel: 'Kite', icon: <Server size={16} /> },
  ];

  const shadowTrackOptions: { id: TrackKey; label: string; sub: string; activeClass: string }[] = [
    { id: 'APEX_LTCG_15', label: 'LTCG-15', sub: '0× Quarterly · 1 Demat', activeClass: 'active-ltcg' },
    { id: 'V5A_CORE', label: 'V5A Only', sub: '0× Core · No Buybacks', activeClass: 'active-v5a' },
    { id: 'V4_4POD', label: 'V4 MTF', sub: '2.5× 4-Pod Control', activeClass: 'active-v4' },
    { id: 'V3_FROZEN', label: 'V3 Frozen', sub: '2.5× 3-Pod Control', activeClass: 'active-v3' },
    { id: 'PASSIVE_80_20', label: '80/20 Passive', sub: 'B&H Hurdle · 1 Demat', activeClass: 'active-pas' },
  ];

  const selectDynamic2D = () => {
    handleModeChange('dual');
    if (view === 'system') setView('overview');
  };

  const selectShadowTrack = (t: TrackKey) => {
    handleModeChange('single');
    setTrack(t);
    if (view === 'system') setView('overview');
  };

  const openKiteOps = () => {
    setView('system');
  };

  useEffect(() => {
    const tId = setInterval(() => setClockNow(new Date()), 30_000);
    return () => clearInterval(tId);
  }, []);

  const istNow = clockNow.toLocaleTimeString('en-IN', {
    timeZone: 'Asia/Kolkata',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  });

  const activeTrackMeta = shadowTrackOptions.find((o) => o.id === track);

  return (
    <div className="app-shell">
      {/* Desktop Sidebar: 6 Distinct Strategies + Always-Accessible Kite & Ops */}
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark">AX</div>
          <div>
            <div className="brand-title">APEX-INDIA</div>
            <div className="brand-sub">MaghaWon</div>
          </div>
        </div>

        <nav className="nav-list" aria-label="Strategies" style={{ overflowY: 'auto' }}>
          <div className="nav-section-label">PRIMARY STRATEGY</div>

          <button
            className={`workspace-btn ${appMode === 'dual' && view !== 'system' ? 'active' : ''}`}
            onClick={selectDynamic2D}
          >
            <div className="workspace-icon">
              <Briefcase size={16} />
            </div>
            <div className="workspace-meta">
              <span className="workspace-title">V5A + Buybacks</span>
              <span className="workspace-sub">Dynamic 2D · 2 Demats</span>
            </div>
          </button>

          <div className="nav-section-label" style={{ marginTop: 10 }}>SHADOW BENCHMARKS (1 DEMAT)</div>

          {shadowTrackOptions.map((opt) => (
            <button
              key={opt.id}
              className={`workspace-btn compact ${appMode === 'single' && track === opt.id && view !== 'system' ? 'active' : ''}`}
              onClick={() => selectShadowTrack(opt.id)}
            >
              <div className="workspace-icon small">
                <FlaskConical size={14} />
              </div>
              <div className="workspace-meta">
                <span className="workspace-title">{opt.label}</span>
                <span className="workspace-sub">{opt.sub}</span>
              </div>
            </button>
          ))}

          <div className="nav-section-label" style={{ marginTop: 10 }}>SYSTEM</div>

          <button
            className={`workspace-btn compact ${view === 'system' ? 'active' : ''}`}
            onClick={openKiteOps}
          >
            <div className="workspace-icon small">
              <Server size={14} />
            </div>
            <div className="workspace-meta">
              <span className="workspace-title">Kite &amp; Ops</span>
              <span className="workspace-sub">{data?.kite.connected ? 'Kite Connected' : 'Connect Zerodha Kite'}</span>
            </div>
          </button>
        </nav>

        <div className="sidebar-footer">
          <div className="pill pill-shadow" style={{ justifyContent: 'center' }}>
            <ShieldCheck size={13} />
            <span>PAPER SHADOW ONLY</span>
          </div>
          <div className="kpi-sub mono" style={{ justifyContent: 'space-between', padding: '0 4px', fontSize: 11 }}>
            <span>IST {istNow}</span>
            <span>{data?.last_bhavcopy_date || '—'}</span>
          </div>
          {data?.auth_enabled && (
            <button
              className={`btn ${confirmLogout ? 'btn-danger' : ''}`}
              onClick={handleLogout}
              style={{ width: '100%' }}
            >
              <LogOut size={14} /> {confirmLogout ? 'Tap again to Sign Out' : 'Sign Out'}
            </button>
          )}
        </div>
      </aside>

      {/* Main Column */}
      <div className="main-col">
        <header className="topbar">
          <div className="topbar-left">
            <div className="workspace-heading desktop-only-heading">
              <span style={{ fontWeight: 700, fontSize: 14.5 }}>
                {view === 'system'
                  ? 'Kite & Ops'
                  : appMode === 'dual'
                    ? 'V5A + Buybacks'
                    : activeTrackMeta?.label || track}
              </span>
              <span className={`pill ${appMode === 'dual' && view !== 'system' ? 'pill-cyan' : ''}`}>
                {view === 'system'
                  ? 'Zerodha & Alerts'
                  : appMode === 'dual'
                    ? 'Dynamic 2D · 2 Demats'
                    : 'Shadow · 1 Demat'}
              </span>
            </div>

            {/* Mobile 1-Tap 6-Strategy Strip */}
            <div className="mobile-strategy-strip" role="tablist" aria-label="Select Strategy">
              <button
                type="button"
                role="tab"
                aria-selected={appMode === 'dual' && view !== 'system'}
                className={appMode === 'dual' && view !== 'system' ? 'active-dual' : ''}
                onClick={selectDynamic2D}
              >
                V5A + Buybacks
              </button>
              {shadowTrackOptions.map((opt) => (
                <button
                  key={opt.id}
                  type="button"
                  role="tab"
                  aria-selected={appMode === 'single' && track === opt.id && view !== 'system'}
                  className={appMode === 'single' && track === opt.id && view !== 'system' ? opt.activeClass : ''}
                  onClick={() => selectShadowTrack(opt.id)}
                >
                  {opt.label}
                </button>
              ))}
            </div>
          </div>

          <div className="topbar-right">
            <button
              type="button"
              className={`pill ${data?.kite.connected ? 'pill-shadow' : 'pill-err'} kite-pill-btn`}
              onClick={openKiteOps}
              title="Open Zerodha Kite Connect & Ops"
            >
              <span className={`dot ${streamLive && marketOpen ? 'pulse-dot' : ''}`} />
              {data?.kite.connected
                ? `${marketOpen ? 'LIVE' : 'Kite'} · ${Math.round(data.kite.nifty50_ltp || 0).toLocaleString('en-IN')}`
                : 'Connect Kite'}
            </button>
            <button className="cmd-trigger" onClick={() => setCmdOpen(true)}>
              <Command size={13} />
              <span>Command</span>
              <span className="kbd">⌘K</span>
            </button>
            <button className="btn btn-primary" onClick={handleSyncEod} disabled={syncing} aria-label="EOD Sync">
              <RefreshCw size={13} className={syncing ? 'spin' : ''} />
              <span>{syncing ? 'Syncing' : 'Sync'}</span>
            </button>
          </div>
        </header>

        <main className="content">
          {toast && <div className="pill pill-cyan" style={{ alignSelf: 'flex-start', padding: '6px 12px' }}>{toast}</div>}
          {err && <div className="pill pill-err" style={{ alignSelf: 'flex-start', padding: '6px 12px' }}>Error: {err}</div>}

          {appMode === 'dual' && view !== 'system' ? (
            <>
              <div className="workspace-bar">
                <div className="sub-tabs" role="tablist" aria-label="Dynamic 2D sections">
                  {portfolioTabs.filter((t) => t.id !== 'system').map((t) => (
                    <button
                      key={t.id}
                      type="button"
                      role="tab"
                      aria-selected={view === t.id}
                      className={view === t.id ? 'active' : ''}
                      onClick={() => setView(t.id)}
                    >
                      {t.icon}
                      <span>{t.label}</span>
                    </button>
                  ))}
                </div>
              </div>

              <DualDematCockpit
                activeView={view}
                v5aBlotter={(data?.blotter || []).filter((b) => b.track === 'V5A_CORE')}
                navHistory={data?.nav_history || []}
                refreshNonce={refreshNonce}
                onSelectHolding={setSelectedHolding}
                onToast={showToast}
              />
            </>
          ) : !data || !activeTrack ? (
            <div className="card" style={{ padding: 40, textAlign: 'center', color: 'var(--text-muted)' }}>
              Loading virtual broker state…
            </div>
          ) : (
            <>
              {/* Single-Demat Strategy Sub-Tabs (hidden on Kite & Ops) */}
              {view !== 'system' && (
                <div className="workspace-bar">
                  <div className="sub-tabs" role="tablist" aria-label="Strategy sections">
                    {labTabs.filter((t) => t.id !== 'system').map((t) => (
                      <button
                        key={t.id}
                        type="button"
                        role="tab"
                        aria-selected={view === t.id}
                        className={view === t.id ? 'active' : ''}
                        onClick={() => setView(t.id)}
                      >
                        {t.icon}
                        <span>{t.label}</span>
                      </button>
                    ))}
                  </div>
                </div>
              )}
              {/* VIEW 1: OVERVIEW */}
              {view === 'overview' && (
                <>
                  {/* Full-Width Hero NAV Card */}
                  <section className="hero-card">
                    <div className="hero-top">
                      <div>
                        <div className="card-title">
                          {track === 'APEX_LTCG_15'
                            ? '#1 APEX-LTCG-15 · Quarterly 0× LTCG Core'
                            : track === 'V5A_CORE'
                              ? '#2 V5A Core · Low-DD 0× Arbitrage Core'
                              : track === 'PASSIVE_80_20'
                                ? 'Passive 80/20 · JUNIORBEES + GOLDBEES B&H'
                                : track === 'V4_4POD'
                                  ? 'Unified V4 · 4-Pod MTF Control'
                                  : 'Frozen V3 · 3-Pod Control'}
                        </div>
                        <div className="hero-nav" style={{ marginTop: 6 }}>{inr(activeTrack.nav_inr, 2)}</div>
                        <div className="kpi-sub mono" style={{ marginTop: 6 }}>
                          <span className={`pill ${activeTrack.total_pnl_inr >= 0 ? 'pill-shadow' : 'pill-err'}`}>
                            {activeTrack.total_pnl_inr >= 0 ? '+' : ''}
                            {inr(activeTrack.total_pnl_inr, 2)} ({pct(activeTrack.total_return_pct)})
                          </span>
                          <span style={{ fontSize: 11.5 }}>
                            {otherTrack
                              ? `${otherTrack.track_id === 'PASSIVE_80_20' ? '80/20' : otherTrack.track_id === 'V4_4POD' ? 'V4' : 'V3'}: ${inr(otherTrack.nav_inr)}`
                              : ''}
                          </span>
                        </div>
                      </div>
                      <span className="pill pill-cyan">
                        {track === 'APEX_LTCG_15'
                          ? 'Quarterly 0× LTCG'
                          : track === 'PASSIVE_80_20'
                            ? 'Buy & Hold Hurdle'
                            : humanRegime(activeTrack.regime?.label)}
                      </span>
                    </div>

                    <div className="hero-metrics">
                      <div className="metric-box">
                        <div className="metric-label">Core Invested</div>
                        <div className="metric-val">{inr(activeTrack.core_invested_inr)}</div>
                        <div className={`metric-sub mono ${activeTrack.unrealised_pnl_inr >= 0 ? 'pos' : 'neg'}`}>
                          P&amp;L: {activeTrack.unrealised_pnl_inr >= 0 ? '+' : ''}{inr(activeTrack.unrealised_pnl_inr, 2)}
                        </div>
                      </div>
                      <div className="metric-box">
                        <div className="metric-label">Settled Free Cash</div>
                        <div className="metric-val">{inr(activeTrack.free_cash_inr)}</div>
                        <div className="metric-sub mono">Unsettled: {inr(activeTrack.unsettled_cash_inr)}</div>
                      </div>
                      <div className="metric-box">
                        <div className="metric-label">Leverage &amp; MTF</div>
                        <div className="metric-val">{activeTrack.combined_leverage.toFixed(2)}×</div>
                        <div className="metric-sub mono">Blocked: {inr(activeTrack.blocked_mtf_margin_inr)}</div>
                      </div>
                      <div className="metric-box">
                        <div className="metric-label">Tax &amp; Fees</div>
                        <div className="metric-val">{inr(activeTrack.total_tax_accrued_inr)}</div>
                        <div className="metric-sub mono">Fees: {inr(activeTrack.total_charges_inr + activeTrack.total_dp_inr, 2)}</div>
                      </div>
                    </div>
                  </section>

                  <div className="grid-2">
                    <EquityChart history={data.nav_history} track={track} />

                    <div className="card">
                      <div className="card-header">
                        <div className="card-title">
                          {track === 'APEX_LTCG_15'
                            ? 'LTCG Tax Shield & Rules'
                            : track === 'PASSIVE_80_20'
                              ? 'Passive 80/20 Hurdle'
                              : 'Regime & Crash Shield'}
                        </div>
                        <span className="pill pill-shadow" style={{ fontSize: 10.5 }}>PAPER ONLY</span>
                      </div>
                      {track === 'APEX_LTCG_15' ? (
                        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
                          <div className="metric-box">
                            <div className="metric-label">Rebalance Cadence</div>
                            <div className="metric-val pos">Quarterly (4×/yr)</div>
                          </div>
                          <div className="metric-box">
                            <div className="metric-label">Winner Lock</div>
                            <div className="metric-val">366d (0 STCG)</div>
                          </div>
                          <div className="metric-box">
                            <div className="metric-label">Target Allocation</div>
                            <div className="metric-val">80% Eq / 20% Gold</div>
                          </div>
                          <div className="metric-box">
                            <div className="metric-label">Total Invested</div>
                            <div className="metric-val">
                              {((activeTrack.core_invested_inr / Math.max(activeTrack.nav_inr, 1)) * 100).toFixed(1)}%
                            </div>
                          </div>
                        </div>
                      ) : track === 'PASSIVE_80_20' ? (
                        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
                          <div className="metric-box">
                            <div className="metric-label">Equity Sleeve</div>
                            <div className="metric-val">80% JUNIORBEES</div>
                          </div>
                          <div className="metric-box">
                            <div className="metric-label">Gold Hedge</div>
                            <div className="metric-val">20% GOLDBEES</div>
                          </div>
                          <div className="metric-box">
                            <div className="metric-label">Annual Turnover</div>
                            <div className="metric-val pos">0% Buy &amp; Hold</div>
                          </div>
                          <div className="metric-box">
                            <div className="metric-label">Total Invested</div>
                            <div className="metric-val">
                              {((activeTrack.core_invested_inr / Math.max(activeTrack.nav_inr, 1)) * 100).toFixed(1)}%
                            </div>
                          </div>
                        </div>
                      ) : (
                        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
                          <div className="metric-box">
                            <div className="metric-label">Nifty &gt; 200 DMA</div>
                            <div className={`metric-val ${activeTrack.regime?.nifty_above_200dma ? 'pos' : 'neg'}`}>
                              {activeTrack.regime?.nifty_above_200dma ? 'Bullish' : 'Bearish'}
                            </div>
                          </div>
                          <div className="metric-box">
                            <div className="metric-label">Ex-Top30 Breadth</div>
                            <div className="metric-val">{activeTrack.regime?.ex_top30_breadth_pct ?? '—'}%</div>
                          </div>
                          <div className="metric-box">
                            <div className="metric-label">
                              {track === 'V5A_CORE'
                                ? 'Idle Treasury'
                                : track === 'V4_4POD'
                                  ? 'Pod 4 Gold'
                                  : 'Pod 2 SIP (30%)'}
                            </div>
                            <div className={`metric-val ${track === 'V4_4POD' ? (activeTrack.pod4_gold_active ? 'pos' : 'warn') : 'mono'}`}>
                              {track === 'V5A_CORE'
                                ? activeTrack.holdings.some((h) => h.symbol === 'ARB_FUND_V5')
                                  ? 'Arb MF (6.85%)'
                                  : 'Free Cash'
                                : track === 'V4_4POD'
                                  ? activeTrack.pod4_gold_active
                                    ? 'Active'
                                    : activeTrack.holdings.some((h) => h.pod === 'TREASURY_LIQUIDCASE')
                                      ? 'Liquidcase'
                                      : 'Free Cash'
                                  : activeTrack.holdings.some((h) => h.pod === 'POD2') ? 'Active' : 'Free Cash'}
                            </div>
                          </div>
                          <div className="metric-box">
                            <div className="metric-label">Total Invested</div>
                            <div className="metric-val">
                              {((activeTrack.core_invested_inr / Math.max(activeTrack.nav_inr, 1)) * 100).toFixed(1)}%
                            </div>
                          </div>
                        </div>
                      )}

                      <div>
                        <div className="bar-track">
                          <div className="bar-seg" style={{ width: `${(activeTrack.core_invested_inr / Math.max(activeTrack.nav_inr, 1)) * 100}%`, background: 'var(--cyan)' }} />
                          <div className="bar-seg" style={{ width: `${(activeTrack.blocked_mtf_margin_inr / Math.max(activeTrack.nav_inr, 1)) * 100}%`, background: 'var(--amber)' }} />
                          <div className="bar-seg" style={{ width: `${(activeTrack.free_cash_inr / Math.max(activeTrack.nav_inr, 1)) * 100}%`, background: 'var(--emerald)' }} />
                        </div>
                        <div className="kpi-sub mono" style={{ fontSize: 11, marginTop: 6 }}>
                          <span style={{ color: 'var(--cyan)' }}>● Invested</span>
                          <span style={{ color: 'var(--amber)' }}>● MTF Margin</span>
                          <span style={{ color: 'var(--emerald)' }}>● Free Cash</span>
                        </div>
                      </div>
                    </div>
                  </div>
                  <SessionTimeline />

                  {(track === 'V4_4POD' || track === 'V3_FROZEN') && (
                    <Pod3Radar
                      freeCashInr={activeTrack.free_cash_inr}
                      navInr={activeTrack.nav_inr}
                      marketOpen={marketOpen}
                      pod3NotionalInr={activeTrack.pod3_overnight_notional_inr}
                    />
                  )}

                  {/* 6-Strategy Shadow Arena */}
                  <div className="card">
                    <div className="card-header">
                      <div className="card-title">Strategy Arena · All 6 Parallel Tracks</div>
                      {(() => {
                        const hurdle = data.tracks.PASSIVE_80_20 ?? data.tracks.V3_FROZEN;
                        const spread = activeTrack.nav_inr - hurdle.nav_inr;
                        const hLabel = data.tracks.PASSIVE_80_20 ? '80/20' : 'V3';
                        return (
                          <span className={`pill ${spread >= 0 ? 'pill-cyan' : 'pill-warn'}`}>
                            vs {hLabel}: {spread >= 0 ? '+' : ''}
                            {inr(spread, 2)}
                          </span>
                        );
                      })()}
                    </div>
                    <div className="arena-grid">
                      {data.dual_demat_summary && (
                        <div
                          className="metric-box"
                          style={{ cursor: 'pointer', borderColor: 'rgba(214, 179, 106, 0.35)' }}
                          onClick={selectDynamic2D}
                        >
                          <div className="m-row">
                            <span className="badge badge-pod2">V5A + BUYBACKS</span>
                            <span className={`mono ${data.dual_demat_summary.total_return_pct >= 0 ? 'pos' : 'neg'}`} style={{ fontWeight: 700 }}>
                              {pct(data.dual_demat_summary.total_return_pct)}
                            </span>
                          </div>
                          <div className="metric-val" style={{ marginTop: 6 }}>{inr(data.dual_demat_summary.total_nav_inr, 2)}</div>
                          <div className="metric-sub mono">
                            2 Demats · {data.dual_demat_summary.active_deals_count} Open Deals
                          </div>
                        </div>
                      )}
                      {(
                        [
                          ['APEX_LTCG_15', 'LTCG-15 · 0×', 'badge-liq'],
                          ['V5A_CORE', 'V5A ONLY · 0×', 'badge-pod1'],
                          ['V4_4POD', 'V4 · 4-POD MTF', 'badge-pod2'],
                          ['V3_FROZEN', 'V3 · CONTROL', 'badge-pod2'],
                          ['PASSIVE_80_20', '80/20 · PASSIVE', 'badge-pod4'],
                        ] as const
                      )
                        .filter(([k]) => Boolean(data.tracks[k]))
                        .map(([k, label, badgeCls]) => {
                          const tr = data.tracks[k]!;
                          return (
                            <div
                              key={k}
                              className="metric-box"
                              style={{ cursor: 'pointer', borderColor: track === k ? 'var(--gold)' : undefined }}
                              onClick={() => selectShadowTrack(k)}
                            >
                              <div className="m-row">
                                <span className={`badge ${badgeCls}`}>{label}</span>
                                <span className={`mono ${tr.total_return_pct >= 0 ? 'pos' : 'neg'}`} style={{ fontWeight: 700 }}>
                                  {pct(tr.total_return_pct)}
                                </span>
                              </div>
                              <div className="metric-val" style={{ marginTop: 6 }}>{inr(tr.nav_inr, 2)}</div>
                              <div className="metric-sub mono">
                                Lev {tr.combined_leverage.toFixed(2)}× · Tax {inr(tr.total_tax_accrued_inr)}
                              </div>
                            </div>
                          );
                        })}
                    </div>
                  </div>
                </>
              )}

              {/* VIEW 2: PORTFOLIO (OPEN POSITIONS + CLOSED TRADES) */}
              {view === 'positions' && (
                <div className="card">
                  <div className="card-header">
                    <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                      <div className="card-title">Portfolio</div>
                      <div className="track-switch">
                        <button className={portfolioTab === 'open' ? 'active-v4' : ''} onClick={() => setPortfolioTab('open')}>
                          Open ({activeTrack.holdings.length})
                        </button>
                        <button className={portfolioTab === 'closed' ? 'active-v3' : ''} onClick={() => setPortfolioTab('closed')}>
                          Closed ({closedTrades.length})
                        </button>
                      </div>
                    </div>
                    <span className={`mono ${activeTrack.unrealised_pnl_inr >= 0 ? 'pos' : 'neg'}`} style={{ fontSize: 12.5, fontWeight: 600 }}>
                      Unrealised: {activeTrack.unrealised_pnl_inr >= 0 ? '+' : ''}{inr(activeTrack.unrealised_pnl_inr, 2)}
                    </span>
                  </div>

                  {portfolioTab === 'open' ? (
                    <>
                      {activeTrack.pod3_overnight_notional_inr > 0 && (
                        <div className="metric-box" style={{ borderColor: 'rgba(245, 158, 11, 0.4)', background: 'rgba(245, 158, 11, 0.07)' }}>
                          <div className="m-row">
                            <span className="badge badge-pod4">POD 3 OVERNIGHT MTF ACTIVE</span>
                            <span className={`mono ${activeTrack.pod3_unrealised_pnl_inr >= 0 ? 'pos' : 'neg'}`} style={{ fontWeight: 700 }}>
                              {activeTrack.pod3_unrealised_pnl_inr >= 0 ? '+' : ''}{inr(activeTrack.pod3_unrealised_pnl_inr, 2)}
                            </span>
                          </div>
                          <div className="metric-sub mono" style={{ marginTop: 4 }}>
                            Notional {inr(activeTrack.pod3_overnight_notional_inr)} · Blocked Margin {inr(activeTrack.blocked_mtf_margin_inr)} · Scheduled Exit 09:20 IST
                          </div>
                        </div>
                      )}

                      <div className="desktop-table">
                        <table>
                          <thead>
                            <tr>
                              <th>Symbol</th>
                              <th>Pod</th>
                              <th className="num">Qty</th>
                              <th className="num">Avg</th>
                              <th className="num">LTP</th>
                              <th className="num">Value</th>
                              <th className="num">P&amp;L</th>
                              <th className="num">Days</th>
                            </tr>
                          </thead>
                          <tbody>
                            {activeTrack.holdings.map((h) => (
                              <tr key={h.symbol} onClick={() => setSelectedHolding(h)} style={{ cursor: 'pointer' }}>
                                <td className="mono" style={{ fontWeight: 700 }}>{h.symbol}</td>
                                <td><span className={podBadgeClass(h.pod)}>{humanPod(h.pod)}</span></td>
                                <td className="num">{h.qty}</td>
                                <td className="num">{inr(h.avg_price, 2)}</td>
                                <td className={`num ${tickMap[h.symbol] ? `tick-${tickMap[h.symbol]}` : ''}`}>{inr(h.ltp, 2)}</td>
                                <td className="num">{inr(h.value_inr, 2)}</td>
                                <td className={`num ${h.pnl_inr >= 0 ? 'pos' : 'neg'}`}>
                                  {h.pnl_inr >= 0 ? '+' : ''}{inr(h.pnl_inr, 2)} ({pct(h.pnl_pct)})
                                </td>
                                <td className="num">{h.holding_days}d</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>

                      <div className="mobile-cards">
                        {activeTrack.holdings.map((h) => (
                          <div key={h.symbol} className="m-card" onClick={() => setSelectedHolding(h)} style={{ cursor: 'pointer' }}>
                            <div className="m-row">
                              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                                <span className="mono" style={{ fontWeight: 700, fontSize: 14 }}>{h.symbol}</span>
                                <span className={podBadgeClass(h.pod)}>{humanPod(h.pod)}</span>
                              </div>
                              <span className={`mono ${h.pnl_inr >= 0 ? 'pos' : 'neg'}`} style={{ fontWeight: 700, fontSize: 13 }}>
                                {h.pnl_inr >= 0 ? '+' : ''}{inr(h.pnl_inr, 2)} ({pct(h.pnl_pct)})
                              </span>
                            </div>
                            <div className="m-row mono" style={{ fontSize: 11.5, color: 'var(--text-muted)' }}>
                              <span>{h.qty} sh · Avg {inr(h.avg_price, 2)}</span>
                              <span className={tickMap[h.symbol] ? `tick-${tickMap[h.symbol]}` : ''}>LTP {inr(h.ltp, 2)} · {inr(h.value_inr)}</span>
                            </div>
                          </div>
                        ))}
                      </div>
                    </>
                  ) : closedTrades.length === 0 ? (
                    <div style={{ padding: 24, textAlign: 'center', color: 'var(--text-dim)', fontSize: 13 }}>
                      No closed trades yet. Completed exits and realised P&amp;L will appear here.
                    </div>
                  ) : (
                    <>
                      <div className="desktop-table">
                        <table>
                          <thead>
                            <tr>
                              <th>Exit Date</th>
                              <th>Symbol</th>
                              <th>Pod</th>
                              <th className="num">Qty</th>
                              <th className="num">Exit Price</th>
                              <th className="num">Fees+DP</th>
                              <th className="num">Realised P&amp;L</th>
                            </tr>
                          </thead>
                          <tbody>
                            {closedTrades.map((b) => (
                              <tr key={b.entry_hash}>
                                <td className="mono">{b.trade_date}</td>
                                <td className="mono" style={{ fontWeight: 700 }}>{b.symbol}</td>
                                <td><span className={podBadgeClass(b.pod)}>{b.pod}</span></td>
                                <td className="num">{b.qty}</td>
                                <td className="num">{inr(b.fill_price_inr, 2)}</td>
                                <td className="num">{inr(b.charges_inr + b.dp_inr, 2)}</td>
                                <td className={`num ${b.realised_pnl_inr >= 0 ? 'pos' : 'neg'}`} style={{ fontWeight: 700 }}>
                                  {b.realised_pnl_inr >= 0 ? '+' : ''}{inr(b.realised_pnl_inr, 2)}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>

                      <div className="mobile-cards">
                        {closedTrades.map((b) => (
                          <div key={b.entry_hash} className="m-card">
                            <div className="m-row">
                              <div style={{ display: 'flex', alignItems: 'center', gap: 7 }}>
                                <span className="mono" style={{ fontWeight: 700 }}>{b.symbol}</span>
                                <span className={podBadgeClass(b.pod)}>{b.pod}</span>
                              </div>
                              <span className={`mono ${b.realised_pnl_inr >= 0 ? 'pos' : 'neg'}`} style={{ fontWeight: 700, fontSize: 13 }}>
                                {b.realised_pnl_inr >= 0 ? '+' : ''}{inr(b.realised_pnl_inr, 2)}
                              </span>
                            </div>
                            <div className="m-row mono" style={{ fontSize: 11.5, color: 'var(--text-muted)' }}>
                              <span>{b.trade_date} · {b.qty} @ {inr(b.fill_price_inr, 2)}</span>
                              <span>Fees {inr(b.charges_inr + b.dp_inr, 2)}</span>
                            </div>
                          </div>
                        ))}
                      </div>
                    </>
                  )}
                </div>
              )}

              {/* VIEW 3: SHA-256 EXECUTION LEDGER */}
              {view === 'blotter' && (
                <div className="card">
                  <div className="card-header">
                    <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                      <div className="card-title">SHA-256 Execution Ledger</div>
                      <div className="track-switch">
                        <button className={ledgerTab === 'all' ? 'active-v4' : ''} onClick={() => setLedgerTab('all')}>
                          All ({trackBlotter.length})
                        </button>
                        <button className={ledgerTab === 'cnc' ? 'active-v4' : ''} onClick={() => setLedgerTab('cnc')}>
                          Core CNC ({cncCount})
                        </button>
                        <button className={ledgerTab === 'mtf' ? 'active-v3' : ''} onClick={() => setLedgerTab('mtf')}>
                          Pod 3 MTF ({mtfCount})
                        </button>
                      </div>
                    </div>
                    <div style={{ width: 'min(220px, 100%)' }}>
                      <input className="input" placeholder="Search symbol or pod…" value={blotterFilter} onChange={(e) => setBlotterFilter(e.target.value)} />
                    </div>
                  </div>

                  <div className="desktop-table">
                    <table>
                      <thead>
                        <tr>
                          <th>Date</th>
                          <th>Side</th>
                          <th>Symbol</th>
                          <th>Pod</th>
                          <th className="num">Qty</th>
                          <th className="num">Price</th>
                          <th className="num">Fees</th>
                          <th className="num">Realised P&amp;L</th>
                          <th>SHA-256 Hash</th>
                        </tr>
                      </thead>
                      <tbody>
                        {filteredLedger.map((b) => (
                          <tr key={b.entry_hash}>
                            <td className="mono">{b.trade_date}</td>
                            <td><span className={`badge ${b.side.includes('BUY') ? 'badge-liq' : 'badge-pod4'}`}>{b.side}</span></td>
                            <td className="mono" style={{ fontWeight: 700 }}>{b.symbol}</td>
                            <td><span className={podBadgeClass(b.pod)}>{b.pod}</span></td>
                            <td className="num">{b.qty}</td>
                            <td className="num">{inr(b.fill_price_inr, 2)}</td>
                            <td className="num">{inr(b.charges_inr + b.dp_inr, 2)}</td>
                            <td className={`num ${b.realised_pnl_inr > 0 ? 'pos' : b.realised_pnl_inr < 0 ? 'neg' : ''}`}>
                              {b.side.includes('SELL') ? `${b.realised_pnl_inr >= 0 ? '+' : ''}${inr(b.realised_pnl_inr, 2)}` : '—'}
                            </td>
                            <td className="mono" style={{ color: 'var(--text-dim)', fontSize: 11 }}>{b.entry_hash.slice(0, 10)}…</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>

                  <div className="mobile-cards">
                    {filteredLedger.map((b) => (
                      <div key={b.entry_hash} className="m-card">
                        <div className="m-row">
                          <div style={{ display: 'flex', alignItems: 'center', gap: 7 }}>
                            <span className={`badge ${b.side.includes('BUY') ? 'badge-liq' : 'badge-pod4'}`}>{b.side}</span>
                            <span className="mono" style={{ fontWeight: 700 }}>{b.symbol}</span>
                          </div>
                          <span className="mono" style={{ fontSize: 12 }}>{b.trade_date}</span>
                        </div>
                        <div className="m-row mono" style={{ fontSize: 11.5, color: 'var(--text-muted)' }}>
                          <span>{b.qty} @ {inr(b.fill_price_inr, 2)}</span>
                          <span>Fees {inr(b.charges_inr + b.dp_inr, 2)}</span>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* VIEW 4: TAX & COSTS */}
              {view === 'tax' && (
                <div className="grid-2-eq">
                  <div className="card">
                    <div className="card-title">Indian FIFO Tax Schedule</div>
                    {activeTrack.tax_schedule.length === 0 ? (
                      <div style={{ padding: 18, color: 'var(--text-dim)', fontSize: 13 }}>No realised sales this Financial Year yet.</div>
                    ) : (
                      <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                        {activeTrack.tax_schedule.map((t) => (
                          <div key={t.fy} className="metric-box">
                            <div className="m-row">
                              <span className="mono" style={{ fontWeight: 700 }}>{t.fy}</span>
                              <span className="mono warn" style={{ fontWeight: 700 }}>Tax: {inr(t.total_tax_inr, 2)}</span>
                            </div>
                            <div className="m-row mono" style={{ fontSize: 11.5, color: 'var(--text-muted)', marginTop: 4 }}>
                              <span>STCG: {inr(t.gross_stcg_inr)}</span>
                              <span>LTCG: {inr(t.gross_ltcg_inr)}</span>
                              <span>50AA: {inr(t.gross_slab_inr)}</span>
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>

                  <div className="card">
                    <div className="card-title">Cumulative Friction &amp; Charges</div>
                    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                      <div className="m-row"><span style={{ color: 'var(--text-muted)' }}>Brokerage, STT, Stamp &amp; GST</span><span className="mono">{inr(activeTrack.total_charges_inr, 2)}</span></div>
                      <div className="m-row"><span style={{ color: 'var(--text-muted)' }}>CDSL DP &amp; MTF Unpledge</span><span className="mono">{inr(activeTrack.total_dp_inr, 2)}</span></div>
                      <div className="m-row"><span style={{ color: 'var(--text-muted)' }}>MTF Funded Interest</span><span className="mono">{inr(activeTrack.total_mtf_interest_inr, 2)}</span></div>
                      <div className="m-row" style={{ borderTop: '1px solid var(--border)', paddingTop: 10 }}>
                        <span style={{ fontWeight: 600 }}>Accrued Income Tax</span>
                        <span className="mono warn" style={{ fontWeight: 700 }}>{inr(activeTrack.total_tax_accrued_inr, 2)}</span>
                      </div>
                      <div className="m-row">
                        <span style={{ color: 'var(--text-muted)' }}>FY Tax Debited from Cash</span>
                        <span className="mono">{inr(activeTrack.total_tax_paid_inr || 0, 2)}</span>
                      </div>
                    </div>
                  </div>
                </div>
              )}

              {/* VIEW 5: KITE & OPS */}
              {view === 'system' && (
                <>
                <div className="grid-2-eq">
                  <div className="card">
                    <div className="card-header">
                      <div className="card-title">Zerodha Kite Connect (Read-Only)</div>
                      <span className={`pill ${data.kite.connected ? 'pill-shadow' : 'pill-err'}`}>
                        {data.kite.connected ? 'Connected' : 'Expired'}
                      </span>
                    </div>
                    <p style={{ fontSize: 12.5, color: 'var(--text-muted)' }}>
                      Tokens reset daily at 06:00 IST. Tap below to log in, then paste the redirect URL. Zero live order APIs exist.
                    </p>
                    {data.login_url && (
                      <a href={data.login_url} target="_blank" rel="noreferrer" className="btn btn-primary" style={{ textDecoration: 'none' }}>
                        <ExternalLink size={14} /> Open Zerodha Kite Login
                      </a>
                    )}
                    <form onSubmit={handleKiteToken} style={{ display: 'flex', gap: 8 }}>
                      <input className="input" placeholder="Paste redirect URL or token…" value={tokenInput} onChange={(e) => setTokenInput(e.target.value)} />
                      <button className="btn btn-primary" type="submit">Connect</button>
                    </form>
                  </div>

                  <div className="card">
                    <div className="card-title">Operational Events ({data.events.length})</div>
                    <div style={{ maxHeight: 260, overflowY: 'auto', display: 'flex', flexDirection: 'column', gap: 8 }}>
                      {data.events.length === 0 ? (
                        <div style={{ color: 'var(--text-dim)', fontSize: 13 }}>No incidents recorded.</div>
                      ) : (
                        data.events.slice(0, 20).map((ev, i) => (
                          <div key={i} className="metric-box">
                            <div className="m-row">
                              <span className="mono" style={{ fontWeight: 600, fontSize: 11.5 }}>{ev.event_type}</span>
                              <span className="mono" style={{ fontSize: 10, color: 'var(--text-dim)' }}>{ev.timestamp_utc.slice(0, 16)}</span>
                            </div>
                          </div>
                        ))
                      )}
                    </div>
                  </div>
                </div>

                <NotificationSettingsCard onToast={showToast} />

                {data.auth_enabled && (
                  <div className="card">
                    <div className="card-header">
                      <div className="card-title">Device &amp; Session</div>
                      <span className="pill pill-shadow">
                        <ShieldCheck size={12} /> {passkeys.length > 0 ? `Passkey Active (${passkeys.length})` : 'PAPER SHADOW'}
                      </span>
                    </div>
                    <div className="m-row mono" style={{ fontSize: 11.5, color: 'var(--text-muted)' }}>
                      <span>IST {istNow}</span>
                      <span>Bhavcopy: {data.last_bhavcopy_date || '—'}</span>
                    </div>
                    {passkeys.length > 0 && (
                      <div style={{ display: 'flex', flexDirection: 'column', gap: 6, marginTop: 4 }}>
                        {passkeys.map((pk) => (
                          <div key={pk.id} className="metric-box" style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                            <div>
                              <div style={{ fontSize: 12.5, fontWeight: 600 }}>{pk.label}</div>
                              <div className="mono" style={{ fontSize: 10.5, color: 'var(--text-dim)' }}>
                                Added {pk.created_utc ? pk.created_utc.slice(0, 10) : '—'}
                              </div>
                            </div>
                            <button
                              className={`btn ${confirmRevokeId === pk.id ? 'btn-danger' : ''}`}
                              style={{ padding: '6px 10px', fontSize: 11.5 }}
                              onClick={() => handleRevokePasskey(pk.id)}
                            >
                              {confirmRevokeId === pk.id ? 'Confirm Revoke' : 'Revoke'}
                            </button>
                          </div>
                        ))}
                      </div>
                    )}
                    <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', marginTop: 6 }}>
                      <button
                        className="btn btn-primary"
                        onClick={handleRegisterPasskey}
                        disabled={enrollingPasskey}
                        style={{ flex: 1, minHeight: 44, justifyContent: 'center' }}
                      >
                        <ShieldCheck size={15} />{' '}
                        {enrollingPasskey
                          ? 'Waiting for biometrics…'
                          : passkeys.length > 0
                          ? 'Add Another Passkey'
                          : /iPhone|iPad/i.test(navigator.userAgent)
                          ? 'Enable 1-Tap Face ID'
                          : /Macintosh/i.test(navigator.userAgent)
                          ? 'Enable 1-Tap Touch ID'
                          : 'Enable 1-Tap Passkey'}
                      </button>
                      <button
                        className={`btn mobile-only-btn ${confirmLogout ? 'btn-danger' : ''}`}
                        onClick={handleLogout}
                        style={{ flex: 1, minHeight: 44, justifyContent: 'center' }}
                      >
                        <LogOut size={15} /> {confirmLogout ? 'Tap again to Sign Out' : 'Sign Out'}
                      </button>
                    </div>
                  </div>
                )}
                </>
              )}
            </>
          )}
        </main>
      </div>

      {/* Mobile Bottom Nav */}
      <nav
        className="mobile-nav"
        style={{ gridTemplateColumns: `repeat(${appMode === 'dual' ? portfolioTabs.length : labTabs.length}, minmax(0, 1fr))` }}
      >
        {(appMode === 'dual' ? portfolioTabs : labTabs).map((it) => (
          <button
            key={it.id}
            className={view === it.id ? 'active' : ''}
            onClick={() => setView(it.id)}
          >
            {it.icon}
            <span>{it.mobileLabel}</span>
          </button>
        ))}
      </nav>

      <CommandPalette
        open={cmdOpen}
        onClose={() => setCmdOpen(false)}
        onNavigate={(v) => setView(v)}
        onTrack={(t) => {
          handleModeChange('single');
          setTrack(t);
          if (view === 'system') setView('overview');
        }}
        onMode={(m) => {
          handleModeChange(m);
          if (view === 'system') setView('overview');
        }}
        onSyncEod={handleSyncEod}
      />

      <PositionDrawer
        holding={selectedHolding}
        navInr={(appMode === 'dual' ? data?.tracks.V5A_CORE?.nav_inr : activeTrack?.nav_inr) || 0}
        blotter={(data?.blotter || []).filter((b) => b.track === (appMode === 'dual' ? 'V5A_CORE' : track))}
        onClose={() => setSelectedHolding(null)}
      />
    </div>
  );
};
