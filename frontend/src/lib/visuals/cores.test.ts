import { afterEach, describe, expect, it, vi } from 'vitest';
import { CORES, coreColours } from './cores';
import type { VisualFrame, VisualPhase } from './types';

/**
 * A stand-in 2D context. Methods record their name (a counter, to stay fast over thousands of
 * frames) and any non-finite number passed to them; properties can be set freely.
 */
function fakeContext() {
  const bad: string[] = [];
  const counts = new Map<string, number>();
  const first = new Map<string, unknown[]>();
  let total = 0;
  const calls = {
    push(c: { name: string; args: unknown[] }) {
      total++;
      counts.set(c.name, (counts.get(c.name) ?? 0) + 1);
      if (!first.has(c.name)) first.set(c.name, c.args);
      for (const a of c.args) if (typeof a === 'number' && !Number.isFinite(a)) bad.push(`${c.name}(${a})`);
    },
    get total() {
      return total;
    },
    bad,
    counts,
    first,
  };
  const gradient = { addColorStop: (o: number, c: string) => calls.push({ name: 'addColorStop', args: [o, c] }) };
  const state: Record<string | symbol, unknown> = {};
  const methods = new Set([
    'setTransform', 'clearRect', 'beginPath', 'closePath', 'moveTo', 'lineTo', 'arc', 'rect', 'fill', 'stroke',
    'fillRect', 'quadraticCurveTo', 'drawImage', 'save', 'restore',
  ]);
  const ctx = new Proxy(state, {
    get(target, key) {
      if (key === 'createRadialGradient' || key === 'createLinearGradient') {
        return (...args: unknown[]) => {
          calls.push({ name: String(key), args });
          return gradient;
        };
      }
      if (typeof key === 'string' && methods.has(key)) return (...args: unknown[]) => calls.push({ name: key, args });
      return target[key];
    },
    set(target, key, value) {
      target[key] = value;
      calls.push({ name: `set:${String(key)}`, args: [value] });
      return true;
    },
  });
  return { ctx: ctx as unknown as CanvasRenderingContext2D, calls };
}

const PHASES: VisualPhase[] = ['idle', 'listening', 'thinking', 'speaking'];

