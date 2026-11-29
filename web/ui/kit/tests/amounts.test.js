/// <reference lib="deno.ns" />
// Privacy mode (S12.3) blurs what is drawn as an amount: a sentence's dollar figures, each its
// own `.amt`, the words between them as they were.
import { equal } from './assert.js';
import { withAmounts } from '../amount.js';

/** What withAmounts drew: words as they are, an amount as [amt]. @param {string} s */
const drawn = (s) =>
  withAmounts(s).map((x) => typeof x === 'string' ? x : `[${x.props.class}:${x.props.children}]`);

Deno.test('each dollar figure in a sentence is drawn as an amount', () => {
  equal(drawn('Owed $1,234.50, due −$12 later; +$5 back'), [
    'Owed ',
    '[amt:$1,234.50]',
    ', due ',
    '[amt:−$12]',
    ' later; ',
    '[amt:+$5]',
    ' back',
  ]);
  equal(drawn('$0'), ['[amt:$0]']);
});

Deno.test('a sentence with no figure, or none at all, is left as it is', () => {
  equal(drawn('Q1 paid in full'), ['Q1 paid in full']);
  equal(drawn('a $ sign alone'), ['a $ sign alone']);
  equal(drawn(''), []);
  equal(withAmounts(null), []);
  equal(withAmounts(undefined), []);
  // What is already drawn, or a number, is kept as it is.
  const part = { type: 'b', props: {} };
  equal(withAmounts(/** @type {any} */ (part)), [part]);
  equal(withAmounts(/** @type {any} */ (12)), [12]);
});
