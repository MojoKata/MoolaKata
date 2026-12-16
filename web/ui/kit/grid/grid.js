// The kit's data grid (#680), on TanStack Table for its columns and their sorting and sizes, and
// TanStack Virtual for the rows in view. What the grid draws, and every key and click, is the
// kit's: one CSS grid template for the header and every row, the ARIA grid pattern, a row that
// opens to a body of its own height, and a cell edited by the editor its column gives.
//
// Its state is its caller's (S17.3.10.2): the sort and the opened rows come in as props and go
// out through onSort and onOpened. Its rows come from a source (source.js): held whole, or
// fetched as they come into view.
import './env.js';
import { useEffect, useLayoutEffect, useMemo, useReducer, useRef, useState } from 'preact/hooks';
import {
  columnSizingFeature,
  constructTable,
  functionalUpdate,
  rowSortingFeature,
  tableFeatures,
} from '@tanstack/table-core';
import { storeReactivityBindings } from '@tanstack/table-core/store-reactivity-bindings';
import {
  elementScroll,
  measureElement,
  observeElementOffset,
  observeElementRect,
  Virtualizer,
} from '@tanstack/virtual-core';
import { html } from '../html.js';
import { editKey, move } from './keys.js';

/**
 * A column as its caller describes it. `cell` draws a row's value; `edit`, when the column can
 * be edited, draws the editor and keeps or drops what was typed (Enter or leaving the cell
 * keeps, Escape drops).
 * @template R
 * @typedef {{ id: string, header: string, width?: number, min?: number, grow?: boolean,
 *   num?: boolean, sortable?: boolean, cell: (row: R) => any,
 *   edit?: { draw: (row: R) => any, keep: (row: R) => void, drop: (row: R) => void } }} Column
 */

/** @typedef {{ id: string, desc: boolean }} SortBy */

const features = tableFeatures({
  coreReactivityFeature: storeReactivityBindings(),
  rowSortingFeature,
  columnSizingFeature,
});

/**
 * @template R
 * @param {{ label: string, columns: Column<R>[], source: import('./source.js').RowSource<R>,
 *   rowKey: (row: R) => string, sort?: SortBy[], onSort?: (s: SortBy[]) => void,
 *   opened?: Set<string>, onOpened?: (o: Set<string>) => void, body?: (row: R) => any,
 *   rowHeight?: number, height?: string }} p
 */
