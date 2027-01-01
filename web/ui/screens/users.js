// Users and Groups, for admins (requirements S10.1): invitations, the active switch, groups and
// the built-in Admins group.
import { useState } from 'preact/hooks';
import { html } from '../app/html.js';
import { api } from '../api/client.js';
import { useList, useSubmit } from '../app/hooks.js';
import { ago } from '../kit/format.js';
import { useFormats } from '../kit/formats.js';
import { useTitle } from '../components/frame.js';
import { useDialogGuide, useGuide } from '../components/help.js';
import { Avatar, Chips, Failed, Loading } from '../kit/bits.js';
import { Icon } from '../kit/icon.js';
import { Dialog, openDialog } from '../kit/dialog.js';
import { Field, FormError, Input, Refusal, Select, Switch } from '../kit/fields.js';
import { toast } from '../kit/toast.js';
import { withReauth } from '../components/reauth.js';
import { Record } from '../app/draft.js';
import { FIELDS } from '../api/fields.js';
import { DraftDialog, RecField, saveNow, useDraft } from '../components/draft-form.js';
import { ListGrid } from '../components/listgrid.js';
import { rowActions } from '../kit/grid/row-actions.js';
import { RowActions } from '../kit/list-actions.js';
import * as msg from '../kit/words.js';

export default function Users() {
  const fmt = useFormats();
  useTitle('Users and Groups');
  useGuide('users');
  const users = useList('/users');
  const groups = useList('/groups');
  const requests = useList('/signup-requests', {}, ['signup']);
  const [show, setShow] = useState('active');
  const [busy, setBusy] = useState('');
  const u = /** @type {any[]} */ (users.data);
  const g = /** @type {any[]} */ (groups.data);
  if (users.error || groups.error) {
    return html`<${Failed} error=${users.error || groups.error} />`;
  }
  if (!u || !g) return html`<${Loading} lines=${8} />`;
  const name = (/** @type {string} */ id) => g.find((x) => x.id === id)?.name;
  const reload = () => {
    users.reload();
    groups.reload();
    requests.reload();
  };
  const setActive = async (/** @type {any} */ x, /** @type {boolean} */ on) => {
    setBusy(x.id);
    try {
      await saveNow((d) => d.load(UserRec, x).set('active', on));
      toast(`${x.displayName} is ${on ? 'active again' : 'inactive: their sessions ended'}`);
    } catch (e) {
      toast(/** @type {any} */ (e).message);
    } finally {
      setBusy('');
      reload();
    }
  };
  const asked = u.filter((x) => !x.active && x.reactivationAskedAt);
  const list = u.filter((x) => show === 'all' || x.active);
  const waiting = /** @type {any[]} */ (requests.data || []);
  return html`
    ${waiting.length
      ? html`<div class="card"><h3>Requests<span class="pill warn">${waiting.length}</span></h3>
        ${waiting.map((r) => html`<${SignupRequest} r=${r} groups=${g} done=${reload} />`)}</div>`
      : null}
    ${asked.length
      ? html`<div class="card"><h3>Asked to Be Made Active Again<span class="pill warn">${asked.length}</span></h3>
      ${
        asked.map((x) =>
          html`
            <div class="list-item">
              <${Avatar} name=${x.displayName} image=${x.avatar} id=${x.id} />
              <div class="grow">${x.displayName} · ${x.email}<div class="small dim">asked ${ago(
                x.reactivationAskedAt,
              )}</div></div>
              <${RowActions} actions=${[
                {
                  glyph: 'check',
                  tip: 'Activate',
                  tone: 'accent',
                  why: busy === x.id ? 'Working…' : null,
                  onClick: () => setActive(x, true),
                },
              ]} />
            </div>
          `
        )
      }</div>`
      : null}
    <div class="toolbar mt"><h2 style=${{
      margin: 0,
      fontSize: '15px',
    }}>Users</h2><span class="spacer"></span>
      <${Chips} label="Show" value=${show} onChange=${setShow} options=${[['active', 'Active'], [
        'all',
        'All, with inactive',
      ]]} />
      <button type="button" class="btn primary" onClick=${() =>
        openDialog(NewUser, { groups: g }).then((x) => x && reload())}>
        <${Icon} name="plus" /> New User</button></div>
    <${ListGrid} label="Users" name="users" rows=${list} rowKey=${(/** @type {any} */ x) => x.id}
      columns=${userColumns({ name, busy, setActive, reload, groups: g })} empty="No users" />
    <div class="toolbar mt"><h2 style=${{
      margin: 0,
      fontSize: '15px',
    }}>Groups</h2><span class="spacer"></span>
      <button type="button" class="btn" onClick=${() =>
        openDialog(GroupDialog, { users: u }).then((x) => x && reload())}>
        <${Icon} name="plus" /> New Group</button></div>
    <${ListGrid} label="Groups" name="groups" rows=${g} rowKey=${(/** @type {any} */ x) => x.id}
      columns=${groupColumns({ users: u, fmt, reload })} empty="No groups" />
  `;
}

