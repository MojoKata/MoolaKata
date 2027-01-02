// Durations as people type them (requirements S12.13): one or more parts, each a whole number
// and a unit, largest first, each unit at most once, at most 52 weeks. A unit is weeks (w, wk,
// wks, week, weeks), days (d, day, days), hours (h, hr, hrs, hour, hours) or minutes (m, min,
// mins, minute, minutes), in any case, singular or plural; between a number and its unit a
// space or nothing, between parts spaces, a comma, "and", or nothing: "1d", "90m", "2w 3d 4h",
// "2w3d", "2 weeks, 3 days", "1 hour and 30 minutes", "2w 3 days". The server reads them by
// the same rules (moolakata/duration.py), both held to one list of cases (duration-cases.json).

import * as msg from './words.js';
const MINUTES = /** @type {Record<string, number>} */ ({ w: 10080, d: 1440, h: 60, m: 1 });
const ORDER = 'wdhm';
// Every name a unit is typed by, as the server's NAMES (S12.13).
const NAMES = /** @type {Record<string, string>} */ ({
  w: 'w',
  wk: 'w',
  wks: 'w',
  week: 'w',
  weeks: 'w',
  d: 'd',
  day: 'd',
  days: 'd',
  h: 'h',
  hr: 'h',
  hrs: 'h',
  hour: 'h',
  hours: 'h',
  m: 'm',
  min: 'm',
  mins: 'm',
  minute: 'm',
  minutes: 'm',
});
// The longest a duration is: a pause, the one asked for, ends on its own within a year (S11.7.2).
const LONGEST = 52 * MINUTES.w;

/**
 * A duration's length in minutes, or an error worded for the field.
 * @param {string} text
 * @returns {{ minutes: number } | { error: string }}
 */
export function parseDuration(text) {
  const s = String(text ?? '').trim();
  if (!s) return { error: msg.text('duration-required') };
  // A part: a whole number, then its unit's name; between parts spaces, a comma, "and", or
  // nothing.
  const part = /(\d+)\s*([a-zA-Z]+)/y;
  const between = /\s*(?:,\s*)?(?:and(?![a-zA-Z])\s*)?/iy;
  let total = 0, last = -1, pos = 0;
  for (;;) {
    part.lastIndex = pos;
    const m = part.exec(s);
    if (!m) return { error: msg.text('duration-unread', { part: s.slice(pos).trim() }) };
    const unit = Object.hasOwn(NAMES, m[2].toLowerCase()) ? NAMES[m[2].toLowerCase()] : null;
    if (unit === null) return { error: msg.text('duration-unit-unknown', { unit: m[2] }) };
    const at = ORDER.indexOf(unit);
    if (at === last) return { error: msg.text('duration-unit-twice', { unit: m[2] }) };
    if (at < last) return { error: msg.text('duration-units-out-of-order') };
    last = at;
    total += Number(m[1]) * MINUTES[unit];
    if (part.lastIndex === s.length) break;
    between.lastIndex = part.lastIndex;
    between.exec(s);
    pos = between.lastIndex;
    // A comma or "and" with no part after it.
    if (pos === s.length) {
      return { error: msg.text('duration-unread', { part: s.slice(part.lastIndex).trim() }) };
    }
  }
  if (total <= 0) return { error: msg.text('duration-too-short', { least: 60 }) };
  const most = LONGEST * 60;
  if (!(total <= LONGEST)) return { error: msg.text('duration-too-long', { most }) };
  return { minutes: total };
}

/**
 * Minutes as a duration would be typed, largest units first: "2w 3d 4h".
 * @param {number} minutes
 */
export function formatDuration(minutes) {
  let left = Math.floor(minutes);
  const parts = [];
  for (const unit of ORDER) {
    const size = MINUTES[unit];
    if (left >= size) {
      parts.push(`${Math.floor(left / size)}${unit}`);
      left %= size;
    }
  }
  return parts.join(' ') || '0m';
}
