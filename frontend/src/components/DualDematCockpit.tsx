import React, { useCallback, useEffect, useRef, useState } from 'react';
import { AlertTriangle, Calculator, CheckCircle2, RefreshCw } from 'lucide-react';
import type { ApiState, BlotterEntry, Holding, NavPoint, TrackKey } from '../types';
import { HeroPerformanceCanvas } from './HeroPerformanceCanvas';
import { CapitalFlowGuide, type CapitalFlowPlan, type CapitalFlowTransferPreset } from './CapitalFlowGuide';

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
  pan_cap_inr?: number;
  cash_cap_inr?: number;
  cash_constrained?: boolean;
  max_safe_cap_inr: number;
  max_safe_qty: number;
  max_safe_deploy_inr: number;
  t2_redeem_by: string | null;
  redeem_window_missed?: boolean;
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
  lifecycle?: {
    stage: string;
    stage_index: number;
    can_settle: boolean;
    est_tender_open: string | null;
    est_tender_close: string | null;
    est_settlement_date: string | null;
    next_action: string;
  };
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
  already_logged?: boolean;
  logged_deployed_inr?: number;
  logged_qty?: number;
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
  pan_tax?: {
    demat1_gross_stcg_inr: number;
    demat1_gross_stcl_inr: number;
    demat2_accepted_gain_inr: number;
    demat2_unaccepted_loss_inr: number;
    pan_gross_stcg_inr: number;
    pan_gross_stcl_inr: number;
    sec70_stcl_offset_inr: number;
    net_taxable_stcg_inr: number;
    est_pan_stcg_tax_inr: number;
    tax_saved_via_sec70_inr: number;
    stcg_rate_assumption_pct: number;
    scenario_note?: string;
  };
  cash_transfers?: {
    transfer_id: string;
    date: string;
    direction: string;
    amount_inr: number;
    note?: string;
  }[];
  capital_flow?: CapitalFlowPlan;
  radar_opportunities: RadarOpp[];
}

const inr = (v: number, digits = 0) =>
  '₹' + Number(v || 0).toLocaleString('en-IN', { minimumFractionDigits: digits, maximumFractionDigits: digits });

const pct = (v: number) => `${v >= 0 ? '+' : ''}${Number(v || 0).toFixed(2)}%`;

interface Props {
  activeView: 'overview' | 'positions' | 'blotter' | 'tax';
  apiState?: ApiState | null;
  v5aBlotter?: BlotterEntry[];
  navHistory?: NavPoint[];
  refreshNonce?: number;
  onSelectHolding?: (h: Holding) => void;
  onSelectTrack?: (t: TrackKey) => void;
  onNavigate?: (v: 'overview' | 'positions' | 'blotter' | 'tax') => void;
  onDualMutated?: () => void;
  onToast: (msg: string) => void;
}

