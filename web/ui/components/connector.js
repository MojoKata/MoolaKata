// Settings › Connector (requirements S16.18, S18.4, S18.5): pairing with the MoolaKata
// Connector, whether it is locked, its last report, and every Connection's state, owner and
// accounts, never their credentials.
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
import { ListGrid } from './listgrid.js';

export const DRIVERS = /** @type {Record<string, string>} */ ({
  folder: 'Folder',
  'ofx-direct': 'OFX Direct Connect',
  schwab: 'Schwab',
});
// A Connection's state: its pill's word, tone, and what it means when its report says no more.
const STATE = /** @type {Record<string, [string, string, string]>} */ ({
  new: ['waiting', '', 'Waiting for its credentials.'],
  ok: ['ok', 'ok', 'It runs without a problem.'],
  'needs-sign-in': ['needs sign-in', 'warn', 'The institution wants a new sign-in.'],
  failing: ['failing', 'bad', 'Its last run failed.'],
  removed: ['removed', '', 'It no longer runs.'],
});

/** A Connection's state as a pill, its last run or its message the tooltip. @param {any} c */
export function connectionState(c) {
  const [label, tone, said] = STATE[c.state] || [c.state, '', c.state];
  const why = c.state === 'ok' && c.lastRunAt
    ? `Last run ${ago(c.lastRunAt)}${c.lastRunAdded != null ? `, ${c.lastRunAdded} new` : ''}.`
    : c.message && c.state !== 'ok'
    ? c.message
    : said;
  return html`<${StatePill} tone=${tone} why=${why}>${label}</${StatePill}>`;
}