/** An Edit tool, a row's pencil (S12.20.15). @param {string} who @param {() => void} onClick */
const editTool = (who, onClick) => [{
  glyph: 'pencil',
  cls: 'row-tool',
  tip: `Edit ${who}`,
  label: `Edit ${who}`,
  asks: true,
  onClick,
}];

/**
 * The Users' columns (S10.1), on the grid (S12.20, #932): each user's name and groups, their
 * sign-in, the Active switch, which saves at once, and the row actions Resend Invitation and
 * Edit.
 * @param {{ name: (id: string) => string | undefined, busy: string,
 *   setActive: (x: any, on: boolean) => void, reload: () => void, groups: any[] }} p
 */
const userColumns = ({ name, busy, setActive, reload, groups }) => [
  {
    id: 'name',
    header: 'Name',
    width: 260,
    grow: true,
    sortable: true,
    value: (/** @type {any} */ x) => x.displayName,
    filter: { kind: 'text', value: (/** @type {any} */ x) => x.displayName },
    cell: (/** @type {any} */ x) =>
      html`
        <div class="acct-row">
          <${Avatar} name=${x.displayName} image=${x.avatar} id=${x.id} />
          <div>
            <div class="name">${x.displayName}</div>
            <div class="small">${x.groupIds.length
              ? x.groupIds.map((/** @type {string} */ id) =>
                html`
                  <span class="pill">${name(id)}</span>
                `
              )
              : html`<span class="dim">no groups</span>`}</div>
          </div>
        </div>
      `,
  },
  {
    id: 'username',
    header: 'Username',
    width: 140,
    sortable: true,
    value: (/** @type {any} */ x) => x.username,
    filter: { kind: 'text', value: (/** @type {any} */ x) => x.username },
    cell: (/** @type {any} */ x) => html`<span class="dim">${x.username}</span>`,
  },
  {
    id: 'email',
    header: 'Email',
    width: 220,
    sortable: true,
    value: (/** @type {any} */ x) => x.email,
    filter: { kind: 'text', value: (/** @type {any} */ x) => x.email || null },
    cell: (/** @type {any} */ x) => html`<span class="dim">${x.email}</span>`,
  },
  {
    id: 'signIn',
    header: '',
    width: 280,
    cell: (/** @type {any} */ x) =>
      x.invited ? html`<span class="pill warn">invited</span>` : html`
        ${x.twoStep ? html`<span class="pill ok">two-step</span>${' '}` : null}<span
          class="small dim">${x.lastSignInAt
            ? msg.text('label.signed-in-ago', { ago: ago(x.lastSignInAt) })
            : 'never signed in'}</span>
      `,
  },
  {
    id: 'active',
    header: 'Active',
    width: 90,
    num: true,
    filter: { kind: 'bool', value: (/** @type {any} */ x) => x.active },
    cell: (/** @type {any} */ x) =>
      html`
        <${Switch} on=${x.active} label=${msg.text('label.active-for', {
          name: x.displayName,
        })} disabled=${busy === x.id}
          id=${'active-' + x.username} help="active" onChange=${(/** @type {boolean} */ v) =>
            setActive(x, v)} />
      `,
  },
  // Resend Invitation is an invited user's, shown off with why once they have a password.
  rowActions(2, (/** @type {any} */ x) => [
    {
      glyph: 'mail',
      tip: 'Resend Invitation',
      help: 'resend-invitation',
      disabled: !x.invited,
      why: 'They have chosen a password: no invitation is waiting',
      onClick: () =>
        api.post(`/users/${x.id}/invitation`).then(
          () => toast('Invitation sent again'),
          (e) => toast(e.message),
        ),
    },
    ...editTool(
      x.displayName,
      () => openDialog(EditUser, { user: x, groups }).then((r) => r && reload()),
    ),
  ]),
];

