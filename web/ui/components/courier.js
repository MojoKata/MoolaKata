// Settings › Courier (requirements S19.9, S19.5, S19.8): pairing with Courier, its
// state, when it was last heard from, what it runs, and the hosts it reaches. Its credentials
// are shown in the sections that set them, never here.
import { useEffect, useState } from 'preact/hooks';
import { html } from '../app/html.js';
import { api } from '../api/client.js';
import { useApi, useSubmit } from '../app/hooks.js';
import { ago } from '../kit/format.js';
import { useFormats } from '../kit/formats.js';
import { withReauth } from './reauth.js';
import { Dialog, openDialog } from '../kit/dialog.js';
import { useDialogGuide } from './help.js';
import { Field, FormError, Input } from '../kit/fields.js';
import { Failed, Loading } from '../kit/bits.js';
import { Icon } from '../kit/icon.js';
import { toast } from '../kit/toast.js';
import { confirmAction } from '../kit/confirm.js';
import { DraftForm } from './draft-form.js';
import { useSettingsDraft } from './settings-draft.js';
import { Attention, Empty, StatePill } from '../kit/state.js';
import { plainSaid } from '../kit/amount.js';
import { ListGrid } from './listgrid.js';

/** Courier's state as its pill (S19.9): paired and unlocked, locked, or not heard from.
 * @param {any} v @param {(t: any) => string} moment */
