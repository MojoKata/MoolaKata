/// <reference lib="deno.ns" />
// The kinds of value a field takes (requirements S12.18, R3.11): the characters each takes, a
// paste cleaned or refused whole, and the check made when the field is left and at Save.
import {
  accepts,
  check,
  cleanPaste,
  kindOf,
  KINDS,
  readText,
  says,
  URL_MOST,
  webAddress,
} from '../kinds.js';
import { equal, truthy } from './assert.js';
import * as msg from '../words.js';

const money = KINDS.money, count = KINDS.count, none = {}, neg = { negative: true };

Deno.test('each kind takes its own characters, and says which', () => {
  const at = (/** @type {string} */ kind, /** @type {string} */ t, b = none) =>
    accepts(kindOf(kind), b, t);
  equal(['12', '.', '1.5'].map((t) => at('money', t)), [true, true, true]);
  equal(['a', '$', ',', ' ', '-', '%', 'e'].map((t) => at('money', t)), [
    false,
    false,
    false,
    false,
    false,
    false,
    false,
  ]);
  equal(at('money', '-', neg), true, 'a minus where a negative is taken');
  equal(['5.875%', '5'].map((t) => at('percent', t)), [true, true]);
  equal(['1', '.', '-'].map((t) => at('count', t)), [true, false, false]);
  equal(['2w 3d', '4H', '90m'].map((t) => at('duration', t)), [true, true, true]);
  equal(['1 hour', '2 weeks, 3 days and 4h'].map((t) => at('duration', t)), [true, true]);
  equal(['1.5', '-', '%'].map((t) => at('duration', t)), [false, false, false]);
  equal(['https://x.com/a?b=1', ' ', 'a b'].map((t) => at('url', t)), [true, false, false]);
  equal(['anything at all, $1 -2%'].map((t) => at('text', t)), [true]);
  equal(at('nonsense-kind', '¿?'), true, 'an unknown kind takes anything');
  equal(says(money, none), msg.text('value-chars-not-allowed', { allowed: 'digits and .' }));
  equal(says(money, neg), msg.text('value-chars-not-allowed', { allowed: 'digits, . and -' }));
  equal(says(count, none), msg.text('value-chars-not-allowed', { allowed: 'digits' }));
  equal(says(count, neg), msg.text('value-chars-not-allowed', { allowed: 'digits and -' }));
  equal(
    says(KINDS.percent, none),
    msg.text('value-chars-not-allowed', { allowed: 'digits, . and %' }),
  );
  equal(
    says(KINDS.duration, none),
    msg.text('value-chars-not-allowed', { allowed: 'digits, letters, commas and spaces' }),
  );
  equal(says(KINDS.url, none), msg.text('chars-no-spaces'));
  equal(says(KINDS.text, none), '');
});

Deno.test('a paste is cleaned, then taken whole or refused whole', () => {
  equal(cleanPaste(money, none, ' $1,234.50 '), '1234.50');
  equal(cleanPaste(money, none, '1 234.50'), '1234.50', 'a non-breaking space');
  equal(cleanPaste(money, neg, '−12.00'), '-12.00', 'a typographic minus');
  equal(cleanPaste(money, neg, '(12.00)'), '-12.00', 'parentheses where negatives are taken');
  equal(cleanPaste(money, none, '(12.00)'), null, 'and refused where they are not');
  equal(cleanPaste(money, none, '-12.00'), null);
  equal(cleanPaste(money, none, '12 USD'), null, 'never taken in part');
  equal(cleanPaste(money, none, '1.234,56'), null, 'a decimal comma is not a thousands comma');
  equal(cleanPaste(count, none, '1,284'), '1284');
  equal(cleanPaste(money, none, '12,34'), null, 'commas only where they group thousands');
  equal(cleanPaste(KINDS.duration, none, ' 2w 3d '), '2w 3d', 'spaces kept inside a duration');
  equal(cleanPaste(KINDS.url, none, ' https://x.com/item \n'), 'https://x.com/item');
  equal(cleanPaste(KINDS.url, none, 'https://x.com/a b'), null);
  equal(cleanPaste(KINDS.text, none, '  as typed  '), 'as typed');
});

