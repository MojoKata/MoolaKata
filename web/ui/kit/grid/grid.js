// The kit's data grid (#680), on TanStack Table for its columns (groups, order, sizes, pinning,
// visibility, the sort) and, for rows held whole, spans and cell ranges; and TanStack Virtual for
// the rows in view. What the grid draws, and every key and click, is the kit's: one column
// template for the header and every row, the ARIA grid pattern, a row that opens to a body of its
// own height (a grid of its own, if the caller gives one), frozen columns and rows, rows ticked
// (all of a list not yet fetched included) and rows dragged to a new place, and a cell edited by
// the editor its column gives.
//
// Its state is its caller's (S17.3.10.2): the sort, the layout of its columns, the rows opened
// and ticked, the cell ranges come in as props and go out through their callbacks; where a
// caller passes none, the grid keeps its own. Its rows come from a source (source.js).
import './env.js';
import { useEffect, useLayoutEffect, useMemo, useReducer, useRef, useState } from 'preact/hooks';
// TanStack Table's features each from its own module, not its index, which loads every one:
// a grid's first paint loads only those it uses (S17.3.4).
import { constructTable } from '@tanstack/table-core/core/table/constructTable.js';
import { cellSelectionFeature } from '@tanstack/table-core/features/cell-selection/cellSelectionFeature.js';
import { cellSpanningFeature } from '@tanstack/table-core/features/cell-spanning/cellSpanningFeature.js';
import { columnOrderingFeature } from '@tanstack/table-core/features/column-ordering/columnOrderingFeature.js';
import { columnPinningFeature } from '@tanstack/table-core/features/column-pinning/columnPinningFeature.js';
import { columnResizingFeature } from '@tanstack/table-core/features/column-resizing/columnResizingFeature.js';
import { columnSizingFeature } from '@tanstack/table-core/features/column-sizing/columnSizingFeature.js';
import { columnVisibilityFeature } from '@tanstack/table-core/features/column-visibility/columnVisibilityFeature.js';
import { rowSortingFeature } from '@tanstack/table-core/features/row-sorting/rowSortingFeature.js';
import { tableFeatures } from '@tanstack/table-core/helpers/tableFeatures.js';
import { functionalUpdate } from '@tanstack/table-core/utils.js';
import { storeReactivityBindings } from '@tanstack/table-core/store-reactivity-bindings';
import {
  elementScroll,
  measureElement,
  observeElementOffset,
  observeElementRect,
  Virtualizer,
} from '@tanstack/virtual-core';
import { html } from '../html.js';
import { along, editKey, move, nextEditable } from './keys.js';
import { arrange } from './arrange.js';
import { withTools } from './tools.js';
import { columnMenu, Header, siblings } from './header.js';
import { useKept } from './kept.js';
import { filterItems, inForce, keeps, queryOf, said } from './filtering.js';
import { words } from './filter.js';
import { heldRows as wholeRows } from './source.js';
import { useFormats } from '../formats.js';
import { today } from '../format.js';
import { dragGhost, moveItem } from './order.js';
import { headState, isTicked, NONE, tick, tickAll, tickMany } from './selection.js';

/**
 * A column as its caller describes it: a leaf, or a group of them (`columns`). `cell` draws a
 * row's value; `value` gives what spans compare; `edit`, when the column can be edited, draws the
 * editor and keeps or drops what was typed (Enter or leaving the cell keeps, Escape drops),
 * `can` says whether a row's cell may be (a row shared to read: not), and `error` says why a
 * row's value was refused.
 * @template R
 * @typedef {{ id: string, header: string, width?: number, min?: number, grow?: boolean,
 *   num?: boolean, sortable?: boolean, cell?: (row: R) => any, value?: (row: R) => any,
 *   spanRows?: boolean, spanColumns?: (row: R) => number, columns?: Column<R>[],
 *   edit?: { draw: (row: R) => any, keep: (row: R) => void, drop: (row: R) => void,
 *     can?: (row: R) => boolean, error?: (row: R) => string | null },
 *   tools?: (row: R) => Tool[], headTools?: Tool[], totalTools?: (row: R) => Tool[],
 *   help?: string, hideable?: boolean, resizable?: boolean,
 *   filter?: import('./filtering.js').FilterDef }} Column
 */
/** @typedef {import('./arrange.js').Tool} Tool */

/** @typedef {{ id: string, desc: boolean }} SortBy */
const NO_SORT = /** @type {SortBy[]} */ ([]);
const NO_LAYOUT = /** @type {Layout} */ ({});
const NO_FILTERS = /** @type {import('./filtering.js').Filters} */ ({});
const NO_SAVED = /** @type {import('./filtering.js').Saved[]} */ ([]);
const NO_TOLD = '\u0000';
/** Two states alike, as they are kept. @param {any} a @param {any} b */
const same = (a, b) => JSON.stringify(a ?? {}) === JSON.stringify(b ?? {});

const NOT_HELD = { head: 0, foot: 0 };

/**
 * How far a flowing grid's header moves down, and its foot up, to stay in the page's scrolling
 * part while any of the grid's rows are in it.
 * @param {HTMLElement | null} page @param {HTMLElement | null} grid @param {number} headH
 * @param {HTMLElement | null} foot
 */
function heldEdges(page, grid, headH, foot) {
  if (!page || !grid) return NOT_HELD;
  const view = page.getBoundingClientRect(), box = grid.getBoundingClientRect();
  const footH = foot?.offsetHeight ?? 0, room = Math.max(0, box.height - headH - footH);
  return {
    head: Math.min(Math.max(0, view.top - box.top), room),
    foot: -Math.min(Math.max(0, box.bottom - view.bottom), room),
  };
}

/** The nearest ancestor that scrolls up and down: a page's scrolling part. @param {Element | null} el */
export function scrollParent(el) {
  for (let at = el?.parentElement; at; at = at.parentElement) {
    if (/auto|scroll/.test(getComputedStyle(at).overflowY)) return at;
  }
  return /** @type {HTMLElement} */ (document.scrollingElement);
}

/**
 * Where a flowing grid's rows begin in the page's scrolling part, however far it is scrolled.
 * @param {HTMLElement | null} page @param {HTMLElement | null} rows
 */
export function flowMargin(page, rows) {
  if (!page || !rows) return 0;
  return rows.getBoundingClientRect().top - page.getBoundingClientRect().top + page.scrollTop;
}
/**
 * The columns' layout, the caller's to keep (a browser's own, S17.3.7): their order, widths,
 * the ones hidden, and the ones pinned to the start or the end.
 * @typedef {{ order?: string[], sizes?: Record<string, number>, hidden?: Record<string, boolean>,
 *   pinned?: { start?: string[], end?: string[] } }} Layout
 */

const features = tableFeatures({
  coreReactivityFeature: storeReactivityBindings(),
  rowSortingFeature,
  columnSizingFeature,
  columnResizingFeature,
  columnOrderingFeature,
  columnPinningFeature,
  columnVisibilityFeature,
  cellSpanningFeature,
  cellSelectionFeature,
});

const TICK = '__tick', DRAG = '__drag';
/** The body under an opened row, as the keyboard's place: its row, this column. */
const BODY = -1;
let uids = 0;
/** A row's key where the caller gives none: its record's own id. @param {any} r */
export const ownId = (r) => r.id;

/**
 * A state the caller may keep, or the grid keeps when it doesn't.
 * @template T @param {T | undefined} given @param {((v: T) => void) | undefined} set
 * @param {T} start @returns {[T, (v: T) => void]}
 */
function owned(given, set, start) {
  const [own, setOwn] = useState(start);
  return given === undefined ? [own, (v) => (setOwn(v), set?.(v))] : [given, set ?? (() => {})];
}

