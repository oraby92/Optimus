import { describe, expect, it } from 'vitest';
import { orbPatch, usesAccent, type OrbStyle } from './DesktopOrbSettings';

// The server's defaults (src/ultron/desktop_orb.py): the orb as it has always looked.
const ORIGINAL: OrbStyle = { label: 'on', label_style: 'caps', label_color: 'original', tint: 'original', size: 'medium', idle_opacity: 90, accent: '#ff2a1f' };

describe('desktop orb settings', () => {
  it('leaves the accent out while the orb does not use it', () => {
    expect(usesAccent(ORIGINAL)).toBe(false);
    expect(orbPatch(ORIGINAL, { size: 'large' }, '#3F8CFF')).toEqual({ size: 'large' });
  });

  it('sends the HUD accent along when the orb starts following it', () => {
    expect(orbPatch(ORIGINAL, { tint: 'accent' }, '#3F8CFF')).toEqual({ tint: 'accent', accent: '#3f8cff' });
    expect(orbPatch(ORIGINAL, { label_color: 'accent' }, '#3F8CFF')).toEqual({ label_color: 'accent', accent: '#3f8cff' });
  });

  it('does not resend an accent the PC already has', () => {
    const blue = { ...ORIGINAL, tint: 'accent' as const, accent: '#3f8cff' };
    expect(orbPatch(blue, { size: 'small' }, '#3f8cff')).toEqual({ size: 'small' });
  });
});
