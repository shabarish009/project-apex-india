import React from 'react';
import { X } from 'lucide-react';
import type { BlotterEntry, Holding } from '../types';

interface Props {
  holding: Holding | null;
  navInr: number;
  blotter: BlotterEntry[];
  onClose: () => void;
}

const inr = (v: number, digits = 2) =>
  '₹' + Number(v || 0).toLocaleString('en-IN', { minimumFractionDigits: digits, maximumFractionDigits: digits });

export const PositionDrawer: React.FC<Props> = ({ holding, navInr, blotter, onClose }) => {
  if (!holding) return null;

  const weightPct = navInr > 0 ? (holding.value_inr / navInr) * 100 : 0;
  const is50aa = holding.symbol.toUpperCase().startsWith('LIQUID');
  const ltcgProgress = Math.min(100, (holding.holding_days / 365) * 100);
  const daysLeft = Math.max(0, 365 - holding.holding_days);
  const symFills = blotter.filter((b) => b.symbol === holding.symbol).slice(0, 12);

  return (
    <div className="drawer-backdrop" onClick={onClose}>
      <div className="drawer-panel" onClick={(e) => e.stopPropagation()}>
        <div className="card-header" style={{ paddingBottom: 12, borderBottom: '1px solid var(--border)' }}>
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <span className="mono" style={{ fontSize: 18, fontWeight: 700 }}>{holding.symbol}</span>
              <span className="badge badge-pod1">{holding.pod}</span>
            </div>
            <div className="mono" style={{ fontSize: 12, color: 'var(--text-muted)', marginTop: 2 }}>
              {holding.qty} shares · {weightPct.toFixed(1)}% of Portfolio
            </div>
          </div>
          <button className="btn" onClick={onClose} aria-label="Close">
            <X size={15} />
          </button>
        </div>

        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
          <div className="metric-box">
            <div className="metric-label">Live LTP</div>
            <div className="metric-val">{inr(holding.ltp)}</div>
            <div className="metric-sub mono">Avg {inr(holding.avg_price)}</div>
          </div>
          <div className="metric-box">
            <div className="metric-label">Unrealised P&amp;L</div>
            <div className={`metric-val ${holding.pnl_inr >= 0 ? 'pos' : 'neg'}`}>
              {holding.pnl_inr >= 0 ? '+' : ''}{inr(holding.pnl_inr)}
            </div>
            <div className={`metric-sub mono ${holding.pnl_pct >= 0 ? 'pos' : 'neg'}`}>
              {holding.pnl_pct >= 0 ? '+' : ''}{holding.pnl_pct.toFixed(2)}%
            </div>
          </div>
        </div>

        <div className="metric-box">
          <div className="m-row" style={{ marginBottom: 6 }}>
            <span className="metric-label" style={{ marginBottom: 0 }}>
              {is50aa ? 'Section 50AA Tax Class' : 'LTCG 365-Day Tax Countdown'}
            </span>
            <span className="mono" style={{ fontSize: 11, color: is50aa ? 'var(--amber)' : 'var(--cyan)' }}>
              {is50aa ? 'Slab Rate (Always STCG)' : daysLeft === 0 ? 'LTCG Eligible (13.0%)' : `${daysLeft}d to LTCG`}
            </span>
          </div>
          {!is50aa && (
            <div className="bar-track">
              <div className="bar-seg" style={{ width: `${ltcgProgress}%`, background: daysLeft === 0 ? 'var(--emerald)' : 'var(--cyan)' }} />
            </div>
          )}
          <div className="metric-sub mono" style={{ marginTop: 5 }}>
            Held {holding.holding_days} days · Market Value {inr(holding.value_inr, 0)}
          </div>
        </div>

        <div>
          <div className="card-title" style={{ marginBottom: 8 }}>Recent SHA-256 Fills ({symFills.length})</div>
          {symFills.length === 0 ? (
            <div style={{ color: 'var(--text-dim)', fontSize: 12.5 }}>No blotter fills recorded for this symbol.</div>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8, maxHeight: 240, overflowY: 'auto' }}>
              {symFills.map((f) => (
                <div key={f.entry_hash} className="metric-box">
                  <div className="m-row">
                    <span className={`badge ${f.side.includes('BUY') ? 'badge-liq' : 'badge-pod4'}`}>{f.side}</span>
                    <span className="mono" style={{ fontSize: 11.5 }}>{f.trade_date}</span>
                  </div>
                  <div className="m-row mono" style={{ fontSize: 11.5, color: 'var(--text-muted)', marginTop: 4 }}>
                    <span>{f.qty} @ {inr(f.fill_price_inr)}</span>
                    <span>Hash {f.entry_hash.slice(0, 8)}…</span>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