Deno.test('the whole value is checked: its form, then its bounds; a blank never', () => {
  const at = (/** @type {string} */ kind, /** @type {string} */ t, b = none) =>
    check(kindOf(kind), b, t);
  equal(['', '  '].map((t) => at('money', t, { min: 1 })), [null, null]);
  equal(['0', '12', '12.5', '12.50', '12.'].map((t) => at('money', t)), [
    null,
    null,
    null,
    null,
    null,
  ]);
  equal(at('money', '12.505'), msg.text('places-too-many', { n: 2 }));
  equal(at('money', '1.2.3'), msg.text('amount-unread'));
  equal(at('money', '.5'), msg.text('amount-unread'));
  equal(
    at('money', '-5'),
    msg.text('value-below-min', { min: 0 }),
    'a negative where none is taken',
  );
  equal(at('money', '-5', neg), null);
  equal(at('quantity', '0.00001'), null, 'a quantity takes any places');
  equal(at('quantity', '1..2'), msg.text('number-unread'));
  equal(['5.875%', '5', '5.'].map((t) => at('percent', t)), [null, null, null]);
  equal(['%5', '5%%', '5.8.7'].map((t) => at('percent', t)), [
    msg.text('percent-unread'),
    msg.text('percent-unread'),
    msg.text('percent-unread'),
  ]);
  equal(at('percent', '41%', { max: 40 }), msg.text('value-above-max', { max: 40 }));
  equal(['1', '0042'].map((t) => at('count', t)), [null, null]);
  equal(at('count', '1.5'), msg.text('whole-unread'));
  equal(at('duration', '2w 3d'), null);
  equal(at('duration', '2 weeks, 3 days'), null);
  truthy(at('duration', '3d 2w'), 'a duration read as S12.13 says');
  truthy(at('duration', 'd'));
  equal(at('text', 'anything'), null);
});

Deno.test('bounds are exact, and say themselves as the field shows them', () => {
  const fmt = (/** @type {any} */ n) => `$${Number(n).toFixed(2)}`;
  equal(check(money, { min: 10, max: 1250 }, '10', fmt), null);
  equal(check(money, { min: 10, max: 1250 }, '1250.00', fmt), null);
  equal(
    check(money, { min: 10, max: 1250 }, '9.99', fmt),
    msg.text('value-below-min', { min: '$10.00' }),
  );
  equal(
    check(money, { min: 10, max: 1250 }, '1250.01', fmt),
    msg.text('value-above-max', { max: '$1250.00' }),
  );
  equal(check(money, { min: '0.01' }, '0', fmt), msg.text('value-below-min', { min: '$0.01' }));
  equal(check(count, { min: 1, max: 2 }, '0'), msg.text('value-below-min', { min: 1 }));
  equal(check(count, { min: 1, max: 2 }, '3'), msg.text('value-above-max', { max: 2 }));
  equal(
    check(money, { min: -5, negative: true }, '-5.01'),
    msg.text('value-below-min', { min: -5 }),
  );
  // Bounds with no button: a value it must be more than, and a most.
  equal(check(money, { above: 0 }, '0', fmt), msg.text('value-not-above', { above: '$0.00' }));
  equal(check(money, { above: 0 }, '0.01', fmt), null);
  equal(check(KINDS.percent, { atMost: 40 }, '40%'), null);
  equal(check(KINDS.percent, { atMost: 40 }, '40.001%'), msg.text('value-above-max', { max: 40 }));
  equal(check(money, { max: 10, atMost: 5 }, '7'), null, 'a max, when given, is the most');
  equal(
    check(money, { min: 10 }, '9.995', fmt),
    `${msg.text('places-too-many', { n: 2 })}; ${msg.text('value-below-min', { min: '$10.00' })}`,
    'every problem a value has: too many places, and below its least (R3.11)',
  );
  equal(check(money, { min: 10 }, '1.2.3', fmt), msg.text('amount-unread'));
  equal(
    check(KINDS.quantity, { max: '0.3' }, '0.30000000000000001'),
    msg.text('value-above-max', { max: 0.3 }),
    'compared as exact decimals, never floats',
  );
});

