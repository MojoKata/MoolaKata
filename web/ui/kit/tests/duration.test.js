/// <reference lib="deno.ns" />
// Durations as people type them (requirements S12.13).
import { formatDuration, parseDuration } from '../duration.js';
import { equal, truthy } from './assert.js';
import * as msg from '../words.js';

Deno.test('one grammar, largest unit first, each at most once', () => {
  equal(parseDuration('2w 3d 4h'), { minutes: 2 * 10080 + 3 * 1440 + 240 });
  equal(parseDuration('2w3d'), { minutes: 2 * 10080 + 3 * 1440 });
  equal(parseDuration('90m'), { minutes: 90 });
  truthy('error' in parseDuration('3d 2w'), 'smaller unit first is refused');
  truthy('error' in parseDuration('1d 1d'), 'a unit twice is refused');
  equal(parseDuration(''), { error: msg.text('duration-required') }, 'nothing is refused');
});

Deno.test('a duration is at most 52 weeks, and at least a minute', () => {
  const tooLong = { error: msg.text('duration-too-long', { most: 52 * 10080 * 60 }) };
  equal(parseDuration('52w'), { minutes: 52 * 10080 });
  equal(parseDuration('52w 1m'), tooLong);
  equal(parseDuration('1000000w'), tooLong);
  equal(parseDuration('9'.repeat(400) + 'm'), tooLong);
  equal(parseDuration('0d 0m'), { error: msg.text('duration-too-short', { least: 60 }) });
  // The bounds are said as they are typed (S12.13).
  equal(tooLong.error, 'Duration must be at most 52w');
  equal(msg.text('duration-too-short', { least: 60 }), 'Duration must be at least 1m');
});

Deno.test('a duration is shown back as typed', () => {
  equal(formatDuration(2 * 10080 + 3 * 1440 + 240), '2w 3d 4h');
});
