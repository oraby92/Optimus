/**
 * Two Canvas 2D cores for the orb in the middle of the HUD, chosen in Settings -> Core: pulse
 * rings and a dot lattice. Neither needs WebGL.
 *
 * Shared rules, so they feel like one family:
 * - Every phase change goes through a critically damped spring (no overshoot, ~0.45 s to settle),
 *   and every speed is integrated into its own clock, so a change of speed never jumps the picture.
 * - The voice level gets a fast attack (60 ms) and a slower release (250 ms).
 * - Light adds up ('lighter'), so overlaps glow. Glow comes from small pre-rendered sprites and a
 *   few wide low-alpha strokes, never shadowBlur.
 * - Colours come only from accent, deep and hot, plus white.
 * - reduced: a third of the movement and no brightness that pulses with the voice or a beat.
 * - Nothing is allocated per frame in the hot loops: geometry lives in typed arrays made once.
 */
import type { RGB, Visual, VisualFrame, VisualPhase, VisualSpec } from './types';

const TAU = Math.PI * 2;
const PHASE_INDEX: Record<VisualPhase, number> = { idle: 0, listening: 1, thinking: 2, speaking: 3 };

const clamp01 = (x: number) => (x > 1 ? 1 : x > 0 ? x : 0);
const finite = (x: number, fallback = 0) => (Number.isFinite(x) ? x : fallback);
const smoothstep = (a: number, b: number, x: number) => {
  const u = clamp01((x - a) / (b - a));
  return u * u * (3 - 2 * u);
};

// ---------------------------------------------------------------------------------------------
// Drive: phase weights, voice envelope and the reduced-motion scale, shared by every core.
// ---------------------------------------------------------------------------------------------

class Drive {
  /** phase weights idle, listening, thinking, speaking; they always sum to about 1 */
  readonly w = new Float64Array(4);
  private readonly v = new Float64Array(4);
  /** voice envelope 0..1: attack 60 ms, release 250 ms */
  env = 0;
  /** movement scale: 1, or about a third with reduced motion */
  m = 1;
  /** brightness modulation allowed: 1, or 0 with reduced motion */
  flash = 1;
  dt = 0;
  private started = false;

  step(f: VisualFrame) {
    const dt = Math.min(0.1, Math.max(0, finite(f.dt)));
    this.dt = dt;
    const target = PHASE_INDEX[f.phase] ?? 0;
    const level = clamp01(finite(f.level));
    if (!this.started) {
      this.started = true;
      this.w[target] = 1;
      this.m = f.reduced ? 0.33 : 1;
      this.flash = f.reduced ? 0 : 1;
      this.env = level;
    }
    // Critically damped spring per weight: omega 9 settles 95 % in ~0.5 s with no overshoot.
    const om = 9;
    const n = Math.max(1, Math.ceil(dt / 0.0167));
    const h = dt / n;
    for (let s = 0; s < n; s++) {
      for (let i = 0; i < 4; i++) {
        const goal = i === target ? 1 : 0;
        const a = om * om * (goal - this.w[i]) - 2 * om * this.v[i];
        this.v[i] += a * h;
        this.w[i] += this.v[i] * h;
      }
    }
    for (let i = 0; i < 4; i++) this.w[i] = clamp01(this.w[i]);

    const tau = level > this.env ? 0.06 : 0.25;
    this.env += (level - this.env) * (1 - Math.exp(-dt / tau));
    const k = 1 - Math.exp(-dt * 5);
    this.m += ((f.reduced ? 0.33 : 1) - this.m) * k;
    this.flash += ((f.reduced ? 0 : 1) - this.flash) * k;
  }
}

// ---------------------------------------------------------------------------------------------
// Palette: colour strings and glow sprites, rebuilt only when the accent changes.
// ---------------------------------------------------------------------------------------------

type Sprite = CanvasImageSource | null;

function makeCanvas(size: number): { canvas: CanvasImageSource; ctx: CanvasRenderingContext2D } | null {
  try {
    if (typeof document !== 'undefined' && typeof document.createElement === 'function') {
      const c = document.createElement('canvas');
      c.width = size;
      c.height = size;
      const x = c.getContext('2d');
      if (x) return { canvas: c, ctx: x };
    }
    if (typeof OffscreenCanvas !== 'undefined') {
      const c = new OffscreenCanvas(size, size);
      const x = c.getContext('2d') as unknown as CanvasRenderingContext2D | null;
      if (x) return { canvas: c, ctx: x };
    }
  } catch {
    // No canvas available (tests, old webviews): glows fall back to plain arcs.
  }
  return null;
}

