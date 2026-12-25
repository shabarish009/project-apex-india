import React, { useMemo, useRef, useState } from 'react';
import type { ChartTrackKey, NavPoint } from '../types';

interface Props {
  history: NavPoint[];
  track: ChartTrackKey;
}

export const EquityChart: React.FC<Props> = ({ history, track }) => {
  const [mode, setMode] = useState<'return' | 'drawdown'>('return');
  const [range, setRange] = useState<'1M' | '3M' | 'ALL'>('ALL');
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);
  const svgRef = useRef<SVGSVGElement | null>(null);

  const series = useMemo(() => {
    if (!history.length) return [];
    const sliced = range === '1M' ? history.slice(-22) : range === '3M' ? history.slice(-66) : history;
    let peakD2 = -Infinity;
    let peakLtcg = -Infinity;
    let peakV5a = -Infinity;
    let peakPas = -Infinity;
    let peakN = -Infinity;
    return sliced.map((pt) => {
      const v5aNav = pt.v5a_nav_inr ?? 300_000;
      const d2Nav = pt.dynamic_2d_nav_inr ?? v5aNav;
      const ltcgNav = pt.ltcg15_nav_inr ?? 300_000;
      const pasNav = pt.passive_nav_inr ?? 300_000;
      peakD2 = Math.max(peakD2, d2Nav);
      peakLtcg = Math.max(peakLtcg, ltcgNav);
      peakV5a = Math.max(peakV5a, v5aNav);
      peakPas = Math.max(peakPas, pasNav);
      peakN = Math.max(peakN, pt.nifty50_close);
      return {
        date: pt.date,
        d2Ret: pt.dynamic_2d_ret_pct ?? pt.v5a_ret_pct ?? 0,
        ltcgRet: pt.ltcg15_ret_pct ?? 0,
        v5aRet: pt.v5a_ret_pct ?? 0,
        pasRet: pt.passive_ret_pct ?? 0,
        nRet: pt.nifty50_ret_pct,
        d2Dd: peakD2 > 0 ? ((d2Nav / peakD2) - 1) * 100 : 0,
        ltcgDd: peakLtcg > 0 ? ((ltcgNav / peakLtcg) - 1) * 100 : 0,
        v5aDd: peakV5a > 0 ? ((v5aNav / peakV5a) - 1) * 100 : 0,
        pasDd: peakPas > 0 ? ((pasNav / peakPas) - 1) * 100 : 0,
        nDd: peakN > 0 ? ((pt.nifty50_close / peakN) - 1) * 100 : 0,
      };
    });
  }, [history, range]);

  const W = 640;
  const H = 205;
  const PAD = { t: 14, r: 12, b: 22, l: 44 };

  const activeKey = useMemo(() => {
    if (track === 'DYNAMIC_2D') return mode === 'return' ? 'd2Ret' : 'd2Dd';
    if (track === 'APEX_LTCG_15') return mode === 'return' ? 'ltcgRet' : 'ltcgDd';
    if (track === 'V5A_CORE') return mode === 'return' ? 'v5aRet' : 'v5aDd';
    return mode === 'return' ? 'pasRet' : 'pasDd';
  }, [track, mode]);

  const activeColor =
    track === 'DYNAMIC_2D'
      ? '#d6b36a'
      : track === 'APEX_LTCG_15'
        ? '#34d399'
        : track === 'V5A_CORE'
          ? '#60a5fa'
          : '#eab308';

  const activeLabel =
    track === 'DYNAMIC_2D'
      ? 'V5A + Buybacks (2D)'
      : track === 'APEX_LTCG_15'
        ? 'LTCG-15'
        : track === 'V5A_CORE'
          ? 'V5A Core'
          : '80/20 Passive';

  const { minY, maxY, toX, toY } = useMemo(() => {
    const vals: number[] = [0];
    series.forEach((p) => {
      if (mode === 'return') vals.push(p[activeKey], p.pasRet, p.nRet);
      else vals.push(p[activeKey], p.pasDd, p.nDd);
    });
    const rawMin = Math.min(...vals);
    const rawMax = Math.max(...vals);
    const span = Math.max(1.2, rawMax - rawMin);
    const lo = rawMin - span * 0.15;
    const hi = rawMax + span * 0.15;
    const xFn = (i: number) =>
      series.length <= 1
        ? PAD.l + (W - PAD.l - PAD.r) / 2
        : PAD.l + (i / (series.length - 1)) * (W - PAD.l - PAD.r);
    const yFn = (v: number) => PAD.t + ((hi - v) / (hi - lo)) * (H - PAD.t - PAD.b);
    return { minY: lo, maxY: hi, toX: xFn, toY: yFn };
  }, [series, mode, activeKey]);

  const pathFor = (
    key: 'd2Ret' | 'ltcgRet' | 'v5aRet' | 'pasRet' | 'nRet' | 'd2Dd' | 'ltcgDd' | 'v5aDd' | 'pasDd' | 'nDd'
  ) => series.map((p, i) => `${i === 0 ? 'M' : 'L'} ${toX(i).toFixed(1)} ${toY(p[key]).toFixed(1)}`).join(' ');

  const areaForActive = useMemo(() => {
    if (series.length < 2) return '';
    const baseY = toY(minY);
    return `${pathFor(activeKey)} L ${toX(series.length - 1).toFixed(1)} ${baseY.toFixed(1)} L ${toX(0).toFixed(1)} ${baseY.toFixed(1)} Z`;
  }, [series, activeKey, minY, toX, toY]);

  const handleScrub = (clientX: number) => {
    if (!svgRef.current || series.length === 0) return;
    const rect = svgRef.current.getBoundingClientRect();
    const relX = ((clientX - rect.left) / rect.width) * W;
    const frac = Math.max(0, Math.min(1, (relX - PAD.l) / (W - PAD.l - PAD.r)));
    setHoverIdx(Math.round(frac * (series.length - 1)));
  };

  const activeIdx = hoverIdx !== null && series[hoverIdx] ? hoverIdx : series.length - 1;
  const active = series[activeIdx];

  return (
    <div className="card">
      <div className="card-header">
        <div className="card-title">Performance Curve</div>
        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
          <div className="track-switch">
            {(['1M', '3M', 'ALL'] as const).map((r) => (
              <button key={r} className={range === r ? 'active-v4' : ''} onClick={() => setRange(r)}>
                {r}
              </button>
            ))}
          </div>
          <div className="track-switch">
            <button className={mode === 'return' ? 'active-v4' : ''} onClick={() => setMode('return')}>
              Return
            </button>
            <button className={mode === 'drawdown' ? 'active-v3' : ''} onClick={() => setMode('drawdown')}>
              Drawdown
            </button>
          </div>
        </div>
      </div>

      {active && (
        <div className="kpi-sub mono" style={{ fontSize: 11.5 }}>
          <span style={{ color: 'var(--text-dim)' }}>{active.date}</span>
          <span style={{ color: activeColor, fontWeight: 600 }}>
            {activeLabel} {mode === 'return' ? `${active[activeKey] >= 0 ? '+' : ''}${active[activeKey].toFixed(2)}%` : `${active[activeKey].toFixed(2)}%`}
          </span>
          {track !== 'PASSIVE_80_20' && (
            <span style={{ color: '#eab308', opacity: 0.85 }}>
              80/20 {mode === 'return' ? `${active.pasRet >= 0 ? '+' : ''}${active.pasRet.toFixed(2)}%` : `${active.pasDd.toFixed(2)}%`}
            </span>
          )}
          <span style={{ color: 'var(--text-muted)' }}>
            Nifty {mode === 'return' ? `${active.nRet >= 0 ? '+' : ''}${active.nRet.toFixed(2)}%` : `${active.nDd.toFixed(2)}%`}
          </span>
        </div>
      )}

      {series.length === 0 ? (
        <div style={{ padding: '40px 0', textAlign: 'center', color: 'var(--text-dim)' }}>
          No NAV history snapshots yet.
        </div>
      ) : (
        <svg
          ref={svgRef}
          viewBox={`0 0 ${W} ${H}`}
          style={{ width: '100%', height: 'auto', display: 'block', touchAction: 'none', cursor: 'crosshair' }}
          onPointerDown={(e) => handleScrub(e.clientX)}
          onPointerMove={(e) => handleScrub(e.clientX)}
          onPointerLeave={() => setHoverIdx(null)}
        >
          <defs>
            <linearGradient id="activeGrad" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={activeColor} stopOpacity="0.26" />
              <stop offset="100%" stopColor={activeColor} stopOpacity="0.0" />
            </linearGradient>
          </defs>

          {[0, 0.33, 0.66, 1].map((t) => {
            const val = maxY - t * (maxY - minY);
            const y = toY(val);
            return (
              <g key={t}>
                <line x1={PAD.l} x2={W - PAD.r} y1={y} y2={y} stroke="rgba(255,255,255,0.06)" strokeDasharray="3 3" />
                <text x={PAD.l - 6} y={y + 4} textAnchor="end" fontSize="11" fill="#64748b" fontFamily="var(--mono)">
                  {val.toFixed(1)}%
                </text>
              </g>
            );
          })}

          <line x1={PAD.l} x2={W - PAD.r} y1={toY(0)} y2={toY(0)} stroke="rgba(255,255,255,0.16)" />

          {series.length > 1 ? (
            <>
              <path d={areaForActive} fill="url(#activeGrad)" />
              <path d={pathFor(mode === 'return' ? 'nRet' : 'nDd')} fill="none" stroke="#64748b" strokeWidth="1.5" strokeDasharray="4 4" />
              {track !== 'PASSIVE_80_20' && (
                <path d={pathFor(mode === 'return' ? 'pasRet' : 'pasDd')} fill="none" stroke="#eab308" strokeWidth="1.4" opacity={0.45} />
              )}
              <path d={pathFor(activeKey)} fill="none" stroke={activeColor} strokeWidth="2.6" opacity={1} />
            </>
          ) : (
            <>
              <circle cx={toX(0)} cy={toY(mode === 'return' ? series[0].nRet : series[0].nDd)} r="4" fill="#64748b" />
              <circle cx={toX(0)} cy={toY(series[0][activeKey])} r="5.5" fill={activeColor} />
            </>
          )}

          {active && (
            <g>
              <line x1={toX(activeIdx)} x2={toX(activeIdx)} y1={PAD.t} y2={H - PAD.b} stroke={activeColor} strokeOpacity="0.45" strokeDasharray="2 2" />
              <circle
                cx={toX(activeIdx)}
                cy={toY(active[activeKey])}
                r="4.5"
                fill={activeColor}
                stroke="#07090e"
                strokeWidth="2"
              />
            </g>
          )}
        </svg>
      )}
    </div>
  );
};
