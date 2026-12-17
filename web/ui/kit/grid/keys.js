// A data grid's keys (#680), the ARIA grid pattern: one cell in the tab order, the arrows moving
// it, Home and End along a row, Ctrl+Home and Ctrl+End to the first and last row, Page Up and
// Page Down by what the grid shows. Row -1 is the header row; the rows frozen above the rows
// (totals) are -2, -3, … down from the header, and those frozen at the foot follow the last row
// (`rows`, `rows + 1`, …). Left and right go through a cell's tools as they go (S12.20.15).

/**
 * Where the keyboard is: a row and a column, by their places, and a part of the cell: 0 the
 * cell itself, -n…-1 the tools before it, 1…n those after it.
 * @typedef {{ row: number, col: number, part?: number }} At
 */

/**
 * Where a key moves the active cell to, or null when the key isn't a move.
 * @param {{ key: string, ctrlKey?: boolean, metaKey?: boolean }} e
 * @param {At} at
 * @param {{ rows: number, cols: number, page: number, top?: number, foot?: number }} size the
 *   rows and columns, how many rows the grid shows at once, and the rows frozen at its top and
 *   its foot
 * @returns {At | null}
 */
export function move(e, at, size) {
  const top = size.top ?? 0, foot = size.foot ?? 0;
  const last = size.rows - 1, right = size.cols - 1;
  const ctrl = !!(e.ctrlKey || e.metaKey);
  // The rows in the order drawn: the header, those frozen above, the rows, those at the foot.
  const lineOf = (/** @type {number} */ r) => (r === -1 ? 0 : r < -1 ? -1 - r : 1 + top + r);
  const rowOf = (/** @type {number} */ l) => (l === 0 ? -1 : l <= top ? -1 - l : l - 1 - top);
  const lines = 1 + top + size.rows + foot;
  const line = (/** @type {number} */ l) => rowOf(Math.max(0, Math.min(lines - 1, l)));
  const col = (/** @type {number} */ c) => Math.max(0, Math.min(right, c));
  const first = Math.min(0, last);
  switch (e.key) {
    case 'ArrowUp':
      return { row: line(lineOf(at.row) - 1), col: at.col };
    case 'ArrowDown':
      return { row: line(lineOf(at.row) + 1), col: at.col };
    case 'ArrowLeft':
      return { row: at.row, col: col(at.col - 1) };
    case 'ArrowRight':
      return { row: at.row, col: col(at.col + 1) };
    case 'Home':
      return ctrl ? { row: first, col: 0 } : { row: at.row, col: 0 };
    case 'End':
      return ctrl ? { row: last, col: right } : { row: at.row, col: right };
    case 'PageUp':
      // The header and the rows frozen above are not a page away: Page Up stops at the first
      // row; from the foot it goes a page up from the last.
      if (at.row < 0) return { row: at.row, col: at.col };
      return { row: Math.max(first, Math.min(at.row, last + 1) - size.page), col: at.col };
    case 'PageDown':
      if (at.row > last) return { row: at.row, col: at.col };
      return { row: Math.max(first, Math.min(last, Math.max(at.row, 0) + size.page)), col: at.col };
  }
  return null;
}

/**
 * Left or right along a row through the cells' tools: the next part of this cell, else the
 * next cell, at its first part going right and its last going left; null at the row's end. A
 * row of one cell (a group's header) goes only through its own parts.
 * @param {At} at @param {1 | -1} by @param {number} cols
 * @param {(row: number, col: number) => { before: number, after: number }} stops
 * @param {boolean} [single]
 * @returns {At | null}
 */
export function along(at, by, cols, stops, single = false) {
  const part = at.part ?? 0, here = stops(at.row, at.col);
  if (part + by >= -here.before && part + by <= here.after) return { ...at, part: part + by };
  const col = at.col + by;
  if (single || col < 0 || col >= cols) return null;
  const there = stops(at.row, col);
  return { row: at.row, col, part: by > 0 ? -there.before : there.after };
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