const css = (c: RGB, a = 1) =>
  a >= 1
    ? `rgb(${Math.round(c[0])},${Math.round(c[1])},${Math.round(c[2])})`
    : `rgba(${Math.round(c[0])},${Math.round(c[1])},${Math.round(c[2])},${a})`;

const mix = (a: RGB, b: RGB, t: number): RGB => [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t];

const WHITE: RGB = [255, 255, 255];
const SPRITE = 128;

/** A soft round glow, close to a gaussian, in one colour. */
function glowSprite(c: RGB): Sprite {
  const s = makeCanvas(SPRITE);
  if (!s) return null;
  const g = s.ctx.createRadialGradient(SPRITE / 2, SPRITE / 2, 0, SPRITE / 2, SPRITE / 2, SPRITE / 2);
  const stops: [number, number][] = [
    [0, 1], [0.1, 0.82], [0.22, 0.5], [0.36, 0.24], [0.52, 0.09], [0.7, 0.025], [1, 0],
  ];
  for (const [o, a] of stops) g.addColorStop(o, css(c, a));
  s.ctx.fillStyle = g;
  s.ctx.fillRect(0, 0, SPRITE, SPRITE);
  return s.canvas;
}

class Palette {
  accent: RGB = [232, 36, 61];
  deep: RGB = [120, 10, 30];
  hot: RGB = [255, 140, 150];
  /** the centre: hot pushed towards white */
  core: RGB = WHITE;
  /** strings */
  sAccent = '';
  sDeep = '';
  sHot = '';
  sCore = '';
  /** a ramp of 8 colours from accent to the core, for lines and dots that heat up */
  ramp: string[] = [];
  gAccent: Sprite = null;
  gDeep: Sprite = null;
  gHot: Sprite = null;
  gCore: Sprite = null;
  private last = new Float64Array(9).fill(-1);

  /** returns true when the colours changed */
  update(f: VisualFrame): boolean {
    const L = this.last;
    const same =
      L[0] === f.accent[0] && L[1] === f.accent[1] && L[2] === f.accent[2] &&
      L[3] === f.deep[0] && L[4] === f.deep[1] && L[5] === f.deep[2] &&
      L[6] === f.hot[0] && L[7] === f.hot[1] && L[8] === f.hot[2];
    if (same) return false;
    L[0] = f.accent[0]; L[1] = f.accent[1]; L[2] = f.accent[2];
    L[3] = f.deep[0]; L[4] = f.deep[1]; L[5] = f.deep[2];
    L[6] = f.hot[0]; L[7] = f.hot[1]; L[8] = f.hot[2];
    const safe = (c: RGB): RGB => [clamp01(finite(c[0]) / 255) * 255, clamp01(finite(c[1]) / 255) * 255, clamp01(finite(c[2]) / 255) * 255];
    this.accent = safe(f.accent);
    this.deep = safe(f.deep);
    this.hot = safe(f.hot);
    this.core = mix(this.hot, WHITE, 0.6);
    this.sAccent = css(this.accent);
    this.sDeep = css(this.deep);
    this.sHot = css(this.hot);
    this.sCore = css(this.core);
    this.ramp = [];
    for (let i = 0; i < 8; i++) {
      const t = i / 7;
      this.ramp.push(css(t < 0.6 ? mix(this.accent, this.hot, t / 0.6) : mix(this.hot, this.core, (t - 0.6) / 0.4)));
    }
    this.gAccent = glowSprite(this.accent);
    this.gDeep = glowSprite(this.deep);
    this.gHot = glowSprite(this.hot);
    this.gCore = glowSprite(this.core);
    return true;
  }
}

/** Draw a glow sprite centred on x,y with radius r; plain arc when no sprite could be made. */
function glow(ctx: CanvasRenderingContext2D, sprite: Sprite, fallback: string, x: number, y: number, r: number, alpha: number) {
  if (!(alpha > 0.003) || !(r > 0.5)) return;
  if (sprite) {
    ctx.globalAlpha = Math.min(1, alpha);
    ctx.drawImage(sprite, x - r, y - r, r * 2, r * 2);
  } else {
    ctx.globalAlpha = Math.min(1, alpha) * 0.3;
    ctx.fillStyle = fallback;
    ctx.beginPath();
    ctx.arc(x, y, r * 0.45, 0, TAU);
    ctx.fill();
  }
}

