/// <reference lib="deno.ns" />
// The kit pages' ids (G3): one letter a page, no demo listed twice, and an id read back to the
// demo it names.
import { DEMOS, fromTag, LETTERS, tagOf } from '../pages/ids.js';
import { equal } from './assert.js';

Deno.test('each page has a letter of its own, and each its list of demos', () => {
  const letters = Object.values(LETTERS);
  equal(new Set(letters).size, letters.length);
  equal(Object.keys(DEMOS).sort(), Object.keys(LETTERS).sort());
  for (const list of Object.values(DEMOS)) {
    const named = list.filter((d) => d !== null);
    equal(new Set(named).size, named.length);
  }
});

Deno.test('an id is its page letter and its place in the list, and reads back', () => {
  equal([tagOf('grid', 'held'), tagOf('grid', 'report'), tagOf('theme', 'icons')], [
    'G1',
    'G3',
    'H2',
  ]);
  equal([tagOf('grid', 'nothing'), tagOf('nowhere', 'held')], ['', '']);
  equal([fromTag('G3'), fromTag('N1')], [
    { page: 'grid', demo: 'report' },
    { page: 'numbers', demo: 'amount' },
  ]);
  equal([fromTag('G99'), fromTag('Z1'), fromTag('grid'), fromTag('g3')], [null, null, null, null]);
});
