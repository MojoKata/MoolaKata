// The pager for long lists (requirements S12.1.3, S13.8.5): a page size of 100, 500 or 1000
// (the caller keeps it, in a signal), the rows shown out of the list's total with a jump to its
// pages. Its pages are one result, read through the cursor its first page gave, so rows that
// arrive meanwhile shift none of them; once the screen's out-of-date check finds some, the
// reload tool shows at its end (S12.20.1.1).
import { html } from './html.js';
import { ReloadTool } from './grid/reload.js';

/**
 * The pages to offer: the first two, this one and the next two, ten on, and the last two.
 * @param {number} page @param {number} pages
 */
function jumps(page, pages) {
  const want = [1, 2, page - 1, page, page + 1, page + 2, page + 10, pages - 1, pages];
  return [...new Set(want)].filter((n) => n >= 1 && n <= pages).sort((a, b) => a - b);
}

/**
 * Where page `page` starts, `size` rows to a page.
 * @param {number} page @param {number} size
 */
export function offsetOf(page, size) {
  return (page - 1) * size;
}

/**
 * `size` holds the page size, which the pager changes. `stale`: the result is out of date, and
 * `onReload` reads it afresh.
 * @param {{ shown: number, page: number, total: number, onPage: (n: number) => void,
 *   size: { value: number }, stale?: boolean, onReload?: () => void, label: string }} p
 */
export function Pager({ shown, page, total, onPage, size, stale = false, onReload, label }) {
  const pageSize = size;
  const first = (page - 1) * pageSize.value + 1;
  const pages = Math.max(1, Math.ceil(total / pageSize.value));
  return html`
    <div class="pager">
      <label class="small dim" for=${'pg-' + label}>Page size</label>
      <select class="in" id=${'pg-' + label} style=${{ width: '90px', height: '30px' }}
        value=${String(pageSize.value)} onChange=${(/** @type {any} */ e) => {
          pageSize.value = Number(e.currentTarget.value);
          onPage(1);
        }}>
          ${[100, 500, 1000].map((n) => html`<option value=${n}>${n}</option>`)}
        </select>
      <span class="small dim">${shown ? `${first}–${first + shown - 1} of ${total}` : 'none'}</span>
      <div class="jump">
          <button type="button" disabled=${page <= 1} onClick=${() =>
            onPage(page - 1)} aria-label="Previous page">‹</button>
          ${jumps(page, pages).map((n, i, all) =>
            html`
              ${// A dot where pages are left out between two offered.
              i && n - all[i - 1] > 1
                ? html`<span class="sep" aria-hidden="true">·</span>`
                : null}<button type="button" class=${n === page
                ? 'on'
                : ''} aria-current=${n === page
                ? 'page'
                : undefined} aria-label=${`Page ${n} of ${pages}`}
                onClick=${() => onPage(n)}>${n}</button>
            `
          )}
          <button type="button" disabled=${page >= pages} onClick=${() =>
            onPage(page + 1)} aria-label="Next page">›</button>
        </div>
      <span class="spacer"></span>
      <${ReloadTool} stale=${stale} onReload=${onReload} />
    </div>
  `;
}
