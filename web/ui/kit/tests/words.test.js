/// <reference lib="deno.ns" />
// A message's words (S17.3.11): the browser's formatter over a table, with the project's own
// types written as the server writes them ({a, money} in its styles, {d, date}), and the words
// in pieces, each money piece with its style, through tags, plurals and selects alike.
import { equal } from './assert.js';
import { formatter, fraction, MESSAGES } from '../words.js';

const f = formatter({
  owed: 'Owed {a, money} on {d, date}.',
  styled: 'About {a, money, whole}, {b, money, signed}, {c, money, signed-whole}.',
  held: '<b>{n, plural, one {# lot of {a, money, whole}} other {# lots of {a, money, whole}}}</b>' +
    ' {k, select, x {{c, money, signed}} other {none}}',
  round: 'Owed {a, money, round}.',
  long: 'On {d, date, long}.',
}, ['b']);

/** @param {() => unknown} fn */
const refused = (fn) => {
  try {
    fn();
  } catch (e) {
    return /** @type {Error} */ (e).name || 'Error';
  }
  return 'none';
};

Deno.test('money and dates are written in their styles, as the server writes them', () => {
  equal(f.text('owed', { a: '1234.5', d: '2026-10-14' }), 'Owed $1,234.50 on Oct 14, 2026.');
  equal(
    f.text('styled', { a: '1234.56', b: '12', c: '-7.5' }),
    'About $1,235, +$12.00, −$8.',
  );
  equal(f.known('owed') && !f.known('nope'), true);
  equal([...f.names('owed')].sort(), ['a', 'd']);
});

Deno.test('a style no type has is refused when the words are made', () => {
  equal(refused(() => f.text('round', { a: 1 })) !== 'none', true);
  equal(refused(() => f.text('long', { d: '2026-10-14' })) !== 'none', true);
});

Deno.test('the pieces carry each money value with its style, inside tags, plurals and selects', () => {
  const values = { n: 2, a: '10', k: 'x', c: '3' };
  const got = f.parts('held', values);
  equal(got.length, 3);
  const [tag, space, picked] = /** @type {any[]} */ (got);
  equal(tag.tag, 'b');
  equal(tag.parts.find((/** @type {any} */ p) => p.type === 'money').style, 'whole');
  equal(space, ' ');
  equal(picked.type === 'money' && picked.style, 'signed');
  // One lot, the plural's other case: its money whole too, the styles read once and kept.
  const one = /** @type {any[]} */ (f.parts('held', { ...values, n: 1, k: 'y' }));
  equal(one[0].parts.find((/** @type {any} */ p) => p.type === 'money').style, 'whole');
  equal(one.at(-1), ' none'); // text beside text is one piece
  equal(
    f.parts('owed', { a: '1', d: '2026-01-02' }).map((/** @type {any} */ p) =>
      typeof p === 'string' ? p : p.text
    ),
    [
      'Owed ',
      '$1.00',
      ' on ',
      'Jan 2, 2026',
      '.',
    ],
  );
});

// The project's other types, each style, as the server's words.py writes them (S17.3.11).
const typed = formatter({
  day: 'On {d, date, day}.',
  month: 'In {d, date, month}.',
  took: 'For {s, duration}.',
  typed: 'Every {s, duration, typed}.',
  longer: 'For {s, duration, long}.',
  share: '{p, percent} of it.',
  signedShare: '{p, percent, signed} of it.',
  name: '{name}',
  listed: 'Held: {l, list}.',
  semicolon: 'Held: {l, list, semicolon}.',
  spaced: 'Held: {l, list, spaced}.',
});

Deno.test('a day is written in its styles, as the server writes it', () => {
  equal(typed.text('day', { d: '2026-10-14' }), 'On Oct 14.');
  equal(typed.text('month', { d: '2026-10-14' }), 'In Oct 2026.');
});

Deno.test('a duration is said by the largest unit counting it twice, or as it is typed', () => {
  equal(
    [1, 119, 120, 7199, 7200, 172800].map((s) => typed.text('took', { s })),
    [
      'For 1 second.',
      'For 119 seconds.',
      'For 2 minutes.',
      'For 119 minutes.',
      'For 2 hours.',
      'For 2 days.',
    ],
  );
  equal(
    [90061, 10080 * 60 + 60, 59, 0].map((s) => typed.text('typed', { s })),
    ['Every 1d 1h 1m.', 'Every 1w 1m.', 'Every 0m.', 'Every 0m.'],
  );
  equal(refused(() => typed.text('longer', { s: 60 })) !== 'none', true, 'a style it has not');
  for (const s of [-1, true, NaN, Infinity, 'soon']) {
    equal(refused(() => typed.text('took', { s })) !== 'none', true, `${s} is no duration`);
  }
});

