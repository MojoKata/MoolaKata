// The Share dialog (requirements S10.4): every active user, then every active group, each with
// None · Read · Write, then each linked server's people with None · Read; who has access through a group is shown "via" it. Nothing changes until
// Save, which saves the item's grants as records of a draft (S12.15). For a portfolio, it names
// the accounts each person sees by name alone (S5.1.2).
import { useState } from 'preact/hooks';
import { html } from '../app/html.js';
import { api } from '../api/client.js';
import { useDialogGuide } from './help.js';
import { Seg, Switch } from '../kit/fields.js';
import { Record as Rec } from '../app/draft.js';
import { DraftDialog, useDraft } from './draft-form.js';
import { FIELDS } from '../api/fields.js';
import { Avatar, Empty, Loading } from '../kit/bits.js';
import { Tile } from './groups.js';
import { Icon } from '../kit/icon.js';
import * as msg from '../kit/words.js';

const ALLOWS =
  /** @type {[string, string][]} */ ([['none', 'None'], ['read', 'Read'], ['write', 'Write']]);
const REMOTE = /** @type {[string, string][]} */ ([['none', 'None'], ['read', 'Read']]);

/** Each shareable kind's shares: its share table's prefix and its record's fields. */
const SHARES = /** @type {Record<string, [string, string]>} */ ({
  account: ['AcShr', 'AccountShareRecord'],
  portfolio: ['PfShr', 'PortfolioShareRecord'],
  budget: ['BdShr', 'BudgetShareRecord'],
  projection: ['PjShr', 'ProjectionShareRecord'],
  person: ['PnShr', 'PersonShareRecord'],
  'giving-plan': ['GvShr', 'GivingPlanShareRecord'],
  'tax-book': ['TbShr', 'TaxBookShareRecord'],
  document: ['DcShr', 'DocumentShareRecord'],
});

/** @type {Map<string, typeof Rec>} */
const recs = new Map();

/**
 * A grant of one kind (S10.4): an item shared with a user or a group, a record of the dialog's
 * draft, saved as its kind's share.
 * @param {string} kind
 */
export function shareRec(kind) {
  let cls = recs.get(kind);
  if (!cls) {
    const [prefix, fields] = SHARES[kind];
    cls = class extends Rec {
      /** @override */
      static prefix = prefix;
      /** @override */
      static fields = FIELDS[fields];
      /** @override */
      static defaults = {
        userId: null,
        groupId: null,
        includeReceipts: false,
        includeDocuments: false,
      };
    };
    recs.set(kind, cls);
  }
  return cls;
}

/**
 * What *Include receipts* and *Include documents* send, for the kinds whose screens name
 * documents (S11.5.1): each tick its own kinds. A document's own share has neither: it is
 * what crosses (S10.4).
 */
const FILES = /** @type {Record<string, [string, string]>} */ ({
  account: [
    'Its receipts and its transactions’, with what was read from them,',
    'Its statements, contracts and its other documents',
  ],
  'giving-plan': ['Its donations’ receipts', 'Its donations’ other documents'],
  'tax-book': ['Its receipts', 'Its tax forms’ files (a W-2, a 1099) and other documents'],
});
/** The two ticks, by the field each sets and how it is labeled. */
const TICKS = /** @type {[string, string, number][]} */ ([
  ['includeReceipts', 'Include receipts', 0],
  ['includeDocuments', 'Include documents', 1],
]);

