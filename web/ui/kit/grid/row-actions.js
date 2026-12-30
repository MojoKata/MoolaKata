// A grid's row actions (requirements S12.20.4, S12.19.5): icon-only buttons in the grid's last
// column, each named by its tooltip, shown off with why while it cannot be done, never hidden.
// The column is as wide as the most actions a row has, and is never resized, hidden or listed
// in the Columns menu: it has no header.

/** @typedef {import('./arrange.js').Tool} Tool */

// A tool's width, and the cell's padding about them, in pixels.
const EACH = 30;
const EDGES = 16;

/**
 * The row actions' column, last among a grid's columns: `actions` gives a row's own, at most
 * `count` of them; each names itself by its `tip`, and one `disabled` says why in its `why`.
 * @template R
 * @param {number} count the most actions a row has, which sets the column's width
 * @param {(row: R) => Tool[]} actions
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
      actions(r).map((t) => ({ cls: 'row-tool', ...t, label: t.label ?? t.tip })),
  };
}