/**
 * The Groups' columns (S10.2), on the grid (S12.20, #932): each group's name, its members, when
 * it was made, and whether it is active.
 * @param {{ users: any[], fmt: import('../kit/formats.js').Fmt, reload: () => void }} p
 */
const groupColumns = ({ users, fmt, reload }) => [
  {
    id: 'name',
    header: 'Name',
    width: 220,
    sortable: true,
    value: (/** @type {any} */ x) => x.name,
    filter: { kind: 'text', value: (/** @type {any} */ x) => x.name },
    cell: (/** @type {any} */ x) =>
      html`<b>${x.name}</b>${x.builtIn ? html`${' '}<span class="pill">built in</span>` : null}`,
  },
  {
    id: 'members',
    header: 'Members',
    width: 260,
    grow: true,
    sortable: true,
    value: (/** @type {any} */ x) => x.memberIds.length,
    filter: { kind: 'number', value: (/** @type {any} */ x) => x.memberIds.length },
    cell: (/** @type {any} */ x) =>
      x.memberIds.map((/** @type {string} */ m) => {
        const who = users.find((y) => y.id === m);
        return who
          ? html`
            <span title=${who.displayName}><${Avatar} sm name=${who.displayName} image=${who
              .avatar} id=${who.id} /></span>
          `
          : null;
      }),
  },
  {
    id: 'made',
    header: 'Made',
    width: 130,
    sortable: true,
    value: (/** @type {any} */ x) => x.createdAt,
    cell: (/** @type {any} */ x) => html`<span class="dim">${fmt.day(x.createdAt)}</span>`,
  },
  {
    id: 'active',
    header: 'Active',
    width: 90,
    num: true,
    sortable: true,
    value: (/** @type {any} */ x) => (x.active ? 1 : 0),
    filter: { kind: 'bool', value: (/** @type {any} */ x) => x.active },
    cell: (/** @type {any} */ x) => (x.active ? 'yes' : 'no'),
  },
  rowActions(1, (/** @type {any} */ x) =>
    editTool(
      x.name,
      () => openDialog(GroupDialog, { users, group: x }).then((r) => r && reload()),
    )),
];

/** A user, as an admin's draft edits them (S10.1). */
class UserRec extends Record {
  /** @override */
  static prefix = 'User';
  /** @override */
  static fields = FIELDS.UserRecord;
  /** @override */
  static defaults = { sex: null, active: true, groupIds: [] };
}

/** A group (S10.2). */
class GroupRec extends Record {
  /** @override */
  static prefix = 'Group';
  /** @override */
  static fields = FIELDS.GroupRecord;
  /** @override */
  static defaults = { active: true, memberIds: [] };
}

/** @param {{ close: (v?: any) => void, groups: any[] }} p */
function NewUser({ close, groups }) {
  useDialogGuide('dialog-new-user');
  const f = useDraft((draft) => {
    draft.add(UserRec, { displayName: '', username: '', email: '' });
  }, []);
  const rec = /** @type {UserRec | undefined} */ (f.draft?.records[0]);
  return html`
    <${DraftDialog} f=${f} title="New User" close=${close} what="This user"
      label="Send Invitation"
      saved=${(/** @type {any} */ o) => {
        const u = o.saved[0].record;
        toast(msg.text('result.invitation-sent', { email: u.email }));
        close(u);
      }}>
      ${rec
        ? html`
          <${RecField} rec=${rec} name="displayName" label="Name" id="display-name" />
          <${RecField} rec=${rec} name="sex" label="Sex" options=${[
            ['', 'Choose…'],
            ['female', 'Female'],
            ['male', 'Male'],
          ]} />
          <div class="row">
            <${RecField} rec=${rec} name="username" label="Username" />
            <${RecField} rec=${rec} name="email" label="Email address" id="email" type="email" />
          </div>
          <${GroupPicker} groups=${groups} ids=${rec.get('groupIds')} setIds=${(
            /** @type {string[]} */ v,
          ) => rec.set('groupIds', v)} error=${rec.error('groupIds')} />
        `
        : null}
    </${DraftDialog}>
  `;
}

