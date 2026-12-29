// A data grid's tools (S12.20.15): icon buttons in a cell, a column's header, a group's header
// or a total row's cell, at its start, at its end, or beside its content. One that may be
// pressed is a stop of the keys, met after the cell's content going right (S12.20.14); a passive
// one only shows, its tooltip what it says.
import { html } from '../html.js';
import { Icon } from '../icon.js';
import { partOf } from './arrange.js';

/** @typedef {import('./arrange.js').Tool} Tool */
/** @typedef {import('./arrange.js').Arranged} Arranged */

/**
 * The tools of one place, drawn. `active`: the part the keyboard is at in this place (null
 * where it isn't here); `pick(part)` makes a tool's part the keyboard's, its click or focus.
 * @param {Arranged} a @param {Tool[]} list
 * @param {{ active: number | null, pick: (part: number) => void, quiet?: boolean }} o
 */
function drawn(a, list, o) {
  return list.map((t) => {
    const part = partOf(a, t);
    const cls = [
      'grid-tool',
      t.passive && 'passive',
      t.shown === 'hover' && 'hover',
      t.disabled && 'off',
      t.cls,
    ].filter(Boolean).join(' ');
    const face = t.text ?? html`<${Icon} name=${t.glyph ?? 'info'} />`;
    if (t.passive) {
      return html`
        <span class=${cls} role=${t.tip ? 'img' : undefined} aria-label=${t.tip}
          aria-hidden=${t.tip ? undefined : 'true'} data-tip=${t.tip}>${face}</span>
      `;
    }
    return html`
      <button type="button" class=${cls} data-part=${o.quiet ? undefined : part}
        tabindex=${!o.quiet && o.active === part ? 0 : -1} aria-label=${t.label ?? t.tip}
        aria-disabled=${t.disabled ? 'true' : undefined}
        data-tip=${t.disabled ? t.why ?? t.tip : t.tip} data-help=${t.help}
        onFocus=${() => o.pick(part)}
        onDblClick=${(/** @type {Event} */ e) => e.stopPropagation()}
        onClick=${(/** @type {Event} */ e) => {
          // A tool's click is the tool's alone: no sort, no opening, no edit under it.
          e.stopPropagation();
          o.pick(part);
          if (!t.disabled) t.onClick?.(e);
        }}>${face}</button>
    `;
  });
}

/**
 * A place's content with its tools about it, or the content alone where it has none.
 * @param {any} content @param {Arranged | null} a @param {boolean} num
 * @param {{ active: number | null, pick: (part: number) => void, quiet?: boolean }} o
 */
export function withTools(content, a, num, o) {
  if (!a || !(a.start.length || a.content.length || a.end.length)) return content;
  const beside = a.content.length
    ? html`<span class="grid-tools at-content">${drawn(a, a.content, o)}</span>`
    : null;
  return html`
    ${a.start.length ? html`<span class="grid-tools start">${drawn(a, a.start, o)}</span>` : null}
    <span class="grid-content">${num ? beside : null}<span class="grid-text">${content}</span>${num
      ? null
      : beside}</span>
    ${a.end.length ? html`<span class="grid-tools end">${drawn(a, a.end, o)}</span>` : null}
  `;
}