/** Common base: size, drive, palette, the frame clear. */
abstract class CoreBase implements Visual {
  protected w = 0;
  protected h = 0;
  protected dpr = 1;
  protected cx = 0;
  protected cy = 0;
  /** the shorter side in css px */
  protected S = 0;
  protected readonly drive = new Drive();
  protected readonly pal = new Palette();
  protected disposed = false;

  constructor(protected ctx: CanvasRenderingContext2D) {}

  resize(width: number, height: number, dpr: number) {
    this.w = Math.max(0, finite(width));
    this.h = Math.max(0, finite(height));
    this.dpr = Math.max(0.5, finite(dpr, 1));
    this.cx = this.w / 2;
    this.cy = this.h / 2;
    this.S = Math.min(this.w, this.h);
  }

  draw(f: VisualFrame) {
    if (this.disposed) return;
    const ctx = this.ctx;
    this.drive.step(f);
    this.pal.update(f);
    ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
    ctx.globalCompositeOperation = 'source-over';
    ctx.globalAlpha = 1;
    ctx.clearRect(0, 0, this.w, this.h);
    if (this.S < 8) return;
    ctx.globalCompositeOperation = 'lighter';
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    this.render(f);
    ctx.globalAlpha = 1;
    ctx.globalCompositeOperation = 'source-over';
  }

  dispose() {
    this.disposed = true;
    this.pal.gAccent = this.pal.gDeep = this.pal.gHot = this.pal.gCore = null;
  }

  protected abstract render(f: VisualFrame): void;
}

// ---------------------------------------------------------------------------------------------
// 1. Pulse rings
// ---------------------------------------------------------------------------------------------

const RIPPLES = 18;

class PulseCore extends CoreBase {
  private readonly age = new Float32Array(RIPPLES);
  private readonly life = new Float32Array(RIPPLES);
  private readonly str = new Float32Array(RIPPLES);
  private readonly inward = new Uint8Array(RIPPLES);
  private readonly alive = new Uint8Array(RIPPLES);
  private fastEnv = 0;
  private slowEnv = 0;
  private sinceVoice = 9;
  private listenAcc = 0;
  private beatClock = 2.4;
  private sinceBeat = 9;
  private arcA = 0;
  private arcB = 2.2;

  private emit(inward: boolean, strength: number, life: number) {
    let slot = 0;
    let oldest = -1;
    for (let i = 0; i < RIPPLES; i++) {
      if (!this.alive[i]) {
        slot = i;
        oldest = Infinity;
        break;
      }
      const u = this.age[i] / this.life[i];
      if (u > oldest) {
        oldest = u;
        slot = i;
      }
    }
    this.alive[slot] = 1;
    this.age[slot] = 0;
    this.life[slot] = life;
    this.str[slot] = strength;
    this.inward[slot] = inward ? 1 : 0;
  }

  /** a soft double beat: lub at 0, dub 0.32 s later and smaller */
  private static beat(t: number) {
    const g = (x: number) => (x <= 0 ? 0 : (x / 0.13) * Math.exp(1 - x / 0.13));
    return g(t) + 0.55 * g(t - 0.32);
  }