function frame(t: number, phase: VisualPhase, over: Partial<VisualFrame> = {}): VisualFrame {
  return {
    t,
    dt: 1 / 60,
    phase,
    level: phase === 'speaking' || phase === 'listening' ? 0.5 + 0.5 * Math.sin(t * 27) : 0,
    accent: [232, 36, 61],
    deep: [110, 8, 28],
    hot: [255, 150, 160],
    reduced: false,
    ...over,
  };
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('coreColours', () => {
  it('splits an accent into the accent, a darker and a lighter shade of it', () => {
    const c = coreColours('#ff2a1f');
    expect(c.accent).toEqual([255, 42, 31]);
    expect(c.deep.every((v, i) => v <= c.accent[i])).toBe(true);
    expect(c.hot.every((v, i) => v >= c.accent[i])).toBe(true);
  });

  it('falls back to Ultron red for anything that is not a 6-digit hex', () => {
    expect(coreColours('nope').accent).toEqual([255, 42, 31]);
  });
});

describe('CORES', () => {
  it('has the two cores in order with labels and hints', () => {
    expect(CORES.map((c) => c.id)).toEqual(['pulse', 'lattice']);
    expect(CORES.map((c) => c.label)).toEqual(['Pulse rings', 'Lattice']);
    for (const c of CORES) {
      expect(c.hint.length).toBeGreaterThan(20);
      expect(c.hint).not.toMatch(/!/);
    }
  });

  for (const spec of CORES) {
    describe(spec.id, () => {
      it('draws every phase, with and without reduced motion, with finite coordinates', () => {
        const { ctx, calls } = fakeContext();
        const v = spec.create(ctx);
        v.resize(420, 420, 2);
        let t = 0;
        for (const reduced of [false, true]) {
          for (const phase of PHASES) {
            for (let i = 0; i < 90; i++) {
              t += 1 / 60;
              expect(() => v.draw(frame(t, phase, { reduced }))).not.toThrow();
            }
          }
        }
        expect((calls.counts.get('stroke') ?? 0) + (calls.counts.get('fill') ?? 0)).toBeGreaterThan(100);
        expect(calls.bad.slice(0, 5)).toEqual([]);
      });

      it('clears the frame and sets the dpr transform', () => {
        const { ctx, calls } = fakeContext();
        const v = spec.create(ctx);
        v.resize(300, 300, 1.5);
        v.draw(frame(0, 'idle'));
        expect(calls.first.get('setTransform')).toEqual([1.5, 0, 0, 1.5, 0, 0]);
        expect(calls.first.get('clearRect')).toEqual([0, 0, 300, 300]);
      });

      it('survives bad input: zero size, NaN level and dt, huge dt', () => {
        const { ctx, calls } = fakeContext();
        const v = spec.create(ctx);
        expect(() => v.draw(frame(0, 'speaking'))).not.toThrow();
        v.resize(0, 0, 1);
        expect(() => v.draw(frame(0, 'speaking'))).not.toThrow();
        v.resize(360, 360, 1);
        v.draw(frame(1, 'speaking', { level: Number.NaN, dt: Number.NaN }));
        v.draw(frame(2, 'thinking', { dt: 50, level: 7 }));
        v.draw(frame(3, 'listening', { level: -3 }));
        expect(calls.bad).toEqual([]);
      });

      it('uses glow sprites when a canvas can be made', () => {
        const made: ReturnType<typeof fakeContext>[] = [];
        vi.stubGlobal('document', {
          createElement: () => {
            const f = fakeContext();
            made.push(f);
            return { width: 0, height: 0, getContext: () => f.ctx };
          },
        });
        const { ctx, calls } = fakeContext();
        const v = spec.create(ctx);
        v.resize(400, 400, 2);
        for (let i = 0; i < 120; i++) v.draw(frame(i / 60, PHASES[Math.floor(i / 30)]));
        expect(made.length).toBeGreaterThan(0);
        expect(calls.counts.get('drawImage') ?? 0).toBeGreaterThan(0);
        expect(calls.bad).toEqual([]);
        v.dispose();
      });

      it('moves less with reduced motion', () => {
        // How far the drawn points travel over one second of idle, with and without reduced motion.
        const travel = (reduced: boolean) => {
          const { ctx } = fakeContext();
          const points: number[][] = [];
          let frameXs: number[] = [];
          const rec = new Proxy(ctx as unknown as Record<string, unknown>, {
            get(target, key) {
              const v = target[key as string];
              if (key === 'rect' || key === 'arc' || key === 'drawImage') {
                return (...a: unknown[]) => {
                  for (const x of a) if (typeof x === 'number') frameXs.push(x);
                  return (v as (...x: unknown[]) => void)(...a);
                };
              }
              return v;
            },
            set(target, key, value) {
              target[key as string] = value;
              return true;
            },
          }) as unknown as CanvasRenderingContext2D;
          const v = spec.create(rec);
          v.resize(400, 400, 1);
          for (let i = 0; i <= 120; i++) {
            frameXs = [];
            v.draw(frame(i / 60, 'thinking', { reduced }));
            if (i === 60 || i === 120) points.push(frameXs);
          }
          // Compare sorted values: the lattice draws its dots in a different order every frame.
          const [a, b] = points.map((xs) => [...xs].sort((p, q) => p - q));
          let d = 0;
          for (let i = 0; i < Math.min(a.length, b.length); i++) d += Math.abs(a[i] - b[i]);
          return d;
        };
        const full = travel(false);
        expect(full).toBeGreaterThan(0);
        expect(travel(true)).toBeLessThan(full * 0.75);
      });

      it('stops drawing after dispose', () => {
        const { ctx, calls } = fakeContext();
        const v = spec.create(ctx);
        v.resize(300, 300, 1);
        v.draw(frame(0, 'idle'));
        v.dispose();
        const n = calls.total;
        expect(() => v.draw(frame(1, 'speaking'))).not.toThrow();
        expect(() => v.dispose()).not.toThrow();
        expect(calls.total).toBe(n);
      });
    });
  }
});
