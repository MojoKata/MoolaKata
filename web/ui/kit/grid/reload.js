// The reload tool over a list read in blocks (S12.20.1.1): shown, in the warning tone, once its
// result is out of date (rows arrived that its query keeps, or a block met its neighbour
// shifted); pressing it reads the result afresh. Until then the rows in view stay as they are.
import { useEffect, useReducer } from 'preact/hooks';
import { html } from '../html.js';
import { Icon } from '../icon.js';

export const OUT_OF_DATE = 'Your search result is out of date';

/**
 * Shown while `source` is stale, or `stale` says so for a list that isn't a `PagedRows` (a
 * screen's pages). `onReload` reads the result afresh: by default the source's `reset`.
 * @param {{ source?: { stale: boolean, reset: () => void, listen: (f: () => void) => () => void },
 *   stale?: boolean, onReload?: () => void }} p
 */
export function ReloadTool({ source, stale, onReload }) {
  const [, redraw] = useReducer((n) => n + 1, 0);
  useEffect(() => source?.listen(() => redraw(0)), [source]);
  if (!(stale ?? source?.stale)) return null;
  return html`
    <button type="button" class="icon-btn grid-reload" aria-label=${`${OUT_OF_DATE}: reload it`}
      data-tip=${OUT_OF_DATE}
      onClick=${() => (onReload ? onReload() : source?.reset())}><${Icon} name="refresh" /></button>
  `;
}
