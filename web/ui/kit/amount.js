// Amounts (requirements S12.4): tabular, the dollar sign, gains green and losses red and signed,
// so colour is never the only cue; blurred in privacy mode (S12.3).
import { signal } from '@preact/signals';
import { html } from './html.js';
import { isNegative, money, pct } from './format.js';

/**
 * Privacy mode (S12.3), as the page has it: what a control that can't blur part of itself (a
 * dropdown's options) reads to leave its amounts out. The frame sets it.
 */
export const amountsHidden = signal(false);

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

// A place in words that name amounts: `{0}`, `{1:+}` signed, `{2:0}` whole dollars; a brace of
// the words' own is doubled.
const PLACE = /\{\{|\}\}|\{(\d+)(?::([+0]+))?\}/g;

/**
 * Words as the server sends them: text, or text that names amounts with the amounts beside it.
 * @typedef {string | { text: string, amounts?: (string | number)[] }} Words
 */

/**
 * Words that name amounts, as the server sends them (S12.3): the text with a place for each
 * amount, the amounts beside it as data. Each is drawn as an Amt, blurred in privacy mode;
 * words with no amounts are shown as they are. Nothing here is read as markup.
 * @param {{ text: string, amounts?: (string | number)[] } | string | null | undefined} s
 * @returns {any[]}
 */
export function said(s) {
  if (s == null) return [];
  if (typeof s === 'string') return [s];
  const amounts = s.amounts || [];
  if (!amounts.length) return [s.text];
  /** @type {any[]} */
  const out = [];
  let at = 0;
  for (const m of s.text.matchAll(PLACE)) {
    const i = /** @type {number} */ (m.index);
    if (i > at) out.push(s.text.slice(at, i));
    if (m[1] === undefined) {
      out.push(m[0][0]);
    } else {
      const how = m[2] || '';
      out.push(html`
        <${Amt} v=${String(amounts[Number(m[1])])} signed=${how.includes('+')}
          cents=${!how.includes('0')} />
      `);
    }
    at = i + m[0].length;
  }
  if (at < s.text.length) out.push(s.text.slice(at));
  return out;
}

/**
 * Words that name amounts as plain text, for what is no drawing (an Error's message).
 * @param {{ text: string, amounts?: (string | number)[] } | string | null | undefined} s
 */
export function plainSaid(s) {
  if (s == null || typeof s === 'string') return s ?? '';
  const amounts = s.amounts || [];
  if (!amounts.length) return s.text;
  return s.text.replace(
    PLACE,
    (m, n, how = '') =>
      n === undefined
        ? m[0]
        : money(String(amounts[Number(n)]), { sign: how.includes('+'), cents: !how.includes('0') }),
  );
}

/**
 * A refusal's words as the server sent them: with its amounts, words to draw (said); without,
 * the text.
 * @param {{ message: string, amounts?: (string | number)[] }} e
 */
export function refusal(e) {
  return e.amounts?.length ? { text: e.message, amounts: e.amounts } : e.message;
}

/** Words that name amounts, drawn (said). @param {{ s: any }} p */
export function Said({ s }) {
  return html`${said(s)}`;
}

/**
 * A rate, or a dash for none; `why` says why there is none, as its tooltip.
 * @param {{ v: string | null | undefined, why?: string }} p
 */
export function Pct({ v, why }) {
  if (v == null) return html`<span class="dim" title=${why}>—</span>`;
  return html`<span class=${isNegative(v) ? 'down' : 'up'}>${pct(v)}</span>`;
}
