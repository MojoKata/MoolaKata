/// <reference lib="deno.ns" />
// A message's words (S17.3.11): the browser's formatter over a table, with the project's own
// types written as the server writes them ({a, money} in its styles, {d, date}), and the words
// in pieces, each money piece with its style, through tags, plurals and selects alike.
import { equal } from './assert.js';
import { formatter, MESSAGES } from '../words.js';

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
