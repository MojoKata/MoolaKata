/// <reference lib="deno.ns" />
// A save's questions as a series of boxes (requirements S12.15.4): each split at its question
// mark, and the buttons each box has by its place in the series.
import { buttonsOf, split } from '../questions.js';
import { equal } from './assert.js';

Deno.test('a question is what will change, then what it means', () => {
  const q = {
    recordId: 'Txn_1',
    code: 'question.filed-gains-changed',
    text: 'Change the realized gains of 2025 by +$5.00? The return may need amending',
    parts: [
      'Change the realized gains of ',
      { type: 'list', value: 'moves', text: '2025 by +$5.00' },
      ', a year whose return is filed? The return may need amending',
    ],
    answers: [],
  };
  equal(split(q), [
    [q.parts[0], q.parts[1], ', a year whose return is filed?'],
    ['The return may need amending'],
  ]);
  equal(split({ ...q, parts: [], text: 'Delete it? It goes' }), [['Delete it?'], ['It goes']]);
  equal(split({ ...q, parts: ['No mark'] }), [['No mark'], []]);
});

Deno.test('each box has Back after an earlier one, and Confirm only on the last', () => {
  equal(buttonsOf(0, 1), { back: false, go: 'Confirm' }, 'a single question');
  equal(buttonsOf(0, 3), { back: false, go: 'Next' }, 'the first');
  equal(buttonsOf(1, 3), { back: true, go: 'Next' }, 'one between');
  equal(buttonsOf(2, 3), { back: true, go: 'Confirm' }, 'the last');
});