Deno.test('a fraction is a whole percent, rounded half to even on its decimal digits', () => {
  equal(
    [0.405, 0.125, 0.135, 1, -0.05, 1e-7, '0.999'].map((p) => typed.text('share', { p })),
    [
      '40% of it.',
      '12% of it.',
      '14% of it.',
      '100% of it.',
      '−5% of it.',
      '0% of it.',
      '100% of it.',
    ],
  );
  equal(refused(() => typed.text('signedShare', { p: 0.5 })) !== 'none', true, 'a style');
  for (const p of [true, Infinity, 'half']) {
    equal(refused(() => typed.text('share', { p })) !== 'none', true, `${p} is no fraction`);
  }
});

// A percent at a skeleton's places (J3), at the edges test_messages holds the server's to: a tie
// each way, a last place at 9, a whole one, a negative, one far below a place.
const placed = formatter({
  one: '{p, percent, ::.#}',
  two: '{p, percent, ::.00}',
  up: '{p, percent, ::.# rounding-mode-half-up}',
  wrong: '{p, percent, ::.#x}',
});

Deno.test("a percent takes a skeleton's places, rounded on the digits the reader sees", () => {
  const edges = ['0.1255', '0.1245', '0.99999', '0.5', '-0.0125', 1e-7, '12.345'];
  equal(
    edges.map((p) => placed.text('one', { p })),
    ['12.6%', '12.4%', '100%', '50%', '−1.2%', '0%', '1,234.5%'],
  );
  equal(
    edges.map((p) => placed.text('two', { p })),
    ['12.55%', '12.45%', '100.00%', '50.00%', '−1.25%', '0.00%', '1,234.50%'],
  );
  equal(placed.text('up', { p: '0.1245' }), '12.5%');
  equal(refused(() => placed.text('wrong', { p: 0.5 })) !== 'none', true, 'no skeleton');
});

Deno.test('a number of percent is the fraction the type takes, its digits moved, not divided', () => {
  equal(
    [6.5, '7.125', '100', 0, '-12.25', 1e-7, '0.5', 'half', null].map(fraction),
    [
      '0.065',
      '0.07125',
      '1.00',
      '0.00',
      '-0.1225',
      '0.0000000010000000000000',
      '0.005',
      'half',
      null,
    ],
  );
  equal(placed.text('one', { p: fraction('7.125') }), '7.1%');
});

Deno.test("a list's entries are said in the table's words, or from their pieces", () => {
  const l = [
    { code: 'name', values: { name: 'Ada' } },
    { code: 'name', values: { name: 'Bo' } },
    // An entry the server made, its words in pieces: a tag's words kept, a value's text.
    { parts: ['Cy ', { tag: 'b', parts: ['and'] }, ' ', { value: 'n', text: 'Di' }] },
  ];
  equal(typed.text('listed', { l }), 'Held: Ada, Bo and Cy and Di.');
  equal(typed.text('semicolon', { l }), 'Held: Ada; Bo; Cy and Di.');
  equal(typed.text('listed', { l: l.slice(0, 1) }), 'Held: Ada.');
  equal(typed.text('listed', { l: [] }), 'Held: .');
  equal(refused(() => typed.text('spaced', { l })) !== 'none', true, 'a style it has not');
});

Deno.test("the browser's own table loads", () => {
  equal(typeof MESSAGES, 'object');
});

Deno.test("the formatter's copy makes one template's words, and lists a table's codes", () => {
  const lib = /** @type {any} */ (globalThis).messages;
  equal(lib.formatTemplate('{n, plural, one {# lot} other {# lots}}', { n: 2 }), '2 lots');
  equal(lib.formatTemplate('Held'), 'Held');
  const table = lib.messages({ b: 'B {x}', a: 'A' });
  equal(table.codes().join(','), 'a,b');
  equal([...table.names('b')].join(','), 'x');
});
