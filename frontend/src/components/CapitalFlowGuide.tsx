import React, { useEffect, useMemo, useState } from 'react';
import {
  ArrowDown,
  ArrowRight,
  Building2,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Clock,
  Landmark,
  ShieldCheck,
  Wallet,
} from 'lucide-react';

export interface CapitalFlowStep {
  where: string;
  action: string;
  eta: string;
}

export interface CapitalFlowTransferPreset {
  label?: string;
  direction: 'DEMAT1_TO_BANK' | 'BANK_TO_DEMAT2' | 'DEMAT2_TO_BANK' | 'BANK_TO_DEMAT1';
  amount_inr: number;
  note: string;
}

export interface CapitalFlowRoute {
  id: string;
  category?: 'V5A' | 'BUYBACK' | 'IPO' | string;
  strategy: string;
  urgency: 'CRITICAL' | 'ACTION_REQUIRED' | 'WARNING' | 'IN_TRANSIT' | 'OPTIMIZE' | 'STANDBY' | string;
  status_label: string;
  amount_inr: number;
  source: string;
  via: string;
  destination: string;
  timeline: string;
  transfer_presets?: CapitalFlowTransferPreset[];
  steps: CapitalFlowStep[];
}

export interface CapitalFlowPlan {
  as_of_date: string;
  priority_rule: string;
  buckets: {
    account1_free_cash_inr: number;
    account1_unsettled_cash_inr?: number;
    account1_arb_mf_inr: number;
    account1_effective_idle_inr: number;
    account2_in_transit_inr: number;
  };
  routes: CapitalFlowRoute[];
}

export interface QualifyingIpoRef {
  company: string;
  close_date: string;
  qib_x: number;
  lot_inr: number;
}

interface Props {
  plan: CapitalFlowPlan;
  qualifyingIpos?: QualifyingIpoRef[];
  onPrefillTransfer: (preset: CapitalFlowTransferPreset) => void;
}

const inr = (v: number) =>
  '₹' + Number(v || 0).toLocaleString('en-IN', { minimumFractionDigits: 0, maximumFractionDigits: 0 });

const urgencyClass = (u: string): string => {
  switch (u) {
    case 'CRITICAL':
      return 'u-critical';
    case 'ACTION_REQUIRED':
      return 'u-action';
    case 'WARNING':
      return 'u-warning';
    case 'OPTIMIZE':
      return 'u-optimize';
    case 'IN_TRANSIT':
      return 'u-transit';
    default:
      return 'u-standby';
  }
};

