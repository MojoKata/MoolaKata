// Accounts (requirements S12.2.2): every account the user owns or holds a share of, grouped,
// each with its type, institution, balance, change, when it was last updated and its sharing
// marks (S10.6). New account and Import start here.
import { useState } from 'preact/hooks';
import { html } from '../app/html.js';
import { canAdd, whyNot } from '../app/draft.js';
import { useList } from '../app/hooks.js';
import { ago } from '../kit/format.js';
import { onColor } from '../kit/palette.js';
import { AVATAR_COLOR, useTitle } from '../components/frame.js';
import { useGuide } from '../components/help.js';
import { Amt } from '../kit/amount.js';
import { Avatar, Chips, Empty, Failed, Loading } from '../kit/bits.js';
import { GROUP_LABELS, Tile } from '../components/groups.js';
import { Icon } from '../kit/icon.js';
import { openDialog } from '../kit/dialog.js';
import { BY_TYPE } from '../account-types/index.js';
import { Action } from '../kit/state.js';
import { asNumber, ListGrid } from '../components/listgrid.js';
import { rowActions } from '../kit/grid/row-actions.js';
import { later } from '../app/later.js';
import * as msg from '../kit/words.js';

// Drawn or opened only after the first paint: loaded by import() (S17.3.4).
const ShareDialog = later(() => import('../components/share.js'), 'ShareDialog');
const NewAccount = later(() => import('./new-account.js'), 'NewAccount');
const ImportDialog = later(() => import('./import.js'), 'ImportDialog');

const FILTERS = /** @type {[string, string][]} */ ([
  ['all', 'All'],
  ['mine', 'Mine'],
  ['with-me', 'Shared with me'],
  ['by-me', 'Shared by me'],
]);
const ORDER = [
  'banking',
  'investing',
  'retirement',
  'education',
  'crypto',
  'giving',
  'liabilities',
  'physical-assets',
];

/** The sharing marks on an account's row (S10.6). @param {{ a: any }} p */
export function ShareMarks({ a }) {
  if (a.access.mine) {
    const mine = 'Shared by me';
    // Its words for a screen reader too: an icon and a count say nothing alone (S12.8).
    return a.sharedWith
      ? html`<span class="mark" data-tip=${mine}><span class="sr-only">${mine}</span><${Icon}
          name="share" /> ${a.sharedWith}</span>`
      : null;
  }
  // An owner made inactive is still named, so the account stays theirs (S10.1.7).
  const said = msg.text('label.shared-with-me-by', {
    owner: a.ownerName,
    inactive: a.ownerActive === false ? 'yes' : 'no',
    access: a.access.writable ? 'write' : 'read',
  });
  // Its words for a screen reader too: an avatar and an icon say nothing alone (S12.8).
  return html`<span class="mark" data-tip=${said}><span class="sr-only">${said}</span>
    <${Avatar} sm name=${a.ownerName} image=${a.ownerAvatar} id=${a.ownerId} />
    <${Icon} name=${a.access.writable ? 'pencil' : 'eye'} /></span>`;
}

/** An account's type, institution and mask, as its row says them. @param {any} a */
const about = (a) =>
  [a.institution, a.typeLabel, a.mask ? '··' + a.mask : null].filter(Boolean).join(' · ') +
  (a.closedOn ? ' · closed' : '');

/**
 * A group's accounts on the grid (S12.20, #932): each one's name and kind, its sharing marks
 * (S10.6), when it was last updated with what needs a look, its balance and change; Share at
 * its end.
 * @param {(a: any) => void} share
 */
const columns = (share) => [
  {
    id: 'account',
    header: 'Account',
    width: 320,
    grow: true,
    sortable: true,
    value: (/** @type {any} */ a) => a.name,
    filter: { kind: 'text', value: (/** @type {any} */ a) => `${a.name} ${about(a)}` },
    cell: (/** @type {any} */ a) =>
      html`<a href=${`/ui/accounts/${a.id}`} class="acct-row" style=${{ color: 'inherit' }}><${Tile}
        group=${a.group} icon=${BY_TYPE[a.type]?.icon} /><div><div class="name">${a.name}</div>
        <div class="sub">${about(a)}</div></div></a>`,
  },
  {
    id: 'sharing',
    header: 'Sharing',
    width: 110,
    cell: (/** @type {any} */ a) => html`<${ShareMarks} a=${a} />`,
  },
  {
    id: 'updated',
    header: 'Updated',
    width: 220,
    sortable: true,
    value: (/** @type {any} */ a) => a.lastUpdated || '',
    cell: (/** @type {any} */ a) =>
      html`<span class="small dim"><${Icon} name="sync" /> ${ago(a.lastUpdated)}${
        a.mismatch
          ? html`${' '}<a class="pill warn" href=${`/ui/accounts/${a.id}${
            a.reconcilable ? '/reconcile' : ''
          }`}>mismatch</a>`
          : a.needsAnchor
          ? html`${' '}<a class="pill" href=${`/ui/accounts/${a.id}/reconcile`}>balance needed</a>`
          : null
      }</span>`,
  },
  {
    id: 'balance',
    header: 'Balance',
    width: 150,
    num: true,
    sortable: true,
    value: (/** @type {any} */ a) => asNumber(a.balance),
    filter: { kind: 'amount', value: (/** @type {any} */ a) => a.balance },
    cell: (/** @type {any} */ a) =>
      html`<b><${Amt} v=${a.balance} /></b>${
        a.change != null
          ? html`<div class="small"><${Amt} v=${a.change} signed /> <span class="dim">30d</span></div>`
          : null
      }`,
  },
  rowActions(1, (/** @type {any} */ a) => {
    const why = whyNot(a, 'shareable');
    return [{
      glyph: 'share',
      cls: 'row-tool',
      tip: 'Share',
      label: `Share ${a.name}`,
      asks: true,
      disabled: !!why,
      why: why || undefined,
      onClick: () => share(a),
    }];
  }),
];

