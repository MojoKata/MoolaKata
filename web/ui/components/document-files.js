// A document's files (requirements S9.1): uploading them, a picture fetched with the session, a
// document's card, and what it is attached to. A module of its own, without the document's
// dialog, so a screen that lists or uploads documents loads no dialog for it (S17.3.4).
import { useEffect, useState } from 'preact/hooks';
import { html } from '../app/html.js';
import { api } from '../api/client.js';
import { FIELDS } from '../api/fields.js';
import { Record as Rec } from '../app/draft.js';
import { date, money } from '../kit/format.js';
import { useFormats } from '../kit/formats.js';
import { toast } from '../kit/toast.js';
import * as msg from '../kit/words.js';

export const ACCEPT = 'application/pdf,image/jpeg,image/png,image/webp,image/heic,.heic';
/** A document's file kind, as its card names it. */
export const KIND = /** @type {Record<string, string>} */ ({
  'application/pdf': 'PDF',
  'image/jpeg': 'JPG',
  'image/png': 'PNG',
  'image/webp': 'WebP',
  'image/heic': 'HEIC',
});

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
    // Through the API's client, as every request is: held while the session is swapped
    // (S13.7.1).
    api.blob(src.replace(/^\/ui\/api/, '')).then((/** @type {Blob} */ b) => {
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
    <button type="button" class="document" onClick=${onOpen} aria-label=${msg.text(
      'label.document-named',
      { name: r.payee || r.fileName },
    )}>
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
          ? html`<span class="pill ok">${
            msg.text('label.also-not-shared', { n: r.alsoKeptWith })
          }</span>`
          : r.filed
          ? html`<span class="pill">filed</span>`
          : html`<span class="pill warn">inbox</span>`}</div>
      </div>
    </button>
  `;
}

/** What a document is attached to (S9.3): made or taken away, never changed. */
export class DocumentLinkRec extends Rec {
  /** @override */
  static prefix = 'DcLnk';
  /** @override */
  static fields = FIELDS.DocumentLinkRecord;
}
