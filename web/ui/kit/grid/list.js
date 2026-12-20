// A list without a header (requirements S12.20.18): a picker's options or a long menu's items,
// read through the grid's row sources (held whole, or a block at a time) and drawn by the same
// virtual rows, only those in view; as tall as its rows up to ten, never past the room given,
// then scrolling. Its role is where it is used: a listbox under a picker's field, a menu.
// Type down (S12.1.3, kit/typing.js) moves its highlight; past the rows held, the server finds
// the next match. Read by a picker the first time one opens: the virtual rows aren't part of
// any page's first screen.
import './env.js';
import { useEffect, useLayoutEffect, useMemo, useReducer, useRef } from 'preact/hooks';
import {
  elementScroll,
  observeElementOffset,
  observeElementRect,
  Virtualizer,
} from '@tanstack/virtual-core';
import { html } from '../html.js';
import { MAX_ROWS } from '../typing.js';

/**
 * The rows, each `draw`n with how much of its words type down marks.
 * @template R
 * @param {{ id: string, role: 'listbox' | 'menu', label?: string, labelledBy?: string,
 *   source: import('./source.js').RowSource<R>, rowKey: (row: R) => string,
 *   draw: (row: R, mark: number) => any, active: number, chosen?: (row: R) => boolean,
 *   mark?: (i: number) => number, onPick: (i: number, row: R) => void,
 *   onHover?: (i: number) => void, rowHeight?: number, room?: number }} p
 */
export function Rows(p) {
  const rowHeight = p.rowHeight ?? 34;
  const scroll = useRef(/** @type {HTMLDivElement | null} */ (null));
  const [, redraw] = useReducer((n) => n + 1, 0);
  const virtualizer = useMemo(
    () =>
      new Virtualizer({
        count: 0,
        getScrollElement: () => scroll.current,
        estimateSize: () => rowHeight,
        scrollToFn: elementScroll,
        observeElementRect,
        observeElementOffset,
        overscan: 6,
        // Its first frame already draws the rows in view, before the list is measured.
        initialRect: { width: 0, height: MAX_ROWS * rowHeight },
        onChange: () => redraw(0),
      }),
    [],
  );
  const { source } = p;
  virtualizer.setOptions({
    ...virtualizer.options,
    count: source.count,
    getItemKey: (i) => {
      const r = source.row(i);
      return r === undefined ? i : p.rowKey(r);
    },
  });
  useLayoutEffect(() => virtualizer._didMount(), []);
  useLayoutEffect(() => virtualizer._willUpdate());
  useEffect(() => source.listen(() => redraw(0)), [source]);
  const items = virtualizer.getVirtualItems();
  useEffect(() => {
    if (!source.count) source.want(0, 0);
    else if (items.length) source.want(items[0].index, items[items.length - 1].index);
  });
  // The highlighted row kept in view as the keys move it; one the pointer rests on is in view
  // already, and scrolling to it would move the list under the pointer.
  const hovered = useRef(-1);
  useEffect(() => {
    if (p.active >= 0 && p.active !== hovered.current) {
      virtualizer.scrollToIndex(p.active, { align: 'auto' });
    }
  }, [p.active]);
  const tall = Math.min(source.count, MAX_ROWS) * rowHeight;
  const height = p.room ? Math.min(tall, Math.max(rowHeight, p.room)) : tall;
  const item = p.role === 'listbox' ? 'option' : 'menuitem';
  return html`
    <div class="list-rows" role=${p.role} id=${p.id} aria-label=${p.label}
      aria-labelledby=${p.labelledBy} ref=${scroll}
      style=${{ height: `${height}px` }}>
      <div class="list-sizer" style=${{ height: `${virtualizer.getTotalSize()}px` }}>
        ${items.map((v) => {
          const row = source.row(v.index);
          const on = v.index === p.active;
          return html`
            <div key=${v.key} id=${`${p.id}-${v.index}`} role=${item} data-key=${String(v.key)}
              class=${'list-row' + (on ? ' active' : '') + (row === undefined ? ' loading' : '')}
              aria-selected=${p.role === 'listbox' ? String(!!(row && p.chosen?.(row))) : undefined}
              aria-setsize=${source.count} aria-posinset=${v.index + 1}
              style=${{ height: `${rowHeight}px`, transform: `translateY(${v.start}px)` }}
              onMouseDown=${(/** @type {MouseEvent} */ e) => e.preventDefault()}
              onMouseMove=${() => {
                if (on) return;
                hovered.current = v.index;
                p.onHover?.(v.index);
              }}
              onClick=${() => row !== undefined && p.onPick(v.index, row)}>${row === undefined
                ? 'Loading…'
                : p.draw(row, p.mark?.(v.index) ?? 0)}${// The chosen one ticked, its tick no part of its name: aria-selected says it.
              row !== undefined && p.chosen?.(row)
                ? html`<span class="list-tick" aria-hidden="true">✓</span>`
                : null}</div>
          `;
        })}
      </div>
    </div>
  `;
}
