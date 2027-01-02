// Documents as a gallery of cards or a grid of rows (requirements S12.2.11, #932): one result
// of the list's own search and choice and of the grid's column filters, read a block at a time
// (S13.8.5) and shared by both views, so a switch keeps the place and the filters. The view and
// the filters are kept in this browser, by the list's name (S17.3.7).
import { useEffect, useState } from 'preact/hooks';
import { html } from '../app/html.js';
import { useList } from '../app/hooks.js';
import { deleted } from '../app/stream.js';
import { TagChips, tagChoices, tagsById } from './tags.js';
import { useResult } from './result.js';
import { ApiImg, DocumentCard, KIND } from './document-files.js';
import { kindName, KINDS } from './document-kinds.js';
import { date } from '../kit/format.js';
import { useFormats } from '../kit/formats.js';
import { Amt } from '../kit/amount.js';
import { Seg } from '../kit/fields.js';
import { Grid } from '../kit/grid/grid.js';
import { Gallery } from '../kit/grid/gallery.js';
import { readKept, writeKept } from '../kit/grid/kept.js';
import { inForce, keptQuery } from '../kit/grid/filtering.js';
import { ReloadTool } from '../kit/grid/reload.js';
import { rowActions } from '../kit/grid/row-actions.js';
import { Empty, Failed } from '../kit/bits.js';
import * as msg from '../kit/words.js';

/** What a document is attached to, by kind, as the Attached filter offers them. */
const ATTACHED = [
  { value: 'transaction', label: 'A transaction' },
  { value: 'account', label: 'An account' },
  { value: 'person', label: 'A person' },
  { value: 'item', label: 'An item' },
  { value: 'expense', label: 'A qualified expense' },
  { value: 'gift', label: 'A gift' },
  { value: 'donation', label: 'A donation' },
  { value: 'tax-document', label: 'A tax document' },
];

/**
 * The columns the list is filtered by, by the server (S13.8.5.3).
 * @type {Record<string, import('../kit/grid/filtering.js').FilterDef>}
 */
const FILTERS = {
  kind: { kind: 'choice', choices: () => KINDS.map(([value, label]) => ({ value, label })) },
  date: { kind: 'date' },
  payee: { kind: 'text' },
  amount: { kind: 'amount' },
  attached: { kind: 'choice', choices: () => ATTACHED },
  tags: { kind: 'tags' },
  uploaded: { kind: 'date' },
};

/** What it is attached to, as its card says it. @param {any} r */
function Attached({ r }) {
  if (r.readStatus === 'waiting' || r.readStatus === 'reading') {
    return html`<span class="pill info">Reading…</span>`;
  }
  if (r.readStatus === 'failed') return html`<span class="pill bad">unreadable</span>`;
  const more = r.links.length + r.alsoKeptWith - 1;
  if (r.links.length) {
    return html`<span class="pill ok">${r.links[0].accountName || r.links[0].label}${
      more > 0 ? ` +${more}` : ''
    }</span>`;
  }
  if (r.alsoKeptWith) {
    return html`<span class="pill ok">${
      msg.text('label.also-not-shared', { n: r.alsoKeptWith })
    }</span>`;
  }
  if (r.filed) return html`<span class="pill">filed</span>`;
  return html`<span class="pill warn">inbox</span>`;
}

/** A card not read yet: its place held. */
const PLACE = () =>
  html`
    <div class="document loading" aria-hidden="true">
      <div class="thumb"></div>
      <div class="meta">…</div>
    </div>
  `;

/**
 * `fresh` read again when it changes: what the person did themself (an upload) shows at once.
 * @param {{ params: Record<string, any>, name: string, label: string, tools?: any,
 *   onOpen: (r: any, reload: () => void) => void, empty: any, fresh?: number }} p
 */
