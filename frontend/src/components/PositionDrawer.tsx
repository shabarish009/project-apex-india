import React, { useEffect } from 'react';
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

const podBadgeClass = (pod: string) => {
  if (pod.includes('POD1') || pod.includes('PASSIVE_EQ')) return 'badge badge-pod1';
  if (pod.includes('POD2')) return 'badge badge-pod2';
  if (pod.includes('POD4') || pod.includes('GOLD')) return 'badge badge-pod4';
  if (pod.includes('LIQUID') || pod.includes('ARB')) return 'badge badge-liq';
  return 'badge';
};

export const PositionDrawer: React.FC<Props> = ({ holding, navInr, blotter, onClose }) => {
  useEffect(() => {
    if (!holding) return;
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => {
      document.body.style.overflow = prevOverflow;
      window.removeEventListener('keydown', onKey);
    };
  }, [holding, onClose]);

  if (!holding) return null;

  const weightPct = navInr > 0 ? (holding.value_inr / navInr) * 100 : 0;
  const symU = holding.symbol.toUpperCase();
  const podU = holding.pod.toUpperCase();
  const is50aa = symU.startsWith('LIQUID');
  const isGold = symU.includes('GOLD') || podU.includes('GOLD');
  const LTCG_DAYS = 366;
  const ltcgProgress = Math.min(100, (holding.holding_days / LTCG_DAYS) * 100);
  const daysLeft = Math.max(0, LTCG_DAYS - holding.holding_days);
  const symFills = blotter.filter((b) => b.symbol === holding.symbol).slice(0, 12);

  const taxLabel = is50aa
    ? 'Section 50AA (Always Slab Rate)'
    : isGold
      ? daysLeft === 0
        ? 'Gold LTCG Eligible (13.0%)'
        : `${daysLeft}d to Gold LTCG (31.2% → 13.0%)`
      : daysLeft === 0
        ? 'Sec 112A LTCG Eligible (13.0%)'
        : `${daysLeft}d to LTCG (20.8% → 13.0%)`;

  return (
    <div className="drawer-backdrop" onClick={onClose}>
      <div className="drawer-panel" onClick={(e) => e.stopPropagation()}>
        <div className="card-header" style={{ paddingBottom: 12, borderBottom: '1px solid var(--border)' }}>
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <span className="mono" style={{ fontSize: 18, fontWeight: 700 }}>{holding.symbol}</span>
              <span className={podBadgeClass(holding.pod)}>{holding.pod}</span>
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
              {is50aa ? 'Tax Treatment' : '365-Day LTCG Countdown'}
            </span>
            <span className="mono" style={{ fontSize: 11, color: is50aa ? 'var(--amber)' : 'var(--cyan)' }}>
              {taxLabel}
            </span>
          </div>
          {!is50aa && (
            <div className="bar-track">
              <div className="bar-seg" style={{ width: `${ltcgProgress}%`, background: daysLeft === 0 ? 'var(--emerald)' : 'var(--cyan)' }} />
            </div>
          )}
          <div className="metric-sub mono" style={{ marginTop: 5 }}>
            Held {holding.holding_days} days · Value {inr(holding.value_inr, 0)}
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
