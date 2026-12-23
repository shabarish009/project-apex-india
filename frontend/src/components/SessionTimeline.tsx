import React, { useEffect, useState } from 'react';
import { Clock } from 'lucide-react';

const SLOTS = [
  { id: '06:05', label: 'API Reset', mins: 6 * 60 + 5 },
  { id: '08:45', label: 'Auth Check', mins: 8 * 60 + 45 },
  { id: '09:15', label: 'Pod 1 Open', mins: 9 * 60 + 15 },
  { id: '09:20', label: 'Pod 3 Exit', mins: 9 * 60 + 20 },
  { id: '15:20', label: 'VWAP & P3', mins: 15 * 60 + 20 },
  { id: '19:00', label: 'EOD Sync', mins: 19 * 60 },
];

export const SessionTimeline: React.FC = () => {
  const [now, setNow] = useState(() => new Date());

  useEffect(() => {
    const id = setInterval(() => setNow(new Date()), 30_000);
    return () => clearInterval(id);
  }, []);

  const istParts = new Intl.DateTimeFormat('en-IN', {
    timeZone: 'Asia/Kolkata',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).formatToParts(now);
  const hh = Number(istParts.find((p) => p.type === 'hour')?.value || 0);
  const mm = Number(istParts.find((p) => p.type === 'minute')?.value || 0);
  const curMins = hh * 60 + mm;

  const nextSlot = SLOTS.find((s) => s.mins > curMins);
  const minsToNext = nextSlot ? nextSlot.mins - curMins : 24 * 60 - curMins + SLOTS[0].mins;
  const hrsLeft = Math.floor(minsToNext / 60);
  const remMins = minsToNext % 60;

  return (
    <div className="card">
      <div className="card-header">
        <div style={{ display: 'flex', alignItems: 'center', gap: 7 }}>
          <Clock size={14} color="var(--cyan)" />
          <span className="card-title">NSE Automated Session Timeline (IST)</span>
        </div>
        <span className="mono" style={{ fontSize: 11.5, color: 'var(--cyan)' }}>
          Next: {nextSlot ? nextSlot.label : SLOTS[0].label} in {hrsLeft}h {remMins}m
        </span>
      </div>

      <div className="timeline-grid">
        {SLOTS.map((s) => {
          const done = curMins >= s.mins;
          const isNext = nextSlot?.id === s.id;
          return (
            <div key={s.id} className={`timeline-slot ${done ? 'done' : ''} ${isNext ? 'next' : ''}`}>
              <div className="mono" style={{ fontSize: 11.5, fontWeight: 700 }}>{s.id}</div>
              <div style={{ fontSize: 10.5, color: 'var(--text-muted)' }}>{s.label}</div>
            </div>
          );
        })}
      </div>
    </div>
  );
};
