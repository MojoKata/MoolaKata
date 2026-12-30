// A data grid's header (#680): a row per level of grouped columns, the leaves on the last; a
// click or Enter sorts, the edge drags to a new width, the label drags along its group to a new
// place, and the ⋮ (a tool, S12.20.15, or Alt+↓) opens the column's menu: sort, pin, move, and
// the grid's Reset and Columns. The header's tools are drawn by the grid (`tooled`), the ⋮ among them.
import { useRef, useState } from 'preact/hooks';
import { html } from '../html.js';
import { dragGhost, dropPlace } from './order.js';

/**
 * The columns a header may move among: its siblings in its group and its pinned region.
 * @param {any} column @param {any[]} shown the visible leaves in drawn order
 */
export function siblings(column, shown) {
  const region = column.getIsPinned() || 'center';
  return shown.filter((c) =>
    (c.getIsPinned() || 'center') === region && c.parent?.id === column.parent?.id &&
    !String(c.id).startsWith('__')
  );
}

/**
 * The menu of a column's header (S12.20.4): sort that column, and move or pin it (Move); then, for the whole
 * grid, Reset (its columns, its sort, or all of these, back to the screen's own) and Columns
 * (each shown or hidden, the menu staying open). Its items read in sentence case.
 * Filter and Filters (S12.20.17) come with the column's own items. The menu is built again each
 * time it draws (`now`), so a filter changed in it shows at once.
 * @param {Event} e @param {any} column @param {{ table: any, shown: any[], label: (c: any) => string,
 *   move: (id: string, by: number) => void, order: string[],
 *   now: () => { filter: import('../menu.js').Item[],
 *     reset: { columns: (() => void) | null, filters?: (() => void) | null,
 *       sorting: (() => void) | null } } }} o
 */
export function columnMenu(e, column, o) {
  // The kit's menus load at their first use, not with the grid (S17.3.4).
  const at = /** @type {any} */ ({ currentTarget: e.currentTarget });
  import('../menu.js').then((m) => m.openMenu(at, () => columnItems(column, o)));
}

/** @param {any} column @param {Parameters<typeof columnMenu>[2]} o */
function columnItems(column, o) {
  /** @type {import('../menu.js').Item[]} */
  const items = [];
  if (column.getCanSort()) {
    items.push(
      { label: 'Sort ascending', icon: 'sort-asc', onSelect: () => column.toggleSorting(false) },
      { label: 'Sort descending', icon: 'sort-desc', onSelect: () => column.toggleSorting(true) },
    );
  }
  // Moving and pinning, together in a submenu, each shown off with why where it can't be done.
  const pin = column.getIsPinned();
  const sib = siblings(column, o.shown), at = sib.indexOf(column);
  /** @param {string} label @param {string} icon @param {string | null} why @param {() => void} run */
  const step = (label, icon, why, run) =>
    why ? { label, icon, disabled: true, why } : { label, icon, onSelect: run };
  items.push({
    label: 'Move',
    icon: 'move',
    sub: () => [
      step(
        'Move left',
        'arrow-left',
        at > 0 ? null : 'First among its neighbors',
        () => o.move(column.id, -1),
      ),
      step(
        'Move right',
        'arrow-right',
        at >= 0 && at < sib.length - 1 ? null : 'Last among its neighbors',
        () => o.move(column.id, 1),
      ),
      { divider: true },
      step(
        'Pin left',
        'pin-left',
        pin === 'start' ? 'Pinned left already' : null,
        () => column.pin('start'),
      ),
      step(
        'Pin right',
        'pin-right',
        pin === 'end' ? 'Pinned right already' : null,
        () => column.pin('end'),
      ),
      step('Unpin', 'unpin', pin ? null : 'Not pinned', () => column.pin(false)),
    ],
  });
  const { filter, reset } = o.now();
  const { columns, filters, sorting } = reset;
  items.push(
    ...(filter.length ? [{ divider: true }, ...filter] : []),
    { divider: true },
    {
      label: 'Reset',
      icon: 'reset',
      sub: () => [
        resetItem('Columns', columns, 'The columns are as the screen sets them'),
        ...(filters !== undefined ? [resetItem('Filters', filters, 'No filter is in force')] : []),
        resetItem('Sorting', sorting, 'The sort is as the screen sets it'),
        { divider: true },
        resetItem(
          'All of these',
          columns || filters || sorting ? () => (columns?.(), filters?.(), sorting?.()) : null,
          'Everything is as the screen sets it',
        ),
      ],
    },
    { label: 'Columns', icon: 'columns', sub: () => columnChecks(o) },
  );
  return items;
}

