// A document (requirements S9): its card in a grid, uploading files, and the dialog that shows
// one with its fields, what it is attached to, and the transactions it may belong to.
import { useEffect, useRef, useState } from 'preact/hooks';
import { html } from '../app/html.js';
import { Amt } from '../kit/amount.js';
import { api } from '../api/client.js';
import { useApi, useList, useSubmit } from '../app/hooks.js';
import { date, money } from '../kit/format.js';
import { useFormats } from '../kit/formats.js';
import { useDialogGuide } from './help.js';
import { Icon } from '../kit/icon.js';
import { RowActions } from '../kit/list-actions.js';
import { openDialog } from '../kit/dialog.js';
import { ShareDialog } from './share.js';
import { toast } from '../kit/toast.js';
import { Record as Rec, whyNot, whyRead } from '../app/draft.js';
import { DraftDialog, RecField, useDraft } from './draft-form.js';
import { FIELDS } from '../api/fields.js';
import { TagsField } from './tags.js';
import { confirmAction } from '../kit/confirm.js';
import { Action, Attention, Empty, StatePill } from '../kit/state.js';
import { Switch } from '../kit/fields.js';
import { asNumber, ListGrid, useRecEdit } from './listgrid.js';
import { rowActions } from '../kit/grid/row-actions.js';
import { Dec } from '../kit/dec.js';
import { addsUp, linesSum } from './document-lines.js';

export const ACCEPT = 'application/pdf,image/jpeg,image/png,image/webp,image/heic,.heic';
/** A document's file kind, as its card names it. */
export const KIND = /** @type {Record<string, string>} */ ({
  'application/pdf': 'PDF',
  'image/jpeg': 'JPG',
  'image/png': 'PNG',
  'image/webp': 'WebP',
  'image/heic': 'HEIC',
});
export { kindName, KINDS } from './document-kinds.js';
import { KINDS } from './document-kinds.js';

/**
 * Uploads files one request each, so a batch works through them; returns what was made.
 * `fields`: what the upload says of every file (S9.1.1): `receipt` ('true' or 'false'), a
 * dialog's `kind`, `filed`.
 * @param {FileList | File[]} list
 * @param {Record<string, string>} [fields]
 */
export async function uploadAll(list, fields = {}) {
  const made = [];
  for (const f of [...list]) {
    try {
      // Built here, not in the client: the Dashboard's first screen loads that (S12.1).
      const form = new FormData();
      form.append('file', f);
      for (const [k, v] of Object.entries(fields)) form.append(k, v);
      made.push(await api.post('/documents', null, /** @type {any} */ ({ form })));
    } catch (e) {
      toast(`${f.name}: ${/** @type {any} */ (e).message}`);
    }
  }
  if (made.length) toast(`Uploaded ${made.length} document${made.length === 1 ? '' : 's'}`);
  return made;
}

/**
 * A picture from the API, fetched with the session and shown from memory: thumbnails and
 * photos load the way every other answer does.
 * @param {{ src: string, alt: string, class?: string }} p
 */
export function ApiImg({ src, alt, class: cls }) {
  const [url, setUrl] = useState('');
  useEffect(() => {
    let made = '';
    let live = true;
    fetch(src, { credentials: 'same-origin' }).then((r) => (r.ok ? r.blob() : null)).then((b) => {
      if (live && b) setUrl(made = URL.createObjectURL(b));
    }, () => {});
    return () => {
      live = false;
      if (made) URL.revokeObjectURL(made);
    };
  }, [src]);
  return url ? html`<img src=${url} alt=${alt} class=${cls} />` : null;
}

