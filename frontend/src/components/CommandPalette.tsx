import React, { useEffect, useState } from 'react';
import { Search } from 'lucide-react';
import type { TrackKey, ViewKey } from '../types';

interface Props {
  open: boolean;
  onClose: () => void;
  onNavigate: (v: ViewKey) => void;
  onTrack: (t: TrackKey) => void;
  onSyncEod: () => void;
}

export const CommandPalette: React.FC<Props> = ({ open, onClose, onNavigate, onTrack, onSyncEod }) => {
  const [q, setQ] = useState('');

  useEffect(() => {
    if (!open) setQ('');
  }, [open]);

  if (!open) return null;

  const actions = [
    { label: 'Go to Overview', hint: 'G O', run: () => onNavigate('overview') },
    { label: 'Go to Portfolio (Open Positions & Closed Trades)', hint: 'G P', run: () => onNavigate('positions') },
    { label: 'Go to SHA-256 Execution Ledger', hint: 'G L', run: () => onNavigate('blotter') },
    { label: 'Go to Indian FIFO Tax & Cost Ledger', hint: 'G T', run: () => onNavigate('tax') },
    { label: 'Go to System, Kite Connect & Ops Log', hint: 'G S', run: () => onNavigate('system') },
    { label: 'Switch Track -> Unified V4 (4-Pod Challenger)', hint: 'V4', run: () => onTrack('V4_4POD') },
    { label: 'Switch Track -> Frozen V3 (Control)', hint: 'V3', run: () => onTrack('V3_FROZEN') },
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
