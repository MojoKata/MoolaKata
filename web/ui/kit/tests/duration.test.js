/// <reference lib="deno.ns" />
// Durations as people type them (requirements S12.13), held to the cases the server's reader is
// held to too (duration-cases.json).
import { formatDuration, parseDuration } from '../duration.js';
import CASES from '../duration-cases.json' with { type: 'json' };
import { equal } from './assert.js';
import * as msg from '../words.js';

Deno.test('each case reads to its minutes, or is refused by its code and values', () => {
  for (const c of CASES.read) {
    const want = 'minutes' in c
      ? { minutes: c.minutes }
      : { error: msg.text(/** @type {string} */ (c.code), c.values) };
    equal(parseDuration(c.text), want, JSON.stringify(c.text));
  }
});

Deno.test('thousands of digits are too long, never an overflow', () => {
  equal(parseDuration('9'.repeat(5000) + 'm'), {
    error: msg.text('duration-too-long', { most: 52 * 10080 * 60 }),
  });
});

Deno.test('a bound is said in words (S12.13)', () => {
  equal(
    msg.text('duration-too-long', { most: 52 * 10080 * 60 }),
    'Duration must be at most 52 weeks',
  );
  equal(msg.text('duration-too-short', { least: 60 }), 'Duration must be at least 1 minute');
});

Deno.test('a duration is shown back as typed', () => {
  equal(formatDuration(2 * 10080 + 3 * 1440 + 240), '2w 3d 4h');
});
