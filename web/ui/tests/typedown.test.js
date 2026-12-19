/// <reference lib="deno.ns" />
// Type down (S12.1.3): the prefix's rules, the same for a picker and a menu.
import { fold, marked, searchable, seek } from '../kit/typedown.js';
import { equal } from '../kit/tests/assert.js';

const words = ['Alabama', 'Alaska', 'Café Rio', 'Colorado', 'New Hampshire', 'New York'];
const at = (/** @type {number} */ i) => words[i];

Deno.test('a prefix moves down to the first row starting with it, the current one included', () => {
  equal(seek('new', 0, words.length, at), { at: 4 });
  equal(seek('new y', 4, words.length, at), { at: 5 });
  equal(seek('ala', 1, words.length, at), { at: 1 });
  equal(seek('ala', 2, words.length, at), { at: null }, 'only down');
  equal(seek('zz', 0, words.length, at), { at: null });
});

Deno.test('case and accents are ignored', () => {
  equal(seek('CAFE', 0, words.length, at), { at: 2 });
  equal(fold('Café'), 'cafe');
});

Deno.test('a row not read yet is where the server is asked', () => {
  const held = (/** @type {number} */ i) => (i < 3 ? words[i] : undefined);
  equal(seek('new', 0, words.length, held), { ask: 3 });
  equal(seek('ala', 0, words.length, held), { at: 0 }, 'found among the rows held');
});

Deno.test('what adds to the prefix, and what it marks', () => {
  equal(searchable({ key: 'a' }), true);
  equal(searchable({ key: ' ' }), true);
  equal(searchable({ key: '-' }), true);
  equal(searchable({ key: 'ArrowDown' }), false);
  equal(searchable({ key: 'a', ctrlKey: true }), false);
  equal(marked('New York', 'new y'), 5);
  equal(marked('New York', 'newq'), 0);
  equal(marked('New York', ''), 0);
});
