// A data grid's rows (#680): held whole, or fetched as they come into view. A grid asks a source
// how many rows there are, for a row by its index (undefined while it is on its way), and to
// fetch a range; the source says when that changed. What a fetch asks the server is its
// caller's: the kit knows no server.

/**
 * What a grid reads its rows through.
 * @template R
 * @typedef {{ count: number, row: (i: number) => R | undefined, want: (from: number, to: number) => void,
 *   listen: (f: () => void) => () => void, rows?: R[], opened?: boolean, failed?: unknown,
 *   retry?: () => void,
 *   groupAt?: (i: number) => Group | null, isGroup?: (i: number) => boolean }} RowSource
 */

/**
 * A group of rows, as the grid draws its header: its key, its rows (`rows`), and the places in
 * the grid of its header row and of its last row.
 * @typedef {{ key: string, rows: any[], header: number, last: number }} Group
 */

/**
 * Rows held whole (a list read at once: an account's holdings, the open positions).
 * @template R @param {R[]} rows @returns {RowSource<R>}
 */
export function heldRows(rows) {
  return { count: rows.length, row: (i) => rows[i], want() {}, listen: () => () => {}, rows };
}

/**
 * One page of a list, as the server answers it (S13.8.5): the rows from `offset`, how many the
 * list holds in all, and the cursor its later pages send back (`cursorToken`, opaque: the
 * server's own), so a result holds still while it is read.
 * @template R
 * @typedef {(offset: number, limit: number, cursorToken: string | null) =>
 *   Promise<{ items: R[], total: number, cursorToken?: string | null }>} Fetch
 */

/**
 * Rows fetched a block at a time as they come into view, the blocks read last kept and the
 * oldest let go, so a list of any length holds no more than `keep` blocks. A block is asked for
 * once while on its way; an answer to a request made before `reset` is dropped.
 *
 * One result is read: its first answer's cursor goes with every later request, so rows that
 * arrive meanwhile don't shift its blocks (S13.8.5). A row changed or deleted can still shift
 * them: with `key`, each block is fetched with a row more on either side, and where it meets a
 * block held, those rows must be the ones held there. Where they aren't, or the total moved, the
 * result is `stale`, as it is once the caller's out-of-date check says so (`markStale`): the
 * screen offers a reload, and the rows in view stay as they are (S12.20.1.1).
 * @template R
 */
export class PagedRows {
  /** @param {{ fetch: Fetch<R>, block?: number, keep?: number, key?: (r: R) => string }} o */
  constructor(o) {
    this.fetch = o.fetch;
    this.block = o.block ?? 100;
    this.keep = o.keep ?? 20;
    this.key = o.key ?? null;
    /** The list's length, once the first answer says it. */
    this.count = 0;
    /** The result's cursor, from its first answer. @type {string | null} */
    this.token = null;
    /** Whether the first answer has come: until then, one request at a time. */
    this.opened = false;
    /** Whether the result is out of date: rows arrived, or a block met its neighbour shifted. */
    this.stale = false;
    /** @type {Map<number, R[]>} blocks by number, the most recently read last */
    this.blocks = new Map();
    /** @type {Set<number>} */
    this.pending = new Set();
    /** Why the last fetch failed, until one succeeds. @type {unknown} */
    this.failed = null;
    this.generation = 0;
    /** @type {Set<() => void>} */
    this.listeners = new Set();
  }

  /** @param {() => void} f */
  listen(f) {
    this.listeners.add(f);
    return () => this.listeners.delete(f);
  }

