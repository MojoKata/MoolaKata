// A list held whole on the data grid (requirements S12.20, #932): the lists of records that
// were tables, each the grid's own, as tall as its rows in the page's flow (S12.20.16.2), sorted
// and filtered by its columns in the browser, its state kept by its name (S17.3.7).
import { useMemo, useRef, useState } from 'preact/hooks';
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
 * A column's filter choices: the values its rows hold (one or several a row), each once and in
 * order, none for a blank; `label` words one where its value isn't its words.
 * @param {any[]} rows @param {(r: any) => any} of @param {(v: string) => string} [label]
 */
export const choicesOf = (rows, of, label = (v) => v) =>
  [...new Set(rows.flatMap((r) => [of(r)].flat()).filter((v) => v != null && v !== '').map(String))]
    .sort().map((v) => ({ value: v, label: label(v) }));

/**
 * A row's ✎, or 👁 to someone who only reads it (S12.19.5); off with its reason (`why`).
 * @param {string} name what it opens @param {boolean} read @param {() => void} onClick
 * @param {string | null} [why]
 */
export const editTool = (name, read, onClick, why = null) => {
  const said = `${read ? 'View' : 'Edit'} ${name}`;
  return {
    glyph: read ? 'eye' : 'pencil',
    cls: 'row-tool',
    tip: said,
    asks: true,
    label: said,
    disabled: !!why,
    why: why ?? undefined,
    onClick,
  };
};

/**
 * What is typed into a list's cells while they are changed (S12.20.13), by a key of the row and
 * column, until Enter or leaving the cell keeps it (`take`) or Escape drops it.
 * @returns {{ has: (k: string) => boolean, get: (k: string) => any, set: (k: string, v: any) => void,
 *   take: (k: string) => any }}
 */
export function useTyped() {
  const typed = useRef(/** @type {Map<string, any>} */ (new Map()));
  const [, redraw] = useState(0);
  return useMemo(() => ({
    has: (k) => typed.current.has(k),
    get: (k) => typed.current.get(k),
    set: (k, v) => {
      typed.current.set(k, v);
      redraw((n) => n + 1);
    },
    take: (k) => {
      const v = typed.current.get(k);
      typed.current.delete(k);
      return v;
    },
  }), []);
}

/**
 * A column's edit (S12.20.13) of a field a draft's record holds: its own field drawn while the
 * cell is changed and written into the record as it is typed, kept in the draft until Save;
 * Escape puts back what the field held when the change began; a refusal at Save marks its cell.
 * `recOf` finds a row's record (the row itself, or one it has, such as a lot's pick).
 * @returns {(recOf: (row: any) => any, name: string, draw: (row: any, rec: any) => any,
 *   can?: (row: any) => boolean) => any}
 */
export function useRecEdit() {
  const before = useRef(/** @type {Map<any, any>} */ (new Map()));
  return useMemo(() => (recOf, name, draw, can) => ({
    can: (/** @type {any} */ r) => !!recOf(r) && (can?.(r) ?? true),
    draw: (/** @type {any} */ r) => {
      const rec = recOf(r);
      const at = before.current.get(rec) ?? {};
      if (!(name in at)) before.current.set(rec, { ...at, [name]: rec.get(name) });
      return draw(r, rec);
    },
    keep: (/** @type {any} */ r) => {
      const at = before.current.get(recOf(r));
      if (at) delete at[name];
    },
    drop: (/** @type {any} */ r) => {
      const rec = recOf(r), at = before.current.get(rec);
      if (!at || !(name in at)) return;
      rec.set(name, at[name]);
      delete at[name];
    },
    error: (/** @type {any} */ r) => recOf(r)?.error(name) ?? null,
  }), []);
}

/** The words an option's value has among a field's options. @param {[string, string][]} options @param {any} v */
export const wordsOf = (options, v) => options.find(([k]) => k === String(v ?? ''))?.[1] ?? '';

/**
 * @template R
 * @param {{ label: string, name: string, columns: any[], rows: R[], rowKey?: (r: R) => string,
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
