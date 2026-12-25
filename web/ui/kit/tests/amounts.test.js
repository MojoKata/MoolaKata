/// <reference lib="deno.ns" />
// Words that name amounts (S12.3): the server sends the text with a place for each amount and
// the amounts as data; each is drawn as an Amt, blurred in privacy mode, and nothing is read as
// markup. Written out, they read as money() writes them.
import { equal } from './assert.js';
import { plainSaid, problems, refusal, said } from '../amount.js';

/** What said drew: words as they are, an amount as [v signed cents]. @param {any} s */
const drawn = (s) =>
  said(s).map((x) =>
    typeof x === 'string'
      ? x
      : `[${x.props.v}${x.props.signed ? ' signed' : ''}${x.props.cents ? '' : ' whole'}]`
  );

Deno.test('each place in the words is its amount, drawn', () => {
  const s = { text: 'Owed {0}, {1:+} since; {2:0} a year', amounts: ['1234.5', '-12', 300] };
  equal(drawn(s), [
    'Owed ',
    '[1234.5]',
    ', ',
    '[-12 signed]',
    ' since; ',
    '[300 whole]',
    ' a year',
  ]);
  equal(plainSaid(s), 'Owed $1,234.50, −$12.00 since; $300 a year');
});

Deno.test("a brace of the words' own is doubled, and read back as one", () => {
  const s = { text: 'Paid {{rent}} {0}', amounts: ['5'] };
  equal(drawn(s), ['Paid ', '{', 'rent', '}', ' ', '[5]']);
  equal(plainSaid(s), 'Paid {rent} $5.00');
});

Deno.test('words with no amounts are shown as they are, braces and all', () => {
  equal(drawn({ text: 'Q1 {0} paid', amounts: [] }), ['Q1 {0} paid']);
  equal(drawn('as {it} is'), ['as {it} is']);
  equal(drawn(null), []);
  equal(plainSaid('as it is'), 'as it is');
  equal(plainSaid(undefined), '');
});

Deno.test('several problems are a bullet list, one an item, then what follows it', () => {
  const two = /** @type {any} */ (
    problems(['At most 80 characters.', { text: 'At least {0}.', amounts: ['5'] }])
  );
  equal(plainSaid(two), 'At most 80 characters. At least $5.00.');
  const [list] = said(two);
  equal(list.props.className ?? list.type, 'ul');
  equal(said(two).length, 1, 'nothing after it');
  equal(said({ ...two, after: '[name]' })[1], '[name]', 'a label after the list');
  equal(plainSaid({ ...two, after: '[name]' }), 'At most 80 characters. At least $5.00. [name]');
  equal(problems(['One.']), 'One.', 'one alone as it is');
});

Deno.test('a refusal keeps its amounts with its words, or is its words alone', () => {
  equal(refusal({ message: 'The trade comes to {0}.', amounts: ['100'] }), {
    text: 'The trade comes to {0}.',
    amounts: ['100'],
  });
  equal(refusal({ message: 'A name.' }), 'A name.');
  equal(refusal({ message: 'A name.', amounts: [] }), 'A name.');
});
