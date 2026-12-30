// Documents (requirements S9, S12.2.11): drop files to upload them, asked first whether they
// are receipts and who sees them (S9.1.1); the inbox of documents attached to nothing yet, the
// filed ones (S9.10), by kind (S9.9); search; and the documents as a gallery of cards or a grid
// of rows (#932).
import { useState } from 'preact/hooks';
import { useLocation } from 'preact-iso';
import { html } from '../app/html.js';
import { useTitle } from '../components/frame.js';
import { useGuide } from '../components/help.js';
import { Chips } from '../kit/bits.js';
import { Select } from '../kit/fields.js';
import { Icon } from '../kit/icon.js';
import { openDialog } from '../kit/dialog.js';
import { ACCEPT, KINDS } from '../components/document.js';
import { DocumentsList } from '../components/documents-list.js';
import { later } from '../app/later.js';

// Drawn or opened only after the first paint: loaded by import() (S17.3.4).
const DocumentDialog = later(() => import('../components/document.js'), 'DocumentDialog');
const UploadDialog = later(() => import('../components/upload-dialog.js'), 'UploadDialog');

export default function Documents() {
  useTitle('Documents');
  useGuide('documents');
  // `?show=inbox`, the Dashboard's line to it, opens on the inbox (S12.2.11).
  const { query } = useLocation();
  const [show, setShow] = useState(
    query.show === 'inbox' || query.show === 'filed' ? query.show : 'all',
  );
  const [kind, setKind] = useState('');
  const [q, setQ] = useState('');
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState(false);
  const [fresh, setFresh] = useState(0);
  const send = async (/** @type {FileList | File[]} */ files) => {
    if (!files.length) return;
    setBusy(true);
    const made = /** @type {any[]} */ (
      await openDialog(UploadDialog, { files: [...files], sharing: true })
    ) || [];
    setBusy(false);
    setFresh((n) => n + 1);
    if (made.length === 1) {
      openDialog(DocumentDialog, { id: made[0].id }).then(() => setFresh((n) => n + 1));
    }
  };
  return html`
    <label class=${'drop' + (over ? ' over' : '')} for="f-document-files"
      onDragOver=${(/** @type {DragEvent} */ e) => {
        e.preventDefault();
        setOver(true);
      }}
      onDragLeave=${() => setOver(false)}
      onDrop=${(/** @type {DragEvent} */ e) => {
        e.preventDefault();
        setOver(false);
        send(e.dataTransfer?.files || []);
      }}>
      <${Icon} name="upload" />
      <div style=${{ marginTop: '6px' }}><b>${busy
        ? 'Uploading…'
        : 'Drop PDFs or photos here'}</b>, or click to choose.</div>
      <input id="f-document-files" class="sr-only" type="file" multiple accept=${ACCEPT}
        onChange=${(/** @type {any} */ e) => {
          send(e.currentTarget.files);
          e.currentTarget.value = '';
        }} />
    </label>
    <${DocumentsList} params=${{
      show,
      q: q || undefined,
      kind: kind || undefined,
    }} name="documents" label="Documents" fresh=${fresh}
      onOpen=${(/** @type {any} */ r, /** @type {() => void} */ reload) =>
        openDialog(DocumentDialog, { id: r.id }).then(reload)}
      empty=${q
        ? 'No document matches'
        : show === 'inbox'
        ? 'The inbox is empty'
        : show === 'filed'
        ? 'Nothing filed yet'
        : 'No documents yet'}
      tools=${html`
        <${Chips} label="Show" value=${show} onChange=${setShow}
          options=${[['all', 'All'], ['inbox', 'Inbox'], ['filed', 'Filed']]} />
        <${Select} id="f-kind" aria-label="Kind" data-help="kind" value=${kind}
          options=${[['', 'Any kind'], ...KINDS]} onChange=${setKind} />
        <input class="in" style=${{ maxWidth: '280px' }} id="f-search" value=${q}
          placeholder="Search the documents' text, payee, amount…" aria-label="Search documents"
          onInput=${(/** @type {any} */ e) => setQ(e.currentTarget.value)} />
      `} />
  `;
}