export const DualDematCockpit: React.FC<Props> = ({
  activeView,
  apiState = null,
  v5aBlotter = [],
  navHistory = [],
  refreshNonce = 0,
  onSelectHolding,
  onSelectTrack,
  onNavigate,
  onDualMutated,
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
  const [dealType, setDealType] = useState<'TENDER_BUYBACK'>('TENDER_BUYBACK');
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

  // Inter-Account Cash Transfer Modal State
  const [showTransferForm, setShowTransferForm] = useState(false);
  const [xferDir, setXferDir] = useState<'DEMAT1_TO_BANK' | 'BANK_TO_DEMAT2' | 'DEMAT2_TO_BANK' | 'BANK_TO_DEMAT1'>('DEMAT1_TO_BANK');
  const [xferAmt, setXferAmt] = useState('');
  const [xferNote, setXferNote] = useState('');

  const todayIst = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kolkata' }).format(new Date());

  // Lock background scroll & support Escape key while any modal sheet is open
  useEffect(() => {
    const anyModal = showLogForm || Boolean(settlingDeal) || showTransferForm;
    if (!anyModal) return;
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setShowLogForm(false);
        setSettlingDeal(null);
        setShowTransferForm(false);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => {
      document.body.style.overflow = prevOverflow;
      window.removeEventListener('keydown', onKey);
    };
  }, [showLogForm, settlingDeal, showTransferForm]);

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

  // Live PAN-Level Overlap + Account 1 Idle Cash Cap Calculator for the Deal Form
  const symClean = sym.trim().toUpperCase();
  const ltpNum = parseFloat(buyPrice) || 0;
  const demat1Overlap = (dual?.demat1.holdings || [])
    .filter((h) => h.symbol.toUpperCase() === symClean)
    .reduce((acc, h) => acc + Number(h.value_inr || 0), 0);
  const existingD2Overlap = (dual?.demat2.active_deals || [])
    .filter((d) => d.symbol.toUpperCase() === symClean)
    .reduce((acc, d) => acc + Number(d.deployed_inr || 0), 0);
  const liveIdleCash = Math.max(
    0,
    Number(dual?.demat1.available_arb_mf_inr || 0) - Number(dual?.combined.capital_in_transit_inr || 0),
  );
  const panSafeCap = Math.max(0, Math.min(185_000, 195_000 - demat1Overlap - existingD2Overlap));
  const maxSafeCap = Math.max(0, Math.min(panSafeCap, liveIdleCash));
  const maxSafeQty = ltpNum > 0 ? Math.floor(maxSafeCap / ltpNum) : 0;

  const handlePreFillFromRadar = (opp: RadarOpp) => {
    if (opp.already_logged) {
      onToast(`${opp.symbol} is already logged in Account 2 — manage it under Holdings.`);
      return;
    }
    if (opp.pan_check.max_safe_qty <= 0) {
      onToast(`Insufficient idle cash in Account 1 (${inr(liveIdleCash)}) to fund ${opp.symbol}.`);
      return;
    }
    setSym(opp.symbol);
    setDealType('TENDER_BUYBACK');
    setBuyPrice(opp.ltp ? String(opp.ltp) : '');
    setOfferPrice(opp.offer_price ? String(opp.offer_price) : '');
    setQty(String(opp.pan_check.max_safe_qty));
    setExDate(opp.ex_date || '');
    setShowLogForm(true);
    onToast(
      `Pre-filled ${opp.symbol}: ${opp.pan_check.max_safe_qty} sh (${inr(opp.pan_check.max_safe_deploy_inr)})`,
    );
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
        onDualMutated?.();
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
    const parsedAcc = parseInt(accQty, 10);
    if (!Number.isInteger(parsedAcc) || parsedAcc < 0 || parsedAcc > settlingDeal.qty) {
      onToast(`Accepted shares must be an integer between 0 and ${settlingDeal.qty}.`);
      return;
    }
    const unaccQty = settlingDeal.qty - parsedAcc;
    const parsedAccPx = parsedAcc > 0 ? parseFloat(accPrice) : 0;
    const parsedUnaccPx = unaccQty > 0 ? parseFloat(unaccPrice) : 0;
    if (parsedAcc > 0 && (!(parsedAccPx > 0) || !Number.isFinite(parsedAccPx))) {
      onToast('Enter a valid Accepted Offer Price (> ₹0).');
      return;
    }
    if (unaccQty > 0 && (!(parsedUnaccPx > 0) || !Number.isFinite(parsedUnaccPx))) {
      onToast('Enter a valid Unaccepted Exit Price (> ₹0).');
      return;
    }
    setSubmitting(true);
    try {
      const r = await fetch('/api/dual_demat/settle', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          deal_id: settlingDeal.deal_id,
          accepted_qty: parsedAcc,
          accepted_price: parsedAccPx,
          unaccepted_exit_price: parsedUnaccPx,
        }),
      });
      if (r.status === 401) {
        window.location.href = '/login';
        return;
      }
      const j = await r.json().catch(() => ({ ok: false, error: `HTTP ${r.status}` }));
      if (j.ok) {
        setDual(j.dual_state);
        setSettlingDeal(null);
        onDualMutated?.();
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
      if (r.status === 401) {
        window.location.href = '/login';
        return;
      }
      const j = await r.json().catch(() => ({ ok: false, error: `HTTP ${r.status}` }));
      if (j.ok) {
        setDual(j.dual_state);
        onDualMutated?.();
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

  const handleRecordTransfer = async (e: React.FormEvent) => {
    e.preventDefault();
    const amt = parseFloat(xferAmt);
    if (!(amt > 0) || !Number.isFinite(amt)) {
      onToast('Enter a valid transfer amount (> ₹0).');
      return;
    }
    setSubmitting(true);
    try {
      const r = await fetch('/api/dual_demat/transfer', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ direction: xferDir, amount_inr: amt, note: xferNote.trim() }),
      });
      if (r.status === 401) {
        window.location.href = '/login';
        return;
      }
      const j = await r.json().catch(() => ({ ok: false, error: `HTTP ${r.status}` }));
      if (j.ok) {
        setDual(j.dual_state);
        setShowTransferForm(false);
        setXferAmt('');
        setXferNote('');
        onDualMutated?.();
        onToast(`Recorded ${xferDir} transfer (${inr(amt, 2)})`);
      } else {
        onToast(`Transfer error: ${j.error}`);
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

  const { combined, demat1, demat2, radar_opportunities, pan_tax, cash_transfers } = dual;
  const passedOpp = radar_opportunities.find((o) => o.passed_gate && !o.already_logged && o.pan_check.max_safe_qty > 0);
  const day3Ipo = ipoRadar?.qualifying.find((i) => i.is_day3);
  const hasFyWarn = demat2.active_deals.some((d) => d.fy_boundary_warning);
  const urgentTax = combined.advance_tax.days_remaining <= 14;

  const urgentBanner = hasFyWarn
    ? {
        level: 'warn',
        text: 'Action required — an active buyback crosses the March 31 tax year boundary. Sell unaccepted shares before Mar 31.',
      }
    : passedOpp
      ? {
          level: 'warn',
          text: `Buyback alert: ${passedOpp.symbol} (Fundable ${inr(passedOpp.pan_check.max_safe_deploy_inr)})${
            passedOpp.pan_check.t2_redeem_by && !passedOpp.pan_check.redeem_window_missed
              ? ` — redeem Arbitrage MF by ${passedOpp.pan_check.t2_redeem_by}`
              : ''
          }`,
        }
      : day3Ipo
        ? {
            level: 'warn',
            text: `Day-3 ASBA IPO alert: ${day3Ipo.company} (QIB ${day3Ipo.qib_x.toFixed(1)}×) — approve ₹15,000 bank UPI mandate before 14:30 IST`,
          }
        : urgentTax
          ? {
              level: 'info',
              text: `Advance Tax (${combined.advance_tax.quarter_label}) due in ${combined.advance_tax.days_remaining}d (${combined.advance_tax.next_due_date}).`,
            }
          : null;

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
  const projectedPanInr = demat1Overlap + existingD2Overlap + plannedBuyInr;
  const exceedsIdleCash = plannedBuyInr > effectiveArbPool + 1;
  const panUsagePct = Math.min(100, (projectedPanInr / 200_000) * 100);
  const panBarColor =
    projectedPanInr >= 200_000 || exceedsIdleCash
      ? 'var(--crimson)'
      : projectedPanInr > 185_000
        ? 'var(--amber)'
        : 'var(--emerald)';

  const plainBucket = (pod: string) => {
    const u = (pod || '').toUpperCase();
    if (u.includes('GOLD')) return 'Gold';
    if (u.includes('ARB') || u.includes('LIQUID')) return 'Arbitrage MF';
    if (u.includes('POD2')) return 'Monthly Auto-Invest';
    return 'Core Stock';
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 22 }}>
      {/* Contextual-Only Action Banner (Hidden on quiet days) */}
      {urgentBanner && (
        <div className={`action-banner action-${urgentBanner.level}`}>
          <span>{urgentBanner.text}</span>
          {passedOpp && (
            <button className="btn btn-primary" onClick={() => handlePreFillFromRadar(passedOpp)}>
              Pre-Fill {passedOpp.symbol}
            </button>
          )}
        </div>
      )}

      {/* Modal Sheet: Guided Buyback Logger — STRICTLY gated to active unlogged Radar suggestions */}
      {showLogForm && radar_opportunities.length > 0 && (
        <div className="sheet-backdrop" onClick={() => setShowLogForm(false)}>
          <section className="sheet-panel" onClick={(e) => e.stopPropagation()} role="dialog" aria-label="Log Buyback Deal">
            <div className="card-header">
              <div className="card-title" style={{ display: 'flex', alignItems: 'center', gap: 7 }}>
                <Calculator size={14} color="var(--gold)" /> Log Tender Buyback · Dynamic Cash &amp; ₹2L Guard
              </div>
              <button className="btn" type="button" onClick={() => setShowLogForm(false)}>Close</button>
            </div>

            <div className="guide-steps">
              <div className="guide-step">
                <span className="guide-num">1</span>
                <span>Only unencumbered Account 1 idle cash ({inr(effectiveArbPool)}) is used — V5A Core equities stay untouched.</span>
              </div>
              <div className="guide-step">
                <span className="guide-num">2</span>
                <span>
                  Buy in Account 2 within fundable cap
                  {symClean && maxSafeQty > 0 ? `: up to ${maxSafeQty} sh (${inr(maxSafeCap)})` : ' (capped by idle cash & ₹1.85L PAN limit)'}.
                </span>
              </div>
              <div className="guide-step">
                <span className="guide-num">3</span>
                <span>Tender on broker Console &amp; sell 100% of unaccepted shares immediately on return.</span>
              </div>
            </div>

            {/* Real-Time SEBI ₹2,00,000 PAN Limit + Account 1 Idle Cash Guard */}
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
              <div className="m-row" style={{ fontSize: 11.5, color: 'var(--text-dim)', flexWrap: 'wrap', gap: 6 }}>
                <span>Account 1 idle cash: <strong style={{ color: exceedsIdleCash ? 'var(--crimson)' : 'var(--emerald)' }}>{inr(effectiveArbPool)}</strong></span>
                <span>
                  Max fundable: <strong style={{ color: 'var(--text)' }}>{inr(maxSafeCap)}</strong>
                  {maxSafeQty > 0 ? ` (${maxSafeQty} sh)` : ''}
                </span>
              </div>
              {exceedsIdleCash && (
                <div style={{ fontSize: 11.5, color: 'var(--crimson)', marginTop: 4 }}>
                  Order ({inr(plannedBuyInr)}) exceeds Account 1 idle cash ({inr(effectiveArbPool)}). Reduce quantity so V5A Core equities are not liquidated.
                </div>
              )}
              {!exceedsIdleCash && projectedPanInr > 185_000 && projectedPanInr < 200_000 && (
                <div style={{ fontSize: 11.5, color: 'var(--amber)', marginTop: 4 }}>
                  Above ₹1,85,000 safety buffer — a pre-Record-Date rally could breach the SEBI ₹2,00,000 small-shareholder cap.
                </div>
              )}
            </div>

            <form onSubmit={handleLogDeal} className="dual-form-grid">
              <label className="field-label">
                <span>NSE Symbol (Radar-Locked)</span>
                <input className="input mono" value={sym} readOnly style={{ opacity: 0.85, cursor: 'default' }} required />
              </label>
              <label className="field-label">
                <span>Strategy Sleeve</span>
                <input className="input" value="Tender Buyback (< ₹2L SEBI Quota)" readOnly style={{ opacity: 0.85, cursor: 'default' }} />
              </label>
              <label className="field-label">
                <span>Buy Price (₹)</span>
                <input className="input mono" type="number" min={0.05} step="0.05" placeholder="0.00" value={buyPrice} onChange={(e) => setBuyPrice(e.target.value)} required />
              </label>
              <label className="field-label">
                <span>Offer Price (₹, optional)</span>
                <input className="input mono" type="number" min={0.05} step="0.05" placeholder="Must exceed buy price" value={offerPrice} onChange={(e) => setOfferPrice(e.target.value)} />
              </label>
              <label className="field-label">
                <span>{maxSafeQty > 0 ? `Quantity (Max Fundable: ${maxSafeQty})` : 'Quantity'}</span>
                <input className="input mono" type="number" min={1} step={1} placeholder="0" value={qty} onChange={(e) => setQty(e.target.value)} required />
              </label>
              <label className="field-label">
                <span>Ex-Date</span>
                <input className="input mono" type="date" min={todayIst} value={exDate} onChange={(e) => setExDate(e.target.value)} required />
              </label>

              <div style={{ gridColumn: '1 / -1', display: 'flex', justifyContent: 'flex-end', gap: 8, marginTop: 4 }}>
                <button className="btn" type="button" onClick={() => setShowLogForm(false)}>Cancel</button>
                <button
                  className="btn btn-primary"
                  type="submit"
                  disabled={
                    submitting
                    || projectedPanInr >= 200_000
                    || exceedsIdleCash
                    || plannedBuyInr <= 0
                    || (Boolean(offerPrice) && parseFloat(offerPrice) <= (parseFloat(buyPrice) || 0))
                  }
                >
                  {submitting ? 'Saving…' : 'Save Deal'}
                </button>
              </div>
            </form>
          </section>
        </div>
      )}

      {/* Modal Sheet: Settle Deal (Dynamic 0%/100% Acceptance + Live Tax/P&L Preview) */}
      {settlingDeal && (() => {
        const parsedAcc = accQty === '' ? NaN : parseInt(accQty, 10);
        const validAcc = Number.isInteger(parsedAcc) && parsedAcc >= 0 && parsedAcc <= settlingDeal.qty;
        const unaccQ = validAcc ? settlingDeal.qty - parsedAcc : 0;
        const aPx = parseFloat(accPrice) || 0;
        const uPx = parseFloat(unaccPrice) || 0;
        const canPreview = validAcc && (parsedAcc === 0 || aPx > 0) && (unaccQ === 0 || uPx > 0);
        const gross = canPreview ? parsedAcc * aPx + unaccQ * uPx : 0;
        const preTax = canPreview ? gross - settlingDeal.deployed_inr - 120 : 0;
        const estTax = canPreview ? Math.max(0, preTax) * 0.208 : 0;
        const netPostTax = canPreview ? preTax - estTax : 0;
        return (
          <div className="sheet-backdrop" onClick={() => setSettlingDeal(null)}>
            <section className="sheet-panel" onClick={(e) => e.stopPropagation()} role="dialog" aria-label="Settle Deal">
              <div className="card-header">
                <div className="card-title">Settle {settlingDeal.symbol} &amp; Return Cash to Account 1</div>
                <button className="btn" type="button" onClick={() => setSettlingDeal(null)}>Cancel</button>
              </div>
              <form onSubmit={handleSettleDeal} className="dual-form-grid">
                <label className="field-label">
                  <span>Accepted Shares (0 – {settlingDeal.qty})</span>
                  <input className="input mono" type="number" min={0} max={settlingDeal.qty} step={1} placeholder={`e.g. ${settlingDeal.qty}`} value={accQty} onChange={(e) => setAccQty(e.target.value)} required />
                </label>
                <label className="field-label">
                  <span>Accepted Offer Price (₹)</span>
                  <input
                    className="input mono"
                    type="number"
                    min={0.05}
                    step="0.05"
                    placeholder={parsedAcc === 0 ? 'Not needed (0 accepted)' : 'Offer price'}
                    value={accPrice}
                    onChange={(e) => setAccPrice(e.target.value)}
                    disabled={validAcc && parsedAcc === 0}
                    required={!validAcc || parsedAcc > 0}
                  />
                </label>
                {(!validAcc || unaccQ > 0) && (
                  <label className="field-label" style={{ gridColumn: '1 / -1' }}>
                    <span>Unaccepted Exit Price (₹ · {validAcc ? `${unaccQ} sh returned` : 'if any unaccepted'})</span>
                    <input className="input mono" type="number" min={0.05} step="0.05" placeholder="Actual morning sale price" value={unaccPrice} onChange={(e) => setUnaccPrice(e.target.value)} required={!validAcc || unaccQ > 0} />
                  </label>
                )}

                {canPreview && (
                  <div className="pan-meter" style={{ gridColumn: '1 / -1' }}>
                    <div className="m-row" style={{ fontSize: 12 }}>
                      <span style={{ color: 'var(--text-muted)' }}>Split</span>
                      <span className="mono">{parsedAcc} accepted · {unaccQ} unaccepted</span>
                    </div>
                    <div className="m-row" style={{ fontSize: 12 }}>
                      <span style={{ color: 'var(--text-muted)' }}>Est. Tax (20.8% STCG)</span>
                      <span className="mono">{inr(estTax, 2)}</span>
                    </div>
                    <div className="m-row" style={{ fontSize: 12.5, fontWeight: 700 }}>
                      <span>Net Post-Tax P&amp;L</span>
                      <span className={`mono ${netPostTax >= 0 ? 'pos' : 'neg'}`}>
                        {netPostTax >= 0 ? '+' : ''}{inr(netPostTax, 2)}
                      </span>
                    </div>
                  </div>
                )}

                <div style={{ gridColumn: '1 / -1', display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
                  <button className="btn" type="button" onClick={() => setSettlingDeal(null)}>Cancel</button>
                  <button className="btn btn-primary" type="submit" disabled={submitting || !canPreview}>
                    {submitting ? 'Settling…' : 'Confirm Settlement'}
                  </button>
                </div>
              </form>
            </section>
          </div>
        );
      })()}

      {/* Modal Sheet: Record Inter-Account Cash Transfer */}
      {showTransferForm && (
        <div className="sheet-backdrop" onClick={() => setShowTransferForm(false)}>
          <section className="sheet-panel" onClick={(e) => e.stopPropagation()} role="dialog" aria-label="Record Cash Transfer">
            <div className="card-header">
              <div className="card-title">Record Inter-Account Cash Transfer</div>
              <button className="btn" type="button" onClick={() => setShowTransferForm(false)}>Close</button>
            </div>
            <form onSubmit={handleRecordTransfer} className="dual-form-grid">
              <label className="field-label" style={{ gridColumn: '1 / -1' }}>
                <span>Transfer Direction</span>
                <select className="input" value={xferDir} onChange={(e) => setXferDir(e.target.value as typeof xferDir)}>
                  <option value="DEMAT1_TO_BANK">Account 1 (Zerodha) → Bank</option>
                  <option value="BANK_TO_DEMAT2">Bank → Account 2 (Buybacks)</option>
                  <option value="DEMAT2_TO_BANK">Account 2 (Buybacks) → Bank</option>
                  <option value="BANK_TO_DEMAT1">Bank → Account 1 (Zerodha)</option>
                </select>
              </label>
              <label className="field-label">
                <span>Amount (₹)</span>
                <input className="input mono" type="number" min={1} step="0.01" placeholder="e.g. 140000" value={xferAmt} onChange={(e) => setXferAmt(e.target.value)} required />
              </label>
              <label className="field-label">
                <span>Note (optional)</span>
                <input className="input" placeholder="e.g. Arb MF redeem for buyback" value={xferNote} onChange={(e) => setXferNote(e.target.value)} maxLength={120} />
              </label>
              <div style={{ gridColumn: '1 / -1', display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
                <button className="btn" type="button" onClick={() => setShowTransferForm(false)}>Cancel</button>
                <button className="btn btn-primary" type="submit" disabled={submitting || !(parseFloat(xferAmt) > 0)}>
                  {submitting ? 'Recording…' : 'Record Transfer'}
                </button>
              </div>
            </form>
          </section>
        </div>
      )}

      {/* ===================== VIEW 1: DAILY VIEW (MAGHAWON V3 OPEN CANVAS) ===================== */}
      {activeView === 'overview' && (
        <>
          {/* 1. Open-Canvas Hero Balance + Edge-to-Edge Live Scrubbing Curve */}
          <HeroPerformanceCanvas
            title="V5A + Buybacks · Dynamic 2D"
            subtitle={`Dual-Demat Paper Shadow · Advance Tax ${combined.advance_tax.next_due_date} (${combined.advance_tax.days_remaining}d)`}
            liveNavInr={combined.total_nav_inr}
            startingCapitalInr={combined.starting_capital_inr}
            livePnlInr={combined.total_pnl_inr}
            liveReturnPct={combined.total_return_pct}
            history={navHistory}
            track="DYNAMIC_2D"
            statusText={
              combined.capital_in_transit_inr > 0
                ? `${inr(combined.capital_in_transit_inr)} in Buybacks · ${demat1.holdings_count} positions`
                : `₹0 in transit · ${inr(effectiveArbPool)} ready cash`
            }
            rightSlot={
              <button className="btn" onClick={fetchDual} style={{ padding: '6px 11px', fontSize: 12 }}>
                <RefreshCw size={12} /> Refresh
              </button>
            }
          />

          {/* 2. Single Hairline Allocation Bar (Zero Duplicate Donut) */}
          {allocSegments.length > 0 && (
            <div className="slim-alloc">
              <div className="slim-alloc-bar">
                {allocSegments.map((s) => (
                  <div
                    key={s.label}
                    style={{ width: `${Math.max(2, (s.val / totalAlloc) * 100)}%`, background: s.color }}
                    title={`${s.label}: ${inr(s.val)} (${((s.val / totalAlloc) * 100).toFixed(1)}%)`}
                  />
                ))}
              </div>
              <div className="slim-alloc-legend">
                <div style={{ display: 'flex', alignItems: 'center', gap: 14, flexWrap: 'wrap' }}>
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
                <span className="mono" style={{ fontSize: 11.5, color: 'var(--text-dim)' }}>
                  {demat1.holdings_count} positions · 0× MTF
                </span>
              </div>
            </div>
          )}

          {/* 3. Unified Hairline-Divided Two-Account Ledger */}
          <section className="split-panel">
            <div className="split-col">
              <div className="split-head">
                <span className="split-title">Account 1 · Zerodha</span>
                <span className="split-tag">V5A Core</span>
              </div>
              <div>
                <div className="split-balance mono">{inr(demat1.nav_inr, 2)}</div>
                <div className="mono" style={{ fontSize: 12, marginTop: 3, color: demat1.total_return_pct >= 0 ? 'var(--emerald)' : 'var(--crimson)' }}>
                  {pct(demat1.total_return_pct)} all-time · {demat1.holdings_count} holdings
                </div>
              </div>
              <div className="split-rows">
                <div className="split-row">
                  <span className="split-row-label">Cash Ready for Buybacks</span>
                  <strong className="mono" style={{ color: 'var(--emerald)' }}>
                    {inr(effectiveArbPool)} ({effectiveArbPct}%)
                  </strong>
                </div>
                <div className="split-row">
                  <span className="split-row-label">Stocks / Gold</span>
                  <span className="mono">{inr(demat1.pod1_equity_inr)} / {inr(demat1.pod4_gold_inr)}</span>
                </div>
                <div className="split-row">
                  <span className="split-row-label">Monthly Auto-Invest</span>
                  <span className="mono" style={{ color: demat1.sip_window_active ? 'var(--gold)' : 'var(--text-muted)' }}>
                    {demat1.sip_window_active
                      ? `Active · ${inr(demat1.pod2_yieldable_inr)}`
                      : 'Standby · ~6.85% Arb'}
                  </span>
                </div>
              </div>
            </div>

            <div className="split-col">
              <div className="split-head">
                <span className="split-title">Account 2 · Buybacks</span>
                <span className="split-tag">Zero-AMC · ₹0 Idle</span>
              </div>
              <div>
                <div className="split-balance mono" style={{ color: combined.capital_in_transit_inr > 0 ? 'var(--gold)' : 'var(--text)' }}>
                  {combined.capital_in_transit_inr > 0 ? inr(combined.capital_in_transit_inr) : '₹0'}
                </div>
                <div className="mono" style={{ fontSize: 12, marginTop: 3, color: 'var(--text-muted)' }}>
                  {combined.capital_in_transit_inr > 0 ? 'Deployed in active buybacks' : 'Standby · Capital stays in Account 1'}
                </div>
              </div>
              <div className="split-rows">
                <div className="split-row">
                  <span className="split-row-label">Net Profit After Tax</span>
                  <strong className="mono" style={{ color: combined.radar_net_profit_inr >= 0 ? 'var(--emerald)' : 'var(--crimson)' }}>
                    {inr(combined.radar_net_profit_inr, 2)}
                  </strong>
                </div>
                <div className="split-row">
                  <span className="split-row-label">Buyback Est. Tax (20.8%)</span>
                  <span className="mono">{inr(combined.radar_tax_inr, 2)}</span>
                </div>
                <div className="split-row">
                  <span className="split-row-label">Deals Tracked</span>
                  <span className="mono">{demat2.active_deals.length} Open · {demat2.total_deals_settled} Settled</span>
                </div>
              </div>
            </div>
          </section>

          {/* 3.5 Strategy-by-Strategy Money Flow & Transfer Routing */}
          {dual.capital_flow && (
            <CapitalFlowGuide
              plan={dual.capital_flow}
              qualifyingIpos={ipoRadar?.qualifying ?? []}
              onPrefillTransfer={(preset: CapitalFlowTransferPreset) => {
                setXferDir(preset.direction);
                setXferAmt(String(preset.amount_inr));
                setXferNote(preset.note);
                setShowTransferForm(true);
              }}
            />
          )}

          {/* 4. Compact Opportunity Radar Strip (Clean Mobile & Desktop Hierarchy) */}
          <section className={`radar-strip ${radar_opportunities.some((o) => !o.already_logged) || (ipoRadar?.qualifying.length ?? 0) > 0 ? 'has-alert' : ''}`}>
            <div className="radar-strip-main">
              <div className="radar-strip-title">
                <span className={radar_opportunities.some((o) => !o.already_logged) || (ipoRadar?.qualifying.length ?? 0) > 0 ? 'status-dot-gold' : 'status-dot-ok'} />
                <strong style={{ color: 'var(--text)', fontWeight: 600 }}>Opportunity Radar</strong>
              </div>
              <div className="radar-strip-counts">
                <span>
                  {radar_opportunities.length === 0
                    ? 'No current buyback strategy suggestions'
                    : `${radar_opportunities.length} buyback${radar_opportunities.length > 1 ? 's' : ''} (${radar_opportunities.filter((o) => o.already_logged).length} logged)`}
                </span>
                <span className="radar-sep">·</span>
                <span>
                  {(ipoRadar?.qualifying.length ?? 0) === 0
                    ? `0 qualifying Mainboard IPOs${ipoRadar && ipoRadar.watching.length > 0 ? ` (${ipoRadar.watching.length} watching)` : ''}`
                    : `${ipoRadar?.qualifying.length} IPO${(ipoRadar?.qualifying.length ?? 0) > 1 ? 's' : ''} ≥ 25× QIB`}
                </span>
              </div>
            </div>
            <div className="radar-strip-time mono">
              {ipoRadar?.observed_as_of_ist ? `IPO ${ipoRadar.observed_as_of_ist.slice(11, 16)} IST · ` : ''}Buybacks 19:10 IST
            </div>
          </section>

          {ipoErr && (
            <div style={{ padding: '8px 12px', borderRadius: 10, background: 'rgba(245, 158, 11, 0.08)', border: '1px solid rgba(245, 158, 11, 0.3)', fontSize: 12, color: 'var(--amber)' }}>
              {ipoErr}
            </div>
          )}

          {/* Auto-Expanded Buyback Alerts (Clean 2x2 Mobile Meta Grid, No Duplicate Pre-Fill) */}
          {radar_opportunities.length > 0 && (
            <section className="card">
              <div className="card-header" style={{ flexWrap: 'wrap', gap: 8 }}>
                <div className="card-title">Buyback Radar ({radar_opportunities.length})</div>
                <span className="badge badge-pod2">NSE + BSE Tender</span>
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                {radar_opportunities.map((opp) => {
                  const isLogged = Boolean(opp.already_logged);
                  const canFund = opp.pan_check.max_safe_qty > 0;
                  const cleanType = opp.passed_gate
                    ? 'Qualified'
                    : opp.event_type.toUpperCase().includes('BUYBACK')
                      ? 'Tender Buyback'
                      : opp.event_type.replace(/_/g, ' ');
                  return (
                    <div key={opp.key} className="opp-card">
                      <div className="opp-card-top">
                        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                          <strong className="mono" style={{ fontSize: 15, color: 'var(--text)' }}>{opp.symbol}</strong>
                          <span className={`badge ${isLogged ? 'badge-liq' : opp.passed_gate ? 'badge-pod2' : ''}`}>
                            {isLogged ? 'Logged in Account 2' : cleanType}
                          </span>
                        </div>
                        {opp.pan_check.cash_constrained && !isLogged && (
                          <span className="mono" style={{ fontSize: 11, color: 'var(--amber)' }}>
                            Capped by idle cash
                          </span>
                        )}
                      </div>

                      <div className="opp-meta-grid">
                        <div className="opp-meta-cell">
                          <span className="opp-meta-label">Ex-Date</span>
                          <span className="opp-meta-val mono">{opp.ex_date || '—'}</span>
                        </div>
                        <div className="opp-meta-cell">
                          <span className="opp-meta-label">Market Price</span>
                          <span className="opp-meta-val mono">{opp.ltp ? inr(opp.ltp, 2) : '—'}</span>
                        </div>
                        <div className="opp-meta-cell">
                          <span className="opp-meta-label">{isLogged ? 'Deployed' : 'Fundable Cap'}</span>
                          <span className="opp-meta-val mono" style={{ color: isLogged ? 'var(--emerald)' : 'var(--text)' }}>
                            {isLogged
                              ? `${inr(opp.logged_deployed_inr || 0)} (${opp.logged_qty || 0} sh)`
                              : canFund
                                ? `${inr(opp.pan_check.max_safe_deploy_inr)} (${opp.pan_check.max_safe_qty} sh)`
                                : '₹0 (No idle cash)'}
                          </span>
                        </div>
                        <div className="opp-meta-cell">
                          <span className="opp-meta-label">Arb MF Redeem By</span>
                          <span
                            className="opp-meta-val mono"
                            style={{ color: opp.pan_check.redeem_window_missed ? 'var(--amber)' : 'var(--text-muted)' }}
                          >
                            {opp.pan_check.t2_redeem_by
                              ? opp.pan_check.redeem_window_missed
                                ? `${opp.pan_check.t2_redeem_by} (Passed)`
                                : opp.pan_check.t2_redeem_by
                              : '—'}
                          </span>
                        </div>
                      </div>

                      {opp.pan_check.pan_overlap_detected && (
                        <div style={{ fontSize: 11.5, color: 'var(--amber)' }}>
                          Account 1 holds {inr(opp.pan_check.demat1_overlap_inr)} of {opp.symbol} (deducted from SEBI ₹2L cap).
                        </div>
                      )}

                      <div className="opp-card-footer">
                        {isLogged ? (
                          <button
                            type="button"
                            className="btn opp-cta-btn"
                            style={{ color: 'var(--emerald)', borderColor: 'rgba(52, 211, 153, 0.35)' }}
                            onClick={() => onNavigate?.('positions')}
                          >
                            <CheckCircle2 size={14} /> Manage in Holdings →
                          </button>
                        ) : !canFund ? (
                          <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                            Waiting for Account 1 idle cash ({inr(effectiveArbPool)} available) — V5A Core equities stay untouched.
                          </div>
                        ) : (
                          <button className="btn btn-primary opp-cta-btn" onClick={() => handlePreFillFromRadar(opp)}>
                            Pre-Fill &amp; Log ({opp.pan_check.max_safe_qty} sh)
                          </button>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            </section>
          )}

          {/* Auto-Expanded Actionable Mainboard IPOs (QIB >= 25x) */}
          {ipoRadar && ipoRadar.qualifying.length > 0 && (
            <section className="card">
              <div className="card-header">
                <div className="card-title">Actionable Mainboard IPOs (QIB &ge; 25&times;)</div>
                <span className="badge badge-pod2">₹15,000 Bank ASBA · ₹0 Demat Cash</span>
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                {ipoRadar.qualifying.map((ipo) => (
                  <div key={ipo.company} className="m-row" style={{ flexWrap: 'wrap', gap: 10, padding: '12px 14px', borderRadius: 11, background: 'rgba(214, 179, 106, 0.06)', border: '1px solid rgba(214, 179, 106, 0.32)' }}>
                    <div>
                      <strong style={{ fontSize: 14 }}>{ipo.company}</strong>{' '}
                      <span className="badge badge-pod2">{ipo.is_day3 ? 'DAY-3 ACTION' : 'QIB >= 25×'}</span>
                      <div className="mono" style={{ fontSize: 12, color: 'var(--text-muted)', marginTop: 4 }}>
                        QIB: <strong style={{ color: 'var(--emerald)' }}>{ipo.qib_x.toFixed(1)}×</strong> · Retail: {ipo.rii_x.toFixed(1)}× (~{ipo.est_allot_pct.toFixed(1)}% proxy) · Closes: {ipo.close_date}
                      </div>
                    </div>
                    <div className="mono" style={{ fontSize: 12, textAlign: 'right' }}>
                      <strong style={{ color: 'var(--text)' }}>₹15,000 Bank ASBA</strong>
                      <div style={{ color: 'var(--text-muted)', fontSize: 11 }}>Blocked in bank · Exit Listing Open</div>
                    </div>
                  </div>
                ))}
              </div>
            </section>
          )}

          {/* 5. 1-Row 4-Strategy Live Scoreboard + CRO Kill-Switch Health */}
          {apiState && (
            <section className="scoreboard-panel">
              <div className="scoreboard-head">
                <span>
                  <strong style={{ color: 'var(--text)' }}>Live Forward-Test Scoreboard</strong> · Parity since {apiState.forward_test_start_date || '2026-12-23'}
                </span>
                <span className="mono" style={{ color: combined.total_return_pct > -14.6 ? 'var(--emerald)' : 'var(--crimson)' }}>
                  Kill-Switch (&minus;14.6% 6m): {combined.total_return_pct > -14.6 ? 'Healthy' : 'Review Triggered'}
                </span>
              </div>
              <div className="scoreboard-grid">
                <button type="button" className="scoreboard-cell active" onClick={fetchDual}>
                  <span className="scoreboard-name">V5A + Buybacks</span>
                  <span className="scoreboard-val mono">{inr(combined.total_nav_inr, 2)}</span>
                  <span className={`scoreboard-ret mono ${combined.total_return_pct >= 0 ? 'pos' : 'neg'}`}>
                    {pct(combined.total_return_pct)}
                  </span>
                </button>
                {(['V5A_CORE', 'APEX_LTCG_15', 'PASSIVE_80_20'] as TrackKey[]).map((tk) => {
                  const t = apiState.tracks[tk];
                  if (!t) return null;
                  const label = tk === 'V5A_CORE' ? 'V5A Core' : tk === 'APEX_LTCG_15' ? 'LTCG-15' : '80/20 Passive';
                  return (
                    <button
                      key={tk}
                      type="button"
                      className="scoreboard-cell"
                      onClick={() => onSelectTrack?.(tk)}
                    >
                      <span className="scoreboard-name">{label}</span>
                      <span className="scoreboard-val mono">{inr(t.nav_inr, 2)}</span>
                      <span className={`scoreboard-ret mono ${t.total_return_pct >= 0 ? 'pos' : 'neg'}`}>
                        {pct(t.total_return_pct)}
                      </span>
                    </button>
                  );
                })}
              </div>
            </section>
          )}
        </>
      )}

      {/* ===================== VIEW 2: HOLDINGS ===================== */}
      {activeView === 'positions' && (
        <>
          {demat2.active_deals.length > 0 && (() => {
            const anyReady = demat2.active_deals.some((d) => d.lifecycle?.can_settle);
            return (
              <section className="card">
                <div className="card-header" style={{ flexWrap: 'wrap', gap: 8 }}>
                  <div className="card-title">Active Buyback Deals ({demat2.active_deals.length})</div>
                  <span className={`badge ${anyReady ? 'badge-liq' : 'badge-pod2'}`}>
                    {anyReady ? 'Action: Sell Unaccepted & Settle' : 'SEBI 4-Stage Tracker'}
                  </span>
                </div>
                <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                  {demat2.active_deals.map((d) => {
                    const lc = d.lifecycle;
                    const stageIdx = lc?.stage_index ?? (d.ex_date && todayIst >= d.ex_date ? 2 : 1);
                    const canSettle = lc ? lc.can_settle : false;
                    const isHold = stageIdx === 1;
                    const steps = [
                      { n: 1, label: 'Hold', date: d.ex_date },
                      { n: 2, label: 'Tender', date: lc?.est_tender_open ? `~${lc.est_tender_open.slice(5)}` : 'T+4d' },
                      { n: 3, label: 'RTA', date: lc?.est_tender_close ? `~${lc.est_tender_close.slice(5)}` : 'T+9d' },
                      { n: 4, label: 'Settle', date: lc?.est_settlement_date ? `~${lc.est_settlement_date.slice(5)}` : 'T+14d' },
                    ];
                    return (
                      <div key={d.deal_id} className="opp-card">
                        <div className="opp-card-top">
                          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                            <strong className="mono" style={{ fontSize: 15 }}>{d.symbol}</strong>
                            <span className="badge badge-pod2">Tender Buyback</span>
                          </div>
                          <span className="mono" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                            {d.qty} sh @ {inr(d.buy_price, 2)} = <strong style={{ color: 'var(--text)' }}>{inr(d.deployed_inr)}</strong>
                          </span>
                        </div>

                        {/* 4-Stage SEBI Statutory Progress Bar */}
                        <div className="sebi-steps" aria-label="SEBI Buyback Lifecycle">
                          {steps.map((st) => {
                            const done = stageIdx > st.n;
                            const active = stageIdx === st.n;
                            return (
                              <div key={st.n} className={`sebi-step ${done ? 'done' : ''} ${active ? 'active' : ''}`}>
                                <span className="sebi-step-label">{st.n}. {st.label}</span>
                                <span className="sebi-step-date mono">{st.date}</span>
                              </div>
                            );
                          })}
                        </div>

                        <div style={{ fontSize: 12.5, color: canSettle ? 'var(--emerald)' : 'var(--text-muted)', lineHeight: 1.45 }}>
                          <strong style={{ color: canSettle ? 'var(--emerald)' : 'var(--text)' }}>Next:</strong>{' '}
                          {lc?.next_action || `Hold through ${d.ex_date} for Record Date.`}
                        </div>

                        {d.fy_boundary_warning && (
                          <div style={{ fontSize: 11.5, color: 'var(--amber)', display: 'flex', alignItems: 'center', gap: 5 }}>
                            <AlertTriangle size={12} /> Crosses March 31 tax year — sell unaccepted shares before Mar 31.
                          </div>
                        )}

                        <div className="opp-card-footer" style={{ justifyContent: 'space-between', flexWrap: 'wrap', gap: 8 }}>
                          {isHold ? (
                            <span className="mono" style={{ fontSize: 11.5, color: 'var(--text-dim)' }}>
                              Settle unlocks ~{lc?.est_settlement_date || 'post-RTA'}
                            </span>
                          ) : canSettle ? (
                            <button
                              className="btn btn-primary"
                              onClick={() => {
                                setSettlingDeal(d);
                                setAccQty('');
                                setAccPrice(d.offer_price ? String(d.offer_price) : '');
                                setUnaccPrice('');
                              }}
                            >
                              <CheckCircle2 size={13} /> Settle &amp; Return Cash
                            </button>
                          ) : (
                            <button
                              className="btn"
                              style={{ fontSize: 12 }}
                              onClick={() => {
                                setSettlingDeal(d);
                                setAccQty('');
                                setAccPrice(d.offer_price ? String(d.offer_price) : '');
                                setUnaccPrice('');
                              }}
                            >
                              Early Settle (Est. {lc?.est_settlement_date || 'T+14d'})
                            </button>
                          )}
                          <button
                            className={`btn ${confirmVoidId === d.deal_id ? 'btn-danger' : ''}`}
                            disabled={submitting}
                            onClick={() => handleVoidDeal(d.deal_id)}
                          >
                            {confirmVoidId === d.deal_id ? 'Tap to Confirm Void' : 'Void'}
                          </button>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </section>
            );
          })()}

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
              <>
                <div className="desktop-table">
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
                </div>
                <div className="mobile-cards" style={{ marginTop: 10 }}>
                  {demat2.settled_deals.map((d) => (
                    <div key={d.deal_id} className="m-card">
                      <div className="m-row">
                        <strong className="mono">{d.symbol}</strong>
                        <strong className="mono" style={{ color: (d.net_post_tax_pnl_inr || 0) >= 0 ? 'var(--emerald)' : 'var(--crimson)' }}>
                          {(d.net_post_tax_pnl_inr || 0) >= 0 ? '+' : ''}{inr(d.net_post_tax_pnl_inr || 0, 2)}
                        </strong>
                      </div>
                      <div className="m-row mono" style={{ fontSize: 11.5, color: 'var(--text-muted)', marginTop: 4 }}>
                        <span>{d.settled_date || '—'} · Acc {d.accepted_qty ?? 0} / Ret {d.unaccepted_qty ?? 0}</span>
                        <span>Tax {inr(d.tax_inr || 0, 2)}</span>
                      </div>
                    </div>
                  ))}
                </div>
              </>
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
              <>
                <div className="desktop-table">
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
                                {b.action === 'OPEN_DEAL' ? 'BUY' : b.action === 'VOID_DEAL' ? 'VOID' : b.action === 'CASH_TRANSFER' ? 'XFER' : 'SETTLE'}
                              </span>
                            </td>
                            <td><strong className="mono">{b.symbol}</strong></td>
                            <td className="num mono">
                              {b.action === 'OPEN_DEAL' || b.action === 'VOID_DEAL' || b.action === 'CASH_TRANSFER'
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
                </div>
                <div className="mobile-cards" style={{ marginTop: 10 }}>
                  {(demat2.blotter || []).map((b) => (
                    <div key={b.entry_hash} className="m-card">
                      <div className="m-row">
                        <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                          <span className="badge">
                            {b.action === 'OPEN_DEAL' ? 'BUY' : b.action === 'VOID_DEAL' ? 'VOID' : b.action === 'CASH_TRANSFER' ? 'XFER' : 'SETTLE'}
                          </span>
                          <strong className="mono">{b.symbol}</strong>
                        </div>
                        <strong className="mono">
                          {b.action === 'OPEN_DEAL' || b.action === 'VOID_DEAL' || b.action === 'CASH_TRANSFER'
                            ? inr(b.amount_inr || 0)
                            : inr(b.net_post_tax_pnl_inr || 0, 2)}
                        </strong>
                      </div>
                      <div className="m-row mono" style={{ fontSize: 11, color: 'var(--text-dim)', marginTop: 4 }}>
                        <span>{(b.timestamp_utc || '').slice(0, 10)}</span>
                        <span>#{b.entry_hash.slice(0, 10)}</span>
                      </div>
                    </div>
                  ))}
                </div>
              </>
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
              <>
                <div className="desktop-table">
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
                </div>
                <div className="mobile-cards" style={{ marginTop: 10 }}>
                  {v5aBlotter.slice(0, 25).map((b, i) => (
                    <div key={`${b.entry_hash || i}`} className="m-card">
                      <div className="m-row">
                        <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                          <span className="badge">{b.side}</span>
                          <strong className="mono">{b.symbol}</strong>
                        </div>
                        <strong className="mono">{b.qty} @ {inr(b.fill_price_inr, 2)}</strong>
                      </div>
                      <div className="m-row mono" style={{ fontSize: 11, color: 'var(--text-dim)', marginTop: 4 }}>
                        <span>{b.trade_date}</span>
                        <span>{plainBucket(b.pod)}</span>
                      </div>
                    </div>
                  ))}
                </div>
              </>
            )}
          </section>
        </>
      )}

      {/* ===================== VIEW 4: TAX, EXECUTION & RULES ===================== */}
      {activeView === 'tax' && (
        <>
          <section className="split-panel">
            <div className="split-col">
              <div className="split-head">
                <span className="split-title">PAN-Wide Tax Ledger (Sec 70)</span>
                <span className="split-tag">20.8% Post-Budget 2026</span>
              </div>
              <div className="split-rows">
                <div className="split-row">
                  <span className="split-row-label">PAN Gross STCG (Acct 1 + 2)</span>
                  <span className="mono">{inr(pan_tax?.pan_gross_stcg_inr || 0, 2)}</span>
                </div>
                <div className="split-row">
                  <span className="split-row-label">PAN Gross STCL (Harvested)</span>
                  <span className="mono">{inr(pan_tax?.pan_gross_stcl_inr || 0, 2)}</span>
                </div>
                <div className="split-row">
                  <span className="split-row-label">Sec 70 STCL Set-Off</span>
                  <strong className="mono" style={{ color: 'var(--emerald)' }}>
                    {inr(pan_tax?.sec70_stcl_offset_inr || 0, 2)}
                  </strong>
                </div>
                <div className="split-row">
                  <span className="split-row-label">Cash Tax Saved via Sec 70</span>
                  <strong className="mono" style={{ color: 'var(--emerald)' }}>
                    {inr(pan_tax?.tax_saved_via_sec70_inr || 0, 2)}
                  </strong>
                </div>
                <div className="split-row">
                  <span className="split-row-label">Est. Net PAN STCG Tax</span>
                  <span className="mono">{inr(pan_tax?.est_pan_stcg_tax_inr || 0, 2)}</span>
                </div>
              </div>
              <div style={{ fontSize: 11, color: 'var(--text-dim)' }}>
                {pan_tax?.scenario_note || 'Scenario assumption: 20.8% STCG (20% + 4% cess, Post-Budget 2026).'}
              </div>
            </div>

            <div className="split-col">
              <div className="split-head">
                <span className="split-title">Execution Friction &amp; Advance Tax</span>
                <span className="split-tag">{combined.advance_tax.quarter_label}</span>
              </div>
              <div className="split-rows">
                <div className="split-row">
                  <span className="split-row-label">Effective Execution Friction</span>
                  <strong
                    className="mono"
                    style={{
                      color:
                        (apiState?.execution_telemetry?.effective_friction_bps ?? 0) <= 20
                          ? 'var(--emerald)'
                          : 'var(--amber)',
                    }}
                  >
                    {(apiState?.execution_telemetry?.effective_friction_bps ?? 0).toFixed(2)} bps
                    <span style={{ color: 'var(--text-dim)', fontWeight: 400 }}> / 20 bps budget</span>
                  </strong>
                </div>
                <div className="split-row">
                  <span className="split-row-label">V5A Fills / Gross Volume</span>
                  <span className="mono">
                    {apiState?.execution_telemetry?.v5a_fill_count ?? 0} fills · {inr(apiState?.execution_telemetry?.v5a_gross_volume_inr ?? 0)}
                  </span>
                </div>
                <div className="split-row">
                  <span className="split-row-label">Next Advance Tax Due</span>
                  <strong className="mono">
                    {combined.advance_tax.next_due_date} ({combined.advance_tax.days_remaining}d · {combined.advance_tax.cumulative_pct}%)
                  </strong>
                </div>
                <div className="split-row">
                  <span className="split-row-label">March 31 FY Boundary</span>
                  <span className="mono" style={{ color: hasFyWarn ? 'var(--amber)' : 'var(--emerald)' }}>
                    {hasFyWarn ? 'Warning: Active Deal Crosses Mar 31' : 'All Clear'}
                  </span>
                </div>
              </div>
            </div>
          </section>

          <section className="card">
            <div className="card-header" style={{ flexWrap: 'wrap', gap: 8 }}>
              <div className="card-title">Inter-Account Cash Transfers ({(cash_transfers || []).length})</div>
              <button type="button" className="btn btn-primary" style={{ padding: '6px 12px', fontSize: 12 }} onClick={() => setShowTransferForm(true)}>
                + Record Transfer
              </button>
            </div>
            {(cash_transfers || []).length === 0 ? (
              <div style={{ padding: '12px 0 4px', fontSize: 12.5, color: 'var(--text-muted)' }}>
                No Demat 1 ⇄ Bank ⇄ Demat 2 transfers recorded yet. Log transfers here to keep daily cash reconciliation auditable.
              </div>
            ) : (
              <>
                <div className="desktop-table" style={{ marginTop: 8 }}>
                  <div className="table-wrap">
                    <table className="tbl">
                      <thead>
                        <tr>
                          <th>Date</th>
                          <th>Direction</th>
                          <th className="num">Amount</th>
                          <th>Note</th>
                        </tr>
                      </thead>
                      <tbody>
                        {cash_transfers!.map((xf) => (
                          <tr key={xf.transfer_id}>
                            <td className="mono">{xf.date}</td>
                            <td className="mono">{xf.direction}</td>
                            <td className="num mono">{inr(xf.amount_inr, 2)}</td>
                            <td style={{ color: 'var(--text-muted)' }}>{xf.note || '—'}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
                <div className="mobile-cards" style={{ marginTop: 10 }}>
                  {cash_transfers!.map((xf) => (
                    <div key={xf.transfer_id} className="m-card">
                      <div className="m-row">
                        <strong className="mono" style={{ fontSize: 12.5 }}>{xf.direction.replace(/_/g, ' ')}</strong>
                        <strong className="mono">{inr(xf.amount_inr, 2)}</strong>
                      </div>
                      <div className="m-row" style={{ fontSize: 11.5, color: 'var(--text-muted)', marginTop: 4 }}>
                        <span className="mono">{xf.date}</span>
                        <span>{xf.note || '—'}</span>
                      </div>
                    </div>
                  ))}
                </div>
              </>
            )}
          </section>

          <section className="card">
            <div className="card-header">
              <div className="card-title">Dual Demat Safety &amp; Tax Rules</div>
              <span className="split-tag">Active Guardrails</span>
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8, marginTop: 10, fontSize: 13, color: 'var(--text-muted)' }}>
              <div>1. <strong>Separate Demat Accounts:</strong> Keeping Core stocks in Account 1 (Zerodha) and Buybacks in Account 2 (Zero-AMC) prevents FIFO tax lot collisions.</div>
              <div>2. <strong>SEBI ₹2,00,000 PAN Limit:</strong> Estimated safe buyback cap is checked across both accounts as <code>min(₹1.85L, ₹1.95L − Account 1 overlap)</code>; confirm on Record Date close.</div>
              <div>3. <strong>4–5 Day Cash Lead Time:</strong> Redeem Arbitrage MF 4–5 trading days before Ex-Date so bank transfer settles in time for Account 2.</div>
              <div>4. <strong>Immediate Unaccepted Exit:</strong> Sell 100% of returned unaccepted buyback shares immediately to offset STCG with STCL under Sec 70 — never cross March 31.</div>
            </div>
          </section>
        </>
      )}
    </div>
  );
};
