import React, { useMemo, useState } from 'react';
import type { NavPoint } from '../types';

interface Props {
  history: NavPoint[];
}

export const EquityChart: React.FC<Props> = ({ history }) => {
  const [mode, setMode] = useState<'return' | 'drawdown'>('return');
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);

  const series = useMemo(() => {
    if (!history.length) return [];
    let peakV4 = -Infinity;
    let peakV3 = -Infinity;
    let peakN = -Infinity;
    return history.map((pt) => {
      const v4 = pt.v4_nav_inr;
      const v3 = pt.v3_nav_inr;
      const n50 = pt.nifty50_close;
      peakV4 = Math.max(peakV4, v4);
      peakV3 = Math.max(peakV3, v3);
      peakN = Math.max(peakN, n50);
      return {
        date: pt.date,
        v4Ret: pt.v4_ret_pct,
        v3Ret: pt.v3_ret_pct,
        nRet: pt.nifty50_ret_pct,
        v4Dd: peakV4 > 0 ? ((v4 / peakV4) - 1) * 100 : 0,
        v3Dd: peakV3 > 0 ? ((v3 / peakV3) - 1) * 100 : 0,
        nDd: peakN > 0 ? ((n50 / peakN) - 1) * 100 : 0,
      };
    });
  }, [history]);

  const W = 760;
  const H = 220;
  const PAD = { t: 16, r: 16, b: 28, l: 48 };

  const { minY, maxY, toX, toY } = useMemo(() => {
    const vals: number[] = [0];
    series.forEach((p) => {
      if (mode === 'return') vals.push(p.v4Ret, p.v3Ret, p.nRet);
      else vals.push(p.v4Dd, p.v3Dd, p.nDd);
    });
    const rawMin = Math.min(...vals);
    const rawMax = Math.max(...vals);
    const span = Math.max(2, rawMax - rawMin);
    const lo = rawMin - span * 0.12;
    const hi = rawMax + span * 0.12;
    const xFn = (i: number) =>
      series.length <= 1
        ? PAD.l + (W - PAD.l - PAD.r) / 2
        : PAD.l + (i / (series.length - 1)) * (W - PAD.l - PAD.r);
    const yFn = (v: number) => PAD.t + ((hi - v) / (hi - lo)) * (H - PAD.t - PAD.b);
    return { minY: lo, maxY: hi, toX: xFn, toY: yFn };
  }, [series, mode]);

  const pathFor = (key: 'v4Ret' | 'v3Ret' | 'nRet' | 'v4Dd' | 'v3Dd' | 'nDd') =>
    series.map((p, i) => `${i === 0 ? 'M' : 'L'} ${toX(i).toFixed(1)} ${toY(p[key]).toFixed(1)}`).join(' ');

  const active = hoverIdx !== null && series[hoverIdx] ? series[hoverIdx] : series[series.length - 1];

  return (
    <div className="card">
      <div className="card-header">
        <div>
          <div className="card-title">Performance Curve · V4 vs V3 vs Nifty 50</div>
          {active && (
            <div className="kpi-sub mono" style={{ marginTop: 4 }}>
              <span>{active.date}</span>
              <span style={{ color: 'var(--cyan)' }}>
                V4 {mode === 'return' ? `${active.v4Ret >= 0 ? '+' : ''}${active.v4Ret.toFixed(2)}%` : `${active.v4Dd.toFixed(2)}%`}
              </span>
              <span style={{ color: 'var(--violet)' }}>
                V3 {mode === 'return' ? `${active.v3Ret >= 0 ? '+' : ''}${active.v3Ret.toFixed(2)}%` : `${active.v3Dd.toFixed(2)}%`}
              </span>
              <span style={{ color: 'var(--text-muted)' }}>
                Nifty {mode === 'return' ? `${active.nRet >= 0 ? '+' : ''}${active.nRet.toFixed(2)}%` : `${active.nDd.toFixed(2)}%`}
              </span>
            </div>
          )}
        </div>
        <div className="track-switch">
          <button className={mode === 'return' ? 'active-v4' : ''} onClick={() => setMode('return')}>
            Return %
          </button>
          <button className={mode === 'drawdown' ? 'active-v3' : ''} onClick={() => setMode('drawdown')}>
            Drawdown %
          </button>
        </div>
      </div>

      {series.length === 0 ? (
        <div style={{ padding: '48px 0', textAlign: 'center', color: 'var(--text-dim)' }}>
          No NAV history snapshots recorded yet.
        </div>
      ) : (
        <svg
          viewBox={`0 0 ${W} ${H}`}
          style={{ width: '100%', height: 'auto', display: 'block', overflow: 'visible' }}
          onMouseLeave={() => setHoverIdx(null)}
        >
          {[0, 0.25, 0.5, 0.75, 1].map((t) => {
            const val = maxY - t * (maxY - minY);
            const y = toY(val);
            return (
              <g key={t}>
                <line x1={PAD.l} x2={W - PAD.r} y1={y} y2={y} stroke="rgba(255,255,255,0.06)" strokeDasharray="3 3" />
                <text x={PAD.l - 8} y={y + 4} textAnchor="end" fontSize="10" fill="#64748b" fontFamily="var(--mono)">
                  {val.toFixed(1)}%
                </text>
              </g>
            );
          })}

          <line x1={PAD.l} x2={W - PAD.r} y1={toY(0)} y2={toY(0)} stroke="rgba(255,255,255,0.16)" />

          {series.length > 1 ? (
            <>
              <path d={pathFor(mode === 'return' ? 'nRet' : 'nDd')} fill="none" stroke="#64748b" strokeWidth="1.5" strokeDasharray="4 4" />
              <path d={pathFor(mode === 'return' ? 'v3Ret' : 'v3Dd')} fill="none" stroke="#a78bfa" strokeWidth="2" />
              <path d={pathFor(mode === 'return' ? 'v4Ret' : 'v4Dd')} fill="none" stroke="#38bdf8" strokeWidth="2.5" />
            </>
          ) : (
            <>
              <circle cx={toX(0)} cy={toY(mode === 'return' ? series[0].nRet : series[0].nDd)} r="4" fill="#64748b" />
              <circle cx={toX(0)} cy={toY(mode === 'return' ? series[0].v3Ret : series[0].v3Dd)} r="4.5" fill="#a78bfa" />
              <circle cx={toX(0)} cy={toY(mode === 'return' ? series[0].v4Ret : series[0].v4Dd)} r="5" fill="#38bdf8" />
            </>
          )}

          {series.map((p, i) => (
            <rect
              key={p.date + i}
              x={toX(i) - 12}
              y={PAD.t}
              width={24}
              height={H - PAD.t - PAD.b}
              fill="transparent"
              onMouseEnter={() => setHoverIdx(i)}
            />
          ))}
        </svg>
      )}
    </div>
  );
};
