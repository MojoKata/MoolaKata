// A data grid's keys (#680), the ARIA grid pattern: one cell in the tab order, the arrows moving
// it, Home and End along a row, Ctrl+Home and Ctrl+End to the first and last row, Page Up and
// Page Down by what the grid shows. Row -1 is the header row.

/**
 * Where the keyboard is: a row (-1 for the header) and a column, by their places.
 * @typedef {{ row: number, col: number }} At
 */

/**
 * Where a key moves the active cell to, or null when the key isn't a move.
 * @param {{ key: string, ctrlKey?: boolean, metaKey?: boolean }} e
 * @param {At} at
 * @param {{ rows: number, cols: number, page: number }} size the rows and columns, and how
 *   many rows the grid shows at once
 * @returns {At | null}
 */
export function move(e, at, size) {
  const last = size.rows - 1, right = size.cols - 1;
  const ctrl = !!(e.ctrlKey || e.metaKey);
  const row = (/** @type {number} */ r) => Math.max(-1, Math.min(last, r));
  const col = (/** @type {number} */ c) => Math.max(0, Math.min(right, c));
  switch (e.key) {
    case 'ArrowUp':
      return { row: row(at.row - 1), col: at.col };
    case 'ArrowDown':
      return { row: row(at.row + 1), col: at.col };
    case 'ArrowLeft':
      return { row: at.row, col: col(at.col - 1) };
    case 'ArrowRight':
      return { row: at.row, col: col(at.col + 1) };
    case 'Home':
      return ctrl ? { row: Math.min(0, last), col: 0 } : { row: at.row, col: 0 };
    case 'End':
      return ctrl ? { row: last, col: right } : { row: at.row, col: right };
    case 'PageUp':
      // The header is not a page away: Page Up stops at the first row.
      return {
        row: at.row < 0 ? -1 : Math.max(Math.min(0, last), at.row - size.page),
        col: at.col,
      };
    case 'PageDown':
      return { row: row(Math.max(at.row, 0) + size.page), col: at.col };
  }
  return null;
}

/**
 * What a key does to a cell being edited: keep the edit, drop it, keep it and edit the next or
 * the previous cell that can be (Tab, Shift+Tab), or nothing (the field's own).
 * @param {{ key: string, shiftKey?: boolean }} e @returns {'keep' | 'drop' | 'next' | 'prev' | null}
 */
export function editKey(e) {
  if (e.key === 'Tab') return e.shiftKey ? 'prev' : 'next';
  return e.key === 'Enter' ? 'keep' : e.key === 'Escape' ? 'drop' : null;
}

/**
 * The next cell that can be edited from `at`, along its row and on to the next (or back, `by`
 * -1), or null past the last: `can(row, col)` says whether a cell can be.
 * @param {At} at @param {1 | -1} by @param {{ rows: number, cols: number }} size
 * @param {(row: number, col: number) => boolean} can @returns {At | null}
 */
export function nextEditable(at, by, size, can) {
  let { row, col } = at;
  for (let n = size.rows * size.cols; n > 0; n--) {
    col += by;
    if (col >= size.cols) [row, col] = [row + 1, 0];
    if (col < 0) [row, col] = [row - 1, size.cols - 1];
    if (row < 0 || row >= size.rows) return null;
    if (can(row, col)) return { row, col };
  }
  return null;
}
