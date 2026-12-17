/// <reference lib="deno.ns" />
// The data grid's parts that draw nothing (#680): where a key moves the active cell, and the
// rows fetched a block at a time as they come into view.
import { editKey, move, nextEditable } from '../grid/keys.js';
import { heldRows, PagedRows } from '../grid/source.js';
import {
  headState,
  isTicked,
  NONE,
  tick,
  tickAll,
  tickedCount,
  tickMany,
} from '../grid/selection.js';
import { dropPlace, moveItem } from '../grid/order.js';
import { equal } from './assert.js';

const size = { rows: 100, cols: 5, page: 10 };

Deno.test('the arrows move one cell and stop at the edges; up from the first row is the header', () => {
  equal(
    [
      move({ key: 'ArrowDown' }, { row: 3, col: 2 }, size),
      move({ key: 'ArrowUp' }, { row: 0, col: 2 }, size),
      move({ key: 'ArrowUp' }, { row: -1, col: 2 }, size),
      move({ key: 'ArrowDown' }, { row: 99, col: 2 }, size),
      move({ key: 'ArrowLeft' }, { row: 3, col: 0 }, size),
      move({ key: 'ArrowRight' }, { row: 3, col: 4 }, size),
      move({ key: 'ArrowRight' }, { row: 3, col: 1 }, size),
    ],
    [
      { row: 4, col: 2 },
      { row: -1, col: 2 },
      { row: -1, col: 2 },
      { row: 99, col: 2 },
      { row: 3, col: 0 },
      { row: 3, col: 4 },
      { row: 3, col: 2 },
    ],
  );
});

Deno.test('Home and End go along the row; with Ctrl or Cmd, to the first or last row', () => {
  equal(
    [
      move({ key: 'Home' }, { row: 7, col: 3 }, size),
      move({ key: 'End' }, { row: 7, col: 1 }, size),
      move({ key: 'Home', ctrlKey: true }, { row: 7, col: 3 }, size),
      move({ key: 'End', metaKey: true }, { row: 7, col: 1 }, size),
    ],
    [{ row: 7, col: 0 }, { row: 7, col: 4 }, { row: 0, col: 0 }, { row: 99, col: 4 }],
  );
});

Deno.test('Page Up and Page Down go a screenful, stopping at the first and last row', () => {
  equal(
    [
      move({ key: 'PageDown' }, { row: 3, col: 0 }, size),
      move({ key: 'PageDown' }, { row: 95, col: 0 }, size),
      move({ key: 'PageDown' }, { row: -1, col: 0 }, size),
      move({ key: 'PageUp' }, { row: 25, col: 0 }, size),
      move({ key: 'PageUp' }, { row: 4, col: 0 }, size),
      move({ key: 'PageUp' }, { row: -1, col: 0 }, size),
    ],
    [
      { row: 13, col: 0 },
      { row: 99, col: 0 },
      { row: 10, col: 0 },
      { row: 15, col: 0 },
      { row: 0, col: 0 },
      { row: -1, col: 0 },
    ],
  );
});

Deno.test('an empty grid keeps the keyboard on the header', () => {
  const empty = { rows: 0, cols: 3, page: 10 };
  equal(
    [
      move({ key: 'ArrowDown' }, { row: -1, col: 1 }, empty),
      move({ key: 'End', ctrlKey: true }, { row: -1, col: 0 }, empty),
      move({ key: 'Home', ctrlKey: true }, { row: -1, col: 2 }, empty),
    ],
    [{ row: -1, col: 1 }, { row: -1, col: 2 }, { row: -1, col: 0 }],
  );
});

Deno.test('other keys are not moves; Enter keeps an edit and Escape drops it', () => {
  equal(
    [
      move({ key: 'a' }, { row: 1, col: 1 }, size),
      move({ key: 'Tab' }, { row: 1, col: 1 }, size),
      editKey({ key: 'Enter' }),
      editKey({ key: 'Escape' }),
      editKey({ key: 'ArrowLeft' }),
      editKey({ key: 'Tab' }),
      editKey({ key: 'Tab', shiftKey: true }),
    ],
    [null, null, 'keep', 'drop', null, 'next', 'prev'],
  );
});

Deno.test('Tab while editing reaches the next cell that can be edited, across rows', () => {
  const grid = { rows: 3, cols: 4 };
  // Columns 1 and 3 can be edited, and row 1 can't at all (a group's header).
  const can = (/** @type {number} */ r, /** @type {number} */ c) => r !== 1 && (c === 1 || c === 3);
  equal(
    [
      nextEditable({ row: 0, col: 1 }, 1, grid, can),
      nextEditable({ row: 0, col: 3 }, 1, grid, can),
      nextEditable({ row: 2, col: 1 }, -1, grid, can),
      nextEditable({ row: 2, col: 3 }, 1, grid, can),
      nextEditable({ row: 0, col: 1 }, -1, grid, can),
      nextEditable({ row: 0, col: 0 }, 1, grid, () => false),
    ],
    [{ row: 0, col: 3 }, { row: 2, col: 1 }, { row: 0, col: 3 }, null, null, null],
  );
});

Deno.test('rows held whole are read as they are', () => {
  const s = heldRows(['a', 'b']);
  equal([s.count, s.row(0), s.row(1), s.row(2)], [2, 'a', 'b', undefined]);
});

