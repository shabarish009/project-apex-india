import React, { useState } from 'react';
import { ArrowRight, Building2, CheckCircle2, Clock, Landmark, ShieldCheck, Wallet } from 'lucide-react';

export interface CapitalFlowStep {
  where: string;
  action: string;
  eta: string;
}

export interface CapitalFlowTransferPreset {
  direction: 'DEMAT1_TO_BANK' | 'BANK_TO_DEMAT2' | 'DEMAT2_TO_BANK' | 'BANK_TO_DEMAT1';
  amount_inr: number;
  note: string;
}

export interface CapitalFlowRoute {
  id: string;
  strategy: string;
  urgency: 'ACTION_REQUIRED' | 'WARNING' | 'IN_TRANSIT' | 'OPTIMIZE' | 'STANDBY' | string;
  status_label: string;
  amount_inr: number;
  source: string;
  via: string;
  destination: string;
  timeline: string;
  transfer_preset?: CapitalFlowTransferPreset | null;
  steps: CapitalFlowStep[];
}

export interface CapitalFlowPlan {
  as_of_date: string;
  priority_rule: string;
  buckets: {
    account1_free_cash_inr: number;
    account1_arb_mf_inr: number;
    account1_effective_idle_inr: number;
    account2_in_transit_inr: number;
  };
  routes: CapitalFlowRoute[];
}

interface Props {
  plan: CapitalFlowPlan;
  onPrefillTransfer: (preset: CapitalFlowTransferPreset) => void;
}

const inr = (v: number) =>
  '₹' + Number(v || 0).toLocaleString('en-IN', { minimumFractionDigits: 0, maximumFractionDigits: 0 });

const urgencyStyle = (u: string): { bg: string; color: string; border: string } => {
  switch (u) {
    case 'ACTION_REQUIRED':
      return { bg: 'rgba(16, 185, 129, 0.12)', color: 'var(--emerald)', border: 'rgba(16, 185, 129, 0.28)' };
    case 'WARNING':
      return { bg: 'rgba(245, 158, 11, 0.14)', color: 'var(--amber)', border: 'rgba(245, 158, 11, 0.32)' };
    case 'IN_TRANSIT':
      return { bg: 'rgba(59, 130, 246, 0.12)', color: '#60a5fa', border: 'rgba(59, 130, 246, 0.28)' };
    case 'OPTIMIZE':
      return { bg: 'rgba(168, 85, 247, 0.12)', color: '#c084fc', border: 'rgba(168, 85, 247, 0.28)' };
    default:
      return { bg: 'rgba(148, 163, 184, 0.10)', color: 'var(--text-muted)', border: 'var(--border)' };
  }
};