/**
 * A sign-up request whose email is confirmed (S10.1.4): approve it, into a group if wanted,
 * or reject it. Either way the person gets an email.
 * @param {{ r: any, groups: any[], done: () => void }} p
 */
function SignupRequest({ r, groups, done }) {
  const [group, setGroup] = useState('');
  const decide = useSubmit(async (/** @type {boolean} */ yes) => {
    if (yes) {
      await withReauth(() =>
        api.post(`/signup-requests/${r.id}/approve`, { groupIds: group ? [group] : [] })
      );
      toast(msg.text('result.signup-approved', { name: r.displayName }));
    } else {
      await api.post(`/signup-requests/${r.id}/reject`);
      toast(msg.text('result.signup-rejected', { name: r.displayName }));
    }
    done();
  });
  return html`
    <div class="list-item">
      <${Avatar} name=${r.displayName} id=${r.id} />
      <div
        class="grow">${r.displayName} · ${r.email}<div class="small dim">${r
          .username} · sign-up · ${ago(r.confirmedAt)}</div>${decide.error
          ? html`<${Refusal} error=${decide.error.message} />`
          : null}</div>
      <${Select} style=${{ maxWidth: '150px' }} aria-label=${msg.text('label.group-for', {
        name: r.displayName,
      })}
        data-help="request-group" value=${group} onChange=${setGroup}
        options=${[
          ['', 'No groups'],
          ...groups.filter((x) => x.active).map((x) => [x.id, x.name]),
        ]} />
      <${RowActions} actions=${[
        {
          glyph: 'thumbs-up',
          tip: 'Approve',
          tone: 'accent',
          why: decide.busy ? 'Working…' : null,
          onClick: () => decide.run(true).catch(() => {}),
        },
        {
          glyph: 'thumbs-down',
          tip: 'Reject',
          tone: 'deny',
          why: decide.busy ? 'Working…' : null,
          onClick: () => decide.run(false).catch(() => {}),
        },
      ]} />
    </div>
  `;
}

/** @param {{ close: (v?: any) => void, user: any, groups: any[] }} p */
function EditUser({ close, user, groups }) {
  useDialogGuide('dialog-edit-user');
  const f = useDraft((draft) => {
    draft.load(UserRec, user);
  }, [user.id]);
  const rec = /** @type {UserRec | undefined} */ (f.draft?.records[0]);
  const [password, setPassword] = useState('');
  const [needPassword, setNeed] = useState(false);
  const [resetting, setResetting] = useState(false);
  // The last resort when the app and the recovery codes are lost (S10.1.6): an action.
  const reset = useSubmit(async () => {
    if (needPassword) await api.post('/session/reauth', { password });
    try {
      close(await api.post(`/users/${user.id}/two-step/reset`));
    } catch (e) {
      if (/** @type {any} */ (e).code === 'reauth-required') {
        setNeed(true);
        return;
      }
      throw e;
    }
    toast(msg.text('result.two-step-off', { name: user.displayName }));
  });
  if (resetting) {
    return html`
      <${Dialog} title="Reset Two-Step Sign-In" close=${close}
        onSubmit=${() => reset.run().catch(() => {})}
        footer=${html`
          <button type="button" class="btn" onClick=${() =>
            setResetting(false)}>Back</button> <button class="btn danger"
            disabled=${reset.busy}>Turn It Off</button>
        `}>
        <p>${msg.text('note.two-step-turns-off', { name: user.displayName })}</p>
        ${needPassword
          ? html`
            <${Field} label="Your password" id="reauth-password">
              <${Input} type="password" value=${password} onInput=${setPassword}
                autocomplete="current-password" required />
              </${Field}>
          `
          : null}
        <${FormError} error=${reset.error} />
      </${Dialog}>
    `;
  }
  return html`
    <${DraftDialog} f=${f} title=${user.displayName} close=${close} what="This user"
      saved=${(/** @type {any} */ o) => {
        const u = o.saved.find((/** @type {any} */ x) => x.id === user.id)?.record;
        // A corrected address sends the invitation again, unless there is no public URL to
        // build its link from (S10.1.3).
        toast(
          !u || u.email === user.email || !u.invited
            ? 'Saved'
            : u.invitationLive
            ? msg.text('result.saved-invitation-sent', { email: u.email })
            : 'Saved. No invitation was sent: set the public URL, then Resend invitation.',
        );
        close(o.saved);
      }} extra=${() =>
        user.twoStep
          ? html`
            <button type="button" class="btn" style=${{ marginRight: 'auto' }}
              onClick=${() => setResetting(true)}>Reset Two-Step</button>
          `
          : null}>
      ${rec
        ? html`
          <${RecField} rec=${rec} name="displayName" label="Name" id="display-name" />
          <${RecField} rec=${rec} name="email" label="Email address" id="email" type="email"
            disabled=${!user.invited} />
          <${GroupPicker} groups=${groups} ids=${rec.get('groupIds')} setIds=${(
            /** @type {string[]} */ v,
          ) => rec.set('groupIds', v)} error=${rec.error('groupIds') || rec.error('memberIds')} />
        `
        : null}
    </${DraftDialog}>
  `;
}

