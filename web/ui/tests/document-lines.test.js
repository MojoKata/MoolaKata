/// <reference lib="deno.ns" />
// A receipt's lines worked into what they fill (requirements S9.8.9): adding up, the parts of a
// split by lines, and a gift's cost from some of them (S7.8.9).
import { equal } from '../kit/tests/assert.js';
import { Dec } from '../kit/dec.js';
import {
  addsUp,
  followed,
  giftCost,
  leftOf,
  splitParts,
  spread,
} from '../components/document-lines.js';

/** @param {string[]} amounts */
const lines = (amounts) => amounts.map((amount, i) => ({ id: `L${i}`, amount }));
/** @param {{ categoryId: string | null, amount: Dec, lineIds: string[] }[]} parts */
const said = (parts) => parts.map((p) => [p.categoryId, String(p.amount), p.lineIds.join(',')]);
/** @param {Dec[]} xs */
const texts = (xs) => xs.map(String);

Deno.test('lines and tax add up to the amount; none without lines', () => {
  equal(addsUp([], '1.00', '1.00'), null);
  equal(addsUp(lines(['5.00', '-1.00']), '0.32', '4.32'), true);
  equal(addsUp(lines(['5.00']), null, '5.00'), true);
  equal(addsUp(lines(['5.00']), '0.40', '5.00'), false);
  equal(addsUp(lines(['5.00']), null, null), false);
});

Deno.test('a discount follows the nearest line above it that is no discount', () => {
  equal(followed(lines(['-1.00', '5.00', '-0.50', '-0.25', '2.00'])), [0, 1, 1, 1, 4]);
});

Deno.test('one line is one part, the whole of the tax on it, with the transaction sign', () => {
  equal(said(splitParts(lines(['9.00']), ['Food'], '0.72', '-9.72')), [['Food', '-9.72', 'L0']]);
});

Deno.test('lines of one category are one part, in the order of their first line', () => {
  const got = splitParts(lines(['1.00', '2.00', '3.00', '4.00']), ['A', 'B', 'A', 'B'], '0', '-10');
  equal(said(got), [['A', '-4.00', 'L0,L2'], ['B', '-6.00', 'L1,L3']]);
  const one = splitParts(lines(['1.00', '2.00']), ['A', 'A'], '0.30', '-3.30');
  equal(said(one), [['A', '-3.30', 'L0,L1']]);
});

Deno.test("a discount takes its line's category, whatever was chosen for it", () => {
  const got = splitParts(lines(['10.00', '-2.00', '5.00']), ['A', 'B', 'B'], '0', '-13.00');
  equal(said(got), [['A', '-8.00', 'L0,L1'], ['B', '-5.00', 'L2']]);
  // A discount with nothing above it keeps its own.
  const first = splitParts(lines(['-1.00', '5.00']), ['A', 'B'], '0', '-4.00');
  equal(said(first), [['A', '1.00', 'L0'], ['B', '-5.00', 'L1']]);
});

Deno.test('no tax leaves the parts as their lines', () => {
  equal(said(splitParts(lines(['1.25', '3.75']), ['A', 'B'], null, '-5.00')), [
    ['A', '-1.25', 'L0'],
    ['B', '-3.75', 'L1'],
  ]);
});

Deno.test('the cent left over by rounding goes to the largest part, the first of equals', () => {
  equal(texts(spread([Dec.parse('1'), Dec.parse('1'), Dec.parse('1')], Dec.parse('0.10'))), [
    '0.04',
    '0.03',
    '0.03',
  ]);
  equal(texts(spread([Dec.parse('1'), Dec.parse('2')], Dec.parse('0.10'))), ['0.03', '0.07']);
  equal(texts(spread([Dec.parse('5'), Dec.parse('-5')], Dec.parse('0.10'))), ['0.10', '0.00']);
  equal(spread([], Dec.parse('1')), []);
  // Parts always add up to the transaction.
  const got = splitParts(lines(['3.33', '3.33', '3.34']), ['A', 'B', 'C'], '0.81', '-10.81');
  equal(said(got), [['A', '-3.60', 'L0'], ['B', '-3.60', 'L1'], ['C', '-3.61', 'L2']]);
});

Deno.test("a refund's parts are money in", () => {
  equal(said(splitParts(lines(['4.00', '6.00']), ['A', 'B'], '0.80', '10.80')), [
    ['A', '4.32', 'L0'],
    ['B', '6.48', 'L1'],
  ]);
});

Deno.test("a gift's cost: its lines, a quantity's share, its discount and its tax", () => {
  const all = [
    { id: 'set', amount: '24.99' },
    { id: 'coupon', amount: '-5.00' },
    { id: 'brushes', amount: '14.98', quantity: '2' },
    { id: 'book', amount: '6.99' },
  ];
  // Lines 41.96, tax 3.04: the set, its coupon and one brush set.
  const got = giftCost(all, new Map([['set', '1'], ['brushes', '1']]), '3.04');
  equal([String(got.lines), String(got.tax), String(got.cost)], ['27.48', '1.99', '29.47']);
  const none = giftCost(all, new Map(), '3.04');
  equal(String(none.cost), '0.00');
  const free = giftCost([{ id: 'x', amount: '0' }], new Map([['x', '1']]), '1.00');
  equal(String(free.tax), '0.00');
});

Deno.test("what is left of a line: less other gifts', plus this gift's own", () => {
  equal(String(leftOf({ quantity: '3', given: '2' }, '1')), '2');
  equal(String(leftOf({ quantity: '3', given: '3' }, null)), '0');
});
