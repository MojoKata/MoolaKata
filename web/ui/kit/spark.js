// A sparkline (requirements S12.2.12): a small line of a price over its last days, drawn
// without the chart library, so a list of them stays light. It only draws, so floats are
// fine (S12.4).
import { html } from './html.js';
import { num } from './dec.js';

/**
 * The line's points in a box of w by h, the oldest at the left, the highest price at the top
 * and the lowest at the bottom, a pixel in from each edge; a flat line sits in the middle.
 * Fewer than two prices draw nothing.
 * @param {(import('./dec.js').Dec | string | number)[]} values @param {number} w @param {number} h
 */
export function sparkPoints(values, w, h) {
  const v = values.map(num).filter((x) => Number.isFinite(x));
  if (v.length < 2) return '';
  const lo = Math.min(...v), hi = Math.max(...v);
  const span = hi - lo;
  const y = (/** @type {number} */ x) => span ? 1 + (1 - (x - lo) / span) * (h - 2) : h / 2;
  const at = (/** @type {number} */ n) => Math.round(n * 100) / 100;
  return v.map((x, i) => `${at((i * w) / (v.length - 1))},${at(y(x))}`).join(' ');
}

/**
 * The line, green when it ends at or above where it starts and red below (colour never the
 * only cue: the day's and year's changes beside it are signed, S12.4).
 * @param {{ values: (import('./dec.js').Dec | string | number)[], label: string }} p
 */
export function Spark({ values, label }) {
  const points = sparkPoints(values, 80, 24);
  if (!points) return html`<span class="dim">—</span>`;
  const up = num(values[values.length - 1]) >= num(values[0]);
  return html`
    <svg class="spark" width="80" height="24" viewBox="0 0 80 24" role="img" aria-label=${label}>
      <polyline points=${points} fill="none" stroke=${up ? 'var(--ok)' : 'var(--deny)'}
        stroke-width="1.5" />
    </svg>
  `;
}
