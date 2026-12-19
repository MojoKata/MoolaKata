// A grid's own filters (requirements S12.20.17): a column's filter by its kind, whether it is
// complete (only then in force, S12.20.17.1), whether a row's value holds to it, its words for
// the funnel's tooltip, and the query a list the server holds is sent (S13.8.5.3). Pure, so
// the browser's rules and the server's are checked on the same cases (filter-cases.json).

/** @typedef {'text' | 'number' | 'amount' | 'date' | 'choice' | 'tags' | 'bool'} FilterKind */

/**
 * A column's filter as its submenu holds it: kept while turned off, in force while `on`.
 * @typedef {{ on: boolean, match: string, a: string, b: string, period: string, vals: string[],
 *   neg: boolean, either: boolean, all: boolean, exact: boolean }} ColumnFilter
 */

/** Yes or no's checks as a nullable boolean's values (S12.20.17.6). */
const BOOL = /** @type {Record<string, boolean | null>} */ ({ yes: true, no: false, unset: null });

/** The radio each kind starts on. */
const START = /** @type {Record<string, string>} */ ({
  text: 'contains',
  number: 'equals',
  amount: 'equals',
  date: 'on',
});

/** A column's filter before anything is given: not in force. @param {FilterKind} kind */
export const blankFilter = (kind) => /** @type {ColumnFilter} */ ({
  on: false,
  match: START[kind] ?? 'any',
  a: '',
  b: '',
  period: '',
  vals: [],
  neg: false,
  either: false,
  all: false,
  exact: false,
});

/** The periods a date filter offers, each relative to the day it is used (S12.20.17.4). */
export const PERIODS = /** @type {[string, string][]} */ ([
  ['today', 'Today'],
  ['last7Days', 'Last 7 days'],
  ['last30Days', 'Last 30 days'],
  ['thisMonth', 'This month'],
  ['lastMonth', 'Last month'],
  ['thisYear', 'This year'],
  ['lastYear', 'Last year'],
]);

