// A list held whole on the data grid (requirements S12.20, #932): the lists of records that
// were tables, each the grid's own, as tall as its rows in the page's flow (S12.20.16.2), sorted
// and filtered by its columns in the browser, its state kept by its name (S17.3.7).
import { useMemo } from 'preact/hooks';
import { html } from '../app/html.js';
import { Grid } from '../kit/grid/grid.js';
import { heldRows } from '../kit/grid/source.js';

/** A number to sort or filter by: an exact decimal by its own, a text as read; none for none. @param {any} v */
export const asNumber = (v) =>
  v === null || v === undefined || v === ''
    ? null
    : typeof v?.toNumber === 'function'
    ? v.toNumber()
    : Number(v);

/**
 * @template R
 * @param {{ label: string, name: string, columns: any[], rows: R[], rowKey: (r: R) => string,
 *   empty?: any, sort?: { id: string, desc: boolean }[], body?: (r: R) => any,
 *   height?: string, readonly?: boolean, [k: string]: any }} p
 */
export function ListGrid({ rows, sort, height, readonly = true, ...p }) {
  const source = useMemo(() => heldRows(rows), [rows]);
  return html`
    <${Grid} source=${source} height=${height ?? 'flow'} readonly=${readonly}
      start=${sort ? { sort } : undefined} ...${p} />
  `;
}
