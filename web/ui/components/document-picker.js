// The document picker (requirements S12.2.3, S9.3): Transactions attach documents already uploaded
// and never upload one. The Documents list in small: its search, its Kind filter (Receipt first)
// and its Inbox / All switch, Inbox first, the documents ticked given back; with the inbox empty
// it says so and links to Documents, where documents are uploaded.
import { useState } from 'preact/hooks';
import { html } from '../app/html.js';
import { api } from '../api/client.js';
import { useResult } from './result.js';
import { ApiImg, KIND } from './document.js';
import { date } from '../kit/format.js';
import { Amt } from '../kit/amount.js';
import { Dialog } from '../kit/dialog.js';
import { Seg, Select } from '../kit/fields.js';
import { kindName, KINDS } from './document-kinds.js';
import { Grid } from '../kit/grid/grid.js';
import { NONE, tickedCount } from '../kit/grid/selection.js';
import { Action } from '../kit/state.js';

/** As many as one attach takes (`POST /transactions/attach`). */
export const MOST = 50;

const COLUMNS = [
  {
    id: 'picture',
    header: 'Picture',
    width: 76,
    cell: (/** @type {any} */ r) =>
      r.hasThumbnail
        ? html`<${ApiImg} class="document-mini" src=${`/ui/api/documents/${r.id}/thumbnail`} alt="" />`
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
 * Pick documents already uploaded, for `count` transactions. Closes with the documents ticked
 * (`{ id, name }`), or nothing.
 * @param {{ close: (v?: { id: string, name: string }[]) => void, count: number }} p
 */
export function DocumentPicker({ close, count }) {
  const [show, setShow] = useState('inbox');
  const [q, setQ] = useState('');
  // A transaction's documents are its receipts (S12.2.3): the list starts on them, and
  // shows any other kind when asked.
  const [kind, setKind] = useState('receipt');
  const [selection, setSelection] = useState(NONE);
  const params = { show, q: q || undefined, kind: kind || undefined };
  const { source } = useResult('/documents', params, ['document']);
  const n = tickedCount(selection, source.count);
  const pick = async () => {
    /** @type {any[]} */
    let rows = [];
    if (selection.all) {
      // Every document of the list but those unticked: read as the list read them.
      const got = await api.get('/documents', {
        ...params,
        limit: MOST + selection.ids.size,
        cursorToken: source.token ?? undefined,
      });
      rows = got.items.filter((/** @type {any} */ r) => !selection.ids.has(r.id));
    } else {
      for (let i = 0; i < source.count; i++) {
        const r = /** @type {any} */ (source.row(i));
        if (r && selection.ids.has(r.id)) rows.push(r);
      }
    }
    close(rows.map((r) => ({ id: r.id, name: r.payee || r.fileName })));
  };
  // The kind filtered by, named where the list is empty: another kind may be there.
  const of = kind ? ` of kind ${kindName(kind)}` : '';
  const empty = q ? 'No document matches' : show === 'inbox'
    ? html`
      Nothing${of} in the inbox. Upload documents on <a href="/ui/documents"
        onClick=${() => close()}>Documents</a>, or choose <b>All</b>${kind
          ? html`
            or <b>Any kind</b>
          `
          : ''}.
    `
    : html`
      No documents${of} yet. Upload them on <a href="/ui/documents"
        onClick=${() => close()}>Documents</a>.
    `;
  return html`
    <${Dialog} title="Attach Document" wide=${true} close=${close}
      footer=${html`
        <span class="small dim" role="status">${n ? `${n} ticked` : ''}</span><span
          class="spacer"></span>
        <button type="button" class="btn" data-cancel onClick=${() => close()}>Cancel</button>
        <${Action} class="btn primary" onClick=${pick} why=${n
          ? n > MOST ? `At most ${MOST} documents at a time` : null
          : 'Tick the documents to attach first'}>Attach</${Action}>
      `}>
      <p class="small dim" style=${{ marginTop: 0 }}>To ${count === 1
        ? 'this transaction'
        : `the ${count.toLocaleString()} transactions ticked`}.</p>
      <div class="toolbar">
        <input class="in" style=${{ maxWidth: '280px' }} value=${q}
          placeholder="Search the documents' text, payee, amount…" aria-label="Search documents"
          onInput=${(/** @type {any} */ e) => {
            setQ(e.currentTarget.value);
            setSelection(NONE);
          }} />
        <${Select} id="f-picker-kind" aria-label="Kind" data-help="attach-document" value=${kind}
          options=${[['', 'Any kind'], ...KINDS]} onChange=${(/** @type {string} */ v) => {
            setKind(v);
            setSelection(NONE);
          }} />
        <span class="spacer"></span>
        <${Seg} label="Show" value=${show} onChange=${(/** @type {string} */ v) => {
          setShow(v);
          setSelection(NONE);
        }} options=${[['inbox', 'Inbox'], ['all', 'All']]} />
      </div>
      <div class="mt">
        <${Grid} label="Documents to attach" columns=${COLUMNS} source=${source} height="360px"
          rowKey=${(/** @type {any} */ r) => r.id} readonly=${true}
          selection=${selection} onSelect=${setSelection} empty=${empty} />
      </div>
      </${Dialog}>
  `;
}