/** @param {{ r: any, onOpen: () => void }} p */
export function DocumentCard({ r, onOpen }) {
  const fmt = useFormats();
  return html`
    <button type="button" class="document" onClick=${onOpen} aria-label=${'Document ' +
      (r.payee || r.fileName)}>
      <div class="thumb"><span class="pill kind">${KIND[r.mediaType] || ''}</span>${r
          .hasThumbnail
        ? html`<${ApiImg} src=${`/ui/api/documents/${r.id}/thumbnail`} alt="" />`
        : html`<div class="paper"><i></i><i style=${{ width: '70%' }}></i><i></i><i style=${{
          width: '50%',
        }}></i></div>`}</div>
      <div class="meta">
        <div class="ellipsis" style=${{ fontWeight: 550 }}>${r.payee ||
          r.fileName}</div>
        <div class="dim">${r.date ? date(r.date) : fmt.day(r.uploadedAt)}${r.amount
          ? html`
            ${'\u00a0· '}<span class="amt">${money(r.amount)}</span>
          `
          : ''}</div>
        <div style=${{
          marginTop: '4px',
        }}>${r.readStatus === 'waiting' || r.readStatus === 'reading'
          ? html`<span class="pill info">Reading…</span>`
          : r.readStatus === 'failed'
          ? html`<span class="pill bad">unreadable</span>`
          : r.links.length
          ? html`<span class="pill ok">${r.links[0].accountName || r.links[0].label}${
            r.links.length + r.alsoKeptWith > 1 ? ` +${r.links.length + r.alsoKeptWith - 1}` : ''
          }</span>`
          : r.alsoKeptWith
          ? html`<span class="pill ok">+${r.alsoKeptWith} not shared</span>`
          : r.filed
          ? html`<span class="pill">filed</span>`
          : html`<span class="pill warn">inbox</span>`}</div>
      </div>
    </button>
  `;
}

/**
 * Keep (S14.10.1.3): how long the file is kept, and what sets it, in its tooltip; a warning by
 * it only while the file expires within 90 days or has expired, and Keep is off (S14.10.3).
 * @param {{ r: any, rec: any }} p
 */
function KeepRow({ r, rec }) {
  const on = !!rec.get('keep');
  const tip = on ? 'Kept for ever' : r.keptWhy;
  const warn = !on && r.keptWarn
    ? html`<${StatePill} tone="warn" why=${tip}>${r.keptWarn}</${StatePill}>`
    : null;
  return html`
    <div class="list-item"><span class="grow"><span tabindex="0" data-tip=${tip}
      aria-description=${tip}>Keep</span> ${warn}</span><${Switch} on=${on} label="Keep" why=${whyRead(
        r,
      )}
      onChange=${(/** @type {boolean} */ v) => rec.set('keep', v)} /></div>
  `;
}

/** A document (S9.8), as its dialog's draft edits it: what was read or typed, and Keep. */
class DocumentRec extends Rec {
  /** @override */
  static prefix = 'Docmt';
  /** @override */
  static fields = FIELDS.DocumentRecord;
}

/** What a document is attached to (S9.3): made or taken away, never changed. */
export class DocumentLinkRec extends Rec {
  /** @override */
  static prefix = 'DcLnk';
  /** @override */
  static fields = FIELDS.DocumentLinkRecord;
}

/** One line of a document (S9.8.9.1): typed or corrected in its dialog, saved with it. */
export class DocumentLineRec extends Rec {
  /** @override */
  static prefix = 'DcLin';
  /** @override */
  static fields = FIELDS.DocumentLineRecord;
  /** @override */
  static defaults = { quantity: '1', unitPrice: null, splitId: null };
  /** @override */
  static ownedBy = ['documentId'];
}

/** A document's line a gift's cost is made of, and how many of it (S7.8.9.3). */
export class GiftLineRec extends Rec {
  /** @override */
  static prefix = 'GfLin';
  /** @override */
  static fields = FIELDS.GiftLineRecord;
  /** @override */
  static ownedBy = ['giftId'];
}

/** What a line is, as the draft and the API hold it. */
const LINE_FIELDS = [
  'documentId',
  'position',
  'description',
  'quantity',
  'unitPrice',
  'amount',
  'splitId',
];

