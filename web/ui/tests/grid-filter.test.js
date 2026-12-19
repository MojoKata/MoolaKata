/// <reference lib="deno.ns" />
// A grid's own filters (S12.20.17): the kit's rules on the cases the server's rules are checked
// on too (kit/grid/filter-cases.json), whether a filter is complete, its words and its query.
import {
  blankFilter,
  clause,
  complete,
  matches,
  periodRange,
  query,
  readNumber,
  words,
} from '../kit/grid/filter.js';
import { equal } from '../kit/tests/assert.js';
import { Dec } from '../kit/dec.js';
import CASES_READ from '../kit/grid/filter-cases.json' with { type: 'json' };

/** @type {{ why: string, kind: import('../kit/grid/filter.js').FilterKind, filter: any, value: any, today: string, query: any, expect: boolean }[]} */
const CASES = /** @type {any} */ (CASES_READ);

/** A case's filter, whole. @param {any} c */
const filterOf = (c) => ({ ...blankFilter(c.kind), ...c.filter, on: true });

// Each case's query is the one the server is checked on (S13.8.5.3).
for (const c of CASES) {
  Deno.test(`${c.kind}: ${c.why}`, () => {
    equal(matches(c.kind, filterOf(c), c.value, c.today), c.expect, c.why);
    equal(clause('v', c.kind, filterOf(c)), c.query, `${c.why}: its query`);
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
  equal(
    words('Payee', { ...blankFilter('text'), a: 'Shell', exact: true }),
    'Payee: contains Shell, exact case',
  );
  equal(words('Date', { ...blankFilter('date'), period: 'last30Days' }), 'Date: last 30 days');
  equal(
    words('Account', { ...blankFilter('choice'), vals: ['a1', 'a2'] }, (v) => `#${v}`),
    'Account: #a1, #a2',
  );
});

Deno.test('the query of no filter, of one, of several (S13.8.5.3)', () => {
  equal(query([]), null);
  const one = clause('payee', 'text', { ...blankFilter('text'), a: 'x' });
  equal(query([one]), one);
  const two = clause('date', 'date', { ...blankFilter('date'), period: 'today' });
  equal(query([one, two]), { $and: [one, two] });
});

Deno.test('an exact decimal is compared by its own number', () => {
  const f = { ...blankFilter('amount'), a: '-5', match: 'atMost', on: true };
  equal(matches('amount', f, Dec.parse('-7.00'), '2026-10-11'), true);
  equal(matches('amount', f, Dec.parse('-3.00'), '2026-10-11'), false);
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