  protected render(f: VisualFrame) {
    const { ctx, drive: d, pal: p, cx, cy, S } = this;
    const [wi, wl, wt, ws] = d.w;
    const dt = d.dt;
    const env = d.env;
    const m = d.m;
    const level = f.phase === 'speaking' ? clamp01(finite(f.level)) : 0;

    // Voice peaks: a fast follower rising clearly above a slow one marks a syllable onset.
    this.fastEnv += (level - this.fastEnv) * (1 - Math.exp(-dt / (level > this.fastEnv ? 0.03 : 0.12)));
    this.slowEnv += (level - this.slowEnv) * (1 - Math.exp(-dt / 0.4));
    this.sinceVoice += dt;
    if (f.phase === 'speaking') {
      const onset = this.fastEnv - this.slowEnv > 0.05 && this.fastEnv > 0.1 && this.sinceVoice > 0.17;
      const held = this.fastEnv > 0.22 && this.sinceVoice > 0.55;
      if (onset || held) {
        this.sinceVoice = 0;
        this.emit(false, 0.3 + this.fastEnv * 0.8, 1.7);
      }
    }
    if (f.phase === 'listening') {
      this.listenAcc += dt * (0.75 + env * 2.2);
      if (this.listenAcc >= 1) {
        this.listenAcc -= 1;
        this.emit(true, 0.25 + env * 0.7, 1.5);
      }
    } else this.listenAcc = 0.6;
    if (f.phase === 'idle') {
      this.beatClock += dt;
      if (this.beatClock >= 5.2) {
        this.beatClock = 0;
        this.sinceBeat = 0;
        this.emit(false, 0.42, 4.2);
      }
    } else this.beatClock = 3.4;
    this.sinceBeat += dt;
    this.arcA += m * 0.85 * dt;
    this.arcB -= m * 0.5 * dt;

    const Rmax = S * 0.43;
    const beat = PulseCore.beat(this.sinceBeat) * wi;
    const rc = S * 0.034 * (1 + m * (beat * 0.22 + ws * env * 0.55 + wl * env * 0.2));
    const lw = Math.max(0.7, S / 480);

    // Quiet frame: two hairline guide circles.
    ctx.strokeStyle = p.sAccent;
    ctx.lineWidth = lw * 0.7;
    ctx.globalAlpha = 0.13;
    ctx.beginPath();
    ctx.arc(cx, cy, S * 0.24, 0, TAU);
    ctx.moveTo(cx + Rmax, cy);
    ctx.arc(cx, cy, Rmax, 0, TAU);
    ctx.stroke();

    // Ripples.
    for (let i = 0; i < RIPPLES; i++) {
      if (!this.alive[i]) continue;
      this.age[i] += dt * (0.4 + 0.6 * m);
      const u = this.age[i] / this.life[i];
      if (u >= 1) {
        this.alive[i] = 0;
        continue;
      }
      let r: number;
      let a: number;
      if (this.inward[i]) {
        // Converging: starts at the rim, speeds up towards the core, fades just before it.
        const e = u * u * (3 - 2 * u);
        r = Rmax - (Rmax - rc * 2.2) * e;
        a = this.str[i] * Math.sin(Math.PI * u) ** 1.2 * (1 - u * 0.4);
      } else {
        const e = 1 - (1 - u) ** 3;
        r = rc * 1.4 + (Rmax - rc * 1.4) * e;
        a = this.str[i] * (1 - u) ** 1.7 * smoothstep(0, 0.06, u);
      }
      a *= 1.15;
      if (a < 0.004) continue;
      ctx.beginPath();
      ctx.arc(cx, cy, r, 0, TAU);
      ctx.strokeStyle = p.sAccent;
      ctx.lineWidth = lw * (5 + 5 * this.str[i]);
      ctx.globalAlpha = Math.min(1, a * 0.2);
      ctx.stroke();
      ctx.strokeStyle = p.ramp[3];
      ctx.lineWidth = lw * (0.9 + this.str[i] * 0.8);
      ctx.globalAlpha = Math.min(1, a * 0.85);
      ctx.stroke();
    }

    // Thinking: two arcs orbit slowly in opposite directions, each with a fading tail.
    if (wt > 0.01) {
      for (let k = 0; k < 2; k++) {
        const head = k === 0 ? this.arcA : this.arcB;
        const dir = k === 0 ? -1 : 1;
        const len = k === 0 ? 1.5 : 1.0;
        const r = k === 0 ? S * 0.33 : S * 0.24;
        const SEG = 12;
        ctx.strokeStyle = k === 0 ? p.ramp[3] : p.sAccent;
        ctx.lineWidth = lw * (k === 0 ? 1.4 : 1.1);
        for (let s = 0; s < SEG; s++) {
          const a0 = head + dir * (len * s) / SEG;
          const a1 = head + dir * (len * (s + 1)) / SEG;
          ctx.globalAlpha = wt * 0.8 * (1 - s / SEG) ** 1.6;
          ctx.beginPath();
          if (dir < 0) ctx.arc(cx, cy, r, a1, a0);
          else ctx.arc(cx, cy, r, a0, a1);
          ctx.stroke();
        }
        glow(ctx, p.gHot, p.sHot, cx + Math.cos(head) * r, cy + Math.sin(head) * r, S * 0.04, wt * 0.7);
      }
    }

    // The core: deep halo, accent bloom, small hot centre.
    const lift = d.flash * (beat * 0.35 + ws * env * 0.5 + wl * env * 0.25);
    glow(ctx, p.gDeep, p.sDeep, cx, cy, S * 0.46, 0.45);
    glow(ctx, p.gAccent, p.sAccent, cx, cy, S * 0.2 * (1 + ws * env * 0.4 * m), 0.32 + lift * 0.4 + wt * 0.05);
    glow(ctx, p.gCore, p.sCore, cx, cy, rc * 2.6, 0.9 + lift * 0.3);
    ctx.globalAlpha = 0.95;
    ctx.fillStyle = p.sCore;
    ctx.beginPath();
    ctx.arc(cx, cy, rc * 0.55, 0, TAU);
    ctx.fill();
  }
}

