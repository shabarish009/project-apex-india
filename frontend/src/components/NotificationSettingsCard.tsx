import React, { useEffect, useState } from 'react';
import { Bell, Send } from 'lucide-react';

interface NotificationPrefs {
  strategies: Record<string, boolean>;
  events: Record<string, boolean>;
  updated_utc?: string | null;
}

const STRATEGY_LABELS: { key: string; label: string; sub: string }[] = [
  { key: 'DUAL_2D', label: 'V5A + Buybacks (Dynamic 2D)', sub: 'Primary 2-Demat strategy' },
  { key: 'APEX_LTCG_15', label: 'LTCG-15', sub: '1-Demat shadow benchmark' },
  { key: 'V5A_CORE', label: 'V5A Only', sub: '1-Demat core only (no buybacks)' },
  { key: 'V4_4POD', label: 'V4 MTF', sub: '1-Demat 4-Pod MTF control' },
  { key: 'V3_FROZEN', label: 'V3 Frozen', sub: '1-Demat 3-Pod control' },
  { key: 'PASSIVE_80_20', label: '80/20 Passive', sub: '1-Demat B&H hurdle' },
];

const EVENT_LABELS: { key: string; label: string; sub: string }[] = [
  { key: 'order_fills', label: 'Order Fills', sub: 'Whenever a buy or sell order is filled' },
  { key: 'buyback_alerts', label: 'Buyback & Event Alerts', sub: 'Daily 7:10 PM scan for qualifying buybacks' },
  { key: 'critical_deadlines', label: 'Deadlines & Warnings', sub: 'Redeem-by dates, Mar 31 tax year & Kite expiry' },
];

interface Props {
  onToast: (msg: string) => void;
}

export const NotificationSettingsCard: React.FC<Props> = ({ onToast }) => {
  const [prefs, setPrefs] = useState<NotificationPrefs | null>(null);
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);

  useEffect(() => {
    fetch('/api/notifications/prefs', { credentials: 'same-origin' })
      .then((r) => (r.ok ? r.json() : null))
      .then((j) => {
        if (j?.ok && j.prefs) setPrefs(j.prefs);
      })
      .catch(() => {});
  }, []);

  const updateToggle = async (section: 'strategies' | 'events', key: string, nextVal: boolean) => {
    if (!prefs) return;
    const optimistic: NotificationPrefs = {
      ...prefs,
      [section]: { ...prefs[section], [key]: nextVal },
    };
    setPrefs(optimistic);
    setSaving(true);
    try {
      const r = await fetch('/api/notifications/prefs', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ [section]: { [key]: nextVal } }),
      });
      const j = await r.json();
      if (j?.ok && j.prefs) {
        setPrefs(j.prefs);
        onToast('Notification settings saved.');
      } else {
        onToast(j?.error || 'Could not save notification settings.');
      }
    } catch {
      onToast('Network error saving notification settings.');
    } finally {
      setSaving(false);
    }
  };

  const handleTest = async () => {
    setTesting(true);
    try {
      const r = await fetch('/api/notifications/test', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({}),
      });
      const j = await r.json();
      onToast(j?.message || (j?.ok ? 'Test notification sent!' : 'Failed to send test notification.'));
    } catch {
      onToast('Network error sending test notification.');
    } finally {
      setTesting(false);
    }
  };

  return (
    <section className="card">
      <div className="card-header">
        <div className="card-title" style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
          <Bell size={14} /> Telegram Push Notifications
        </div>
        <button className="btn btn-primary" onClick={handleTest} disabled={testing} style={{ padding: '5px 10px', fontSize: 12 }}>
          <Send size={12} /> {testing ? 'Sending…' : 'Send Test'}
        </button>
      </div>

      {!prefs ? (
        <div style={{ padding: '12px 0', color: 'var(--text-muted)', fontSize: 13 }}>Loading notification settings…</div>
      ) : (
        <div className="dual-grid" style={{ marginTop: 10 }}>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
            <div className="nav-section-label" style={{ paddingLeft: 0 }}>STRATEGIES</div>
            {STRATEGY_LABELS.map((s) => {
              const on = Boolean(prefs.strategies[s.key]);
              return (
                <label
                  key={s.key}
                  className="m-row"
                  style={{ cursor: 'pointer', padding: '8px 0', borderBottom: '1px solid var(--border)' }}
                >
                  <div>
                    <div style={{ fontSize: 13, fontWeight: 600 }}>{s.label}</div>
                    <div style={{ fontSize: 11, color: 'var(--text-muted)' }}>{s.sub}</div>
                  </div>
                  <input
                    type="checkbox"
                    checked={on}
                    disabled={saving}
                    onChange={(e) => updateToggle('strategies', s.key, e.target.checked)}
                    style={{ width: 18, height: 18, accentColor: 'var(--cyan)', cursor: 'pointer' }}
                  />
                </label>
              );
            })}
          </div>

          <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
            <div className="nav-section-label" style={{ paddingLeft: 0 }}>ALERT TYPES</div>
            {EVENT_LABELS.map((ev) => {
              const on = Boolean(prefs.events[ev.key]);
              return (
                <label
                  key={ev.key}
                  className="m-row"
                  style={{ cursor: 'pointer', padding: '8px 0', borderBottom: '1px solid var(--border)' }}
                >
                  <div>
                    <div style={{ fontSize: 13, fontWeight: 600 }}>{ev.label}</div>
                    <div style={{ fontSize: 11, color: 'var(--text-muted)' }}>{ev.sub}</div>
                  </div>
                  <input
                    type="checkbox"
                    checked={on}
                    disabled={saving}
                    onChange={(e) => updateToggle('events', ev.key, e.target.checked)}
                    style={{ width: 18, height: 18, accentColor: 'var(--cyan)', cursor: 'pointer' }}
                  />
                </label>
              );
            })}
          </div>
        </div>
      )}
    </section>
  );
};