/** @param {{ close: (v?: any) => void, kind: string, id: string, name: string }} p */
export function ShareDialog({ close, kind, id, name }) {
  const ShareRec = shareRec(kind);
  useDialogGuide('dialog-share');
  const [view, setView] = useState(/** @type {any} */ (null));
  // Each grant the item has is a record; giving one adds it, None removes it (S12.15).
  const f = useDraft(async (draft) => {
    const v = await api.get(`/shares/${kind}/${id}`);
    const people = [...v.users, ...v.links.flatMap((/** @type {any} */ l) => l.users)];
    for (const u of people) {
      if (u.shareId) {
        draft.load(ShareRec, {
          id: u.shareId,
          version: u.version,
          targetId: id,
          userId: u.id,
          allow: u.allow,
          includeReceipts: u.includeReceipts,
          includeDocuments: u.includeDocuments,
        });
      }
    }
    for (const g of v.groups) {
      if (g.shareId) {
        draft.load(ShareRec, {
          id: g.shareId,
          version: g.version,
          targetId: id,
          groupId: g.id,
          allow: g.allow,
        });
      }
    }
    setView(v);
  }, [kind, id]);
  const draft = f.draft;
  const all = /** @type {Rec[]} */ (draft?.records || []);
  /** The grant for a user or a group, or for an account of a portfolio's, if any. */
  const grant = (/** @type {string} */ key, /** @type {string} */ who, item = id) =>
    all.find((r) => r.get(key) === who && r.get('targetId') === item);
  const allowed = (/** @type {string} */ key, /** @type {string} */ who) => {
    const r = grant(key, who);
    return r && !r.removed ? r.get('allow') : 'none';
  };
  const linkOf = (/** @type {string} */ uid) =>
    view?.links.find((/** @type {any} */ l) =>
      l.users.some((/** @type {any} */ u) => u.id === uid)
    );
  const tickOn = (/** @type {any} */ l, /** @type {string} */ field) =>
    l.users.some((/** @type {any} */ u) => {
      const r = grant('userId', u.id);
      return r && !r.removed && r.get(field);
    });
  const setAllow = (/** @type {string} */ key, /** @type {string} */ who) =>
  (
    /** @type {string} */ v,
  ) => {
    if (!draft) return;
    const r = grant(key, who);
    if (v === 'none') {
      if (r) draft.remove(r);
      return;
    }
    if (r) {
      if (r.removed) draft.unremove(r);
      r.set('allow', v);
      return;
    }
    const l = key === 'userId' ? linkOf(who) : null;
    draft.add(ShareRec, {
      targetId: id,
      [key]: who,
      allow: v,
      includeReceipts: !!(l && tickOn(l, 'includeReceipts')),
      includeDocuments: !!(l && tickOn(l, 'includeDocuments')),
    });
  };
  const setTick = (
    /** @type {any} */ l,
    /** @type {string} */ field,
    /** @type {boolean} */ on,
  ) => {
    for (const u of l.users) {
      const r = grant('userId', u.id);
      if (r && !r.removed) r.set(field, on);
    }
  };
  // Share these accounts too (S5.1.2): each hidden account the owner holds, at Read, to the
  // group or person the portfolio is shared with (a group's, so its members hold the
  // accounts while they are in it, S10.5), saved with the rest.
  const yours = new Set(
    (view?.accounts || []).filter((/** @type {any} */ a) => a.yours).map((/** @type {any} */ a) =>
      a.id
    ),
  );
  const pending = (view?.shareToo || []).flatMap((/** @type {any} */ to) => {
    const key = to.groupId ? 'groupId' : 'userId';
    const who = to.groupId || to.userId;
    return /** @type {string[]} */ (to.accountIds).filter((a) =>
      yours.has(a) && !grant(key, who, a)
    )
      .map((a) => [key, who, a]);
  });
  const accountsToo = () => {
    for (const [key, who, a] of pending) {
      draft?.add(shareRec('account'), { targetId: a, [key]: who, allow: 'read' });
    }
  };
  const users = Object.fromEntries(
    [...(view?.users || []), ...(view?.links || []).flatMap((/** @type {any} */ l) => l.users)]
      .map((/** @type {any} */ u) => [u.id, allowed('userId', u.id)]),
  );
  const groups = Object.fromEntries(
    (view?.groups || []).map((/** @type {any} */ g) => [g.id, allowed('groupId', g.id)]),
  );
  const setUsers = (/** @type {Record<string, string>} */ next) => {
    for (const [uid, v] of Object.entries(next)) if (v !== users[uid]) setAllow('userId', uid)(v);
  };
  const setGroups = (/** @type {Record<string, string>} */ next) => {
    for (const [gid, v] of Object.entries(next)) if (v !== groups[gid]) setAllow('groupId', gid)(v);
  };
  // A linked server's people are named too (S13.7.2).
  const everyone = [
    ...view?.users || [],
    ...(view?.links || []).flatMap((/** @type {any} */ l) => l.users),
  ];
  // Named by the group or person the portfolio is shared with, as the button shares: a group,
  // not its members of the moment (S5.1.2, S10.5).
  const hiddenNames = (view?.shareToo || []).map((/** @type {any} */ to) => ({
    who: to.groupId
      ? view.groups.find((/** @type {any} */ g) => g.id === to.groupId)?.name
      : everyone.find((/** @type {any} */ u) => u.id === to.userId)?.displayName,
    group: !!to.groupId,
    accounts: /** @type {string[]} */ (to.accountIds).map((a) =>
      view.accounts.find((/** @type {any} */ x) => x.id === a)?.name
    ),
  }));
  return html`
    <${DraftDialog} f=${f} title=${`Share “${name}”`} close=${close} what="These shares"
      done="Sharing saved">
        ${!view ? html`<${Loading} />` : html`
          ${hiddenNames.length
            ? html`
              <div class="notice warn" style=${{ marginBottom: '12px' }}>
                <${Icon} name="alert" />
                <div>
                        ${hiddenNames.map((h) =>
                          html`<div>${
                            msg.shown('note.share-seen-by-name', {
                              who: h.who,
                              accounts: msg.entries(h.accounts),
                              group: h.group ? 'yes' : 'no',
                            })
                          }</div>`
                        )}
                        <div class="toolbar mt" style=${{ marginBottom: 0 }}>${pending.length
                          ? html`
                            <button type="button" class="btn sm primary" onClick=${accountsToo}
                            >Share These Accounts Too</button>
                          `
                          : html`<span class="small dim">Shared at Read when you save.</span>`}</div></div>
              </div>
            `
            : null}
          <div class="share-list">
            <h4>People</h4>
            ${view.users.length
              ? view.users.map((/** @type {any} */ u) =>
                html`
                  <div class="list-item">
                    <${Avatar} name=${u.displayName} image=${u.avatar} id=${u.id} />
                    <div class="grow">${u.displayName}${u.via.length
                      ? html`<div class="small dim">via ${
                        u.via.map((/** @type {any} */ v) => `${v.groupName} (${v.allow})`).join(
                          ', ',
                        )
                      }</div>`
                      : null}</div>
                    <${Seg} label=${msg.text('label.access-for', {
                      name: u.displayName,
                    })} value=${users[u.id]} options=${ALLOWS}
                      onChange=${(/** @type {string} */ v) => setUsers({ ...users, [u.id]: v })} />
                  </div>
                `
              )
              : html`<${Empty}>No one else uses this server yet</${Empty}>`}
            ${view.groups.length ? html`<h4>Groups</h4>` : null}
            ${view.groups.map((/** @type {any} */ g) =>
              html`
                <div class="list-item">
                  <${Tile} group="physical-assets" icon="users" />
                  <div class="grow">${g.name}<div class="small dim">${g
                    .members} member${g.members === 1 ? '' : 's'}</div></div>
                  <${Seg} label=${msg.text('label.access-for', {
                    name: g.name,
                  })} value=${groups[g.id]} options=${ALLOWS}
                    onChange=${(/** @type {string} */ v) => setGroups({ ...groups, [g.id]: v })} />
                </div>
              `
            )}
            ${view.links.map((/** @type {any} */ l) =>
              html`
                <h4>On ${l.serverName}${l.householdName
                  ? html`${' '}<span class="small dim">${l.householdName}</span>`
                  : null}</h4>
                ${l.users.map((/** @type {any} */ u) =>
                  html`
                    <div class="list-item">
                      <${Avatar} name=${u.displayName} id=${u.id} />
                      <div class="grow">${u.displayName}</div>
                      <${Seg} label=${msg.text('label.access-for', {
                        name: u.displayName,
                      })} value=${users[u.id]}
                        options=${REMOTE} onChange=${(/** @type {string} */ v) =>
                          setUsers({ ...users, [u.id]: v })} />
                    </div>
                  `
                )}
                ${FILES[kind] && l.users.some((/** @type {any} */ u) => users[u.id] === 'read')
                  ? TICKS.map(([field, label, i]) =>
                    html`<div class="list-item"><span class="grow">${label}<div
                      class="small dim">${
                      msg.text('label.share-files-cross', {
                        files: FILES[kind][i],
                        server: l.serverName,
                      })
                    }</div></span><${Switch}
                      label=${
                      msg.text('label.tick-for-server', { label, server: l.serverName })
                    } id=${l.linkId + '-' + field}
                      help=${field === 'includeReceipts' ? 'include-receipts' : 'include-documents'}
                      on=${tickOn(l, field)}
                      onChange=${(/** @type {boolean} */ v) => setTick(l, field, v)} /></div>`
                  )
                  : null}
              `
            )}
          </div>
        `}
    </${DraftDialog}>
  `;
}
