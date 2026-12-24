import React, { useCallback, useEffect, useState } from 'react';
import { AlertTriangle, ArrowRightLeft, Calculator, CheckCircle2, Layers, Plus, RefreshCw, ShieldCheck } from 'lucide-react';
import type { BlotterEntry, Holding } from '../types';

interface DualBlotterEntry {
  timestamp_utc: string;
  action: string;
  deal_id: string;
  symbol: string;
  deal_type?: string;
  qty?: number;
  price_inr?: number;
  amount_inr?: number;
  accepted_qty?: number;
  unaccepted_qty?: number;
  net_post_tax_pnl_inr?: number;
  tax_inr?: number;
  returned_to_demat1_inr?: number;
  entry_hash: string;
}

interface PanCheck {
  symbol: string;
  demat1_overlap_inr: number;
  pan_overlap_detected: boolean;
  max_safe_cap_inr: number;
  max_safe_qty: number;
  max_safe_deploy_inr: number;
  t2_redeem_by: string | null;
  fy_boundary_warning: boolean;
}

interface DualDeal {
  deal_id: string;
  symbol: string;
  deal_type: string;
  qty: number;
  buy_price: number;
  deployed_inr: number;
  offer_price?: number | null;
  est_acceptance?: number | null;
  ex_date: string;
  entry_date: string;
  funding_source: string;
  demat1_overlap_inr: number;
  fy_boundary_warning: boolean;
  status: string;
  settled_date?: string;
  accepted_qty?: number;
  unaccepted_qty?: number;
  net_post_tax_pnl_inr?: number;
  tax_inr?: number;
  returned_to_demat1_inr?: number;
}

interface RadarOpp {
  key: string;
  symbol: string;
  event_type: string;
  ex_date: string;
  ltp: number;
  offer_price?: number | null;
  passed_gate: boolean;
  seen_date: string;
  pan_check: PanCheck;
}

interface DualDematState {
  ok: boolean;
  mode: string;
  architecture: string;
  combined: {
    total_nav_inr: number;
    starting_capital_inr: number;
    total_pnl_inr: number;
    total_return_pct: number;
    capital_in_transit_inr: number;
    radar_net_profit_inr: number;
    radar_tax_inr: number;
    advance_tax: {
      next_due_date: string;
      days_remaining: number;
      cumulative_pct: number;
      quarter_label: string;
    };
  };
  demat1: {
    label: string;
    nav_inr: number;
    total_return_pct: number;
    pod1_equity_inr: number;
    pod2_sip_inr: number;
    pod4_gold_inr: number;
    available_arb_mf_inr: number;
    available_arb_mf_pct: number;
    sip_window_active: boolean;
    pod2_yieldable_inr: number;
    holdings_count: number;
    holdings: Holding[];
  };
  demat2: {
    label: string;
    idle_cash_inr: number;
    active_deals: DualDeal[];
    settled_deals: DualDeal[];
    total_deals_settled: number;
    blotter_count: number;
    blotter?: DualBlotterEntry[];
  };
  radar_opportunities: RadarOpp[];
}

const inr = (v: number, digits = 0) =>
  '₹' + Number(v || 0).toLocaleString('en-IN', { minimumFractionDigits: digits, maximumFractionDigits: digits });

const pct = (v: number) => `${v >= 0 ? '+' : ''}${Number(v || 0).toFixed(2)}%`;

interface Props {
  activeView: 'overview' | 'positions' | 'blotter' | 'tax';
  v5aBlotter?: BlotterEntry[];
  onToast: (msg: string) => void;
}

