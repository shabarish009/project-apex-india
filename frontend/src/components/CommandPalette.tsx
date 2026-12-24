import React, { useEffect, useState } from 'react';
import { Search } from 'lucide-react';
import type { TrackKey, ViewKey } from '../types';

interface Props {
  open: boolean;
  onClose: () => void;
  onNavigate: (v: ViewKey) => void;
  onTrack: (t: TrackKey) => void;
  onMode: (m: 'single' | 'dual') => void;
  onSyncEod: () => void;
}

export const CommandPalette: React.FC<Props> = ({ open, onClose, onNavigate, onTrack, onMode, onSyncEod }) => {
  const [q, setQ] = useState('');

  useEffect(() => {
    if (!open) setQ('');
  }, [open]);

  if (!open) return null;

  const actions = [
    { label: 'My Portfolio (Dual Demat) -> Daily View', hint: 'PORTFOLIO', run: () => { onMode('dual'); onNavigate('overview'); } },
    { label: 'My Portfolio (Dual Demat) -> Holdings', hint: 'PORTFOLIO', run: () => { onMode('dual'); onNavigate('positions'); } },
    { label: 'My Portfolio (Dual Demat) -> Buyback History', hint: 'PORTFOLIO', run: () => { onMode('dual'); onNavigate('blotter'); } },
    { label: 'My Portfolio (Dual Demat) -> Tax & Rules', hint: 'PORTFOLIO', run: () => { onMode('dual'); onNavigate('tax'); } },
    { label: 'Shadow Lab -> LTCG-15', hint: 'LAB', run: () => onTrack('APEX_LTCG_15') },
    { label: 'Shadow Lab -> V5A', hint: 'LAB', run: () => onTrack('V5A_CORE') },
    { label: 'Shadow Lab -> V4', hint: 'LAB', run: () => onTrack('V4_4POD') },
    { label: 'Shadow Lab -> V3', hint: 'LAB', run: () => onTrack('V3_FROZEN') },
    { label: 'Shadow Lab -> 80/20', hint: 'LAB', run: () => onTrack('PASSIVE_80_20') },
    { label: 'Shadow Lab -> SHA-256 Ledger', hint: 'LAB', run: () => { onMode('single'); onNavigate('blotter'); } },
    { label: 'Shadow Lab -> Tax & Costs', hint: 'LAB', run: () => { onMode('single'); onNavigate('tax'); } },
    { label: 'Shadow Lab -> Kite & Ops', hint: 'OPS', run: () => { onMode('single'); onNavigate('system'); } },
    { label: 'Run Read-Only EOD Bhavcopy Sync', hint: 'EOD', run: () => onSyncEod() },
  ].filter((a) => a.label.toLowerCase().includes(q.toLowerCase()));

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="cmd-modal" onClick={(e) => e.stopPropagation()}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '12px 14px', borderBottom: '1px solid var(--border)' }}>
          <Search size={16} color="var(--text-muted)" />
          <input
            autoFocus
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Switch portfolio, jump to view, or run EOD sync..."
            style={{ width: '100%', background: 'transparent', border: 'none', color: 'var(--text)', outline: 'none', fontSize: 14 }}
          />
          <span className="kbd">ESC</span>
        </div>
        <div style={{ maxHeight: 320, overflowY: 'auto', padding: '6px 0' }}>
          {actions.map((a) => (
            <button
              key={a.label}
              className="cmd-item"
              onClick={() => {
                a.run();
                onClose();
              }}
            >
              <span>{a.label}</span>
              <span className="kbd">{a.hint}</span>
            </button>
          ))}
        </div>
      </div>
    </div>
  );
};
