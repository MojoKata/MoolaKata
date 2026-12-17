// Styled tooltips that also show on keyboard focus and reach screen readers (S12.1.3): any
// element with data-tip shows it. An element with no text of its own is named by it (its
// aria-label, unless it has one of its own); one with text is described by the tooltip while it
// shows, unless it says the same or carries its own description.
import { signal } from '@preact/signals';
import { useLayoutEffect, useRef } from 'preact/hooks';
import { html } from './html.js';
import { placeFloat } from './float.js';

const tip = signal(
  /** @type {{ text: string, at: { left: number, top: number, bottom: number } } | null} */ (null),
);
const TIP_ID = 'mk-tooltip';
// On an element whose aria-label this module set from its tip, so it follows the tip.
const NAMED = 'data-tip-named';

/** Name an element with no text by its tip, or take back a name the tip gave. @param {Element} el */
function name(el) {
  const ours = el.hasAttribute(NAMED);
  if (!ours && el.hasAttribute('aria-label')) return; // named by whoever drew it
  const t = el.getAttribute('data-tip');
  if (t && !el.textContent?.trim()) {
    el.setAttribute('aria-label', t);
    el.setAttribute(NAMED, '');
  } else if (ours) {
    el.removeAttribute('aria-label');
    el.removeAttribute(NAMED);
  }
}

/** @param {MutationRecord[]} changes */
function named(changes) {
  for (const m of changes) {
    const at = /** @type {Element} */ (m.target);
    if (m.type === 'attributes') name(at);
    else {
      const own = at.closest?.('[data-tip]');
      if (own) name(own);
      for (const n of m.addedNodes) {
        if (!(n instanceof Element)) continue;
        if (n.hasAttribute('data-tip')) name(n);
        n.querySelectorAll('[data-tip]').forEach(name);
      }
    }
  }
}

/** The element the shown tooltip describes. @type {Element | null} */
let described = null;

/** @param {Element} el @param {string} text */
function describe(el, text) {
  undescribe();
  if (el.hasAttribute(NAMED) || el.hasAttribute('aria-description')) return;
  if ((el.getAttribute('aria-label') || el.textContent || '').trim() === text) return;
  const ids = (el.getAttribute('aria-describedby') || '').split(/\s+/).filter(Boolean);
  el.setAttribute('aria-describedby', [...ids, TIP_ID].join(' '));
  described = el;
}

function undescribe() {
  if (!described) return;
  const ids = (described.getAttribute('aria-describedby') || '').split(/\s+/)
    .filter((x) => x && x !== TIP_ID);
  if (ids.length) described.setAttribute('aria-describedby', ids.join(' '));
  else described.removeAttribute('aria-describedby');
  described = null;
}

/** @param {Event} e */
function show(e) {
  const el = /** @type {HTMLElement} */ (e.target)?.closest?.('[data-tip]');
  if (!el) return;
  const r = el.getBoundingClientRect();
  const text = el.getAttribute('data-tip') || '';
  tip.value = { text, at: { left: r.left, top: r.top, bottom: r.bottom } };
  describe(el, text);
}

function hide() {
  tip.value = null;
  undescribe();
}

/** The pointer leaving a tipped element hides its tooltip; leaving anything else, as an element
 * redrawn under a still pointer does, leaves a tooltip the keyboard's focus showed. @param {MouseEvent} e */
function leave(e) {
  const el = /** @type {HTMLElement} */ (e.target)?.closest?.('[data-tip]');
  if (el && !el.contains(/** @type {Node | null} */ (e.relatedTarget))) hide();
}

/** Show an element's tooltip now, as a refused key does while the field has the focus. @param {HTMLElement} el */
export function showTip(el) {
  show(/** @type {any} */ ({ target: el }));
}

/** Hide the tooltip shown, as a change to a marked field does. */
export const hideTip = hide;

export function installTooltips() {
  document.querySelectorAll('[data-tip]').forEach(name);
  new MutationObserver(named).observe(document.documentElement, {
    subtree: true,
    childList: true,
    attributes: true,
    attributeFilter: ['data-tip'],
  });
  document.addEventListener('mouseover', show);
  document.addEventListener('focusin', show);
  document.addEventListener('mouseout', leave);
  document.addEventListener('focusout', hide);
}

export function TooltipHost() {
  const t = tip.value;
  const el = useRef(/** @type {HTMLDivElement | null} */ (null));
  // In the top layer, and shown again with each tip: above a field's popup there (S17.3.10.7),
  // which would cover it otherwise.
  useLayoutEffect(() => {
    const d = el.current;
    if (!d) return;
    if (d.matches(':popover-open')) d.hidePopover();
    d.showPopover();
    // Under what it describes, at its start, or above where the window has no room below; moved
    // in to stay in the window by its own width, measured, never a guess at it.
    if (!t) return;
    const p = placeFloat(t.at, { width: d.offsetWidth, height: d.offsetHeight }, {
      width: innerWidth,
      height: innerHeight,
    }, 6);
    d.style.left = `${p.left}px`;
    d.style.top = `${p.top}px`;
  }, [t]);
  if (!t) return null;
  return html`
    <div class="tooltip float" popover="manual" ref=${el} role="tooltip"
      id=${TIP_ID}>${t.text}</div>
  `;
}
