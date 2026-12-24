// The ui-kit's page for the colour picker button (S17.3.10.9): the palette icon, a swatch of the
// colour held, a key past the palette, and off.
import { useState } from 'preact/hooks';
import { html } from '../html.js';
import { ColourButton } from '../colour.js';
import { colourOf } from '../palette.js';
import { Demo, Page } from './parts.js';

/** One button and its report: the key it holds and that colour's name. @param {any} p */
function Picker({ id, title, note, first = 'c8', ...props }) {
  const [held, setHeld] = useState(first);
  return html`
    <${Demo} id=${id} title=${title} note=${note} report=${`${held} ${colourOf(held).name}`}>
      <${ColourButton} value=${held} onChange=${setHeld} ...${props} />
      </${Demo}>
  `;
}

export default function ColourPage() {
  return html`
    <${Page} title="Color picker button" about=${html`A button showing the palette icon or a
      small swatch of the color it holds, which opens the one popup menu of the palette's
      colors, each a swatch in a column, the one it holds marked. A click on a swatch, or
      Enter on the one ↑ and ↓ reach, sets the color and closes the menu. Each swatch is named
      for a screen reader by its color, and the menu by what it colors. It holds and gives the
      color's key in the palette, never the color: a key past the palette is folded onto it.`}
      keys=${[
        ['Enter / Space', 'On the button: opens the menu, on the color it holds.'],
        ['↓ / ↑', 'Moves through the colors.'],
        ['Enter', 'Sets the color reached, and closes the menu.'],
        ['Escape', 'Closes the menu, the color as it was.'],
      ]}
      props=${[
        ['value', 'string', 'The key of the color it holds: c1 to c12.'],
        ['onChange', '(key: string) => void', 'Hears a color chosen, by its key.'],
        ['label', 'string', 'What it colors: the button’s and the menu’s name.'],
        ['look', "'icon' | 'swatch'", 'The palette icon (default), or the color held.'],
        ['disabled, why', 'boolean, string', 'Off: opens nothing, its tooltip why.'],
      ]}>
      <${Picker} id="colour-icon" title="The palette icon" label="Color for this household"
        first="c6" />
      <${Picker} id="colour-swatch" title="A swatch of its color" look="swatch"
        label="Color for “work”" />
      <${Picker} id="colour-past" title="A key past the palette" look="swatch"
        note="c14, from a newer release: the palette's second color" label="Color for “home”"
        first="c14" />
      <${Picker} id="colour-off" title="Off" look="swatch" label="Color for “travel”" first="c3"
        disabled=${true} why="Only John or an admin changes its color" />
      </${Page}>
  `;
}