export const DualDematCockpit: React.FC<Props> = ({ activeView, v5aBlotter = [], onToast }) => {
  const [dual, setDual] = useState<DualDematState | null>(null);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState<string | null>(null);

  // PAN-Level Deal Logger Form
  const [showLogForm, setShowLogForm] = useState(false);
  const [sym, setSym] = useState('');
  const [dealType, setDealType] = useState<'TENDER_BUYBACK' | 'DEMERGER_SPINOFF'>('TENDER_BUYBACK');
  const [buyPrice, setBuyPrice] = useState('');
  const [offerPrice, setOfferPrice] = useState('');
  const [qty, setQty] = useState('');
  const [exDate, setExDate] = useState('');
  const [submitting, setSubmitting] = useState(false);

  // Settle & Void State
  const [settlingDeal, setSettlingDeal] = useState<DualDeal | null>(null);
  const [confirmVoidId, setConfirmVoidId] = useState<string | null>(null);
  const [accQty, setAccQty] = useState('');
  const [accPrice, setAccPrice] = useState('');
  const [unaccPrice, setUnaccPrice] = useState('');

  const fetchDual = useCallback(async () => {
    try {
      const r = await fetch('/api/dual_demat/state', { credentials: 'same-origin' });
      if (r.status === 401) {
        window.location.href = '/login';
        return;
      }
      const j = await r.json();
      if (j.ok) {
        setDual(j);
        setErr(null);
      } else {
        setErr(j.error || 'Failed to load Dual Demat state');
      }
    } catch (e) {
      setErr(String(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchDual();
    const id = setInterval(fetchDual, 45_000);
    return () => clearInterval(id);
  }, [fetchDual]);

  // Live PAN-Level Overlap Calculator for the Deal Form
  const symClean = sym.trim().toUpperCase();
  const ltpNum = parseFloat(buyPrice) || 0;
  const demat1Overlap = (dual?.demat1.holdings || [])
    .filter((h) => h.symbol.toUpperCase() === symClean)
    .reduce((acc, h) => acc + Number(h.value_inr || 0), 0);
  const maxSafeCap = Math.max(0, Math.min(185_000, 195_000 - demat1Overlap));
  const maxSafeQty = ltpNum > 0 ? Math.floor(maxSafeCap / ltpNum) : 0;

  const handlePreFillFromRadar = (opp: RadarOpp) => {
    setSym(opp.symbol);
    setDealType(opp.event_type.toUpperCase().includes('DEMERGER') ? 'DEMERGER_SPINOFF' : 'TENDER_BUYBACK');
    setBuyPrice(opp.ltp ? String(opp.ltp) : '');
    setOfferPrice(opp.offer_price ? String(opp.offer_price) : '');
    setQty(opp.pan_check.max_safe_qty > 0 ? String(opp.pan_check.max_safe_qty) : '');
    setExDate(opp.ex_date || '');
    setShowLogForm(true);
    onToast(`Pre-filled ${opp.symbol} with PAN-safe max qty (${opp.pan_check.max_safe_qty} sh)`);
  };

  const handleLogDeal = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    try {
      const r = await fetch('/api/dual_demat/deal', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          symbol: symClean,
          deal_type: dealType,
          qty: parseInt(qty, 10),
          buy_price: parseFloat(buyPrice),
          offer_price: offerPrice ? parseFloat(offerPrice) : null,
          ex_date: exDate,
          funding_source: dual?.demat1.sip_window_active ? 'DEMAT1_POD2_YIELD' : 'DEMAT1_ARB_MF',
        }),
      });
      if (r.status === 401) {
        window.location.href = '/login';
        return;
      }
      const j = await r.json().catch(() => ({ ok: false, error: `HTTP ${r.status}` }));
      if (j.ok) {
        setDual(j.dual_state);
        setShowLogForm(false);
        setSym('');
        setBuyPrice('');
        setOfferPrice('');
        setQty('');
        setExDate('');
        onToast(`Logged paper deal ${j.deal.symbol} (${j.deal.qty} sh) in Demat 2`);
      } else {
        onToast(`Blocked: ${j.error}`);
      }
    } catch (ex) {
      onToast(`Error: ${String(ex)}`);
    } finally {
      setSubmitting(false);
    }
  };

  const handleSettleDeal = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!settlingDeal) return;
    setSubmitting(true);
    try {
      const r = await fetch('/api/dual_demat/settle', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          deal_id: settlingDeal.deal_id,
          accepted_qty: parseInt(accQty, 10),
          accepted_price: parseFloat(accPrice),
          unaccepted_exit_price: parseFloat(unaccPrice),
        }),
      });
      const j = await r.json();
      if (j.ok) {
        setDual(j.dual_state);
        setSettlingDeal(null);
        onToast(`Settled ${j.settled.symbol} · Net ${inr(j.settled.net_post_tax_pnl_inr)} returned to Demat 1`);
      } else {
        onToast(`Settle error: ${j.error}`);
      }
    } catch (ex) {
      onToast(`Error: ${String(ex)}`);
    } finally {
      setSubmitting(false);
    }
  };

  const handleVoidDeal = async (dealId: string) => {
    if (confirmVoidId !== dealId) {
      setConfirmVoidId(dealId);
      setTimeout(() => setConfirmVoidId((cur) => (cur === dealId ? null : cur)), 4000);
      return;
    }
    setConfirmVoidId(null);
    setSubmitting(true);
    try {
      const r = await fetch('/api/dual_demat/void', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ deal_id: dealId, reason: 'USER_VOID' }),
      });
      const j = await r.json();
      if (j.ok) {
        setDual(j.dual_state);
        onToast(`Voided ${j.voided.symbol} (logged to SHA-256 audit blotter)`);
      } else {
        onToast(`Void error: ${j.error}`);
      }
    } catch (ex) {
      onToast(`Error: ${String(ex)}`);
    } finally {
      setSubmitting(false);
    }
  };

  if (loading) {
    return (
      <div className="card" style={{ padding: 40, textAlign: 'center', color: 'var(--text-muted)' }}>
        Loading Dual Demat (Dynamic 2D) cockpit…
      </div>
    );
  }

  if (err || !dual) {
    return (
      <div className="card" style={{ padding: 24, color: 'var(--crimson)' }}>
        Dual Demat error: {err || 'Unavailable'}
      </div>
    );
  }

  const { combined, demat1, demat2, radar_opportunities } = dual;
  const passedOpp = radar_opportunities.find((o) => o.passed_gate);
  const hasFyWarn = demat2.active_deals.some((d) => d.fy_boundary_warning);
  const actionBanner = hasFyWarn
    ? {
        level: 'warn',
        text: 'Action needed — an active buyback crosses the March 31 tax year boundary. Sell unaccepted shares before Mar 31.',
      }
    : passedOpp
      ? {
          level: 'warn',
          text: `Buyback alert: ${passedOpp.symbol} (Max safe: ${inr(passedOpp.pan_check.max_safe_cap_inr)})${
            passedOpp.pan_check.t2_redeem_by ? ` — redeem Arbitrage MF by ${passedOpp.pan_check.t2_redeem_by}` : ''
          }`,
        }
      : demat2.active_deals.length > 0
        ? {
            level: 'info',
            text: `Monitoring ${demat2.active_deals.length} active deal(s) (${inr(combined.capital_in_transit_inr)} deployed). Sell unaccepted shares immediately on return.`,
          }
        : {
            level: 'clear',
            text: 'All clear — nothing to do today. Your Zerodha portfolio is compounding normally.',
          };

  const effectiveArbPool = Math.max(0, demat1.available_arb_mf_inr - combined.capital_in_transit_inr);
  const effectiveArbPct = demat1.nav_inr > 0 ? Math.round((effectiveArbPool / demat1.nav_inr) * 1000) / 10 : 0;
  const totalAlloc = Math.max(
    1,
    demat1.pod1_equity_inr + demat1.pod2_sip_inr + demat1.pod4_gold_inr + effectiveArbPool + combined.capital_in_transit_inr,
  );
  const allocSegments = [
    { label: 'Core Stocks', val: demat1.pod1_equity_inr + demat1.pod2_sip_inr, color: '#38bdf8' },
    { label: 'Gold', val: demat1.pod4_gold_inr, color: '#f59e0b' },
    { label: 'Cash / Arb MF', val: effectiveArbPool, color: '#10b981' },
    { label: 'Active Buybacks', val: combined.capital_in_transit_inr, color: '#a78bfa' },
  ].filter((s) => s.val > 0);

  const plainBucket = (pod: string) => {
    const u = (pod || '').toUpperCase();
    if (u.includes('GOLD')) return 'Gold';
    if (u.includes('ARB') || u.includes('LIQUID')) return 'Arbitrage MF';
    if (u.includes('POD2')) return 'Monthly SIP';
    return 'Core Stock';
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      {/* 1-Line Daily Status Banner */}
      <div className={`action-banner action-${actionBanner.level}`}>
        <span>{actionBanner.text}</span>
        {passedOpp && (
          <button className="btn btn-primary" onClick={() => handlePreFillFromRadar(passedOpp)} style={{ padding: '4px 10px', fontSize: 12 }}>
            Pre-Fill {passedOpp.symbol}
          </button>
        )}
      </div>

      {/* Interactive PAN-Level Safe Deal Logger + 3-Step Guide */}
      {showLogForm && (
        <section className="card" style={{ borderColor: 'var(--cyan)' }}>
          <div className="card-header">
            <div className="card-title" style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
              <Calculator size={14} /> Log Buyback / Special-Event Deal (SEBI ₹2L PAN Guard)
            </div>
            <button className="btn" onClick={() => setShowLogForm(false)}>Close</button>
          </div>
          <div className="guide-steps">
            <div className="guide-step">
              <span className="guide-num">1</span>
              <span>Redeem Arbitrage MF on Coin 4–5 days before Ex-Date (T+2 bank transfer).</span>
            </div>
            <div className="guide-step">
              <span className="guide-num">2</span>
              <span>
                Buy in Zerodha within safe PAN cap
                {symClean && maxSafeQty > 0 ? `: up to ${maxSafeQty} shares (${inr(maxSafeCap)})` : ' (< ₹1.85L)'}.
              </span>
            </div>
            <div className="guide-step">
              <span className="guide-num">3</span>
              <span>Tender on Zerodha Console &amp; sell 100% of unaccepted shares immediately on return.</span>
            </div>
          </div>
          <form onSubmit={handleLogDeal} className="dual-form-grid" style={{ marginTop: 12 }}>
            <input className="input" placeholder="NSE Symbol (e.g. TCS)" value={sym} onChange={(e) => setSym(e.target.value)} required />
            <select className="input" value={dealType} onChange={(e) => setDealType(e.target.value as 'TENDER_BUYBACK' | 'DEMERGER_SPINOFF')}>
              <option value="TENDER_BUYBACK">Tender Buyback (&lt; ₹2L Quota)</option>
              <option value="DEMERGER_SPINOFF">Demerger Spin-Off</option>
            </select>
            <input className="input" type="number" step="0.05" placeholder="Buy Price (₹)" value={buyPrice} onChange={(e) => setBuyPrice(e.target.value)} required />
            <input className="input" type="number" step="0.05" placeholder="Offer Price (₹, optional)" value={offerPrice} onChange={(e) => setOfferPrice(e.target.value)} />
            <input className="input" type="number" placeholder={maxSafeQty > 0 ? `Qty (Max Safe: ${maxSafeQty})` : 'Quantity'} value={qty} onChange={(e) => setQty(e.target.value)} required />
            <label style={{ display: 'flex', flexDirection: 'column', gap: 4, minWidth: 0 }}>
              <span style={{ fontSize: 11, color: 'var(--text-muted)', fontWeight: 600 }}>Ex-Date (YYYY-MM-DD)</span>
              <input className="input" type="date" value={exDate} onChange={(e) => setExDate(e.target.value)} required />
            </label>
            <div style={{ gridColumn: '1 / -1', display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 10 }}>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                <div className="mono" style={{ fontSize: 12, color: demat1Overlap > 0 ? 'var(--amber)' : 'var(--text-muted)' }}>
                  {symClean
                    ? `Overlap Check (${symClean}): Zerodha Core holds ${inr(demat1Overlap)} → Max Safe Buy = ${inr(maxSafeCap)}${maxSafeQty > 0 ? ` (${maxSafeQty} shares)` : ''}`
                    : 'Enter symbol & buy price to check your safe ₹2L SEBI limit.'}
                </div>
                {symClean && !radar_opportunities.some((o) => o.symbol.toUpperCase() === symClean) && (
                  <div style={{ fontSize: 11.5, color: 'var(--amber)', display: 'flex', alignItems: 'center', gap: 4 }}>
                    <AlertTriangle size={12} /> {symClean} was not flagged by the daily Radar scan (manual entry).
                  </div>
                )}
              </div>
              <button className="btn btn-primary" type="submit" disabled={submitting}>
                {submitting ? 'Saving…' : 'Save Deal'}
              </button>
            </div>
          </form>
        </section>
      )}

      {/* Settle Deal Form (with explicit labels for every pre-filled field) */}
      {settlingDeal && (
        <section className="card" style={{ borderColor: 'var(--emerald)' }}>
          <div className="card-header">
            <div className="card-title">Settle {settlingDeal.symbol} &amp; Return Cash to Core</div>
            <button className="btn" onClick={() => setSettlingDeal(null)}>Cancel</button>
          </div>
          <form onSubmit={handleSettleDeal} className="dual-form-grid" style={{ marginTop: 12 }}>
            <label style={{ display: 'flex', flexDirection: 'column', gap: 4, minWidth: 0 }}>
              <span style={{ fontSize: 11, color: 'var(--text-muted)', fontWeight: 600 }}>Accepted Shares (of {settlingDeal.qty})</span>
              <input className="input" type="number" min={0} max={settlingDeal.qty} value={accQty} onChange={(e) => setAccQty(e.target.value)} required />
            </label>
            <label style={{ display: 'flex', flexDirection: 'column', gap: 4, minWidth: 0 }}>
              <span style={{ fontSize: 11, color: 'var(--text-muted)', fontWeight: 600 }}>Accepted Offer Price (₹)</span>
              <input className="input" type="number" step="0.05" value={accPrice} onChange={(e) => setAccPrice(e.target.value)} required />
            </label>
            <label style={{ display: 'flex', flexDirection: 'column', gap: 4, minWidth: 0 }}>
              <span style={{ fontSize: 11, color: 'var(--text-muted)', fontWeight: 600 }}>Unaccepted Exit Price (₹)</span>
              <input className="input" type="number" step="0.05" value={unaccPrice} onChange={(e) => setUnaccPrice(e.target.value)} required />
            </label>
            <div style={{ gridColumn: '1 / -1', display: 'flex', justifyContent: 'flex-end' }}>
              <button className="btn btn-primary" type="submit" disabled={submitting}>
                {submitting ? 'Settling…' : 'Confirm Settlement'}
              </button>
            </div>
          </form>
        </section>
      )}

      {/* ===================== VIEW 1: OVERVIEW ===================== */}
      {activeView === 'overview' && (
        <>
          {/* Total Portfolio Value Hero + Visual Allocation Bar */}
          <section className="hero-card">
            <div className="hero-top">
              <div>
                <div className="card-title">TOTAL PORTFOLIO VALUE</div>
                <div className="hero-nav" style={{ marginTop: 6 }}>
                  {inr(combined.total_nav_inr, 2)}
                </div>
                <div className="kpi-sub mono" style={{ marginTop: 8, flexWrap: 'wrap', gap: 8 }}>
                  <span className={`pill ${combined.total_pnl_inr >= 0 ? 'pill-shadow' : 'pill-err'}`}>
                    {combined.total_pnl_inr >= 0 ? '+' : ''}
                    {inr(combined.total_pnl_inr, 2)} ({pct(combined.total_return_pct)})
                  </span>
                  {combined.capital_in_transit_inr > 0 && (
                    <span className="pill pill-cyan">
                      <ArrowRightLeft size={12} /> In Active Deals: {inr(combined.capital_in_transit_inr)}
                    </span>
                  )}
                  <span className="pill">
                    Next Advance Tax: {combined.advance_tax.next_due_date} ({combined.advance_tax.days_remaining}d)
                  </span>
                </div>
              </div>

              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
                <button className="btn" onClick={fetchDual}>
                  <RefreshCw size={13} /> Refresh
                </button>
                {radar_opportunities.length > 0 && (
                  <button className="btn btn-primary" onClick={() => setShowLogForm((v) => !v)}>
                    <Plus size={13} /> {showLogForm ? 'Close Form' : 'Log Buyback Deal'}
                  </button>
                )}
              </div>
            </div>

            {allocSegments.length > 0 && (
              <div className="alloc-wrap">
                <div className="alloc-bar">
                  {allocSegments.map((s) => (
                    <div
                      key={s.label}
                      className="alloc-seg"
                      style={{ width: `${Math.max(2, (s.val / totalAlloc) * 100)}%`, background: s.color }}
                      title={`${s.label}: ${inr(s.val)} (${((s.val / totalAlloc) * 100).toFixed(1)}%)`}
                    />
                  ))}
                </div>
                <div className="alloc-legend">
                  {allocSegments.map((s) => (
                    <span key={s.label} className="alloc-item">
                      <span className="alloc-dot" style={{ background: s.color }} />
                      <span>{s.label}</span>
                      <strong className="mono">{((s.val / totalAlloc) * 100).toFixed(0)}%</strong>
                    </span>
                  ))}
                </div>
              </div>
            )}
          </section>

          {/* Two Plain-English Sleeve Cards */}
          <div className="dual-grid">
            <section className="card">
              <div className="card-header">
                <div className="card-title" style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                  <Layers size={14} /> Zerodha Core (V5A)
                </div>
                <span className="badge badge-pod1">Automated Core</span>
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 10, marginTop: 10 }}>
                <div className="m-row">
                  <span>Current Value</span>
                  <strong className="mono">{inr(demat1.nav_inr, 2)} ({pct(demat1.total_return_pct)})</strong>
                </div>
                <div className="m-row">
                  <span>Cash Ready for Buybacks</span>
                  <strong className="mono" style={{ color: 'var(--emerald)' }}>
                    {inr(effectiveArbPool)} ({effectiveArbPct}%)
                  </strong>
                </div>
                <div className="m-row">
                  <span>Core Stocks / Gold</span>
                  <span className="mono">{inr(demat1.pod1_equity_inr)} / {inr(demat1.pod4_gold_inr)}</span>
                </div>
                <div className="m-row">
                  <span>Monthly SIP Allocation</span>
                  <span className={`badge ${demat1.sip_window_active ? 'badge-pod2' : ''}`}>
                    {demat1.sip_window_active
                      ? `Active · ${inr(demat1.pod2_yieldable_inr)} available`
                      : 'Idle · Earning ~6.85% in Arbitrage MF'}
                  </span>
                </div>
              </div>
            </section>

            <section className="card">
              <div className="card-header">
                <div className="card-title" style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                  <ShieldCheck size={14} /> Buyback Sleeve (Dynamic)
                </div>
                <span className="badge badge-liq">₹0 Idle Cash</span>
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 10, marginTop: 10 }}>
                <div className="m-row">
                  <span>Money in Active Deals</span>
                  <strong className="mono">
                    {combined.capital_in_transit_inr > 0 ? inr(combined.capital_in_transit_inr) : '₹0 (Standby)'}
                  </strong>
                </div>
                <div className="m-row">
                  <span>Net Profit After Tax</span>
                  <strong className="mono" style={{ color: combined.radar_net_profit_inr >= 0 ? 'var(--emerald)' : 'var(--crimson)' }}>
                    {inr(combined.radar_net_profit_inr, 2)}
                  </strong>
                </div>
                <div className="m-row">
                  <span>Estimated Tax (20.8% STCG)</span>
                  <span className="mono">{inr(combined.radar_tax_inr, 2)}</span>
                </div>
                <div className="m-row">
                  <span>Deals Tracked</span>
                  <span className="mono">{demat2.active_deals.length} Open · {demat2.total_deals_settled} Completed</span>
                </div>
              </div>
            </section>
          </div>

          {/* Upcoming Buyback Alerts */}
          <section className="card">
            <div className="card-header">
              <div className="card-title">Upcoming Buyback Alerts</div>
              <span className="badge">Daily 7:10 PM Scan</span>
            </div>
            {radar_opportunities.length === 0 ? (
              <div style={{ padding: '14px 0', color: 'var(--text-muted)', fontSize: 13, display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
                <span>No qualifying buybacks or demergers right now. Your cash stays safely invested in Zerodha until a strong opportunity appears.</span>
                <button
                  type="button"
                  onClick={() => setShowLogForm((v) => !v)}
                  style={{ background: 'none', border: 'none', color: 'var(--text-dim)', fontSize: 12, textDecoration: 'underline', cursor: 'pointer', padding: 0 }}
                >
                  {showLogForm ? 'Hide manual form' : 'Log manual deal'}
                </button>
              </div>
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 8, marginTop: 10 }}>
                {radar_opportunities.map((opp) => (
                  <div key={opp.key} className="m-row" style={{ flexWrap: 'wrap', gap: 8, padding: '8px 0', borderBottom: '1px solid var(--border)' }}>
                    <div>
                      <strong className="mono">{opp.symbol}</strong>{' '}
                      <span className={`badge ${opp.passed_gate ? 'badge-pod1' : ''}`}>
                        {opp.passed_gate ? 'QUALIFIED' : opp.event_type}
                      </span>
                      <div className="mono" style={{ fontSize: 12, color: 'var(--text-muted)', marginTop: 2 }}>
                        Ex-Date: {opp.ex_date || '—'} · Price: {opp.ltp ? inr(opp.ltp, 2) : '—'}
                        {opp.offer_price ? ` · Offer: ${inr(opp.offer_price, 2)}` : ''}
                        {opp.pan_check.t2_redeem_by ? ` · Redeem Cash by ${opp.pan_check.t2_redeem_by}` : ''}
                      </div>
                    </div>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                      <div className="mono" style={{ fontSize: 12, textAlign: 'right' }}>
                        Max Safe: <strong>{inr(opp.pan_check.max_safe_cap_inr)}</strong>
                        {opp.pan_check.pan_overlap_detected && (
                          <div style={{ color: 'var(--amber)', fontSize: 11 }}>
                            Core overlap: {inr(opp.pan_check.demat1_overlap_inr)}
                          </div>
                        )}
                      </div>
                      <button className="btn" onClick={() => handlePreFillFromRadar(opp)} style={{ padding: '5px 10px', fontSize: 12 }}>
                        Pre-Fill
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>
        </>
      )}

      {/* ===================== VIEW 2: HOLDINGS ===================== */}
      {activeView === 'positions' && (
        <>
          {demat2.active_deals.length > 0 && (
            <section className="card">
              <div className="card-header">
                <div className="card-title">Active Buyback Deals ({demat2.active_deals.length})</div>
                <span className="badge badge-pod2">Sell Unaccepted Shares Immediately on Return</span>
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 10, marginTop: 10 }}>
                {demat2.active_deals.map((d) => (
                  <div key={d.deal_id} className="m-row" style={{ flexWrap: 'wrap', gap: 10, padding: '10px 12px', background: 'rgba(255,255,255,0.02)', borderRadius: 8 }}>
                    <div>
                      <strong className="mono">{d.symbol}</strong>{' '}
                      <span className="badge">{d.deal_type === 'TENDER_BUYBACK' ? 'BUYBACK' : 'DEMERGER'}</span>
                      <div className="mono" style={{ fontSize: 12, color: 'var(--text-muted)', marginTop: 4 }}>
                        {d.qty} shares @ {inr(d.buy_price, 2)} = {inr(d.deployed_inr)} · Ex-Date: {d.ex_date}
                        {d.offer_price ? ` · Offer: ${inr(d.offer_price, 2)}` : ''}
                      </div>
                      {d.fy_boundary_warning && (
                        <div style={{ fontSize: 11, color: 'var(--amber)', marginTop: 4, display: 'flex', alignItems: 'center', gap: 4 }}>
                          <AlertTriangle size={12} /> Crosses March 31 tax year — sell unaccepted shares before Mar 31.
                        </div>
                      )}
                    </div>
                    <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                      <button
                        className="btn btn-primary"
                        onClick={() => {
                          setSettlingDeal(d);
                          setAccQty(String(Math.round(d.qty * 0.5)));
                          setAccPrice(String(d.offer_price || d.buy_price));
                          setUnaccPrice(String((d.buy_price * 0.95).toFixed(2)));
                        }}
                      >
                        <CheckCircle2 size={13} /> Settle &amp; Return Cash
                      </button>
                      <button
                        className={`btn ${confirmVoidId === d.deal_id ? 'btn-danger' : ''}`}
                        disabled={submitting}
                        onClick={() => handleVoidDeal(d.deal_id)}
                      >
                        {confirmVoidId === d.deal_id ? 'Tap to Confirm Void' : 'Void'}
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            </section>
          )}

          <section className="card">
            <div className="card-header">
              <div className="card-title">Zerodha Core Holdings ({demat1.holdings.length})</div>
              <span className="badge badge-pod1">V5A Core</span>
            </div>
            {demat1.holdings.length === 0 ? (
              <div style={{ padding: '14px 0', color: 'var(--text-muted)', fontSize: 13 }}>No open holdings synced yet.</div>
            ) : (
              <div className="table-wrap" style={{ marginTop: 10 }}>
                <table className="tbl">
                  <thead>
                    <tr>
                      <th>Stock / Fund</th>
                      <th>Role</th>
                      <th className="num">Qty</th>
                      <th className="num">Value</th>
                      <th className="num">P&amp;L</th>
                    </tr>
                  </thead>
                  <tbody>
                    {demat1.holdings.map((h) => (
                      <tr key={`${h.symbol}-${h.pod}`}>
                        <td><strong className="mono">{h.symbol}</strong></td>
                        <td><span className="badge">{plainBucket(h.pod)}</span></td>
                        <td className="num mono">{h.qty}</td>
                        <td className="num mono">{inr(h.value_inr)}</td>
                        <td className="num mono" style={{ color: h.pnl_inr >= 0 ? 'var(--emerald)' : 'var(--crimson)' }}>
                          {h.pnl_inr >= 0 ? '+' : ''}
                          {inr(h.pnl_inr)} ({pct(h.pnl_pct)})
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </>
      )}

      {/* ===================== VIEW 3: LEDGER ===================== */}
      {activeView === 'blotter' && (
        <>
          <section className="card">
            <div className="card-header">
              <div className="card-title">Completed Buybacks ({demat2.settled_deals.length})</div>
              <span className="badge badge-liq">Net Profit: {inr(combined.radar_net_profit_inr, 2)}</span>
            </div>
            {demat2.settled_deals.length === 0 ? (
              <div style={{ padding: '14px 0', color: 'var(--text-muted)', fontSize: 13 }}>
                No completed buybacks yet. Settled deals will appear here with exact tax and net profit.
              </div>
            ) : (
              <div className="table-wrap" style={{ marginTop: 10 }}>
                <table className="tbl">
                  <thead>
                    <tr>
                      <th>Stock</th>
                      <th>Settled</th>
                      <th className="num">Accepted / Returned</th>
                      <th className="num">Tax (20.8%)</th>
                      <th className="num">Net Profit</th>
                    </tr>
                  </thead>
                  <tbody>
                    {demat2.settled_deals.map((d) => (
                      <tr key={d.deal_id}>
                        <td><strong className="mono">{d.symbol}</strong></td>
                        <td className="mono">{d.settled_date || '—'}</td>
                        <td className="num mono">{d.accepted_qty ?? 0} / {d.unaccepted_qty ?? 0}</td>
                        <td className="num mono">{inr(d.tax_inr || 0, 2)}</td>
                        <td className="num mono" style={{ color: (d.net_post_tax_pnl_inr || 0) >= 0 ? 'var(--emerald)' : 'var(--crimson)' }}>
                          {(d.net_post_tax_pnl_inr || 0) >= 0 ? '+' : ''}
                          {inr(d.net_post_tax_pnl_inr || 0, 2)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section className="card">
            <div className="card-header">
              <div className="card-title">Buyback SHA-256 Audit Blotter ({demat2.blotter_count} Entries)</div>
              <span className="badge">Hash-Chained</span>
            </div>
            {(demat2.blotter || []).length === 0 ? (
              <div style={{ padding: '14px 0', color: 'var(--text-muted)', fontSize: 13 }}>No buyback blotter entries logged yet.</div>
            ) : (
              <div className="table-wrap" style={{ marginTop: 10 }}>
                <table className="tbl">
                  <thead>
                    <tr>
                      <th>Date</th>
                      <th>Action</th>
                      <th>Stock</th>
                      <th className="num">Amount / Net P&amp;L</th>
                      <th className="num">SHA-256</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(demat2.blotter || []).map((b) => (
                      <tr key={b.entry_hash}>
                        <td className="mono">{(b.timestamp_utc || '').slice(0, 10)}</td>
                        <td>
                          <span className="badge">
                            {b.action === 'OPEN_DEAL' ? 'BUY' : b.action === 'VOID_DEAL' ? 'VOID' : 'SETTLE'}
                          </span>
                        </td>
                        <td><strong className="mono">{b.symbol}</strong></td>
                        <td className="num mono">
                          {b.action === 'OPEN_DEAL' || b.action === 'VOID_DEAL'
                            ? inr(b.amount_inr || 0)
                            : inr(b.net_post_tax_pnl_inr || 0, 2)}
                        </td>
                        <td className="num mono" style={{ color: 'var(--text-dim)', fontSize: 11 }}>
                          {b.entry_hash.slice(0, 10)}…
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section className="card">
            <div className="card-header">
              <div className="card-title">Zerodha Core Recent Trades ({v5aBlotter.length})</div>
              <span className="badge badge-pod1">V5A Core</span>
            </div>
            {v5aBlotter.length === 0 ? (
              <div style={{ padding: '14px 0', color: 'var(--text-muted)', fontSize: 13 }}>No Zerodha core trades recorded yet.</div>
            ) : (
              <div className="table-wrap" style={{ marginTop: 10 }}>
                <table className="tbl">
                  <thead>
                    <tr>
                      <th>Date</th>
                      <th>Side</th>
                      <th>Stock</th>
                      <th className="num">Qty</th>
                      <th className="num">Price</th>
                    </tr>
                  </thead>
                  <tbody>
                    {v5aBlotter.slice(0, 25).map((b, i) => (
                      <tr key={`${b.entry_hash || i}`}>
                        <td className="mono">{b.trade_date}</td>
                        <td><span className="badge">{b.side}</span></td>
                        <td><strong className="mono">{b.symbol}</strong></td>
                        <td className="num mono">{b.qty}</td>
                        <td className="num mono">{inr(b.fill_price_inr, 2)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </>
      )}

      {/* ===================== VIEW 4: TAX & RULES ===================== */}
      {activeView === 'tax' && (
        <>
          <div className="dual-grid">
            <section className="card">
              <div className="card-header">
                <div className="card-title">Quarterly Advance Tax</div>
                <span className="badge badge-pod2">{combined.advance_tax.quarter_label}</span>
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 10, marginTop: 10 }}>
                <div className="m-row">
                  <span>Next Due Date</span>
                  <strong className="mono">{combined.advance_tax.next_due_date}</strong>
                </div>
                <div className="m-row">
                  <span>Days Remaining</span>
                  <strong className="mono">{combined.advance_tax.days_remaining} days</strong>
                </div>
                <div className="m-row">
                  <span>Cumulative Tax Due</span>
                  <span className="mono">{combined.advance_tax.cumulative_pct}% of FY liability</span>
                </div>
              </div>
            </section>

            <section className="card">
              <div className="card-header">
                <div className="card-title">Buyback Tax Summary</div>
                <span className="badge">Post-Budget 2026</span>
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 10, marginTop: 10 }}>
                <div className="m-row">
                  <span>Realized Net Profit (After Tax)</span>
                  <strong className="mono" style={{ color: combined.radar_net_profit_inr >= 0 ? 'var(--emerald)' : 'var(--crimson)' }}>
                    {inr(combined.radar_net_profit_inr, 2)}
                  </strong>
                </div>
                <div className="m-row">
                  <span>Estimated STCG Accrued (20.8%)</span>
                  <span className="mono">{inr(combined.radar_tax_inr, 2)}</span>
                </div>
                <div className="m-row">
                  <span>March 31 FY Boundary Check</span>
                  <span className={`badge ${hasFyWarn ? 'badge-pod2' : 'badge-pod1'}`}>
                    {hasFyWarn ? 'Warning: Active Deal Crosses Mar 31' : 'All Clear'}
                  </span>
                </div>
              </div>
            </section>
          </div>

          <section className="card">
            <div className="card-header">
              <div className="card-title">Zerodha Tax &amp; Safety Guardrails</div>
              <span className="badge">Active Rules</span>
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8, marginTop: 10, fontSize: 13, color: 'var(--text-muted)' }}>
              <div>1. <strong>Core Overlap Guard:</strong> Before entering a buyback in a single Zerodha Demat, MaghaWon checks if your Core portfolio already holds that stock (skip overlapping deals to avoid CBDT Circular 768 FIFO mixing).</div>
              <div>2. <strong>SEBI ₹2,00,000 PAN Limit:</strong> Safe buyback cap is automatically calculated as <code>min(₹1.85L, ₹1.95L − Core overlap)</code>.</div>
              <div>3. <strong>4–5 Day Cash Lead Time:</strong> Redeem Arbitrage MF on Coin 4–5 trading days before Ex-Date to cover T+2/T+3 bank transfer.</div>
              <div>4. <strong>Immediate Unaccepted Exit:</strong> Sell 100% of returned unaccepted buyback shares immediately to offset STCG with STCL — never cross March 31.</div>
            </div>
          </section>
        </>
      )}
    </div>
  );
};
