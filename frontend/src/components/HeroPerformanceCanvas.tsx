import React, { useMemo, useRef, useState } from 'react';
import type { ChartTrackKey, NavPoint } from '../types';

interface Props {
  title: string;
  subtitle: string;
  liveNavInr: number;
  startingCapitalInr: number;
  livePnlInr: number;
  liveReturnPct: number;
  history: NavPoint[];
  track: ChartTrackKey;
  statusText?: string;
  rightSlot?: React.ReactNode;
}

const inr = (v: number, digits = 2) =>
  '₹' + Number(v || 0).toLocaleString('en-IN', { minimumFractionDigits: digits, maximumFractionDigits: digits });

const pct = (v: number) => `${v >= 0 ? '+' : ''}${Number(v || 0).toFixed(2)}%`;

export const HeroPerformanceCanvas: React.FC<Props> = ({
  title,
  subtitle,
  liveNavInr,
  startingCapitalInr,
  livePnlInr,
  liveReturnPct,
  history,
  track,
  statusText,
  rightSlot,
}) => {
  const [mode, setMode] = useState<'return' | 'drawdown'>('return');
  const [range, setRange] = useState<'1M' | '3M' | 'ALL'>('ALL');
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);
  const svgRef = useRef<SVGSVGElement | null>(null);

  const series = useMemo(() => {
    if (!history.length) return [];
    const sliced = range === '1M' ? history.slice(-22) : range === '3M' ? history.slice(-66) : history;
    let peak = -Infinity;
    let peakPas = -Infinity;
    let peakN = -Infinity;
    return sliced.map((pt) => {
      const nav =
        track === 'DYNAMIC_2D'
          ? (pt.dynamic_2d_nav_inr ?? pt.v5a_nav_inr ?? startingCapitalInr)
          : track === 'V5A_CORE'
            ? (pt.v5a_nav_inr ?? startingCapitalInr)
            : track === 'APEX_LTCG_15'
              ? (pt.ltcg15_nav_inr ?? startingCapitalInr)
              : (pt.passive_nav_inr ?? startingCapitalInr);
      const ret =
        track === 'DYNAMIC_2D'
          ? (pt.dynamic_2d_ret_pct ?? pt.v5a_ret_pct ?? 0)
          : track === 'V5A_CORE'
            ? (pt.v5a_ret_pct ?? 0)
            : track === 'APEX_LTCG_15'
              ? (pt.ltcg15_ret_pct ?? 0)
              : (pt.passive_ret_pct ?? 0);
      const pasNav = pt.passive_nav_inr ?? startingCapitalInr;
      const pasRet = pt.passive_ret_pct ?? 0;
      peak = Math.max(peak, nav);
      peakPas = Math.max(peakPas, pasNav);
      peakN = Math.max(peakN, pt.nifty50_close);
      return {
        date: pt.date,
        nav,
        pnl: nav - startingCapitalInr,
        ret,
        pasRet,
        nRet: pt.nifty50_ret_pct,
        dd: peak > 0 ? ((nav / peak) - 1) * 100 : 0,
        pasDd: peakPas > 0 ? ((pasNav / peakPas) - 1) * 100 : 0,
        nDd: peakN > 0 ? ((pt.nifty50_close / peakN) - 1) * 100 : 0,
      };
    });
  }, [history, range, track, startingCapitalInr]);

  const activeColor =
    track === 'DYNAMIC_2D'
      ? '#d6b36a'
      : track === 'APEX_LTCG_15'
        ? '#34d399'
        : track === 'V5A_CORE'
          ? '#60a5fa'
          : '#eab308';

  const isScrubbing = hoverIdx !== null && Boolean(series[hoverIdx]);
  const pt = isScrubbing ? series[hoverIdx!] : null;

  const displayNav = pt ? pt.nav : liveNavInr;
  const displayPnl = pt ? pt.pnl : livePnlInr;
  const displayRet = pt ? pt.ret : liveReturnPct;
  const displayDate = pt ? pt.date : statusText || subtitle;

  const W = 820;
  const H = 210;
  const PAD = { t: 16, r: 8, b: 18, l: 8 };

  const { minY, toX, toY } = useMemo(() => {
    const vals: number[] = [0];
    series.forEach((p) => {
      if (mode === 'return') vals.push(p.ret, p.pasRet, p.nRet);
      else vals.push(p.dd, p.pasDd, p.nDd);
    });
    const rawMin = Math.min(...vals);
    const rawMax = Math.max(...vals);
    const span = Math.max(1.0, rawMax - rawMin);
    const lo = rawMin - span * 0.18;
    const hi = rawMax + span * 0.18;
    const xFn = (i: number) =>
      series.length <= 1
        ? PAD.l + (W - PAD.l - PAD.r) / 2
        : PAD.l + (i / (series.length - 1)) * (W - PAD.l - PAD.r);
    const yFn = (v: number) => PAD.t + ((hi - v) / (hi - lo)) * (H - PAD.t - PAD.b);
    return { minY: lo, toX: xFn, toY: yFn };
  }, [series, mode]);

  const pathFor = (key: 'ret' | 'pasRet' | 'nRet' | 'dd' | 'pasDd' | 'nDd') =>
    series.map((p, i) => `${i === 0 ? 'M' : 'L'} ${toX(i).toFixed(1)} ${toY(p[key]).toFixed(1)}`).join(' ');

  const activeKey = mode === 'return' ? 'ret' : 'dd';
  const areaPath = useMemo(() => {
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

  const markerIdx = isScrubbing ? hoverIdx! : series.length - 1;
  const markerPt = series[markerIdx];

  return (
    <section className="open-hero">
      <div className="open-hero-head">
        <div>
          <div className="open-hero-eyebrow">
            <span>{title}</span>
            <span className="eyebrow-dot" />
            <span className="eyebrow-sub">{subtitle}</span>
          </div>
          <div className="open-hero-balance mono">{inr(displayNav, 2)}</div>
          <div className="open-hero-delta mono">
            <span className={displayPnl >= 0 ? 'pos' : 'neg'} style={{ fontWeight: 600 }}>
              {displayPnl >= 0 ? '+' : ''}
              {inr(displayPnl, 2)} ({pct(displayRet)})
            </span>
            <span className="delta-sep">·</span>
            <span className="delta-context">{isScrubbing ? `As of ${displayDate}` : displayDate}</span>
          </div>
        </div>
        {rightSlot && <div className="open-hero-right">{rightSlot}</div>}
      </div>

      {/* Edge-to-Edge Interactive Scrubbing Curve */}
      <div className="open-chart-wrap">
        {series.length === 0 ? (
          <div className="open-chart-empty">Waiting for first market close snapshot…</div>
        ) : (
          <svg
            ref={svgRef}
            viewBox={`0 0 ${W} ${H}`}
            className="open-chart-svg"
            onPointerDown={(e) => handleScrub(e.clientX)}
            onPointerMove={(e) => handleScrub(e.clientX)}
            onPointerUp={() => setHoverIdx(null)}
            onPointerCancel={() => setHoverIdx(null)}
            onPointerLeave={() => setHoverIdx(null)}
            aria-label="Interactive portfolio curve"
          >
            <defs>
              <linearGradient id={`heroGrad_${track}`} x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor={activeColor} stopOpacity="0.22" />
                <stop offset="100%" stopColor={activeColor} stopOpacity="0.0" />
              </linearGradient>
            </defs>

            {/* Subtle 0% baseline */}
            <line
              x1={PAD.l}
              x2={W - PAD.r}
              y1={toY(0)}
              y2={toY(0)}
              stroke="rgba(255,255,255,0.09)"
              strokeDasharray="3 4"
            />

            {series.length > 1 ? (
              <>
                <path d={areaPath} fill={`url(#heroGrad_${track})`} />
                <path
                  d={pathFor(mode === 'return' ? 'nRet' : 'nDd')}
                  fill="none"
                  stroke="rgba(148, 163, 184, 0.35)"
                  strokeWidth="1.35"
                  strokeDasharray="4 4"
                />
                {track !== 'PASSIVE_80_20' && (
                  <path
                    d={pathFor(mode === 'return' ? 'pasRet' : 'pasDd')}
                    fill="none"
                    stroke="rgba(234, 179, 8, 0.42)"
                    strokeWidth="1.35"
                  />
                )}
                <path
                  d={pathFor(activeKey)}
                  fill="none"
                  stroke={activeColor}
                  strokeWidth="2.4"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
              </>
            ) : (
              <circle cx={toX(0)} cy={toY(series[0][activeKey])} r="5" fill={activeColor} />
            )}

            {markerPt && (
              <g>
                {isScrubbing && (
                  <line
                    x1={toX(markerIdx)}
                    x2={toX(markerIdx)}
                    y1={PAD.t}
                    y2={H - PAD.b}
                    stroke="rgba(255,255,255,0.22)"
                    strokeDasharray="2 3"
                  />
                )}
                <circle
                  cx={toX(markerIdx)}
                  cy={toY(markerPt[activeKey])}
                  r={isScrubbing ? 5 : 4}
                  fill={activeColor}
                  stroke="#06080b"
                  strokeWidth="2"
                />
              </g>
            )}
          </svg>
        )}

        {/* Minimalist Control & Legend Footer */}
        <div className="open-chart-bar">
          <div className="chart-tabs">
            {(['1M', '3M', 'ALL'] as const).map((r) => (
              <button
                key={r}
                type="button"
                className={`chart-tab ${range === r ? 'active' : ''}`}
                onClick={() => setRange(r)}
              >
                {r}
              </button>
            ))}
            <span className="chart-tab-sep" />
            <button
              type="button"
              className={`chart-tab ${mode === 'return' ? 'active' : ''}`}
              onClick={() => setMode('return')}
            >
              Return
            </button>
            <button
              type="button"
              className={`chart-tab ${mode === 'drawdown' ? 'active' : ''}`}
              onClick={() => setMode('drawdown')}
            >
              Drawdown
            </button>
          </div>

          {markerPt && (
            <div className="chart-legend mono">
              <span style={{ color: activeColor }}>
                ● {pct(mode === 'return' ? markerPt.ret : markerPt.dd)}
              </span>
              {track !== 'PASSIVE_80_20' && (
                <span style={{ color: 'rgba(234, 179, 8, 0.78)' }}>
                  80/20 {pct(mode === 'return' ? markerPt.pasRet : markerPt.pasDd)}
                </span>
              )}
              <span style={{ color: 'var(--text-dim)' }}>
                Nifty {pct(mode === 'return' ? markerPt.nRet : markerPt.nDd)}
              </span>
            </div>
          )}
        </div>
      </div>
    </section>
  );
};