/** A reset, shown off with why where there is nothing to reset. @param {string} label
 * @param {(() => void) | null} run @param {string} why */
const resetItem = (label, run, why) =>
  run ? { label, onSelect: run } : { label, disabled: true, why };

/**
 * Each column a person may show or hide, in the order drawn (pinned to the start first, then
 * the rest, then pinned to the end); its own (the tick box, the drag handle) and those with no
 * header (a column of row tools) are the grid's and aren't listed.
 * @param {{ table: any, label: (c: any) => string, order: string[] }} o
 */
function columnChecks(o) {
  const all = o.table.getAllLeafColumns().filter((/** @type {any} */ c) =>
    !String(c.id).startsWith('__') && o.label(c)
  );
  const rank = (/** @type {any} */ c) => ({ start: 0, end: 2 })[c.getIsPinned()] ?? 1;
  const place = (/** @type {any} */ c) => {
    const i = o.order.indexOf(c.id);
    return i < 0 ? all.indexOf(c) : i;
  };
  const listed = [...all].sort((a, b) => rank(a) - rank(b) || place(a) - place(b));
  const shown = listed.filter((c) => c.getIsVisible()).length;
  return listed.map((c) => {
    const on = c.getIsVisible();
    const why = !c.getCanHide()
      ? 'Always shown'
      : on && shown === 1
      ? 'A grid shows at least one column'
      : null;
    return {
      label: o.label(c),
      check: on,
      disabled: !!why,
      why: why ?? undefined,
      onToggle: () => c.toggleVisibility(!on),
    };
  });
}

/**
 * @param {{ table: any, shown: any[], label: (c: any) => string, sticky: (c: any) => any,
 *   leafProps: (c: number) => any, at: { row: number, col: number },
 *   move: (id: string, to: number) => void,
 *   lead: (c: any) => any, edge: (c: any) => string, readonly: boolean,
 *   drawnAt: (c: any, width: number) => void, dragged: string | null,
 *   dragging: (id: string | null) => void, tooled: (content: any, col: number) => any }} p
 */
