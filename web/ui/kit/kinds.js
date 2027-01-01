// The kinds of value a field takes (requirements S12.18, R3.11): for each, the characters it
// takes, how a paste is cleaned, and its whole-value check. Plain data and functions, so they
// are tested without a page; `<TypedInput>` (components/fields.js) draws them.
import { Dec } from './dec.js';
import { parseDuration } from './duration.js';
import { andWords, date, DEFAULT_TIMEZONE, money, quantity, today } from './format.js';
import { readDate, readTime, timeText } from './dates.js';
import { text } from './words.js';

/**
 * How a field bounds its kind: whether it takes a negative, its least and most (`min` and
 * `max`, which its Min, Max or All fill in), and bounds with no button: a value it must be more
 * than (`above`: a loan's principal, more than 0) and its most (`atMost`: a rate's 40%).
 * @typedef {{ negative?: boolean, min?: number | string, max?: number | string,
 *   above?: number | string, atMost?: number | string }} Bounds
 */

/**
 * A kind: `chars` tests one character (null: any), `takes` names them, `read` checks a whole
 * value (a blank isn't checked here: a refused blank is refused at Save). A number that groups
 * as it is typed (S12.18.8) says how it is typed (`entry`), its places (null: as typed) and the
 * unit before it (`prefix`); a date is read as people write it (S12.18.10).
 * A duration's `minutes` reads its length, so its bounds, durations too, bound it.
 * @typedef {{ chars: RegExp | null, takes: string[], inputmode?: string, numeric?: boolean,
 *   entry?: 'natural' | 'register', places?: number | null, prefix?: string, date?: boolean,
 *   minutes?: (text: string) => number | null,
 *   read: (text: string, today?: string) => string | null }} Kind
 */

/** Too many places: a problem its bounds are checked beside. @param {number} n */
const PLACES = (n) => text('places-too-many', { n });

/** @param {number | null} places @param {string} error @returns {(t: string) => string | null} */
const decimal = (places, error) => (t) => {
  const m = /^-?\d+(?:\.(\d*))?$/.exec(t);
  if (!m) return error;
  const frac = m[1] ?? '';
  return places !== null && frac.length > places ? PLACES(places) : null;
};

/** @type {{ [kind: string]: Kind }} */
export const KINDS = {
  // Dollars, typed from the cents as a cash register takes them, `$` before them (S12.18.8.1).
  money: {
    chars: /[0-9.]/,
    takes: ['Digits', '.'],
    inputmode: 'decimal',
    numeric: true,
    entry: 'register',
    places: 2,
    prefix: '$',
    read: decimal(2, text('amount-unread')),
  },
  // Shares, bitcoin and the like, typed as written (S12.18.8.2).
  quantity: {
    chars: /[0-9.]/,
    takes: ['Digits', '.'],
    inputmode: 'decimal',
    numeric: true,
    entry: 'natural',
    places: null,
    read: decimal(null, text('number-unread')),
  },
  percent: {
    chars: /[0-9.%]/,
    takes: ['Digits', '.', '%'],
    inputmode: 'decimal',
    numeric: true,
    read: (t) => (/^\d+(?:\.\d*)?%?$/.test(t) ? null : text('percent-unread')),
  },
  count: {
    chars: /[0-9]/,
    takes: ['Digits'],
    inputmode: 'numeric',
    numeric: true,
    read: (t) => (/^-?\d+$/.test(t) ? null : text('whole-unread')),
  },
  // Digits and the units' names, with spaces, commas or "and" between them (S12.13).
  duration: {
    chars: /[0-9a-z ,]/i,
    takes: ['Digits', 'letters', 'commas', 'spaces'],
    read: (t) => {
      const d = parseDuration(t);
      return 'error' in d ? d.error : null;
    },
    minutes: (t) => {
      const d = parseDuration(t);
      return 'minutes' in d ? d.minutes : null;
    },
  },
  date: {
    chars: null,
    takes: [],
    date: true,
    read: (
      t,
      now,
    ) => (readDate(t, now ?? today(DEFAULT_TIMEZONE)) ? null : text('date-unread')),
  },
  time: {
    chars: null,
    takes: [],
    read: (t) => (readTime(t) ? null : text('time-unread')),
  },
  url: {
    chars: /\S/,
    takes: [],
    inputmode: 'url',
    read: (t) => webAddress(t),
  },
  text: { chars: null, takes: [], read: () => null },
};

/** Up to 2,000 characters, `http://` or `https://`, then a host (S7.8.1). */
export const URL_MOST = 2000;

/** Why a web address is refused, or null. @param {string} t */
export function webAddress(t) {
  const error = text('link-invalid');
  if (t.length > URL_MOST) return text('link-too-long', { most: URL_MOST });
  if (!/^https?:\/\/\S/i.test(t)) return error;
  try {
    return new URL(t).hostname ? null : error;
  } catch {
    return error;
  }
}

/** A kind by name; an unknown one takes anything. @param {string} name */
export const kindOf = (name) => KINDS[name] || KINDS.text;

/** Whether one character is taken. @param {Kind} k @param {Bounds} b @param {string} c */
const takes = (k, b, c) =>
  !k.chars || k.chars.test(c) || (c === '-' && !!b.negative && !!k.numeric);

/**
 * What a field takes, as its mark says it: "Invalid characters (allowed: digits, . and -)."
 * @param {Kind} k @param {Bounds} b
 */