// ---------------------------------------------------------------------------------------------
// 2. Lattice
// ---------------------------------------------------------------------------------------------

const LAT_N = 760;
const LAT_BUCKETS = 8;

class LatticeCore extends CoreBase {
  private readonly ux = new Float32Array(LAT_N);
  private readonly uy = new Float32Array(LAT_N);
  private readonly uz = new Float32Array(LAT_N);
  private readonly px = new Float32Array(LAT_N);
  private readonly py = new Float32Array(LAT_N);
  private readonly pr = new Float32Array(LAT_N);
  private readonly bucket = new Uint8Array(LAT_N);
  private readonly heat = new Float32Array(LAT_N);
  private yaw = 0;
  private ripple = 0;
  private scan = 0;
  private pulse = 0;
  private wobble = 0;
  private dotColour(b: number) {
    return b < 3 ? this.pal.sAccent : this.pal.ramp[Math.min(7, b - 1)];
  }

  constructor(ctx: CanvasRenderingContext2D) {
    super(ctx);
    const golden = Math.PI * (3 - Math.sqrt(5));
    for (let i = 0; i < LAT_N; i++) {
      const y = 1 - (2 * (i + 0.5)) / LAT_N;
      const r = Math.sqrt(1 - y * y);
      const th = golden * i;
      this.ux[i] = Math.cos(th) * r;
      this.uy[i] = y;
      this.uz[i] = Math.sin(th) * r;
    }
  }