export function Grid(p) {
  const { columns, source, rowKey, body } = p;
  const rowHeight = p.rowHeight ?? 44;
  const sort = p.sort ?? [];
  const opened = p.opened ?? new Set();
  const [, redraw] = useReducer((n) => n + 1, 0);
  const scroller = useRef(/** @type {HTMLDivElement | null} */ (null));
  const head = useRef(/** @type {HTMLDivElement | null} */ (null));
  const [at, setAt] = useState({ row: 0, col: 0 });
  const [editing, setEditing] = useState(/** @type {{ row: number, col: number } | null} */ (null));
  // The cell the focus goes to once drawn: kept here, not read from `at`, as an effect may run
  // late, after a later key has moved on.
  const focusNext = useRef(/** @type {{ row: number, col: number } | null} */ (null));
  // Where each opened row sits, learned as it opens: the rows' places for screen readers.
  const openAt = useRef(/** @type {Map<string, number>} */ (new Map()));

  // TanStack Table holds the columns: their sizes and the sort, the latter the caller's.
  const table = useMemo(
    () =>
      constructTable({
        features,
        columns: [],
        data: [],
        manualSorting: true,
        // Every column sorts up first, then down, then not at all, as a header click does in
        // AG Grid; TanStack would start a number's column down.
        sortDescFirst: false,
      }),
    [],
  );
  const defs = useMemo(
    () =>
      columns.map((c) => ({
        id: c.id,
        header: c.header,
        accessorFn: () => null,
        size: c.width ?? 120,
        minSize: c.min ?? 60,
        enableSorting: !!c.sortable,
      })),
    [columns],
  );
  table.setOptions((/** @type {any} */ o) => ({
    ...o,
    columns: defs,
    state: { ...o.state, sorting: sort },
    onSortingChange: (/** @type {any} */ u) => p.onSort?.(functionalUpdate(u, sort)),
  }));
  const leaf = table.getAllLeafColumns();
  const template = leaf.map((c, i) =>
    columns[i].grow ? `minmax(${c.getSize()}px, 1fr)` : `${c.getSize()}px`
  ).join(' ');
  const minWidth = leaf.reduce((n, c) => n + c.getSize(), 0);

  // TanStack Virtual holds which rows are in view, each row measured as it is drawn: a row
  // opened to its body is as tall as it draws.
  const virtualizer = useMemo(
    () =>
      new Virtualizer({
        count: 0,
        getScrollElement: () => scroller.current,
        estimateSize: () => rowHeight,
        scrollToFn: elementScroll,
        observeElementRect,
        observeElementOffset,
        measureElement,
        overscan: 8,
        onChange: () => redraw(0),
      }),
    [],
  );
  const headHeight = head.current?.offsetHeight ?? 0;
  virtualizer.setOptions({
    ...virtualizer.options,
    count: source.count,
    scrollMargin: headHeight,
    getItemKey: (i) => {
      const r = source.row(i);
      return r === undefined ? `#${i}` : rowKey(r);
    },
  });
  useLayoutEffect(() => virtualizer._didMount(), []);
  useLayoutEffect(() => virtualizer._willUpdate());
  useEffect(() => source.listen(() => redraw(0)), [source]);

  const items = virtualizer.getVirtualItems();
  // The rows in view, and a few around them, fetched when not held.
  useEffect(() => {
    // A list not yet fetched has no rows to be in view: its first block says how long it is.
    if (!source.count) source.want(0, 0);
    else if (items.length) source.want(items[0].index, items[items.length - 1].index);
  });

  // The keyboard follows the active cell: after a move, the cell takes the focus once drawn.
  useEffect(() => {
    const to = focusNext.current;
    if (!to) return;
    const el = scroller.current?.querySelector(`[data-at="${to.row}:${to.col}"]`);
    if (el instanceof HTMLElement) {
      focusNext.current = null;
      el.focus({ preventScroll: true });
    }
  });
  useEffect(() => {
    if (!editing) return;
    const el = scroller.current?.querySelector(`[data-at="${editing.row}:${editing.col}"]`);
    const input = el?.querySelector('input, textarea, select');
    if (input instanceof HTMLElement) {
      input.focus();
      if (input instanceof HTMLInputElement) input.select();
    }
  }, [editing]);

  /** @param {{ row: number, col: number }} to */
  const go = (to) => {
    setAt(to);
    focusNext.current = to;
    if (to.row >= 0) virtualizer.scrollToIndex(to.row, { align: 'auto' });
  };

  const toggle = (/** @type {number} */ i) => {
    const r = source.row(i);
    if (r === undefined || !body) return;
    const k = rowKey(r), next = new Set(opened);
    if (next.has(k)) next.delete(k);
    else {
      next.add(k);
      openAt.current.set(k, i);
    }
    p.onOpened?.(next);
  };

  /** @param {boolean} keep */
  const endEdit = (keep) => {
    if (!editing) return;
    const c = columns[editing.col], r = source.row(editing.row);
    if (c.edit && r !== undefined) (keep ? c.edit.keep : c.edit.drop)(r);
    setEditing(null);
    go({ ...editing });
  };

  /** @param {KeyboardEvent} e */
  const onKey = (e) => {
    if (editing) {
      const k = editKey(e);
      if (k) {
        e.preventDefault();
        e.stopPropagation();
        endEdit(k === 'keep');
      }
      return;
    }
    const page = Math.max(1, Math.floor((scroller.current?.clientHeight ?? 400) / rowHeight) - 1);
    const to = move(e, at, { rows: source.count, cols: columns.length, page });
    if (to) {
      e.preventDefault();
      go(to);
      return;
    }
    if (e.key !== 'Enter' && e.key !== 'F2' && e.key !== ' ') return;
    if (at.row < 0) {
      // On a header: Enter or Space sorts by it.
      if (e.key === 'F2') return;
      e.preventDefault();
      leaf[at.col].getToggleSortingHandler()?.(e);
      return;
    }
    const c = columns[at.col];
    if (c.edit && e.key !== ' ' && source.row(at.row) !== undefined) {
      e.preventDefault();
      setEditing({ ...at });
    } else if (at.col === 0 && body && e.key !== 'F2') {
      e.preventDefault();
      toggle(at.row);
    }
  };

  // Rows before a row's place that are opened, each with a body row of its own.
  const openedBefore = (/** @type {number} */ i) => {
    let n = 0;
    for (const k of opened) if ((openAt.current.get(k) ?? Infinity) < i) n++;
    return n;
  };

  /** @param {number} r @param {number} c */
  const cellProps = (r, c) => ({
    'data-at': `${r}:${c}`,
    tabIndex: at.row === r && at.col === c ? 0 : -1,
    'aria-colindex': c + 1,
    onFocus: () => {
      if (at.row !== r || at.col !== c) setAt({ row: r, col: c });
    },
  });

  return html`
    <div class="grid" role="grid" aria-label=${p.label}
      aria-rowcount=${source.count + 1 + opened.size} aria-colcount=${columns.length}
      style=${{ '--grid-cols': template, height: p.height ?? '100%' }} onKeyDown=${onKey}>
      <div class="grid-scroll" ref=${scroller}>
        <div class="grid-head" role="rowgroup" ref=${head} style=${{ minWidth: `${minWidth}px` }}>
          <div class="grid-row" role="row" aria-rowindex="1">
            ${leaf.map((col, c) => {
              const s = col.getIsSorted();
              return html`
                <div class=${`grid-hcell${columns[c].num ? ' num' : ''}${s ? ' sorted' : ''}`}
                  role="columnheader" ...${cellProps(-1, c)}
                  aria-sort=${s === 'asc' ? 'ascending' : s === 'desc' ? 'descending' : undefined}
                  onClick=${col.getCanSort() ? col.getToggleSortingHandler() : undefined}>
                  <span class="grid-hlabel">${columns[c].header}</span>
                  ${s
                    ? html`<span class="grid-sort" aria-hidden="true">${
                      s === 'asc' ? '▲' : '▼'
                    }</span>`
                    : null}
                </div>
              `;
            })}
          </div>
        </div>
        <div class="grid-sizer" role="presentation"
          style=${{ height: `${virtualizer.getTotalSize()}px`, minWidth: `${minWidth}px` }}>
          ${items.map((it) => {
            const r = source.row(it.index);
            const k = r === undefined ? null : rowKey(r);
            const open = k !== null && opened.has(k);
            if (open) openAt.current.set(/** @type {string} */ (k), it.index);
            const idx = 2 + it.index + openedBefore(it.index);
            return html`
              <div class="grid-item" role="presentation" key=${it.key} data-index=${it.index}
                ref=${(/** @type {Element | null} */ el) => el && virtualizer.measureElement(el)}
                style=${{
                  transform: `translateY(${it.start - virtualizer.options.scrollMargin}px)`,
                }}>
                <div class=${`grid-row${r === undefined ? ' loading' : ''}${open ? ' open' : ''}`}
                  role="row" aria-rowindex=${idx} aria-expanded=${body && r !== undefined
                    ? String(open)
                    : undefined}>
                  ${columns.map((c, ci) => {
                    const ed = editing && editing.row === it.index && editing.col === ci;
                    return html`
                      <div class=${`grid-cell${c.num ? ' num' : ''}${ed ? ' editing' : ''}`}
                        role="gridcell" ...${cellProps(it.index, ci)}
                        onClick=${() => go({ row: it.index, col: ci })}
                        onDblClick=${() =>
                          c.edit && r !== undefined && setEditing({ row: it.index, col: ci })}
                        onFocusOut=${ed
                          ? (/** @type {FocusEvent} */ e) => {
                            const to = /** @type {Node | null} */ (e.relatedTarget);
                            if (
                              !to || !(/** @type {Element} */ (e.currentTarget)).contains(to)
                            ) endEdit(true);
                          }
                          : undefined}>
                        ${ci === 0 && body && r !== undefined
                          ? html`
                            <button type="button" class="grid-toggle" tabindex="-1"
                              aria-expanded=${String(open)} aria-label=${open ? 'Close' : 'Open'}
                              onClick=${(/** @type {Event} */ e) => {
                                e.stopPropagation();
                                toggle(it.index);
                              }}>${open ? '▾' : '▸'}</button>
                          `
                          : null}
                        ${r === undefined
                          ? ci === 0 ? html`<span class="dim">Loading…</span>` : null
                          : ed && c.edit
                          ? c.edit.draw(r)
                          : c.cell(r)}
                      </div>
                    `;
                  })}
                </div>
                ${open && body && r !== undefined
                  ? html`
                    <div class="grid-row grid-body" role="row" aria-rowindex=${idx + 1}>
                      <div class="grid-bodycell" role="gridcell" aria-colspan=${columns.length}
                        aria-colindex="1">${body(r)}</div>
                    </div>
                  `
                  : null}
              </div>
            `;
          })}
        </div>
      </div>
    </div>
  `;
}
