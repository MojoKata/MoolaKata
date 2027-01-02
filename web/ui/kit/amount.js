// Amounts (requirements S12.4): tabular, the dollar sign, gains green and losses red and signed,
// so color is never the only cue; blurred in privacy mode (S12.3).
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

/**
 * Words as the server sends them: text, or words made from the message table in pieces
 * (`parts`, S17.3.11), each amount its own. Several problems at one place are a `list` of them,
 * drawn one an item (`problems`). A refusal keeps its `code`, which its element carries for
 * a test to read (S17.3.11).
 * @typedef {string | { text: string, list?: Words[], code?: string,
 *   parts?: import('./words.js').Piece[], values?: { [name: string]: any } }} Words
 */

/**
 * The codes of a refusal's words, as its element carries them (`data-code`): one, or each of a
 * list's, a space between.
 * @param {Words | null | undefined} w @returns {string | undefined}
 */
export function codeOf(w) {
  if (w == null || typeof w === 'string') return undefined;
  if (w.list) return w.list.map(codeOf).filter(Boolean).join(' ') || undefined;
  return w.code;
}

/**
 * A single refusal's values as its element carries them (`data-values`), as JSON; none for a
 * list or a refusal without values.
 * @param {Words | null | undefined} w @returns {string | undefined}
 */
export function valuesOf(w) {
  if (w == null || typeof w === 'string' || w.list || !w.code || !w.values) return undefined;
  return Object.keys(w.values).length ? JSON.stringify(w.values) : undefined;
}

/**
 * The codes of an answer's refusals said together (an info bar's, `data-code`), else its own.
 * @param {{ code?: string }[]} errs @param {{ code?: string }} error
 */
export function codesOf(errs, error) {
  return errs.map((e) => e.code).filter(Boolean).join(' ') || error.code || undefined;
}

/**
 * A refusal at its field, or beside what it is about: its words, and the code and values its
 * element carries for a test to read (`data-code`, `data-values`, S17.3.11).
 * @param {{ error: Words | null | undefined, id?: string }} p
 */
export function Refusal({ error, id }) {
  if (!error) return null;
  return html`
    <div class="err" id=${id} role="alert" data-code=${codeOf(error)}
      data-values=${valuesOf(error)}>${said(error)}</div>
  `;
}

/**
 * The problems at one place, as one Words (R3.11, S12.15.4): one as it is; several drawn as a
 * bullet list, one problem an item, and read as plain text one after another, a semicolon
 * between them.
 * @param {Words[]} list
 * @returns {Words}
 */
export function problems(list) {
  if (list.length === 1) return list[0];
  return { text: list.map(plainSaid).join('; '), list };
}

/**
 * Words that name amounts, as the server sends them (S12.3): in the table's pieces, each amount
 * drawn as an Amt, blurred in privacy mode; text is shown as it is. Nothing here is read as
 * markup. `draw` maps a tag's name, or a value's, to what the screen draws its words as (a link,
 * a name as its avatar), beside the tags every screen draws alike (`TAGS`).
 * @param {Words | null | undefined} s @param {Draw} [draw]
 * @returns {any[]}
 */
export function said(s, draw = {}) {
  if (s == null) return [];
  if (typeof s === 'string') return [s];
  if (s.list) {
    return [html`<ul class="problems">${s.list.map((w) => html`<li>${said(w, draw)}</li>`)}</ul>`];
  }
  if (s.parts) return drawn(s.parts, s.values || {}, draw);
  return [s.text];
}

/**
 * What a screen draws a tag's words, or a value's, as: its words (a value's text) in, what is
 * drawn out. @typedef {{ [name: string]: (words: any[]) => any }} Draw
 */

/**
 * The tags the table's words take that every screen draws alike (S17.3.11): a stress, and a
 * name typed as it is (a key's fingerprint, a command). Each is text inside its element.
 * @type {Draw}
 */
const TAGS = {
  strong: (w) => html`<b>${w}</b>`,
  code: (w) => html`<code>${w}</code>`,
};

/**
 * The table's pieces drawn: text as text, an amount as an Amt by its style, a tag's words by
 * the screen's `draw` or `TAGS`, else as they are. Nothing here is read as markup (S17.3.11).
 * @param {import('./words.js').Piece[]} pieces @param {{ [name: string]: any }} values
 * @param {Draw} [draw]
 * @returns {any[]}
 */
function drawn(pieces, values, draw = {}) {
  return pieces.flatMap((p) => {
    if (typeof p === 'string') return [p];
    if ('tag' in p) {
      const inner = drawn(p.parts, values, draw);
      const as = draw[p.tag] ?? TAGS[p.tag];
      return as ? [as(inner)] : inner;
    }
    if (p.type === 'list') return listed(values[p.value] || [], p.style);
    if (draw[p.value]) return [draw[p.value]([p.text])];
    if (p.type !== 'money') return [p.text];
    const style = p.style || '';
    return [
      html`
        <${Amt} v=${String(values[p.value])} signed=${style.includes('signed')}
          cents=${!style.includes('whole')} />
      `,
    ];
  });
}

