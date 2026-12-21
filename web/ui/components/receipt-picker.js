// The receipt picker (requirements S12.2.3, S9.3): Transactions attach receipts already uploaded
// and never upload one. The Receipts list in small: its search and its Inbox / All switch,
// Inbox first, the receipts ticked given back; with the inbox empty it says so and links to
// Receipts, where receipts are uploaded.
import { useState } from 'preact/hooks';
import { html } from '../app/html.js';
import { api } from '../api/client.js';
import { useResult } from './result.js';
import { ApiImg, KIND } from './receipt.js';
import { date } from '../kit/format.js';
import { Amt } from '../kit/amount.js';
import { Dialog } from '../kit/dialog.js';
import { Seg } from '../kit/fields.js';
import { Grid } from '../kit/grid/grid.js';
import { NONE, tickedCount } from '../kit/grid/selection.js';
import { toast } from '../kit/toast.js';

/** As many as one attach takes (`POST /transactions/attach`). */
export const MOST = 50;

const COLUMNS = [
  {
    id: 'picture',
    header: 'Picture',
    width: 76,
    cell: (/** @type {any} */ r) =>
      r.hasThumbnail
        ? html`<${ApiImg} class="receipt-mini" src=${`/ui/api/receipts/${r.id}/thumbnail`} alt="" />`
        : html`<span class="pill">${KIND[r.mediaType] || ''}</span>`,
  },
  {
    id: 'date',
    header: 'Date',
    width: 120,
    cell: (/** @type {any} */ r) =>
      html`<span class="small dim">${r.date ? date(r.date) : '—'}</span>`,
  },
  {
    id: 'payee',
    header: 'Payee',
    width: 220,
    grow: true,
    cell: (/** @type {any} */ r) => html`<span>${r.payee || r.fileName}</span>`,
  },
  {
    id: 'amount',
    header: 'Amount',
    width: 110,
    num: true,
    cell: (/** @type {any} */ r) => (r.amount ? html`<${Amt} v=${r.amount} />` : ''),
  },
];

/**
 * Pick receipts already uploaded, for `count` transactions. Closes with the receipts ticked
 * (`{ id, name }`), or nothing.
 * @param {{ close: (v?: { id: string, name: string }[]) => void, count: number }} p
 */
export function ReceiptPicker({ close, count }) {
  const [show, setShow] = useState('inbox');
  const [q, setQ] = useState('');
  const [selection, setSelection] = useState(NONE);
  const params = { show, q: q || undefined };
  const { source } = useResult('/receipts', params, ['receipt']);
  const n = tickedCount(selection, source.count);
  const pick = async () => {
    /** @type {any[]} */
    let rows = [];
    if (selection.all) {
      // Every receipt of the list but those unticked: read as the list read them.
      if (n > MOST) return toast(`At most ${MOST} receipts at a time`);
      const got = await api.get('/receipts', {
        ...params,
        limit: MOST + selection.ids.size,
        cursorToken: source.token ?? undefined,
      });
      rows = got.items.filter((/** @type {any} */ r) => !selection.ids.has(r.id));
    } else {
      if (n > MOST) return toast(`At most ${MOST} receipts at a time`);
      for (let i = 0; i < source.count; i++) {
        const r = /** @type {any} */ (source.row(i));
        if (r && selection.ids.has(r.id)) rows.push(r);
      }
    }
    close(rows.map((r) => ({ id: r.id, name: r.payee || r.fileName })));
  };
  const empty = q ? 'No receipt matches' : show === 'inbox'
    ? html`
      Nothing in the inbox. Upload receipts on <a href="/ui/receipts"
        onClick=${() => close()}>Receipts</a>, or choose <b>All</b>.
    `
    : html`
      No receipts yet. Upload them on <a href="/ui/receipts"
        onClick=${() => close()}>Receipts</a>.
    `;
  return html`
    <${Dialog} title="Attach a Receipt" wide=${true} close=${close}
      footer=${html`
        <span class="small dim" role="status">${n ? `${n} ticked` : ''}</span><span
          class="spacer"></span>
        <button type="button" class="btn" data-cancel onClick=${() => close()}>Cancel</button>
        <button type="button" class="btn primary" disabled=${!n} onClick=${pick}>Attach</button>
      `}>
      <p class="small dim" style=${{ marginTop: 0 }}>To ${count === 1
        ? 'this transaction'
        : `the ${count.toLocaleString()} transactions ticked`}.</p>
      <div class="toolbar">
        <input class="in" style=${{ maxWidth: '280px' }} value=${q}
          placeholder="Search the receipts' text, payee, amount…" aria-label="Search receipts"
          onInput=${(/** @type {any} */ e) => {
            setQ(e.currentTarget.value);
            setSelection(NONE);
          }} />
        <span class="spacer"></span>
        <${Seg} label="Show" value=${show} onChange=${(/** @type {string} */ v) => {
          setShow(v);
          setSelection(NONE);
        }} options=${[['inbox', 'Inbox'], ['all', 'All']]} />
      </div>
      <div class="mt">
        <${Grid} label="Receipts to attach" columns=${COLUMNS} source=${source} height="360px"
          rowKey=${(/** @type {any} */ r) => r.id} readonly=${true}
          selection=${selection} onSelect=${setSelection} empty=${empty} />
      </div>
      </${Dialog}>
  `;
}
