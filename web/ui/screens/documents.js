// Documents (requirements S9): drop files to upload them, the inbox of documents attached to
// nothing yet, search, and the documents as a gallery of cards or a grid of rows (#932).
import { useState } from 'preact/hooks';
import { useLocation } from 'preact-iso';
import { html } from '../app/html.js';
import { useTitle } from '../components/frame.js';
import { useGuide } from '../components/help.js';
import { Chips } from '../kit/bits.js';
import { Icon } from '../kit/icon.js';
import { openDialog } from '../kit/dialog.js';
import { ACCEPT, DocumentDialog, uploadAll } from '../components/document.js';
import { DocumentsList } from '../components/documents-list.js';

export default function Documents() {
  useTitle('Documents');
  useGuide('documents');
  // `?show=inbox`, the Dashboard's line to it, opens on the inbox (S12.2.11).
  const { query } = useLocation();
  const [show, setShow] = useState(query.show === 'inbox' ? 'inbox' : 'all');
  const [q, setQ] = useState('');
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState(false);
  const [fresh, setFresh] = useState(0);
  const send = async (/** @type {FileList | File[]} */ files) => {
    if (!files.length) return;
    setBusy(true);
    const made = await uploadAll(files);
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
    }} name="documents" label="Documents" fresh=${fresh}
      onOpen=${(/** @type {any} */ r, /** @type {() => void} */ reload) =>
        openDialog(DocumentDialog, { id: r.id }).then(reload)}
      empty=${q
        ? 'No document matches'
        : show === 'inbox'
        ? 'The inbox is empty'
        : 'No documents yet'}
      tools=${html`
        <${Chips} label="Show" value=${show} onChange=${setShow}
          options=${[['all', 'All'], ['inbox', 'Inbox']]} />
        <input class="in" style=${{ maxWidth: '280px' }} id="f-search" value=${q}
          placeholder="Search the documents' text, payee, amount…" aria-label="Search documents"
          onInput=${(/** @type {any} */ e) => setQ(e.currentTarget.value)} />
      `} />
  `;
}
