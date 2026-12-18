// The one popup menu (requirements S12.1.3): it closes on choosing, Escape, or a click or focus
// outside it. Its items: a button, a link, a heading, a divider, a check that stays open when
// pressed, and a submenu opened by a click, by the pointer resting on it or by → (S12.20.4). ↑ and
// ↓ go through a menu's items, ← and Escape close a submenu back to its item.
import { signal } from '@preact/signals';
import { useLayoutEffect, useRef, useState } from 'preact/hooks';
import { html } from './html.js';

/**
 * @typedef {{ label?: string, onSelect?: () => void, href?: string, target?: string,
 *   content?: any, on?: boolean, head?: boolean, divider?: boolean,
 *   check?: boolean, onToggle?: () => void, disabled?: boolean, why?: string,
 *   sub?: () => Item[] }} Item
 */

/** @type {import('@preact/signals').Signal<{ x: number, y: number, above: number, items: Item[] | (() => Item[]), back: any } | null>} */
const open = signal(null);

/**
 * @param {MouseEvent | KeyboardEvent} e  the event on the button that opens it
 * @param {Item[] | (() => Item[])} items  a function where a check changes what the menu shows:
 *   it is asked again after each
 */
export function openMenu(e, items) {
  const el = /** @type {HTMLElement} */ (e.currentTarget);
  const r = el.getBoundingClientRect();
  open.value = { x: r.left, y: r.bottom + 4, above: r.top - 4, items, back: el };
}

/**
 * Where the pointer rests, kept from every move anywhere on the page (heard last, after the
 * menu's own items): a hover counts only where the pointer moved, as a browser (WebKit) says it
 * moved over whatever a change of layout puts under it while it rests.
 */
let resting = { x: NaN, y: NaN };
document.addEventListener('mousemove', (e) => (resting = { x: e.clientX, y: e.clientY }), {
  passive: true,
});

/** Whether the pointer really moved to this event's place. @param {MouseEvent} e */
const moved = (e) => e.clientX !== resting.x || e.clientY !== resting.y;

function close() {
  const m = open.value;
  open.value = null;
  m?.back?.focus?.();
}

/** The items a menu's keys go through, in order. @param {Element | null} menu */
const stops = (menu) =>
  menu
    ? /** @type {HTMLElement[]} */ ([...menu.querySelectorAll(':scope > button, :scope > a')])
    : [];