  #changed() {
    for (const f of this.listeners) f();
  }

  /** @param {number} i */
  row(i) {
    const b = Math.floor(i / this.block);
    const rows = this.blocks.get(b);
    if (!rows) return undefined;
    // Read again, so it is the last to go.
    this.blocks.delete(b);
    this.blocks.set(b, rows);
    return rows[i - b * this.block];
  }

  /**
   * Fetch what of rows [from, to] isn't held or on its way.
   * @param {number} from @param {number} to
   */
  want(from, to) {
    // After a failure, nothing more until the person asks again (retry): no loop of refusals.
    if (this.failed) return;
    const last = this.count ? Math.min(to, this.count - 1) : to;
    for (
      let b = Math.floor(Math.max(from, 0) / this.block);
      b <= Math.floor(last / this.block);
      b++
    ) {
      // The first answer names the result: every block after it is read from the same one.
      if (!this.opened && this.pending.size) return;
      if (!this.blocks.has(b) && !this.pending.has(b)) this.#load(b);
    }
  }

  /** @param {number} b */
  async #load(b) {
    const gen = this.generation;
    this.pending.add(b);
    // With a key, the row before the block and the one after it come too.
    const before = this.key && b > 0 ? 1 : 0, after = this.key ? 1 : 0;
    try {
      const page = await this.fetch(
        b * this.block - before,
        this.block + before + after,
        this.token,
      );
      if (gen !== this.generation) return;
      const rows = page.items.slice(before, before + this.block);
      if (this.key && this.#shifted(b, page.items[0], page.items[before + this.block], before)) {
        this.stale = true;
      }
      if (this.opened && page.total !== this.count) this.stale = true;
      this.blocks.set(b, rows);
      while (this.blocks.size > this.keep) {
        this.blocks.delete(/** @type {number} */ (this.blocks.keys().next().value));
      }
      this.count = page.total;
      if (!this.opened) this.token = page.cursorToken ?? null;
      this.opened = true;
      this.failed = null;
    } catch (e) {
      if (gen !== this.generation) return;
      this.failed = e;
    } finally {
      if (gen === this.generation) this.pending.delete(b);
    }
    this.#changed();
  }

  /**
   * Whether a block's edges disagree with the blocks held beside it: the row before it must be
   * the last of the block before, the row after it the first of the block after.
   * @param {number} b @param {R | undefined} first @param {R | undefined} next
   * @param {number} before
   */
  #shifted(b, first, next, before) {
    const key = /** @type {(r: R) => string} */ (this.key);
    const prev = this.blocks.get(b - 1), following = this.blocks.get(b + 1);
    const at = (/** @type {R | undefined} */ r) => (r === undefined ? undefined : key(r));
    if (before && prev && at(prev[prev.length - 1]) !== at(first)) return true;
    return !!following && at(following[0]) !== at(next);
  }

  /** The caller's out-of-date check found rows the result's query keeps that arrived since. */
  markStale() {
    if (this.stale) return;
    this.stale = true;
    this.#changed();
  }

  /**
   * A row the caller heard was deleted, taken out at once by its key, so nothing of it is drawn
   * or asked for again. The rows after it move up one: its block is read again, the last place
   * held until it comes, and the blocks after it are let go, to be read again as they come into
   * view, since the server's offsets moved too. One not held is nothing to take out.
   * @param {string} k
   */
  drop(k) {
    if (!this.key) return;
    const key = this.key;
    for (const [b, rows] of this.blocks) {
      const at = rows.findIndex((r) => key(r) === k);
      if (at < 0) continue;
      this.blocks.set(b, [...rows.slice(0, at), ...rows.slice(at + 1)]);
      for (const later of [...this.blocks.keys()]) if (later > b) this.blocks.delete(later);
      this.count = Math.max(0, this.count - 1);
      this.#changed();
      if (!this.pending.has(b)) this.#load(b);
      return;
    }
  }

  /** Ask again after a failure: the rows in view are fetched when next wanted. */
  retry() {
    this.failed = null;
    this.#changed();
  }

  /**
   * Forget every row: the list's order or filter changed, or the person asked for a fresh
   * result, and its rows are fetched again as a new result, its cursor its first answer's.
   */
  reset() {
    this.generation++;
    this.blocks.clear();
    this.pending.clear();
    this.count = 0;
    this.token = null;
    this.opened = false;
    this.stale = false;
    this.failed = null;
    this.#changed();
  }
}

/**
 * Rows held whole, grouped by a key, each group led by a header row: the rows are given in
 * order, a group's rows together. The grid draws a group's header where it falls, and keeps the
 * header of the group at the top in view while any of its rows are (grid.js).
 * @template R @param {R[]} rows @param {(row: R) => string} keyOf
 * @returns {RowSource<R | Group>}
 */
export function groupedRows(rows, keyOf) {
  /** @type {(R | Group)[]} */
  const out = [];
  /** @type {Group[]} */
  const of = [];
  /** @type {Group | null} */
  let g = null;
  for (const r of rows) {
    const key = keyOf(r);
    if (!g || g.key !== key) {
      g = { key, rows: [], header: out.length, last: out.length };
      out.push(g);
      of.push(g);
    }
    g.rows.push(r);
    g.last = out.length;
    out.push(r);
    of.push(g);
  }
  return {
    count: out.length,
    row: (i) => out[i],
    want() {},
    listen: () => () => {},
    groupAt: (i) => of[i] ?? null,
    isGroup: (i) => !!of[i] && of[i].header === i,
  };
}
