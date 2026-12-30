// A record's Documents card (requirements S9.3): an account's on its Overview (a loan's among
// them, S12.2.2) and a person's on their page (S12.2.8). It lists what is kept on the record but
// its statements, opens each in its dialog and detaches it; **Add Document** uploads, asking
// only *Receipt(s)?* (S9.1.1), and **Attach from the inbox** attaches one uploaded already. Each
// is saved at once. A person a linked server's user is here also has that server's documents
// about them, read only (S11.5.1.2).
import { useState } from 'preact/hooks';
import { html } from '../app/html.js';
import { useList } from '../app/hooks.js';
import { Empty, Failed, Loading } from '../kit/bits.js';
import { openDialog } from '../kit/dialog.js';
import { Select } from '../kit/fields.js';
import { Icon } from '../kit/icon.js';
import { RowActions } from '../kit/list-actions.js';
import { toast } from '../kit/toast.js';
import { Action } from '../kit/state.js';
import { saveNow } from './draft-form.js';
import { ACCEPT, DocumentLinkRec } from './document-files.js';
import { kindName } from './document-kinds.js';
import { date } from '../kit/format.js';
import { later } from '../app/later.js';

// Drawn or opened only after the first paint: loaded by import() (S17.3.4).
const DocumentDialog = later(() => import('./document.js'), 'DocumentDialog');
const UploadDialog = later(() => import('./upload-dialog.js'), 'UploadDialog');

/**
 * @param {{ kind: 'account' | 'person', id: string, why: string | null, list: string,
 *   tip: string }} p `list`: the path that lists what is kept on it; `tip`: the upload button's
 *   tooltip; `why`: why the person cannot change what it keeps, else none.
 */
export function DocumentsCard({ kind, id, why, list, tip }) {
  const docs = useList(list, {}, ['document']);
  const inbox = useList('/documents', { show: 'inbox' }, ['document']);
  const [busy, setBusy] = useState(false);
  const rows = /** @type {any[]} */ (docs.data) || [];
  const free = /** @type {any[]} */ (inbox.data) || [];
  const input = `f-${kind}-files`;
  /** Each document kept on the record, saved at once. @param {string[]} ids */
  const keep = async (ids) => {
    await saveNow((draft) => {
      for (const d of ids) draft.add(DocumentLinkRec, { documentId: d, kind, itemId: id });
    });
    docs.reload();
    inbox.reload();
  };
  const failed = (/** @type {any} */ e) => toast(e.message);
  const send = async (/** @type {FileList} */ files) => {
    setBusy(true);
    try {
      const made = /** @type {any[]} */ (await openDialog(UploadDialog, { files: [...files] })) ||
        [];
      if (made.length) {
        await keep(made.map((r) => r.id));
        toast(made.length === 1 ? 'Document kept' : `${made.length} documents kept`);
      }
    } catch (e) {
      failed(e);
    } finally {
      setBusy(false);
    }
  };
  const detach = async (/** @type {any} */ r) => {
    // Listed because it is kept on the record other than as a statement: that link is there.
    const ln = r.links.find((/** @type {any} */ l) =>
      l.kind === kind && l.itemId === id && !l.statement
    );
    await saveNow((draft) => {
      const x = draft.load(DocumentLinkRec, {
        id: ln.id,
        version: ln.version,
        documentId: r.id,
        kind,
        itemId: id,
      });
      draft.remove(x);
    }).then(() => {
      toast('Document detached');
      docs.reload();
      inbox.reload();
    }, failed);
  };
  return html`
    <div class="card mt"><h3 data-help="documents">Documents</h3>
      ${docs.error
        ? html`<${Failed} error=${docs.error} retry=${docs.reload} />`
        : !docs.data
        ? html`<${Loading} lines=${2} />`
        : rows.length
        ? rows.map((r) =>
          html`
            <div class="list-item"><span class="grow"><button type="button" class="link-btn"
              onClick=${() => openDialog(DocumentDialog, { id: r.id }).then(docs.reload)}><${Icon}
              name="clip" /> ${r.fileName}</button></span><${RowActions} actions=${[
                {
                  glyph: 'unlink',
                  tip: 'Detach',
                  label: 'Detach ' + r.fileName,
                  tone: 'deny',
                  why,
                  onClick: () => detach(r),
                },
              ]} /></div>
          `
        )
        : html`<${Empty}>No documents yet</${Empty}>`}
      <div class="toolbar mt">
        ${why
          ? html`
            <${Action} class="btn sm" why=${why}><${Icon} name="upload" /> Add Document</${Action}>
          `
          : html`
            <label class="btn sm" for=${input} data-tip=${tip}><${Icon}
              name="upload" /> ${busy ? 'Uploading…' : 'Add Document'}</label><input
              id=${input} class="sr-only" type="file" multiple
              accept=${ACCEPT} data-help="documents" onChange=${(/** @type {any} */ e) => {
                send(e.currentTarget.files);
                e.currentTarget.value = '';
              }} />
          `}
        <${Select} id=${`f-attach-${kind}-document`} aria-label="Attach from the inbox"
          data-help="documents" disabled=${!!why || !free.length}
          value="" options=${[
            ['', free.length ? 'Attach from the inbox…' : 'The inbox is empty'],
            ...free.map((r) => [r.id, r.fileName]),
          ]} onChange=${(/** @type {string} */ v) => {
            if (v) keep([v]).then(() => toast('Document kept'), failed);
          }} />
      </div>
    </div>
  `;
}

/**
 * A linked server's documents about a person (S10.10.1, S11.5.1.2), on the page of the person a
 * user of that server is here: read only, a card a link that shares one with the reader, each
 * opening its file; a locked copy says where its access key is entered.
 * @param {{ id: string }} p the person's
 */
export function LinkedDocumentsCard({ id }) {
  const res = useList(`/persons/${id}/linked-documents`);
  if (res.error) return html`<${Failed} error=${res.error} retry=${res.reload} />`;
  const links = /** @type {any[]} */ (res.data || []).filter((l) => l.locked || l.files.length);
  return links.map((l) =>
    html`
      <div class="card mt"><h3 data-help="linked-documents">Documents<span
        class="small dim" style=${{ fontWeight: 400 }}>${' '}on ${l.serverName}</span></h3>
        ${l.locked
          ? html`<${Empty}>Locked: <a href=${`/ui/linked/${l.linkId}`}
            target=${`mk-linked-${l.linkId}`}>open ${l.serverName}</a> to enter its access key</${Empty}>`
          : l.files.map((/** @type {any} */ f) =>
            f.arrived === false
              ? html`
                <div
                  class="list-item"><${Icon} name="clip" /><span class="grow">${f.meta.payee ||
                    kindName(
                      f.meta.kind,
                    )}</span><span class="pill warn" title="Asked for again at the next exchange"
                                >not arrived</span></div>
              `
              : html`
                <a class="list-item" href=${`/ui/api/linked/${l.linkId}/files/${f.id}`}
                  target="_blank" rel="noopener" style=${{ color: 'inherit' }}><${Icon}
                                name="clip" /><span class="grow">${f.meta.payee ||
                                  kindName(f.meta.kind)}<div
                                class="small dim">${[
                                  kindName(f.meta.kind),
                                  f.meta.date ? date(f.meta.date) : '',
                                ].filter(Boolean)
                                  .join(' · ')}</div></span></a>
              `
          )}
      </div>
    `
  );
}
