import React from 'react';
import { Radio } from 'lucide-react';

interface Props {
  freeCashInr: number;
  navInr: number;
  marketOpen: boolean;
  pod3NotionalInr: number;
}

const inr = (v: number) => '₹' + Math.round(v || 0).toLocaleString('en-IN');

export const Pod3Radar: React.FC<Props> = ({ freeCashInr, navInr, marketOpen, pod3NotionalInr }) => {
  // Real Zerodha MTF free-cash capacity (90% usable after 10% RMS buffer, ~23.25% blended margin)
  const usableCash = freeCashInr * 0.90;
  const maxFundableNotional = usableCash / 0.2325;
  const targetNotional = navInr * 1.50;
  const fundingPct = targetNotional > 0 ? Math.min(100, (maxFundableNotional / targetNotional) * 100) : 0;

  return (
    <div className="card">
      <div className="card-header">
        <div style={{ display: 'flex', alignItems: 'center', gap: 7 }}>
          <Radio size={14} color={pod3NotionalInr > 0 ? 'var(--amber)' : 'var(--cyan)'} />
          <span className="card-title">Pod 3 Overnight MTF Radar (Frozen 15:20 → 09:20)</span>
        </div>
        <span className={`pill ${pod3NotionalInr > 0 ? 'pill-warn' : marketOpen ? 'pill-shadow' : ''}`}>
          {pod3NotionalInr > 0 ? 'OVERNIGHT ACTIVE' : marketOpen ? 'ARMED · WATCHING' : 'STANDBY'}
        </span>
      </div>

      <div className="grid-2-eq">
        <div className="metric-box">
          <div className="m-row">
            <span className="metric-label" style={{ marginBottom: 0 }}>NIFTYBEES Trigger</span>
            <span className="mono" style={{ fontSize: 11.5, color: 'var(--cyan)', fontWeight: 700 }}>&gt; +0.75%</span>
          </div>
          <div className="metric-sub mono" style={{ marginTop: 4 }}>09:20 → 15:20 IST · 20.0% MTF Margin</div>
        </div>
        <div className="metric-box">
          <div className="m-row">
            <span className="metric-label" style={{ marginBottom: 0 }}>BANKBEES Trigger</span>
            <span className="mono" style={{ fontSize: 11.5, color: 'var(--violet)', fontWeight: 700 }}>&gt; +1.00%</span>
          </div>
          <div className="metric-sub mono" style={{ marginTop: 4 }}>09:20 → 15:20 IST · 26.5% MTF Margin</div>
        </div>
      </div>

      <div>
        <div className="m-row" style={{ marginBottom: 5 }}>
          <span className="metric-label" style={{ marginBottom: 0 }}>MTF Cash Capacity</span>
          <span className="mono" style={{ fontSize: 11.5, color: 'var(--emerald)', whiteSpace: 'nowrap', flexShrink: 0 }}>
            {inr(Math.min(maxFundableNotional, targetNotional))} / {inr(targetNotional)} ({fundingPct.toFixed(0)}%)
          </span>
        </div>
        <div className="bar-track">
          <div className="bar-seg" style={{ width: `${fundingPct}%`, background: fundingPct >= 80 ? 'var(--emerald)' : 'var(--amber)' }} />
        </div>
      </div>
    </div>
  );
};
