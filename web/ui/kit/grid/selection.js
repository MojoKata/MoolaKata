// The rows a data grid has ticked (#680). In a list fetched as it comes into view, "all" must
// hold rows not yet fetched, so the model is either the ids ticked, or all but the ids unticked.

/** @typedef {{ all: boolean, ids: ReadonlySet<string> }} Selection */

/** Nothing ticked. @type {Selection} */
export const NONE = Object.freeze({ all: false, ids: new Set() });

/** @param {Selection} s @param {string} id */
export function isTicked(s, id) {
  return s.all !== s.ids.has(id);
}

/** How many are ticked, of a list of `total`. @param {Selection} s @param {number} total */
export function tickedCount(s, total) {
  return s.all ? Math.max(0, total - s.ids.size) : s.ids.size;
}

/**
 * One row ticked or unticked.
 * @param {Selection} s @param {string} id @param {boolean} on @returns {Selection}
 */
export function tick(s, id, on) {
  const ids = new Set(s.ids);
  if (on !== s.all) ids.add(id);
  else ids.delete(id);
  return { all: s.all, ids };
}

/** Several rows ticked or unticked at once: a Shift-click's range. @returns {Selection} */
export function tickMany(/** @type {Selection} */ s, /** @type {string[]} */ ids, on = true) {
  return ids.reduce((acc, id) => tick(acc, id, on), s);
}

/**
 * The header's tick box: every row ticked (all, none unticked), none, or some.
 * @param {Selection} s @param {number} total @returns {'all' | 'none' | 'some'}
 */
export function headState(s, total) {
  const n = tickedCount(s, total);
  return total > 0 && n === total ? 'all' : n === 0 ? 'none' : 'some';
}

/**
 * The header's tick box clicked: all when any are left unticked, else none.
 * @returns {Selection}
 */
export function tickAll(/** @type {Selection} */ s, /** @type {number} */ total) {
  return headState(s, total) === 'all' ? NONE : { all: true, ids: new Set() };
}