function statePill(v, moment) {
  const lock = html`<${Icon} name="lock" />`;
  if (v.silentForSeconds) {
    return html`
      <${StatePill} tone="warn" why=${`Not heard from since ${
        moment(v.lastHeardAt)
      }: it is stopped, down, or out of this server's reach.`}>silent</${StatePill}>
    `;
  }
  if (v.lockedAlert) {
    return html`<${StatePill} tone="bad" why=${
      v.wrongKey
        ? 'Its store did not open with the key this server holds: a volume replaced, or a store damaged. Unpair it and pair it again.'
        : 'It is still locked after this server handed it its key.'
    }>${lock} locked</${StatePill}>`;
  }
  if (!v.confirmedAt) {
    return v.via === 'folder'
      ? html`
        <${StatePill} tone="info"
          why="Paired beside this server: it is handed its store key within a minute.">${lock} locked</${StatePill}>
      `
      : html`
        <${StatePill} tone="info"
          why="Paired, not confirmed: compare the fingerprints, then confirm. Until then Courier is handed nothing."
        >not confirmed</${StatePill}>
      `;
  }
  return v.locked
    ? html`
      <${StatePill} tone="warn"
        why="This server hands it its key within a minute.">${lock} locked</${StatePill}>
    `
    : html`<span class="pill ok">${lock} paired · unlocked</span>`;
}

/** The last call to Courier that failed, as one of four pills (S19.9): unreachable, nothing
 * answers; invalid, what answers is not the Courier paired, which one and what to do in its
 * tooltip; another release, the two versions and which to update in its tooltip (S19.5.4);
 * refused, Courier's own words in its tooltip.
 * @param {string} code @param {string | null} text @param {string} address */
function errorPill(code, text, address) {
  /** @type {Record<string, string>} */
  const invalid = {
    'not-moolakata-courier':
      `Not Courier: the service at ${address} does not answer as Courier. Check the address.`,
    'certificate-mismatch':
      'Another certificate: the service at Courier’s address shows another certificate than the one paired. Unpair it, and pair the Courier there again.',
    'answer-unsigned':
      'A bad answer: it is not signed by the key of the Courier paired. Unpair it, and pair the Courier there again.',
    'answer-invalid':
      'A bad answer: Courier’s answer cannot be read. It is tried again within a minute.',
  };
  const [words, why] = code === 'version-other'
    ? ['another release', text || code]
    : code === 'unreachable'
    ? [
      'unreachable',
      `Nothing answers at ${address}: check that Courier runs, and that it listens at that address. It is tried again within a minute.`,
    ]
    : invalid[code]
    ? ['invalid', invalid[code]]
    : [
      'refused',
      `Courier refused the last call: ${
        (text || code).replace(/\.$/, '')
      }. It is tried again within a minute.`,
    ];
  return html`<${StatePill} tone="warn" why=${why}>${words}</${StatePill}>`;
}

export function CourierSection() {
  const fmt = useFormats();
  const res = useApi('/settings/courier', {}, ['task']);
  const s = useApi('/settings');
  const v = /** @type {any} */ (res.data);
  const values = /** @type {any} */ (s.data)?.values;
  // Where the server reaches Courier (S19.5.1): empty, the compose files' address.
  const fd = useSettingsDraft(s.data, ['courierAddress']);
  const rec = fd.rec;
  const unpair = useSubmit(async () => {
    await withReauth(() => api.post('/settings/courier/unpair'));
    toast('Unpaired: Courier deletes its store, and every credential it kept is typed again');
    res.reload();
  });
  if (res.error || s.error) return html`<${Failed} error=${res.error || s.error} />`;
  if (!v || !values || !rec) return html`<${Loading} />`;
  const paired = v.state === 'paired';
  // The public address changed since the pairing (S19.7.3.2): beside this server it is paired
  // again by itself, one on its own needs a code given on its page.
  const moved = v.via === 'folder'
    ? [
      'info',
      'pairing again',
      'The public address changed: Courier is paired again by itself, for emails with links to go.',
    ]
    : [
      'warn',
      'needs code',
      'The public address changed: Courier mails links only to the address it was paired with. Pair Replacement…, and give the code to Courier on its page.',
    ];
  const moment = (/** @type {any} */ t) => fmt.moment(t);
  return html`
    <div class="card">
      <h3>Courier<span class="spacer"></span><span data-help="courier-state">${paired
        ? statePill(v, moment)
        : html`<span class="pill">${
          v.state === 'pairing' ? 'pairing' : 'not paired'
        }</span>`}</span></h3>
      ${paired
        ? html`
          <div class="list-item"><span class="grow dim">Courier</span><code
              class="mono small">${v.fingerprint}</code>${v.courierVersion
                ? html`${' '}<span class="small dim">· version ${v.courierVersion}</span>`
                : null}</div>
          <div class="list-item"><span class="grow dim">This server</span><code
              class="mono small">${v.serverFingerprint}</code></div>
          ${v.lastFailure === 'version-other'
            ? html`
              <div data-help="version-other">
                <${Attention} tone="warn"
                  icon=${html`<${Icon} name="alert" />`}>${plainSaid(
                    v.lastError,
                  )}</${Attention}></div>
            `
            : null}
          ${v.codeExpiresAt
            ? html`
              <div class="list-item"><span class="grow dim">Replacement code</span><${StatePill}
                  tone="info" why=${`It expires ${
                    fmt.moment(v.codeExpiresAt)
                  }: pairing with it replaces this Courier, and Unpair withdraws it.`}>code
                  out</${StatePill}></div>
            `
            : null}
          ${v.via === 'folder'
            ? html`
              <div class="list-item"
                data-help="paired-beside"><span class="grow dim">Paired</span>${fmt
                  .moment(v.pairedAt)}</div>
            `
            : v.confirmedAt
            ? html`
              <div class="list-item"><span class="grow dim">Confirmed</span>${fmt.moment(
                v.confirmedAt,
              )} by ${v.confirmedBy}</div>
            `
            : null}
          ${v.addressMoved
            ? html`
              <div class="list-item" data-help="courier-address-moved"><span class="grow dim"
                >Links pinned to</span><code class="mono small">${v.pinnedAddress ||
                  'none'}</code>${' '}<${StatePill} tone=${moved[0]} why=${moved[2]}>${moved[
                    1
                  ]}</${StatePill}></div>
            `
            : null}
          ${v.via === 'folder' || v.confirmedAt ? null : html`
            <div data-help="confirm">
              <${Attention} icon=${html`<${Icon} name="alert" />`}
                actions=${html`
                  <button class="btn primary" onClick=${() =>
                    withReauth(() => api.post('/settings/courier/confirm')).then(() => {
                      toast('Pairing confirmed: Courier made its store');
                      res.reload();
                    }, (e) => toast(e.message))}>Confirm</button>
                `}>Fingerprints not compared yet</${Attention}></div>
          `}
          <div class="list-item"><span class="grow dim">Last heard from</span>${v.lastHeardAt
            ? ago(v.lastHeardAt)
            : 'never'}${v.lastFailure
            ? html`${' '}<span data-help="courier-error">${
              errorPill(v.lastFailure, plainSaid(v.lastError), v.address)
            }</span>`
            : null}</div>
        `
        : v.state === 'pairing'
        ? html`
          <${StatePill} tone="info" why=${v.via === 'folder'
            ? 'Left for the Courier beside this server, which pairs with it once it runs.'
            : `It expires ${
              fmt.moment(v.codeExpiresAt)
            }: give it to Courier on its page, then compare the fingerprint both sides show.`}>code
            out</${StatePill}>
          ${v.lastFailure
            ? html`
              <div class="list-item" data-help="courier-error"><span class="grow dim"
                >Courier</span>${errorPill(v.lastFailure, plainSaid(v.lastError), v.address)}</div>
            `
            : null}
          <div class="list-item"><span class="grow dim">This server</span><code>${v
            .serverFingerprint}</code></div>
        `
        : html`
          <${Attention} tone="info" icon=${html`<${Icon} name="info" />`}>No Courier
            paired</${Attention}>
          <div class="list-item"><span class="grow dim">This server's fingerprint</span><code>${v
            .serverFingerprint}</code></div>
        `}
      <${DraftForm} f=${fd} class="draft-form mt" where="Settings › Courier"
        what="The address the server reaches Courier at" saved=${() => {
          toast('Saved');
          s.reload();
          res.reload();
        }}>
        <${Field} label="The server reaches Courier at" id="courier-address"
          error=${rec.error('courierAddress')}>
          <${Input} value=${rec.get('courierAddress') || ''} onInput=${(
            /** @type {string} */ x,
          ) => rec.set('courierAddress', x || null)}
            placeholder="the compose files’ address (https://courier:37376)" />
        </${Field}>
      </${DraftForm}>
      <div class="toolbar mt">
        <button class="btn" onClick=${() =>
          openDialog(CourierPairDialog, { paired }).then(() => res.reload())}>${paired
          ? 'Pair Replacement…'
          : 'Pair…'}</button>
        <span class="spacer"></span>${paired || v.state === 'pairing'
          ? html`<button class="btn danger" disabled=${unpair.busy} onClick=${async () => {
            const sure = await confirmAction({
              title: 'Unpair Courier?',
              detail:
                'Courier deletes its store, and every credential it kept is typed again for the next one.',
            });
            if (sure) unpair.run().catch(() => {});
          }}>Unpair…</button>`
          : null}
      </div>
      <${FormError} error=${unpair.error} />
    </div>
    <div class="card">
      <h3 data-help="hosts-it-reaches">Hosts It Reaches</h3>
      ${v.hosts.length
        ? html`
          <${ListGrid} label="Hosts It Reaches" name="courier-hosts" rows=${v.hosts}
            rowKey=${(/** @type {any} */ h) => h.host} empty="No hosts yet"
            columns=${hostColumns} />
        `
        : html`<${Empty}>No hosts yet</${Empty}>`}
    </div>
  `;
}

/** The hosts Courier reaches, each with the section that sets it (S19.9). */
const hostColumns = [
  {
    id: 'host',
    header: 'Host',
    width: 200,
    sortable: true,
    value: (/** @type {any} */ h) => h.host,
    filter: { kind: 'text', value: (/** @type {any} */ h) => h.host },
    cell: (/** @type {any} */ h) => html`<span class="mono small">${h.host}</span>`,
  },
  {
    id: 'for',
    header: 'For',
    width: 220,
    grow: true,
    filter: { kind: 'text', value: (/** @type {any} */ h) => h.what },
    cell: (/** @type {any} */ h) =>
      html`<div>${h.what}<div class="small dim"><a href=${`/ui/settings/${h.section}`}>${h.section}</a></div></div>`,
  },
  {
    id: 'last',
    header: 'Last Call',
    width: 140,
    cell: (/** @type {any} */ h) =>
      html`<span class="small dim">${h.lastAt ? ago(h.lastAt) : 'none yet'}</span>`,
  },
  {
    id: 'outcome',
    header: 'Outcome',
    width: 140,
    cell: (/** @type {any} */ h) => h.outcome || html`<span class="dim">none yet</span>`,
  },
];

/** @param {{ close: (v?: any) => void, paired?: boolean }} p */
function CourierPairDialog({ close, paired }) {
  useDialogGuide('dialog-courier-pair');
  const [made, setMade] = useState(/** @type {any} */ (null));
  const make = useSubmit(async () => {
    setMade(await withReauth(() => api.post('/settings/courier/pairings')));
  });
  useEffect(() => {
    make.run().catch(() => {});
  }, []);
  // Beside this server, the code is left in the folder the two share and never shown; for a
  // Courier on its own, it is shown for Courier's page (S19.5.2).
  const beside = made && !made.code;
  return html`
    <${Dialog} title="Pair Courier" close=${close} onSubmit=${() => close(true)}
      footer=${html`
        ${beside ? null : html`
          <button type="button" class="btn" disabled=${!made} onClick=${() =>
            navigator.clipboard?.writeText(made.code).then(() => toast('Copied'))}>Copy
            Code</button>
        `}
        <button class="btn primary">Done</button>
      `}>
      ${make.error ? html`<${FormError} error=${make.error} />` : beside
        ? html`
          <div data-help="paired-beside">
            <${Attention} tone="info" icon=${html`<${Icon} name="info" />`}>Left for the Courier
              beside this server</${Attention}></div>
        `
        : made
        ? html`
          <div class="field"
            data-help="pairing-code"><code class="mono" style=${{
              display: 'block',
              padding: '10px 12px',
              background: 'var(--bg-3)',
              borderRadius: '8px',
              whiteSpace: 'pre-wrap',
              wordBreak: 'break-all',
            }}>${made.code}</code></div>
        `
        : html`<${Loading} lines=${2} />`}
      ${paired
        ? html`
          <div class="mt">
            <${Attention} icon=${html`<${Icon} name="alert" />`}>Pairing replaces the Courier
              paired now: its credentials are typed again</${Attention}></div>
        `
        : null}
    </${Dialog}>
  `;
}
