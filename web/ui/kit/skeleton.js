// The loading skeleton (requirements S12.8, S17.3.4): the busy marker of a part still on its
// way, drawn at once at the part's size and transparent, marked `aria-busy="true"`, so a page
// waiting to settle waits for it and a screen reader hears it is loading. It fades in by a CSS
// animation delayed 300 ms, never a script's timer, so a part that comes sooner is never seen
// to load; its bars shimmer, and under reduced motion only fade in. Its shape is its kind's:
// a grid's header and rows, a card's title and lines, a dialog's title and fields, in a
// dialog's frame over the page.
import { html } from './html.js';

/** Each kind's bars: the first a heading's, the rest its lines. */
const SHAPES = /** @type {{ [kind: string]: string[] }} */ ({
  grid: ['head', 'row', 'row', 'row', 'row', 'row'],
  card: ['title', 'line', 'line', 'line'],
  dialog: ['title', 'field', 'field', 'field'],
  lines: ['line', 'line', 'line'],
});

/** A part's kind of skeleton. @typedef {'grid' | 'card' | 'dialog' | 'lines'} Kind */

/**
 * A part's skeleton by its kind; `lines` sets how many lines a list of lines has.
 * @param {{ kind?: Kind, lines?: number }} p
 */
export function Skeleton({ kind = 'lines', lines }) {
  const shape = kind === 'lines' && lines ? Array(lines).fill('line') : SHAPES[kind];
  const bars = html`<div class=${`skeleton-bars ${kind}`}>${
    shape.map((b) => html`<div class=${`skeleton ${b}`}></div>`)
  }</div>`;
  if (kind === 'dialog') {
    return html`
      <div class="skeleton-part scrim" aria-busy="true" aria-label="Loading">
        <div class="dialog">${bars}</div>
      </div>
    `;
  }
  return html`<div class="skeleton-part" aria-busy="true" aria-label="Loading">${bars}</div>`;
}
