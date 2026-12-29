// A list row's actions (requirements S12.20.19), as a grid's are: a module of its own, so a
// screen whose lists hold none (the Dashboard's first screen, S17.3.4) does not load it.
import { html } from './html.js';
import { Icon } from './icon.js';
import { Action } from './state.js';

// The row's actions in a line at its end; a place kept empty, unseen but holding its room.
const ROW = { display: 'flex', flex: 'none', alignItems: 'center', gap: '2px' };
const GAP = { visibility: 'hidden' };

/**
 * A list row's actions: icon-only buttons at the row's end, each in its place on every row,
 * named by its tooltip (with "…" when it opens a dialog or asks first, `asks`), shown off with
 * its `why`, never hidden. A `null` keeps its place empty, so the actions after it line up down
 * the list. `pressed` makes one a toggle that says it is on.
 * @param {{ actions: ({ glyph: string, tip: string, label?: string, why?: string | null,
 *   asks?: boolean, tone?: string, pressed?: boolean, help?: string,
 *   onClick?: () => void } | null)[] }} p
 */
export function RowActions({ actions }) {
  // Laid out here rather than in the theme, which the first screen loads whole.
  return html`<span class="row-actions" style=${ROW}>${
    actions.map((t) => {
      if (!t) return html`<span class="icon-btn row-gap" style=${GAP} aria-hidden="true"></span>`;
      const tip = t.asks ? `${t.tip}…` : t.tip;
      const label = t.label ? (t.asks ? `${t.label}…` : t.label) : tip;
      return html`
        <${Action} class=${'icon-btn row-tool' + (t.tone ? ` tone-${t.tone}` : '')}
          aria-label=${label} data-tip=${tip} why=${t.why} data-help=${t.help}
          aria-pressed=${t.pressed === undefined ? undefined : String(t.pressed)}
          onClick=${t.onClick}>
          <${Icon} name=${t.glyph} />
          </${Action}>
      `;
    })
  }</span>`;
}
