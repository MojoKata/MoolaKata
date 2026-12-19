/// <reference lib="deno.ns" />
// A grid's own filters (S12.20.17): the kit's rules on the cases the server's rules are checked
// on too (kit/grid/filter-cases.json), whether a filter is complete, its words and its condition.
import {
  blankFilter,
  complete,
  condition,
  matches,
  periodRange,
  readNumber,
  words,
} from '../kit/grid/filter.js';
import { equal } from '../kit/tests/assert.js';
import CASES_READ from '../kit/grid/filter-cases.json' with { type: 'json' };

/** @type {{ why: string, kind: import('../kit/grid/filter.js').FilterKind, filter: any, value: any, today: string, expect: boolean }[]} */
const CASES = /** @type {any} */ (CASES_READ);

/** A case's filter, whole. @param {any} c */
const filterOf = (c) => ({ ...blankFilter(c.kind), ...c.filter, on: true });

for (const c of CASES) {
  Deno.test(`${c.kind}: ${c.why}`, () => {
    equal(matches(c.kind, filterOf(c), c.value, c.today), c.expect, c.why);
  });
}

Deno.test('a filter is complete only once all it asks is given (S12.20.17.1)', () => {
  const f = (/** @type {any} */ kind, /** @type {any} */ x) => ({ ...blankFilter(kind), ...x });
  equal(complete('text', f('text', {})), false);
  equal(complete('text', f('text', { a: 'x' })), true);
  equal(complete('amount', f('amount', { a: '1.' })), true);
  equal(complete('amount', f('amount', { a: 'x' })), false, 'a value that does not read');
  equal(complete('amount', f('amount', { a: '5', match: 'between' })), false, 'one end');
  equal(complete('amount', f('amount', { a: '5', b: '9', match: 'between' })), true);
  equal(complete('date', f('date', { a: '2026-10' })), false, 'a day in part');
  equal(complete('date', f('date', { period: 'thisMonth' })), true);
  equal(complete('choice', f('choice', {})), false);
  equal(complete('choice', f('choice', { vals: ['a'] })), true);
});

Deno.test('a filter in words, for its funnel', () => {
  const f = { ...blankFilter('amount'), a: '100', match: 'atLeast', either: true };
  equal(words('Amount', f), 'Amount: at least 100, either sign');
  equal(words('Amount', { ...f, neg: true }), 'Amount: not at least 100, either sign');
  equal(words('Payee', blankFilter('text')), 'Payee: no value');
  equal(words('Date', { ...blankFilter('date'), period: 'last30Days' }), 'Date: last 30 days');
  equal(
    words('Account', { ...blankFilter('choice'), vals: ['a1', 'a2'] }, (v) => `#${v}`),
    'Account: #a1, #a2',
  );
});

Deno.test('a filter as the server is sent it (S13.8.5.3)', () => {
  equal(
    condition('amount', 'amount', {
      ...blankFilter('amount'),
      a: '5',
      b: '9',
      match: 'between',
      either: true,
    }),
    {
      field: 'amount',
      match: 'between',
      values: ['5', '9'],
      negate: false,
      eitherSign: true,
    },
  );
  equal(condition('date', 'date', { ...blankFilter('date'), period: 'lastMonth', neg: true }), {
    field: 'date',
    match: 'lastMonth',
    values: [],
    negate: true,
    eitherSign: false,
  });
  equal(condition('tags', 'tags', { ...blankFilter('tags'), vals: ['work'], all: true }), {
    field: 'tags',
    match: 'all',
    values: ['work'],
    negate: false,
    eitherSign: false,
  });
});

Deno.test('periods and numbers as read', () => {
  equal(periodRange('lastMonth', '2026-03-31'), ['2026-02-01', '2026-02-28']);
  equal(periodRange('last7Days', '2026-03-03'), ['2026-02-25', '2026-03-03']);
  equal(
    [readNumber('$1,200'), readNumber('-50'), readNumber('2k'), readNumber('abc')].map(String),
    [
      '1200',
      '-50',
      '2000',
      'NaN',
    ],
  );
});