/**
 * A list's entries drawn one by one, each from its own pieces (an amount in it an Amt), with
 * the words that join them, as `joinedList` joins their text (S12.3).
 * @param {{ parts: import('./words.js').Piece[], values: { [name: string]: any } }[]} entries
 * @param {string | undefined} style
 * @returns {any[]}
 */
function listed(entries, style) {
  /** @type {any[]} */
  const out = [];
  entries.forEach((e, i) => {
    if (i > 0) {
      out.push(style === 'semicolon' ? '; ' : i === entries.length - 1 ? ' and ' : ', ');
    }
    out.push(...drawn(e.parts, e.values));
  });
  return out;
}

/** Whether a piece of the words is an amount. @param {import('./words.js').Piece[]} pieces @returns {boolean} */
const hasMoney = (pieces) =>
  pieces.some((p) =>
    typeof p !== 'string' &&
    ('tag' in p ? hasMoney(p.parts) : p.type === 'money' || p.type === 'list')
  );

/** The pieces' words as one text. @param {import('./words.js').Piece[]} pieces @returns {string} */
const joined = (pieces) =>
  pieces.map((p) => (typeof p === 'string' ? p : 'tag' in p ? joined(p.parts) : p.text)).join('');

/**
 * Words that name amounts as plain text, for what is no drawing (an Error's message).
 * @param {Words | null | undefined} s
 * @returns {string}
 */
export function plainSaid(s) {
  if (s == null || typeof s === 'string') return s ?? '';
  if (s.list) return s.list.map(plainSaid).join('; ');
  if (s.parts) return joined(s.parts);
  return s.text;
}

/** The tag a field's message opens with: the words naming its value (S17.3.11). */
export const SUBJECT = 'subject';

/** Whether the pieces open with their subject. @param {import('./words.js').Piece[]} pieces */
const subjectFirst = (pieces) =>
  pieces.length > 0 && typeof pieces[0] !== 'string' && 'tag' in pieces[0] &&
  pieces[0].tag === SUBJECT;

/**
 * A refusal's words as the server sent them: in the pieces it made them in from the message
 * table when one is an amount, each amount drawn as one (S17.3.11, S12.3), or when they open
 * with their subject, which a field's label takes the place of away from it (`awayFrom`); else
 * its text.
 * its text. One that names its code keeps it, and its values (`codeOf`).
 * @param {{ message: string, code?: string, values?: { [name: string]: any },
 *   parts?: import('./words.js').Piece[] }} e
 * @returns {Words}
 */
export function refusal(e) {
  const code = e.code ? { code: e.code } : {};
  if (e.parts && e.values && (hasMoney(e.parts) || subjectFirst(e.parts))) {
    return { text: e.message, parts: e.parts, values: e.values, ...code };
  }
  return e.code ? { text: e.message, values: e.values, ...code } : e.message;
}

/**
 * A refusal said away from its field (the info bar, a list in place of figures): a field's
 * message says the field's label as its subject, since nothing beside it says which field it
 * is (*Description must be at most 2,000 characters*); a message of the record as a whole, or
 * of an action, as it is (S12.15.4). `labels` are the screen's own names of its fields, by
 * field or by the field's last part; one the screen doesn't name is its words ("To date").
 * @param {{ field: string | null, message: Words, parts?: import('./words.js').Piece[],
 *   values?: { [name: string]: any } }} e
 * @param {{ [field: string]: string | undefined }} [labels]
 * @returns {Words}
 */
export function awayFrom(e, labels = {}) {
  const m = typeof e.message === 'string' && e.parts ? refusal(/** @type {any} */ (e)) : e.message;
  if (e.field == null) return m;
  const last = lastPart(e.field);
  const label = labels[e.field] ?? labels[last] ?? fieldWords(last).join(' ');
  return detached(m, label.charAt(0).toUpperCase() + label.slice(1));
}

/**
 * Words with the label in place of their subject, each of a list of them.
 * @param {Words} m @param {string} label @returns {Words}
 */
function detached(m, label) {
  if (typeof m === 'string' || m == null) return m;
  if (m.list) {
    const list = m.list.map((w) => detached(w, label));
    return { text: list.map(plainSaid).join('; '), list };
  }
  if (!m.parts || !subjectFirst(m.parts)) return m;
  const parts = [{ tag: SUBJECT, parts: [label] }, ...m.parts.slice(1)];
  return { ...m, text: joined(parts), parts };
}

/**
 * A field name's words, lowercase: split at a capital, a hyphen, an underscore, a dot and the
 * digits, an id's "id" or "ids" left out ("inputs.people.0.personId" is inputs, people, person).
 * @param {string} name
 */
export function fieldWords(name) {
  return name
    .replace(/([a-z0-9])([A-Z])/g, '$1 $2')
    .split(/[\s._\-\d]+/)
    .map((w) => w.toLowerCase())
    .filter((w) => w && w !== 'id' && w !== 'ids');
}

/** A field's last named part: "inputs.people.0.personId" is "personId". @param {string} name */
const lastPart = (
  name,
) => /** @type {string} */ (name.split('.').filter((p) => !/^\d+$/.test(p)).pop() ?? name);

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
