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
    { label: 'Switch Mode -> Dual Demat (Dynamic 2D: V5A Core + Radar)', hint: '2D', run: () => onMode('dual') },
    { label: 'Switch Mode -> Single Demat (5-Track Shadow Arena)', hint: '1D', run: () => onMode('single') },
    { label: 'Go to Overview', hint: 'VIEW', run: () => onNavigate('overview') },
    { label: 'Go to Portfolio (Open Positions & Closed Trades)', hint: 'VIEW', run: () => onNavigate('positions') },
    { label: 'Go to SHA-256 Execution Ledger', hint: 'VIEW', run: () => onNavigate('blotter') },
    { label: 'Go to Indian FIFO Tax & Cost Ledger', hint: 'VIEW', run: () => onNavigate('tax') },
    { label: 'Go to System, Kite Connect & Ops Log', hint: 'VIEW', run: () => onNavigate('system') },
    { label: 'Switch Track -> #1 APEX-LTCG-15 (0x Lev, Quarterly LTCG Lock)', hint: 'LTCG', run: () => onTrack('APEX_LTCG_15') },
    { label: 'Switch Track -> #2 V5A Core (0x Lev, Low-DD Arb MF)', hint: 'V5A', run: () => onTrack('V5A_CORE') },
    { label: 'Switch Track -> Unified V4 (4-Pod MTF Control)', hint: 'V4', run: () => onTrack('V4_4POD') },
    { label: 'Switch Track -> Frozen V3 (3-Pod Control)', hint: 'V3', run: () => onTrack('V3_FROZEN') },
    { label: 'Switch Track -> Passive 80/20 (JUNIORBEES + GOLDBEES B&H)', hint: '80/20', run: () => onTrack('PASSIVE_80_20') },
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
            placeholder="Jump to view, switch V4/V3 track, or run EOD sync..."
            style={{ width: '100%', background: 'transparent', border: 'none', color: 'var(--text)', outline: 'none', fontSize: 13.5 }}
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
