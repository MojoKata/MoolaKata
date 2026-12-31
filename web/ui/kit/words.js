// A message's words (requirements S17.3.11): made only here, by the formatter (messages.js,
// copied from agents/ at its pin) from the message table. The browser loads the table's
// codes it refuses with itself (messages.json); a server's refusal comes with its words in
// pieces, made from the server's part of the table, so its templates never load with a first
// paint (S17.3.4). A call site names a code and its values, never words. The project's own
// types are written as the server's words.py writes them, so both make the same words:
// {a, money} ($1,234.50; styles whole, signed, signed-whole), {d, date} (Oct 14, 2026; style
// month, Oct 2026; style day, Oct 14) and {l, list} (entries, each a code and its values: a, b
// and c; style
// semicolon, a; b; c).
import './messages.js';
import TABLE from './messages.json' with { type: 'json' };
import { date, money } from './format.js';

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
    types: { money: moneyText, date: dateText, list: listText },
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
 * A refusal the browser makes itself, its words with its code and values, so its element
 * carries the code for a test to read (`data-code`, S17.3.11).
 * @param {string} code @param {{ [name: string]: any }} [values]
 * @returns {{ text: string, code: string, values?: { [name: string]: any } }}
 */
export function said(code, values) {
  return { text: own.text(code, values), code, ...(values ? { values } : {}) };
}