export function DocumentsList({ params, name, label, tools, onOpen, empty, fresh = 0 }) {
  const fmt = useFormats();
  const [view, setView] = useState(() => /** @type {string} */ (readKept(name).view ?? 'cards'));
  const [filter, setFilter] = useState(() => keptQuery(name, FILTERS));
  const { source, reload } = useResult('/documents', { ...params, filter }, ['document']);
  // Drawn again as rows arrive: the toolbar counts those being read among them.
  const [, redraw] = useState(0);
  useEffect(() => source.listen(() => redraw((n) => n + 1)), [source]);
  // A document the live stream says was deleted goes from the list at once, in either view,
  // before its card asks for a picture that is gone (S12.6).
  const gone = deleted.value;
  useEffect(() => {
    for (const id of gone) source.drop(id);
  }, [gone, source]);
  const tags = useList('/tags');
  const tagMap = tagsById(tags.data);
  useEffect(() => {
    if (fresh) reload();
  }, [fresh]);
  const show = (/** @type {string} */ v) => {
    writeKept(name, 'view', v === 'cards' ? undefined : v);
    setView(v);
  };
  // The rows' filters hold in the gallery too: it says how many, and clears them.
  const kept = Object.keys(inForce(readKept(name).filters ?? {})).length;
  const clear = () => {
    writeKept(name, 'filters', undefined);
    setFilter(undefined);
  };
  const open = (/** @type {any} */ r) => onOpen(r, reload);
  // Being read: counted among the newest, where a document just uploaded is.
  let reading = 0;
  for (let i = 0; i < Math.min(source.count, 100); i++) {
    const r = /** @type {any} */ (source.row(i));
    if (r && (r.readStatus === 'waiting' || r.readStatus === 'reading')) reading++;
  }
  const columns = [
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
      id: 'kind',
      header: 'Kind',
      width: 130,
      filter: FILTERS.kind,
      cell: (/** @type {any} */ r) => html`<span class="small">${kindName(r.kind)}</span>`,
    },
    {
      id: 'date',
      header: 'Date',
      width: 120,
      filter: FILTERS.date,
      cell: (/** @type {any} */ r) =>
        html`<span class="small dim">${r.date ? date(r.date) : '—'}</span>`,
    },
    {
      id: 'payee',
      header: 'Payee',
      width: 220,
      grow: true,
      filter: FILTERS.payee,
      cell: (/** @type {any} */ r) => html`<span>${r.payee || r.fileName}</span>`,
    },
    {
      id: 'amount',
      header: 'Amount',
      width: 120,
      num: true,
      filter: FILTERS.amount,
      cell: (/** @type {any} */ r) => (r.amount ? html`<${Amt} v=${r.amount} />` : ''),
    },
    {
      id: 'attached',
      header: 'Attached To',
      width: 180,
      filter: FILTERS.attached,
      cell: (/** @type {any} */ r) => html`<${Attached} r=${r} />`,
    },
    {
      id: 'tags',
      header: 'Tags',
      width: 140,
      filter: {
        ...FILTERS.tags,
        choices: () => tagChoices(tags.data),
      },
      cell: (/** @type {any} */ r) =>
        html`<${TagChips} ids=${r.tagIds} names=${r.tags} byId=${tagMap} />`,
    },
    {
      id: 'uploaded',
      header: 'Uploaded',
      width: 130,
      filter: FILTERS.uploaded,
      cell: (/** @type {any} */ r) => html`<span class="small dim">${fmt.day(r.uploadedAt)}</span>`,
    },
    rowActions(1, (/** @type {any} */ r) => [{
      glyph: 'eye',
      tip: `Open ${r.payee || r.fileName}`,
      asks: true,
      onClick: () => open(r),
    }]),
  ];
  return html`
    <div class="toolbar mt">
      ${tools}${reading
        ? html`<span class="pill info">${
          msg.text('label.documents-being-read', { n: reading })
        }</span>`
        : null}
      <span class="spacer"></span>
      ${view === 'cards' && kept
        ? html`
          <button type="button" class="btn sm" data-tip="Clear the filters set in the rows"
            onClick=${clear}>${kept} Filter${kept === 1 ? '' : 's'} ×</button>
        `
        : null}
      <${Seg} label="View" value=${view} onChange=${show}
        options=${[['cards', 'Cards'], ['rows', 'Rows']]} />
      <${ReloadTool} source=${source} onReload=${reload} />
    </div>
    ${source.failed ? html`<${Failed} error=${source.failed} />` : view === 'rows'
      ? html`
        <${Grid} label=${label} columns=${columns} source=${source} height="flow"
          rowKey=${(/** @type {any} */ r) => r.id} name=${name} readonly=${true}
          onFilters=${(/** @type {any} */ q) => setFilter(q ? JSON.stringify(q) : undefined)}
          empty=${empty} />
      `
      : html`
        <div class="mt">
          <${Gallery} label=${label} source=${source} rowKey=${(/** @type {any} */ r) => r.id}
            placeholder=${PLACE} empty=${html`<${Empty}>${empty}</${Empty}>`}
            card=${(/** @type {any} */ r) =>
              html`<${DocumentCard} r=${r} onOpen=${() => open(r)} />`} />
        </div>
      `}
  `;
}
