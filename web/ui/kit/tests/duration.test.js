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

Deno.test('a duration is at most 52 weeks', () => {
  equal(parseDuration('52w'), { minutes: 52 * 10080 });
  equal(parseDuration('52w 1m'), { error: msg.text('duration-too-long') });
  equal(parseDuration('1000000w'), { error: msg.text('duration-too-long') });
  equal(parseDuration('9'.repeat(400) + 'm'), { error: msg.text('duration-too-long') });
});

Deno.test('a duration is shown back as typed', () => {
  equal(formatDuration(2 * 10080 + 3 * 1440 + 240), '2w 3d 4h');
});