const STRATEGY_PLAYBOOKS: CapitalFlowRoute[] = [
  {
    id: 'PB_V5A_CORE',
    category: 'V5A',
    strategy: '1. V5A Core · Equities & Gold (Account 1)',
    urgency: 'OPTIMIZE',
    status_label: 'Priority 1 · Core',
    amount_inr: 0,
    source: 'Zerodha Arb MF / Cash',
    via: 'Zerodha Kite',
    destination: 'Pod 1 Stocks + GOLDBEES',
    timeline: 'T+0 (Cash) · T+2 (Arb MF)',
    steps: [
      { where: 'Sell Proceeds', action: 'Rebalance sells stay inside Zerodha Kite (80% instant EPI for same-day buys, 100% T+1).', eta: 'T+0 / T+1' },
      { where: 'If Cash Needed', action: 'Redeem exact shortfall from Arbitrage MF on Zerodha Coin before 15:00 IST → Bank (T+2) → UPI to Kite.', eta: 'T+2' },
      { where: 'Idle Cash ≥ ₹5k', action: 'Park uninvested Kite cash into Arbitrage MF on Zerodha Coin before 15:00 IST (~6.85% p.a., equity tax).', eta: 'T+1 NAV' },
    ],
  },
  {
    id: 'PB_POD2_SIP',
    category: 'V5A',
    strategy: '2. Monthly SIP · JUNIORBEES (Account 1)',
    urgency: 'IN_TRANSIT',
    status_label: 'Priority 1 · [T-2, T+5]',
    amount_inr: 0,
    source: 'Zerodha Arb MF',
    via: 'Bank → Kite (UPI)',
    destination: 'JUNIORBEES (7 Trading Days)',
    timeline: 'T-4 Redeem → T-2 Buy → T+5 Exit',
    steps: [
      { where: 'T-4 (≤15:00 IST)', action: 'Redeem Pod 2 allocation from Arbitrage MF on Zerodha Coin so bank cash arrives by T-2.', eta: 'T+2 to Bank' },
      { where: 'T-2 (15:20 IST)', action: 'Add bank cash to Zerodha via UPI (instant) and buy JUNIORBEES at 15:20 IST.', eta: '15:20 IST' },
      { where: 'T+5 (15:20 IST)', action: 'Sell JUNIORBEES at 15:20 IST and sweep proceeds back into Arbitrage MF next morning.', eta: 'T+1 Sweep' },
    ],
  },
  {
    id: 'PB_BUYBACK',
    category: 'BUYBACK',
    strategy: '3. SEBI Retail Buybacks (Account 2)',
    urgency: 'ACTION_REQUIRED',
    status_label: 'Priority 2 · Idle Cash Only',
    amount_inr: 0,
    source: 'Account 1 Idle Cash',
    via: 'Linked Bank (UPI)',
    destination: 'Account 2 (≤ ₹1.85L PAN Cap)',
    timeline: 'T-4 Redeem · ~14d Settlement',
    steps: [
      { where: 'T-4 (≤15:00 IST)', action: 'Redeem fundable amount from Zerodha Coin Arb MF (capped by idle cash & ₹1.85L PAN limit).', eta: 'T+2 to Bank' },
      { where: 'T-1 (≤15:30 IST)', action: 'UPI bank cash to Account 2 (instant, ₹0 fee) and buy shares before 15:30 IST on Ex-Date - 1.', eta: 'Before Ex-Date' },
      { where: 'Tender Window', action: 'Hold past Ex-Date, then tender 100% of shares on Account 2 Broker Console.', eta: 'Stage 2/4' },
      { where: 'Settlement Day', action: 'Sell 100% of unaccepted shares at 09:15 IST open; sweep RTA payout + sale cash back to Zerodha Coin Arb MF.', eta: 'Back to Acct 1' },
    ],
  },
  {
    id: 'PB_ASBA_IPO',
    category: 'IPO',
    strategy: '4. Mainboard ASBA IPOs (≥ 25× QIB)',
    urgency: 'STANDBY',
    status_label: 'Priority 3 · ₹15k/Lot',
    amount_inr: 15_000,
    source: 'Linked Bank (ASBA Block)',
    via: 'UPI Mandate (₹0 Demat Lockup)',
    destination: 'Account 1 / 2 Demat on Allotment',
    timeline: 'Day 3 14:30 IST · ~5d Block',
    steps: [
      { where: 'Pre-Check (₹0 Buffer)', action: 'Since your ₹3L sits in Zerodha, ensure ₹15,000 is in your linked bank before Day-3 14:30 IST (Console withdrawal by 21:30 IST T-1).', eta: '₹15,000 / lot' },
      { where: 'Day 3 (14:30 IST)', action: 'If QIB ≥ 25×, apply 1 Retail Lot at Cut-Off Price via UPI ASBA. Cash stays in Bank earning interest.', eta: '≤16:30 IST' },
      { where: 'Allotment / Listing', action: 'Unallotted: bank auto-unblocks ₹15k in ~3 days. Allotted: sell 100% at Listing Day 10:00 IST open and UPI proceeds back to Zerodha.', eta: 'Listing Open' },
    ],
  },
];