export function says(k, b) {
  if (!k.chars) return '';
  if (!k.takes.length) return text('chars-no-spaces');
  const w = andWords([...k.takes, ...(b.negative && k.numeric ? ['-'] : [])]);
  return text('value-chars-not-allowed', { allowed: w[0].toLowerCase() + w.slice(1) });
}

/**
 * Whether typed text is taken whole: every character is the kind's.
 * @param {Kind} k @param {Bounds} b @param {string} text
 */
export function accepts(k, b, text) {
  return [...text].every((c) => takes(k, b, c));
}

/**
 * A paste, cleaned: for a number, a dollar sign, spaces and non-breaking spaces dropped,
 * commas dropped where they group thousands, a typographic minus made "-", and parentheses
 * made a minus where a negative is taken; any other text only trimmed. Null when anything
 * left isn't the kind's: the paste is refused whole, never taken in part.
 * @param {Kind} k @param {Bounds} b @param {string} text
 */
export function cleanPaste(k, b, text) {
  let s = text.trim();
  if (k.numeric) {
    s = s.replace(/[$\s ]/g, '').replace(/−/g, '-');
    const paren = /^\((.*)\)$/.exec(s);
    if (paren && b.negative) s = '-' + paren[1];
    // "1.234,56" uses a decimal comma: refused, never misread as 1.23456.
    if (s.includes(',')) {
      if (!/^-?\d{1,3}(?:,\d{3})+(?:\.\d*)?%?$/.test(s)) return null;
      s = s.replace(/,/g, '');
    }
  }
  return accepts(k, b, s) ? s : null;
}

/** @param {number | string} n */
const bound = (n) => Dec.parse(String(n));

/**
 * Why a value is marked, or null: its form, then every other problem it has, its places and
 * its bounds both (R3.11). A blank is never marked: one that is refused is refused at Save.
 * `format` shows a bound as the field shows it.
 * @param {Kind} k @param {Bounds} b @param {string} text
 * @param {(n: number | string) => string} [format]
 * @param {string} [now]  today where the field is (a date's `today`, `tomorrow`)
 */
export function check(k, b, text, format = String, now = undefined) {
  const t = text.trim();
  if (t === '') return null;
  const bad = k.read(t, now);
  // A value that doesn't read has no bounds to check; too many places is a value read, whose
  // bounds are checked too.
  if (bad && !(k.places != null && bad === PLACES(k.places))) return bad;
  const out = [bad, bounded(k, b, t, format, now)].filter(Boolean);
  return out.length ? out.join('; ') : null;
}

/**
 * Why a value that reads is out of its bounds, or null.
 * @param {Kind} k @param {Bounds} b @param {string} t
 * @param {(n: number | string) => string} format @param {string} [now]
 */
function bounded(k, b, t, format, now) {
  if (k.date) {
    const iso = /** @type {string} */ (readDate(t, now ?? today(DEFAULT_TIMEZONE)));
    if (b.min != null && iso < String(b.min)) {
      return text('date-before-min', { min: String(b.min) });
    }
    if (b.max != null && iso > String(b.max)) {
      return text('date-after-max', { max: String(b.max) });
    }
    return null;
  }
  if (k.minutes) {
    // A duration's bounds are durations, said in words (*Value must be at most 1 week*) as
    // the server's settings refuse them (settings.py), so a field says one thing however it
    // is caught (S12.13, S16).
    const v = Number(k.minutes(t));
    const least = b.min != null ? Number(k.minutes(String(b.min))) : null;
    if (least != null && v < least) {
      return text('setting-duration-too-small', { least: least * 60 });
    }
    const most = b.max ?? b.atMost;
    const longest = most != null ? Number(k.minutes(String(most))) : null;
    if (longest != null && v > longest) {
      return text('setting-duration-too-large', { most: longest * 60 });
    }
    return null;
  }
  if (t.startsWith('-') && !b.negative) return text('value-below-min', { min: format(0) });
  if (!k.numeric) return null;
  const v = Dec.parse(t.replace('%', ''));
  if (b.above != null && !v.gt(bound(b.above))) {
    return text('value-not-above', { above: format(b.above) });
  }
  if (b.min != null && v.lt(bound(b.min))) return text('value-below-min', { min: format(b.min) });
  const most = b.max ?? b.atMost;
  if (most != null && v.gt(bound(most))) return text('value-above-max', { max: format(most) });
  return null;
}

// ---------- the read persona (S12.18.6) ----------

/**
 * A value as its kind reads it: an amount "$1,234.50", a quantity or a count grouped, a percent
 * with its "%", a date "Oct 12, 2026", anything else as it is; a blank "—". `format`, given,
 * reads a number as its field shows it (sats, a price).
 * @param {string} kind @param {any} value @param {(n: any) => string} [format]
 */
export function readText(kind, value, format) {
  const t = String(value ?? '').trim();
  if (t === '') return '—';
  const k = kindOf(kind);
  if (k.numeric && k.read(t)) return t;
  if (format && k.numeric) return format(t.replace(/%$/, ''));
  if (kind === 'money') return money(t);
  if (kind === 'quantity' || kind === 'count') return quantity(t);
  if (kind === 'percent') return quantity(t.replace(/%$/, '')) + '%';
  if (kind === 'date' && /^\d{4}-\d{2}-\d{2}$/.test(t)) return date(t);
  if (kind === 'time' && /^\d{2}:\d{2}$/.test(t)) return timeText(t);
  return t;
}