/**
 * A receipt's lines, loaded into a draft as records of their own (S9.8.9.1).
 * @param {any} draft @param {string} documentId
 */
export async function loadLines(draft, documentId) {
  const got = await api.get(`/documents/${documentId}/lines`);
  for (const l of got.items) {
    draft.load(DocumentLineRec, {
      id: l.id,
      version: l.version,
      ...Object.fromEntries(LINE_FIELDS.map((k) => [k, l[k]])),
    });
  }
}

/** A document's live lines in a draft, in their places on it. @param {any} draft @param {string} documentId */
export const linesIn = (draft, documentId) =>
  /** @type {DocumentLineRec[]} */ (draft.records.filter((/** @type {any} */ x) =>
    x instanceof DocumentLineRec && !x.removed && x.get('documentId') === documentId
  )).sort((a, b) => a.get('position') - b.get('position'));

const WHAT = ['description', 'quantity', 'unitPrice', 'amount'];

/**
 * The document's **Lines** grid (S9.8.9.2): values at rest, a cell edited by its own field; a line
 * read from the receipt marked so until a person changes it; Add Line and Remove, off while
 * something uses the line, its tooltip saying what. Its records are the dialog's draft's.
 * @param {{ draft: any, id: string, canEdit: boolean, why: string | null }} p
 */
function DocumentLines({ draft, id, canEdit, why }) {
  const edit = useRecEdit();
  // Not read again once Delete has the document, as the document itself isn't: the stream's word
  // of its own delete may come before the dialog closes, and the lines are gone by then.
  const gone = !!(/** @type {DocumentRec | undefined} */ (draft?.get(id)))?.removed;
  const info = useList(gone ? null : `/documents/${id}/lines`, {}, ['document']);
  /** @type {Map<string, any>} */
  const known = new Map((info.data || []).map((l) => [l.id, l]));
  const rows = linesIn(draft, id);
  const read = (/** @type {DocumentLineRec} */ r) =>
    !!known.get(r.id)?.fromReading && !WHAT.some((n) => r.isChanged(n));
  /** @param {string} name @param {string} header @param {any} o */
  const col = (name, header, o = {}) => ({
    id: name,
    header,
    help: 'lines',
    ...o,
    cell: o.cell || ((/** @type {DocumentLineRec} */ r) => r.get(name) ?? ''),
    edit: edit(
      (/** @type {DocumentLineRec} */ r) => r,
      name,
      (/** @type {any} */ _r, /** @type {DocumentLineRec} */ rec) =>
        html`<${RecField} rec=${rec} name=${name} bare label=${header} help="lines" />`,
      () => canEdit,
    ),
  });
  return html`
    <div class="field mt" id="x-lines" data-help="lines">
      <${ListGrid} label="Lines" name="document-lines" rows=${rows} readonly=${!canEdit}
        rowKey=${(/** @type {DocumentLineRec} */ r) => r.id}
        empty=${html`<${Empty}>No lines</${Empty}>`}
        columns=${[
          col('description', 'Description', {
            grow: true,
            min: 160,
            cell: (/** @type {DocumentLineRec} */ r) =>
              html`${r.get('description') ?? ''}${
                read(r)
                  ? html`${' '}<span class="pill info" title="Read from the receipt">read</span>`
                  : null
              }`,
          }),
          col('quantity', 'Qty', {
            width: 70,
            num: true,
            value: (/** @type {DocumentLineRec} */ r) => asNumber(r.get('quantity')),
          }),
          col('unitPrice', 'Unit Price', {
            width: 100,
            num: true,
            cell: (/** @type {DocumentLineRec} */ r) =>
              r.get('unitPrice') == null ? '' : html`<${Amt} v=${r.get('unitPrice')} />`,
          }),
          col('amount', 'Amount', {
            width: 100,
            num: true,
            cell: (/** @type {DocumentLineRec} */ r) =>
              r.get('amount') == null ? '' : html`<${Amt} v=${r.get('amount')} />`,
          }),
          rowActions(1, (/** @type {DocumentLineRec} */ r) => {
            const used = known.get(r.id)?.usedBy;
            const off = why || (used && !r.isChanged('splitId') ? used : null);
            return [{
              glyph: 'x',
              tip: `Remove ${r.get('description') || 'the line'}`,
              disabled: !!off,
              why: off || undefined,
              help: 'lines',
              onClick: () => draft.remove(r),
            }];
          }),
        ]} />
      <div class="toolbar" style=${{ margin: '6px 0 0' }}>
        <${Action} class="btn sm" why=${why} onClick=${() => {
          const last = rows.reduce((n, r) => Math.max(n, Number(r.get('position'))), -1);
          draft.add(DocumentLineRec, {
            documentId: id,
            position: last + 1,
            description: null,
            amount: null,
          });
        }}>Add Line</${Action}>
      </div>
    </div>
  `;
}

