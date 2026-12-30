// The one popup menu (requirements S12.1.3): it closes on choosing, Escape, or a click or focus
// outside it. Its items: a button, a link, a heading, a divider, a check or a radio that stays
// open when pressed, a field (a small form, the filters' own, S12.20.17), an item with an × that
// removes it, and a submenu, opened by a click, by the pointer resting on it or by →, a check of
// its own where it is one (Filter). Submenus open within submenus (a category's subcategories).
// ↑ and ↓ go through a menu's items and fields, ← and Escape close a submenu back to its item.
import { signal } from '@preact/signals';
import { useLayoutEffect, useRef, useState } from 'preact/hooks';
import { html } from './html.js';
import { TypedInput } from './fields.js';
import { Icon } from './icon.js';
import { fold, searchable } from './typedown.js';
import { MAX_ROWS, withMark } from './typing.js';
import { hostHere } from './setup.js';

/**
 * @typedef {{ label?: string, onSelect?: () => void, href?: string, target?: string,
 *   content?: any, on?: boolean, head?: boolean, divider?: boolean, icon?: string,
 *   check?: boolean, radio?: boolean, onToggle?: () => void, disabled?: boolean, why?: string,
 *   sub?: () => Item[], remove?: () => void, removeLabel?: string, swatch?: string, padlock?: string,
 *   field?: { kind?: string, value: string, onInput: (v: string) => void, onEnter?: () => void,
 *     label: string, placeholder?: string, negative?: boolean, prefix?: string,
 *     entry?: string } }} Item
 * A `padlock` (its tooltip) draws a padlock before a check's words: a private tag's (S2.6.1.5).
 * A `swatch` (a CSS color) is a color to choose, drawn as itself and named by its `label`;
 * `on` marks the one held. Chosen, it closes the menu as a button does.
 */

/**
 * How a menu is drawn besides its items: its name for a screen reader, a class of its own (a
 * color picker's column of swatches), and the item the focus starts on.
 * @typedef {{ label?: string, cls?: string, focus?: number }} MenuOptions
 */

/** @type {import('@preact/signals').Signal<{ x: number, y: number, above: number, items: Item[] | (() => Item[]), back: any, o: MenuOptions } | null>} */
const open = signal(null);

/**
 * @param {MouseEvent | KeyboardEvent} e  the event on the button that opens it
 * @param {Item[] | (() => Item[])} items  a function where a check changes what the menu shows:
 *   it is asked again after each
 * @param {MenuOptions} [o]
 */
export function openMenu(e, items, o = {}) {
  const el = /** @type {HTMLElement} */ (e.currentTarget);
  const r = el.getBoundingClientRect();
  open.value = { x: r.left, y: r.bottom + 4, above: r.top - 4, items, back: el, o };
}

