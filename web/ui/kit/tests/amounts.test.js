/// <reference lib="deno.ns" />
// Words that name amounts (S12.3): the server sends the text with a place for each amount and
// the amounts as data; each is drawn as an Amt, blurred in privacy mode, and nothing is read as
// markup. Written out, they read as money() writes them.
import { equal } from './assert.js';
import { awayFrom, plainSaid, problems, refusal, said } from '../amount.js';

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

Deno.test('several problems are a bullet list, one an item, read one after the other', () => {
  const two = /** @type {any} */ (
    problems(['At most 80 characters', { text: 'At least {0}', amounts: ['5'] }])
  );
  equal(plainSaid(two), 'At most 80 characters; At least $5.00', 'a semicolon between them');
  const [list] = said(two);
  equal(list.props.className ?? list.type, 'ul');
  equal(said(two).length, 1, 'nothing after it');
  equal(problems(['One']), 'One', 'one alone as it is');
});

Deno.test('a refusal keeps its amounts with its words, or is its words alone', () => {
  equal(refusal({ message: 'The trade comes to {0}.', amounts: ['100'] }), {
    text: 'The trade comes to {0}.',
    amounts: ['100'],
  });
  equal(refusal({ message: 'A name.' }), 'A name.');
  equal(refusal({ message: 'A name.', amounts: [] }), 'A name.');
});

Deno.test('words in pieces draw each amount as one, through a tag, and read as their text', () => {
  const parts = [
    'Owed ',
    { tag: 'b', parts: [{ value: 'a', text: '$1,234.50', type: 'money', style: 'signed' }] },
    ' on ',
    { value: 'd', text: 'Oct 14, 2026', type: 'date' },
    ', ',
    { value: 'w', text: '$5', type: 'money', style: 'whole' },
  ];
  const s = { text: 'Owed +$1,234.50 on Oct 14, 2026, $5', parts, values: { a: '1234.5', w: 5 } };
  equal(drawn(s), ['Owed ', '[1234.5 signed]', ' on ', 'Oct 14, 2026', ', ', '[5 whole]']);
  equal(plainSaid(s), 'Owed $1,234.50 on Oct 14, 2026, $5');
  // A refusal keeps its pieces only when one of them is an amount, a tag's among them.
  equal(refusal({ message: s.text, parts, values: s.values }), s);
  const plain = [{ tag: 'b', parts: ['Must be ', { value: 'n', text: '3', type: 'number' }] }];
  equal(refusal({ message: 'Must be 3', parts: plain, values: { n: 3 } }), 'Must be 3');
});

Deno.test('words in pieces said away from their field take its label as their subject', () => {
  const amount = { value: 'a', text: '$5.00', type: 'money' };
  const m = {
    text: 'Value must be over $5.00',
    parts: [{ tag: 'subject', parts: ['Value'] }, ' must be over ', amount],
    values: { a: 5 },
  };
  const got = /** @type {any} */ (awayFrom({ field: 'inputs.goalAmount', message: m }));
  equal(got.text, 'Goal amount must be over $5.00');
  equal(got.parts, [{ tag: 'subject', parts: ['Goal amount'] }, ' must be over ', amount]);
});

Deno.test("a list's entries are drawn one by one, each amount as one, joined as words", () => {
  // S12.3, S17.3.11: a `{l, list}` value carries each entry in its own pieces.
  const entry = (/** @type {string} */ year, /** @type {string} */ move) => ({
    code: 'said-year-move',
    values: { year, move },
    parts: [
      { value: 'year', text: year },
      ' by ',
      { value: 'move', text: `+$${move}`, type: 'money', style: 'signed' },
    ],
  });
  const moves = [entry('2024', '5'), entry('2025', '7'), entry('2026', '9')];
  const parts = ['Of ', { value: 'moves', text: '…', type: 'list' }];
  const s = { text: 'Of …', parts, values: { moves } };
  equal(drawn(s), [
    'Of ',
    '2024',
    ' by ',
    '[5 signed]',
    ', ',
    '2025',
    ' by ',
    '[7 signed]',
    ' and ',
    '2026',
    ' by ',
    '[9 signed]',
  ]);
  const semi = {
    ...s,
    parts: ['Of ', { value: 'moves', text: '…', type: 'list', style: 'semicolon' }],
  };
  equal(drawn(semi).filter((x) => x === '; ').length, 2, 'semicolons between them');
  equal(refusal({ message: s.text, parts, values: s.values }), s, 'a list is drawn from its parts');
});