/**
 * The flag (S9.8.9.3) while the lines as they stand and the tax don't add up to the amount:
 * the lines' sum, the tax and the amount.
 * @param {{ rows: DocumentLineRec[], rec: any }} p
 */
function LinesAddUp({ rows, rec }) {
  const lines = rows.filter((r) => r.get('amount') != null).map((r) => ({
    id: r.id,
    amount: Dec.of(r.get('amount')),
  }));
  if (addsUp(lines, rec.get('tax'), rec.get('amount')) !== false) return null;
  return html`
    <${Attention} tone="warn" icon=${html`<${Icon} name="alert" />`}>The lines do not add up to the
      total: lines ${html`<${Amt} v=${String(linesSum(lines))} />`} + tax ${html`<${Amt} v=${
        rec.get('tax') ?? '0.00'
      } />`} · amount ${rec.get('amount') == null
        ? 'none'
        : html`<${Amt} v=${rec.get('amount')} />`}</${Attention}>
  `;
}

/**
 * One document: the picture or PDF, its fields, and what it is attached to, a draft saved
 * together: attaching and detaching are its links made and taken away. Uploaded on an account's
 * Documents tab (S12.2.2), it opens with that `account` already chosen, so Save attaches it there;
 * attaching a transaction instead takes that choice back, and closing leaves it in the inbox.
 * @param {{ close: (v?: any) => void, id: string, account?: { id: string, name: string } }} p
 */
