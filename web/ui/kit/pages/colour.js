// The ui-kit's page for the colour picker button (S17.3.10.9): the palette icon, a swatch of the
// colour held, and off.
import { useState } from 'preact/hooks';
import { html } from '../html.js';
import { ColourButton } from '../colour.js';
import { Demo, Page } from './parts.js';

// The theme's categorical palette, as a tag's colours are (S2.6.1.5.1): the page's own, since
// the button keeps none.
const SERIES = ['blue', 'green', 'purple', 'yellow', 'teal', 'pink', 'orange', 'grey'].map(
  (name, i) => ({ key: String(i), name, css: `var(--c${i + 1})` }),
);

/** One button and its report: the colour it holds. @param {any} p */
function Picker({ id, title, note, first = '0', ...props }) {
  const [held, setHeld] = useState(first);
  const name = SERIES.find((c) => c.key === held)?.name;
  return html`
    <${Demo} id=${id} title=${title} note=${note} report=${name}>
      <${ColourButton} value=${held} colours=${SERIES} onChange=${setHeld} ...${props} />
      </${Demo}>
  `;
}

export default function ColourPage() {
  return html`
    <${Page} title="Colour picker button" about=${html`A button showing the palette icon or a
      small swatch of the colour it holds, which opens the one popup menu of the colours its
      caller gives, each a swatch in a column, the one it holds marked. A click on a swatch, or
      Enter on the one ↑ and ↓ reach, sets the colour and closes the menu. Each swatch is named
      for a screen reader by its colour, and the menu by what it colours. It keeps no palette
      of its own.`}
      keys=${[
        ['Enter / Space', 'On the button: opens the menu, on the colour it holds.'],
        ['↓ / ↑', 'Moves through the colours.'],
        ['Enter', 'Sets the colour reached, and closes the menu.'],
        ['Escape', 'Closes the menu, the colour as it was.'],
      ]}
      props=${[
        ['value', 'string', 'The key of the colour it holds.'],
        ['colours', '{ key, name, css }[]', 'The colours to choose from, in order.'],
        ['onChange', '(key: string) => void', 'Hears a colour chosen.'],
        ['label', 'string', 'What it colours: the button’s and the menu’s name.'],
        ['look', "'icon' | 'swatch'", 'The palette icon (default), or the colour held.'],
        ['disabled, why', 'boolean, string', 'Off: opens nothing, its tooltip why.'],
      ]}>
      <${Picker} id="colour-icon" title="The palette icon" label="Colour for this household"
        first="4" />
      <${Picker} id="colour-swatch" title="A swatch of its colour" look="swatch"
        label="Colour for “work”" />
      <${Picker} id="colour-off" title="Off" look="swatch" label="Colour for “travel”" first="3"
        disabled=${true} why="Only John or an admin changes its colour" />
      </${Page}>
  `;
}