Deno.test('a duration is bounded by durations, by its length however it is typed', () => {
  const span = KINDS.duration;
  const b = { min: '1h', max: '1w' };
  equal(['1h', '60m', '1w', '6d 24h', '7d'].map((t) => check(span, b, t)), [
    null,
    null,
    null,
    null,
    null,
  ]);
  equal(check(span, b, '1 hour'), null, 'however it is typed');
  // Said in words, as the server's settings refuse them (S12.13).
  equal(check(span, b, '59m'), msg.text('setting-duration-too-small', { least: 3600 }));
  equal(check(span, b, '1w 1m'), msg.text('setting-duration-too-large', { most: 604800 }));
  equal(check(span, b, '59m'), 'Value must be at least 1 hour');
  equal(check(span, b, '8x'), msg.text('duration-unit-unknown', { unit: 'x' }), 'its form first');
  equal(
    check(span, { atMost: '2d' }, '49h'),
    msg.text('setting-duration-too-large', { most: 172800 }),
  );
  equal(check(span, b, ''), null, 'a blank is refused at Save, never marked');
});

Deno.test('a web address is http or https with a host, up to 2,000 characters', () => {
  const ok = 'https://example.com/item';
  equal([ok, 'http://shop.lan', 'HTTPS://X.COM'].map(webAddress), [null, null, null]);
  const refused = msg.text('link-invalid');
  equal(
    ['example.com/item', 'javascript:alert(1)', 'ftp://x.com', 'https://', 'mailto:a@b.c'].map(
      webAddress,
    ),
    [refused, refused, refused, refused, refused],
  );
  const long = 'https://x.com/' + 'a'.repeat(URL_MOST - 14);
  equal(long.length, URL_MOST);
  equal(webAddress(long), null);
  equal(webAddress(long + 'a'), msg.text('link-too-long', { most: 2000 }));
  equal(webAddress('https://[::1'), refused, 'one the URL parser refuses');
});

Deno.test('a value read shows as its kind shows it, a blank as a dash (S12.18.6)', () => {
  equal(
    [
      readText('money', '1234.5'),
      readText('money', '-12'),
      readText('quantity', '1234.5678'),
      readText('count', '12000'),
      readText('percent', '5.875'),
      readText('percent', '5.875%'),
      readText('date', '2026-10-12'),
      readText('duration', '1d 4h'),
      readText('url', 'https://example.com'),
      readText('text', '  Whole Foods  '),
    ],
    [
      '$1,234.50',
      '−$12.00',
      '1,234.5678',
      '12,000',
      '5.875%',
      '5.875%',
      'Oct 12, 2026',
      '1d 4h',
      'https://example.com',
      'Whole Foods',
    ],
  );
  equal([null, undefined, '', '  '].map((v) => readText('money', v)), ['—', '—', '—', '—']);
  // What doesn't read as its kind is shown as it is, never misread.
  equal(readText('money', '12abc'), '12abc');
  equal(readText('date', '2026-10'), '2026-10');
  // A field's own format reads a number as it shows it.
  equal(readText('quantity', '0.5', (/** @type {any} */ n) => `${n} BTC`), '0.5 BTC');
});

Deno.test('a date is checked by today where its field is: its words and its bounds', () => {
  const d = KINDS.date;
  const now = '2026-01-31';
  equal([check(d, {}, 'tomorrow', String, now), check(d, {}, 'yesterday', String, now)], [
    null,
    null,
  ]);
  equal(
    check(d, { min: '2026-02-01' }, 'today', String, now),
    msg.text('date-before-min', { min: '2026-02-01' }),
  );
  equal(check(d, { min: '2026-02-01' }, 'tomorrow', String, now), null);
  equal(
    check(d, { max: '2026-01-30' }, 'today', String, now),
    msg.text('date-after-max', { max: '2026-01-30' }),
  );
  equal(d.read('today', now), null);
  equal(d.read('oct 45', now), msg.text('date-unread'));
});