/**
 * @template R
 * @param {{ label: string, columns: Column<R>[], source: import('./source.js').RowSource<R>,
 *   rowKey?: (row: R) => string, sort?: SortBy[], onSort?: (s: SortBy[]) => void,
 *   layout?: Layout, onLayout?: (l: Layout) => void, name?: string,
 *   start?: { sort?: SortBy[], layout?: Layout },
 *   opened?: Set<string>, onOpened?: (o: Set<string>) => void, body?: (row: R) => any,
 *   hasBody?: (row: R) => boolean,
 *   selection?: import('./selection.js').Selection,
 *   onSelect?: (s: import('./selection.js').Selection) => void, canTick?: (row: R) => boolean,
 *   cells?: any[], onCells?: (c: any[]) => void, onMoveRow?: (from: number, to: number) => void,
 *   top?: R[], foot?: R[] | ((shown: R[]) => R[]), empty?: any, readonly?: boolean,
 *   rowHeight?: number,
 *   group?: (g: import('./source.js').Group) => any,
 *   groupTools?: (g: import('./source.js').Group) => Tool[],
 *   height?: string, rowClass?: (row: R) => string | undefined,
 *   onFilters?: (query: Record<string, any> | null) => void }} p
 */
export function Grid(p) {
  const { columns, body } = p;
  /** A row's key, kept across sorts and drawn as its `data-id` (S17.3.10): its record's id. */
  const rowKey = p.rowKey ?? ownId;
  /** Whether a row opens to a body: every row where there is one, or those `hasBody` names. */
  const opens = (/** @type {R | undefined} */ r) =>
    !!body && r !== undefined && (p.hasBody?.(r) ?? true);
  const rowHeight = p.rowHeight ?? 44;
  const auto = p.height === 'auto';
  // As tall as its rows and still drawn in view only (S12.20.16.2): the rows scroll with the
  // page's scrolling part, the header and foot held at its edges.
  const flow = p.height === 'flow';
  const readonly = !!p.readonly;
  // The sort and the columns' layout: kept in the browser under the grid's name (S12.20.4), the
  // caller's where it holds them; `start`, the screen's own, is what a reset returns to.
  const startSort = p.start?.sort ?? NO_SORT, startLayout = p.start?.layout ?? NO_LAYOUT;
  const [sort, setSort] = useKept(p.name, 'sort', p.sort, p.onSort, startSort);
  const [layout, setLayout] = useKept(p.name, 'layout', p.layout, p.onLayout, startLayout);
  // Its own filters (S12.20.17), kept with the rest, and those saved by name. What is typed takes
  // hold after a short pause (`applied`); a press, at once.
  const [filters, keepFilters] = useKept(p.name, 'filters', undefined, undefined, NO_FILTERS);
  const [saved, setSaved] = useKept(p.name, 'saved', undefined, undefined, NO_SAVED);
  // What the menu reads as it draws: the state now, not as it was when the menu opened.
  const live = useRef({ filters, saved });
  live.current = { filters, saved };
  const [applied, setApplied] = useState(filters);
  const typing = useRef(/** @type {any} */ (0));
  const changeFilters = (
    /** @type {import('./filtering.js').Filters} */ next,
    /** @type {boolean} */ now,
  ) => {
    live.current = { ...live.current, filters: next };
    keepFilters(next);
    clearTimeout(typing.current);
    if (now) setApplied(next);
    else typing.current = setTimeout(() => setApplied(next), 330);
  };
  useEffect(() => () => clearTimeout(typing.current), []);
  const on = useMemo(() => inForce(applied), [applied]);
  const [opened, setOpened] = owned(p.opened, p.onOpened, /** @type {Set<string>} */ (new Set()));
  const [cells, setCells] = owned(p.cells, p.onCells, /** @type {any[]} */ ([]));
  const selection = p.selection ?? NONE;
  const ticks = !!p.onSelect, drags = !!p.onMoveRow && !readonly;
  const [, redraw] = useReducer((n) => n + 1, 0);
  const root = useRef(/** @type {HTMLDivElement | null} */ (null));
  const scroller = useRef(/** @type {HTMLDivElement | null} */ (null));
  // A flowing grid's rows are in view as the page's scrolling part shows them: its nearest
  // ancestor that scrolls, found once drawn.
  const pageScroll = useRef(/** @type {HTMLElement | null} */ (null));
  const sizer = useRef(/** @type {HTMLDivElement | null} */ (null));
  const foot = useRef(/** @type {HTMLDivElement | null} */ (null));
  /** What scrolls the rows: the grid's own box, or the page's. */
  const scrollEl = () => (flow ? pageScroll.current : scroller.current);
  const head = useRef(/** @type {HTMLDivElement | null} */ (null));
  // The active cell and the cell being edited, each also kept in a ref the key handler reads:
  // keys pressed faster than the grid draws must see where the last one left the keyboard,
  // not where the last drawing did.
  const [at, setAtState] = useState(/** @type {import('./keys.js').At} */ ({ row: 0, col: 0 }));
  const atRef = useRef(at);
  const setAt = (/** @type {import('./keys.js').At} */ v) => {
    atRef.current = v;
    setAtState(v);
  };
  const [editing, setEditingState] = useState(
    /** @type {{ row: number, col: number } | null} */ (null),
  );
  const editingRef = useRef(editing);
  const setEditing = (/** @type {{ row: number, col: number } | null} */ v) => {
    editingRef.current = v;
    setEditingState(v);
  };
  // The cell the focus goes to once drawn: kept here, not read from `at`, as an effect may run
  // late, after a later key has moved on.
  const focusNext = useRef(/** @type {import('./keys.js').At | null} */ (null));
  // Where each opened row sits, learned as it opens: the rows' places for screen readers.
  const openAt = useRef(/** @type {Map<string, number>} */ (new Map()));
  const lastTicked = useRef(-1);
  const [dragRow, setDragRow] = useState(
    /** @type {null | { from: number, to: number }} */ (null),
  );
  const uid = useMemo(() => `g${++uids}`, []);
  // The column being dragged by its header: faded, header and cells, until it is dropped.
  const [dragCol, setDragCol] = useState(/** @type {string | null} */ (null));

  // TanStack Table holds the columns; the caller's columns become its definitions.
  const byIdEarly = useMemo(() => {
    /** @type {Map<string, Column<R>>} */
    const m = new Map();
    const walk = (/** @type {Column<R>[]} */ cs) =>
      cs.forEach((c) => (c.columns ? walk(c.columns) : m.set(c.id, c)));
    walk(columns);
    return m;
  }, [columns]);
  const byId = byIdEarly;
  const remote = !!p.onFilters;
  const filterKey = JSON.stringify(on);
  // A period counts from today where the household is (S12.20.17.4).
  const { timezone } = useFormats();
  const source = useMemo(() => {
    const all = p.source;
    if (remote || !all.rows || filterKey === '{}') return all;
    const day = today(timezone);
    return wholeRows(all.rows.filter((r) => keeps(byId, on, r, day)));
  }, [p.source, filterKey, remote, byId, timezone]);
  // A list the server holds is told its filters: on opening where some were kept, then on each
  // change (S12.20.17.8).
  const told = useRef(NO_TOLD);
  useEffect(() => {
    if (!remote || told.current === filterKey || (told.current === NO_TOLD && filterKey === '{}')) {
      told.current = filterKey;
      return;
    }
    told.current = filterKey;
    p.onFilters?.(queryOf(byId, on));
  }, [filterKey, remote]);
  const defs = useMemo(() => {
    /** @param {Column<R>} c @returns {any} */
    const def = (c) =>
      c.columns ? { id: c.id, header: c.header, columns: c.columns.map(def) } : {
        id: c.id,
        header: c.header,
        accessorFn: (/** @type {R} */ r) => (c.value ? c.value(r) : null),
        size: c.width ?? 120,
        minSize: c.min ?? 60,
        enableSorting: !!c.sortable,
        enableHiding: c.hideable !== false,
        enableResizing: c.resizable !== false,
        spanRows: c.spanRows,
        spanColumns: c.spanColumns
          ? (/** @type {any} */ x) => /** @type {any} */ (c.spanColumns)(x.row.original)
          : undefined,
        meta: { num: !!c.num, help: c.help },
      };
    const own = (/** @type {string} */ id) => ({
      id,
      header: '',
      accessorFn: () => null,
      size: 40,
      minSize: 40,
      enableSorting: false,
      enableResizing: false,
      enableHiding: false,
      enablePinning: false,
    });
    return [...(drags ? [own(DRAG)] : []), ...(ticks ? [own(TICK)] : []), ...columns.map(def)];
  }, [columns, ticks, drags]);
  const table = useMemo(
    () => /** @type {any} */ (constructTable(
      /** @type {any} */ ({
        features,
        columns: [],
        data: [],
        manualSorting: true,
        // Every column sorts up first, then down, then not at all, as a header click does in
        // AG Grid; TanStack would start a number's column down.
        sortDescFirst: false,
        columnResizeMode: 'onChange',
        enableCellSelection: false,
      }),
    )),
    [],
  );
  const held = source.rows ?? [];
  const lead = [...(drags ? [DRAG] : []), ...(ticks ? [TICK] : [])];
  const pinned = {
    start: [...lead, ...(layout.pinned?.start ?? [])],
    end: layout.pinned?.end ?? [],
  };
  const visibility = Object.fromEntries(Object.keys(layout.hidden ?? {}).map((k) => [k, false]));
  /** @param {Partial<Layout>} change */
  const relayout = (change) => setLayout({ ...layout, ...change });
  table.setOptions((/** @type {any} */ o) => ({
    ...o,
    columns: defs,
    data: held,
    getRowId: (/** @type {R} */ r) => rowKey(r),
    meta: { uid },
    enableCellSelection: !!p.onCells,
    state: {
      ...o.state,
      sorting: sort,
      columnOrder: layout.order ?? [],
      columnSizing: layout.sizes ?? {},
      columnVisibility: visibility,
      columnPinning: pinned,
      cellSelection: cells,
    },
    onSortingChange: (/** @type {any} */ u) => setSort(functionalUpdate(u, sort)),
    onColumnOrderChange: (/** @type {any} */ u) =>
      relayout({ order: functionalUpdate(u, layout.order ?? []) }),
    onColumnSizingChange: (/** @type {any} */ u) =>
      relayout({ sizes: functionalUpdate(u, layout.sizes ?? {}) }),
    onColumnVisibilityChange: (/** @type {any} */ u) => {
      const v = /** @type {Record<string, boolean>} */ (functionalUpdate(u, visibility));
      relayout({
        hidden: Object.fromEntries(
          Object.entries(v).filter(([, on]) => !on).map(([k]) => [k, true]),
        ),
      });
    },
    onColumnPinningChange: (/** @type {any} */ u) => {
      const v = functionalUpdate(u, pinned);
      relayout({
        pinned: {
          start: (v.start ?? []).filter((/** @type {string} */ k) => !lead.includes(k)),
          end: v.end ?? [],
        },
      });
    },
    onCellSelectionChange: (/** @type {any} */ u) => setCells(functionalUpdate(u, cells)),
  }));

  // The visible leaves as drawn: pinned to the start, the middle, pinned to the end.
  /** @type {any[]} */
  const shown = [
    ...table.getStartVisibleLeafColumns(),
    ...table.getCenterVisibleLeafColumns(),
    ...table.getEndVisibleLeafColumns(),
  ];
  const template = shown.map((c) =>
    // A growing column takes the spare width until it is given one of its own by a resize.
    byId.get(c.id)?.grow && layout.sizes?.[c.id] === undefined
      ? `minmax(${c.getSize()}px, 1fr)`
      : `${c.getSize()}px`
  ).join(' ');
  const minWidth = shown.reduce((n, c) => n + c.getSize(), 0);
  /** A pinned column's cells stay at their edge as the rest scroll under them. @param {any} c */
  const sticky = (c) => {
    const pin = c.getIsPinned();
    if (pin === 'start') return { position: 'sticky', left: `${c.getStart('start')}px`, zIndex: 1 };
    if (pin === 'end') return { position: 'sticky', right: `${c.getAfter('end')}px`, zIndex: 1 };
    return {};
  };
  /** The frozen columns' inner edges, drawn so the columns scrolling under them show. */
  const edge = (/** @type {any} */ c) => {
    const pin = c.getIsPinned();
    if (pin === 'start' && c.getIsLastColumn('start')) return ' pin-start';
    if (pin === 'end' && c.getIsFirstColumn('end')) return ' pin-end';
    return '';
  };
  /** @type {any[]} */
  const heldRows = held.length ? table.getRowModel().rows : [];
  const spanIndex = held.length && [...byId.values()].some((c) => c.spanRows || c.spanColumns)
    ? table.getCellSpanIndex()
    : null;

  // TanStack Virtual holds which rows are in view, each row measured as it is drawn.
  const virtualizer = useMemo(
    () =>
      new Virtualizer({
        count: 0,
        getScrollElement: scrollEl,
        estimateSize: () => rowHeight + 1,
        scrollToFn: elementScroll,
        observeElementRect,
        observeElementOffset,
        measureElement,
        overscan: 8,
        // A row measured in the next frame, not in the observer's own call: a row opening
        // otherwise resizes what is being observed, a loop WebKit reports as an error.
        useAnimationFrameWithResizeObserver: true,
        onChange: () => redraw(0),
      }),
    [],
  );
  const headHeight = head.current?.offsetHeight ?? 0;
  virtualizer.setOptions({
    ...virtualizer.options,
    count: source.count,
    enabled: !auto,
    // Where the rows begin in what scrolls them: under the header in the grid's own box, or
    // wherever the grid sits in the page's.
    scrollMargin: flow ? flowMargin(pageScroll.current, sizer.current) : headHeight,
    // Rows held whole keep their identity across a sort; a list fetched as it comes into view
    // is keyed by place, so a row arriving doesn't draw its cells anew (and drop the focus).
    getItemKey: (i) => {
      const r = source.rows ? source.row(i) : undefined;
      return r === undefined ? i : rowKey(r);
    },
  });
  // A flowing grid's header and foot held at the edges of the page's scrolling part while its
  // rows pass (S12.20.16.2): moved by hand, as its own box scrolls sideways and so can't hold
  // them by `position: sticky`; after each draw (its height may have changed) and each step
  // the page scrolls.
  const holdEdges = () => {
    if (!flow) return;
    const e = heldEdges(
      pageScroll.current,
      root.current,
      head.current?.offsetHeight ?? 0,
      foot.current,
    );
    if (head.current) head.current.style.transform = e.head ? `translateY(${e.head}px)` : '';
    if (foot.current) foot.current.style.transform = e.foot ? `translateY(${e.foot}px)` : '';
  };
  useLayoutEffect(holdEdges);
  useLayoutEffect(() => {
    if (!flow) return;
    const page = scrollParent(root.current);
    pageScroll.current = page;
    // Each step the page scrolls moves the held header and foot: the virtualizer only speaks
    // when the rows in view change.
    page.addEventListener('scroll', holdEdges, { passive: true });
    holdEdges();
    return () => page.removeEventListener('scroll', holdEdges);
  }, []);
  useLayoutEffect(() => virtualizer._didMount(), []);
  useLayoutEffect(() => virtualizer._willUpdate());
  useEffect(() => source.listen(() => redraw(0)), [source]);

  // A grid of a few rows (a row's body) draws them all, in the page's flow.
  const items = auto
    ? Array.from({ length: source.count }, (_, index) => ({ index, key: index, start: 0 }))
    : virtualizer.getVirtualItems();
  const firstDrawn = items[0]?.index ?? 0;
  useEffect(() => {
    // A list not yet fetched has no rows to be in view: its first block says how long it is.
    if (!source.count) source.want(0, 0);
    else if (items.length) source.want(items[0].index, items[items.length - 1].index);
  });
  const sizeOf = (/** @type {number} */ i) =>
    virtualizer.measurementsCache[i]?.size ?? rowHeight + 1;

  /**
   * Scrolls the grid sideways until a cell is in sight between the columns pinned at either
   * end, so the keys go along the row as if nothing were pinned (S12.20.4).
   * @param {HTMLElement} el @param {number} col
   */
  const showAcross = (el, col) => {
    const box = scroller.current;
    if (!box || shown[col]?.getIsPinned()) return;
    const width = (/** @type {string} */ side) =>
      shown.filter((c) => c.getIsPinned() === side).reduce((n, c) => n + c.getSize(), 0);
    const s = box.getBoundingClientRect(), r = el.getBoundingClientRect();
    const from = s.left + box.clientLeft + width('start');
    const to = s.left + box.clientLeft + box.clientWidth - width('end');
    if (r.left < from) box.scrollLeft -= from - r.left;
    else if (r.right > to) box.scrollLeft += Math.min(r.right - to, r.left - from);
  };
  // Focus moves as the draw is put in (a layout effect): a plain effect waits for a paint, and a
  // key pressed meanwhile would reach the cell the focus is leaving (WebKit shows it).
  useLayoutEffect(() => {
    const to = focusNext.current;
    if (!to) return;
    const el = root.current?.querySelector(`[data-at="${uid}:${to.row}:${to.col}"]`);
    if (el instanceof HTMLElement) {
      focusNext.current = null;
      // A tool of the cell where the keyboard is at one; the cell where it is gone.
      const tool = to.part ? el.querySelector(`[data-part="${to.part}"]`) : null;
      (tool instanceof HTMLElement ? tool : el).focus({ preventScroll: true });
      showAcross(el, to.col);
    }
  });
  // A cell just turned into its field takes the focus once drawn (a row scrolled to may draw
  // later than the key that reached it). The cell is read from the ref: an earlier draw's
  // effect may run after Tab has moved the edit on.
  const editFocus = useRef(false);
  useLayoutEffect(() => {
    const editing = editingRef.current;
    if (!editing || !editFocus.current) return;
    const el = root.current?.querySelector(`[data-at="${uid}:${editing.row}:${editing.col}"]`);
    const input = el?.querySelector('input, textarea, button');
    if (input instanceof HTMLElement && el instanceof HTMLElement) {
      editFocus.current = false;
      input.focus({ preventScroll: true });
      if (input instanceof HTMLInputElement) input.select();
      showAcross(el, editing.col);
    }
  });

  /** @param {import('./keys.js').At} to */
  const go = (to) => {
    setAt(to);
    focusNext.current = to;
    if (isData(to.row) && !auto) virtualizer.scrollToIndex(to.row, { align: 'auto' });
  };
  /** A row of the source's: not the header (-1), nor a row frozen above (-2…) or at the foot. */
  const isData = (/** @type {number} */ r) => r >= 0 && r < source.count;
  /**
   * Whether row `i`'s cell of column `c` may be changed in place: the column edits, the row is
   * a row of the caller's and has come, and the column's `can` lets it.
   * @param {Column<R> | undefined} c @param {number} i
   */
  const editable = (c, i) => {
    if (!c?.edit || keyOf(i) === null) return false;
    const r = source.row(i);
    return r !== undefined && (c.edit.can?.(r) ?? true);
  };
  const keyOf = (/** @type {number} */ i) => {
    // A group's header row is no row of the caller's: never ticked, opened or edited.
    if (source.isGroup?.(i)) return null;
    const r = source.row(i);
    return r === undefined ? null : rowKey(r);
  };
  const isOpen = (/** @type {number} */ i) => {
    const k = keyOf(i);
    return k !== null && opened.has(k);
  };
  const toggle = (/** @type {number} */ i) => {
    const k = keyOf(i);
    if (k === null || !body) return;
    const next = new Set(opened);
    if (next.has(k)) next.delete(k);
    else {
      next.add(k);
      openAt.current.set(k, i);
    }
    setOpened(next);
  };
  /** A row's key, where its tick box may be ticked: `canTick` says which may (S12.20.10). */
  const tickable = (/** @type {number} */ i) => {
    const k = keyOf(i), r = source.row(i);
    return k !== null && r !== undefined && (p.canTick?.(r) ?? true) ? k : null;
  };
  const tickRow = (/** @type {number} */ i, /** @type {boolean} */ range) => {
    const k = tickable(i);
    if (k === null || !p.onSelect) return;
    const on = !isTicked(selection, k);
    if (range && lastTicked.current >= 0) {
      const ids = [];
      for (let j = Math.min(i, lastTicked.current); j <= Math.max(i, lastTicked.current); j++) {
        const kj = tickable(j);
        if (kj !== null) ids.push(kj);
      }
      p.onSelect(tickMany(selection, ids, on));
    } else p.onSelect(tick(selection, k, on));
    lastTicked.current = i;
  };
  const moveRow = (/** @type {number} */ from, /** @type {number} */ to) => {
    if (!p.onMoveRow || to < 0 || to >= source.count || from === to) return;
    p.onMoveRow(from, to);
  };
  /**
   * A column moved `by` places among its siblings: the place it takes among the columns shown,
   * or null where it can't move.
   * @param {string} id @param {number} by @returns {number | null}
   */
  const moveColumn = (id, by) => {
    const column = table.getColumn(id);
    if (!column || !by) return null;
    const sib = siblings(column, shown), from = sib.indexOf(column);
    const target = sib[Math.max(0, Math.min(sib.length - 1, from + by))];
    if (!target || target === column) return null;
    const order = layout.order?.length
      ? layout.order
      : table.getAllLeafColumns().map((/** @type {any} */ c) => c.id);
    relayout({ order: moveItem(order, order.indexOf(id), order.indexOf(target.id)) });
    // Ranges are anchored to cells; after a column moves, they are cleared (TanStack's advice).
    if (cells.length) setCells([]);
    // The place it takes: its neighbor's, among the columns shown.
    return shown.indexOf(target);
  };
  const menu = (/** @type {Event} */ e, /** @type {any} */ c) =>
    columnMenu(e, c, {
      table,
      shown,
      label: (x) => x.columnDef.header,
      move: moveColumn,
      order: layout.order ?? [],
      // Back to the screen's own, each part shown off where it is so already; Filters clears
      // those in force, the saved ones staying (S12.20.17.7).
      now: () => {
        const { filters: fs, saved: sv } = live.current;
        const def = byId.get(c.id)?.filter;
        return {
          filter: def
            ? filterItems({
              id: c.id,
              header: c.columnDef.header,
              def,
              filters: fs,
              saved: sv,
              current: () => live.current.filters,
              change: changeFilters,
              // Enter: what is typed takes hold at once.
              applyNow: () => {
                clearTimeout(typing.current);
                setApplied(live.current.filters);
              },
              setSaved,
            })
            : [],
          reset: {
            columns: same(layout, startLayout) ? null : () => setLayout(startLayout),
            // Only on a grid some column of which filters (S12.20.4).
            filters: ![...byId.values()].some((x) => x.filter)
              ? undefined
              : Object.keys(inForce(fs)).length
              ? () => changeFilters(NO_FILTERS, true)
              : null,
            sorting: same(sort, startSort) ? null : () => setSort(startSort),
          },
        };
      },
    });
  /**
   * The column menu's ⋮: a header's tool like any (S12.20.15), shown while its header is
   * pointed at or holds the keyboard, at its end after the caller's unless they say.
   * @param {any} col @returns {Tool}
   */
  const menuTool = (col) => ({
    text: '⋮',
    label: `Menu of ${col.columnDef.header}`,
    order: 100,
    shown: 'hover',
    cls: 'grid-hmenu',
    onClick: (e) => menu(e, col),
  });
  /**
   * A growing column's width as drawn, given to TanStack before a resize starts from it: its
   * own size is only the least it takes.
   * @param {any} c @param {number} width
   */
  const drawnAt = (c, width) => {
    if (!byId.get(c.id)?.grow || layout.sizes?.[c.id] !== undefined) return;
    table.setOptions((/** @type {any} */ o) => ({
      ...o,
      state: { ...o.state, columnSizing: { ...o.state.columnSizing, [c.id]: width } },
    }));
  };
  /** The first column of the caller's, which holds a row's ▸. */
  const firstData = () => shown.find((c) => !String(c.id).startsWith('__'))?.id;

  /** @param {boolean} keep */
  const endEdit = (keep) => {
    const editing = editingRef.current;
    if (!editing) return;
    const c = byId.get(shown[editing.col]?.id), r = source.row(editing.row);
    if (c?.edit && r !== undefined) (keep ? c.edit.keep : c.edit.drop)(r);
    setEditing(null);
    go({ ...editing });
  };
  /**
   * Tab while a cell is edited: keep it and edit the next (or previous) cell that can be, along
   * the row and on to the next one; past the last, the edit just ends.
   * @param {1 | -1} by
   */
  const editNext = (by) => {
    const from = editingRef.current;
    if (!from) return;
    const can = (/** @type {number} */ r, /** @type {number} */ ci) =>
      editable(byId.get(shown[ci]?.id), r);
    const to = nextEditable(from, by, { rows: source.count, cols: shown.length }, can);
    if (!to) return endEdit(true);
    const c = byId.get(shown[from.col]?.id), r = source.row(from.row);
    if (c?.edit && r !== undefined) c.edit.keep(r);
    setAt(to);
    editFocus.current = true;
    setEditing(to);
    if (!auto) virtualizer.scrollToIndex(to.row, { align: 'auto' });
  };
  /** The range from the last one's anchor (or this cell) to this cell. */
  const rangeTo = (/** @type {{ row: number, col: number }} */ to) => {
    const at = atRef.current;
    const anchor = cells.length ? cells[cells.length - 1] : null;
    const rowId = heldRows[to.row]?.id, colId = shown[to.col]?.id;
    if (!rowId || !colId) return;
    const startRow = anchor?.anchorRowId ?? heldRows[at.row]?.id ?? rowId;
    const startCol = anchor?.anchorColumnId ?? shown[at.col]?.id ?? colId;
    setCells([{
      anchorRowId: startRow,
      anchorColumnId: startCol,
      focusRowId: rowId,
      focusColumnId: colId,
    }]);
  };

  /** @param {KeyboardEvent} e */
  const onKey = (e) => {
    const at = atRef.current, editing = editingRef.current;
    const t = /** @type {Element} */ (e.target);
    // A key from a grid inside a row's body is that grid's, but for Escape, which comes back out.
    if (t.closest('.data-grid') !== root.current) {
      if (e.key === 'Escape' && !e.defaultPrevented) {
        const cell = t.closest('.grid-bodycell');
        if (cell instanceof HTMLElement && cell.closest('.data-grid') === root.current) {
          e.preventDefault();
          e.stopPropagation();
          cell.focus();
        }
      }
      return;
    }
    if (editing) {
      // The field's own keys come first: Enter in a tag box adds the tag, Escape closes an
      // open calendar.
      if (e.defaultPrevented) return;
      const k = editKey(e);
      if (k === 'next' || k === 'prev') {
        e.preventDefault();
        e.stopPropagation();
        editNext(k === 'next' ? 1 : -1);
      } else if (k) {
        e.preventDefault();
        e.stopPropagation();
        endEdit(k === 'keep');
      }
      return;
    }
    const handled = () => {
      e.preventDefault();
      e.stopPropagation();
    };
    // The body under an opened row: ↑ to its row, ↓ to the next, Enter into it.
    if (at.col === BODY) {
      if (e.key === 'ArrowUp') return handled(), go({ row: at.row, col: 0 });
      if (e.key === 'ArrowDown') {
        return handled(), go({ row: Math.min(source.count - 1, at.row + 1), col: 0 });
      }
      if (e.key === 'Enter') {
        const inner = root.current?.querySelector(
          `[data-at="${uid}:${at.row}:${BODY}"] .data-grid [tabindex="0"]`,
        );
        if (inner instanceof HTMLElement) handled(), inner.focus();
      }
      return;
    }
    const arrowV = e.key === 'ArrowUp' || e.key === 'ArrowDown';
    const head = at.row === -1;
    // On a tool, Enter and Space press it: the one the keyboard is at, though the focus may
    // not have reached it yet (keys quicker than the drawing).
    if (at.part && (e.key === 'Enter' || e.key === ' ')) {
      handled();
      const tool = root.current?.querySelector(
        `[data-at="${uid}:${at.row}:${at.col}"] [data-part="${at.part}"]`,
      );
      if (e.repeat || !(tool instanceof HTMLElement)) return;
      // A focus still on its way to it is given first: arriving after the click, it would
      // close a menu the tool opens.
      focusNext.current = null;
      tool.focus({ preventScroll: true });
      tool.click();
      return;
    }
    // Left and right go through a cell's tools on their way along the row (S12.20.15).
    if (
      (e.key === 'ArrowLeft' || e.key === 'ArrowRight') && !e.altKey && !e.shiftKey &&
      !e.ctrlKey && !e.metaKey
    ) {
      handled();
      const to = along(at, e.key === 'ArrowLeft' ? -1 : 1, shown.length, stops, isGroupRow(at.row));
      if (to) {
        if (cells.length) setCells([]);
        go(to);
      }
      return;
    }
    if (isData(at.row) && e.altKey && arrowV) {
      if (!drags) return;
      // The grid's key at the list's ends too, where the row stays: let through, the browser
      // takes Alt+↑ and Alt+↓ for a page up or down, and the page scrolls away.
      handled();
      const to = at.row + (e.key === 'ArrowUp' ? -1 : 1);
      if (to < 0 || to >= source.count) return;
      moveRow(at.row, to);
      // The focus follows once the caller's new order is drawn, not before: else it lands on
      // the row that was at that place.
      const col = at.col;
      setTimeout(() => go({ row: to, col }));
      return;
    }
    if (head && e.altKey && e.key === 'ArrowDown') {
      handled();
      const c = shown[at.col];
      // The menu opens under the header it is for, and gives the focus back to it on Escape;
      // the key itself came to the grid.
      const head = root.current?.querySelector(`[data-at="${uid}:-1:${at.col}"]`);
      if (c && head instanceof HTMLElement && !String(c.id).startsWith('__')) {
        // A focus still on its way to this header (the key before was quicker than the
        // drawing) is given now: arriving after the menu opens, it would close it.
        focusNext.current = null;
        head.focus({ preventScroll: true });
        menu(/** @type {any} */ ({ currentTarget: head }), c);
      }
      return;
    }
    const ctrl = e.ctrlKey || e.metaKey;
    if (head && ctrl && e.shiftKey && (e.key === 'ArrowLeft' || e.key === 'ArrowRight')) {
      handled();
      const c = shown[at.col];
      const to = c && !readonly ? moveColumn(c.id, e.key === 'ArrowLeft' ? -1 : 1) : null;
      // The keyboard goes with its column, so the next press moves it on (S12.20.14).
      if (to !== null && to >= 0) go({ row: -1, col: to });
      return;
    }
    if (e.shiftKey && p.onCells && isData(at.row) && e.key.startsWith('Arrow')) {
      // Shift and an arrow grow the range from where it started; the keyboard stays put.
      const last = cells[cells.length - 1];
      const fr = last ? heldRows.findIndex((r) => r.id === last.focusRowId) : at.row;
      const fc = last ? shown.findIndex((c) => c.id === last.focusColumnId) : at.col;
      const to = move(e, { row: fr, col: fc }, { rows: source.count, cols: shown.length, page: 1 });
      if (to && isData(to.row)) handled(), rangeTo(to);
      return;
    }
    // Either case: Caps Lock gives Ctrl+A as 'A'.
    if (ctrl && e.key.toLowerCase() === 'a' && p.onCells) {
      return handled(), table.selectAllCells();
    }
    const page = Math.max(1, Math.floor((scrollEl()?.clientHeight ?? 400) / rowHeight) - 1);
    // ↓ from an opened row goes into its body; ↑ from the row after one, back to the body.
    if (e.key === 'ArrowDown' && isData(at.row) && !ctrl && isOpen(at.row)) {
      return handled(), go({ row: at.row, col: BODY });
    }
    if (e.key === 'ArrowUp' && isData(at.row) && at.row > 0 && !ctrl && isOpen(at.row - 1)) {
      return handled(), go({ row: at.row - 1, col: BODY });
    }
    const to = move(e, at, {
      rows: source.count,
      cols: shown.length,
      page,
      top: topRows.length,
      foot: footRows.length,
    });
    if (to) {
      handled();
      if (cells.length) setCells([]);
      go(to);
      return;
    }
    // A switch in a cell, the one field live at rest (S12.20.13), turns with Space; one the
    // focus is on turns by its own.
    if (e.key === ' ' && !head && isData(at.row) && !t.closest('[role=switch]')) {
      const sw = root.current?.querySelector(
        `[data-at="${uid}:${at.row}:${at.col}"] [role=switch]`,
      );
      if (sw instanceof HTMLElement) {
        handled();
        if (!e.repeat) sw.click();
        return;
      }
    }
    if (e.key === ' ' && ticks && (head || isData(at.row))) {
      handled();
      if (head) p.onSelect?.(tickAll(selection, source.count));
      else tickRow(at.row, e.shiftKey);
      return;
    }
    if (e.key !== 'Enter' && e.key !== 'F2') return;
    const col = shown[at.col];
    if (!head && !isData(at.row)) return;
    if (head) {
      if (e.key === 'F2' || !col?.getCanSort()) return;
      handled();
      col.getToggleSortingHandler()?.(e);
      return;
    }
    const c = byId.get(col?.id);
    if (!readonly && editable(c, at.row)) {
      handled();
      editFocus.current = true;
      setEditing({ ...at });
    } else if (e.key === 'Enter' && opens(source.row(at.row)) && col && col.id === firstData()) {
      handled();
      toggle(at.row);
    }
  };

  const headRows = table.getHeaderGroups().length;
  // A foot may be of the rows shown, a total of those a filter keeps (S12.20.17).
  const topRows = p.top ?? [];
  const footRows = typeof p.foot === 'function' ? p.foot(source.rows ?? []) : p.foot ?? [];
  const isGroupRow = (/** @type {number} */ r) => isData(r) && !!source.isGroup?.(r);
  /**
   * The tools of a place, laid out: a column's header (the column menu's ⋮ among them), a
   * group's header, a total's cell, a row's cell; null where it has none.
   * @param {number} row @param {number} ci @returns {import('./arrange.js').Arranged | null}
   */
  const toolsAt = (row, ci) => {
    const a = placeTools(row, ci);
    return a && (a.start.length || a.content.length || a.end.length) ? a : null;
  };
  /**
   * A filtered column's funnel beside its header's words, its tooltip the filter in words
   * (S12.20.17.1). @param {Column<R> | undefined} c @returns {Tool[]}
   */
  const funnel = (c) => {
    const f = c && on[c.id];
    if (!c || !f || !c.filter) return [];
    const choices = c.filter.choices?.() ?? [];
    const tip = words(c.header, f, (v) => said(choices, v));
    return [{ at: 'content', glyph: 'filter', passive: true, tip, cls: 'tone-accent grid-funnel' }];
  };
  /** @param {number} row @param {number} ci @returns {import('./arrange.js').Arranged | null} */
  const placeTools = (row, ci) => {
    const col = shown[ci], c = byId.get(col?.id);
    if (row === -1) {
      if (!col || String(col.id).startsWith('__')) return null;
      return arrange([...(c?.headTools ?? []), ...funnel(c), menuTool(col)], !!c?.num);
    }
    if (isGroupRow(row)) {
      const g = source.groupAt?.(row);
      return g && p.groupTools ? arrange(p.groupTools(g), false) : null;
    }
    const total = row < -1
      ? topRows[-2 - row]
      : row >= source.count
      ? footRows[row - source.count]
      : undefined;
    if (total !== undefined) return c?.totalTools ? arrange(c.totalTools(total), !!c.num) : null;
    const r = isData(row) ? source.row(row) : undefined;
    return r !== undefined && c?.tools ? arrange(c.tools(r), !!c.num) : null;
  };
  /** How many tools the keys stop at before a cell, and after it. */
  const stops = (/** @type {number} */ row, /** @type {number} */ ci) => {
    const a = toolsAt(row, ci);
    return { before: a?.before.length ?? 0, after: a?.after.length ?? 0 };
  };
  /** A place's content and its tools, the keyboard's part of them marked. */
  const tooled = (
    /** @type {any} */ content,
    /** @type {number} */ row,
    /** @type {number} */ ci,
    /** @type {import('./arrange.js').Arranged | null} */ a,
    quiet = false,
  ) =>
    withTools(content, a, !!byId.get(shown[ci]?.id)?.num && !isGroupRow(row), {
      active: at.row === row && at.col === ci ? at.part ?? 0 : null,
      pick: (part) => {
        const cur = atRef.current;
        if (cur.row !== row || cur.col !== ci || (cur.part ?? 0) !== part) {
          setAt({ row, col: ci, part });
        }
      },
      quiet,
    });
  const openedBefore = (/** @type {number} */ i) => {
    let n = 0;
    for (const k of opened) if ((openAt.current.get(k) ?? Infinity) < i) n++;
    return n;
  };
  const rowCount = headRows + topRows.length + source.count + opened.size + footRows.length;

  /** @param {number} r @param {number} c */
  const cellProps = (r, c) => ({
    'data-at': `${uid}:${r}:${c}`,
    tabIndex: at.row === r && at.col === c && !at.part ? 0 : -1,
    'aria-colindex': c === BODY ? 1 : c + 1,
    onFocus: (/** @type {FocusEvent} */ e) => {
      if (e.target === e.currentTarget && (at.row !== r || at.col !== c || at.part)) {
        setAt({ row: r, col: c });
      }
    },
  });

  /** A row dragged by its handle: the place under the pointer, shown by a line, dropped there. */
  const startRowDrag = (/** @type {PointerEvent} */ e, /** @type {number} */ from) => {
    if (!drags) return;
    e.preventDefault();
    e.stopPropagation();
    const el = /** @type {Element} */ (e.currentTarget);
    el.setPointerCapture?.(e.pointerId);
    // A copy of the row follows the pointer, as the row itself fades where it was.
    const ghost = dragGhost(/** @type {HTMLElement} */ (el.closest('.grid-row')), e, 'y');
    const placeAt = (/** @type {number} */ y) => {
      const el = scrollEl(), box = el?.getBoundingClientRect();
      if (!box || !el) return from;
      const offset = y - box.top + el.scrollTop;
      // Past the last row's end (below the list), it goes last: the row nearest the offset may
      // not be the last while the rows are still measured (a frame late).
      const end = virtualizer.measurementsCache[source.count - 1]?.end;
      if (end !== undefined && offset >= end) return source.count - 1;
      const item = virtualizer.getVirtualItemForOffset(offset);
      if (!item) return offset < headHeight ? 0 : source.count - 1;
      const gap = offset < item.start + item.size / 2 ? item.index : item.index + 1;
      return gap > from ? gap - 1 : gap;
    };
    const onMove = (/** @type {PointerEvent} */ m) => {
      ghost.move(m);
      setDragRow({ from, to: placeAt(m.clientY) });
    };
    const onUp = (/** @type {PointerEvent} */ u) => {
      ghost.drop();
      el.removeEventListener('pointermove', /** @type {any} */ (onMove));
      el.removeEventListener('pointerup', /** @type {any} */ (onUp));
      setDragRow(null);
      const to = placeAt(u.clientY);
      moveRow(from, to);
      const col = at.col;
      setTimeout(() => go({ row: to, col }));
    };
    el.addEventListener('pointermove', /** @type {any} */ (onMove));
    el.addEventListener('pointerup', /** @type {any} */ (onUp));
  };

  /** The cell of the grid's own columns: a row's tick box, or its drag handle. */
  const own = (
    /** @type {string} */ id,
    /** @type {number} */ i,
    /** @type {R | undefined} */ r,
  ) => {
    if (id === TICK) {
      const k = r === undefined ? null : rowKey(r);
      return html`
        <input type="checkbox" class="grid-tick" tabindex="-1"
          disabled=${k === null || (r !== undefined && p.canTick?.(r) === false)}
          aria-label="Select row" checked=${k !== null && isTicked(selection, k)}
          onClick=${(/** @type {MouseEvent} */ e) => {
            e.stopPropagation();
            tickRow(i, e.shiftKey);
          }} />
      `;
    }
    return html`
      <span class="grid-handle" aria-hidden="true"
        onPointerDown=${(/** @type {PointerEvent} */ e) => startRowDrag(e, i)}>⋮⋮</span>
    `;
  };

  /**
   * A frozen row (a total, at the top or the foot): drawn like any row, never edited; the
   * keyboard's as any row (`row`: -2… above, after the rows at the foot), for its tools.
   */
  const frozenRow = (/** @type {R} */ r, /** @type {number} */ index, /** @type {number} */ row) =>
    html`
      <div class="grid-row grid-frozen" role="row" aria-rowindex=${index}>
        ${shown.map((col, ci) => {
          const c = byId.get(col.id);
          const a = toolsAt(row, ci);
          const own = col.id === TICK || col.id === DRAG;
          return html`
            <div class=${`grid-cell${edge(col)}${c?.num ? ' num' : ''}${a ? ' tooled' : ''}`}
              role="gridcell" ...${cellProps(row, ci)} style=${sticky(col)}
              onClick=${() => go({ row, col: ci })}>${own
                ? null
                : tooled(c?.cell ? c.cell(r) : null, row, ci, a)}</div>
          `;
        })}
      </div>
    `;

  /** A group's header: the caller's, or its key and how many rows it holds. */
  const groupLabel = (/** @type {import('./source.js').Group} */ g) =>
    html`<span class="grid-grouplabel">${
      p.group ? p.group(g) : `${g.key} (${g.rows.length})`
    }</span>`;
  /** A group's header row, where it falls among the rows: one cell across the grid. */
  const groupRow = (/** @type {{ index: number, key: any, start: number }} */ it) => {
    const g = /** @type {import('./source.js').Group} */ (source.groupAt?.(it.index));
    const idx = headRows + topRows.length + 1 + it.index + openedBefore(it.index);
    // The keyboard keeps its column across the row; this one cell stands for every column.
    const col = at.row === it.index ? at.col : 0;
    return html`
      <div class="grid-item grid-groupitem" role="presentation" key=${it.key}
        data-index=${it.index}
        ref=${(/** @type {Element | null} */ el) => el && !auto && virtualizer.measureElement(el)}
        style=${auto ? undefined : {
          transform: `translateY(${it.start - virtualizer.options.scrollMargin}px)`,
        }}>
        <div class="grid-row grid-grouprow" role="row" aria-rowindex=${idx}>
          <div class="grid-groupcell" role="gridcell" aria-colspan=${shown.length}
            ...${cellProps(it.index, col)} aria-colindex="1">${tooled(
              groupLabel(g),
              it.index,
              col,
              toolsAt(it.index, col),
            )}</div>
        </div>
      </div>
    `;
  };
  // The header of the group at the top of the view, kept there while any of its rows show:
  // under the grid's header, its foot going no lower than the foot of the group's last row,
  // so that row's going pushes it up and takes it off.
  /** @type {null | { g: import('./source.js').Group, y: number, h: number }} */
  let stuck = null;
  if (source.groupAt && !auto && items.length) {
    const top = (scrollEl()?.scrollTop ?? 0) + headHeight;
    const first = virtualizer.getVirtualItemForOffset(top);
    const g = first ? source.groupAt(first.index) : null;
    const m = virtualizer.measurementsCache;
    if (g && m[g.header] && m[g.header].start < top) {
      const h = m[g.header].size - 1;
      stuck = { g, h, y: Math.min(0, (m[g.last]?.end ?? Infinity) - top - h - 1) };
    }
  }

  const dropLine = dragRow && !auto
    ? (virtualizer.measurementsCache[dragRow.to + (dragRow.to > dragRow.from ? 1 : 0)]?.start ??
      virtualizer.getTotalSize() + headHeight) - headHeight
    : null;
  const headTick = headState(selection, source.count);

  return html`
    <div class=${`data-grid${auto ? ' auto' : ''}${flow ? ' flow' : ''}${
      readonly ? ' read' : ''
    }`} role="grid" ref=${root}
      aria-label=${p.label} aria-rowcount=${rowCount} aria-colcount=${shown.length}
      aria-multiselectable=${p.onCells || ticks ? 'true' : undefined}
      aria-readonly=${readonly ? 'true' : undefined}
      style=${{
        '--grid-cols': template,
        '--grid-row-h': `${rowHeight}px`,
        '--grid-head-h': `${headHeight}px`,
        height: auto || flow ? 'auto' : p.height ?? '100%',
      }}
      onKeyDown=${onKey}>
      <div class="grid-scroll" ref=${scroller}
        onScroll=${source.groupAt ? () => redraw(0) : undefined}>
        <div class="grid-head" role="rowgroup" ref=${head} style=${{
          minWidth: `${minWidth}px`,
        }}>
          <${Header} table=${table} shown=${shown} sticky=${sticky} edge=${edge} at=${at}
            drawnAt=${drawnAt} dragged=${dragCol} dragging=${setDragCol}
            readonly=${readonly}
            leafProps=${(/** @type {number} */ c) => cellProps(-1, c)} move=${moveColumn}
            label=${(/** @type {any} */ c) => c.columnDef.header}
            tooled=${(/** @type {any} */ content, /** @type {number} */ ci) =>
              tooled(content, -1, ci, toolsAt(-1, ci))}
            lead=${(/** @type {any} */ c) =>
              c.id === TICK
                ? html`
                  <input type="checkbox" class="grid-tick" tabindex="-1"
                    aria-label="Select all rows" checked=${headTick === 'all'}
                    ref=${(/** @type {HTMLInputElement | null} */ el) =>
                      el && (el.indeterminate = headTick === 'some')}
                    onClick=${(/** @type {Event} */ e) => {
                      e.stopPropagation();
                      p.onSelect?.(tickAll(selection, source.count));
                    }} />
                `
                : null} />
          ${topRows.map((r, k) => frozenRow(r, headRows + k + 1, -2 - k))}
          ${stuck
            ? html`
              <div class="grid-stuck" aria-hidden="true" style=${{ height: `${stuck.h}px` }}>
                <div class="grid-row grid-grouprow" style=${{
                  minWidth: `${minWidth}px`,
                  height: `${stuck.h}px`,
                  transform: `translateY(${stuck.y}px)`,
                }}>
                  <div class="grid-groupcell">${// A copy over the header scrolled under it: its tools pressed by pointer.
                  tooled(
                    groupLabel(stuck.g),
                    stuck.g.header,
                    0,
                    toolsAt(stuck.g.header, 0),
                    true,
                  )}</div>
                </div>
              </div>
            `
            : null}
        </div>
        ${source.failed
          ? html`
            <div class="grid-row grid-status" role="row">
              <div role="gridcell"
                class="grid-bodycell">These rows did not load: ${String(
                  /** @type {any} */ (source.failed)?.message ?? source.failed,
                )}. <button type="button" class="btn sm" onClick=${() =>
                  source.retry?.()}>Try Again</button></div>
            </div>
          `
          // Empty: a list held whole, or one read in blocks whose first answer had no rows.
          : !source.count && (source.rows || source.opened)
          ? html`
            <div class="grid-row grid-status" role="row">
              <div role="gridcell"
                class="grid-bodycell dim">${p.empty ?? 'Nothing here.'}</div>
            </div>
          `
          : null}
        <div class=${`grid-sizer${auto ? ' flow' : ''}`} role="presentation" ref=${sizer}
          style=${{
            height: auto ? undefined : `${virtualizer.getTotalSize()}px`,
            minWidth: `${minWidth}px`,
          }}>
          ${dropLine !== null
            ? html`<div class="grid-droprow" style=${{ top: `${dropLine}px` }}></div>`
            : null}
          ${items.map((it) => {
            if (source.isGroup?.(it.index)) return groupRow(it);
            const r = source.row(it.index);
            const k = r === undefined ? null : rowKey(r);
            const open = k !== null && opened.has(k);
            if (open) openAt.current.set(/** @type {string} */ (k), it.index);
            const idx = headRows + topRows.length + 1 + it.index + openedBefore(it.index);
            const trow = heldRows[it.index];
            let anchors = false;
            const drawn = shown.map((col, ci) => {
              const c = byId.get(col.id);
              const ed = editing && editing.row === it.index && editing.col === ci;
              /** @type {Record<string, any>} */
              const style = { ...sticky(col) };
              // A merged cell's rows: from its first (`from`), `rows` of them; `shown` the ones
              // from this row on, which a screen reader is told of.
              let span = 1, rows = 1, from = it.index, left = 1;
              if (spanIndex && trow) {
                const ix = spanIndex.columnIndexes[col.id];
                const cs = spanIndex.colSpans[it.index]?.[ix] ?? 1;
                if (cs === 0) return null;
                span = cs;
                const rs = spanIndex.rowSpans[col.id]?.[it.index] ?? 1;
                if (rs === 0) {
                  // Covered from a row above. When that row isn't drawn, the first row drawn
                  // draws the merged cell, where it is: no other row does.
                  let a = it.index;
                  while (a > 0 && spanIndex.rowSpans[col.id][a] === 0) a--;
                  if (a >= firstDrawn || it.index !== firstDrawn) {
                    return html`
                      <div class="grid-cell covered" role="presentation"
                        style=${{ ...style, gridColumn: `span ${span}` }}></div>
                    `;
                  }
                  from = a;
                  rows = spanIndex.rowSpans[col.id][a];
                  left = rows - (it.index - a);
                } else rows = left = rs;
              }
              if (span > 1) style.gridColumn = `span ${span}`;
              if (rows > 1) {
                let h = -1, lift = 0;
                for (let j = 0; j < rows; j++) h += sizeOf(from + j);
                for (let j = from; j < it.index; j++) lift += sizeOf(j);
                // As tall as the rows it spans, yet taking only its own row's height in the
                // row's grid, so the rows below keep theirs and it is drawn over them; drawn
                // by a later row, lifted to its first row's place.
                style.height = `${h}px`;
                style.marginBottom = `${sizeOf(it.index) - 1 - h}px`;
                if (lift) style.transform = `translateY(${-lift}px)`;
                anchors = true;
              }
              const tcell = trow && p.onCells ? trow.getVisibleCellsByColumnId()[col.id] : null;
              const sel = tcell?.getIsSelected() ? tcell.getSelectionEdges() : null;
              const err = c?.edit?.error && r !== undefined ? c.edit.error(r) : null;
              const a = ed || col.id === TICK || col.id === DRAG ? null : toolsAt(it.index, ci);
              const cls = [
                'grid-cell' + edge(col),
                col.id === firstData() && 'lead',
                col.id === dragCol && 'dragging',
                c?.num && 'num',
                ed && 'editing',
                tcell && !ed && 'ranges',
                rows > 1 && 'spans',
                sel && 'sel',
                sel?.top && 'st',
                sel?.bottom && 'sb',
                sel?.left && 'sl',
                sel?.right && 'sr',
                err && 'bad',
                a && 'tooled',
              ].filter(Boolean).join(' ');
              return html`
                <div class=${cls} role="gridcell" ...${cellProps(it.index, ci)} style=${style}
                  aria-colspan=${span > 1 ? span : undefined}
                  aria-rowspan=${left > 1 ? left : undefined}
                  aria-selected=${p.onCells
                    ? String(!!sel)
                    : ticks && k !== null
                    ? String(isTicked(selection, k))
                    : undefined}
                  aria-invalid=${err ? 'true' : undefined} data-tip=${err ?? undefined}
                  aria-readonly=${c?.edit && r !== undefined && !editable(c, it.index)
                    ? 'true'
                    : undefined}
                  onMouseDown=${tcell ? tcell.getSelectionStartHandler() : undefined}
                  onMouseEnter=${tcell ? tcell.getSelectionExtendHandler() : undefined}
                  onClick=${() => {
                    // A click in the cell's field (its calendar too) is the field's.
                    const cur = editingRef.current;
                    if (cur && cur.row === it.index && cur.col === ci) return;
                    go({ row: it.index, col: ci });
                  }}
                  onDblClick=${() =>
                    !readonly && editable(c, it.index) &&
                    ((editFocus.current = true), setEditing({ row: it.index, col: ci }))}
                  onFocusOut=${ed
                    ? (/** @type {FocusEvent} */ e) => {
                      const to = /** @type {Node | null} */ (e.relatedTarget);
                      const box = /** @type {Element} */ (e.currentTarget);
                      // Only this cell's edit: Tab may have moved the edit on already.
                      const cur = editingRef.current;
                      if (!cur || cur.row !== it.index || cur.col !== ci) return;
                      if (!to || !box.contains(to)) endEdit(true);
                    }
                    : undefined}>
                  ${col.id === TICK || col.id === DRAG ? own(col.id, it.index, r) : html`
                    ${col.id === firstData() && opens(r)
                      ? html`
                        <span class="grid-toggle" aria-hidden="true"
                          onMouseDown=${(/** @type {Event} */ e) => e.preventDefault()}
                          onClick=${(/** @type {Event} */ e) => {
                            // The pointer's shortcut for Enter on the cell: a screen reader
                            // hears the row open or closed, not a toggle's name with the
                            // cell's words, and the focus stays in the cell (S12.20.14).
                            e.stopPropagation();
                            go({ row: it.index, col: ci });
                            toggle(it.index);
                          }}>${open ? '▾' : '▸'}</span>
                      `
                      : null}
                    ${r === undefined
                      ? col.id === firstData() ? html`<span class="dim">Loading…</span>` : null
                      : ed && c?.edit
                      ? c.edit.draw(r)
                      : c?.cell && rows > 1
                      // A merged cell's label stays at the top of what shows of it.
                      ? html`<span class="grid-spanlabel">${c.cell(r)}</span>`
                      : c?.cell
                      ? tooled(c.cell(r), it.index, ci, a)
                      : tooled(null, it.index, ci, a)}
                  `}
                </div>
              `;
            });
            const rowCls = [
              'grid-row',
              r === undefined && 'loading',
              open && 'open',
              ticks && k !== null && isTicked(selection, k) && 'ticked',
              // The page's own mark for a row, such as one closed and drawn dim.
              r !== undefined && p.rowClass?.(r),
            ].filter(Boolean).join(' ');
            return html`
              <div class=${`grid-item${anchors ? ' anchors' : ''}${
                dragRow?.from === it.index ? ' dragging' : ''
              }`}
                role="presentation" key=${it.key} data-index=${it.index}
                ref=${(/** @type {Element | null} */ el) =>
                  el && !auto && virtualizer.measureElement(el)}
                style=${auto ? undefined : {
                  transform: `translateY(${it.start - virtualizer.options.scrollMargin}px)`,
                }}>
                <div class=${rowCls} role="row" aria-rowindex=${idx}
                  data-id=${k ?? undefined} aria-expanded=${opens(r) ? String(open) : undefined}>
                  ${drawn}
                </div>
                ${open && opens(r)
                  ? html`
                    <div class="grid-row grid-body" role="row" aria-rowindex=${idx + 1}>
                      <div class="grid-bodycell" role="gridcell" aria-colspan=${shown.length}
                        ...${cellProps(it.index, BODY)}>${body?.(/** @type {R} */ (r))}</div>
                    </div>
                  `
                  : null}
              </div>
            `;
          })}
        </div>
        ${footRows.length
          ? html`<div class="grid-foot" role="rowgroup" ref=${foot} style=${{
            minWidth: `${minWidth}px`,
          }}>
              ${
            footRows.map((r, k) =>
              frozenRow(r, rowCount - footRows.length + k + 1, source.count + k)
            )
          }
            </div>`
          : null}
      </div>
    </div>
  `;
}
