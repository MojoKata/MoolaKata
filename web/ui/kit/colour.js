// The colour picker button (requirements S17.3.10.9): the palette icon or a small swatch of the
// colour it holds, its caller's choice, opening the one popup menu (S12.1.3) of the colours its
// caller gives, each a swatch in a column, the one it holds marked. A click on one, or Enter on
// the one ↑ and ↓ reach, sets it and closes the menu; Escape, or a click or focus outside it,
// leaves it as it was. It keeps no palette of its own: a linked household's, the household
// avatar's and a tag's are their callers' (S12.10.3.2, S16.1.1, S2.6.1.5).
import { useRef } from 'preact/hooks';
import { html } from './html.js';
import { Icon } from './icon.js';
import { menuOpenFor, openMenu } from './menu.js';

/**
 * A colour to choose: its key (what the caller keeps), its name for a screen reader (*teal*)
 * and how it is drawn (any CSS colour).
 * @typedef {{ key: string, name: string, css: string }} Colour
 */

/**
 * `label` names what it colours (*Colour for “work”*), the menu's name too. `look` is `icon`
 * (the palette icon) or `swatch` (the colour held). Off (`disabled`), it opens nothing, its
 * tooltip `why`.
 * @param {{ value: string, colours: readonly Colour[], onChange: (key: string) => void,
 *   label: string, look?: 'icon' | 'swatch', disabled?: boolean, why?: string,
 *   [k: string]: any }} p
 */
export function ColourButton(
  { value, colours, onChange, label, look = 'icon', disabled, why, ...rest },
) {
  const ref = useRef(/** @type {HTMLButtonElement | null} */ (null));
  const held = colours.find((c) => c.key === value);
  const open = (/** @type {MouseEvent | KeyboardEvent} */ e) => {
    // Its click is its own: a grid's cell under it takes neither it nor the focus, which
    // would close the menu (S12.20.15).
    e.stopPropagation();
    if (disabled) return;
    const at = Math.max(0, colours.findIndex((c) => c.key === value));
    openMenu(
      e,
      colours.map((c) => ({
        label: c.name,
        swatch: c.css,
        on: c.key === value,
        onSelect: () => c.key !== value && onChange(c.key),
      })),
      { label, cls: 'colour-menu', focus: at },
    );
  };
  const named = held ? `${label}: ${held.name}` : label;
  const tip = disabled ? why : look === 'swatch' && held ? `Colour: ${held.name}` : label;
  return html`
    <button type="button" ...${rest} ref=${ref}
      class=${look === 'swatch' ? 'colour-btn swatch-look' : 'icon-btn colour-btn'}
      aria-label=${named} aria-haspopup="menu"
      aria-expanded=${menuOpenFor(ref.current) ? 'true' : 'false'}
      aria-disabled=${disabled ? 'true' : undefined} aria-description=${disabled ? why : undefined}
      data-tip=${tip} onClick=${open}>${look === 'swatch'
        ? html`<i style=${{ background: held?.css }}></i>`
        : html`<${Icon} name="palette" />`}</button>
  `;
}
