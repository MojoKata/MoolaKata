// A grid's row actions (requirements S12.20.19, S12.19.5): icon-only buttons in the grid's last
// column, each named by its tooltip, shown off with why while it cannot be done, never hidden.
// The column is as wide as the most actions a row has, and is never resized, hidden or listed
// in the Columns menu: it has no header.

/** @typedef {import('./arrange.js').Tool} Tool */

// A tool's width, and the cell's padding about them, in pixels.
const EACH = 30;
const EDGES = 16;

// A place kept for an action a row has none of, so the actions after it line up down the
// column (S12.20.19): drawn as a passive tool, unseen and passed by the keys.
const GAP = /** @type {Tool} */ ({ passive: true, cls: 'row-gap' });

/**
 * A row action's name, as its tooltip and a screen reader say it: its words, with "…" when
 * pressing it opens a dialog or asks first (`asks`), and never otherwise (S12.20.19).
 * @param {string} words @param {boolean | undefined} asks
 */
export const named = (words, asks) => (asks ? `${words}…` : words);

/**
 * The row actions' column, last among a grid's columns: `actions` gives a row's own, at most
 * `count` of them; each names itself by its `tip` (and `asks` when it opens a dialog or asks
 * first), and one `disabled` says why in its `why`. A `null` keeps its place empty, so the
 * actions after it stay where they are on other rows.
 * @template R
 * @param {number} count the most actions a row has, which sets the column's width
 * @param {(row: R) => (Tool | null)[]} actions
 */
export function rowActions(count, actions) {
  const width = EDGES + EACH * count;
  return {
    id: 'actions',
    header: '',
    width,
    min: width,
    resizable: false,
    hideable: false,
    num: true,
    cell: () => '',
    tools: (/** @type {R} */ r) =>
      actions(r).map((t) =>
        t
          ? {
            cls: 'row-tool',
            ...t,
            tip: named(t.tip ?? '', t.asks),
            label: named(t.label ?? t.tip ?? '', t.asks),
          }
          : GAP
      ),
  };
}
