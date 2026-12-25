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
    { label: 'V5A + Buybacks (Dynamic 2D) -> Daily View', hint: '2 DEMATS', run: () => { onMode('dual'); onNavigate('overview'); } },
    { label: 'V5A + Buybacks (Dynamic 2D) -> Holdings', hint: '2 DEMATS', run: () => { onMode('dual'); onNavigate('positions'); } },
    { label: 'V5A + Buybacks (Dynamic 2D) -> Buyback History', hint: '2 DEMATS', run: () => { onMode('dual'); onNavigate('blotter'); } },
    { label: 'V5A + Buybacks (Dynamic 2D) -> Tax & Rules', hint: '2 DEMATS', run: () => { onMode('dual'); onNavigate('tax'); } },
    { label: 'Strategy -> LTCG-15 (1 Demat)', hint: 'SHADOW', run: () => onTrack('APEX_LTCG_15') },
    { label: 'Strategy -> V5A Only (1 Demat)', hint: 'SHADOW', run: () => onTrack('V5A_CORE') },
    { label: 'Strategy -> V4 MTF (1 Demat)', hint: 'SHADOW', run: () => onTrack('V4_4POD') },
    { label: 'Strategy -> V3 Frozen (1 Demat)', hint: 'SHADOW', run: () => onTrack('V3_FROZEN') },
    { label: 'Strategy -> 80/20 Passive (1 Demat)', hint: 'SHADOW', run: () => onTrack('PASSIVE_80_20') },
    { label: 'Open Kite & Ops (Zerodha Login & Alerts)', hint: 'KITE', run: () => onNavigate('system') },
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
