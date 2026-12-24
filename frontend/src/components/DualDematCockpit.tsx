import React, { useCallback, useEffect, useState } from 'react';
import { AlertTriangle, ArrowRightLeft, Calculator, CheckCircle2, Layers, Plus, RefreshCw, ShieldCheck } from 'lucide-react';
import type { Holding } from '../types';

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
  };
  radar_opportunities: RadarOpp[];
}

const inr = (v: number, digits = 0) =>
  '₹' + Number(v || 0).toLocaleString('en-IN', { minimumFractionDigits: digits, maximumFractionDigits: digits });

const pct = (v: number) => `${v >= 0 ? '+' : ''}${Number(v || 0).toFixed(2)}%`;

interface Props {
  onToast: (msg: string) => void;
}

export const DualDematCockpit: React.FC<Props> = ({ onToast }) => {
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

  // Settle Modal State
  const [settlingDeal, setSettlingDeal] = useState<DualDeal | null>(null);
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
        text: 'ACTION REQUIRED · Active Buyback crosses March 31 FY boundary — exit unaccepted shares before Mar 31!',
      }
    : passedOpp
      ? {
          level: 'warn',
          text: `RADAR ALERT · ${passedOpp.symbol} passed gate (Safe Cap ${inr(passedOpp.pan_check.max_safe_cap_inr)})${
            passedOpp.pan_check.t2_redeem_by ? ` — Redeem Arb MF by ${passedOpp.pan_check.t2_redeem_by}` : ''
          }`,
        }
      : demat2.active_deals.length > 0
        ? {
            level: 'info',
            text: `MONITORING · ${demat2.active_deals.length} active deal(s) in Demat 2 (${inr(combined.capital_in_transit_inr)} in transit). Sell unaccepted shares immediately on return.`,
          }
        : {
            level: 'clear',
            text: 'ALL CLEAR · No Radar deadlines today — Demat 1 compounding in V5A Core + 6.85% Arbitrage MF.',
          };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      {/* Today's Action Banner (3-Second Ritual) */}
      <div className={`action-banner action-${actionBanner.level}`}>
        <span>{actionBanner.text}</span>
        {passedOpp && (
          <button className="btn btn-primary" onClick={() => handlePreFillFromRadar(passedOpp)} style={{ padding: '4px 10px', fontSize: 12 }}>
            Pre-Fill {passedOpp.symbol}
          </button>
        )}
      </div>

      {/* Visual Demat 1 <-> Demat 2 Capital-Flow Bridge */}
      <div className="flow-bridge">
        <div className="flow-node">
          <div className="flow-label">DEMAT 1 · ZERODHA</div>
          <div className="flow-val mono">{inr(demat1.nav_inr)}</div>
          <div className="flow-sub">V5A Core (0× CNC)</div>
        </div>
        <div className="flow-arrow mono">→ Arb MF {inr(demat1.available_arb_mf_inr)} ⇄</div>
        <div className="flow-node">
          <div className="flow-label">DEMAT 2 · ZERO-AMC</div>
          <div className="flow-val mono">{combined.capital_in_transit_inr > 0 ? inr(combined.capital_in_transit_inr) : '₹0 Standby'}</div>
          <div className="flow-sub">Special-Situations Radar</div>
        </div>
      </div>
      {/* Unified 2-Demat Hero Bar */}
      <section className="hero-card">
        <div className="hero-top">
          <div>
            <div className="card-title">
              DUAL DEMAT · DYNAMIC 2D ARCHITECTURE (100% V5A CORE + SPECIAL-SITUATIONS RADAR)
            </div>
            <div className="hero-nav" style={{ marginTop: 6 }}>
              {inr(combined.total_nav_inr, 2)}
            </div>
            <div className="kpi-sub mono" style={{ marginTop: 6, flexWrap: 'wrap', gap: 8 }}>
              <span className={`pill ${combined.total_pnl_inr >= 0 ? 'pill-shadow' : 'pill-err'}`}>
                {combined.total_pnl_inr >= 0 ? '+' : ''}
                {inr(combined.total_pnl_inr, 2)} ({pct(combined.total_return_pct)})
              </span>
              <span className="pill pill-cyan">
                <ArrowRightLeft size={12} /> In Transit: {inr(combined.capital_in_transit_inr)}
              </span>
              <span className="pill">
                Advance Tax {combined.advance_tax.quarter_label}: {combined.advance_tax.next_due_date} (
                {combined.advance_tax.days_remaining}d)
              </span>
            </div>
          </div>

          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
            <button className="btn" onClick={fetchDual}>
              <RefreshCw size={13} /> Refresh
            </button>
            <button className="btn btn-primary" onClick={() => setShowLogForm((v) => !v)}>
              <Plus size={13} /> {showLogForm ? 'Close Form' : 'Log Radar Deal'}
            </button>
          </div>
        </div>
      </section>

      {/* Side-by-Side Demat 1 & Demat 2 Cards */}
      <div className="dual-grid">
        {/* Demat 1: Zerodha V5A Core */}
        <section className="card">
          <div className="card-header">
            <div className="card-title" style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
              <Layers size={14} /> {demat1.label}
            </div>
            <span className="badge badge-pod1">0× CNC · FIFO Isolated</span>
          </div>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8, marginTop: 10 }}>
            <div className="m-row">
              <span>Live NAV</span>
              <strong className="mono">{inr(demat1.nav_inr, 2)} ({pct(demat1.total_return_pct)})</strong>
            </div>
            <div className="m-row">
              <span>Available Arbitrage MF Pool</span>
              <strong className="mono" style={{ color: 'var(--emerald)' }}>
                {inr(demat1.available_arb_mf_inr)} ({demat1.available_arb_mf_pct}%)
              </strong>
            </div>
            <div className="m-row">
              <span>Pod 1 Equity / Pod 4 Gold</span>
              <span className="mono">
                {inr(demat1.pod1_equity_inr)} / {inr(demat1.pod4_gold_inr)}
              </span>
            </div>
            <div className="m-row">
              <span>[T-2, T+5] SIP Window (Pod 2)</span>
              <span className={`badge ${demat1.sip_window_active ? 'badge-pod2' : ''}`}>
                {demat1.sip_window_active
                  ? `ACTIVE · Yieldable ${inr(demat1.pod2_yieldable_inr)}`
                  : 'Inactive (Cash in Arb MF)'}
              </span>
            </div>
          </div>
        </section>

        {/* Demat 2: Zero-AMC Special-Situations Radar */}
        <section className="card">
          <div className="card-header">
            <div className="card-title" style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
              <ShieldCheck size={14} /> {demat2.label}
            </div>
            <span className="badge badge-liq">₹0 Idle · Dynamic Borrow</span>
          </div>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8, marginTop: 10 }}>
            <div className="m-row">
              <span>Active Borrowed Capital</span>
              <strong className="mono">{inr(combined.capital_in_transit_inr)}</strong>
            </div>
            <div className="m-row">
              <span>Realized Net Post-Tax Profit</span>
              <strong className="mono" style={{ color: combined.radar_net_profit_inr >= 0 ? 'var(--emerald)' : 'var(--crimson)' }}>
                {inr(combined.radar_net_profit_inr, 2)}
              </strong>
            </div>
            <div className="m-row">
              <span>Post-Budget 2026 STCG Accrued (20.8%)</span>
              <span className="mono">{inr(combined.radar_tax_inr, 2)}</span>
            </div>
            <div className="m-row">
              <span>Deals Open / Settled (SHA-256 Blotter)</span>
              <span className="mono">
                {demat2.active_deals.length} Open · {demat2.total_deals_settled} Settled ({demat2.blotter_count} entries)
              </span>
            </div>
          </div>
        </section>
      </div>

      {/* Interactive PAN-Level Safe Deal Logger */}
      {showLogForm && (
        <section className="card" style={{ borderColor: 'var(--cyan)' }}>
          <div className="card-header">
            <div className="card-title" style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
              <Calculator size={14} /> Log Paper/Tracking Radar Deal (PAN-Level ₹2,00,000 Guard)
            </div>
            <span className="badge">PAPER SHADOW ONLY</span>
          </div>
          <form onSubmit={handleLogDeal} className="dual-form-grid" style={{ marginTop: 12 }}>
            <input
              className="input"
              placeholder="NSE Symbol (e.g. TCS)"
              value={sym}
              onChange={(e) => setSym(e.target.value)}
              required
            />
            <select
              className="input"
              value={dealType}
              onChange={(e) => setDealType(e.target.value as 'TENDER_BUYBACK' | 'DEMERGER_SPINOFF')}
            >
              <option value="TENDER_BUYBACK">Fixed-Price Tender Buyback (&lt; ₹2L)</option>
              <option value="DEMERGER_SPINOFF">Index-Exclusion Demerger Spin-Off</option>
            </select>
            <input
              className="input"
              type="number"
              step="0.05"
              placeholder="Buy Price (₹)"
              value={buyPrice}
              onChange={(e) => setBuyPrice(e.target.value)}
              required
            />
            <input
              className="input"
              type="number"
              step="0.05"
              placeholder="Offer Price (₹, optional)"
              value={offerPrice}
              onChange={(e) => setOfferPrice(e.target.value)}
            />
            <input
              className="input"
              type="number"
              placeholder={maxSafeQty > 0 ? `Qty (Max Safe: ${maxSafeQty})` : 'Quantity'}
              value={qty}
              onChange={(e) => setQty(e.target.value)}
              required
            />
            <input
              className="input"
              type="date"
              value={exDate}
              onChange={(e) => setExDate(e.target.value)}
              required
            />
            <div style={{ gridColumn: '1 / -1', display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 10 }}>
              <div className="mono" style={{ fontSize: 12, color: demat1Overlap > 0 ? 'var(--amber)' : 'var(--text-muted)' }}>
                {symClean
                  ? `PAN Check (${symClean}): Demat 1 holds ${inr(demat1Overlap)} → Max Safe Demat 2 Cap = ${inr(maxSafeCap)}${maxSafeQty > 0 ? ` (${maxSafeQty} sh)` : ''}`
                  : 'Enter symbol & buy price to run live PAN-level SEBI ₹2L overlap check.'}
              </div>
              <button className="btn btn-primary" type="submit" disabled={submitting}>
                {submitting ? 'Saving…' : 'Confirm Paper Deal'}
              </button>
            </div>
          </form>
        </section>
      )}

      {/* Active Deals in Demat 2 */}
      {demat2.active_deals.length > 0 && (
        <section className="card">
          <div className="card-header">
            <div className="card-title">Active Radar Deals in Demat 2</div>
            <span className="badge badge-pod2">Sell Unaccepted Shares Immediately on Return</span>
          </div>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 10, marginTop: 10 }}>
            {demat2.active_deals.map((d) => (
              <div key={d.deal_id} className="m-row" style={{ flexWrap: 'wrap', gap: 10, padding: '10px 12px', background: 'rgba(255,255,255,0.02)', borderRadius: 8 }}>
                <div>
                  <strong className="mono">{d.symbol}</strong>{' '}
                  <span className="badge">{d.deal_type === 'TENDER_BUYBACK' ? 'BUYBACK' : 'DEMERGER'}</span>
                  <div className="mono" style={{ fontSize: 12, color: 'var(--text-muted)', marginTop: 4 }}>
                    {d.qty} sh @ {inr(d.buy_price, 2)} = {inr(d.deployed_inr)} · Ex: {d.ex_date}
                    {d.offer_price ? ` · Offer: ${inr(d.offer_price, 2)}` : ''}
                  </div>
                  {d.fy_boundary_warning && (
                    <div style={{ fontSize: 11, color: 'var(--amber)', marginTop: 4, display: 'flex', alignItems: 'center', gap: 4 }}>
                      <AlertTriangle size={12} /> March 31 FY-Boundary Warning: Exit unaccepted shares before Mar 31!
                    </div>
                  )}
                </div>
                <button
                  className="btn btn-primary"
                  onClick={() => {
                    setSettlingDeal(d);
                    setAccQty(String(Math.round(d.qty * 0.5)));
                    setAccPrice(String(d.offer_price || d.buy_price));
                    setUnaccPrice(String((d.buy_price * 0.95).toFixed(2)));
                  }}
                >
                  <CheckCircle2 size={13} /> Settle & Return to Demat 1
                </button>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* Settle Deal Form */}
      {settlingDeal && (
        <section className="card" style={{ borderColor: 'var(--emerald)' }}>
          <div className="card-header">
            <div className="card-title">Settle {settlingDeal.symbol} & Return Principal + Profit to Demat 1</div>
            <button className="btn" onClick={() => setSettlingDeal(null)}>Cancel</button>
          </div>
          <form onSubmit={handleSettleDeal} className="dual-form-grid" style={{ marginTop: 12 }}>
            <input className="input" type="number" placeholder="Accepted Qty" value={accQty} onChange={(e) => setAccQty(e.target.value)} required />
            <input className="input" type="number" step="0.05" placeholder="Accepted Offer Price (₹)" value={accPrice} onChange={(e) => setAccPrice(e.target.value)} required />
            <input className="input" type="number" step="0.05" placeholder="Unaccepted Exit Price (₹)" value={unaccPrice} onChange={(e) => setUnaccPrice(e.target.value)} required />
            <button className="btn btn-primary" type="submit" disabled={submitting}>
              {submitting ? 'Settling…' : 'Confirm Settlement'}
            </button>
          </form>
        </section>
      )}

      {/* Live Radar Opportunities Feed (19:10 IST / /radar) */}
      <section className="card">
        <div className="card-header">
          <div className="card-title">Special-Situations Radar Feed (19:10 IST Daily · /radar)</div>
          <span className="badge">PAN-Checked vs Demat 1</span>
        </div>
        {radar_opportunities.length === 0 ? (
          <div style={{ padding: '18px 0', color: 'var(--text-muted)', fontSize: 13 }}>
            No qualifying Post-Budget 2026 Tender Buybacks (&Delta; &ge; 12%, p &ge; 45%) or Demergers logged yet. Demat 2 stays cleanly at ₹0 idle while Demat 1 compounds in V5A Core + 6.85% Arbitrage MF.
          </div>
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8, marginTop: 10 }}>
            {radar_opportunities.map((opp) => (
              <div key={opp.key} className="m-row" style={{ flexWrap: 'wrap', gap: 8, padding: '8px 0', borderBottom: '1px solid var(--border)' }}>
                <div>
                  <strong className="mono">{opp.symbol}</strong>{' '}
                  <span className={`badge ${opp.passed_gate ? 'badge-pod1' : ''}`}>
                    {opp.passed_gate ? 'PASSED GATE' : opp.event_type}
                  </span>
                  <div className="mono" style={{ fontSize: 12, color: 'var(--text-muted)', marginTop: 2 }}>
                    Ex: {opp.ex_date || '—'} · LTP: {opp.ltp ? inr(opp.ltp, 2) : '—'}
                    {opp.offer_price ? ` · Offer: ${inr(opp.offer_price, 2)}` : ''}
                    {opp.pan_check.t2_redeem_by ? ` · Redeem Arb MF by ${opp.pan_check.t2_redeem_by}` : ''}
                  </div>
                </div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                  <div className="mono" style={{ fontSize: 12, textAlign: 'right' }}>
                    Safe Cap: <strong>{inr(opp.pan_check.max_safe_cap_inr)}</strong>
                    {opp.pan_check.pan_overlap_detected && (
                      <div style={{ color: 'var(--amber)', fontSize: 11 }}>
                        Demat 1 overlap: {inr(opp.pan_check.demat1_overlap_inr)}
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
    </div>
  );
};
