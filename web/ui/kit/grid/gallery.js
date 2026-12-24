// A gallery of cards (requirements S12.2.11, #932): a long list drawn as cards wrapped into
// rows, as many to a row as the width holds, only the rows in view drawn. It reads its rows
// through the grid's row sources (held whole, or a block at a time as they come into view), and
// scrolls with the page as a flowing grid does (S12.20.16.2): the scrollbar covers every card.
import './env.js';
import { useEffect, useLayoutEffect, useMemo, useReducer, useRef, useState } from 'preact/hooks';
import {
  elementScroll,
  measureElement,
  observeElementOffset,
  observeElementRect,
  Virtualizer,
} from '@tanstack/virtual-core';
import { html } from '../html.js';
import { flowMargin, ownId, scrollParent } from './grid.js';

/**
 * @template R
 * @param {{ label: string, source: import('./source.js').RowSource<R>,
 *   rowKey?: (row: R) => string, card: (row: R) => any, placeholder?: () => any,
 *   min?: number, gap?: number, rowHeight?: number, empty?: any }} p
 */
export function Gallery(p) {
  const min = p.min ?? 170, gap = p.gap ?? 14, rowHeight = p.rowHeight ?? 210;
  const box = useRef(/** @type {HTMLDivElement | null} */ (null));
  const page = useRef(/** @type {HTMLElement | null} */ (null));
  const [, redraw] = useReducer((n) => n + 1, 0);
  const [width, setWidth] = useState(0);
  const { source } = p;
  // A card's key, drawn as its `data-id` as a grid's row's is (S17.3.10).
  const rowKey = p.rowKey ?? ownId;
  // As many cards to a row as the width holds, each at least `min` wide.
  const perRow = Math.max(1, Math.floor((width + gap) / (min + gap)));
  const rows = Math.ceil(source.count / perRow);
  const virtualizer = useMemo(
    () =>
      new Virtualizer({
        count: 0,
        getScrollElement: () => page.current,
        estimateSize: () => rowHeight + gap,
        scrollToFn: elementScroll,
        observeElementRect,
        observeElementOffset,
        measureElement,
        overscan: 2,
        useAnimationFrameWithResizeObserver: true,
        onChange: () => redraw(0),
      }),
    [],
  );
  virtualizer.setOptions({
    ...virtualizer.options,
    count: rows,
    scrollMargin: flowMargin(page.current, box.current),
  });
  useLayoutEffect(() => {
    page.current = scrollParent(box.current);
    const seen = new ResizeObserver(() => setWidth(box.current?.clientWidth ?? 0));
    if (box.current) seen.observe(box.current);
    setWidth(box.current?.clientWidth ?? 0);
    return () => seen.disconnect();
  }, []);
  useLayoutEffect(() => virtualizer._didMount(), []);
  useLayoutEffect(() => virtualizer._willUpdate());
  useEffect(() => source.listen(() => redraw(0)), [source]);
  const items = virtualizer.getVirtualItems();
  // The cards of the rows in view, asked for: a block at a time where the server holds them.
  useEffect(() => {
    if (!source.count) source.want(0, 0);
    else if (items.length) {
      source.want(
        items[0].index * perRow,
        Math.min(source.count - 1, (items[items.length - 1].index + 1) * perRow - 1),
      );
    }
  });
  if (source.count === 0 && p.empty && !('loading' in source && source.loading)) {
    return html`<div ref=${box}>${p.empty}</div>`;
  }
  const margin = virtualizer.options.scrollMargin;
  return html`
    <div class="gallery" ref=${box} role="list" aria-label=${p.label}
      style=${{ height: `${virtualizer.getTotalSize()}px` }}>
      ${items.map((v) => {
        const first = v.index * perRow;
        const cards = [];
        for (let i = first; i < Math.min(source.count, first + perRow); i++) {
          const row = source.row(i);
          const k = row === undefined ? undefined : rowKey(row);
          cards.push(html`
            <div role="listitem" key=${k ?? `at${i}`} data-id=${k}>${row === undefined
              ? p.placeholder?.() ?? null
              : p.card(row)}</div>
          `);
        }
        return html`
          <div class="gallery-row" key=${v.key} data-index=${v.index} ref=${(
            /** @type {Element | null} */ el,
          ) => el && virtualizer.measureElement(el)}
            style=${{
              gridTemplateColumns: `repeat(${perRow}, minmax(0, 1fr))`,
              gap: `${gap}px`,
              paddingBottom: `${gap}px`,
              transform: `translateY(${v.start - margin}px)`,
            }}>${cards}</div>
        `;
      })}
    </div>
  `;
}