export function ConnectorSection() {
  const fmt = useFormats();
  const res = useApi('/settings/connector', {}, ['task']);
  const s = useApi('/settings');
  const v = /** @type {any} */ (res.data);
  const values = /** @type {any} */ (s.data)?.values;
  // The address a pairing code carries (S18.4.1): the connector's own, else the public URL.
  const fd = useSettingsDraft(s.data, ['connectorAddress']);
  const rec = fd.rec;
  const unpair = useSubmit(async () => {
    await withReauth(() => api.post('/settings/connector/unpair'));
    toast('Unpaired: every Connection removed and every sync is off');
    res.reload();
  });
  if (res.error || s.error) return html`<${Failed} error=${res.error || s.error} />`;
  if (!v || !values || !rec) return html`<${Loading} />`;
  const paired = v.state === 'paired';
  const tone = !paired ? '' : v.silentForSeconds ? 'bad' : v.locked ? 'warn' : 'ok';
  const status = !paired
    ? v.state === 'pairing' ? 'pairing' : 'not paired'
    : v.silentForSeconds
    ? 'silent'
    : v.locked
    ? 'paired · locked'
    : 'paired · unlocked';
  const icon = html`<${Icon} name=${paired && !v.locked ? 'check' : 'lock'} />`;
  return html`
    <div class="card">
      <h3>MoolaKata Connector<span class="spacer"></span>${paired && v.silentForSeconds
        ? html`<${StatePill} tone=${tone} why=${`Not heard from for ${
          Math.round(v.silentForSeconds / 60)
        } min.`}>${icon} ${status}</${StatePill}>`
        : html`<span class=${'pill ' + tone}>${icon} ${status}</span>`}</h3>
      ${paired
        ? html`
          <div class="list-item"><span class="grow dim">Connector</span><code
              class="mono small">${v.fingerprint}</code>${v.connectorVersion
                ? html`${' '}<span class="small dim">· version ${v.connectorVersion}</span>`
                : null}${v.connectorProtocol
                ? html`${' '}<span class="small dim">· protocol ${v.connectorProtocol}</span>`
                : null}</div>
          ${v.codeExpiresAt
            ? html`
              <div class="list-item" data-help="pair"><span class="grow dim">Replacement
                  code</span><${StatePill} tone="info" why=${`It expires ${
                    fmt.moment(v.codeExpiresAt)
                  }: pairing with it replaces this connector, and Unpair withdraws it.`}>code
                  out</${StatePill}></div>
            `
            : null}
          ${v.page
            ? html`
              <div class="list-item" data-help="its-page"><span class="grow dim">Its page</span><a
                  class="mono small" href=${v.page} target="_blank" rel="noopener noreferrer"
                >${v.page}</a></div>
            `
            : null}
          ${v.confirmedAt
            ? html`
              <div
                class="list-item"><span class="grow dim">Confirmed</span>${fmt.moment(
                  v.confirmedAt,
                )} by ${v.confirmedBy}</div>
            `
            : html`<${Attention} icon=${html`<${Icon} name="alert" />`} actions=${html`
              <button
                class="btn primary" onClick=${() =>
                  withReauth(() => api.post('/settings/connector/confirm')).then(() => {
                    toast('Pairing confirmed');
                    res.reload();
                  }, (e) => toast(e.message))}>Confirm</button>
            `}>Fingerprints not compared
              yet</${Attention}>`}
          ${v.newAddress
            ? html`
              <div data-help="accept">
                <${Attention} icon=${html`<${Icon} name="alert" />`}
                  actions=${html`<button class="btn" onClick=${() =>
                    withReauth(() => api.post('/settings/connector/accept-address')).then(() => {
                      toast('Address accepted');
                      res.reload();
                    }, (e) => toast(e.message))}>Accept</button>`}>Reports from${' '}
                            <code>${v.newAddress}</code>, not <code>${v
                              .knownAddress}</code></${Attention}></div>
            `
            : null}
          <div class="list-item"><span class="grow dim">Last report</span>${v.lastReportAt
            ? html`${ago(v.lastReportAt)}${
              v.pairedAt
                ? html`${' '}<span class="small dim">· paired ${
                  fmt.moment(v.pairedAt)
                } by ${v.pairedBy}</span>`
                : null
            }`
            : 'never'}</div>
        `
        : v.state === 'pairing'
        ? html`
          <${StatePill} tone="info" why=${`It expires ${
            fmt.moment(v.codeExpiresAt)
          }: paste it into Pair on the connector's page, or run it on its host, then compare the fingerprint both sides show.`}>code
            out</${StatePill}>
        `
        : html`
          <${Attention} tone="info" icon=${html`<${Icon} name="info" />`}>No connector
            paired</${Attention}>
          <div class="list-item"><span class="grow dim">This server's fingerprint</span><code>${v
            .serverFingerprint}</code></div>
        `}
      <${DraftForm} f=${fd} class="draft-form mt" where="Settings › Connector"
        what="The address the connector reaches MoolaKata at" saved=${() => {
          toast('Saved');
          s.reload();
        }}>
        <${Field} label="The connector reaches MoolaKata at" id="connector-address"
          error=${rec.error('connectorAddress')}>
          <${Input} value=${rec.get('connectorAddress') || ''} onInput=${(
            /** @type {string} */ x,
          ) => rec.set('connectorAddress', x || null)} placeholder=${values.publicUrl
            ? `the public URL (${values.publicUrl})`
            : 'the public URL, which is not set'} />
        </${Field}>
      </${DraftForm}>
      <div class="toolbar mt">
        <button class="btn" onClick=${() =>
          openDialog(PairDialog, { paired }).then(() => res.reload())}>${paired
          ? 'Pair a Replacement…'
          : 'Pair…'}</button>
        <span class="spacer"></span>${paired || v.state === 'pairing'
          ? html`<button class="btn danger" disabled=${unpair.busy} onClick=${async () => {
            const sure = await confirmAction({
              title: 'Unpair the Connector?',
              detail: "Every Connection stops and every account's sync turns off.",
            });
            if (sure) unpair.run().catch(() => {});
          }}>Unpair…</button>`
          : null}
      </div>
      <${FormError} error=${unpair.error} />
    </div>
    <div class="card">
      <h3>Connections</h3>
      ${v.connections.length
        ? html`
          <${ListGrid} label="Connections" name="connections" rows=${v.connections}
            rowKey=${(/** @type {any} */ c) => c.id} empty="No connections yet"
            columns=${connectionColumns(v.connections)} />
        `
        : html`<${Empty}>No connections yet</${Empty}>`}
    </div>
  `;
}

