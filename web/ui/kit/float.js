// A field's popup (a calendar, a time picker, a tag list) drawn in the browser's top layer, so no
// box it sits in clips it: a grid's cell, a list that scrolls, a dialog (S17.3.10.7). It stays
// where it is among the page's elements, so the focus, the keys and every "is it inside?" check
// are still its field's.
import { useLayoutEffect } from 'preact/hooks';

/**
 * Where a popup goes: under its field, or above it where the window has no room below and has
 * above; its start at the field's, moved in to stay in the window.
 * @param {{ left: number, top: number, bottom: number }} at  the field's box
 * @param {{ width: number, height: number }} size  the popup's
 * @param {{ width: number, height: number }} view  the window's
 * @param {number} [gap]
 * @returns {{ left: number, top: number }}
 */
export function placeFloat(at, size, view, gap = 4) {
  const below = at.bottom + gap, above = at.top - gap - size.height;
  const top = below + size.height > view.height && above >= 0 ? above : below;
  const left = Math.max(0, Math.min(at.left, view.width - size.width));
  return { left, top };
}

/**
 * Shows `pop` (drawn with `popover="manual"` and the `float` class) in the top layer while
 * `open`, against `anchor`, and keeps it there as anything scrolls, the window changes size or
 * the popup does. `match`: as wide as its field.
 * @param {{ current: HTMLElement | null }} anchor
 * @param {{ current: HTMLElement | null }} pop
 * @param {boolean} open
 * @param {{ match?: boolean }} [o]
 */
export function useFloat(anchor, pop, open, { match = false } = {}) {
  useLayoutEffect(() => {
    const el = pop.current, at = anchor.current;
    if (!open || !el || !at) return;
    if (!el.matches(':popover-open')) el.showPopover();
    let frame = 0;
    const place = () => {
      frame = 0;
      const r = at.getBoundingClientRect();
      if (match) el.style.width = `${r.width}px`;
      const p = placeFloat(r, { width: el.offsetWidth, height: el.offsetHeight }, {
        width: innerWidth,
        height: innerHeight,
      });
      el.style.left = `${p.left}px`;
      el.style.top = `${p.top}px`;
    };
    // Placed before it is painted, then again once a frame after each change.
    place();
    const soon = () => {
      if (!frame) frame = requestAnimationFrame(place);
    };
    const grows = new ResizeObserver(soon);
    grows.observe(el);
    addEventListener('scroll', soon, true);
    addEventListener('resize', soon);
    return () => {
      cancelAnimationFrame(frame);
      grows.disconnect();
      removeEventListener('scroll', soon, true);
      removeEventListener('resize', soon);
    };
  }, [open]);
}
