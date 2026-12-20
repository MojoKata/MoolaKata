// A grid's state kept in the browser (requirements S12.20.4, S17.3.7): its sort and its columns'
// layout, by the grid's name, each grid's apart. Rows opened, ticked and selected are the
// moment's and are not kept.
import { useState } from 'preact/hooks';

/** What is kept of a grid: its sort, its columns, its filters and those saved (S12.20.17.7). */
/** @typedef {'sort' | 'layout' | 'filters' | 'saved' | 'view'} Part */

/** Each grid's entry: `mk-grid-` and its name, as the app's own preferences are `mk-`. */
export const KEPT = 'mk-grid-';

/**
 * What a grid has kept, or nothing where the browser keeps none (or can't read it).
 * @param {string} name
 * @returns {{ sort?: import('./grid.js').SortBy[], layout?: import('./grid.js').Layout,
 *   filters?: import('./filtering.js').Filters, saved?: import('./filtering.js').Saved[],
 *   view?: string }} a list's view kept with it (a gallery's or its grid's, #932)
 */
export function readKept(name) {
  try {
    return JSON.parse(localStorage.getItem(KEPT + name) ?? '{}') ?? {};
  } catch {
    return {};
  }
}

/**
 * Keep a part of a grid's state, or forget it (`undefined`).
 * @param {string} name @param {Part} part @param {any} value
 */
export function writeKept(name, part, value) {
  const all = { ...readKept(name), [part]: value };
  if (value === undefined) delete all[part];
  try {
    if (Object.keys(all).length) localStorage.setItem(KEPT + name, JSON.stringify(all));
    else localStorage.removeItem(KEPT + name);
  } catch {
    // A browser that keeps nothing (storage full or refused): the grid works, unkept.
  }
}

/**
 * A part of a grid's state, kept under its name when it has one, else held for the moment;
 * the caller's own where it passes it (`given`). `start` is the screen's, what a reset returns
 * to; a value equal to it is forgotten, not kept.
 * @template T
 * @param {string | undefined} name @param {Part} part
 * @param {T | undefined} given @param {((v: T) => void) | undefined} set @param {T} start
 * @returns {[T, (v: T) => void]}
 */
export function useKept(name, part, given, set, start) {
  const [own, setOwn] = useState(
    () => /** @type {T} */ (name ? readKept(name)[part] ?? start : start),
  );
  const change = (/** @type {T} */ v) => {
    if (name) writeKept(name, part, JSON.stringify(v) === JSON.stringify(start) ? undefined : v);
    if (given === undefined) setOwn(v);
    set?.(v);
  };
  return [given === undefined ? own : given, change];
}
