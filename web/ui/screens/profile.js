// Profile (requirements S12.2.16): name, sex, birthday and relationships (S10.10), email,
// avatar, password, two-step sign-in (S10.1.6), time zone, alert emails, the bitcoin unit
// (S1.6.4) and connections (S18.6.4). The theme is the sidebar's, each browser's (S12.1.1).
import * as msg from '../kit/words.js';
import { useState } from 'preact/hooks';
import { html } from '../app/html.js';
import { said } from '../kit/amount.js';
import { api } from '../api/client.js';
import { andWords, date, today } from '../kit/format.js';
import { useApi, useSubmit } from '../app/hooks.js';
import { useTitle } from '../components/frame.js';
import { Avatar, Failed, Loading } from '../kit/bits.js';
import {
  Acknowledge,
  errAt,
  Field,
  FormError,
  Input,
  KEPT_FIRST,
  Select,
  TypedInput,
} from '../kit/fields.js';
import { toast } from '../kit/toast.js';
import { Dialog, openDialog } from '../kit/dialog.js';
import { ModelsChart } from '../charts/chart.js';
import { useDialogGuide, useGuide } from '../components/help.js';
import { loadSession, session } from '../store/session.js';
import { AccessTokens } from '../components/tokens.js';
import { NOT_AN_IMAGE, squareAvatar } from '../components/avatar-pick.js';
import { copied, num } from '../kit/dec.js';
import { Draft, Record as Rec } from '../app/draft.js';
import { Icon } from '../kit/icon.js';
import { DraftForm, RecField, saveNow, useDraft } from '../components/draft-form.js';
import { asFields, birthdayError, DAY } from './gift-parts.js';
import { MODEL_NAMES } from '../app/models.js';
import { FIELDS } from '../api/fields.js';
import { confirmAction } from '../kit/confirm.js';
import { Action, Attention, Empty, StatePill } from '../kit/state.js';
import { RowActions } from '../kit/list-actions.js';
import { startAgain } from '../store/prefs.js';
import { ListGrid } from '../components/listgrid.js';
import { renewing } from '../app/stream.js';
import { later, openMenu } from '../app/later.js';

// Drawn or opened only after the first paint: loaded by import() (S17.3.4).
const Connections = later(() => import('../components/connections.js'), 'Connections');

/** The user's own assumptions (S6.3), as their form's draft edits them. */
class AsmRec extends Rec {
  /** @override */
  static prefix = 'Asmpt';
  /** @override */
  static fields = FIELDS.AssumptionsRecord;
}

/** The user's own record (S12.2.16), as Profile's draft edits it. */
class ProfileRec extends Rec {
  /** @override */
  static prefix = 'User';
  /** @override */
  static fields = FIELDS.UserRecord;
}

/**
 * A time zone from a date (S14.9.2): made when the time zone is changed, with Since when?, today
 * in the new time zone for a move, an earlier date for a correction.
 */
class ZoneRec extends Rec {
  /** @override */
  static prefix = 'UsrTz';
  /** @override */
  static fields = FIELDS.TimeZoneRecord;
  /** The server's time zone, which Auto is. */
  server = 'UTC';

  /** @override @param {string} name @param {any} value */
  onSet(name, value) {
    // A move is the usual change: today, where the new time zone is.
    if (name === 'timeZone') {
      this.set('since', today(value === 'auto' ? this.server : value), 'timeZone');
    }
  }
}

/** A birthday typed as one field, kept as its person's month, day and year. */
const readBirthday = (/** @type {string} */ t) => {
  const r = DAY.read(t);
  return 'error' in r ? r : { value: asFields(r.value, 'birth') };
};

/**
 * The time zones to choose from, each leading with its city (S12.18.16.3): `Chicago — America`,
 * so type down finds it by the city; in the cities' order, the field showing the zone's name.
 * @param {string[]} zones
 */
function zoneOptions(zones) {
  return zones.map((x) => {
    const at = x.lastIndexOf('/');
    const city = (at < 0 ? x : x.slice(at + 1)).replaceAll('_', ' ');
    return { value: x, label: at < 0 ? city : `${city} — ${x.slice(0, at)}`, shown: x };
  }).sort((a, b) => a.label.localeCompare(b.label));
}