export function DocumentDialog({ close, id, account }) {
  const fmt = useFormats();
  useDialogGuide('dialog-document');
  const f = useDraft(async (draft) => {
    const got = await api.get(`/documents/${id}`);
    draft.load(DocumentRec, got);
    await loadLines(draft, id);
    for (const l of got.links) {
      if (!l.id) continue; // a tax document's file: kept with the document
      const data = { id: l.id, version: l.version, documentId: id, kind: l.kind, itemId: l.itemId };
      draft.load(DocumentLinkRec, data);
    }
    // Where the form starts, so closing asks nothing: the account it was uploaded on.
    if (account && !got.links.some((/** @type {any} */ l) => l.accountId === account.id)) {
      draft.add(DocumentLinkRec, { documentId: id, kind: 'account', itemId: account.id });
    }
  }, [id]);
  const rec = /** @type {DocumentRec | undefined} */ (f.draft?.get(id) ?? undefined);
  // Read again as the live stream says documents changed, but not once Delete has it: the
  // stream's word of its own delete may come before the dialog closes.
  const res = useApi(rec?.removed ? null : `/documents/${id}`, {}, ['document']);
  const r = /** @type {any} */ (res.data);
  // The draft and its save as they stand now: one read again while Delete asks first (what
  // reading filled in) is the one Yes deletes (S9.5, S12.16).
  const live = useRef(
    /** @type {{ draft: any, rec: any, save: any }} */ ({
      draft: null,
      rec: null,
      save: null,
    }),
  );
  // What reading fills in of the person's fields (its `version`) comes into the draft while
  // nothing in it has changed. The reading itself (`versionBackEnd`) is drawn from the document
  // as read again, the draft and the version it saves against untouched (S9.8.4, S13.8.6).
  useEffect(() => {
    if (r && rec && !f.draft?.changed && rec.version !== r.version) f.reload();
  }, [r?.version]);
  const again = useSubmit(async () => {
    await api.post(`/documents/${id}/read`);
    toast('Queued to read again');
    res.reload();
  });
  // The dialog opens once the document has come, so its first field takes the focus.
  if (!r || !rec || !f.draft) return null;
  const draft = f.draft;
  const linkRecs = /** @type {DocumentLinkRec[]} */ (
    draft.records.filter((x) => x instanceof DocumentLinkRec && !x.removed)
  );
  // What it stays attached to, then what this draft attaches: a match it was offered.
  const kept = r.links.filter((/** @type {any} */ l) =>
    !l.id || linkRecs.some((x) => x.id === l.id)
  );
  const added = linkRecs.filter((x) => x.state === 'new').map((x) => {
    if (x.get('kind') === 'account') {
      return { label: `${account?.name} · attached when you save`, rec: x };
    }
    const m = r.matches.find((/** @type {any} */ m) => m.transactionId === x.get('itemId'));
    // Not saved yet: the draft's to take back.
    return { ...m, rec: x };
  });
  const attach = (/** @type {string} */ tid) => {
    // A transaction instead of the account it was uploaded on.
    for (const x of linkRecs) if (x.state === 'new' && x.get('kind') === 'account') draft.remove(x);
    draft.add(DocumentLinkRec, { documentId: id, kind: 'transaction', itemId: tid });
  };
  const detach = (/** @type {any} */ l) => {
    const x = l.rec || draft.get(l.id);
    if (x) draft.remove(x);
  };
  const canEdit = r.access.writable;
  // Only a receipt is read for its fields and lines, and matched to a transaction (S9.9).
  const receipt = rec.get('kind') === 'receipt';
  const reading = r.readStatus === 'waiting' || r.readStatus === 'reading';
  /** "Read from the receipt" under a field still holding what was read from it. */
  const hint = (/** @type {string} */ field, /** @type {string} */ key) =>
    r.filled.includes(field) && r.suggested[key]
      ? `Read from the receipt · ${r.suggested[key].confidence}% sure`
      : undefined;
  const file = `/ui/api/documents/${id}/file`;
  return html`
    <${DraftDialog} f=${f} title=${r.fileName} wide close=${close} what="This document"
      done=${(/** @type {any} */ d) => (d.get(id)?.removed ? 'Document deleted' : 'Saved')}
      saveWhy=${draft?.changed ? null : whyRead(r)}
      extra=${({ save }) => {
        live.current = { draft, rec, save };
        return html`
          <${Action} class="btn danger" style=${{ marginRight: 'auto' }}
            disabled=${save.busy} why=${whyNot(r, 'deletable') ||
              (r.links.length || linkRecs.length
                ? 'Detach it first'
                : r.alsoKeptWith
                ? 'It is kept with something not shared with you'
                : null)} onClick=${async () => {
              if (!(await confirmAction({ title: 'Delete This Document?' }))) return;
              const now = live.current;
              now.draft.remove(now.rec);
              const o = await now.save.run().catch(() => null);
              if (o?.status !== 'asks' && o?.status !== 'saved') now.draft.unremove(now.rec);
            }}>Delete</${Action}>
        `;
      }}>
      <div class="split" style=${{ alignItems: 'flex-start' }}>
        <div class="document-view">
          ${r.filePrunedAt
            ? html`
              <${Attention} tone="info" icon=${html`<${Icon} name="info" />`}>${r
                .kept}</${Attention}>
            `
            : r.mediaType === 'application/pdf'
            ? html`<a href=${file} target="_blank" rel="noopener" class="pdf-open">
              ${
              r.hasThumbnail
                ? html`
                  <${ApiImg} src=${`/ui/api/documents/${id}/thumbnail`}
                    alt="The PDF's first page" />
                `
                : null
            }<span class="btn sm"><${Icon} name="download" /> Open the PDF</span></a>`
            : html`<a href=${file} target="_blank" rel="noopener" title="Open full size"><${ApiImg}
              src=${file} alt=${'Document ' + r.fileName} /></a>`}
          ${r.text
            ? html`
              <details class="mt">
                <summary class="small">${receipt
                  ? 'Text read from the receipt'
                  : 'Text read from it'}</summary>
                <div class="ocr-text mt">${r.text}</div>
              </details>
            `
            : null}
          <div class="toolbar mt" style=${{
            margin: '8px 0 0',
          }}><span class="small dim">${r.readMethod ===
              'text'
            ? "Read from the PDF's text layer"
            : r.readMethod === 'ocr'
            ? 'Read with OCR'
            : r.readMethod === 'both'
            ? "Read from the PDF's text layer and with OCR"
            : ''}${r.suggested.card ? ` · card ending ${r.suggested.card.value}` : ''}</span><span
              class="spacer"></span>${// A pruned file never comes back: nothing to read again (S14.10.5).
              r.filePrunedAt ? null : html`
                <${Action} class="btn sm" disabled=${again.busy}
                  why=${whyRead(r) || (reading ? 'Being read now' : null)}
                  onClick=${() =>
                    again.run().catch((e) =>
                      toast(e.message)
                    )}><${Icon} name="refresh" /> Read Again</${Action}>
              `}</div>
          ${r.filePrunedAt ? null : html`<${KeepRow} r=${r} rec=${rec} />`}
          <p class="small dim">${KIND[r.mediaType]} · ${(r.size / 1024).toFixed(
            0,
          )} KB · uploaded ${fmt.day(r.uploadedAt)}${!r.access.mine ? ` by ${r.ownerName}` : ''}</p>
        </div>
        <div style=${{ flex: '0 1 280px' }}>
          <${RecField} rec=${rec} name="kind" label="Kind" id="document-kind" options=${KINDS}
            disabled=${!canEdit} />
          <div class="list-item"><span class="grow" data-help="document-filed">Filed</span><${Switch}
            id="document-filed" label="Filed" on=${!!rec.get('filed')} why=${whyRead(r)}
            onChange=${(/** @type {boolean} */ v) => rec.set('filed', v)} /></div>
          <div class="toolbar">
            <${Action} class="btn sm" data-help="share"
              why=${whyNot(r, 'shareable')} onClick=${() =>
                openDialog(ShareDialog, { kind: 'document', id, name: r.fileName })}><${Icon}
              name="share" /> Share</${Action}></div>
          ${reading
            ? html`
              <${Attention} tone="info" icon=${html`<${Icon} name="refresh" />`}>Being read on the
                server</${Attention}>
            `
            : r.readStatus === 'failed'
            ? html`
              <${Attention} tone="bad" icon=${html`<${Icon} name="alert" />`}>Could not read it:${' '}
                ${r.readError}</${Attention}>
            `
            : r.totalChecked === false && !rec.get('totalChecked')
            ? html`
              <${Attention} tone="warn" icon=${html`<${Icon} name="alert" />`}>The text and the
                scan disagree: check the total. Text ${html`<${Amt} v=${r.suggested.total?.value} />`} · scan ${r
                    .scanTotal === null
                  ? 'reads no total'
                  : html`<${Amt} v=${r.scanTotal} />`}<div class="toolbar" style=${{
                  margin: '8px 0 0',
                }}>${[r.suggested.total?.value ?? null, r.scanTotal].filter((v) => v !== null).map((
                  /** @type {string} */ v,
                ) =>
                  html`
                    <${Action} class="btn sm" why=${whyRead(r)} onClick=${() => {
                      // Picked, it is the person's amount, as one typed is (S9.8.2.1.1).
                      rec.set('amount', v);
                      rec.set('totalChecked', true);
                    }}>Use ${html`<${Amt} v=${v} />`}</${Action}>
                  `
                )}</div></${Attention}>
            `
            : null}
          <div class="row">
            <${RecField} rec=${rec} name="date" label="Date" id="document-date" type="date"
              hint=${hint('date', 'date')} disabled=${!canEdit} />
            <${RecField} rec=${rec} name="amount" label="Amount" id="document-amount"
              hint=${hint('amount', 'total')} disabled=${!canEdit} />
            <${RecField} rec=${rec} name="tax" label="Tax" id="document-tax"
              hint=${hint('tax', 'tax')} disabled=${!canEdit} />
          </div>
          <${RecField} rec=${rec} name="payee" label="Payee" id="document-payee"
            hint=${hint('payee', 'merchant')} disabled=${!canEdit} />
          <${RecField} rec=${rec} name="notes" label="Notes" id="document-notes"
            disabled=${!canEdit} />
          <${TagsField} rec=${rec} draft=${draft} id="document-tags" readOnly=${whyRead(r)} />
          <h4 class="small dim" data-help="attached-to" id="x-attached-to">Attached To</h4>
          ${kept.length || added.length
            ? [...kept, ...added].map((/** @type {any} */ l) =>
              html`<div class="list-item"><div class="grow small">${
                l.transactionId
                  ? html`
                    ${l.payee || 'Transaction'} · <span class="amt">${money(l.amount)}</span><div
                      class="dim">${l.accountName} · ${date(l.date)}${l.rec
                        ? ' · attached when you save'
                        : ''}</div>
                  `
                  : l.label
              }</div>${html`
                <${RowActions} actions=${[
                  {
                    glyph: 'unlink',
                    tip: 'Detach',
                    tone: 'deny',
                    why: whyRead(r) ||
                      (l.rec || l.access?.deletable ? null : 'Only its owner detaches it'),
                    onClick: () => detach(l),
                  },
                ]} />
              `}</div>`
            )
            : r.alsoKeptWith
            ? null
            : html`<${Empty}>Nothing yet</${Empty}>`}
          ${r.alsoKeptWith
            ? html`
              <p class="small dim"
                id="x-also-kept">Also kept with ${r.alsoKeptWith} ${r
                    .alsoKeptWith === 1
                  ? 'thing'
                  : 'things'} not shared with you.</p>
            `
            : null}
          ${!receipt
            ? null
            : r.matches.length && !added.some((/** @type {any} */ l) => l.transactionId)
            ? html`
              <div class="notice mt">
                <${Icon} name="clip" />
                <div><b>Attach to</b> ${r.matches[0].payee || 'a transaction'} · ${html`<${Amt} v=${
                  r.matches[0].amount
                } />`} · ${date(r.matches[0].date)} · ${r.matches[0].accountName}?
                            <div class="toolbar" style=${{ margin: '8px 0 0' }}>${r.matches.map((
                              /** @type {any} */ m,
                              /** @type {number} */ i,
                            ) =>
                              html`
                                <${Action} class=${'btn sm' + (i ? '' : ' primary')}
                                  why=${whyRead(r)} onClick=${() => attach(m.transactionId)}>${i
                                    ? `${m.payee || 'Transaction'} · ${date(m.date)}`
                                    : 'Attach'}</${Action}>
                              `
                            )}</div></div>
              </div>
            `
            : !kept.length && !added.length
            ? html`<${Empty}>${
              r.amount ? 'No matching transaction yet' : 'No date and amount yet'
            }</${Empty}>`
            : null}
        </div>
      </div>
      ${receipt
        ? html`
          <${LinesAddUp} rows=${linesIn(draft, id)} rec=${rec} />
          <${DocumentLines} draft=${draft} id=${id} canEdit=${canEdit} why=${whyRead(r)} />
        `
        : null}
      </${DraftDialog}>
  `;
}
