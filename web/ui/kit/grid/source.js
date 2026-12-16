// A data grid's rows (#680): held whole, or fetched as they come into view. A grid asks a source
// how many rows there are, for a row by its index (undefined while it is on its way), and to
// fetch a range; the source says when that changed. What a fetch asks the server is its
// caller's: the kit knows no server.

/**
 * What a grid reads its rows through.
 * @template R
 * @typedef {{ count: number, row: (i: number) => R | undefined, want: (from: number, to: number) => void,
 *   listen: (f: () => void) => () => void, rows?: R[], failed?: unknown, retry?: () => void,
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
 * One page of a list, as the server answers it (S13.8.5): the rows from `offset`, and how many
 * the list holds in all.
 * @template R
 * @typedef {(offset: number, limit: number) => Promise<{ items: R[], total: number }>} Fetch
 */

/**
 * Rows fetched a block at a time as they come into view, the blocks read last kept and the
 * oldest let go, so a list of any length holds no more than `keep` blocks. A block is asked for
 * once while on its way; an answer to a request made before `reset` is dropped.
 * @template R
 */
export class PagedRows {
  /** @param {{ fetch: Fetch<R>, block?: number, keep?: number }} o */
  constructor(o) {
    this.fetch = o.fetch;
    this.block = o.block ?? 100;
    this.keep = o.keep ?? 20;
    /** The list's length, once the first answer says it. */
    this.count = 0;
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
      if (!this.blocks.has(b) && !this.pending.has(b)) this.#load(b);
    }
  }

  /** @param {number} b */
  async #load(b) {
    const gen = this.generation;
    this.pending.add(b);
    try {
      const page = await this.fetch(b * this.block, this.block);
      if (gen !== this.generation) return;
      this.blocks.set(b, page.items);
      while (this.blocks.size > this.keep) {
        this.blocks.delete(/** @type {number} */ (this.blocks.keys().next().value));
      }
      this.count = page.total;
      this.failed = null;
    } catch (e) {
      if (gen !== this.generation) return;
      this.failed = e;
    } finally {
      if (gen === this.generation) this.pending.delete(b);
    }
    this.#changed();
  }

  /** Ask again after a failure: the rows in view are fetched when next wanted. */
  retry() {
    this.failed = null;
    this.#changed();
  }

  /** Forget every row: the list's order or filter changed, and its rows are fetched again. */
  reset() {
    this.generation++;
    this.blocks.clear();
    this.pending.clear();
    this.count = 0;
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