/** A server's list of `total` rows, each its index; every request recorded and answered when told. */
function server(total = 1000) {
  /** @type {{ offset: number, limit: number, answer: (fail?: boolean) => void }[]} */
  const asked = [];
  const fetch = (/** @type {number} */ offset, /** @type {number} */ limit) =>
    new Promise((resolve, reject) => {
      asked.push({
        offset,
        limit,
        answer: (fail = false) =>
          fail ? reject(new Error('offline')) : resolve({
            items: Array.from({ length: Math.max(0, Math.min(limit, total - offset)) }, (_, k) =>
              offset + k),
            total,
          }),
      });
    });
  return { fetch, asked };
}
const settle = () => new Promise((r) => setTimeout(r, 0));

Deno.test('a range is fetched by the blocks it touches, each asked for once', async () => {
  const sv = server();
  const s = new PagedRows({ fetch: sv.fetch, block: 100 });
  s.want(150, 320);
  s.want(150, 320);
  equal(sv.asked.map((a) => [a.offset, a.limit]), [[100, 100], [200, 100], [300, 100]]);
  equal(s.row(150), undefined);
  for (const a of sv.asked) a.answer();
  await settle();
  equal([s.count, s.row(150), s.row(399), s.row(400), s.pending.size], [
    1000,
    150,
    399,
    undefined,
    0,
  ]);
  s.want(150, 320);
  equal(sv.asked.length, 3);
});

Deno.test('once the length is known, nothing past the end is asked for', async () => {
  const sv = server(250);
  const s = new PagedRows({ fetch: sv.fetch, block: 100 });
  s.want(0, 0);
  sv.asked[0].answer();
  await settle();
  s.want(150, 900);
  equal(sv.asked.map((a) => a.offset), [0, 100, 200]);
});

Deno.test('no more than `keep` blocks are held; the one read longest ago goes first', async () => {
  const sv = server();
  const s = new PagedRows({ fetch: sv.fetch, block: 10, keep: 2 });
  s.want(0, 19);
  for (const a of sv.asked) a.answer();
  await settle();
  // Block 0 read again: block 1 is now the oldest.
  s.row(5);
  s.want(20, 29);
  sv.asked[2].answer();
  await settle();
  equal([...s.blocks.keys()].sort(), [0, 2]);
});

Deno.test('after a reset, an answer to an earlier request is dropped and its rows asked again', async () => {
  const sv = server();
  const s = new PagedRows({ fetch: sv.fetch, block: 100 });
  let told = 0;
  s.listen(() => told++);
  s.want(0, 50);
  s.reset();
  sv.asked[0].answer();
  await settle();
  equal([s.count, s.row(0), told], [0, undefined, 1]);
  s.want(0, 50);
  equal(sv.asked.length, 2);
  sv.asked[1].answer();
  await settle();
  equal([s.row(0), told], [0, 2]);
});

Deno.test('a failed fetch is kept until one succeeds, and its block can be asked for again', async () => {
  const sv = server();
  const s = new PagedRows({ fetch: sv.fetch, block: 100 });
  s.want(0, 10);
  sv.asked[0].answer(true);
  await settle();
  equal([String(s.failed), s.pending.size], ['Error: offline', 0]);
  // Nothing more is asked for until the person asks again: no loop of refusals.
  s.want(0, 10);
  equal(sv.asked.length, 1);
  s.retry();
  s.want(0, 10);
  sv.asked[1].answer();
  await settle();
  equal([s.failed, s.row(3)], [null, 3]);
});

Deno.test('rows ticked one by one, then all of a list not yet fetched, then all but some', () => {
  let s = tick(NONE, 'a', true);
  s = tickMany(s, ['b', 'c'], true);
  equal([tickedCount(s, 50000), isTicked(s, 'b'), headState(s, 50000)], [3, true, 'some']);
  s = tickAll(s, 50000);
  equal([s.all, tickedCount(s, 50000), isTicked(s, 'zzz'), headState(s, 50000)], [
    true,
    50000,
    true,
    'all',
  ]);
  s = tick(s, 'q', false);
  equal([tickedCount(s, 50000), isTicked(s, 'q'), headState(s, 50000)], [49999, false, 'some']);
  // Some unticked: the header's box ticks all again; with all ticked, it unticks all.
  s = tickAll(s, 50000);
  equal([tickedCount(s, 50000), headState(s, 50000)], [50000, 'all']);
  s = tickAll(s, 50000);
  equal([tickedCount(s, 50000), headState(s, 50000)], [0, 'none']);
  // Ticking a row back to how it was leaves no trace.
  equal(tick(tick(NONE, 'a', true), 'a', false).ids.size, 0);
  equal(headState(NONE, 0), 'none');
});

Deno.test('an item moved to a new place, and the place a drop lands at', () => {
  equal(moveItem(['a', 'b', 'c', 'd'], 0, 2), ['b', 'c', 'a', 'd']);
  equal(moveItem(['a', 'b', 'c', 'd'], 3, 0), ['d', 'a', 'b', 'c']);
  equal(moveItem(['a', 'b'], 1, 9), ['a', 'b']);
  const list = ['a', 'b'];
  equal([moveItem(list, 1, 1) === list, moveItem(list, 5, 0) === list], [true, true]);
  // Four items 100 wide: the pointer's nearest gap, as the place once the dragged one is out.
  const spans = /** @type {[number, number][]} */ ([[0, 100], [100, 200], [200, 300], [300, 400]]);
  equal(
    [
      dropPlace(spans, 10, 2),
      dropPlace(spans, 140, 2),
      dropPlace(spans, 260, 0),
      dropPlace(spans, 390, 0),
      dropPlace(spans, 240, 1),
    ],
    [0, 1, 2, 3, 1],
  );
});
