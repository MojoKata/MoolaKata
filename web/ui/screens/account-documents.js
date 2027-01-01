// An account's Documents tab (requirements S12.2.2). Loaded when the tab is first opened
// (S17.3.4), its list with it.
import { useMemo, useState } from 'preact/hooks';
import { html } from '../app/html.js';
import { openDialog } from '../kit/dialog.js';
import { Icon } from '../kit/icon.js';
import { ACCEPT } from '../components/document-files.js';
import { DocumentsList } from '../components/documents-list.js';
import { DocumentDialog, UploadDialog } from './account-dialogs.js';
import * as msg from '../kit/words.js';

/** The documents kept with the account (its statements), its transactions or what it holds
 * (S12.2.2), with upload as on the Documents screen. @param {{ a: any }} p */
export function AccountDocuments({ a }) {
  const [fresh, setFresh] = useState(0);
  const send = async (/** @type {FileList} */ files) => {
    const made = /** @type {any[]} */ (
      await openDialog(UploadDialog, { files: [...files], sharing: true })
    ) || [];
    setFresh((n) => n + 1);
    if (made.length === 1) {
      openDialog(DocumentDialog, { id: made[0].id, account: { id: a.id, name: a.name } }).then(
        () => setFresh((n) => n + 1),
      );
    }
  };
  const params = useMemo(() => ({ account: a.id }), [a.id]);
  return html`
    <label class="drop" for="f-document-files"><${Icon} name="upload" />
      <div style=${{ marginTop: '6px' }}><b>Drop PDFs or photos here</b>, or click to choose.</div>
      <input id="f-document-files" class="sr-only" type="file" multiple accept=${ACCEPT}
        onChange=${(/** @type {any} */ e) => {
          send(e.currentTarget.files);
          e.currentTarget.value = '';
        }} /></label>
    <${DocumentsList} params=${params} name="account-documents" label=${msg.text(
      'label.documents-of',
      { name: a.name },
    )}
      fresh=${fresh}
      onOpen=${(/** @type {any} */ r, /** @type {() => void} */ reload) =>
        openDialog(DocumentDialog, { id: r.id }).then(reload)}
      empty="No documents yet" />
  `;
}