export const CapitalFlowGuide: React.FC<Props> = ({
  plan,
  qualifyingIpos = [],
  onPrefillTransfer,
}) => {
  const [tab, setTab] = useState<'active' | 'playbooks'>('active');

  // Merge live qualifying ASBA IPOs (>= 25x QIB) into the Active Today routes
  const activeRoutes: CapitalFlowRoute[] = useMemo(() => {
    const ipoRoutes: CapitalFlowRoute[] = qualifyingIpos.map((ipo) => ({
      id: `IPO_ASBA_${ipo.company}`,
      category: 'IPO',
      strategy: `ASBA IPO · ${ipo.company}`,
      urgency: 'ACTION_REQUIRED',
      status_label: `QIB ${ipo.qib_x.toFixed(1)}× · Apply Today`,
      amount_inr: ipo.lot_inr || 15_000,
      source: 'Linked Bank (ASBA)',
      via: 'UPI Mandate (No Debit)',
      destination: '1 Retail Lot @ Cut-Off',
      timeline: `Close ${ipo.close_date} · 16:30 IST`,
      transfer_presets: [
        {
          label: 'Log Acct 1 → Bank (₹15k)',
          direction: 'DEMAT1_TO_BANK',
          amount_inr: ipo.lot_inr || 15_000,
          note: `ASBA bank block for ${ipo.company} IPO`,
        },
      ],
      steps: [
        {
          where: 'Bank Balance',
          action: `Confirm ${inr(ipo.lot_inr || 15_000)} is available in your linked Bank account for the ASBA UPI block.`,
          eta: 'Before 16:30 IST',
        },
        {
          where: 'UPI ASBA Mandate',
          action: `Apply 1 Retail Lot of ${ipo.company} at Cut-Off Price and approve the UPI mandate (cash stays in Bank, ₹0 demat lockup).`,
          eta: 'Instant',
        },
        {
          where: 'Exit Rule',
          action: 'If allotted, sell 100% at Listing Day 10:00 IST open and sweep proceeds back to Account 1.',
          eta: 'Listing Day',
        },
      ],
    }));

    return [...plan.routes, ...ipoRoutes];
  }, [plan.routes, qualifyingIpos]);

  const visibleRoutes = tab === 'active' ? activeRoutes : STRATEGY_PLAYBOOKS;

  const defaultExpanded = useMemo(() => {
    if (tab === 'playbooks') return STRATEGY_PLAYBOOKS[0].id;
    const urgent = activeRoutes.find(
      (r) => r.urgency === 'CRITICAL' || r.urgency === 'ACTION_REQUIRED' || r.urgency === 'WARNING',
    );
    return urgent?.id ?? null;
  }, [tab, activeRoutes]);

  const [expandedId, setExpandedId] = useState<string | null>(defaultExpanded);

  // Keep expandedId fresh whenever new urgent routes arrive on refresh or tab switch
  useEffect(() => {
    setExpandedId(defaultExpanded);
  }, [defaultExpanded]);

  const { buckets, priority_rule } = plan;
  const actionableCount = activeRoutes.filter(
    (r) => r.urgency === 'CRITICAL' || r.urgency === 'ACTION_REQUIRED' || r.urgency === 'WARNING',
  ).length;

  return (
    <section className="cf-shell" aria-label="Money Flow and Strategy Routing">
      {/* Header + Segmented Switcher */}
      <div className="cf-header">
        <div>
          <div className="cf-title">Money Flow &amp; Strategy Routing</div>
          <div className="cf-sub">
            {actionableCount > 0
              ? `${actionableCount} action${actionableCount > 1 ? 's' : ''} requiring cash movement today`
              : 'All accounts balanced · tap any route or view all 4 playbooks'}
          </div>
        </div>
        <div className="cf-seg" role="tablist" aria-label="Money Flow View">
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'active'}
            className={`cf-seg-btn ${tab === 'active' ? 'active' : ''}`}
            onClick={() => setTab('active')}
          >
            Active Today ({activeRoutes.length})
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'playbooks'}
            className={`cf-seg-btn ${tab === 'playbooks' ? 'active' : ''}`}
            onClick={() => setTab('playbooks')}
          >
            All 4 Playbooks
          </button>
        </div>
      </div>

      {/* 3-Node Connected Cash Pipeline (Reconciled to the exact rupee) */}
      <div className="cf-pipeline">
        <div className={`cf-node ${buckets.account1_effective_idle_inr > 0 ? 'is-active' : ''}`}>
          <div className="cf-node-kicker">
            <Wallet size={13} /> Account 1 · Zerodha
          </div>
          <div className="cf-node-val mono">
            {inr(buckets.account1_effective_idle_inr)}
            <small>unencumbered</small>
          </div>
          <div className="cf-node-meta">
            Arb MF {inr(buckets.account1_arb_mf_inr)} · Cash {inr(buckets.account1_free_cash_inr)}
            {(buckets.account1_unsettled_cash_inr ?? 0) > 0
              ? ` · T+1 ${inr(buckets.account1_unsettled_cash_inr ?? 0)}`
              : ''}
          </div>
        </div>

        <div className="cf-connector cf-connector-desktop" aria-hidden="true">
          <ArrowRight size={16} />
        </div>
        <div className="cf-connector cf-connector-mobile" aria-hidden="true">
          <ArrowDown size={14} />
        </div>

        <div className="cf-node">
          <div className="cf-node-kicker">
            <Landmark size={13} /> Linked Bank Bridge
          </div>
          <div className="cf-node-val">UPI / ASBA Hub</div>
          <div className="cf-node-meta">
            Coin T+2 (≤15:00) · Console T+1 (≤21:30) · UPI Instant
          </div>
        </div>

        <div className="cf-connector cf-connector-desktop" aria-hidden="true">
          <ArrowRight size={16} />
        </div>
        <div className="cf-connector cf-connector-mobile" aria-hidden="true">
          <ArrowDown size={14} />
        </div>

        <div className={`cf-node ${buckets.account2_in_transit_inr > 0 ? 'is-active' : ''}`}>
          <div className="cf-node-kicker">
            <Building2 size={13} /> Account 2 · Buybacks
          </div>
          <div
            className="cf-node-val mono"
            style={{ color: buckets.account2_in_transit_inr > 0 ? 'var(--gold)' : 'var(--text)' }}
          >
            {inr(buckets.account2_in_transit_inr)}
            <small>in transit</small>
          </div>
          <div className="cf-node-meta">
            ₹0 permanent cash · sweeps back on settlement
          </div>
        </div>
      </div>

      {/* Strategy Route Cards */}
      <div className="cf-routes">
        {visibleRoutes.map((r) => {
          const uCls = urgencyClass(r.urgency);
          const isOpen = expandedId === r.id;
          return (
            <div key={r.id} className={`cf-route ${isOpen ? uCls : ''}`}>
              <button
                type="button"
                className="cf-route-head"
                onClick={() => setExpandedId(isOpen ? null : r.id)}
                aria-expanded={isOpen}
              >
                <div className="cf-route-top">
                  <div className="cf-route-title-wrap">
                    <span className="cf-route-title">{r.strategy}</span>
                    <span className={`cf-pill ${uCls}`}>{r.status_label}</span>
                  </div>
                  <div className="cf-route-amt mono">
                    {r.amount_inr > 0 ? <span>{inr(r.amount_inr)}</span> : null}
                    {isOpen ? <ChevronUp size={14} style={{ opacity: 0.65 }} /> : <ChevronDown size={14} style={{ opacity: 0.65 }} />}
                  </div>
                </div>

                <div className="cf-hop-row">
                  <div className="cf-hops">
                    <strong>{r.source}</strong>
                    <ArrowRight size={11} style={{ opacity: 0.55 }} />
                    <span>{r.via}</span>
                    <ArrowRight size={11} style={{ opacity: 0.55 }} />
                    <strong>{r.destination}</strong>
                  </div>
                  <span className="cf-eta-inline">
                    <Clock size={11} /> {r.timeline}
                  </span>
                </div>
              </button>

              {isOpen && (
                <div className="cf-route-body">
                  {r.steps.map((step, idx) => (
                    <div key={idx} className="cf-step">
                      <span className="cf-step-num mono">{idx + 1}</span>
                      <div className="cf-step-text">
                        <strong>{step.where}: </strong>
                        {step.action}
                      </div>
                      <span className="cf-step-eta mono">{step.eta}</span>
                    </div>
                  ))}

                  {r.transfer_presets && r.transfer_presets.length > 0 && (
                    <div className="cf-actions">
                      {r.transfer_presets.map((preset, pidx) => (
                        <button
                          key={pidx}
                          type="button"
                          className={pidx === 0 ? 'btn btn-primary' : 'btn'}
                          style={{ padding: '6px 12px', fontSize: 11.5 }}
                          onClick={() => onPrefillTransfer(preset)}
                        >
                          <CheckCircle2 size={13} /> {preset.label || 'Log Transfer'}
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
          );
        })}
      </div>

      {/* Priority Rule Footer */}
      <div className="cf-footer">
        <ShieldCheck size={14} style={{ flexShrink: 0, color: 'var(--emerald)', marginTop: 1 }} />
        <span>{priority_rule}</span>
      </div>
    </section>
  );
};