/** A day `n` days from `iso`. @param {string} iso @param {number} n */
const shift = (iso, n) => {
  const d = new Date(`${iso}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
};

/**
 * The first and last day a period holds, on `today`.
 * @param {string} period @param {string} today an ISO day
 * @returns {[string, string]}
 */
export function periodRange(period, today) {
  const [y, m] = today.split('-').map(Number);
  const first = (/** @type {number} */ yy, /** @type {number} */ mm) =>
    `${yy}-${String(mm).padStart(2, '0')}-01`;
  const lastMonth = m === 1 ? [y - 1, 12] : [y, m - 1];
  const ranges = /** @type {Record<string, [string, string]>} */ ({
    today: [today, today],
    last7Days: [shift(today, -6), today],
    last30Days: [shift(today, -29), today],
    thisMonth: [first(y, m), today],
    lastMonth: [first(lastMonth[0], lastMonth[1]), shift(first(y, m), -1)],
    thisYear: [`${y}-01-01`, today],
    lastYear: [`${y - 1}-01-01`, `${y - 1}-12-31`],
  });
  const r = ranges[period];
  if (!r) throw new Error(`no such period: ${period}`);
  return r;
}

/** A number as typed: `1,200`, `$-50`, `1.2k`; NaN where it doesn't read. @param {string} t */
export function readNumber(t) {
  const s = String(t ?? '').trim().replace(/[$,\s]/g, '');
  if (!s) return NaN;
  const k = /^(-?\d+(?:\.\d+)?)k$/i.exec(s);
  if (k) return Number(k[1]) * 1000;
  return /^-?\d+(?:\.\d*)?$/.test(s) ? Number(s) : NaN;
}

const DAY = /^\d{4}-\d\d-\d\d$/;

/** Whether anything is given: a value typed, a period, a value checked. @param {ColumnFilter} f */
export const given = (f) => f.a !== '' || f.b !== '' || !!f.period || f.vals.length > 0;

/**
 * Whether a filter is complete, and so may be in force (S12.20.17.1): a value that reads as its
 * kind, both ends of a Between, a period, a value checked.
 * @param {FilterKind} kind @param {ColumnFilter} f
 */
export function complete(kind, f) {
  const both = (/** @type {(t: string) => boolean} */ ok) =>
    ok(f.a) && (f.match !== 'between' || ok(f.b));
  if (kind === 'text') return f.a !== '';
  if (kind === 'number' || kind === 'amount') return both((t) => !Number.isNaN(readNumber(t)));
  if (kind === 'date') return !!f.period || both((t) => DAY.test(t));
  return f.vals.length > 0;
}

/** Text compared as read: case and accents ignored (`cafe` finds `Café`) unless Exact case. @param {any} t */
const fold = (t) => String(t ?? '').normalize('NFD').replace(/\p{M}/gu, '').toLowerCase();

/**
 * A row's number: an exact decimal (money as the API sends it) by its own `toNumber`, which a
 * comparison is close enough for; anything else as JavaScript reads it.
 * @param {any} v
 */
const numberOf = (v) => (typeof v?.toNumber === 'function' ? v.toNumber() : Number(v));

/** No value: nothing, an empty text, no values. @param {any} v */
const blank = (v) => v == null || v === '' || (Array.isArray(v) && v.length === 0);

/**
 * Whether a row's value in a column holds to the column's filter (in force). Nothing given keeps
 * the rows with no value; Negate keeps the rest. A choice's value may be several (tags, or a
 * category with those above it).
 * @param {FilterKind} kind @param {ColumnFilter} f @param {any} v @param {string} today
 */
export function matches(kind, f, v, today) {
  let hit;
  if (!given(f)) hit = blank(v);
  else if (kind === 'text') {
    const [t, q] = f.exact ? [String(v ?? ''), f.a] : [fold(v), fold(f.a)];
    hit = f.match === 'equals'
      ? t === q
      : f.match === 'startsWith'
      ? t.startsWith(q)
      : f.match === 'endsWith'
      ? t.endsWith(q)
      : t.includes(q);
  } else if (kind === 'number' || kind === 'amount') {
    const size = (/** @type {number} */ n) => (f.either ? Math.abs(n) : n);
    const n = size(numberOf(v)), a = size(readNumber(f.a)), b = size(readNumber(f.b));
    hit = !blank(v) &&
      (f.match === 'atLeast'
        ? n >= a
        : f.match === 'atMost'
        ? n <= a
        : f.match === 'between'
        ? n >= Math.min(a, b) && n <= Math.max(a, b)
        : n === a);
  } else if (kind === 'date') {
    const [lo, hi] = f.period
      ? periodRange(f.period, today)
      : [f.a, f.match === 'between' ? f.b : f.a];
    const m = f.period ? 'between' : f.match;
    const [from, to] = lo <= hi ? [lo, hi] : [hi, lo];
    hit = !blank(v) &&
      (m === 'onOrAfter'
        ? v >= f.a
        : m === 'onOrBefore'
        ? v <= f.a
        : m === 'between'
        ? v >= from && v <= to
        : v === f.a);
  } else if (kind === 'bool') hit = f.vals.some((x) => BOOL[x] === (v ?? null));
  else {
    const have = blank(v) ? [] : Array.isArray(v) ? v : [v];
    hit = f.all ? f.vals.every((x) => have.includes(x)) : f.vals.some((x) => have.includes(x));
  }
  return f.neg ? !hit : !!hit;
}

const SAID = /** @type {Record<string, string>} */ ({
  contains: 'contains',
  equals: 'is',
  startsWith: 'starts with',
  endsWith: 'ends with',
  atLeast: 'at least',
  atMost: 'at most',
  between: 'between',
  on: 'on',
  onOrAfter: 'on or after',
  onOrBefore: 'on or before',
});

/**
 * A filter in words, for its funnel's tooltip: "Amount: at least 100, either sign".
 * @param {string} name the column's @param {ColumnFilter} f
 * @param {(v: string) => string} [said] a value's words (a choice's label)
 */
export function words(name, f, said = (v) => v) {
  let what;
  if (f.period) what = (PERIODS.find(([k]) => k === f.period)?.[1] ?? f.period).toLowerCase();
  else if (f.vals.length) what = `${f.all ? 'all of ' : ''}${f.vals.map(said).join(', ')}`;
  else if (!given(f)) what = 'no value';
  else {
    what = `${SAID[f.match] ?? f.match} ${f.a}${f.match === 'between' ? ` and ${f.b}` : ''}${
      f.either ? ', either sign' : ''
    }${f.exact ? ', exact case' : ''}`;
  }
  return `${name}: ${f.neg ? 'not ' : ''}${what}`;
}

const OPS = /** @type {Record<string, string>} */ ({
  contains: '$contains',
  equals: '$eq',
  startsWith: '$startsWith',
  endsWith: '$endsWith',
  atLeast: '$gte',
  atMost: '$lte',
  on: '$eq',
  onOrAfter: '$gte',
  onOrBefore: '$lte',
});

/** @typedef {Record<string, any>} Query a query document (S13.8.5.3) */

/** A clause negated: a field's operators under `$not`, an `$or` as a `$nor`. @param {Query} c */
const negated = (c) => {
  if (c.$or) return { $nor: c.$or };
  const [[field, ops]] = Object.entries(c);
  return { [field]: { $not: ops } };
};

/**
 * A column's filter as a clause of the query a list the server holds is sent (S13.8.5.3): its
 * field's operators, Negate a `$not`, Either sign the two ranges in an `$or`, a period `$period`,
 * no value `$eq: null`.
 * @param {string} field @param {FilterKind} kind @param {ColumnFilter} f
 * @returns {Query}
 */
export function clause(field, kind, f) {
  const at = (/** @type {Query} */ ops) => ({ [field]: ops });
  const span = (/** @type {any} */ a, /** @type {any} */ b) =>
    a <= b ? { $gte: a, $lte: b } : { $gte: b, $lte: a };
  /** @type {Query} */
  let c;
  if (!given(f)) c = at({ $eq: null });
  else if (kind === 'text') {
    c = at({ [OPS[f.match]]: f.a, ...(f.exact ? { $exactCase: true } : {}) });
  } else if (kind === 'number' || kind === 'amount') {
    const a = readNumber(f.a), b = readNumber(f.b);
    if (!f.either) c = at(f.match === 'between' ? span(a, b) : { [OPS[f.match]]: a });
    else {
      const x = Math.abs(a), y = Math.abs(b), lo = Math.min(x, y), hi = Math.max(x, y);
      c = f.match === 'equals'
        ? at({ $in: [...new Set([x, -x])] })
        : f.match === 'atMost'
        ? at({ $gte: -x, $lte: x })
        : f.match === 'atLeast'
        ? { $or: [at({ $gte: x }), at({ $lte: -x })] }
        : { $or: [at({ $gte: lo, $lte: hi }), at({ $gte: -hi, $lte: -lo })] };
    }
  } else if (kind === 'date') {
    c = f.period
      ? at({ $period: f.period })
      : at(f.match === 'between' ? span(f.a, f.b) : { [OPS[f.match]]: f.a });
  } else if (kind === 'bool') c = at({ $in: f.vals.map((v) => BOOL[v]) });
  else c = at(f.all ? { $all: f.vals } : { $in: f.vals });
  return f.neg ? negated(c) : c;
}

/**
 * The clauses as one query: none, one, or every one held (`$and`).
 * @param {Query[]} clauses @returns {Query | null}
 */
export const query = (clauses) =>
  clauses.length === 0 ? null : clauses.length === 1 ? clauses[0] : { $and: clauses };