export default function Profile() {
  useTitle('Profile');
  useGuide('profile');
  const res = useApi('/profile');
  const zones = useApi('/timezones');
  const p = /** @type {any} */ (res.data);
  // The time zone is kept apart from the user's version: a change of it reads the draft again.
  const fd = useDraft((draft) => {
    if (!p) return;
    draft.load(ProfileRec, p);
    draft.add(ZoneRec, { timeZone: p.timeZone, since: today(p.zone) }, { optional: true });
  }, [p?.id, p?.version, p?.timeZone]);
  const rec = /** @type {ProfileRec | undefined} */ (fd.draft?.records[0]);
  const zrec = /** @type {ZoneRec | undefined} */ (fd.draft?.records[1]);
  if (res.error) return html`<${Failed} error=${res.error} />`;
  if (!p || !rec || !zrec) return html`<${Loading} lines=${8} />`;
  const z = /** @type {any} */ (zones.data);
  zrec.server = z?.server || p.zone;
  const pickAvatar = (/** @type {any} */ ev) => {
    const file = ev.currentTarget.files?.[0];
    if (!file) return;
    squareAvatar(file).then(
      (url) => rec.set('avatar', url),
      () => rec.refuse('avatar', NOT_AN_IMAGE),
    );
  };
  const birthday = rec.typed('birthday') ??
    DAY.show(rec.get('birthYear'), rec.get('birthMonth'), rec.get('birthDay'));
  return html`
    <div class="grid g2" style=${{ alignItems: 'start' }}>
      <${DraftForm} f=${fd} class="card" where="Profile" what="Your profile"
        saved=${() => {
          toast('Saved');
          res.reload();
          loadSession();
        }}><h3>Profile</h3>
          <div class="acct-row" style=${{ marginBottom: '14px' }}><${Avatar} name=${rec.get(
            'displayName',
          )} image=${rec.get('avatar')} id=${p.id} />
            <label class="btn sm" for="f-avatar">Change avatar</label>
            <input id="f-avatar" class="sr-only" type="file" accept="image/png,image/jpeg,image/webp" onChange=${pickAvatar} />
            ${rec.get('avatar')
              ? html`<button type="button" class="btn sm" onClick=${() =>
                rec.set('avatar', null)}>Remove</button>`
              : null}</div>
          ${rec.error('avatar') ? html`<div class="err">${said(rec.error('avatar'))}</div>` : null}
          <${RecField} rec=${rec} name="displayName" label="Display name" />
          <${RecField} rec=${zrec} name="timeZone" label="Time zone"
            options=${[
              ['auto', `Auto: the server's (${z?.server || '…'})`],
              ...zoneOptions(z?.zones || []),
            ]} />
          ${zrec.isChanged('timeZone')
            ? html`<${RecField} rec=${zrec} name="since" label="Since when?" id="since-when" />`
            : null}
          <div class="row">
            <${RecField} rec=${rec} name="sex" label="Sex" options=${[['female', 'Female'], [
              'male',
              'Male',
            ]]} />
            <${Field} label="Birthday" error=${birthdayError(rec)}><${Input}
              value=${birthday} placeholder="ex: Apr 12, 1979" onInput=${(
                /** @type {string} */ v,
              ) => rec.inputAs('birthday', v, readBirthday)} /></${Field}>
          </div>
          <${RecField} rec=${rec} name="alertEmails" label="Alert emails" options=${[
            ['each', 'Each alert'],
            ['daily', 'A daily summary'],
            ['none', 'None'],
          ]} />
          <${RecField} rec=${rec} name="bitcoinUnit" label="Bitcoin in" id="bitcoin-unit"
            options=${[
              ['btc', 'BTC: 0.12345678 BTC'],
              ['sats', 'Sats: 12,345,678 sats'],
            ]} />
        </${DraftForm}>
        <div class="grid" style=${{ alignContent: 'start' }}>
          <${Relations} p=${p} reload=${res.reload} />
          <${Email} p=${p} reload=${res.reload} />
          <${Password} />
          <${TwoStep} p=${p} reload=${res.reload} />
          <${Connections} />
          <${AccessTokens} />
          <${IgnoredLines} />
          <${ThisBrowser} />
        </div></div>
      <${Assumptions} />
  `;
}

/** What this browser keeps (S12.2.16): each grid's sort and columns, the theme, the sidebar
 * folded; Reset State forgets it all, after asking, and the page starts again from the defaults. */
function ThisBrowser() {
  const reset = async () => {
    const sure = await confirmAction({
      title: 'Reset This Browser’s State?',
      detail: 'Every grid’s sort and columns, the theme and the sidebar go back to their defaults.',
    });
    if (sure) startAgain();
  };
  return html`
    <div class="card" data-help="this-browser">
      <h3>This Browser<span class="spacer"></span><button
      type="button" class="btn sm" onClick=${reset}>Reset State</button></h3>
    </div>
  `;
}

/** Who the user is related to (S10.10.6): those entered, with their dates, and those worked
 * out from them. */
/** @param {{ p: any, reload: () => void }} props */
function Relations({ p, reload }) {
  const rels = useApi('/relationships', {});
  const rows = /** @type {any[]} */ ((/** @type {any} */ (rels.data))?.items || []);
  const again = () => {
    rels.reload();
    reload();
  };
  // A relationship's row shows the whole of it: one who only reads it has nothing more to
  // see, so no tool (S12.19.5).
  const open = (/** @type {any} */ r) =>
    openDialog(RelationshipDialog, { me: p.personId, r }).then((x) => x && again());
  // A marriage counts for wash sales and tax books once either has confirmed it (S10.10.4).
  const confirm = async (/** @type {any} */ r) => {
    try {
      await api.post(`/relationships/${r.id}/confirm`);
      toast('Confirmed');
      again();
    } catch (e) {
      toast(/** @type {any} */ (e).message);
    }
  };
  const worked = p.relations.filter((/** @type {any} */ r) => !r.stored);
  const word = (/** @type {any} */ r) =>
    (p.relations.find((/** @type {any} */ x) => x.stored && x.personId === other(r))?.word) ||
    (r.relation === 'family' && r.label) || r.relation;
  const other = (/** @type {any} */ r) => r.person1.id === p.personId ? r.person2.id : r.person1.id;
  const name = (/** @type {any} */ r) =>
    r.person1.id === p.personId ? r.person2.name : r.person1.name;
  return html`
    <div class="card" data-help="relationships"><h3>Relationships<span class="spacer"></span><button
      type="button" class="btn sm" onClick=${() => open(null)}>Add</button></h3>
      ${rows.length
        ? rows.map((/** @type {any} */ r) =>
          html`
            <div class="list-item">
              <div
                class="grow"><span class="row-name">${name(
                  r,
                )}</span> <span class="row-more">· ${word(
                  r,
                )}</span>${relDates(r)
                  ? html`<div class="row-more">${relDates(r)}</div>`
                  : null}${confirmation(r)}</div>
              <${RowActions} actions=${[
                confirmTool(r, confirm),
                r.access.writable
                  ? {
                    glyph: 'pencil',
                    tip: `Edit ${name(r)}, ${word(r)}`,
                    asks: true,
                    onClick: () => open(r),
                  }
                  : null,
              ]} />
            </div>
          `
        )
        : html`<${Empty}>None yet</${Empty}>`}
      ${worked.length
        ? html`<h4 style=${{ margin: '10px 0 4px' }}>Worked Out from These</h4>
          ${
          worked.map((/** @type {any} */ r) =>
            html`
              <div class="list-item">
                <div
                  class="grow"><span class="row-name">${r.name}</span> <span class="row-more">· ${r
                    .word}</span></div>
              </div>
            `
          )
        }`
        : null}
    </div>
  `;
}

/**
 * A marriage's Confirm, a row action (S10.10.4, S12.20.19): open to one who may confirm a side
 * still waiting, off with why once it is confirmed or while it waits on another; none for a
 * relationship with no confirming.
 * @param {any} r @param {(r: any) => void} confirm
 */
const confirmTool = (r, confirm) => {
  if (r.confirmed === null || r.confirmed === undefined) return null;
  const who = (r.waitingFor || []).map((/** @type {any} */ x) => x.name).join(' or ');
  return {
    glyph: 'check',
    tip: 'Confirm',
    tone: r.canConfirm ? 'accent' : undefined,
    why: r.confirmed ? 'Confirmed already' : r.canConfirm ? null : `Waiting for ${who} to confirm`,
    onClick: () => confirm(r),
  };
};

/** A marriage's confirmation, as a pill (S12.19.3): confirmed, or whom it waits for. */
const confirmation = (/** @type {any} */ r) => {
  if (r.confirmed === null || r.confirmed === undefined) return null;
  if (r.confirmed) {
    return html`
      <div>
        <${StatePill} tone="ok"
          why="Confirmed: it is used for wash sales and joint tax books.">confirmed</${StatePill}></div>
    `;
  }
  const who = r.waitingFor.map((/** @type {any} */ x) => x.name).join(' or ');
  return html`
    <div>
      <${StatePill} why=${`Waiting for ${who} to confirm: it counts for gifts only until then.`}>waiting</${StatePill}></div>
  `;
};

/** "since Jun 14, 2009", "Jun 14, 2009 – Mar 2, 2015", or how a marriage ended. */
const relDates = (/** @type {any} */ r) => {
  const from = r.fromDate ? date(r.fromDate) : '';
  if (r.endsOn) {
    const why = r.relation === 'spouse' && !r.toDate ? ' (widowed)' : '';
    return `${from || 'until'}${from ? ' – ' : ' '}${date(r.endsOn)}${why}`;
  }
  return from ? `since ${from}` : '';
};

const KINDS = /** @type {[string, string][]} */ ([
  ['spouse', 'Spouse of'],
  ['couple', 'Couple with'],
  ['parent-of', 'Parent of'],
  ['child-of', 'Child of'],
  ['friend', 'Friend of'],
  ['colleague', 'Colleague of'],
  ['family', 'Family of'],
]);

/** A relationship (S10.10.4), as a draft makes, changes or removes it. */
class RelRec extends Rec {
  /** @override */
  static prefix = 'Rltn';
  /** @override */
  static fields = FIELDS.RelationshipRecord;
}

/** A relationship as read, in its record's fields. @param {any} r */
const stored = (r) => ({
  id: r.id,
  version: r.version,
  person1Id: r.person1.id,
  person2Id: r.person2.id,
  relation: r.relation,
  label: r.label,
  fromDate: r.fromDate,
  toDate: r.toDate,
});

/** @param {{ close: (v?: any) => void, me: string, r: any }} props */
function RelationshipDialog({ close, me, r }) {
  useDialogGuide('dialog-relationship');
  const persons = useApi('/persons');
  const admin = !!session.value?.user?.admin;
  // A stored relationship, read from the user's side: Profile lists their own alone.
  const start = () => {
    if (!r) return { who: me, relation: 'spouse', other: '', fromDate: '', toDate: '', label: '' };
    const who = me;
    const otherId = who === r.person1.id ? r.person2.id : r.person1.id;
    const relation = r.relation === 'child'
      ? (r.person1.id === who ? 'parent-of' : 'child-of')
      : r.relation;
    return {
      who,
      relation,
      other: otherId,
      fromDate: r.fromDate || '',
      toDate: r.toDate || '',
      label: r.label || '',
    };
  };
  const [f, setF] = useState(start);
  const [was] = useState(() => JSON.stringify(f));
  const set = (/** @type {string} */ k) => (/** @type {any} */ v) => setF({ ...f, [k]: v });
  const save = useSubmit(async () => {
    // "Child of" runs from the other person to the first; the rest from the first.
    const [kind, first] = f.relation === 'child-of'
      ? ['child', false]
      : f.relation === 'parent-of'
      ? ['child', true]
      : [f.relation, true];
    const body = {
      person1Id: first ? f.who : f.other,
      person2Id: first ? f.other : f.who,
      relation: kind,
      label: f.label || null,
      fromDate: f.fromDate || null,
      toDate: f.toDate || null,
    };
    await saveNow((d) => {
      if (!r) return void d.add(RelRec, body);
      const rec = d.load(RelRec, stored(r));
      for (const [k, v] of Object.entries(body)) rec.set(k, v);
    });
    toast('Saved');
    close(true);
  });
  const remove = useSubmit(async () => {
    await saveNow((d) => d.remove(d.load(RelRec, stored(r))));
    toast('Relationship removed');
    close(true);
  });
  const e = save.error || remove.error;
  const all = /** @type {any[]} */ ((/** @type {any} */ (persons.data))?.items || []);
  const list = all.filter((/** @type {any} */ x) => x.id !== f.who);
  // The other one a stored relationship names stays, by its own name, though no longer offered
  // for something new (private to another, an inactive user's person, R3.14).
  const kept = r && f.other && !list.some((/** @type {any} */ x) => x.id === f.other)
    ? [[f.other, (r.person1.id === f.other ? r.person1 : r.person2).name]]
    : [];
  return html`
    <${Dialog} title=${r ? 'A Relationship' : 'Add Relationship'} close=${close} onSubmit=${() =>
      save.run().catch(
        () => {},
      )} changed=${() => JSON.stringify(f) !== was}
      footer=${html`
        ${r
          ? html`
            <button type="button" class="btn danger" disabled=${remove.busy}
              onClick=${async () => {
                const sure = await confirmAction({
                  title: 'Remove This Relationship?',
                });
                if (sure) remove.run().catch(() => {});
              }}>Remove</button><span class="spacer"
            ></span>
          `
          : null}<button type="button" class="btn" data-cancel>Discard</button><button class="btn primary"
          disabled=${save.busy}>Save</button>
      `}>
      ${admin
        ? html`
          <${Field} label="Person" id="person"
            error=${errAt(e, 'person1Id')}>
            <${Select} value=${f.who} onChange=${set('who')} options=${all.map((
              /** @type {any} */ x,
            ) => [x.id, x.id === me ? `${x.name} (you)` : x.name])} />
            </${Field}>
        `
        : null}
      <div class="row">
        <${Field} label=${f.who === me ? 'I am the' : 'They are the'} id="relation"
          error=${errAt(e, 'relation')}>
          <${Select} value=${f.relation} onChange=${(/** @type {string} */ v) =>
            // Only family has a label (S10.10.4): switched away, it goes; the save refuses it.
            setF({ ...f, relation: v, label: v === 'family' ? f.label : '' })} options=${KINDS} />
        </${Field}>
        <${Field} label="Other person" id="other-person" error=${errAt(e, 'person2Id') ||
          errAt(e, 'person1Id')}>
          <${Select} value=${f.other} onChange=${set('other')} options=${[
            ['', 'Choose…'],
            ...kept,
            ...list.map((/** @type {any} */ x) => [x.id, x.name]),
          ]} />
        </${Field}>
      </div>
      <div class="row">
        <${Field} label="From" id="from-date" error=${errAt(e, 'fromDate')}>
          <${TypedInput} kind="date" value=${f.fromDate} onInput=${set('fromDate')} />
        </${Field}>
        <${Field} label="To" id="to-date" error=${errAt(e, 'toDate')}>
          <${TypedInput} kind="date" value=${f.toDate} onInput=${set('toDate')}
            placeholder="still holds" />
        </${Field}>
        ${f.relation === 'family'
          ? html`
            <${Field} label="Label" error=${errAt(e, 'label')}>
              <${Input} value=${f.label} onInput=${set('label')} />
              </${Field}>
          `
          : null}
      </div>
      <${FormError} error=${e} shown=${[
        'relation',
        'person1Id',
        'person2Id',
        'fromDate',
        'toDate',
        'label',
      ]} />
    </${Dialog}>
  `;
}

/** @param {{ p: any, reload: () => void }} props */
function Email({ p, reload }) {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [needPassword, setNeed] = useState(false);
  const save = useSubmit(async () => {
    if (needPassword) await api.post('/session/reauth', { password });
    try {
      await api.post('/profile/email', { email });
    } catch (e) {
      if (/** @type {any} */ (e).code === 'reauth-required') {
        setNeed(true);
        return;
      }
      throw e;
    }
    toast(`A confirmation link went to ${email}`);
    setEmail('');
    setNeed(false);
    reload();
  });
  return html`
    <form class="card" onSubmit=${(/** @type {Event} */ ev) => {
      ev.preventDefault();
      save.run().catch(() => {});
    }}>
      <h3>Email Address</h3>
      <p class="small" style=${{ marginTop: 0 }}>${p.email}${p.pendingEmail
        ? html`<span class="dim"> · waiting for ${p.pendingEmail} to be confirmed</span>`
        : null}</p>
      <${Field} label="New email address" error=${errAt(save.error, 'email')}>
          <${Input} type="email" value=${email} onInput=${setEmail} autocomplete="email" required /></${Field}>
        ${needPassword
          ? html`
            <${Field} label="Your password" id="reauth-password">
              <${Input}
                type="password" value=${password} onInput=${setPassword} autocomplete="current-password"
                required />
              </${Field}>
          `
          : null}
        <${FormError} error=${save.error} shown=${['email']} />
        <button class="btn" disabled=${save.busy}>Send Confirmation Link</button></form>
  `;
}

function Password() {
  const [current, setCurrent] = useState('');
  const [next, setNext] = useState('');
  const save = useSubmit(async () => {
    // This browser goes on with the new session the answer sets, every tab of it (S13.7.1).
    const body = { currentPassword: current, newPassword: next };
    const tab = (await import('../api/tabs.js')).install();
    await renewing(() => tab.changing(() => api.post('/profile/password', body, { swap: true })));
    toast('Password changed: your other sessions were signed out');
    setCurrent('');
    setNext('');
  });
  return html`
    <form class="card" onSubmit=${(/** @type {Event} */ ev) => {
      ev.preventDefault();
      save.run().catch(() => {});
    }}>
      <h3>Password</h3>
      <${Field} label="Current password" error=${errAt(save.error, 'currentPassword')}>
        <${Input} type="password" value=${current}
          onInput=${setCurrent} autocomplete="current-password" required />
        </${Field}>
        <${Field} label="New password" error=${errAt(save.error, 'newPassword')}>
          <${Input} type="password" value=${next} onInput=${setNext} autocomplete="new-password" required /></${Field}>
        <${FormError} error=${save.error} shown=${['currentPassword', 'newPassword']} />
        <button class="btn" disabled=${save.busy}>Change Password</button></form>
  `;
}

/**
 * Two-step sign-in: off, or on with the recovery codes left. Each change asks for the
 * password again when it was given over 10 minutes ago (S13.7.2).
 * @param {{ p: any, reload: () => void }} props
 */
function TwoStep({ p, reload }) {
  const [password, setPassword] = useState('');
  const [needPassword, setNeed] = useState(false);
  const act = useSubmit(async (/** @type {() => Promise<void>} */ fn) => {
    if (needPassword) await api.post('/session/reauth', { password });
    try {
      await fn();
    } catch (e) {
      if (/** @type {any} */ (e).code === 'reauth-required') {
        setNeed(true);
        return;
      }
      throw e;
    }
    setNeed(false);
    setPassword('');
  });
  const turnOn = async () => {
    const setup = await api.post('/profile/two-step');
    const done = await openDialog(TwoStepSetup, { setup });
    if (done) toast('Two-step sign-in is on');
    reload();
  };
  const newCodes = async () => {
    const r = await api.post('/profile/two-step/recovery-codes');
    await openDialog(RecoveryCodes, { codes: r.codes, fresh: true });
    reload();
  };
  const turnOff = async () => {
    await api.post('/profile/two-step/off');
    toast('Two-step sign-in is off');
    reload();
  };
  const run = (/** @type {() => Promise<void>} */ fn) => act.run(fn).catch(() => {});
  const ts = p.twoStep;
  return html`
    <div class="card" id="two-step">
      <h3>Two-Step Sign-In ${ts.on
        ? html`<span class="pill ok">on</span>`
        : html`<span class="pill">off</span>`}</h3>
      ${ts.on
        ? html`<p class="small dim" style=${{ marginTop: 0 }}>${ts.recoveryCodesLeft} recovery
          code${ts.recoveryCodesLeft === 1 ? '' : 's'} left.</p>`
        : null}
      ${ts.on && ts.recoveryCodesLeft <= 3
        ? html`
          <${StatePill} tone="warn"
            why="Recovery codes left: make new ones before they run out.">${ts
              .recoveryCodesLeft} code${ts.recoveryCodesLeft === 1 ? '' : 's'} left</${StatePill}>
        `
        : null}
      ${needPassword
        ? html`
          <${Field} label="Your password" id="two-step-password">
            <${Input} type="password" value=${password} onInput=${setPassword}
              autocomplete="current-password" required />
            </${Field}>
        `
        : null}
      <${FormError} error=${act.error} />
      ${ts.on
        ? html`
          <button type="button" class="btn" disabled=${act.busy}
            onClick=${() =>
              run(newCodes)}>New Recovery Codes</button> <button type="button" class="btn danger"
            disabled=${act.busy} onClick=${() => run(turnOff)}>Turn Off</button>
        `
        : html`<button type="button" class="btn" disabled=${act.busy} onClick=${() =>
          run(turnOn)}>Turn On</button>`}
    </div>
  `;
}

/**
 * Setting up: the QR code (or the key, typed by hand), then a code from the app to confirm,
 * then the recovery codes, shown once.
 * @param {{ close: (v?: any) => void, setup: { secret: string, uri: string, qrImage: string } }} props
 */
function TwoStepSetup({ close, setup }) {
  useDialogGuide('dialog-two-step');
  const [code, setCode] = useState('');
  const [codes, setCodes] = useState(/** @type {string[] | null} */ (null));
  const save = useSubmit(async () => {
    const r = await api.post('/profile/two-step/confirm', { code });
    setCodes(r.codes);
  });
  if (codes) {
    return html`<${RecoveryCodes} close=${() => close(true)} codes=${codes} fresh=${false} />`;
  }
  const key = setup.secret.replace(/(.{4})/g, '$1 ').trim();
  return html`
    <${Dialog} title="Turn On Two-Step Sign-In" close=${close}
      onSubmit=${() => save.run().catch(() => {})}
      footer=${html`
        <button type="button" class="btn" data-cancel>Cancel</button><button class="btn primary"
          disabled=${save.busy}>Turn On</button>
      `}>
      <div class="qr"><img src=${setup.qrImage} width="180" height="180"
        alt="QR code for your authenticator app" /></div>
      <p class="small center"><span class="dim">Key:</span> <code class="key">${key}</code></p>
      <${Field} label="Code from the app" id="two-step-code" error=${errAt(save.error, 'code')}>
        <${Input} value=${code} onInput=${setCode} inputmode="numeric"
          autocomplete="one-time-code" maxlength="7" required />
        </${Field}>
        <${FormError} error=${save.error} shown=${['code']} />
        </${Dialog}>
  `;
}

/**
 * The ten recovery codes, shown once: each signs in once in place of a code from the app.
 * @param {{ close: (v?: any) => void, codes: string[], fresh: boolean }} props
 */
function RecoveryCodes({ close, codes, fresh }) {
  useDialogGuide('dialog-recovery-codes');
  const text = codes.join('\n') + '\n';
  const [saved, setSaved] = useState(false);
  return html`
    <${Dialog} title=${fresh ? 'New Recovery Codes' : 'Two-Step Sign-In Is On'} close=${close}
      onSubmit=${() => saved && close(true)}
      note="They are shown only once."
      footer=${html`
        <button type="button" class="btn" onClick=${() =>
          navigator.clipboard?.writeText(text).then(() => toast('Copied'))}>Copy</button>
        <a class="btn" download="moolakata-recovery-codes.txt"
          href=${'data:text/plain;charset=utf-8,' + encodeURIComponent(text)}>Download</a>
        <${Action} type="submit" class="btn primary" why=${saved
          ? null
          : KEPT_FIRST}>Done</${Action}>
      `}>
      ${fresh ? html`<${Attention}>The old ones no longer work.</${Attention}>` : null}
      <ul class="codes">${codes.map((c) => html`<li><code>${c}</code></li>`)}</ul>
      <${Acknowledge} label="I have saved the recovery codes" id="codes-saved" on=${saved}
        onChange=${setSaved} />
      </${Dialog}>
  `;
}

/** The key of a set in the picker: its id, or the one the user started with (no id yet). */
const FIRST = 'first';
const NEW_SET = 'new';

/**
 * A set's name asked for (S6.3.2): New Set… and Rename…. `save` makes the change, its refusal
 * shown here (a name taken, a blank one). `ok` is Save for a new set, saved at once, and Done
 * for a name kept in the card's draft (S12.15.8).
 * @param {{ close: (v?: any) => void, title: string, ok: string, name?: string,
 *   save: (name: string) => Promise<any> }} p
 */
function SetName({ close, title, ok, name = '', save }) {
  useDialogGuide('profile');
  const [typed, setTyped] = useState(name);
  const [error, setError] = useState(/** @type {any} */ (null));
  const submit = async () => {
    if (!typed.trim()) return setError({ message: msg.text('set-name-required') });
    try {
      close(await save(typed.trim()));
    } catch (e) {
      setError(e);
    }
  };
  return html`
    <${Dialog} title=${title} close=${close} onSubmit=${submit}
      footer=${html`
        <button type="button" class="btn" data-cancel>Discard</button><button
          class="btn primary">${ok}</button>
      `}>
      <${Field} label="Name" id="name" error=${error ? error.message : null}>
        <${Input} value=${typed} placeholder="ex: Conservative" onInput=${setTyped} />
        </${Field}>
        </${Dialog}>
  `;
}

/**
 * Assumptions (S6.3), kept as named sets (S6.3.2): the card shows one, chosen beside its title,
 * New Set… at the list's end; its ⋮ renames it, makes it the default, or deletes it. Every
 * projection uses the default unless it names another set.
 */
function Assumptions() {
  const res = useApi('/assumptions');
  const v = /** @type {any} */ (res.data);
  const [shownKey, setShownKey] = useState(/** @type {string | null} */ (null));
  const sets = /** @type {any[]} */ (v?.sets || []);
  const keyOf = (/** @type {any} */ x) => x.id ?? FIRST;
  const shown = sets.find((x) => keyOf(x) === shownKey) || sets.find((x) => x.isDefault);
  // The one the user started with is made by its first save (S6.3.2).
  const fd = useDraft((draft) => {
    if (!shown) return;
    if (shown.id) draft.load(AsmRec, shown);
    else {
      draft.add(AsmRec, { name: shown.name, isDefault: true, figures: shown.figures }, {
        optional: true,
      });
    }
  }, [shown?.id, shown?.version, shown?.name]);
  const rec = /** @type {AsmRec | undefined} */ (fd.draft?.records[0]);
  if (!v || !rec || !shown) return null;
  const changed = !!fd.draft?.changed;
  const held = changed ? 'Save or put back the changes first' : null;
  const reread = (/** @type {string} */ key) => {
    setShownKey(key);
    res.reload();
  };
  const newSet = () =>
    openDialog(SetName, {
      title: 'New Set',
      ok: 'Save',
      save: async (/** @type {string} */ name) => {
        const [made] = await saveNow((d) =>
          d.add(AsmRec, { name, isDefault: false, figures: copied(shown.figures) })
        );
        return made;
      },
    }).then((made) => made && reread(made.id));
  const rename = () =>
    openDialog(SetName, {
      title: `Rename ${rec.get('name')}`,
      ok: 'Done',
      name: rec.get('name'),
      // Kept in the card's draft, saved with its Save (S6.3.2.2).
      save: (/** @type {string} */ name) => {
        if (sets.some((x) => x.name === name && keyOf(x) !== keyOf(shown))) {
          return Promise.reject(new Error(msg.text('name-taken')));
        }
        rec.set('name', name);
        return Promise.resolve(name);
      },
    });
  const makeDefault = () =>
    saveNow((d) => d.load(AsmRec, shown).set('isDefault', true)).then(
      () => reread(keyOf(shown)),
      (e) => toast(e.message),
    );
  const remove = async () => {
    const using = /** @type {string[]} */ (shown.usedBy || []);
    const first = sets.find((x) => x.isDefault)?.name;
    const sure = await confirmAction({
      title: `Delete ${shown.name}?`,
      detail: using.length
        ? `${andWords(using)} ${
          using.length > 1 ? 'use it: they will' : 'uses it: it will'
        } follow your default, ${first}.`
        : undefined,
    });
    if (!sure) return;
    const d = new Draft();
    d.remove(d.load(AsmRec, shown));
    let o = await d.save();
    // The question the server asks for projections that name it was the one just answered.
    if (o.status === 'asks') o = await d.save({ confirmAsks: true });
    if (o.status !== 'saved') return toast('Nothing was deleted.');
    toast(`${shown.name} deleted`);
    reread(FIRST);
  };
  const menu = (/** @type {MouseEvent} */ e) =>
    openMenu(e, [
      { label: 'Rename…', icon: 'pencil', onSelect: rename },
      {
        label: 'Make Default',
        icon: 'star',
        disabled: shown.isDefault || changed,
        why: shown.isDefault ? 'It is the default already' : held ?? undefined,
        onSelect: makeDefault,
      },
      {
        label: 'Delete…',
        icon: 'x',
        disabled: shown.isDefault || changed,
        why: shown.isDefault ? 'Make another set the default first' : held ?? undefined,
        onSelect: remove,
      },
    ]);
  const f = rec.get('figures');
  const setF = (/** @type {any} */ next) => rec.set('figures', next);
  const err = (/** @type {string} */ k) => rec.error(`figures.${k}`);
  const setClass = (/** @type {string} */ k, /** @type {string} */ field) =>
  (
    /** @type {string} */ x,
  ) => {
    const next = copied(f);
    next.classes[k][field] = x === '' ? null : Number(x);
    setF(next);
  };
  return html`
    <${DraftForm} f=${fd} class="card mt" where="Assumptions" what="Your assumptions"
      saved=${() => {
        toast('Saved · projections recompute when opened');
        res.reload();
      }}>
      <h3>Assumptions<span class="spacer"></span><span data-tip=${held ?? undefined}><${Select}
        id="f-assumption-set" aria-label="Set" style=${{ maxWidth: '240px' }} value=${keyOf(shown)}
        aria-disabled=${changed ? 'true' : undefined} options=${[
          ...sets.map((x) => [keyOf(x), x.isDefault ? `${x.name} · default` : x.name]),
          [NEW_SET, 'New Set…'],
        ]} onChange=${(
          /** @type {string} */ k,
        ) => (k === NEW_SET ? newSet() : setShownKey(k))} /></span><button
          type="button" class="icon-btn" aria-haspopup="menu" aria-label="The set’s menu"
          data-tip="The set’s menu" onClick=${menu}><${Icon} name="dots" /></button></h3>
      <table class="t">
        <thead>
          <tr>
            <th>Asset Class</th>
            <th class="num">Expected Return %</th>
            <th
              class="num">Volatility %</th>
          </tr>
        </thead>
        <tbody>${v.classes.map(([k, label]) =>
          html`
            <tr>
              <td>${label}</td>
              <td class="num"><input class="in num" style=${{
                maxWidth: '90px',
              }} data-help="expected-return"
                          aria-label=${label + ' expected return'} value=${f.classes[k].return ??
                            ''}
                          onInput=${(/** @type {any} */ ev) =>
                            setClass(k, 'return')(ev.currentTarget.value)} />${err(
                              `classes.${k}.return`,
                            )
                            ? html`<div class="err">${said(err(`classes.${k}.return`))}</div>`
                            : null}</td>
              <td class="num"><input class="in num" style=${{
                maxWidth: '90px',
              }} data-help="volatility"
                          aria-label=${label + ' volatility'} value=${f.classes[k].volatility ?? ''}
                          onInput=${(/** @type {any} */ ev) =>
                            setClass(k, 'volatility')(ev.currentTarget.value)} />${err(
                              `classes.${k}.volatility`,
                            )
                            ? html`<div class="err">${said(err(`classes.${k}.volatility`))}</div>`
                            : null}</td>
            </tr>
          `
        )}</tbody>
      </table>
      <div class="row mt">
        <${Field} label="General inflation (%)" id="general-inflation" error=${err('inflation')}>
          <${TypedInput} kind="quantity" value=${f.inflation} onInput=${(/** @type {string} */ x) =>
            setF({ ...f, inflation: Number(x) })} />
          </${Field}>
          <${Field} label="Education inflation (%)" id="education-inflation"
            error=${err('educationInflation')}>
            <${TypedInput} kind="quantity" value=${f.educationInflation} onInput=${(
              /** @type {string} */ x,
            ) => setF({ ...f, educationInflation: Number(x) })} />
            </${Field}>
            </div>
            <div class="row">
              ${[
                ['incomeTaxRate', 'Income tax rate (%)', 'income-tax-rate'],
                ['gainsTaxRate', 'Gains tax rate (%)', 'gains-tax-rate'],
              ].map(([k, label, id]) =>
                // A retirement's withdrawals pay these (S6.5.2): the user's own, a blank refused.
                html`
                  <${Field} label=${label} id=${id} error=${err(k)}>
                    <${TypedInput} kind="quantity" min=${0} atMost=${60} value=${f[k] ?? ''}
                      onInput=${(/** @type {string} */ x) =>
                        setF({ ...f, [k]: x === '' ? null : Number(x) })} />
                    </${Field}>
                `
              )}
            </div>
            <${Field} label="Bitcoin model" id="bitcoin-model">
              <${Select} value=${f.bitcoinModel} onChange=${(/** @type {string} */ x) =>
                setF({ ...f, bitcoinModel: x })} options=${v.bitcoinModels} />
              </${Field}>
              <div style=${{ margin: '-6px 0 12px' }}><button type="button" class="linklike"
                onClick=${() => openDialog(BitcoinModels, {})}>Compare models</button></div>
              <${Field} label="Draw Returns" id="draw-returns" error=${err('drawReturns')}>
                <${Select} value=${f.drawReturns} onChange=${(/** @type {string} */ x) =>
                  setF({ ...f, drawReturns: x })} options=${v.draws} />
                </${Field}>
                ${f.drawReturns === 'pastYears'
                  ? html`
                    <${SpanOfYears} span=${f.span || {}} err=${err} first=${v.pastFirst}
                      last=${v.pastLast} onChange=${(/** @type {any} */ span) =>
                        setF({ ...f, span })} />
                  `
                  : null}
                </${DraftForm}>
  `;
}

/**
 * A set's Span of Years (S6.4.2.5): the first and last past year its runs draw from, each a
 * whole year, a blank refused at Save (R3.11); the years shipped are their placeholders.
 * @param {{ span: any, err: (k: string) => any, first: number, last: number,
 *   onChange: (span: any) => void }} p
 */
function SpanOfYears({ span, err, first, last, onChange }) {
  const put = (/** @type {string} */ k) => (/** @type {string} */ x) =>
    onChange({ ...span, [k]: x === '' ? null : Number(x) });
  return html`
    <h4 style=${{ margin: '8px 0' }} data-help="span-of-years">Span of Years</h4>
    ${err('span') ? html`<div class="err" role="alert">${said(err('span'))}</div>` : null}
    <div class="row">
      <${Field} label="From" id="span-from" error=${err('span.from')}>
        <${TypedInput} kind="count" value=${span.from ?? ''} placeholder=${String(first)}
          onInput=${put('from')} />
        </${Field}>
        <${Field} label="To" id="span-to" error=${err('span.to')}>
          <${TypedInput} kind="count" value=${span.to ?? ''} placeholder=${String(last)}
            onInput=${put('to')} />
          </${Field}>
          </div>
  `;
}

/** Compare models (S6.3.1.1): their median paths and figures, with their sources and records. */
function BitcoinModels({ close }) {
  useDialogGuide('dialog-bitcoin-models');
  const res = useApi('/bitcoin-models');
  const v = /** @type {any} */ (res.data);
  const fmt = (/** @type {any} */ x, n = num(x)) =>
    n >= 1e9
      ? `$${(n / 1e9).toFixed(1)}B`
      : n >= 1e6
      ? `$${(n / 1e6).toFixed(1)}M`
      : `$${Math.round(n / 1e3)}K`;
  return html`
    <${Dialog} title="Bitcoin Models" wide close=${close} footer=${html`
      <button type="button"
        class="btn" onClick=${() => close()}>Close</button>
    `}>
      ${v && !v.price ? html`<${Empty}>No bitcoin price yet</${Empty}>` : v
        ? html`
          <p class="small dim" style=${{ marginTop: 0 }}>Today's price: ${fmt(v.price)}</p>
          <${ModelsChart} rows=${v.rows} history=${v.history} names=${MODEL_NAMES} />
          <div class="mt">
            <${ListGrid} label="Bitcoin models" name="bitcoin-models" rows=${v.rows}
              rowKey=${(/** @type {any} */ r) => r.model} columns=${modelColumns(fmt)} />
          </div>
        `
        : html`<p class="dim">Loading…</p>`}
    </${Dialog}>
  `;
}

/**
 * The published bitcoin models (S6.3.1), on the grid (S12.20): each one's price in 2030, 2035 and
 * 2045, and where it comes from.
 * @param {(x: any) => string} fmt
 */
const modelColumns = (fmt) => [
  {
    id: 'model',
    header: 'Model',
    width: 200,
    value: (/** @type {any} */ r) => MODEL_NAMES[r.model],
    cell: (/** @type {any} */ r) => MODEL_NAMES[r.model],
  },
  ...[2030, 2035, 2045].map((y) => ({
    id: String(y),
    header: String(y),
    width: 100,
    num: true,
    value: (/** @type {any} */ r) => (r.at[y] == null ? null : num(r.at[y])),
    cell: (/** @type {any} */ r) =>
      r.at[y] == null ? html`<span class="dim">—</span>` : fmt(r.at[y]),
  })),
  {
    id: 'record',
    header: 'Source and Record',
    grow: true,
    cell: (/** @type {any} */ r) => html`<span class="small dim">${r.record}</span>`,
  },
];

/** The statement lines this person asked to ignore, by institution (S1.3.3.4). */
function IgnoredLines() {
  const res = useApi('/statement-layouts/ignored', {});
  const rows = /** @type {any[]} */ ((/** @type {any} */ (res.data))?.items || []);
  const remove = async (/** @type {any} */ x) => {
    const sure = await confirmAction({
      title: `Stop Ignoring Lines Starting “${x.start}”?`,
      detail: `They are read again from ${x.institution}'s next statement.`,
    });
    if (!sure) return;
    try {
      await api.post('/statement-layouts/ignored/forget', x);
      toast(`Lines starting “${x.start}” are read again`);
      res.reload();
    } catch (e) {
      toast(/** @type {any} */ (e).message);
    }
  };
  return html`
    <div class="card" data-help="ignored-statement-lines"><h3>Ignored Statement Lines</h3>
      ${rows.length
        ? rows.map((x) =>
          html`
            <div
              class="list-item">
              <div class="grow">“${x.start}”<div class="small dim">${x
                .institution} · ${x.kind === 'bank'
                ? 'bank and card statements'
                : 'brokerage statements'}</div></div>
              <${RowActions} actions=${[{
                glyph: 'trash',
                tip: 'Remove',
                label: `Remove “${x.start}”`,
                tone: 'deny',
                asks: true,
                onClick: () => remove(x),
              }]} />
            </div>
          `
        )
        : html`<${Empty}>None</${Empty}>`}
    </div>
  `;
}