export function MenuHost() {
  const ref = useRef(/** @type {HTMLDivElement | null} */ (null));
  const root = useRef(/** @type {HTMLDivElement | null} */ (null));
  const m = open.value;
  // Under its button, or above it where the window has no room below.
  const [top, setTop] = useState(/** @type {number | null} */ (null));
  // The submenu open: its item's place among the root's items, where it sits, and whether the
  // keys opened it (its first item then takes the focus).
  const [sub, setSubState] = useState(
    /** @type {{ at: number, x: number, y: number, keys: boolean } | null} */ (null),
  );
  const subRef = useRef(sub);
  const setSub = (/** @type {typeof sub} */ v) => {
    subRef.current = v;
    setSubState(v);
  };
  const [, setTick] = useState(0);
  useLayoutEffect(() => {
    const h = root.current?.offsetHeight ?? 0;
    setTop(m && m.y + h > innerHeight && m.above - h >= 0 ? m.above - h : null);
    setSub(null);
  }, [m]);
  // A submenu closed by the keys gives the focus back to its item once it is gone: given while
  // the submenu still holds it, a browser (WebKit) may lose it as the submenu goes.
  const backTo = useRef(/** @type {number | null} */ (null));
  const closeSub = (/** @type {number} */ at) => {
    backTo.current = at;
    setSub(null);
  };
  useLayoutEffect(() => {
    if (sub?.keys) stops(ref.current?.querySelector('.menu.sub') ?? null)[0]?.focus();
    if (!sub && backTo.current !== null) {
      /** @type {HTMLElement | undefined} */ (root.current?.children[backTo.current])?.focus();
      backTo.current = null;
    }
  }, [sub]);
  // Before the menu is drawn, not after: a click or an Escape in the first frame it shows
  // closes it too. Heard first, on the way down, so nothing under the pointer (a chart) can
  // keep a press from it; its Escape is its own, never also a dialog's under it.
  useLayoutEffect(() => {
    if (!m) return;
    stops(root.current)[0]?.focus();
    const outside = (/** @type {Event} */ e) => {
      if (ref.current && !ref.current.contains(/** @type {Node} */ (e.target))) open.value = null;
    };
    const key = (/** @type {KeyboardEvent} */ e) => {
      if (e.key !== 'Escape') return;
      e.preventDefault();
      e.stopPropagation();
      // A submenu closes back to its item; the menu itself, back to its button.
      if (subRef.current) {
        const at = subRef.current.at;
        closeSub(at);
      } else close();
    };
    document.addEventListener('pointerdown', outside, true);
    document.addEventListener('focusin', outside);
    document.addEventListener('keydown', key, true);
    return () => {
      document.removeEventListener('pointerdown', outside, true);
      document.removeEventListener('focusin', outside);
      document.removeEventListener('keydown', key, true);
    };
  }, [m]);
  if (!m) return null;
  const list = typeof m.items === 'function' ? m.items() : m.items;

  /** @param {HTMLElement} el @param {number} at @param {boolean} keys */
  const openSub = (el, at, keys) => {
    const r = el.getBoundingClientRect();
    // Beside its item, on the left where the window has no room on the right.
    const x = r.right + 230 + 8 > innerWidth ? r.left - 230 - 4 : r.right + 4;
    setSub({ at, x, y: r.top - 6, keys });
  };

  /** @param {KeyboardEvent} e */
  const keys = (e) => {
    const here = /** @type {HTMLElement} */ (e.target);
    const menu = here.closest('.menu');
    const all = stops(menu);
    const i = all.indexOf(here);
    const go = (/** @type {number} */ n) => {
      e.preventDefault();
      all[(n + all.length) % all.length]?.focus();
    };
    if (e.key === 'ArrowDown') go(i + 1);
    else if (e.key === 'ArrowUp') go(i - 1);
    else if (e.key === 'Home') go(0);
    else if (e.key === 'End') go(all.length - 1);
    else if (
      (e.key === ' ' || e.key === 'Enter') && here.getAttribute('role') === 'menuitemcheckbox'
    ) {
      // A check by the keys, as by a click: it changes and the menu stays.
      e.preventDefault();
      here.click();
    } else if (e.key === 'ArrowRight' && here.getAttribute('aria-haspopup') === 'menu') {
      e.preventDefault();
      openSub(here, Number(here.dataset.at), true);
    } else if (e.key === 'ArrowLeft' && menu?.classList.contains('sub') && subRef.current) {
      e.preventDefault();
      const at = subRef.current.at;
      closeSub(at);
    }
  };

  /** @param {Item[]} items @param {boolean} inSub */
  const drawn = (items, inSub) =>
    items.map((it, at) => {
      if (it.head) return html`<div class="mh">${it.label}</div>`;
      if (it.divider) return html`<div class="menu-sep" role="separator"></div>`;
      if (it.href) {
        return html`
          <a class="hh-item" role="menuitem" href=${it.href} target=${it.target}
            onMouseMove=${(/** @type {MouseEvent} */ e) => moved(e) && !inSub && setSub(null)}
            onClick=${() => (open.value = null)}>${it.content || it.label}</a>
        `;
      }
      if (it.sub) {
        const on = !inSub && sub?.at === at;
        return html`
          <button type="button" role="menuitem" aria-haspopup="menu" aria-expanded=${String(on)}
            data-at=${at} class=${on ? 'opened' : ''}
            onMouseMove=${(/** @type {MouseEvent} */ e) =>
              moved(e) && !on && openSub(/** @type {HTMLElement} */ (e.currentTarget), at, false)}
            onClick=${(/** @type {MouseEvent} */ e) =>
              // A press by the keys (no pointer: no detail) takes the focus into it.
              openSub(/** @type {HTMLElement} */ (e.currentTarget), at, e.detail === 0)}>${it
              .label}<span class="menu-more" aria-hidden="true">›</span></button>
        `;
      }
      if (it.check !== undefined) {
        return html`
          <button type="button" role="menuitemcheckbox" aria-checked=${String(it.check)}
            class=${it.check ? 'on' : ''} aria-disabled=${it.disabled ? 'true' : undefined}
            data-tip=${it.disabled ? it.why : undefined}
            onClick=${() => {
              // A check stays open: the menu is asked again for what it now shows.
              if (it.disabled) return;
              it.onToggle?.();
              // Asked again once what it changed has drawn (the grid's own update comes first).
              setTimeout(() => setTick((n) => n + 1), 0);
            }}>${it.label}</button>
        `;
      }
      return html`
        <button type="button" role="menuitem" class=${it.on ? 'on' : ''}
          aria-disabled=${it.disabled ? 'true' : undefined} data-tip=${it.disabled
            ? it.why
            : undefined}
          onMouseMove=${(/** @type {MouseEvent} */ e) => moved(e) && !inSub && setSub(null)}
          onClick=${() => {
            if (it.disabled) return;
            // The focus goes back to the menu's button first: what the item opens (a dialog)
            // then takes it, and gives it back there.
            close();
            it.onSelect?.();
          }}>${it.label}</button>
      `;
    });

  const subItems = sub ? list[sub.at]?.sub?.() : null;
  return html`<div class="menus" ref=${ref} onKeyDown=${keys}>
    <div class="menu" role="menu" ref=${root} style=${{
    left: m.x + 'px',
    top: (top ?? m.y) + 'px',
  }}>${drawn(list, false)}</div>
    ${
    sub && subItems
      ? html`
        <div class="menu sub" role="menu" aria-label=${list[sub.at]?.label}
          style=${{ left: sub.x + 'px', top: sub.y + 'px' }}>${drawn(subItems, true)}</div>
      `
      : null
  }
  </div>`;
}
