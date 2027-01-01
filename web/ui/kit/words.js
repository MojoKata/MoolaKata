// A message's words (requirements S17.3.11): made only here, by the formatter (messages.js,
// copied from agents/ at its pin) from the message table. The browser loads the codes it names
// itself (messages.json, made from the one message file by web/dev.sh codegen); a server's
// refusal comes with its words in pieces, made on the server, so its templates never load with
// a first paint (S17.3.4). A call site names a code and its values, never words. The project's own
// types are written as the server's words.py writes them, so both make the same words:
// {a, money} ($1,234.50; styles whole, signed, signed-whole), {d, date} (Oct 14, 2026; style
// month, Oct 2026; style day, Oct 14), {l, list} (entries, each a code and its values: a, b
// and c; style semicolon, a; b; c), {s, duration} (seconds in words by their largest unit
// counted at least twice: 15 minutes, 2 hours, 3 days; style typed, 1w 2d) and {p, percent}
// (a fraction as a whole percent: 0.4 is 40%; at a number skeleton's places, ::.# at most one,
// ::.00 exactly two).
import './messages.js';
import TABLE from './messages.json' with { type: 'json' };
import { date, money } from './format.js';
import { said as drawnSaid } from './amount.js';

/** @type {any} */
const lib = /** @type {any} */ (globalThis).messages;

/** @param {any} value @param {string | undefined} style */
function moneyText(value, style) {
  if (style !== undefined && !['whole', 'signed', 'signed-whole'].includes(style)) {
    throw new lib.MessageError(`no money style ${JSON.stringify(style)}`);
  }
  return money(String(value), {
    sign: !!style?.includes('signed'),
    cents: !style?.includes('whole'),
  });
}

/** @param {any} value @param {string | undefined} style */
function dateText(value, style) {
  if (style !== undefined && style !== 'month' && style !== 'day') {
    throw new lib.MessageError(`no date style ${JSON.stringify(style)}`);
  }
  if (style === 'day') return date(String(value), { year: false });
  const text = date(String(value));
  return style === 'month' ? text.replace(/ \d+,/, '') : text;
}

// A duration in words by the largest unit that counts it at least twice, as the server's
// DURATION_UNITS: below two minutes it is said in seconds.
const DURATION_UNITS = /** @type {const} */ ([['day', 86400], ['hour', 3600], ['minute', 60]]);
// A duration as it is typed (S12.13), as kit/duration.js writes it, by its units' minutes.
const TYPED = /** @type {const} */ ([['w', 10080], ['d', 1440], ['h', 60], ['m', 1]]);

/** @param {any} value @returns {number} */
function seconds(value) {
  const s = typeof value === 'boolean' ? NaN : Number(value);
  if (!Number.isFinite(s) || s < 0) {
    throw new lib.MessageError(`a duration is a number of seconds, not ${JSON.stringify(value)}`);
  }
  return s;
}

/** @param {any} value @param {string | undefined} style */
function durationText(value, style) {
  if (style !== undefined && style !== 'typed') {
    throw new lib.MessageError(`no duration style ${JSON.stringify(style)}`);
  }
  const s = seconds(value);
  if (style === 'typed') {
    let left = Math.floor(s / 60);
    const parts = [];
    for (const [unit, size] of TYPED) {
      if (left >= size) {
        parts.push(`${Math.floor(left / size)}${unit}`);
        left %= size;
      }
    }
    return parts.join(' ') || '0m';
  }
  let n = Math.trunc(s), unit = 'second';
  for (const [name, size] of DURATION_UNITS) {
    if (s >= 2 * size) {
      n = Math.floor(s / size);
      unit = name;
      break;
    }
  }
  return `${lib.formatTemplate('{n, number}', { n })} ${unit}${n === 1 ? '' : 's'}`;
}

/**
 * A fraction as a percent, as the server's `_percent`: its digits moved two places, never
 * multiplied as a float, then rounded as {n, number} rounds them, whole (half to even) or at a
 * number skeleton's places (`::.#`, `::.00`). @param {any} value @param {string | undefined} style
 */
function percentText(value, style) {
  if (style !== undefined && !style.startsWith('::')) {
    throw new lib.MessageError(`no percent style ${JSON.stringify(style)}`);
  }
  if (typeof value === 'boolean') {
    throw new lib.MessageError(`a percent is a fraction, not ${value}`);
  }
  let s = String(value);
  if (/e/i.test(s)) s = Number(value).toFixed(20);
  const m = /^(-?)(\d+)(?:\.(\d+))?$/.exec(s);
  if (!m) throw new lib.MessageError(`a percent is a fraction, not ${JSON.stringify(value)}`);
  const fraction = (m[3] || '').padEnd(2, '0');
  const moved = `${m[1]}${m[2]}${fraction.slice(0, 2)}${
    fraction.length > 2 ? '.' + fraction.slice(2) : ''
  }`;
  const skeleton = style ?? '::precision-integer';
  let shown;
  try {
    shown = lib.formatTemplate(`{n, number, ${skeleton}}`, { n: moved });
  } catch {
    throw new lib.MessageError(`no percent style ${JSON.stringify(style)}`);
  }
  return shown.replace('-', '−') + '%';
}

/**
 * A list's entries in words, as the server's `joined_list`: "a, b and c", or "a; b; c".
 * @param {string[]} texts @param {string | undefined} style
 */
