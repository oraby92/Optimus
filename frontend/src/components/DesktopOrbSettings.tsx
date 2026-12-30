/**
 * Settings -> Desktop orb: the small always-on-top orb the desktop app draws. Kept on the
 * PC (like ADHD mode), where the desktop app reads it; nothing is stored in this window.
 * The defaults are the orb as it has always looked.
 */
import { useEffect, useRef, useState } from 'react';
import { authHeaders } from '../lib/api';
import { hub } from '../lib/phone';

export type OrbStyle = {
  label: 'on' | 'off';
  label_style: 'caps' | 'dotted' | 'plain';
  label_color: 'original' | 'accent' | 'white' | 'grey';
  tint: 'original' | 'accent';
  size: 'small' | 'medium' | 'large';
  idle_opacity: number;
  accent: string;
};

/** The accent only matters to the orb when one of its "accent" choices is on. */
export const usesAccent = (s: OrbStyle) => s.tint === 'accent' || s.label_color === 'accent';

/** What to send for a change: the HUD's accent goes along whenever the orb will use it. */
export function orbPatch(style: OrbStyle, patch: Partial<OrbStyle>, accent: string): Partial<OrbStyle> {
  const next = { ...style, ...patch };
  return usesAccent(next) && next.accent !== accent.toLowerCase() ? { ...patch, accent: accent.toLowerCase() } : patch;
}

export function DesktopOrbSettings({ accent }: { accent: string }) {
  const [style, setStyle] = useState<OrbStyle | null | 'away'>(null);
  const pending = useRef<Partial<OrbStyle>>({});
  const timer = useRef(0);
  const save = (patch: Partial<OrbStyle>) =>
    fetch(hub() + '/v1/ultron/desktop-orb', {
      method: 'POST',
      headers: authHeaders({ 'Content-Type': 'application/json' }),
      body: JSON.stringify(patch),
    })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => d && setStyle(d))
      .catch(() => undefined);
  useEffect(() => {
    fetch(hub() + '/v1/ultron/desktop-orb', { headers: authHeaders() })
      .then((r) => (r.ok ? r.json() : 'away'))
      .then((d) => setStyle(d))
      .catch(() => setStyle('away'));
  }, []);
  // A new HUD accent recolours the orb too, when it follows the accent.
  useEffect(() => {
    if (style && style !== 'away' && usesAccent(style) && style.accent !== accent.toLowerCase()) void save({ accent: accent.toLowerCase() });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [accent, style]);
  if (style === null) return null;
  const s = style === 'away' ? null : style;
  const change = (patch: Partial<OrbStyle>) => {
    if (!s) return;
    const sent = orbPatch(s, patch, accent);
    setStyle({ ...s, ...sent });
    // The opacity slider sends many changes: save the last one, 300 ms after it stops.
    pending.current = { ...pending.current, ...sent };
    clearTimeout(timer.current);
    timer.current = window.setTimeout(() => {
      const p = pending.current;
      pending.current = {};
      void save(p);
    }, 300);
  };
  return (
    <fieldset className="jv-orbset">
      <legend>Desktop orb</legend>
      {!s ? (
        <p className="jv-hint">The desktop orb's look is kept on the PC, and Ultron's server isn't answering.</p>
      ) : (
        <>
          <label>
            <span>Colour</span>
            <select value={s.tint} onChange={(e) => change({ tint: e.target.value as OrbStyle['tint'] })}>
              <option value="original">Ultron red</option>
              <option value="accent">The HUD's theme colour</option>
            </select>
          </label>
          <label>
            <span>Size</span>
            <select value={s.size} onChange={(e) => change({ size: e.target.value as OrbStyle['size'] })}>
              <option value="small">Small</option>
              <option value="medium">Medium</option>
              <option value="large">Large</option>
            </select>
          </label>
          <label>
            <span>Name under the orb</span>
            <select
              value={s.label === 'off' ? 'off' : s.label_style}
              onChange={(e) => change(e.target.value === 'off' ? { label: 'off' } : { label: 'on', label_style: e.target.value as OrbStyle['label_style'] })}
            >
              <option value="caps">ULTRON</option>
              <option value="dotted">U·L·T·R·O·N</option>
              <option value="plain">Ultron</option>
              <option value="off">No name</option>
            </select>
          </label>
          {s.label === 'on' && (
            <label>
              <span>Name colour</span>
              <select value={s.label_color} onChange={(e) => change({ label_color: e.target.value as OrbStyle['label_color'] })}>
                <option value="original">Ultron red</option>
                <option value="accent">The HUD's theme colour</option>
                <option value="white">White</option>
                <option value="grey">Grey</option>
              </select>
            </label>
          )}
          <label>
            Opacity while idle <output>{s.idle_opacity}%</output>
            <input type="range" min="30" max="100" step="5" value={s.idle_opacity} onChange={(e) => change({ idle_opacity: Number(e.target.value) })} />
          </label>
          <button type="button" className="jv-reset" onClick={() => change({ label: 'on', label_style: 'caps', label_color: 'original', tint: 'original', size: 'medium', idle_opacity: 90 })}>
            Restore the original orb
          </button>
        </>
      )}
    </fieldset>
  );
}