/** A column's choices, from the rows' own values. @param {string[]} values */
const choicesOf = (values) => [...new Set(values)].sort().map((x) => ({ value: x, label: x }));

/**
 * Every Connection (S16.18, S18.5), on the grid (S12.20, #932): its driver, owner, accounts,
 * host and state, never its credentials.
 * @param {any[]} rows
 */
const connectionColumns = (rows) => [
  {
    id: 'connection',
    header: 'Connection',
    width: 220,
    sortable: true,
    value: (/** @type {any} */ c) => c.label,
    filter: { kind: 'text', value: (/** @type {any} */ c) => c.label },
    cell: (/** @type {any} */ c) =>
      html`<div><b>${c.label}</b><div class="small dim">${
        DRIVERS[c.driver] ||
        c.driver
      } driver</div></div>`,
  },
  {
    id: 'owner',
    header: 'Owner',
    width: 160,
    sortable: true,
    value: (/** @type {any} */ c) => c.ownerName,
    filter: {
      kind: 'choice',
      value: (/** @type {any} */ c) => c.ownerName,
      choices: () => choicesOf(rows.map((c) => c.ownerName)),
    },
    cell: (/** @type {any} */ c) => c.ownerName,
  },
  {
    id: 'accounts',
    header: 'Accounts',
    width: 260,
    grow: true,
    filter: {
      kind: 'text',
      value: (/** @type {any} */ c) =>
        c.accounts.map((/** @type {any} */ a) => a.name).join(' ') || null,
    },
    cell: (/** @type {any} */ c) =>
      html`<span class="small">${
        c.accounts.length
          ? c.accounts.map((/** @type {any} */ a) =>
            `${a.name}${a.syncAccount ? ` (${a.syncAccount})` : ''}`
          ).join(' · ')
          : html`<span class="dim">none yet</span>`
      }</span>`,
  },
  {
    id: 'host',
    header: 'Host',
    width: 180,
    help: 'host',
    filter: { kind: 'text', value: (/** @type {any} */ c) => c.host || null },
    cell: (/** @type {any} */ c) =>
      html`<span class="mono small">${c.host || html`<span class="dim">not set</span>`}</span>`,
  },
  {
    id: 'state',
    header: 'State',
    width: 160,
    filter: {
      kind: 'choice',
      value: (/** @type {any} */ c) => c.state,
      // Each state by its pill's word.
      choices: () =>
        [...new Set(rows.map((c) => c.state))].sort().map((x) => ({
          value: x,
          label: STATE[x]?.[0] || x,
        })),
    },
    cell: (/** @type {any} */ c) =>
      html`<div>${connectionState(c)}${
        c.credentialWaiting
          ? html`
            <div>
              <${StatePill} tone="info"
                why="Its credentials are sealed by their owner: MoolaKata holds them until the connector collects them at its next report."
              >sealed</${StatePill}></div>
          `
          : null
      }</div>`,
  },
];

/** @param {{ close: (v?: any) => void, paired?: boolean }} p */
function PairDialog({ close, paired }) {
  useDialogGuide('dialog-connector-pair');
  const [made, setMade] = useState(/** @type {any} */ (null));
  const make = useSubmit(async () => {
    setMade(await withReauth(() => api.post('/settings/connector/pairings')));
  });
  useEffect(() => {
    make.run().catch(() => {});
  }, []);
  return html`
    <${Dialog} title="Pair a Connector" close=${close} onSubmit=${() => close(true)}
      note="The code works once, for 24 hours."
      footer=${html`
        <button type="button" class="btn" disabled=${!made} onClick=${() =>
          navigator.clipboard?.writeText(made.code).then(() => toast('Copied'))}>Copy the
          Code</button>
        <button class="btn primary">Done</button>
      `}>
      ${make.error ? html`<${FormError} error=${make.error} />` : made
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
          <p class="small dim">Docker Compose: <code
              class="mono">${made.command}</code></p>
        `
        : html`<${Loading} lines=${2} />`}
      ${paired
        ? html`
          <div class="mt">
            <${Attention} icon=${html`<${Icon} name="alert" />`}>Pairing replaces the connector
              paired now: its Connections stop</${Attention}></div>
        `
        : null}
    </${Dialog}>
  `;
}