export function joinedList(texts, style) {
  if (style !== undefined && style !== 'semicolon') {
    throw new lib.MessageError(`no list style ${JSON.stringify(style)}`);
  }
  if (style === 'semicolon') return texts.join('; ');
  if (texts.length < 2) return texts.join('');
  return `${texts.slice(0, -1).join(', ')} and ${texts[texts.length - 1]}`;
}

/**
 * A piece of the words: text, a value (with its type, and a money value's style), or a tag
 * holding its own pieces.
 * @typedef {string | { value: string, text: string, type?: string, style?: string }
 *   | { tag: string, parts: Piece[] }} Piece
 */

/**
 * The words of a table of codes to templates, with the project's types: whether it has a
 * code, its words as one text or in pieces (a money piece with its style), and the value names
 * a code's template uses.
 * @param {{ [code: string]: string }} messages @param {string[]} [tags]
 */
export function formatter(messages, tags = []) {
  /** Each entry of a list (`{l, list}`), a code and its values, in this table's words. */
  const listText = (/** @type {any} */ value, /** @type {string | undefined} */ style) =>
    joinedList(
      value.map((/** @type {any} */ e) =>
        e.parts ? joinedParts(e.parts) : table.format(e.code, e.values)
      ),
      style,
    );
  const table = lib.messages(messages, {
    types: {
      money: moneyText,
      date: dateText,
      list: listText,
      duration: durationText,
      percent: percentText,
    },
    tags,
  });
  /** @type {Map<string, Map<string, string | undefined>>} */
  const styles = new Map();
  /** Each typed value's style in a code's template. @param {string} code */
  const stylesOf = (code) => {
    const found = styles.get(code);
    if (found) return found;
    const seen = new Map();
    /** @param {any[]} nodes */
    const walk = (nodes) => {
      for (const n of nodes) {
        if (n === null || typeof n !== 'object') continue;
        if ('typed' in n) seen.set(n.typed, n.style);
        else if ('tag' in n) walk(n.nodes);
        else if (n.options) { for (const sub of n.options.values()) walk(sub); }
      }
    };
    walk(lib.parse(messages[code]));
    styles.set(code, seen);
    return seen;
  };
  return {
    /** @param {string} code */
    known: (code) => Object.hasOwn(messages, code),
    /**
     * @param {string} code @param {{ [name: string]: any }} [values]
     * @returns {string}
     */
    text: (code, values = {}) => table.format(code, values),
    /** @param {string} code @returns {Set<string>} */
    names: (code) => table.names(code),
    /**
     * @param {string} code @param {{ [name: string]: any }} [values]
     * @returns {Piece[]}
     */
    parts(code, values = {}) {
      const st = stylesOf(code);
      /** @param {any[]} pieces @returns {Piece[]} */
      const styled = (pieces) =>
        pieces.map((p) =>
          typeof p === 'string'
            ? p
            : 'tag' in p
            ? { ...p, parts: styled(p.parts) }
            : p.type === 'money' || p.type === 'list'
            ? { ...p, style: st.get(p.value) }
            : p
        );
      return styled(table.formatParts(code, values));
    },
  };
}

/** Pieces as one text: a tag's words kept. @param {Piece[]} pieces @returns {string} */
function joinedParts(pieces) {
  return pieces.map((p) => typeof p === 'string' ? p : 'tag' in p ? joinedParts(p.parts) : p.text)
    .join('');
}

/** The browser's own codes: those it refuses with itself. @type {{ [code: string]: string }} */
export const MESSAGES = TABLE.messages;

const own = formatter(MESSAGES, TABLE.tags);

/** Whether the browser's table has a code. */
export const known = own.known;

/** The words for one of the browser's codes and its values, as one text. */
export const text = own.text;

/** The value names a code's template uses. */
export const names = own.names;

/** The words in pieces, each value its own, so a screen draws an amount as one (S12.3). */
export const parts = own.parts;

/**
 * A number of percent (6.5, as a rate or a share is kept) as the fraction `{p, percent}` takes
 * (0.065): its digits moved two places, never divided as a float. One that is no number of
 * digits is given as it is, for the type to refuse.
 * @param {any} pct @returns {any}
 */
export function fraction(pct) {
  const s = typeof pct === 'number' && /e/i.test(String(pct)) ? pct.toFixed(20) : String(pct ?? '');
  const m = /^(-?)(\d+)(?:\.(\d*))?$/.exec(s);
  if (!m) return pct;
  const whole = m[2].padStart(3, '0');
  const shifted = `${whole.slice(0, -2).replace(/^0+(?=\d)/, '')}.${whole.slice(-2)}${m[3] || ''}`;
  return m[1] + shifted;
}

/**
 * Names as a list's entries (`{l, list}`), each its own words: "a, b and c" (S17.3.11).
 * @param {any[]} names @returns {{ parts: string[] }[]}
 */
export const entries = (names) => names.map((n) => ({ parts: [String(n)] }));

/** A refusal's words with its code, which its element carries (S17.3.11). @param {string} code */
export const said = (code) => ({ text: own.text(code), code });

/**
 * The words for one of the browser's codes drawn (S17.3.11, S12.3): each amount an Amt, blurred
 * in privacy mode, every other piece text, a tag's words or a value by `draw` (amount.js).
 * @param {string} code @param {{ [name: string]: any }} [values]
 * @param {import('./amount.js').Draw} [draw]
 * @returns {any[]}
 */
export const shown = (code, values = {}, draw = {}) =>
  drawnSaid({ text: own.text(code, values), parts: own.parts(code, values), values }, draw);