/** @param {{ groups: any[], ids: string[], setIds: (v: string[]) => void, error?: string | null }} p */
function GroupPicker({ groups, ids, setIds, error }) {
  return html`<fieldset class="field" style=${{ border: 0, padding: 0, margin: '0 0 14px' }}>
    <legend class="small" style=${{ color: 'var(--fg-dim)' }}>Groups</legend>
    ${
    groups.filter((g) => g.active).map((g) =>
      html`<label class="list-item" style=${{ cursor: 'pointer' }}><input type="checkbox"
      checked=${ids.includes(g.id)} onChange=${() =>
        setIds(ids.includes(g.id) ? ids.filter((x) => x !== g.id) : [...ids, g.id])} />
      <span class="grow">${g.name}</span></label>`
    )
  }
    ${error ? html`<${Refusal} error=${error} />` : null}</fieldset>`;
}

/** @param {{ close: (v?: any) => void, users: any[], group?: any }} p */
function GroupDialog({ close, users, group }) {
  useDialogGuide('dialog-group');
  const f = useDraft((draft) => {
    if (group) draft.load(GroupRec, group);
    else draft.add(GroupRec, { name: '' });
  }, [group?.id]);
  const rec = /** @type {GroupRec | undefined} */ (f.draft?.records[0]);
  const ids = /** @type {string[]} */ (rec?.get('memberIds') || []);
  return html`
    <${DraftDialog} f=${f} title=${group ? group.name : 'New Group'} close=${close}
      what="This group" done="Saved">
      ${rec
        ? html`
          <${RecField} rec=${rec} name="name" label="Name" disabled=${group?.builtIn} />
          ${group && !group.builtIn
            ? html`
              <${RecField} rec=${rec} name="active" label="Active" />
            `
            : null}
          <fieldset class="field" style=${{
            border: 0,
            padding: 0,
            margin: '14px 0',
          }}><legend class="small" style=${{ color: 'var(--fg-dim)' }}>Members</legend>
            ${users.filter((u) => u.active).map((u) =>
              html`<label class="list-item" style=${{ cursor: 'pointer' }}><input
                type="checkbox" checked=${ids.includes(u.id)} onChange=${() =>
                rec.set(
                  'memberIds',
                  ids.includes(u.id) ? ids.filter((x) => x !== u.id) : [...ids, u.id],
                )} />
                <${Avatar} sm name=${u.displayName} image=${u.avatar} id=${u.id} /><span
                  class="grow">${u.displayName}</span></label>`
            )}
            ${rec.error('memberIds')
              ? html`<${Refusal} error=${rec.error('memberIds')} />`
              : null}</fieldset>
        `
        : null}
    </${DraftDialog}>
  `;
}
