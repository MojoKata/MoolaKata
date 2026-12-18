// A data grid's header (#680): a row per level of grouped columns, the leaves on the last; a
// click or Enter sorts, the edge drags to a new width, the label drags along its group to a new
// place, and the ⋮ (a tool, S12.20.15, or Alt+↓) opens the column's menu: sort, pin, hide, show,
// move. The header's tools are drawn by the grid (`tooled`), the ⋮ among them.
import { useRef, useState } from 'preact/hooks';
import { html } from '../html.js';
import { openMenu } from '../menu.js';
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
 * The menu of a column's header: sort, pin, hide, the hidden columns shown again, and moves.
 * @param {Event} e @param {any} column @param {{ table: any, shown: any[], label: (c: any) => string,
 *   move: (id: string, by: number) => void }} o
 */
export function columnMenu(e, column, o) {
  const items = [];
  if (column.getCanSort()) {
    items.push(
      { label: 'Sort Ascending', onSelect: () => column.toggleSorting(false) },
      { label: 'Sort Descending', onSelect: () => column.toggleSorting(true) },
    );
    if (column.getIsSorted()) {
      items.push({
        label: 'Clear Sort',
        onSelect: () => column.clearSorting(),
      });
    }
  }
  const pin = column.getIsPinned();
  if (pin !== 'start') items.push({ label: 'Pin to Start', onSelect: () => column.pin('start') });
  if (pin !== 'end') items.push({ label: 'Pin to End', onSelect: () => column.pin('end') });
  if (pin) items.push({ label: 'Unpin', onSelect: () => column.pin(false) });
  const sib = siblings(column, o.shown), at = sib.indexOf(column);
  if (at > 0) items.push({ label: 'Move Left', onSelect: () => o.move(column.id, -1) });
  if (at >= 0 && at < sib.length - 1) {
    items.push({ label: 'Move Right', onSelect: () => o.move(column.id, 1) });
  }
  if (column.getCanHide()) {
    items.push({
      label: 'Hide Column',
      onSelect: () => column.toggleVisibility(false),
    });
  }
  for (const c of o.table.getAllLeafColumns()) {
    if (!c.getIsVisible() && !String(c.id).startsWith('__')) {
      items.push({ label: `Show ${o.label(c)}`, onSelect: () => c.toggleVisibility(true) });
    }
  }
  openMenu(/** @type {any} */ (e), items);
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
