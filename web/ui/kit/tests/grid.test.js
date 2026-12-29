/// <reference lib="deno.ns" />
// The data grid's parts that draw nothing (#680): where a key moves the active cell, and the
// rows fetched a block at a time as they come into view.
import { along, editKey, move, nextEditable } from '../grid/keys.js';
import { arrange, partOf } from '../grid/arrange.js';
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
import { rowActions } from '../grid/row-actions.js';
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

Deno.test('a one-row grid: the keys stay on its row, ↑ reaches the header or a total above', () => {
  const one = { rows: 1, cols: 1, page: 10 };
  const totals = { ...one, top: 1, foot: 1 };
  const at = { row: 0, col: 0 };
  equal(
    [
      ...['ArrowDown', 'PageDown', 'PageUp', 'End', 'ArrowRight'].map((key) =>
        move({ key }, at, one)
      ),
      move({ key: 'ArrowUp' }, at, one),
      move({ key: 'End', ctrlKey: true }, at, totals),
      move({ key: 'ArrowDown' }, at, totals),
      move({ key: 'ArrowUp' }, at, totals),
      move({ key: 'ArrowUp' }, { row: -2, col: 0 }, totals),
      move({ key: 'PageDown' }, at, totals),
      move({ key: 'PageUp' }, { row: 1, col: 0 }, totals),
    ],
    [
      at,
      at,
      at,
      at,
      at,
      { row: -1, col: 0 },
      at,
      { row: 1, col: 0 },
      { row: -2, col: 0 },
      { row: -1, col: 0 },
      at,
      at,
    ],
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

Deno.test('the rows frozen above and at the foot are rows of the keys, between header and rows', () => {
  const framed = { rows: 3, cols: 2, page: 10, top: 2, foot: 1 };
  const down = (/** @type {number} */ row) => move({ key: 'ArrowDown' }, { row, col: 1 }, framed);
  const up = (/** @type {number} */ row) => move({ key: 'ArrowUp' }, { row, col: 1 }, framed);
  equal(
    [-1, -2, -3, 0, 1, 2, 3].map((r) => down(r)?.row),
    [-2, -3, 0, 1, 2, 3, 3],
  );
  equal([3, 2, 0, -3, -2, -1].map((r) => up(r)?.row), [2, 1, -3, -2, -1, -1]);
  // Ctrl+Home and Ctrl+End are the first and last rows; Page Up and Down keep to the rows.
  equal(
    [
      move({ key: 'Home', ctrlKey: true }, { row: 3, col: 1 }, framed),
      move({ key: 'End', ctrlKey: true }, { row: -2, col: 0 }, framed),
      move({ key: 'PageUp' }, { row: 3, col: 0 }, framed),
      move({ key: 'PageUp' }, { row: -3, col: 0 }, framed),
      move({ key: 'PageDown' }, { row: -2, col: 0 }, framed),
      move({ key: 'PageDown' }, { row: 3, col: 0 }, framed),
    ],
    [
      { row: 0, col: 0 },
      { row: 2, col: 1 },
      { row: 0, col: 0 },
      { row: -3, col: 0 },
      { row: 2, col: 0 },
      { row: 3, col: 0 },
    ],
  );
});

Deno.test("left and right go through a cell's tools, then on to the next cell's first", () => {
  // Column 0: one tool before it, two after; column 1: none; column 2: one after.
  const counts = [{ before: 1, after: 2 }, { before: 0, after: 0 }, { before: 0, after: 1 }];
  const stops = (/** @type {number} */ _r, /** @type {number} */ c) => counts[c];
  equal(
    [
      along({ row: 4, col: 0 }, 1, 3, stops),
      along({ row: 4, col: 0, part: 2 }, 1, 3, stops),
      along({ row: 4, col: 1 }, 1, 3, stops),
      along({ row: 4, col: 2, part: 1 }, 1, 3, stops),
      along({ row: 4, col: 1 }, -1, 3, stops),
      along({ row: 4, col: 0, part: -1 }, -1, 3, stops),
      along({ row: 4, col: 0 }, -1, 3, stops),
      // A row of one cell (a group's header) goes only through its own.
      along({ row: 4, col: 0, part: 2 }, 1, 3, stops, true),
      along({ row: 4, col: 0, part: 1 }, 1, 3, stops, true),
    ],
    [
      { row: 4, col: 0, part: 1 },
      { row: 4, col: 1, part: 0 },
      { row: 4, col: 2, part: 0 },
      null,
      { row: 4, col: 0, part: 2 },
      null,
      { row: 4, col: 0, part: -1 },
      null,
      { row: 4, col: 0, part: 2 },
    ],
  );
});

Deno.test('tools are laid out by place and order, the passive ones no stops', () => {
  /** @type {import('../grid/arrange.js').Tool[]} */
  const tools = [
    { glyph: 'a' },
    { glyph: 'menu', order: 100 },
    { glyph: 'b', order: 200 },
    { glyph: 'c', at: 'start', passive: true },
    { glyph: 'd', at: 'start' },
    { glyph: 'e', at: 'content' },
    { glyph: 'f' },
    { glyph: 'g', order: -1 },
  ];
  const names = (/** @type {any[]} */ l) => l.map((t) => t.glyph);
  const words = arrange(tools, false), figures = arrange(tools, true);
  equal(
    [names(words.start), names(words.content), names(words.end)],
    [['c', 'd'], ['e'], ['g', 'a', 'f', 'menu', 'b']],
  );
  // After a column of words' content come its own tools; before a column of figures, theirs.
  equal([names(words.before), names(words.after)], [['d'], ['e', 'g', 'a', 'f', 'menu', 'b']]);
  equal([names(figures.before), names(figures.after)], [['d', 'e'], ['g', 'a', 'f', 'menu', 'b']]);
  equal(
    [tools[4], tools[5], tools[1], tools[3]].map((t) => partOf(words, t)),
    [-1, 1, 5, 0],
  );
  equal(partOf(figures, tools[5]), -1);
});

Deno.test('rows held whole are read as they are', () => {
  const s = heldRows(['a', 'b']);
  equal([s.count, s.row(0), s.row(1), s.row(2)], [2, 'a', 'b', undefined]);
});

/**
 * A server's list of `total` rows, each its index, read through a cursor it gives with its
 * first answer; every request recorded, with the cursor it sent, and answered when told. `rows`
 * is the list as it is now: a test changes it to delete a row.
 */
function server(total = 1000) {
  const rows = Array.from({ length: total }, (_, k) => k);
  /** @type {{ offset: number, limit: number, cursor: string | null, answer: (fail?: boolean) => void }[]} */
  const asked = [];
  const fetch = (
    /** @type {number} */ offset,
    /** @type {number} */ limit,
    /** @type {string | null} */ cursor,
  ) =>
    new Promise((resolve, reject) => {
      asked.push({
        offset,
        limit,
        cursor,
        answer: (fail = false) =>
          fail ? reject(new Error('offline')) : resolve({
            items: rows.slice(offset, offset + limit),
            total: rows.length,
            cursorToken: 'r1',
          }),
      });
    });
  return { fetch, asked, rows };
}
const settle = () => new Promise((r) => setTimeout(r, 0));

Deno.test('a range is fetched by the blocks it touches, each asked for once', async () => {
  const sv = server();
  const s = new PagedRows({ fetch: sv.fetch, block: 100 });
  // The first answer names the result: until it comes, one request.
  s.want(150, 320);
  s.want(150, 320);
  equal(sv.asked.map((a) => [a.offset, a.limit, a.cursor]), [[100, 100, null]]);
  equal(s.row(150), undefined);
  sv.asked[0].answer();
  await settle();
  s.want(150, 320);
  equal(sv.asked.map((a) => [a.offset, a.limit, a.cursor]), [
    [100, 100, null],
    [200, 100, 'r1'],
    [300, 100, 'r1'],
  ]);
  for (const a of sv.asked.slice(1)) a.answer();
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
  sv.asked[0].answer();
  await settle();
  s.want(0, 19);
  sv.asked[1].answer();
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

Deno.test('with a key, a block comes with a row each side, and edges that disagree make the result stale', async () => {
  const sv = server(300);
  const s = new PagedRows({ fetch: sv.fetch, block: 100, key: String });
  let told = 0;
  s.listen(() => told++);
  s.want(0, 10);
  sv.asked[0].answer();
  await settle();
  // Block 0 comes with the first row of block 1; block 1 with the last of block 0 and the first
  // of block 2.
  s.want(100, 110);
  equal(sv.asked.map((a) => [a.offset, a.limit]), [[0, 101], [99, 102]]);
  sv.asked[1].answer();
  await settle();
  equal([s.row(99), s.row(100), s.row(199), s.stale], [99, 100, 199, false]);
  // A row before block 2 is deleted and one added at the end, so the total holds: block 2
  // starts a row later than block 1 ended, and only its edge says so.
  sv.rows.splice(5, 1);
  sv.rows.push(999);
  s.want(200, 210);
  sv.asked[2].answer();
  await settle();
  equal([s.stale, s.row(200), told], [true, 201, 3]);
});

Deno.test('a block fetched before its neighbor is checked when the neighbor comes', async () => {
  const sv = server(300);
  const s = new PagedRows({ fetch: sv.fetch, block: 100, key: String });
  s.want(200, 210);
  sv.asked[0].answer();
  await settle();
  equal(sv.asked[0].offset, 199);
  sv.rows.splice(150, 1);
  sv.rows.push(999);
  s.want(100, 110);
  sv.asked[1].answer();
  await settle();
  // Block 1 now reaches one row further: its row after is block 2's second, not its first.
  equal(s.stale, true);
});

Deno.test('a row heard deleted goes at once, its block read again and the later ones let go', async () => {
  const sv = server(300);
  const s = new PagedRows({ fetch: sv.fetch, block: 100, key: String });
  let told = 0;
  s.listen(() => told++);
  s.want(0, 10);
  sv.asked[0].answer();
  await settle();
  s.want(100, 210);
  sv.asked[1].answer();
  sv.asked[2].answer();
  await settle();
  equal([[...s.blocks.keys()].sort(), told], [[0, 1, 2], 3]);
  // Deleted at the server, and heard: the rows after it move up one, the block's last place
  // held until it is read again.
  sv.rows.splice(sv.rows.indexOf(150), 1);
  s.drop('150');
  equal([s.count, s.row(149), s.row(150), s.row(199), [...s.blocks.keys()], told], [
    299,
    149,
    151,
    undefined,
    [0, 1],
    4,
  ]);
  equal(sv.asked.map((a) => [a.offset, a.limit]).slice(3), [[99, 102]]);
  sv.asked[3].answer();
  await settle();
  equal([s.row(199), s.stale, s.pending.size], [200, false, 0]);
  // One not held, or a source with no key, is nothing to take out.
  s.drop('999');
  equal([s.count, sv.asked.length], [299, 4]);
  const keyless = new PagedRows({ fetch: sv.fetch, block: 100 });
  keyless.want(0, 10);
  sv.asked[4].answer();
  await settle();
  keyless.drop('3');
  equal([keyless.count, keyless.row(3)], [299, 3]);
});

Deno.test('a total that moves makes the result stale; out of date by the check too; a reset reads afresh', async () => {
  const sv = server(300);
  const s = new PagedRows({ fetch: sv.fetch, block: 100 });
  s.want(0, 10);
  sv.asked[0].answer();
  await settle();
  equal([s.token, s.stale], ['r1', false]);
  sv.rows.pop();
  s.want(150, 160);
  sv.asked[1].answer();
  await settle();
  equal([s.stale, s.count], [true, 299]);
  s.reset();
  equal([s.token, s.stale, s.opened], [null, false, false]);
  let told = 0;
  s.listen(() => told++);
  s.markStale();
  s.markStale();
  equal([s.stale, told], [true, 1]);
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

Deno.test("a grid's row actions: the last column, as wide as its most, never resized or hidden", () => {
  const remove = { glyph: 'trash', tip: 'Remove version 1.6.0', disabled: true, why: 'In use' };
  const one = rowActions(1, () => [remove]);
  const three = rowActions(3, () => []);
  equal([one.id, one.header, one.resizable, one.hideable], ['actions', '', false, false]);
  equal(one.width, one.min, 'its width is fixed');
  equal(three.width - one.width, 60, 'each action widens it alike');
  equal(one.tools({}), [{ cls: 'row-tool', ...remove, label: 'Remove version 1.6.0' }]);
  equal(rowActions(1, () => [{ tip: 'x', label: 'y', cls: 'own' }]).tools({})[0], {
    cls: 'own',
    tip: 'x',
    label: 'y',
  }, 'its own name and class kept');
  const gapped = rowActions(2, () => [null, remove]).tools({});
  equal(gapped[0], { passive: true, cls: 'row-gap' }, 'a place kept empty, passed by the keys');
  equal(gapped[1].tip, 'Remove version 1.6.0', 'the action after it keeps its place');
  const asks = rowActions(1, () => [{ glyph: 'pencil', tip: 'Edit Rent', asks: true }]).tools({});
  equal([asks[0].tip, asks[0].label], ['Edit Rent…', 'Edit Rent…'], 'one that asks ends in …');
  const own = rowActions(1, () => [{ tip: 'Merge', label: 'Merge Pets', asks: true }]).tools({});
  equal([own[0].tip, own[0].label], ['Merge…', 'Merge Pets…'], 'its own name asks too');
  const not = rowActions(1, () => [{ glyph: 'lock', tip: 'Lock Now' }]).tools({});
  equal([not[0].tip, not[0].label], ['Lock Now', 'Lock Now'], 'one that acts at once has no …');
});
