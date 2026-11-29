// Amounts (requirements S12.4): tabular, the dollar sign, gains green and losses red and signed,
// so colour is never the only cue; blurred in privacy mode (S12.3).
import { html } from './html.js';
import { isNegative, money, pct } from './format.js';

/**
 * @param {{ v: string | null | undefined, signed?: boolean, cents?: boolean, cls?: string,
 *   title?: string }} p
 */
export function Amt({ v, signed = false, cents = true, cls = '', title }) {
  const tone = signed && v != null ? (isNegative(v) ? 'down' : 'up') : '';
  return html`<span class=${`amt ${tone} ${cls}`} title=${title}>${
    money(v, {
      sign: signed,
      cents,
    })
  }</span>`;
}

// A dollar figure in running text: "$1,234", "−$12.00", "+$5". Money is written by money(), so
// this is every amount a sentence or a tooltip can hold.
const FIGURE = /[−+-]?\$\d[\d,]*(?:\.\d+)?/g;

/**
 * Text with each dollar figure in it drawn as an amount (S12.3): blurred in privacy mode with
 * the rest of the page's amounts. For a sentence built around figures (a server's message, a
 * line joined from parts, a tooltip), where a single Amt can't go.
 * @param {any} text  what is not text (a drawn part, a number) is kept as it is
 * @returns {any[]}
 */
export function withAmounts(text) {
  if (text != null && typeof text !== 'string') return [text];
  const s = text ?? '';
  /** @type {any[]} */
  const out = [];
  let at = 0;
  for (const m of s.matchAll(FIGURE)) {
    const i = /** @type {number} */ (m.index);
    if (i > at) out.push(s.slice(at, i));
    out.push(html`<span class="amt">${m[0]}</span>`);
    at = i + m[0].length;
  }
  if (at < s.length) out.push(s.slice(at));
  return out;
}

/** The text with its amounts drawn as such (withAmounts). @param {{ text: string | null | undefined }} p */
export function Amounts({ text }) {
  return html`${withAmounts(text)}`;
}

/** @param {{ v: string | null | undefined }} p */
export function Pct({ v }) {
  if (v == null) return html`<span class="dim">—</span>`;
  return html`<span class=${isNegative(v) ? 'down' : 'up'}>${pct(v)}</span>`;
}