/** Whether a menu is open (a color picker button says so, `aria-expanded`). */
export function menuOpenFor(/** @type {Element | null} */ el) {
  return !!el && open.value?.back === el;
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

/** The items and fields a menu's keys go through, in order. @param {Element | null} menu */
const stops = (menu) =>
  menu
    ? /** @type {HTMLElement[]} */ ([
      ...menu.querySelectorAll(':scope > button, :scope > a, :scope > .menu-form input'),
    ])
    : [];

/** A submenu open: its item's place in the menu it opens from, where it sits, by the keys. */
/** @typedef {{ at: number, x: number, y: number, keys: boolean, focus?: number }} Level */

/** A menu longer than this draws only the items in its scroll's view (S12.1.3). */
const MANY = 40;

hostHere('menu', MenuHost);

export function MenuHost() {
  const ref = useRef(/** @type {HTMLDivElement | null} */ (null));
  const root = useRef(/** @type {HTMLDivElement | null} */ (null));
  const m = open.value;
  // Under its button, or above it where the window has no room below.
  const [top, setTop] = useState(/** @type {number | null} */ (null));
  // The submenus open, the first opened from the menu, each next from the one before.
  const [levels, setLevelsState] = useState(/** @type {Level[]} */ ([]));
  const levelsRef = useRef(levels);
  const setLevels = (/** @type {Level[]} */ v) => {
    levelsRef.current = v;
    setLevelsState(v);
  };
  const [, setTick] = useState(0);
  // A long menu's scroll, by its depth; an item waiting to be drawn for the focus; an item's
  // height as drawn.
  const scrolls = useRef(/** @type {Record<number, number>} */ ({}));
  const pending = useRef(/** @type {null | { depth: number, at: number }} */ (null));
  const rowH = useRef(34);
  useLayoutEffect(() => {
    const h = root.current?.offsetHeight ?? 0;
    setTop(m && m.y + h > innerHeight && m.above - h >= 0 ? m.above - h : null);
    setLevels([]);
  }, [m]);
  /** The menu at a depth: the root at -1, a submenu at 0 and on. @param {number} depth */
  const menuAt = (depth) =>
    depth < 0
      ? root.current
      : ref.current?.querySelector(`.menu.sub[data-depth="${depth}"]`) ?? null;
  // A submenu closed by the keys gives the focus back to its item once it is gone: given while
  // the submenu still holds it, a browser (WebKit) may lose it as the submenu goes.
  const backTo = useRef(/** @type {{ depth: number, at: number } | null} */ (null));
  const closeSub = (/** @type {number} */ depth) => {
    const lv = levelsRef.current;
    backTo.current = { depth: depth - 1, at: lv[depth].at };
    setLevels(lv.slice(0, depth));
  };
  // After every draw: a long menu's item the keys or type down went to, once it is drawn.
  useLayoutEffect(() => {
    // Closed, nothing waits (the menu's own helpers are past its early return).
    if (!m) {
      pending.current = null;
      return;
    }
    const want = pending.current;
    if (want) {
      const el = itemEl(want.depth, want.at);
      if (el) {
        pending.current = null;
        /** @type {HTMLElement | null} */ (el.matches('.menu-form')
          ? el.querySelector('input')
          : el)
          ?.focus();
      }
    }
    const one = root.current?.querySelector(':scope > button');
    if (one instanceof HTMLElement && one.offsetHeight) rowH.current = one.offsetHeight;
  });
  useLayoutEffect(() => {
    const last = levels[levels.length - 1];
    if (last?.keys) {
      // Opened by type down, the focus goes to the item it found; else to the first.
      if (last.focus === undefined) stops(menuAt(levels.length - 1))[0]?.focus();
      else focusItem(levels.length - 1, last.focus);
    }
    const back = backTo.current;
    if (back && levels.length === back.depth + 1) {
      itemEl(back.depth, back.at)?.focus();
      backTo.current = null;
    }
    // Each submenu beside its item by its own width, on the left where the window has no room on
    // the right; one taller than the room below its item rises to stay in the window.
    levels.forEach((lv, d) => {
      const box = /** @type {HTMLElement | null} */ (menuAt(d));
      const item = itemEl(d - 1, lv.at);
      if (!box || !item) return;
      const r = item.getBoundingClientRect(), w = box.offsetWidth, h = box.offsetHeight;
      const parent = /** @type {HTMLElement} */ (menuAt(d - 1)).getBoundingClientRect();
      // On the left, held by its right edge against its menu's, so a width that grows as it
      // draws (a field's) never covers its item.
      const left = r.right + w + 8 > innerWidth && parent.left - w - 2 >= 8;
      box.style.left = left ? 'auto' : `${r.right + w + 8 > innerWidth ? 8 : r.right + 4}px`;
      box.style.right = left ? `${innerWidth - parent.left + 2}px` : 'auto';
      if (r.top - 6 + h > innerHeight - 8) box.style.top = `${Math.max(8, innerHeight - 8 - h)}px`;
    });
  }, [levels]);
  // Before the menu is drawn, not after: a click or an Escape in the first frame it shows
  // closes it too. Heard first, on the way down, so nothing under the pointer (a chart) can
  // keep a press from it; its Escape is its own, never also a dialog's under it.
  useLayoutEffect(() => {
    if (!m) return;
    stops(root.current)[m.o?.focus ?? 0]?.focus();
    const outside = (/** @type {Event} */ e) => {
      if (ref.current && !ref.current.contains(/** @type {Node} */ (e.target))) open.value = null;
    };
    const key = (/** @type {KeyboardEvent} */ e) => {
      if (e.key !== 'Escape') return;
      e.preventDefault();
      e.stopPropagation();
      // A submenu closes back to its item; the menu itself, back to its button.
      const n = levelsRef.current.length;
      if (n) closeSub(n - 1);
      else close();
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
  // Each submenu's items, asked of the item it opens from.
  /** @type {Item[][]} */
  const shown = [];
  for (let d = 0, items = list; d < levels.length; d++) {
    const sub = items[levels[d].at]?.sub?.();
    if (!sub) break;
    shown.push(sub);
    items = sub;
  }

  /**
   * @param {HTMLElement} el @param {number} at @param {boolean} keys @param {number} depth
   * @param {number} [focus] the item to focus in it (type down's), else its first
   */
  const openSub = (el, at, keys, depth, focus) => {
    const r = el.getBoundingClientRect();
    // Beside its item, on the left where the window has no room on the right.
    const x = r.right + 230 + 8 > innerWidth ? r.left - 230 - 4 : r.right + 4;
    setLevels([...levelsRef.current.slice(0, depth), { at, x, y: r.top - 6, keys, focus }]);
  };
  /** The submenus opened from a menu close as the pointer moves to another of its items. */
  const leave = (/** @type {number} */ depth) => {
    if (levelsRef.current.length > depth + 1) setLevels(levelsRef.current.slice(0, depth + 1));
  };
  /** Asked again once what a press changed has drawn (a grid's own update comes first). */
  const again = () => setTimeout(() => setTick((n) => n + 1), 0);

  /** A long menu scrolled: the items in view drawn anew. @param {number} depth @param {Event} e */
  const scrolled = (depth, e) => {
    scrolls.current[depth] = /** @type {HTMLElement} */ (e.currentTarget).scrollTop;
    if (itemsAt(depth).length > MANY) setTick((n) => n + 1);
  };
  // Type down (S12.1.3): the prefix typed in a menu, and the item it marks.
  const typed = useRef({ depth: NaN, prefix: '' });
  const [mark, setMark] = useState(
    /** @type {null | { depth: number, at: number, n: number }} */ (
      null
    ),
  );
  /** An item's words, as type down matches them. @param {Item} it */
  const wordsOf = (it) =>
    it.divider || it.head || it.field || typeof it.label !== 'string' ? null : it.label;
  /** The menu's items at a depth: -1 the root. @param {number} depth */
  const itemsAt = (depth) => (depth < 0 ? list : shown[depth] ?? []);
  /**
   * A character typed: the focus moves down from its item to the first whose words start with
   * the prefix, a submenu's own included (opened); none leaves it where it is, unmarked.
   * @param {KeyboardEvent} e @param {HTMLElement} here @param {number} depth
   */
  const typeDown = (e, here, depth) => {
    e.preventDefault();
    const prefix = (typed.current.depth === depth ? typed.current.prefix : '') + e.key;
    typed.current = { depth, prefix };
    const want = fold(prefix);
    const hits = (/** @type {Item} */ it) => fold(wordsOf(it) ?? '\u0000').startsWith(want);
    const items = itemsAt(depth);
    const from = Math.max(0, Number(here.dataset.at ?? 0));
    for (let at = from; at < items.length; at++) {
      const it = items[at];
      if (hits(it)) {
        setMark({ depth, at, n: prefix.length });
        focusItem(depth, at);
        return;
      }
      if (it.sub && !it.disabled) {
        const k = (typeof it.sub === 'function' ? it.sub() : it.sub).findIndex(hits);
        const el = /** @type {HTMLElement | null | undefined} */ (menuAt(depth)?.querySelector(
          `:scope > [data-at="${at}"]`,
        ));
        if (k >= 0 && el) {
          // The prefix goes on in the submenu it opens.
          typed.current = { depth: depth + 1, prefix };
          setMark({ depth: depth + 1, at: k, n: prefix.length });
          openSub(el, at, true, depth + 1, k);
          return;
        }
      }
    }
    setMark(null);
  };
  /** An item's words, marked where type down found them. @param {Item} it @param {number} depth @param {number} at */
  const said = (it, depth, at) =>
    mark && mark.depth === depth && mark.at === at && typeof it.label === 'string'
      ? withMark(it.label, mark.n)
      : it.label;

  /** @param {KeyboardEvent} e */
  const keys = (e) => {
    const here = /** @type {HTMLElement} */ (e.target);
    const menu = here.closest('.menu');
    const depth = menu?.classList.contains('sub') ? Number(menu.getAttribute('data-depth')) : -1;
    // Its items the keys go through, drawn or not (a long menu draws those in view).
    const items = itemsAt(depth);
    const all = items.flatMap((it, k) => (it.divider || it.head ? [] : [k]));
    const i = all.indexOf(Number(here.closest('[data-at]')?.getAttribute('data-at')));
    const go = (/** @type {number} */ n) => {
      e.preventDefault();
      focusItem(depth, all[(n + all.length) % all.length]);
    };
    // A field keeps its own keys but ↑ and ↓, which go on through the menu.
    const field = here.tagName === 'INPUT';
    const box = /** @type {HTMLElement | null} */ (here.querySelector(':scope > .menu-box'));
    const x = /** @type {HTMLElement | null} */ (here.querySelector(':scope > .menu-x'));
    // Space checks a check unless a prefix is being typed, when it is one of its characters.
    const spaced = e.key === ' ' && !(typed.current.depth === depth && typed.current.prefix);
    if (!field && searchable(e) && !spaced) return typeDown(e, here, depth);
    // Any other key starts type down's prefix afresh.
    if (!['Shift', 'Control', 'Alt', 'Meta'].includes(e.key)) {
      typed.current = { depth: NaN, prefix: '' };
      if (mark) setMark(null);
    }
    if (e.key === 'ArrowDown') go(i + 1);
    else if (e.key === 'ArrowUp') go(i - 1);
    else if (field) return;
    else if (e.key === 'Home') go(0);
    else if (e.key === 'End') go(all.length - 1);
    else if (e.key === ' ' && box) {
      // A check that opens a submenu: Space turns it off or on; Enter or → open it.
      e.preventDefault();
      box.click();
    } else if (
      (e.key === 'ArrowRight' || e.key === 'Enter') &&
      here.getAttribute('aria-haspopup') === 'menu'
    ) {
      e.preventDefault();
      openSub(here, Number(here.dataset.at), true, depth + 1);
    } else if (
      (e.key === ' ' || e.key === 'Enter') &&
      /^menuitem(checkbox|radio)$/.test(here.getAttribute('role') ?? '')
    ) {
      // A check by the keys, as by a click: it changes and the menu stays.
      e.preventDefault();
      here.click();
    } else if (e.key === 'ArrowLeft' && depth >= 0) {
      e.preventDefault();
      closeSub(depth);
    } else if (e.key === 'Delete' && x) {
      e.preventDefault();
      x.click();
    }
  };

  // Where each item of a long menu sits, by its kind's height (the drawn ones measured).
  const heightOf = (/** @type {Item} */ it) =>
    it.divider ? 11 : it.head ? 30 : it.field ? 46 : rowH.current;
  /** @param {Item[]} items @param {number} at */
  const offsetOf = (items, at) => items.slice(0, at).reduce((n, it) => n + heightOf(it), 0);
  /** The items of a long menu in view at a scroll, a few rows either side. @param {Item[]} items @param {number} top */
  const windowOf = (items, top) => {
    const view = MAX_ROWS * rowH.current + 12, from = top - 3 * rowH.current;
    const to = top + view + 3 * rowH.current;
    let off = 0, first = -1, last = items.length - 1, before = 0;
    for (let i = 0; i < items.length; i++) {
      const h = heightOf(items[i]);
      if (first < 0 && off + h > from) (first = i), (before = off);
      if (off >= to) {
        last = i - 1;
        break;
      }
      off += h;
    }
    const total = offsetOf(items, items.length);
    first = Math.max(0, first);
    return { first, last, before, after: total - offsetOf(items, last + 1) };
  };
  /** An item's element in a menu, drawn. @param {number} depth @param {number} at */
  const itemEl = (
    depth,
    at,
  ) => /** @type {HTMLElement | null | undefined} */ (menuAt(depth)?.querySelector(
    `:scope > [data-at="${at}"]`,
  ));
  /**
   * The focus to an item: a field's to its input; one a long menu hasn't drawn, once it is
   * scrolled to and drawn.
   * @param {number} depth @param {number} at
   */
  const focusItem = (depth, at) => {
    const el = itemEl(depth, at);
    if (el) {
      /** @type {HTMLElement | null} */ (el.matches('.menu-form') ? el.querySelector('input') : el)
        ?.focus();
      return;
    }
    const box = menuAt(depth);
    if (!box) return;
    box.scrollTop = Math.max(0, offsetOf(itemsAt(depth), at) - box.clientHeight / 2);
    scrolls.current[depth] = box.scrollTop;
    pending.current = { depth, at };
    setTick((n) => n + 1);
  };

  /** A check's padlock, before its words, as a private tag's chip has it. @param {Item} it */
  const lockOf = (it) =>
    it.padlock
      ? html`
        <span class="tag-lock" role="img" aria-label=${it.padlock} data-tip=${it.padlock}><${Icon}
          name="lock" /></span>
      `
      : null;

  /** An item's icon, in the slot a check's box takes, so a menu's words line up. @param {Item} it */
  const iconOf = (it) =>
    it.icon
      ? html`<span class="menu-icon" aria-hidden="true"><${Icon} name=${it.icon} /></span>`
      : null;

  /** An item's × (a saved filter's), pressed by the pointer or by Delete. @param {Item} it */
  const removing = (it) =>
    it.remove
      ? html`
        <span class="menu-x" role="button" aria-label=${it.removeLabel} data-tip=${it
          .removeLabel}
          onClick=${(/** @type {Event} */ e) => {
            e.stopPropagation();
            it.remove?.();
            again();
          }}>×</span>
      `
      : null;

  /**
   * A menu's items; a long one (S12.1.3) only those in its scroll's view and a little either
   * side, spacers holding the rest's room, so its scrollbar is as long as every item.
   * @param {Item[]} items @param {number} depth the menu's: -1 the root
   */
  const drawn = (items, depth) => {
    const all = drawnAll(items, depth);
    if (items.length <= MANY) return all;
    const { first, last, before, after } = windowOf(items, scrolls.current[depth] ?? 0);
    return [
      html`<div class="menu-gap" key="before" aria-hidden="true" style=${{
        height: `${before}px`,
      }}></div>`,
      ...all.slice(first, last + 1),
      html`<div class="menu-gap" key="after" aria-hidden="true" style=${{
        height: `${after}px`,
      }}></div>`,
    ];
  };
  /** @param {Item[]} items @param {number} depth */
  const drawnAll = (items, depth) =>
    items.map((it, at) => {
      if (it.head) return html`<div class="mh" key=${at} data-at=${at}>${it.label}</div>`;
      if (
        it.divider
      ) return html`<div class="menu-sep" role="separator" key=${at} data-at=${at}></div>`;
      if (it.field) {
        const f = it.field;
        return html`
          <div class="menu-form" key=${at} data-at=${at} onKeyDown=${(
            /** @type {KeyboardEvent} */ e,
          ) => e.key === 'Enter' && (e.preventDefault(), f.onEnter?.())}>
            <${TypedInput} kind=${f.kind ?? 'text'} value=${f.value} aria-label=${f.label}
              placeholder=${f.placeholder} negative=${f.negative} prefix=${f.prefix}
              entry=${f.entry}
              onInput=${(/** @type {string} */ v) => (f.onInput(v), again())} />
          </div>
        `;
      }
      if (it.href) {
        return html`
          <a class="hh-item" role="menuitem" href=${it.href} target=${it.target} data-at=${at}
            onMouseMove=${(/** @type {MouseEvent} */ e) => moved(e) && leave(depth)}
            onClick=${() => (open.value = null)}>${it.content || it.label}</a>
        `;
      }
      const off = it.disabled ? 'true' : undefined, tip = it.disabled ? it.why : undefined;
      if (it.sub) {
        const on = levels[depth + 1]?.at === at && shown.length > depth + 1;
        // A check of its own (Filter): its box turns it off and on; its words open it.
        const boxed = it.check !== undefined;
        const toggle = (/** @type {Event} */ e) => {
          e.stopPropagation();
          if (it.disabled) return;
          it.onToggle?.();
          again();
        };
        const box = boxed
          ? html`<span class=${`menu-box${
            it.check ? ' on' : ''
          }`} aria-hidden="true" data-tip=${it.why} onClick=${toggle}></span>`
          : iconOf(it);
        return html`
          <button type="button" role=${boxed ? 'menuitemcheckbox' : 'menuitem'}
            aria-checked=${boxed ? String(it.check) : undefined} aria-haspopup="menu"
            aria-expanded=${String(on)} data-at=${at} class=${`${on ? 'opened' : ''}${
              boxed ? ' boxed' : ''
            }`}
            onMouseMove=${(/** @type {MouseEvent} */ e) =>
              moved(e) && !on &&
              openSub(/** @type {HTMLElement} */ (e.currentTarget), at, false, depth + 1)}
            onClick=${(/** @type {MouseEvent} */ e) =>
              // A press by the keys (no pointer: no detail) takes the focus into it.
              openSub(
                /** @type {HTMLElement} */ (e.currentTarget),
                at,
                e.detail === 0,
                depth + 1,
              )}>${box}${said(
                it,
                depth,
                at,
              )}<span class="menu-more" aria-hidden="true">›</span></button>
        `;
      }
      if (it.swatch) {
        // A color, drawn as itself and named by its words (S17.3.10.9): chosen, the menu closes.
        return html`
          <button type="button" role="menuitemradio" key=${at} data-at=${at}
            aria-checked=${it.on ? 'true' : 'false'} class=${it.on
              ? 'swatch-item on'
              : 'swatch-item'}
            aria-label=${it.label} data-tip=${it.label}
            onMouseMove=${(/** @type {MouseEvent} */ e) => moved(e) && leave(depth)}
            onClick=${() => {
              close();
              it.onSelect?.();
            }}><i style=${{ background: it.swatch }}></i></button>
        `;
      }
      if (it.check !== undefined) {
        return html`
          <button type="button" role=${it.radio
            ? 'menuitemradio'
            : 'menuitemcheckbox'} data-at=${at}
            aria-checked=${String(it.check)} class=${it.check ? 'on' : ''} aria-disabled=${off}
            data-tip=${tip}
            onMouseMove=${(/** @type {MouseEvent} */ e) => moved(e) && leave(depth)}
            onClick=${() => {
              // A check stays open: the menu is asked again for what it now shows.
              if (it.disabled) return;
              it.onToggle?.();
              again();
            }}>${lockOf(it)}${said(it, depth, at)}${removing(it)}</button>
        `;
      }
      return html`
        <button type="button" role="menuitem" class=${it.on ? 'on' : ''} aria-disabled=${off}
          key=${at} data-at=${at}
          data-tip=${tip}
          onMouseMove=${(/** @type {MouseEvent} */ e) => moved(e) && leave(depth)}
          onClick=${() => {
            if (it.disabled) return;
            // The focus goes back to the menu's button first: what the item opens (a dialog)
            // then takes it, and gives it back there.
            close();
            it.onSelect?.();
          }}>${iconOf(it)}${said(it, depth, at)}</button>
      `;
    });

  return html`<div class="menus" ref=${ref} onKeyDown=${keys}>
    <div class=${
    (list.length > MANY ? 'menu long' : 'menu') + (m.o?.cls ? ` ${m.o.cls}` : '')
  } role="menu"
      aria-label=${m.o?.label} ref=${root} onScroll=${(
    /** @type {Event} */ e,
  ) => scrolled(-1, e)} style=${{
    left: m.x + 'px',
    top: (top ?? m.y) + 'px',
  }}>${drawn(list, -1)}</div>
    ${
    shown.map((items, d) =>
      html`
        <div class=${items.length > MANY
          ? 'menu sub long'
          : 'menu sub'} role="menu" data-depth=${d} onScroll=${(/** @type {Event} */ e) =>
          scrolled(d, e)}
          aria-label=${(d === 0 ? list : shown[d - 1])[levels[d].at]?.label}
          style=${{ left: levels[d].x + 'px', top: levels[d].y + 'px' }}>${drawn(items, d)}</div>
      `
    )
  }
  </div>`;
}
