import React, { useCallback, useEffect, useRef, useState } from 'react';
import { AlertTriangle, ArrowRightLeft, Calculator, CheckCircle2, Layers, RefreshCw, ShieldCheck } from 'lucide-react';
import type { BlotterEntry, Holding, NavPoint } from '../types';
import { EquityChart } from './EquityChart';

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
  navHistory?: NavPoint[];
  refreshNonce?: number;
  onSelectHolding?: (h: Holding) => void;
  onToast: (msg: string) => void;
}

export const DualDematCockpit: React.FC<Props> = ({
  activeView,
  v5aBlotter = [],
  navHistory = [],
  refreshNonce = 0,
  onSelectHolding,
  onToast,
}) => {
  const [dual, setDual] = useState<DualDematState | null>(null);
  const [ipoRadar, setIpoRadar] = useState<{
    date: string;
    observed_as_of_ist?: string;
    min_qib_x: number;
    open_mainboard_count: number;
    feed_ok?: boolean;
    qualifying: { company: string; open_date: string; close_date: string; is_day3: boolean; qib_x: number; rii_x: number; est_allot_pct: number; lot_inr: number }[];
    watching: { company: string; open_date: string; close_date: string; is_day3: boolean; qib_x: number; rii_x: number; est_allot_pct: number; lot_inr: number }[];
  } | null>(null);
  const [ipoErr, setIpoErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState<string | null>(null);
  const fetchSeqRef = useRef(0);
  const abortRef = useRef<AbortController | null>(null);

  // PAN-Level Deal Logger Form (strictly unlocked only when Radar suggestions exist)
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
    abortRef.current?.abort();
    const ac = new AbortController();
    abortRef.current = ac;
    const seq = ++fetchSeqRef.current;

    try {
      const r = await fetch('/api/dual_demat/state', { credentials: 'same-origin', signal: ac.signal });
      if (seq !== fetchSeqRef.current) return;
      if (r.status === 401) {
        window.location.href = '/login';
        return;
      }
      const j = await r.json();
      if (seq !== fetchSeqRef.current) return;
      if (j.ok) {
        setDual(j);
        setErr(null);
      } else {
        setErr(j.error || 'Failed to load Dual Demat state');
      }
    } catch (e) {
      if ((e as Error)?.name === 'AbortError' || seq !== fetchSeqRef.current) return;
      setErr(String(e));
    } finally {
      if (seq === fetchSeqRef.current) setLoading(false);
    }

    try {
      const res = await fetch('/api/ipo_radar', { credentials: 'same-origin', signal: ac.signal });
      if (seq !== fetchSeqRef.current) return;
      if (!res.ok) {
        setIpoErr(`IPO radar HTTP ${res.status}`);
        return;
      }
      const ij = await res.json();
      if (seq !== fetchSeqRef.current) return;
      if (ij?.ok && ij.ipo_radar) {
        setIpoRadar(ij.ipo_radar);
        setIpoErr(ij.ipo_radar.feed_ok === false ? 'Upstream IPO feed unavailable' : null);
      } else {
        setIpoErr(ij?.error || 'IPO radar response invalid');
      }
    } catch (e) {
      if ((e as Error)?.name === 'AbortError' || seq !== fetchSeqRef.current) return;
      setIpoErr('IPO radar fetch failed — data may be stale');
    }
  }, []);

  useEffect(() => {
    fetchDual();
    const id = setInterval(fetchDual, 45_000);
    return () => clearInterval(id);
  }, [fetchDual, refreshNonce]);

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
    { label: 'Core Stocks', val: demat1.pod1_equity_inr + demat1.pod2_sip_inr, color: '#60a5fa' },
    { label: 'Gold', val: demat1.pod4_gold_inr, color: '#d6b36a' },
    { label: 'Ready Cash', val: effectiveArbPool, color: '#34d399' },
    { label: 'Active Buybacks', val: combined.capital_in_transit_inr, color: '#eab308' },
  ].filter((s) => s.val > 0);

  const plannedBuyInr = (parseFloat(buyPrice) || 0) * (parseInt(qty, 10) || 0);
  const projectedPanInr = demat1Overlap + plannedBuyInr;
  const panUsagePct = Math.min(100, (projectedPanInr / 200_000) * 100);
  const panBarColor =
    projectedPanInr >= 200_000 ? 'var(--crimson)' : projectedPanInr > 185_000 ? 'var(--amber)' : 'var(--emerald)';

  const plainBucket = (pod: string) => {
    const u = (pod || '').toUpperCase();
    if (u.includes('GOLD')) return 'Gold';
    if (u.includes('ARB') || u.includes('LIQUID')) return 'Arbitrage MF';
    if (u.includes('POD2')) return 'Monthly Auto-Invest';
    return 'Core Stock';
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
      {/* Executive 1-Line Status Strip */}
      <div className={`action-banner action-${actionBanner.level}`}>
        <span>{actionBanner.text}</span>
        {passedOpp && (
          <button className="btn btn-primary" onClick={() => handlePreFillFromRadar(passedOpp)}>
            Pre-Fill {passedOpp.symbol}
          </button>
        )}
      </div>

      {/* Modal Sheet: Guided Buyback Logger — STRICTLY gated to active Radar suggestions */}
      {showLogForm && radar_opportunities.length > 0 && (
        <div className="sheet-backdrop" onClick={() => setShowLogForm(false)}>
          <section className="sheet-panel" onClick={(e) => e.stopPropagation()} role="dialog" aria-label="Log Buyback Deal">
            <div className="card-header">
              <div className="card-title" style={{ display: 'flex', alignItems: 'center', gap: 7 }}>
                <Calculator size={14} color="var(--gold)" /> Log Buyback Deal · SEBI ₹2L Guard
              </div>
              <button className="btn" type="button" onClick={() => setShowLogForm(false)}>Close</button>
            </div>

            <div className="guide-steps">
              <div className="guide-step">
                <span className="guide-num">1</span>
                <span>Redeem Arbitrage MF 4–5 trading days before Ex-Date (T+2 bank transfer).</span>
              </div>
              <div className="guide-step">
                <span className="guide-num">2</span>
                <span>
                  Buy in Account 2 within safe cap
                  {symClean && maxSafeQty > 0 ? `: up to ${maxSafeQty} sh (${inr(maxSafeCap)})` : ' (< ₹1.85L)'}.
                </span>
              </div>
              <div className="guide-step">
                <span className="guide-num">3</span>
                <span>Tender on broker Console &amp; sell 100% of unaccepted shares on return.</span>
              </div>
            </div>

            {/* Real-Time SEBI ₹2,00,000 PAN Limit Progress Meter */}
            <div className="pan-meter">
              <div className="m-row" style={{ fontSize: 12 }}>
                <span style={{ color: 'var(--text-muted)', fontWeight: 600 }}>
                  {symClean ? `SEBI ₹2L PAN Limit (${symClean})` : 'SEBI ₹2,00,000 Small-Shareholder Limit'}
                </span>
                <span className="mono" style={{ fontWeight: 700, color: panBarColor }}>
                  {inr(projectedPanInr)} / ₹2,00,000
                </span>
              </div>
              <div className="bar-track">
                <div className="bar-seg" style={{ width: `${panUsagePct}%`, background: panBarColor }} />
              </div>
              <div className="m-row" style={{ fontSize: 11.5, color: 'var(--text-dim)' }}>
                <span>Account 1 overlap: {inr(demat1Overlap)}</span>
                <span>
                  Max safe buy: <strong style={{ color: 'var(--text)' }}>{inr(maxSafeCap)}</strong>
                  {maxSafeQty > 0 ? ` (${maxSafeQty} sh)` : ''}
                </span>
              </div>
            </div>

            <form onSubmit={handleLogDeal} className="dual-form-grid">
              <label className="field-label">
                <span>NSE Symbol</span>
                <input className="input mono" placeholder="e.g. TCS" value={sym} onChange={(e) => setSym(e.target.value)} required />
              </label>
              <label className="field-label">
                <span>Event Type</span>
                <select className="input" value={dealType} onChange={(e) => setDealType(e.target.value as 'TENDER_BUYBACK' | 'DEMERGER_SPINOFF')}>
                  <option value="TENDER_BUYBACK">Tender Buyback (&lt; ₹2L Quota)</option>
                  <option value="DEMERGER_SPINOFF">Demerger Spin-Off</option>
                </select>
              </label>
              <label className="field-label">
                <span>Buy Price (₹)</span>
                <input className="input mono" type="number" step="0.05" placeholder="0.00" value={buyPrice} onChange={(e) => setBuyPrice(e.target.value)} required />
              </label>
              <label className="field-label">
                <span>Offer Price (₹, optional)</span>
                <input className="input mono" type="number" step="0.05" placeholder="0.00" value={offerPrice} onChange={(e) => setOfferPrice(e.target.value)} />
              </label>
              <label className="field-label">
                <span>{maxSafeQty > 0 ? `Quantity (Max Safe: ${maxSafeQty})` : 'Quantity'}</span>
                <input className="input mono" type="number" placeholder="0" value={qty} onChange={(e) => setQty(e.target.value)} required />
              </label>
              <label className="field-label">
                <span>Ex-Date</span>
                <input className="input mono" type="date" value={exDate} onChange={(e) => setExDate(e.target.value)} required />
              </label>

              <div style={{ gridColumn: '1 / -1', display: 'flex', justifyContent: 'flex-end', gap: 8, marginTop: 4 }}>
                <button className="btn" type="button" onClick={() => setShowLogForm(false)}>Cancel</button>
                <button className="btn btn-primary" type="submit" disabled={submitting || projectedPanInr >= 200_000}>
                  {submitting ? 'Saving…' : 'Save Deal'}
                </button>
              </div>
            </form>
          </section>
        </div>
      )}

      {/* Modal Sheet: Settle Deal */}
      {settlingDeal && (
        <div className="sheet-backdrop" onClick={() => setSettlingDeal(null)}>
          <section className="sheet-panel" onClick={(e) => e.stopPropagation()} role="dialog" aria-label="Settle Deal">
            <div className="card-header">
              <div className="card-title">Settle {settlingDeal.symbol} &amp; Return Cash to Account 1</div>
              <button className="btn" type="button" onClick={() => setSettlingDeal(null)}>Cancel</button>
            </div>
            <form onSubmit={handleSettleDeal} className="dual-form-grid">
              <label className="field-label">
                <span>Accepted Shares (of {settlingDeal.qty})</span>
                <input className="input mono" type="number" min={0} max={settlingDeal.qty} value={accQty} onChange={(e) => setAccQty(e.target.value)} required />
              </label>
              <label className="field-label">
                <span>Accepted Offer Price (₹)</span>
                <input className="input mono" type="number" step="0.05" value={accPrice} onChange={(e) => setAccPrice(e.target.value)} required />
              </label>
              <label className="field-label" style={{ gridColumn: '1 / -1' }}>
                <span>Unaccepted Exit Price (₹)</span>
                <input className="input mono" type="number" step="0.05" value={unaccPrice} onChange={(e) => setUnaccPrice(e.target.value)} required />
              </label>
              <div style={{ gridColumn: '1 / -1', display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
                <button className="btn" type="button" onClick={() => setSettlingDeal(null)}>Cancel</button>
                <button className="btn btn-primary" type="submit" disabled={submitting}>
                  {submitting ? 'Settling…' : 'Confirm Settlement'}
                </button>
              </div>
            </form>
          </section>
        </div>
      )}

      {/* ===================== VIEW 1: DAILY VIEW ===================== */}
      {activeView === 'overview' && (
        <>
          {/* Private-Wealth Hero Card with Architectural Allocation Ring */}
          <section className="hero-card">
            <div className="hero-top">
              <div style={{ flex: 1, minWidth: 220 }}>
                <div className="card-title">Dynamic 2D · V5A Core + Buybacks (Total Value)</div>
                <div className="hero-nav" style={{ marginTop: 8 }}>
                  {inr(combined.total_nav_inr, 2)}
                </div>
                <div className="kpi-sub" style={{ marginTop: 10 }}>
                  <span className={`pill ${combined.total_pnl_inr >= 0 ? 'pill-shadow' : 'pill-err'} mono`}>
                    {combined.total_pnl_inr >= 0 ? '+' : ''}
                    {inr(combined.total_pnl_inr, 2)} ({pct(combined.total_return_pct)})
                  </span>
                  {combined.capital_in_transit_inr > 0 && (
                    <span className="pill pill-cyan mono">
                      <ArrowRightLeft size={12} /> In Buybacks: {inr(combined.capital_in_transit_inr)}
                    </span>
                  )}
                  <span className="pill mono">
                    Advance Tax: {combined.advance_tax.next_due_date} ({combined.advance_tax.days_remaining}d)
                  </span>
                </div>
              </div>

              {/* Architectural SVG Allocation Ring + Refresh */}
              <div style={{ display: 'flex', alignItems: 'center', gap: 16 }}>
                {allocSegments.length > 0 && (() => {
                  const r = 34;
                  const circ = 2 * Math.PI * r;
                  let offset = 0;
                  return (
                    <svg width="84" height="84" viewBox="0 0 84 84" className="alloc-ring" aria-label="Portfolio allocation ring">
                      <circle cx="42" cy="42" r={r} fill="none" stroke="rgba(255,255,255,0.06)" strokeWidth="7" />
                      {allocSegments.map((s) => {
                        const frac = s.val / totalAlloc;
                        const len = Math.max(0, frac * circ - 2);
                        const dash = `${len} ${circ - len}`;
                        const curOff = offset;
                        offset += frac * circ;
                        return (
                          <circle
                            key={s.label}
                            cx="42"
                            cy="42"
                            r={r}
                            fill="none"
                            stroke={s.color}
                            strokeWidth="7"
                            strokeLinecap="round"
                            strokeDasharray={dash}
                            strokeDashoffset={-curOff}
                            transform="rotate(-90 42 42)"
                          />
                        );
                      })}
                      <text x="42" y="45" textAnchor="middle" fontSize="11" fontWeight="700" fill="var(--text)" fontFamily="var(--mono)">
                        {demat1.holdings_count} pos
                      </text>
                    </svg>
                  );
                })()}
                <button className="btn" onClick={fetchDual}>
                  <RefreshCw size={13} /> Refresh
                </button>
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
                      <strong className="mono" style={{ color: 'var(--text)' }}>
                        {((s.val / totalAlloc) * 100).toFixed(0)}%
                      </strong>
                    </span>
                  ))}
                </div>
              </div>
            )}

            <div className="flow-strip">
              <span>
                <strong style={{ color: 'var(--text)' }}>Account 1 · Zerodha</strong> holds{' '}
                <strong className="mono" style={{ color: 'var(--emerald)' }}>{inr(effectiveArbPool)}</strong> ready cash
              </span>
              <span className="mono" style={{ color: 'var(--gold)', fontSize: 11.5 }}>
                ⇄ {combined.capital_in_transit_inr > 0 ? `${inr(combined.capital_in_transit_inr)} deployed` : '₹0 in transit · Standby'}
              </span>
              <span>
                <strong style={{ color: 'var(--text)' }}>Account 2 · Buybacks</strong> · ₹0 idle cash
              </span>
            </div>
          </section>

          {/* Two Sculptural Plain-English Account Cards */}
          <div className="dual-grid">
            <section className="account-card">
              <div className="card-header">
                <div className="card-title" style={{ display: 'flex', alignItems: 'center', gap: 7 }}>
                  <Layers size={14} color="var(--steel)" /> Account 1 · Zerodha
                </div>
                <span className="badge badge-pod1">V5A Core</span>
              </div>
              <div>
                <div className="account-balance">{inr(demat1.nav_inr, 2)}</div>
                <div className="mono" style={{ fontSize: 12, marginTop: 4, color: demat1.total_return_pct >= 0 ? 'var(--emerald)' : 'var(--crimson)' }}>
                  {pct(demat1.total_return_pct)} all-time · {demat1.holdings_count} holdings
                </div>
              </div>
              <div className="account-rows">
                <div className="account-row">
                  <span className="account-row-label">Cash Ready for Buybacks</span>
                  <strong className="mono" style={{ color: 'var(--emerald)' }}>
                    {inr(effectiveArbPool)} ({effectiveArbPct}%)
                  </strong>
                </div>
                <div className="account-row">
                  <span className="account-row-label">Stocks / Gold</span>
                  <span className="mono">{inr(demat1.pod1_equity_inr)} / {inr(demat1.pod4_gold_inr)}</span>
                </div>
                <div className="account-row">
                  <span className="account-row-label">Monthly Auto-Invest</span>
                  <span className={`badge ${demat1.sip_window_active ? 'badge-pod2' : ''}`}>
                    {demat1.sip_window_active
                      ? `Active · ${inr(demat1.pod2_yieldable_inr)} available`
                      : 'Waiting · Earning ~6.85%'}
                  </span>
                </div>
              </div>
            </section>

            <section className="account-card">
              <div className="card-header">
                <div className="card-title" style={{ display: 'flex', alignItems: 'center', gap: 7 }}>
                  <ShieldCheck size={14} color="var(--emerald)" /> Account 2 · Buybacks
                </div>
                <span className="badge badge-liq">Zero-AMC · ₹0 Idle</span>
              </div>
              <div>
                <div className="account-balance" style={{ color: combined.radar_net_profit_inr >= 0 ? 'var(--text)' : 'var(--crimson)' }}>
                  {combined.capital_in_transit_inr > 0 ? inr(combined.capital_in_transit_inr) : '₹0'}
                </div>
                <div className="mono" style={{ fontSize: 12, marginTop: 4, color: 'var(--text-muted)' }}>
                  {combined.capital_in_transit_inr > 0 ? 'Currently deployed in active buybacks' : 'Standby · Capital stays in Account 1'}
                </div>
              </div>
              <div className="account-rows">
                <div className="account-row">
                  <span className="account-row-label">Net Profit After Tax</span>
                  <strong className="mono" style={{ color: combined.radar_net_profit_inr >= 0 ? 'var(--emerald)' : 'var(--crimson)' }}>
                    {inr(combined.radar_net_profit_inr, 2)}
                  </strong>
                </div>
                <div className="account-row">
                  <span className="account-row-label">Estimated Tax (20.8%)</span>
                  <span className="mono">{inr(combined.radar_tax_inr, 2)}</span>
                </div>
                <div className="account-row">
                  <span className="account-row-label">Deals Tracked</span>
                  <span className="mono">{demat2.active_deals.length} Open · {demat2.total_deals_settled} Completed</span>
                </div>
              </div>
            </section>
          </div>

          {/* Live Portfolio Growth Curve (V5A + Buybacks 2D vs 80/20 & Nifty 50) */}
          {navHistory.length > 0 && <EquityChart history={navHistory} track="DYNAMIC_2D" />}

          {/* Upcoming Buyback Alerts — Strictly Gated: No Log Button When 0 Suggestions */}
          <section className="card">
            <div className="card-header">
              <div className="card-title">Upcoming Buyback Alerts</div>
              <span className="badge">Daily 7:10 PM IST · NSE + BSE</span>
            </div>
            {radar_opportunities.length === 0 ? (
              <div className="empty-radar">
                <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                  <strong style={{ fontSize: 13.5, color: 'var(--text)' }}>No current buyback strategy suggestions</strong>
                  <span style={{ fontSize: 12.5, color: 'var(--text-muted)' }}>
                    The daily 7:10 PM IST scan found 0 qualifying opportunities. Deal logging unlocks automatically when a qualifying buyback appears — until then, your cash stays safely invested in Account 1 earning ~6.85%.
                  </span>
                </div>
                <span className="badge badge-liq">Standing By</span>
              </div>
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                {radar_opportunities.map((opp) => (
                  <div key={opp.key} className="m-row" style={{ flexWrap: 'wrap', gap: 10, padding: '12px 14px', borderRadius: 11, background: 'rgba(255,255,255,0.022)', border: '1px solid var(--border)' }}>
                    <div>
                      <strong className="mono" style={{ fontSize: 14 }}>{opp.symbol}</strong>{' '}
                      <span className={`badge ${opp.passed_gate ? 'badge-liq' : ''}`}>
                        {opp.passed_gate ? 'QUALIFIED' : opp.event_type}
                      </span>
                      <div className="mono" style={{ fontSize: 12, color: 'var(--text-muted)', marginTop: 4 }}>
                        Ex-Date: {opp.ex_date || '—'} · Price: {opp.ltp ? inr(opp.ltp, 2) : '—'}
                        {opp.offer_price ? ` · Offer: ${inr(opp.offer_price, 2)}` : ''}
                        {opp.pan_check.t2_redeem_by ? ` · Redeem by ${opp.pan_check.t2_redeem_by}` : ''}
                      </div>
                    </div>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
                      <div className="mono" style={{ fontSize: 12, textAlign: 'right' }}>
                        Max Safe: <strong style={{ color: 'var(--text)' }}>{inr(opp.pan_check.max_safe_cap_inr)}</strong>
                        {opp.pan_check.pan_overlap_detected && (
                          <div style={{ color: 'var(--amber)', fontSize: 11 }}>
                            Account 1 overlap: {inr(opp.pan_check.demat1_overlap_inr)}
                          </div>
                        )}
                      </div>
                      <button className="btn btn-primary" onClick={() => handlePreFillFromRadar(opp)}>
                        Pre-Fill &amp; Log
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>

          {/* Edge #2: ASBA / UPI Mainboard IPO Radar (QIB >= 25x · Day-3 14:30 IST · Bank ASBA Mandate) */}
          <section className="card">
            <div className="card-header">
              <div className="card-title">ASBA Mainboard IPO Radar (QIB &ge; 25&times;)</div>
              <span className="badge">
                {ipoRadar?.observed_as_of_ist ? `Observed ${ipoRadar.observed_as_of_ist}` : 'Day-3 2:30 PM IST · Bank ASBA'}
              </span>
            </div>
            {ipoErr && (
              <div style={{ marginBottom: 10, padding: '8px 12px', borderRadius: 8, background: 'rgba(245, 158, 11, 0.08)', border: '1px solid rgba(245, 158, 11, 0.3)', fontSize: 12, color: 'var(--amber)' }}>
                {ipoErr}
              </div>
            )}
            {!ipoRadar || ipoRadar.qualifying.length === 0 ? (
              <div className="empty-radar">
                <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                  <strong style={{ fontSize: 13.5, color: 'var(--text)' }}>
                    No qualifying Mainboard IPOs (QIB &ge; 25&times;) open today
                  </strong>
                  <span style={{ fontSize: 12.5, color: 'var(--text-muted)' }}>
                    {ipoRadar && ipoRadar.watching.length > 0
                      ? `Watching ${ipoRadar.watching.length} open Mainboard IPO(s) below the 25× institutional gate. Blocks ₹15,000 in bank savings via UPI ASBA (₹0 Demat lockup) only on Day-3 2:30 PM IST when QIB >= 25×.`
                      : 'Automatically scans Mainboard IPOs daily at 2:30 PM IST (SME excluded) and archives timestamped snapshots. Blocks ₹15,000 in bank via UPI ASBA (₹0 Demat lockup); exit at Listing Open.'}
                  </span>
                </div>
                <span className="badge badge-liq">Standing By</span>
              </div>
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                {ipoRadar.qualifying.map((ipo) => (
                  <div key={ipo.company} className="m-row" style={{ flexWrap: 'wrap', gap: 10, padding: '12px 14px', borderRadius: 11, background: 'rgba(214, 179, 106, 0.06)', border: '1px solid rgba(214, 179, 106, 0.32)' }}>
                    <div>
                      <strong style={{ fontSize: 14 }}>{ipo.company}</strong>{' '}
                      <span className="badge badge-pod2">{ipo.is_day3 ? 'DAY-3 ACTION' : 'QIB >= 25×'}</span>
                      <div className="mono" style={{ fontSize: 12, color: 'var(--text-muted)', marginTop: 4 }}>
                        QIB: <strong style={{ color: 'var(--emerald)' }}>{ipo.qib_x.toFixed(1)}×</strong> · Retail: {ipo.rii_x.toFixed(1)}× (~{ipo.est_allot_pct.toFixed(1)}% proxy odds) · Closes: {ipo.close_date}
                      </div>
                    </div>
                    <div className="mono" style={{ fontSize: 12, textAlign: 'right' }}>
                      <strong style={{ color: 'var(--text)' }}>₹15,000 Bank ASBA</strong>
                      <div style={{ color: 'var(--text-muted)', fontSize: 11 }}>Blocked in bank · ₹0 Demat cash</div>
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
              <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                {demat2.active_deals.map((d) => (
                  <div key={d.deal_id} className="m-row" style={{ flexWrap: 'wrap', gap: 10, padding: '12px 14px', background: 'rgba(255,255,255,0.02)', borderRadius: 10, border: '1px solid var(--border)' }}>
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
              <div className="card-title">Account 1 · Zerodha Holdings ({demat1.holdings.length})</div>
              <span className="badge badge-pod1">Tap any stock for LTCG details</span>
            </div>
            {demat1.holdings.length === 0 ? (
              <div style={{ padding: '14px 0', color: 'var(--text-muted)', fontSize: 13 }}>No open holdings synced yet.</div>
            ) : (
              <>
                <div className="desktop-table">
                  <table className="tbl">
                    <thead>
                      <tr>
                        <th>Stock / Fund</th>
                        <th>Role</th>
                        <th className="num">Qty</th>
                        <th className="num">LTP</th>
                        <th className="num">Value</th>
                        <th className="num">P&amp;L</th>
                      </tr>
                    </thead>
                    <tbody>
                      {demat1.holdings.map((h) => (
                        <tr
                          key={`${h.symbol}-${h.pod}`}
                          onClick={() => onSelectHolding?.(h)}
                          style={{ cursor: onSelectHolding ? 'pointer' : undefined }}
                        >
                          <td><strong className="mono">{h.symbol}</strong></td>
                          <td><span className="badge">{plainBucket(h.pod)}</span></td>
                          <td className="num mono">{h.qty}</td>
                          <td className="num mono">{inr(h.ltp, 2)}</td>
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

                <div className="mobile-cards">
                  {demat1.holdings.map((h) => (
                    <div
                      key={`${h.symbol}-${h.pod}`}
                      className="m-card"
                      onClick={() => onSelectHolding?.(h)}
                      style={{ cursor: onSelectHolding ? 'pointer' : undefined }}
                    >
                      <div className="m-row">
                        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                          <strong className="mono" style={{ fontSize: 14 }}>{h.symbol}</strong>
                          <span className="badge">{plainBucket(h.pod)}</span>
                        </div>
                        <span className={`mono ${h.pnl_inr >= 0 ? 'pos' : 'neg'}`} style={{ fontWeight: 700, fontSize: 13 }}>
                          {h.pnl_inr >= 0 ? '+' : ''}
                          {inr(h.pnl_inr)} ({pct(h.pnl_pct)})
                        </span>
                      </div>
                      <div className="m-row mono" style={{ fontSize: 11.5, color: 'var(--text-muted)' }}>
                        <span>{h.qty} sh · LTP {inr(h.ltp, 2)}</span>
                        <span>Value {inr(h.value_inr)}</span>
                      </div>
                    </div>
                  ))}
                </div>
              </>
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
              <div className="card-title">Buyback Audit History ({demat2.blotter_count} Entries)</div>
              <span className="badge">Tamper-Proof</span>
            </div>
            {(demat2.blotter || []).length === 0 ? (
              <div style={{ padding: '14px 0', color: 'var(--text-muted)', fontSize: 13 }}>No buyback entries logged yet.</div>
            ) : (
              <div className="table-wrap" style={{ marginTop: 10 }}>
                <table className="tbl">
                  <thead>
                    <tr>
                      <th>Date</th>
                      <th>Action</th>
                      <th>Stock</th>
                      <th className="num">Amount / Net P&amp;L</th>
                      <th className="num">Audit Hash</th>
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
              <div className="card-title">Account 1 · Recent Trades ({v5aBlotter.length})</div>
              <span className="badge badge-pod1">Zerodha</span>
            </div>
            {v5aBlotter.length === 0 ? (
              <div style={{ padding: '14px 0', color: 'var(--text-muted)', fontSize: 13 }}>No Zerodha trades recorded yet.</div>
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
              <div className="card-title">Dual Demat Safety &amp; Tax Rules</div>
              <span className="badge">Active Rules</span>
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8, marginTop: 10, fontSize: 13, color: 'var(--text-muted)' }}>
              <div>1. <strong>Separate Demat Accounts:</strong> Keeping Core stocks in Account 1 (Zerodha) and Buybacks in Account 2 (Zero-AMC) prevents FIFO tax lot collisions.</div>
              <div>2. <strong>SEBI ₹2,00,000 PAN Limit:</strong> Safe buyback cap is automatically checked across both accounts as <code>min(₹1.85L, ₹1.95L − Account 1 overlap)</code>.</div>
              <div>3. <strong>4–5 Day Cash Lead Time:</strong> Redeem Arbitrage MF 4–5 trading days before Ex-Date so bank transfer settles in time for Account 2.</div>
              <div>4. <strong>Immediate Unaccepted Exit:</strong> Sell 100% of returned unaccepted buyback shares immediately to offset STCG with STCL — never cross March 31.</div>
            </div>
          </section>
        </>
      )}
    </div>
  );
};