  protected render() {
    const { ctx, drive: d, pal: p, cx, cy, S } = this;
    const [wi, wl, wt, ws] = d.w;
    const dt = d.dt;
    const env = d.env;
    const m = d.m;

    this.yaw += m * (0.09 * wi + 0.12 * wl + 0.42 * wt + 0.16 * ws) * dt;
    this.ripple += m * (0.55 + env * 0.7) * dt;
    this.scan += m * 0.75 * dt;
    this.pulse += m * (0.6 + env * 0.8) * dt;
    this.wobble += dt * 0.21;
    const tilt = 0.38 + 0.06 * Math.sin(this.wobble) * m;
    const cyw = Math.cos(this.yaw);
    const syw = Math.sin(this.yaw);
    const ct = Math.cos(tilt);
    const st = Math.sin(tilt);
    const R = S * 0.31 * (1 + ws * env * m * 0.025);
    // Listening band: a ring travelling from the face of the sphere out to its edge.
    const band = ((this.ripple % 1.6) / 1.6) * 1.75;
    const bandGain = wl * (0.5 + env * 0.8);
    const bandZ = Math.cos(band);
    // 0.3 rad wide on the surface, whatever its latitude
    const bandW = Math.max(0.06, 0.3 * Math.sin(band));
    const bandFade = 1 - smoothstep(1.15, 1.75, band);
    // Thinking scan: one latitude, in the sphere's own frame, sweeping up and down.
    const scanY = Math.sin(this.scan) * 0.92;
    const pulseGain = ws * env;
    const r0 = Math.max(0.75, S * 0.0034);

    for (let i = 0; i < LAT_N; i++) {
      const x0 = this.ux[i];
      const y0 = this.uy[i];
      const z0 = this.uz[i];
      const x1 = x0 * cyw + z0 * syw;
      const z1 = -x0 * syw + z0 * cyw;
      const y2 = y0 * ct - z1 * st;
      const z2 = y0 * st + z1 * ct;
      // Effects, each 0..1.
      // Distance to the band measured along the surface; a compact bump instead of exp().
      const db = (z2 - bandZ) / bandW;
      const db2 = db * db;
      const bandHit = db2 < 1 ? (1 - db2) * (1 - db2) * bandFade : 0;
      const ds = (y0 - scanY) / 0.15;
      const ds2 = ds * ds;
      const scanHit = ds2 < 1 ? (1 - ds2) * (1 - ds2) : 0;
      const field = 0.5 + 0.5 * Math.sin(2.6 * x0 + this.pulse * 1.7) * Math.sin(2.2 * y0 - this.pulse * 1.1 + z0 * 1.5);
      const push = 1 + m * (bandHit * bandGain * 0.07 + pulseGain * field * 0.09);
      const persp = 3.6 / (3.6 - z2 * push);
      this.px[i] = cx + x1 * push * R * persp;
      this.py[i] = cy - y2 * push * R * persp;
      const depth = (z2 + 1) / 2;
      this.pr[i] = r0 * (0.5 + 0.9 * depth) * (1 + m * (pulseGain * field * 0.9 + bandHit * bandGain * 0.5) + wt * scanHit * 0.4);
      let heat = 0.05 + 0.6 * depth * depth;
      heat += bandHit * bandGain * (0.45 + 0.4 * d.flash) * (0.4 + 0.6 * depth);
      heat += wt * scanHit * 0.75 * (0.3 + 0.7 * depth);
      heat += pulseGain * field * 0.6 * d.flash * depth;
      heat *= 1.15;
      this.heat[i] = heat;
      const b = Math.floor(clamp01(heat) * (LAT_BUCKETS - 0.001));
      this.bucket[i] = b;
    }

    glow(ctx, p.gDeep, p.sDeep, cx, cy, S * 0.47, 0.45);
    glow(ctx, p.gAccent, p.sAccent, cx, cy, S * 0.3, 0.18 + wt * 0.03 + d.flash * pulseGain * 0.12);

    const rectBelow = 1.6 / this.dpr;
    for (let b = 0; b < LAT_BUCKETS; b++) {
      const t = (b + 0.5) / LAT_BUCKETS;
      ctx.globalAlpha = 0.12 + 0.88 * t;
      ctx.fillStyle = this.dotColour(b);
      const dim = b < 2;
      ctx.beginPath();
      for (let i = 0; i < LAT_N; i++) {
        if (this.bucket[i] !== b) continue;
        const r = this.pr[i];
        // Dim back dots and tiny dots read as round anyway, and a rect costs about half an arc.
        if (dim || r < rectBelow) ctx.rect(this.px[i] - r, this.py[i] - r, r * 2, r * 2);
        else {
          ctx.moveTo(this.px[i] + r, this.py[i]);
          ctx.arc(this.px[i], this.py[i], r, 0, TAU);
        }
      }
      ctx.fill();
    }
    // The hottest dots get a small halo.
    for (let i = 0; i < LAT_N; i++) {
      if (this.heat[i] < 0.78) continue;
      glow(ctx, p.gHot, p.sHot, this.px[i], this.py[i], this.pr[i] * 5, (this.heat[i] - 0.7) * 0.5);
    }
    glow(ctx, p.gCore, p.sCore, cx, cy, S * 0.08, 0.35 + d.flash * pulseGain * 0.2);
  }
}

// ---------------------------------------------------------------------------------------------

/** The accent and the two shades of it the cores draw with: deep for the halo, hot for the centre. */
export function coreColours(hex: string): { accent: RGB; deep: RGB; hot: RGB } {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex.trim());
  const n = m ? parseInt(m[1], 16) : 0xff2a1f;
  const accent: RGB = [(n >> 16) & 255, (n >> 8) & 255, n & 255];
  return { accent, deep: mix([0, 0, 0], accent, 0.45), hot: mix(accent, WHITE, 0.45) };
}

export const CORES: VisualSpec[] = [
  {
    id: 'pulse',
    label: 'Pulse rings',
    hint: 'A small bright core that sends rings out on each spoken word and draws them in while you talk.',
    create: (ctx) => new PulseCore(ctx),
  },
  {
    id: 'lattice',
    label: 'Lattice',
    hint: 'A turning sphere of points that ripples while you talk, scans while Ultron thinks and pulses as it speaks.',
    create: (ctx) => new LatticeCore(ctx),
  },
];
