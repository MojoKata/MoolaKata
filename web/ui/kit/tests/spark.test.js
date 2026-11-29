/// <reference lib="deno.ns" />
// The Watchlist's sparklines (S12.2.12): the oldest price at the left, the highest at the top,
// a flat line in the middle, nothing for fewer than two prices; green ending up, red down.
import { equal } from './assert.js';
import { Spark, sparkPoints } from '../spark.js';
import { Dec } from '../dec.js';

Deno.test('the line spans the box, its highest price at the top a pixel in', () => {
  equal(sparkPoints(['10', '20', '15'], 80, 24), '0,23 40,1 80,12');
});

Deno.test("the API's exact numbers are drawn as the numbers they are", () => {
  equal(sparkPoints([Dec.of('10'), Dec.of('20'), Dec.of('15')], 80, 24), '0,23 40,1 80,12');
  equal(stroke(Spark({ values: [Dec.of('2'), Dec.of('1.5')], label: 'AAPL' })), 'var(--deny)');
});

Deno.test('a flat line sits in the middle', () => {
  equal(sparkPoints([5, 5, 5], 80, 24), '0,12 40,12 80,12');
});

Deno.test('fewer than two prices, or none a number, draw nothing', () => {
  equal(sparkPoints([], 80, 24), '');
  equal(sparkPoints(['12.5'], 80, 24), '');
  equal(sparkPoints(['x', 'NaN', 'Infinity'], 80, 24), '');
  equal(sparkPoints(['1', 'x', '3'], 80, 24), '0,23 80,1');
});

Deno.test('points are rounded to the hundredth', () => {
  equal(sparkPoints([1, 2, 4, 3], 80, 24), '0,23 26.67,15.67 53.33,1 80,8.33');
});

/** @param {any} vnode */
const stroke = (vnode) => vnode.props.children.props.stroke;

Deno.test('a line ending at or above its start is green, below it red', () => {
  equal(stroke(Spark({ values: ['1', '2'], label: 'AAPL' })), 'var(--ok)');
  equal(stroke(Spark({ values: ['2', '2'], label: 'AAPL' })), 'var(--ok)');
  equal(stroke(Spark({ values: ['2', '1'], label: 'AAPL' })), 'var(--deny)');
  equal(Spark({ values: ['2', '1'], label: 'AAPL' }).props['aria-label'], 'AAPL');
});

Deno.test('with no line, a dash', () => {
  equal(Spark({ values: ['2'], label: 'AAPL' }).props.class, 'dim');
});
