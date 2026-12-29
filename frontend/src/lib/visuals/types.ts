/**
 * Shared contract for the Canvas 2D orb cores (lib/visuals/cores.ts).
 *
 * A core draws inside the orb's ring, on a square transparent canvas. It gets the same frame
 * every animation tick and draws it with Canvas 2D.
 */

export type VisualPhase = 'idle' | 'listening' | 'thinking' | 'speaking';
export type RGB = readonly [number, number, number];

export interface VisualFrame {
  /** seconds since the page loaded */
  t: number;
  /** seconds since the previous frame, clamped to 0..0.1 */
  dt: number;
  phase: VisualPhase;
  /** 0..1, already smoothed: the mic while listening, Ultron's voice while speaking, 0 otherwise */
  level: number;
  /** the user's accent and two shades of the same hue */
  accent: RGB;
  deep: RGB;
  hot: RGB;
  /** prefers-reduced-motion: move about a third as much, no flashing */
  reduced: boolean;
}

export interface Visual {
  /** css size of the canvas and the device pixel ratio already applied to its backing store */
  resize(width: number, height: number, dpr: number): void;
  draw(frame: VisualFrame): void;
  dispose(): void;
}

export interface VisualSpec {
  id: string;
  label: string;
  /** one sentence for the settings tooltip */
  hint: string;
  create(ctx: CanvasRenderingContext2D): Visual;
}