export const CapitalFlowGuide: React.FC<Props> = ({ plan, onPrefillTransfer }) => {
  const [expandedId, setExpandedId] = useState<string | null>(
    plan.routes.find((r) => r.urgency === 'ACTION_REQUIRED' || r.urgency === 'WARNING')?.id
      ?? plan.routes[0]?.id
      ?? null,
  );

  const { buckets, routes, priority_rule } = plan;

  return (
    <section
      style={{
        marginTop: 18,
        padding: '16px 18px',
        borderRadius: 14,
        border: '1px solid var(--border)',
        background: 'var(--surface)',
      }}
    >
      {/* Header */}
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          gap: 10,
          flexWrap: 'wrap',
          marginBottom: 14,
        }}
      >
        <div>
          <div style={{ fontSize: 13.5, fontWeight: 700, color: 'var(--text)', letterSpacing: '-0.01em' }}>
            Money Flow &amp; Strategy Routing
          </div>
          <div style={{ fontSize: 11.5, color: 'var(--text-dim)', marginTop: 2 }}>
            Exact source, transfer path, and settlement timing for every strategy
          </div>
        </div>
        <span
          style={{
            fontSize: 11,
            fontWeight: 600,
            color: 'var(--text-muted)',
            padding: '4px 9px',
            borderRadius: 999,
            border: '1px solid var(--border)',
            background: 'var(--bg)',
          }}
        >
          {routes.length} active {routes.length === 1 ? 'route' : 'routes'}
        </span>
      </div>

      {/* 3-Node Live Pipeline */}
      <div
        style={{
          display: 'grid',
          gridTemplateColumns: 'repeat(auto-fit, minmax(170px, 1fr))',
          gap: 10,
          marginBottom: 16,
        }}
      >
        <div
          style={{
            padding: '11px 13px',
            borderRadius: 11,
            border: '1px solid var(--border)',
            background: 'var(--bg)',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 11, color: 'var(--text-dim)', fontWeight: 600 }}>
            <Wallet size={13} /> Account 1 · Zerodha
          </div>
          <div className="mono" style={{ fontSize: 15, fontWeight: 700, color: 'var(--text)', marginTop: 4 }}>
            {inr(buckets.account1_effective_idle_inr)}
            <span style={{ fontSize: 11, fontWeight: 500, color: 'var(--text-dim)', marginLeft: 5 }}>idle</span>
          </div>
          <div style={{ fontSize: 11, color: 'var(--text-muted)', marginTop: 3 }}>
            Arb MF {inr(buckets.account1_arb_mf_inr)} · Cash {inr(buckets.account1_free_cash_inr)}
          </div>
        </div>

        <div
          style={{
            padding: '11px 13px',
            borderRadius: 11,
            border: '1px solid var(--border)',
            background: 'var(--bg)',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 11, color: 'var(--text-dim)', fontWeight: 600 }}>
            <Landmark size={13} /> Linked Bank Bridge
          </div>
          <div style={{ fontSize: 13.5, fontWeight: 700, color: 'var(--text)', marginTop: 4 }}>
            UPI / IMPS Hub
          </div>
          <div style={{ fontSize: 11, color: 'var(--text-muted)', marginTop: 3 }}>
            Coin T+2 · Console T+1 · UPI Instant
          </div>
        </div>

        <div
          style={{
            padding: '11px 13px',
            borderRadius: 11,
            border: '1px solid var(--border)',
            background: 'var(--bg)',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 11, color: 'var(--text-dim)', fontWeight: 600 }}>
            <Building2 size={13} /> Account 2 · Buybacks
          </div>
          <div className="mono" style={{ fontSize: 15, fontWeight: 700, color: buckets.account2_in_transit_inr > 0 ? '#60a5fa' : 'var(--text)', marginTop: 4 }}>
            {inr(buckets.account2_in_transit_inr)}
            <span style={{ fontSize: 11, fontWeight: 500, color: 'var(--text-dim)', marginLeft: 5 }}>in transit</span>
          </div>
          <div style={{ fontSize: 11, color: 'var(--text-muted)', marginTop: 3 }}>
            ₹0 permanent cash · sweeps back
          </div>
        </div>
      </div>

      {/* Strategy-Specific Route Cards */}
      <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
        {routes.map((r) => {
          const st = urgencyStyle(r.urgency);
          const isOpen = expandedId === r.id;
          return (
            <div
              key={r.id}
              style={{
                borderRadius: 12,
                border: `1px solid ${isOpen ? st.border : 'var(--border)'}`,
                background: 'var(--bg)',
                overflow: 'hidden',
              }}
            >
              {/* Route Summary Header (clickable to expand/collapse) */}
              <button
                type="button"
                onClick={() => setExpandedId(isOpen ? null : r.id)}
                style={{
                  width: '100%',
                  textAlign: 'left',
                  background: 'transparent',
                  border: 'none',
                  padding: '12px 14px',
                  cursor: 'pointer',
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 8,
                }}
              >
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                    <span style={{ fontSize: 13, fontWeight: 700, color: 'var(--text)' }}>{r.strategy}</span>
                    <span
                      style={{
                        fontSize: 10.5,
                        fontWeight: 700,
                        padding: '2px 8px',
                        borderRadius: 999,
                        background: st.bg,
                        color: st.color,
                        border: `1px solid ${st.border}`,
                      }}
                    >
                      {r.status_label}
                    </span>
                  </div>
                  <div className="mono" style={{ fontSize: 13, fontWeight: 700, color: 'var(--text)' }}>
                    {inr(r.amount_inr)}
                  </div>
                </div>

                {/* FROM -> VIA -> TO strip */}
                <div
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: 6,
                    flexWrap: 'wrap',
                    fontSize: 11.5,
                    color: 'var(--text-muted)',
                  }}
                >
                  <span style={{ color: 'var(--text)', fontWeight: 600 }}>{r.source}</span>
                  <ArrowRight size={12} style={{ opacity: 0.6 }} />
                  <span>{r.via}</span>
                  <ArrowRight size={12} style={{ opacity: 0.6 }} />
                  <span style={{ color: 'var(--text)', fontWeight: 600 }}>{r.destination}</span>
                  <span style={{ marginLeft: 'auto', display: 'inline-flex', alignItems: 'center', gap: 4, fontSize: 11, color: 'var(--text-dim)' }}>
                    <Clock size={11} /> {r.timeline}
                  </span>
                </div>
              </button>

              {/* Expanded Step-by-Step Instructions */}
              {isOpen && (
                <div
                  style={{
                    borderTop: '1px solid var(--border)',
                    padding: '12px 14px',
                    display: 'flex',
                    flexDirection: 'column',
                    gap: 8,
                  }}
                >
                  {r.steps.map((step, idx) => (
                    <div
                      key={idx}
                      style={{
                        display: 'flex',
                        alignItems: 'flex-start',
                        gap: 10,
                        fontSize: 12,
                        lineHeight: 1.45,
                      }}
                    >
                      <span
                        className="mono"
                        style={{
                          minWidth: 20,
                          height: 20,
                          borderRadius: 999,
                          background: st.bg,
                          color: st.color,
                          display: 'inline-flex',
                          alignItems: 'center',
                          justifyContent: 'center',
                          fontSize: 11,
                          fontWeight: 700,
                          marginTop: 1,
                        }}
                      >
                        {idx + 1}
                      </span>
                      <div style={{ flex: 1 }}>
                        <span style={{ fontWeight: 700, color: 'var(--text)' }}>{step.where}: </span>
                        <span style={{ color: 'var(--text-muted)' }}>{step.action}</span>
                      </div>
                      <span
                        style={{
                          fontSize: 10.5,
                          color: 'var(--text-dim)',
                          whiteSpace: 'nowrap',
                          padding: '2px 6px',
                          borderRadius: 6,
                          border: '1px solid var(--border)',
                        }}
                      >
                        {step.eta}
                      </span>
                    </div>
                  ))}

                  {r.transfer_preset && (
                    <div style={{ display: 'flex', justifyContent: 'flex-end', marginTop: 4 }}>
                      <button
                        type="button"
                        className="btn btn-primary"
                        style={{ padding: '6px 12px', fontSize: 11.5 }}
                        onClick={() => onPrefillTransfer(r.transfer_preset!)}
                      >
                        <CheckCircle2 size={13} /> Log This Transfer
                      </button>
                    </div>
                  )}
                </div>
              )}
            </div>
          );
        })}
      </div>

      {/* Priority / Conflict Rule Footer */}
      <div
        style={{
          marginTop: 12,
          paddingTop: 10,
          borderTop: '1px solid var(--border)',
          display: 'flex',
          alignItems: 'center',
          gap: 7,
          fontSize: 11,
          color: 'var(--text-dim)',
        }}
      >
        <ShieldCheck size={13} style={{ flexShrink: 0, color: 'var(--emerald)' }} />
        <span>{priority_rule}</span>
      </div>
    </section>
  );
};