export function Header(p) {
  const { table, shown } = p;
  const drag = useRef(
    /** @type {null | { id: string, x: number, on: boolean, ghost?: ReturnType<typeof dragGhost> }} */ (
      null
    ),
  );
  // The click that ends a drag is not a sort.
  const dragged = useRef(false);
  const [mark, setMark] = useState(/** @type {null | { left: number }} */ (null));
  const regions = ['Start', 'Center', 'End'];
  const levels = table.getHeaderGroups().length;

  /** @param {PointerEvent} e @param {any} column */
  const down = (e, column) => {
    if (p.readonly || e.button !== 0 || String(column.id).startsWith('__')) return;
    const t = /** @type {Element} */ (e.target);
    if (t.closest('.grid-resize, .grid-tool')) return;
    drag.current = { id: column.id, x: e.clientX, on: false };
    /** @type {Element} */ (e.currentTarget).setPointerCapture?.(e.pointerId);
  };
  /** The siblings' header cells, as [left, right] spans, and the place the pointer is at. */
  const placeAt = (/** @type {number} */ x, /** @type {any} */ column) => {
    const sib = siblings(column, shown);
    const spans = sib.map((c) => {
      const el = document.querySelector(`[data-col-id="${table.options.meta?.uid}:${c.id}"]`);
      const r = el?.getBoundingClientRect() ?? { left: 0, right: 0 };
      return /** @type {[number, number]} */ ([r.left, r.right]);
    });
    return { sib, spans, to: dropPlace(spans, x, sib.indexOf(column)) };
  };
  /** @param {PointerEvent} e @param {any} column */
  const moved = (e, column) => {
    const d = drag.current;
    if (!d) return;
    if (!d.on && Math.abs(e.clientX - d.x) < 5) return;
    if (!d.on) {
      // A copy of the header follows the pointer from here on, the column faded where it is.
      d.ghost = dragGhost(/** @type {HTMLElement} */ (e.currentTarget), e, 'x');
      p.dragging(column.id);
    }
    d.on = true;
    d.ghost?.move(e);
    const { spans, to, sib } = placeAt(e.clientX, column);
    const from = sib.indexOf(column);
    const gap = to >= from ? to + 1 : to;
    const host = /** @type {Element} */ (e.currentTarget).closest('.grid-head');
    const left = (gap < spans.length ? spans[gap][0] : spans[spans.length - 1][1]) -
      (host?.getBoundingClientRect().left ?? 0);
    setMark({ left });
  };
  /** @param {PointerEvent} e @param {any} column */
  const up = (e, column) => {
    const d = drag.current;
    drag.current = null;
    d?.ghost?.drop();
    if (d?.on) p.dragging(null);
    setMark(null);
    if (!d?.on) return;
    dragged.current = true;
    setTimeout(() => (dragged.current = false));
    const { sib, to } = placeAt(e.clientX, column);
    p.move(column.id, to - sib.indexOf(column));
  };

  /** A resize starts from the width the column is drawn at (a growing one's may be more). */
  const resize = (/** @type {Event} */ e, /** @type {any} */ h) => {
    // The button let go off the edge makes a click on the header, which isn't a sort: kept
    // off until the release has been heard, as after a drag.
    dragged.current = true;
    const done = () => {
      removeEventListener('mouseup', done, true);
      removeEventListener('touchend', done, true);
      setTimeout(() => (dragged.current = false));
    };
    addEventListener('mouseup', done, true);
    addEventListener('touchend', done, true);
    const cell = /** @type {Element} */ (e.currentTarget).closest('.grid-hcell');
    if (cell instanceof HTMLElement) p.drawnAt(h.column, cell.offsetWidth);
    h.getResizeHandler()(e);
  };

  return html`
    ${Array.from({ length: levels }, (_, level) => {
      const leaves = level === levels - 1;
      const headers = regions.flatMap((r) => table[`get${r}HeaderGroups`]()[level]?.headers ?? []);
      let col = 0;
      return html`
        <div class="grid-row grid-hrow" role="row" aria-rowindex=${level + 1}>
          ${headers.map((h) => {
            const first = col;
            col += h.colSpan;
            if (!leaves) {
              const lead = h.getLeafHeaders()[0]?.column;
              return html`
                <div class=${`grid-hcell grid-group${h.isPlaceholder ? ' empty' : ''}`}
                  role="columnheader" aria-colindex=${first + 1} aria-colspan=${h.colSpan}
                  style=${{ gridColumn: `span ${h.colSpan}`, ...(lead ? p.sticky(lead) : {}) }}>
                  ${h.isPlaceholder
                    ? null
                    : html`<span class="grid-hlabel">${h.column.columnDef.header}</span>`}
                </div>
              `;
            }
            const c = h.column, s = c.getIsSorted();
            const own = String(c.id).startsWith('__');
            return html`
              <div class=${`grid-hcell${c.columnDef.meta?.num ? ' num' : ''}${s ? ' sorted' : ''}${
                p.edge(c)
              }${p.dragged === c.id ? ' dragging' : ''}`}
                role="columnheader" data-col-id=${`${table.options.meta?.uid}:${c.id}`}
                data-help=${c.columnDef.meta?.help}
                ...${p.leafProps(first)} style=${p.sticky(c)}
                aria-label=${own || typeof c.columnDef.header !== 'string'
                  ? undefined
                  // Named by its words alone: a screen reader says a cell's column by it, and
                  // the header's tools (its ⋮ among them) would join every cell's (S12.20.14).
                  : c.columnDef.header}
                aria-sort=${s === 'asc' ? 'ascending' : s === 'desc' ? 'descending' : undefined}
                onClick=${c.getCanSort()
                  ? (/** @type {Event} */ e) => !dragged.current && c.getToggleSortingHandler()(e)
                  : undefined}
                onPointerDown=${(/** @type {PointerEvent} */ e) => down(e, c)}
                onPointerMove=${(/** @type {PointerEvent} */ e) => moved(e, c)}
                onPointerUp=${(/** @type {PointerEvent} */ e) => up(e, c)}>
                ${own ? p.lead(c) : p.tooled(
                  html`
                    <span class="grid-hlabel">${c.columnDef.header}</span>
                    ${s
                      ? html`<span class="grid-sort" aria-hidden="true">${
                        s === 'asc' ? '▲' : '▼'
                      }</span>`
                      : null}
                  `,
                  first,
                )}
                ${c.getCanResize() && !own && !p.readonly
                  ? html`
                    <span class=${`grid-resize${c.getIsResizing() ? ' on' : ''}`} aria-hidden="true"
                      onMouseDown=${(/** @type {Event} */ e) => resize(e, h)}
                      onTouchStart=${(/** @type {Event} */ e) => resize(e, h)}
                      onClick=${(/** @type {Event} */ e) => e.stopPropagation()}></span>
                  `
                  : null}
              </div>
            `;
          })}
          ${leaves && mark
            ? html`<span class="grid-dropmark" style=${{ left: `${mark.left}px` }}></span>`
            : null}
        </div>
      `;
    })}
  `;
}
