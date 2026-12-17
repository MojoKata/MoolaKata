/// <reference lib="deno.ns" />
// Where a field's popup goes (S17.3.10.7).
import { equal } from './assert.js';
import { placeFloat } from '../float.js';

const view = { width: 1000, height: 800 };
const size = { width: 272, height: 300 };

Deno.test('a popup goes under its field, at its start', () => {
  equal(placeFloat({ left: 100, top: 200, bottom: 230 }, size, view), { left: 100, top: 234 });
});

Deno.test('above its field where the window has no room below and has above', () => {
  equal(placeFloat({ left: 100, top: 600, bottom: 630 }, size, view), { left: 100, top: 296 });
  // Room neither below nor above: under it, as the window scrolls.
  equal(placeFloat({ left: 100, top: 200, bottom: 600 }, size, view), { left: 100, top: 604 });
  // Just fitting below stays below.
  equal(placeFloat({ left: 100, top: 466, bottom: 496 }, size, view), { left: 100, top: 500 });
});

Deno.test('moved in to stay in the window, never past its start', () => {
  equal(placeFloat({ left: 900, top: 200, bottom: 230 }, size, view).left, 728);
  equal(placeFloat({ left: -20, top: 200, bottom: 230 }, size, view).left, 0);
  equal(placeFloat({ left: 0, top: 0, bottom: 10 }, { width: 1200, height: 10 }, view).left, 0);
});
