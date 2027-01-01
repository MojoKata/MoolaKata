// The upload dialog (requirements S9.1.1): what an upload says of every file it brings, asked
// before the files are sent. *Receipt(s)?*: on, each is a receipt, read and put in the inbox;
// off, its kind is guessed and it is Filed at once (S9.9.1, S9.10). On the Documents screen it
// asks *Shared with* too, the share picker of the local users and groups, Everyone at Read by
// default, and of each linked server's people, a document shared with one crossing that link
// (S11.5.1); a record's Documents card asks only Receipt(s)?, the record deciding who sees it.
import { useEffect, useState } from 'preact/hooks';
import { html } from '../app/html.js';
import { api } from '../api/client.js';
import { useDialogGuide } from './help.js';
import { Dialog } from '../kit/dialog.js';
import { Seg, Switch } from '../kit/fields.js';
import { Avatar, Loading } from '../kit/bits.js';
import { Tile } from './groups.js';
import { saveNow } from './draft-form.js';
import { shareRec } from './share.js';
import { uploadAll } from './document-files.js';
import * as msg from '../kit/words.js';

const ALLOWS =
  /** @type {[string, string][]} */ ([['none', 'None'], ['read', 'Read'], ['write', 'Write']]);
/** A linked server's person reads a document, never writes it (S10.4, S11.5.1). */
const REMOTE = /** @type {[string, string][]} */ ([['none', 'None'], ['read', 'Read']]);
/** The built-in Everyone group's id (S10.1.8): every database has it. */
export const EVERYONE = 'Group_00000000000000000000000000';

/**
 * Asks, uploads and shares: resolves to the documents made, or nothing when closed unasked.
 * @param {{ close: (v?: any) => void, files: File[], sharing?: boolean }} p
 */
export function UploadDialog({ close, files, sharing = false }) {
  useDialogGuide('dialog-upload');
  const [receipt, setReceipt] = useState(true);
  const [who, setWho] = useState(/** @type {any} */ (null));
  const [allow, setAllow] = useState(
    /** @type {Record<string, string>} */ ({ [`groupId:${EVERYONE}`]: 'read' }),
  );
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (sharing) {
      api.get('/shares/grantees').then(setWho, () => setWho({ users: [], groups: [], links: [] }));
    }
  }, [sharing]);
  const n = files.length;
  const go = async () => {
    setBusy(true);
    const made = await uploadAll(files, {
      receipt: receipt ? 'true' : 'false',
      filed: receipt ? 'false' : 'true',
    });
    const grants = Object.entries(allow).filter(([, v]) => v !== 'none');
    if (sharing && grants.length && made.length) {
      // Each of its shares a grant of its own (S9.6, S10.4), saved at once.
      await saveNow((draft) => {
        for (const r of made) {
          for (const [key, v] of grants) {
            const [field, id] = key.split(':');
            draft.add(shareRec('document'), { targetId: r.id, [field]: id, allow: v });
          }
        }
      }).catch(() => {});
    }
    close(made);
  };
  const row = (
    /** @type {string} */ key,
    /** @type {string} */ name,
    /** @type {any} */ pic,
    options = ALLOWS,
  ) =>
    html`
      <div class="list-item">${pic}<div class="grow">${name}</div><${Seg}
        label=${msg.text('label.access-for', { name })} value=${allow[key] ||
          'none'} options=${options}
        onChange=${(/** @type {string} */ v) => setAllow({ ...allow, [key]: v })} /></div>
    `;
  return html`
    <${Dialog} title=${n === 1 ? `Upload ${files[0].name}` : `Upload ${n} Files`} close=${close}
      footer=${html`
        <button type="button" class="btn" onClick=${() => close()}>Cancel</button>
        <button type="button" class="btn primary" disabled=${busy}
          onClick=${go}>${busy ? 'Uploading…' : 'Upload'}</button>
      `}>
      <div class="list-item"><span class="grow" data-help="upload-receipt">${n === 1
        ? 'Receipt?'
        : 'Receipts?'}</span><${Switch} id="upload-receipt" label=${n === 1
        ? 'Receipt?'
        : 'Receipts?'} on=${receipt} onChange=${setReceipt} /></div>
      ${sharing
        ? html`
          <h4 data-help="shared-with">Shared With</h4>
          ${!who ? html`<${Loading} />` : html`
            ${who.groups.map((/** @type {any} */ g) =>
              row(`groupId:${g.id}`, g.name, html`<${Tile} group="physical-assets" icon="users" />`)
            )}
            ${who.users.map((/** @type {any} */ u) =>
              row(
                `userId:${u.id}`,
                u.displayName,
                html`<${Avatar} name=${u.displayName} image=${u.avatar} id=${u.id} />`,
              )
            )}
            ${(who.links || []).map((/** @type {any} */ l) =>
              html`
                <h4>On ${l.serverName}${l.householdName
                  ? html`${' '}<span class="small dim">${l.householdName}</span>`
                  : null}</h4>
                ${l.users.map((/** @type {any} */ u) =>
                  row(
                    `userId:${u.id}`,
                    u.displayName,
                    html`<${Avatar} name=${u.displayName} id=${u.id} />`,
                    REMOTE,
                  )
                )}
              `
            )}
          `}
        `
        : null}
    </${Dialog}>
  `;
}
