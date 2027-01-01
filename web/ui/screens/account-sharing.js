// An account's Sharing tab (requirements S12.2.2): who has it, and Share. Loaded when the tab
// is first opened (S17.3.4).
import { html } from '../app/html.js';
import { useApi } from '../app/hooks.js';
import { openDialog } from '../kit/dialog.js';
import { Empty, Loading } from '../kit/bits.js';
import { Icon } from '../kit/icon.js';
import { ShareDialog } from './account-dialogs.js';

/** @param {{ a: any, reload: () => void }} p */
export function Sharing({ a, reload }) {
  const res = useApi(a.access.shareable ? `/shares/account/${a.id}` : null, {}, ['share']);
  const v = /** @type {any} */ (res.data);
  if (!a.access.shareable) {
    return html`
      <div class="card">
        <h3>Shared with You</h3>
        <div class="list-item">
          <div class="grow">
            ${a.ownerName} shares this account with you at <b>${a.access.writable
              ? 'write'
              : 'read'}</b>.${a.access.writable
              ? ' You can change what it holds: transactions, imports and categories. Its settings and sharing stay with the owner.'
              : ' You can see everything about it, and change nothing.'}</div>
        </div>
      </div>
    `;
  }
  const holders = v
    ? [
      ...v.users.filter((/** @type {any} */ u) => u.allow !== 'none' || u.via.length).map((
        /** @type {any} */ u,
      ) => ({
        name: u.displayName,
        how: u.allow !== 'none'
          ? 'directly'
          : 'via ' + u.via.map((/** @type {any} */ x) => x.groupName).join(', '),
        allow: u.allow !== 'none' ? u.allow : u.via[0].allow,
      })),
      ...v.groups.filter((/** @type {any} */ g) => g.allow !== 'none').map((
        /** @type {any} */ g,
      ) => ({ name: g.name, how: `group of ${g.members}`, allow: g.allow })),
    ]
    : [];
  return html`
    <div
      class="card"><h3>Who Has This Account<span class="spacer"></span><button type="button" class="btn sm"
        onClick=${() =>
          openDialog(ShareDialog, { kind: 'account', id: a.id, name: a.name }).then(() => {
            res.reload();
            reload();
          })}><${Icon} name="share" /> Share</button></h3>
        ${!v
          ? html`<${Loading} />`
          : holders.length
          ? holders.map((x) =>
            html`<div class="list-item"><div class="grow">${x.name}
      <div class="small dim">${x.how}</div></div><span class="pill"><${Icon} name=${
              x.allow === 'write' ? 'pencil' : 'eye'
            } /> ${x.allow}</span></div>`
          )
          : html`<${Empty}>Only you</${Empty}>`}</div>
  `;
}