export default function Accounts() {
  useTitle('Accounts');
  useGuide('accounts');
  const [filter, setFilter] = useState('all');
  const res = useList('/accounts', {}, ['import', 'share', 'prices']);
  if (res.error) return html`<${Failed} error=${res.error} />`;
  const all = /** @type {any[] | null} */ (res.data);
  if (!all) return html`<${Loading} lines=${6} />`;
  const list = all.filter((a) =>
    filter === 'mine'
      ? a.access.mine
      : filter === 'with-me'
      ? !a.access.mine
      : filter === 'by-me'
      ? a.access.mine && a.sharedWith
      : true
  );
  const labels = /** @type {Record<string, string>} */ (GROUP_LABELS);
  const share = (/** @type {any} */ a) =>
    openDialog(ShareDialog, { kind: 'account', id: a.id, name: a.name }).then(() => res.reload());
  const sum = (/** @type {any[]} */ xs) => {
    let cents = 0n;
    for (const a of xs) cents += BigInt(String(a.balance).replace('.', ''));
    const neg = cents < 0n;
    const s = (neg ? -cents : cents).toString().padStart(3, '0');
    return (neg ? '-' : '') + s.slice(0, -2) + '.' + s.slice(-2);
  };
  return html`
    <div
      class="toolbar">
      <${Chips} label="Show" value=${filter} onChange=${setFilter} options=${FILTERS} />
      <span class="spacer"></span>
      <${Action} why=${all.some((a) => canAdd('Txn', a))
        ? null
        : 'No account here takes transactions from you'}
        onClick=${() =>
          openDialog(ImportDialog, { accounts: all })}><${Icon} name="upload" /> Import</${Action}>
      <button type="button" class="btn primary" onClick=${() => openDialog(NewAccount)}><${Icon}
        name="plus" /> New Account</button></div>
    ${!list.length
      ? html`<${Empty} action=${
        all.length ? null : html`
          <button type="button" class="btn primary"
            onClick=${() => openDialog(NewAccount)}><${Icon} name="plus" /> New Account</button>
        `
      }>${all.length ? 'No accounts match this filter' : 'No accounts yet'}</${Empty}>`
      : null}
    ${ORDER.map((g) => {
      const as = list.filter((a) => a.group === g);
      if (!as.length) return null;
      return html`
        <section aria-labelledby=${'g-' + g}>
          <div
            class="group-head"><h2 id=${'g-' + g}>${labels[g]}</h2><span class="dim small">${as
              .length}</span> <span class="num"><${Amt} v=${sum(as)} /></span></div>
          <${ListGrid} label=${`${labels[g]} accounts`} name=${`accounts-${g}`} rows=${as}
            rowKey=${(/** @type {any} */ a) => a.id} columns=${columns(share)} />
        </section>
      `;
    })}
    <${LinkedHouseholds} />
  `;
}

/** What other households share with you, each in a window of its own (S12.10.1). */
function LinkedHouseholds() {
  const res = useList('/linked', {}, ['share', 'links']);
  const rows = /** @type {any[]} */ (res.data) || [];
  if (!rows.length) return null;
  return html`<section class="card mt" data-help="linked-households"><h3>Linked Households</h3>
    ${
    rows.map((h) =>
      html`
        <a class="list-item" href=${`/ui/linked/${h.linkId}/`} target=${`mk-linked-${h.linkId}`}
          style=${{ color: 'inherit' }}><span class="brand-av" style=${onColor(
            h.avatar?.color,
            AVATAR_COLOR,
          )}>${h.avatar?.initials || '?'}</span><span class="grow"><span class="row-name">${h
            .name}</span><div
                  class="row-more">${msg.text('label.linked-household-items', {
                    n: h.items,
                    ago: ago(h.syncedAt),
                    locked: h.locked ? 'yes' : 'no',
                  })}</div></span><${Icon} name="link" /></a>
      `
    )
  }</section>`;
}
