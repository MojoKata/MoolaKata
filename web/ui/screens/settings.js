// Settings, for admins (requirements S16): one screen with its sections listed on the left,
// General first. Each section saves its own keys; a refusal shows at its field.
import * as msg from '../kit/words.js';
import { useEffect, useState } from 'preact/hooks';
import { html } from '../app/html.js';
import { plainSaid, said } from '../kit/amount.js';
import { dev } from '../app/config.js';
import { api } from '../api/client.js';
import { useApi, useSubmit } from '../app/hooks.js';
import { ago, date, initials, symbol } from '../kit/format.js';
import { useFormats } from '../kit/formats.js';
import { AVATAR_COLOR, HouseholdAvatar, useTitle } from '../components/frame.js';
import { ColorButton } from '../kit/color.js';
import { PALETTE } from '../kit/palette.js';
import { NOT_AN_IMAGE, squareAvatar } from '../components/avatar-pick.js';
import { useDialogGuide, useGuide } from '../components/help.js';
import { Failed, Loading } from '../kit/bits.js';
import { Icon } from '../kit/icon.js';
import { Dialog, openDialog } from '../kit/dialog.js';
import {
  Acknowledge,
  errAt,
  Field,
  FormError,
  Input,
  KEPT_FIRST,
  Refusal,
  Select,
  SpinInput,
  Switch,
  SwitchRow,
  TypedInput,
} from '../kit/fields.js';
import { toast } from '../kit/toast.js';
import { formatDuration, parseDuration } from '../kit/duration.js';
import { awaitRestart, loadSession } from '../store/session.js';
import { disconnect } from '../app/stream.js';
import { LinksSection } from '../components/links.js';
import { ConnectorSection } from '../components/connector.js';
import { CourierSection } from '../components/courier.js';
import { credentialState } from '../components/courier-credential.js';
import { CourierKeyUnsigned, sealForCourier } from '../app/sealed.js';
import { withReauth } from '../components/reauth.js';
import { StorageSection } from '../components/storage.js';
import { CourierState, KeyCell, SetKey, SrcRec } from '../components/price-sources.js';
import { DraftForm, saveNow, useDraft } from '../components/draft-form.js';
import { FIELDS } from '../api/fields.js';
import { KeyedRecord } from '../app/draft.js';
import { useSettingsDraft } from '../components/settings-draft.js';
import { confirmAction } from '../kit/confirm.js';
import { Action, Answers, Attention, Empty, StatePill } from '../kit/state.js';
import { asNumber, choicesOf, ListGrid } from '../components/listgrid.js';
import { rowActions } from '../kit/grid/row-actions.js';

/** A year, by which the recovery phrase's check is due again (S15.6). */
const YEAR_MS = 365 * 24 * 60 * 60 * 1000;

/** The sections in S16's order: as numbered, but Storage follows Backups, Connector follows
 * Linked servers, Courier follows Connector, and Past Returns follows Bitcoin Models. */
const SECTIONS = /** @type {[string, string][]} */ ([
  ['general', 'General'],
  ['email', 'Email (SMTP)'],
  ['sessions', 'Sign-In and Sessions'],
  ['signup', 'Sign-Up'],
  ['passwords', 'Passwords'],
  ['prices', 'Prices'],
  ['bitcoin', 'Bitcoin'],
  ['imports', 'Imports'],
  ['links', 'Linked Servers'],
  ['connector', 'Connector'],
  ['courier', 'Courier'],
  ['documents', 'Documents'],
  ['tax-tables', 'Tax Tables'],
  ['bitcoin-models', 'Bitcoin Models'],
  ['past-returns', 'Past Returns'],
  ['backups', 'Backups'],
  ['storage', 'Storage'],
  ['keys', 'Key Storage'],
  ['network', 'Network'],
  ['alerts', 'Alerts'],
]);

/** @param {{ section?: string }} p */
export default function Settings({ section }) {
  const current = SECTIONS.some(([k]) => k === section)
    ? /** @type {string} */ (section)
    : 'general';
  const label = SECTIONS.find(([k]) => k === current)?.[1] || '';
  useTitle(label, [['Settings', '/ui/settings']]);
  useGuide('settings-' + current);
  return html`
    <div class="settings-layout">
      <nav class="settings-nav" aria-label="Settings">${SECTIONS.map(([k, l]) =>
        html`<a class=${k === current ? 'on' : ''} href=${`/ui/settings/${k}`} aria-current=${
          k === current ? 'page' : undefined
        }>${l}</a>`
      )}</nav>
      <div>${current === 'prices'
        ? html`<${Prices} />`
        : current === 'backups'
        ? html`<${Backups} />`
        : current === 'storage'
        ? html`<${StorageSection} />`
        : current === 'keys'
        ? html`<${Keys} />`
        : current === 'email'
        ? html`<${EmailSection} />`
        : current === 'bitcoin'
        ? html`<${BitcoinSection} />`
        : current === 'links'
        ? html`<${LinksSection} />`
        : current === 'connector'
        ? html`<${ConnectorSection} />`
        : current === 'courier'
        ? html`<${CourierSection} />`
        : current === 'tax-tables'
        ? html`<${TaxTables} />`
        : current === 'bitcoin-models'
        ? html`<${BitcoinModels} />`
        : current === 'past-returns'
        ? html`<${PastReturns} />`
        : html`<${Plain} section=${current} />`}</div>
    </div>
  `;
}

/**
 * The timings (S16.3, S16.16): each held in minutes, typed as a duration (S12.13), with its
 * least, its default and its most, as the server's settings set them.
 */
const TIMINGS = /** @type {{ [key: string]: [string, string, string] }} */ ({
  sessionIdleMinutes: ['1h', '8h', '1w'],
  sessionAbsoluteMinutes: ['1d', formatDuration(30 * 1440), '52w'],
  lockoutMinutes: ['1m', '15m', '1d'],
  alertSourceMinutes: ['1h', '2d', '2w'],
  watchlistQuoteMinutes: ['15m', '2h', '1d'],
});

/**
 * A timing typed as a duration and held in minutes (S12.13), shown as typed while it is edited
 * and else as a duration, with min, default and max to fill it in (R3.11); text that doesn't
 * read as one is refused at Save, at its field (S12.15).
 * @param {{ rec: any, k: string, [attr: string]: any }} p  the rest is the field's, as `<Field>`
 * gives its control
 */
function Timing({ rec, k, ...rest }) {
  const [min, def, max] = TIMINGS[k];
  return html`
    <${TypedInput} kind="duration" value=${rec.typed(k) ?? formatDuration(rec.get(k))} min=${min}
      max=${max} reset=${{ value: def, label: def }} placeholder=${`ex: ${def}`} onInput=${(
        /** @type {string} */ x,
      ) => rec.input(k, x, readMinutes)} ...${rest} />
  `;
}

/** A duration typed, as the minutes a timing holds. @param {string} text */
const readMinutes = (text) => {
  const d = parseDuration(text);
  return 'minutes' in d ? { value: d.minutes } : d;
};

/** Each plain section's keys. */
const KEYS = /** @type {{ [section: string]: string[] }} */ ({
  general: ['serverName', 'householdName', 'householdAvatar', 'publicUrl'],
  sessions: ['sessionIdleMinutes', 'sessionAbsoluteMinutes', 'lockoutFailures', 'lockoutMinutes'],
  signup: ['signupEnabled', 'signupDomains'],
  network: ['networkAppRanges', 'networkLinkRanges', 'networkConnectorRanges'],
  documents: ['documentMaxMb', 'readReceipts', 'receiptReadJobs'],
  alerts: ['alertSourceMinutes', 'alertSummaryTime'],
  passwords: ['passwordMinLength'],
  imports: ['importMaxMb', 'readStatements'],
});

/**
 * The sections that are plain settings: a form over their keys, a draft of them saved with
 * the section's Save (S12.15).
 * @param {{ section: string }} p
 */
function Plain({ section }) {
  const res = useApi('/settings');
  // A file picked for the household's avatar that isn't an image: said at the avatar, and the
  // avatar left as it was.
  const [pickErr, setPickErr] = useState('');
  const v = /** @type {any} */ (res.data);
  const keys = KEYS[section] || KEYS.imports;
  const fd = useSettingsDraft(v, keys);
  const rec = fd.rec;
  if (res.error) return html`<${Failed} error=${res.error} />`;
  if (!v || !rec) return html`<${Loading} />`;
  /** @type {Record<string, any>} */
  const f = Object.fromEntries(keys.map((k) => [k, rec.get(k)]));
  const setF = (/** @type {Record<string, any>} */ next) => {
    for (const k of keys) if (next[k] !== f[k]) rec.set(k, next[k]);
  };
  const set = (/** @type {string} */ k, num = false) => (/** @type {string} */ x) =>
    rec.set(k, num ? (x === '' ? '' : Number(x)) : x);
  // The refusals at their keys, as errAt reads them.
  const e = { errors: rec.errors };
  const label = SECTIONS.find(([k]) => k === section)?.[1] || 'Imports';
  const form = (/** @type {string[]} */ _keys, /** @type {any} */ body) =>
    html`
      <${DraftForm} f=${fd} class="card content-narrow" where=${`Settings › ${label}`}
        what="These settings" saved=${() => {
          toast('Saved');
          res.reload();
          if (keys.includes('householdName')) loadSession();
        }}>${body}</${DraftForm}>
    `;
  if (section === 'general') {
    const av = f.householdAvatar || { kind: 'initials', initials: '', color: AVATAR_COLOR };
    const saved = v.values?.householdAvatar;
    const image = av.kind === 'image';
    const avErr = errAt(e, 'householdAvatar');
    // A color that is none of the palette's own keys is refused at Save; the server checks
    // the color before the letters, so while it stands its refusal is the color's (S16.1.1).
    const offPalette = !PALETTE.some((c) => c.key === av.color);
    const pick = (/** @type {any} */ ev) => {
      const file = ev.currentTarget.files?.[0];
      ev.currentTarget.value = '';
      if (!file) return;
      squareAvatar(file).then((url) => {
        setPickErr('');
        setF({ ...f, householdAvatar: { kind: 'image', image: url } });
      }, () => setPickErr(NOT_AN_IMAGE));
    };
    // Remove: back to the initials it had, or the household name's.
    const remove = () =>
      setF({
        ...f,
        householdAvatar: saved?.kind === 'initials'
          ? saved
          : { kind: 'initials', initials: initials(f.householdName || ''), color: AVATAR_COLOR },
      });
    return form(
      ['serverName', 'householdName', 'householdAvatar', 'publicUrl'],
      html`
        <h3>General</h3>
        <${Field} label="Server name" error=${errAt(
          e,
          'serverName',
        )}>
          <${Input}
            value=${f.serverName} onInput=${set('serverName')} />
          </${Field}>
          <div
            class="list-item"><span class="grow dim">Server time zone</span>${v
              .serverZone}</div>
          <${Field} label="Household name" error=${errAt(e, 'householdName')}>
            <${Input} value=${f.householdName}
              onInput=${set('householdName')} />
            </${Field}>
            <div class="field"><label for="f-household-avatar">Household avatar</label>
              <div class="hh-row"><${HouseholdAvatar} house=${{
                name: f.householdName,
                avatar: av,
              }} /><label class="btn sm">Change Avatar<input
                id="f-household-avatar" class="sr-only" type="file"
                accept="image/png,image/jpeg,image/webp" onChange=${pick} /></label>${image
                  ? html`<button type="button" class="btn sm" onClick=${remove}>Remove</button>`
                  : null}</div>
              ${pickErr || (image && avErr)
                ? html`<${Refusal} error=${pickErr || avErr} />`
                : null}</div>
            ${image ? null : html`
              <div class="row">
                <${Field} label="Household initials" id="household-initials" error=${offPalette
                  ? undefined
                  : avErr}>
                  <${Input}
                    value=${av.initials || ''} onInput=${(/** @type {string} */ x) =>
                      setF({ ...f, householdAvatar: { ...av, kind: 'initials', initials: x } })} />
                  </${Field}>
                  <${Field} label="Household color" id="household-color" error=${offPalette
                    ? avErr
                    : undefined}>
                    <${ColorButton} look="swatch" value=${av.color}
                      label="Household color" onChange=${(/** @type {string} */ k) =>
                        setF({ ...f, householdAvatar: { ...av, kind: 'initials', color: k } })} />
                    </${Field}>
                    </div>
            `}
              <${Field} label="Public URL" error=${errAt(e, 'publicUrl')}><${Input} value=${f
                .publicUrl || ''}
                onInput=${set(
                  'publicUrl',
                )} placeholder="ex: https://money.example.lan" /></${Field}>
      `,
    );
  }
  if (section === 'sessions') {
    return form(
      ['sessionIdleMinutes', 'sessionAbsoluteMinutes', 'lockoutFailures', 'lockoutMinutes'],
      html`
        <h3>Sign-In and Sessions</h3>
        <div class="row">
          <${Field} label="Idle timeout" error=${errAt(e, 'sessionIdleMinutes')}>
            <${Timing} rec=${rec} k="sessionIdleMinutes" />
            </${Field}>
            <${Field} label="Longest session" error=${errAt(
              e,
              'sessionAbsoluteMinutes',
            )}>
              <${Timing} rec=${rec} k="sessionAbsoluteMinutes" />
              </${Field}>
              </div>
              <div class="row">
                <${Field} label="Failed sign-ins before a lockout" error=${errAt(
                  e,
                  'lockoutFailures',
                )}>
                  <${SpinInput} min=${3} max=${100}
                    value=${f.lockoutFailures} onInput=${set(
                      'lockoutFailures',
                      true,
                    )} />
                  </${Field}>
                  <${Field} label="Lockout" error=${errAt(e, 'lockoutMinutes')}>
                    <${Timing} rec=${rec} k="lockoutMinutes" />
                    </${Field}>
                    </div>
      `,
    );
  }
  if (section === 'signup') {
    return form(
      ['signupEnabled', 'signupDomains'],
      html`
        <h3>Sign-Up</h3>
        <${SwitchRow} label="Sign-up" on=${f.signupEnabled}
          onChange=${(/** @type {boolean} */ x) => setF({ ...f, signupEnabled: x })} />
        ${errAt(e, 'signupEnabled')
          ? html`<${Refusal} error=${errAt(e, 'signupEnabled')} />`
          : null}
        <${Field} label="Allowed email domains" id="signup-domains" error=${errAt(
          e,
          'signupDomains',
        )}>
          <${Input} value=${(f.signupDomains || []).join(', ')} placeholder="any domain"
            onInput=${(/** @type {string} */ x) =>
              setF({
                ...f,
                signupDomains: x.split(',').map((d) => d.trim()).filter(Boolean),
              })} />
          </${Field}>
      `,
    );
  }
  if (section === 'network') {
    const ranges = (/** @type {string} */ k) => (f[k] || []).join('\n');
    const setRanges = (/** @type {string} */ k) => (/** @type {string} */ x) =>
      setF({ ...f, [k]: x.split(/[\n,]/).map((r) => r.trim()).filter(Boolean) });
    const area = (/** @type {string} */ k, /** @type {string} */ placeholder) =>
      html`
        <textarea class="in" rows="3" value=${ranges(k)} placeholder=${placeholder}
          onInput=${(/** @type {any} */ ev) => setRanges(k)(ev.currentTarget.value)}></textarea>
      `;
    return form(
      ['networkAppRanges', 'networkLinkRanges', 'networkConnectorRanges'],
      html`
        <h3>Network</h3>
        <${Field} label="Allowed to use the app" id="network-app-ranges" error=${errAt(
          e,
          'networkAppRanges',
        )}>
          ${area('networkAppRanges', 'any address')}
          </${Field}>
          <${Field} label="Allowed to link" id="network-link-ranges" error=${errAt(
            e,
            'networkLinkRanges',
          )}>
            ${area('networkLinkRanges', 'any address')}
            </${Field}>
            <${Field} label="Allowed to connect" id="network-connector-ranges" error=${errAt(
              e,
              'networkConnectorRanges',
            )}>
              ${area('networkConnectorRanges', 'any address')}
              </${Field}>
              <${ListenerRows} />
      `,
    );
  }
  if (section === 'documents') {
    return html`
      ${form(
        ['documentMaxMb', 'readReceipts', 'receiptReadJobs'],
        html`
          <h3>Documents</h3>
          <${Field} label="Largest file (MB)" id="document-max-mb" error=${errAt(
            e,
            'documentMaxMb',
          )}>
            <${SpinInput} min=${1} max=${100} value=${f.documentMaxMb} onInput=${set(
              'documentMaxMb',
              true,
            )} />
            </${Field}>
            <${SwitchRow} label="Read receipts" on=${f.readReceipts}
              onChange=${(/** @type {boolean} */ x) => setF({ ...f, readReceipts: x })} />
            <${Field} label="Jobs at a time" id="receipt-read-jobs" error=${errAt(
              e,
              'receiptReadJobs',
            )}>
              <${Select} value=${String(f.receiptReadJobs)}
                onChange=${(/** @type {string} */ x) => setF({ ...f, receiptReadJobs: Number(x) })}
                options=${[['1', '1'], ['2', '2'], ['3', '3'], ['4', '4']]} />
              </${Field}>
        `,
      )}
      <${ReadingQueue} />
    `;
  }
  if (section === 'alerts') {
    return form(
      ['alertSourceMinutes', 'alertSummaryTime'],
      html`
        <h3>Alerts</h3>
        <${Field} label="Alert when a source has failed for" id="alert-source"
          error=${errAt(e, 'alertSourceMinutes')}>
          <${Timing} rec=${rec} k="alertSourceMinutes" />
          </${Field}>
          <${Field} label="Daily summary at" id="alert-summary-time" error=${errAt(
            e,
            'alertSummaryTime',
          )}>
            <${Input} type="time" value=${f.alertSummaryTime} onInput=${set('alertSummaryTime')} />
            </${Field}>
      `,
    );
  }
  if (section === 'passwords') {
    return form(
      ['passwordMinLength'],
      html`
        <h3>Passwords</h3>
        <${Field} label="Minimum length" error=${errAt(e, 'passwordMinLength')}>
          <${SpinInput} min=${8} max=${128}
            value=${f.passwordMinLength} onInput=${set(
              'passwordMinLength',
              true,
            )} />
          </${Field}>
      `,
    );
  }
  return form(
    ['importMaxMb', 'readStatements'],
    html`
      <h3>Imports</h3>
      <${Field} label="Largest file (MB)" error=${errAt(e, 'importMaxMb')}>
        <${SpinInput} min=${1} max=${100} step=${5} value=${f.importMaxMb}
          onInput=${set('importMaxMb', true)} />
        </${Field}>
        <${SwitchRow} label="Read statements" on=${f.readStatements}
          onChange=${(/** @type {boolean} */ x) => setF({ ...f, readStatements: x })} />
    `,
  );
}

function Prices() {
  const fmt = useFormats();
  const res = useApi('/price-sources', {}, ['prices']);
  const all = useApi('/settings');
  const v = /** @type {any} */ (res.data);
  const fd = useSettingsDraft(all.data, ['priceRefreshTime', 'watchlistQuoteMinutes']);
  const time = fd.rec;
  if (res.error || all.error) return html`<${Failed} error=${res.error || all.error} />`;
  if (!v || !time) return html`<${Loading} />`;
  // A switch or a Remove saves at once, as a draft of one change (S12.15).
  const change = async (/** @type {any} */ src, /** @type {any} */ body) => {
    try {
      await saveNow((d) => {
        const r = d.load(SrcRec, src);
        for (const [k, x] of Object.entries(body)) r.set(k, x);
      });
      res.reload();
    } catch (e) {
      toast(/** @type {any} */ (e).message);
    }
  };
  const remove = async (/** @type {any} */ src) => {
    const sure = await confirmAction({ title: `Remove ${src.label}?` });
    if (!sure) return;
    try {
      await saveNow((d) => d.remove(d.load(SrcRec, src)));
      toast(`${src.label} removed`);
      res.reload();
    } catch (e) {
      toast(/** @type {any} */ (e).message);
    }
  };
  return html`<div class="card"><h3>Price Sources <${CourierState} courier=${v.courier} /><span
    class="spacer"></span><button type="button" class="btn sm"
    onClick=${() =>
    openDialog(AddSource, { sources: v }).then((x) =>
      x && res.reload()
    )}><${Icon} name="plus" /> Add Source</button></h3>
    ${
    v.sources.length
      ? html`
        <${ListGrid} label="Price sources" name="price-sources" rows=${v.sources}
          rowKey=${(/** @type {any} */ src) => src.name} empty="No sources yet"
          columns=${sourceColumns(v.sources, fmt, change, remove, res.reload, v.courier)} />
      `
      : html`<${Empty}>No sources yet</${Empty}>`
  }${
    v.unknown.length || v.unknownElsewhere
      ? html`
        <h3 class="mt" data-help="unknown-symbols">Symbols No Source Knows</h3>
        ${v.unknown.length
          ? html`
            <${ListGrid} label="Symbols no price source knows" name="unknown-symbols"
              rows=${v.unknown} rowKey=${(/** @type {any} */ u) =>
                `${u.symbol}|${u.instrumentClass}`}
              empty="No symbols" columns=${unknownColumns(v.unknown, fmt)} />
          `
          : null}${v.unknownElsewhere
          ? v.unknown.length
            ? html`<p class="small dim">and ${v.unknownElsewhere} more in unshared accounts</p>`
            : html`<p class="small dim">${v.unknownElsewhere} in unshared accounts</p>`
          : null}
      `
      : null
  }
    <${DraftForm} f=${fd} class="draft-form mt" where="Settings › Prices"
      what="The refresh times" saved=${() => {
    toast('Saved');
    all.reload();
  }}><div style=${{ maxWidth: '360px' }}><${Field} label="Daily refresh at"
      error=${time.error('priceRefreshTime')}
      hint=${`${v.refreshZone} time.`}><${Input} type="time"
      value=${time.get('priceRefreshTime')} onInput=${(/** @type {string} */ x) =>
    time.set('priceRefreshTime', x)} /></${Field}><${Field} label="Watchlist quotes every"
      error=${time.error('watchlistQuoteMinutes')}><${Timing} rec=${time}
      k="watchlistQuoteMinutes" /></${Field}></div></${DraftForm}>
    <div class="toolbar"><button type="button" class="btn" onClick=${() =>
    api.post('/prices/refresh').then(
      () => toast('Refreshing prices: the header shows when it is done'),
      (e) => toast(e.message),
    )}><${Icon} name="refresh" /> Refresh Prices</button></div>
  </div>`;
}

/**
 * The price sources' columns (S4.2.3, S16.6), on the grid (S12.20, #932): never sorted, since
 * their order is the preference for each class. The Enabled switch and Remove save at once
 * (S12.15).
 * @param {any[]} rows @param {import('../kit/formats.js').Fmt} fmt
 * @param {(src: any, body: any) => void} change @param {(src: any) => void} remove
 * @param {() => void} reload @param {string} courier Courier's state, for the keys (S19.6.2)
 */
const sourceColumns = (rows, fmt, change, remove, reload, courier) => [
  {
    id: 'source',
    header: 'Source',
    width: 260,
    grow: true,
    filter: { kind: 'text', value: (/** @type {any} */ src) => src.label },
    cell: (/** @type {any} */ src) =>
      html`<div><b>${src.label}</b>${
        src.name === 'stub' ? html`${' '}<span class="pill bad">dev</span>` : null
      }<div class="small dim">${src.terms}</div></div>`,
  },
  {
    id: 'serves',
    header: 'Serves',
    width: 170,
    filter: {
      kind: 'tags',
      value: (/** @type {any} */ src) => src.classes,
      choices: () => choicesOf(rows, (src) => src.classes),
    },
    cell: (/** @type {any} */ src) =>
      html`<span class="small dim">${src.classes.join(', ')}</span>`,
  },
  {
    id: 'key',
    header: 'Key',
    width: 170,
    cell: (/** @type {any} */ src) =>
      html`<${KeyCell} src=${src} courier=${courier} fmt=${fmt} setKey=${() =>
        openDialog(SetKey, { src }).then((x) => x && reload())} />`,
  },
  {
    id: 'lastRun',
    header: 'Last Run',
    width: 200,
    cell: (/** @type {any} */ src) =>
      html`<span class="small dim">${src.lastRunAt ? ago(src.lastRunAt) : 'not yet'}${
        src.lastError
          ? html`<div style=${{ color: 'var(--deny)' }}>${said(src.lastError)}</div>`
          : null
      }</span>`,
  },
  {
    id: 'enabled',
    header: 'Enabled',
    width: 100,
    num: true,
    filter: { kind: 'bool', value: (/** @type {any} */ src) => src.enabled },
    cell: (/** @type {any} */ src) =>
      html`
        <${Switch} on=${src.enabled} label=${'Enabled: ' + src.label} help="enabled"
          id=${'enabled-' + src.name} onChange=${(/** @type {boolean} */ x) =>
            change(src, { enabled: x })} />
      `,
  },
  rowActions(1, (/** @type {any} */ src) => [{
    glyph: 'trash',
    tip: `Remove ${src.label}`,
    asks: true,
    cls: 'row-tool tone-deny',
    onClick: () => remove(src),
  }]),
];

/**
 * The symbols no price source knows (S4.2.2, S4.2.3), on the grid (S12.20, #932).
 * @param {any[]} rows @param {import('../kit/formats.js').Fmt} fmt
 */
const unknownColumns = (rows, fmt) => [
  {
    id: 'symbol',
    header: 'Symbol',
    width: 160,
    grow: true,
    sortable: true,
    value: (/** @type {any} */ u) => u.symbol,
    filter: { kind: 'text', value: (/** @type {any} */ u) => u.symbol },
    cell: (/** @type {any} */ u) => html`<b>${symbol(u.symbol)}</b>`,
  },
  {
    id: 'class',
    header: 'Class',
    width: 140,
    sortable: true,
    value: (/** @type {any} */ u) => u.instrumentClass,
    filter: {
      kind: 'choice',
      value: (/** @type {any} */ u) => u.instrumentClass,
      choices: () => choicesOf(rows, (u) => u.instrumentClass),
    },
    cell: (/** @type {any} */ u) => html`<span class="small dim">${u.instrumentClass}</span>`,
  },
  {
    id: 'since',
    header: 'Since',
    width: 200,
    sortable: true,
    value: (/** @type {any} */ u) => u.missedAt,
    cell: (/** @type {any} */ u) => html`<span class="small dim">${fmt.moment(u.missedAt)}</span>`,
  },
];

/** @param {{ close: (v?: any) => void, sources: any }} p */
function AddSource({ close, sources }) {
  useDialogGuide('dialog-add-source');
  const added = new Set(sources.sources.map((/** @type {any} */ s) => s.name));
  const options = sources.available.filter((/** @type {any} */ s) => !added.has(s.name));
  const [name, setName] = useState(options[0]?.name || '');
  const chosen = options.find((/** @type {any} */ s) => s.name === name);
  const save = useSubmit(async () => {
    close(await saveNow((d) => void d.add(SrcRec, { name })));
    toast(`${chosen.label} added${chosen.needsKey ? ': set its key to enable it' : ''}`);
  });
  return html`
    <${Dialog} title="Add Price Source" close=${close} onSubmit=${() => save.run().catch(() => {})}
      footer=${html`
        <button type="button" class="btn" data-cancel>Discard</button><button class="btn primary"
          disabled=${save.busy || !chosen}>Save</button>
      `}>
        ${options.length
          ? html`<${Field} label="Source"><${Select} value=${name} onChange=${setName}
      options=${
            options.map((
              /** @type {any} */ s,
            ) => [
              s.name,
              `${s.label} · ${s.classes.join(', ')} · ${s.needsKey ? 'free key' : 'no key'}`,
            ])
          } /></${Field}>
      ${
            chosen
              ? html`<p class="small dim">${chosen.terms}${
                chosen.termsChecked ? ` Terms checked ${date(chosen.termsChecked)}.` : ''
              }
        ${
                chosen.keyUrl
                  ? html`
                    ${' '}<a href=${chosen
                      .keyUrl} target="_blank" rel="noopener noreferrer">Get a free key</a>
                  `
                  : null
              }</p>`
              : null
          }`
          : html`<${Empty}>Every source this release ships is added</${Empty}>`}
        <${FormError} error=${save.error} />
      </${Dialog}>
  `;
}

/** Removing a copy asks for the recovery phrase as well as the password (S16.13). */
/** @param {{ close: (v?: any) => void, c: any }} p */
function RemoveCopy({ close, c }) {
  useDialogGuide('dialog-remove-copy');
  const [words, setWords] = useState('');
  const remove = useSubmit(async () => {
    close(
      await withReauth(() =>
        api.del(`/settings/keys/copies/${encodeURIComponent(c.name)}`, undefined, undefined, {
          phrase: words,
        })
      ),
    );
  });
  return html`
    <${Dialog} title=${`Remove ${c.name}`} close=${close} onSubmit=${() =>
      remove.run().catch(() => {})}
      footer=${html`
        <button type="button" class="btn" data-cancel>Cancel</button><button class="btn primary"
          disabled=${remove.busy}>Remove</button>
      `}>
      <${Field} label="Recovery phrase" error=${errAt(remove.error, 'phrase')}>
        <${Input} type="secret" value=${words} onInput=${setWords} autocomplete="off"
          autocorrect="off" autocapitalize="off" spellcheck=${false} required />
        </${Field}>
        <${Attention}>It cannot be put back.</${Attention}>
        <${FormError} error=${remove.error} shown=${['phrase']} />
        </${Dialog}>
  `;
}

/** Verify key (S15.6.5): a copy of the recovery phrase, checked against the keyring. */
/** @param {{ close: (v?: any) => void }} p */
function VerifyKey({ close }) {
  useDialogGuide('dialog-verify-key');
  const [words, setWords] = useState('');
  const check = useSubmit(async () => {
    close(await api.post('/settings/keys/verify', { phrase: words }));
  });
  return html`
    <${Dialog} title="Verify Key" close=${close} onSubmit=${() => check.run().catch(() => {})}
      footer=${html`
        <button type="button" class="btn" data-cancel>Cancel</button><button class="btn primary"
          disabled=${check.busy}>Verify</button>
      `}>
      <${Field} label="Recovery phrase" error=${errAt(check.error, 'phrase')}>
        <${Input} type="secret" value=${words} onInput=${setWords} autocomplete="off"
          autocorrect="off" autocapitalize="off" spellcheck=${false} required />
        </${Field}>
        <${FormError} error=${check.error} shown=${['phrase']} />
        </${Dialog}>
  `;
}

/** An admin's correction of a shipped tax-table figure for a year (S16.11). */
class FigureRec extends KeyedRecord {
  /** @override */
  static prefix = 'TaxFg';
  /** @override */
  static fields = FIELDS.FigureRecord;
}

/** An admin's correction of a bitcoin model's shipped figure, kept once (S16.19). */
class ModelFigureRec extends KeyedRecord {
  /** @override */
  static prefix = 'MdlFg';
  /** @override */
  static fields = FIELDS.ModelFigureRecord;
}

const MONTHS = [
  'January',
  'February',
  'March',
  'April',
  'May',
  'June',
  'July',
  'August',
  'September',
  'October',
  'November',
  'December',
];

/**
 * Shipped figures an admin corrects (S16.11, S16.19), each one value in a field of its own:
 * each correction is a record of the draft, typing a figure makes or changes one, and the
 * shipped value again removes it.
 * @param {{ rows: any[], Rec: any, base: object, deps: any[] }} p
 */
function useFigures({ rows, Rec, base, deps }) {
  const fd = useDraft(
    (draft) => {
      for (const r of rows) {
        if (!r.figureId) continue;
        draft.load(Rec, {
          id: r.figureId,
          version: r.version,
          ...base,
          key: r.key,
          value: r.value,
        });
      }
    },
    [...deps, JSON.stringify(rows.map((r) => r.version))],
  );
  const draft = fd.draft;
  const recOf = (/** @type {string} */ key) =>
    draft && /** @type {any[]} */ (draft.records).find((x) => x.get('key') === key);
  const read = (/** @type {string} */ text) => {
    const x = Number(String(text).replace(/[$,%\s]/g, ''));
    return String(text).trim() === '' || Number.isNaN(x)
      ? { error: msg.text('draft-number-unread') }
      : { value: { value: x } };
  };
  /** @param {any} r @param {string} text */
  const type = (r, text) => {
    // Typed only once the draft has drawn the fields.
    const d = /** @type {any} */ (draft);
    let rec = recOf(r.key);
    const x = read(text);
    if (x.value && x.value.value === r.shipped) {
      if (rec) d.remove(rec);
      return;
    }
    if (!rec) rec = d.add(Rec, { ...base, key: r.key, value: r.shipped });
    else if (rec.removed) d.unremove(rec);
    rec.inputAs('value', text, read);
  };
  /** A yes/no figure, switched: the shipped value again removes its correction. */
  const toggle = (/** @type {any} */ r, /** @type {boolean} */ on) => {
    const d = /** @type {any} */ (draft);
    let rec = recOf(r.key);
    if (on === r.shipped) {
      if (rec) d.remove(rec);
      return;
    }
    if (!rec) rec = d.add(Rec, { ...base, key: r.key, value: r.shipped });
    else if (rec.removed) d.unremove(rec);
    rec.set('value', on);
  };
  /** @param {any} r */
  const on = (r) => {
    const rec = recOf(r.key);
    return rec && !rec.removed ? rec.get('value') === true : r.shipped === true;
  };
  /** @param {any} r */
  const shown = (r) => {
    const rec = recOf(r.key);
    return rec && !rec.removed ? rec.typed('value') ?? String(rec.get('value')) : String(r.shipped);
  };
  return { fd, draft, recOf, type, shown, toggle, on };
}

/** Each yes/no figure's own guide heading (S16.11). */
const YESNO_HELP = /** @type {Record<string, string>} */ ({ rmdWaived: 'rmds-waived' });

/**
 * A table of figures, a row a figure: its label (marked when corrected, the shipped value in
 * its tooltip), its source under it, and its one field: a month picks a month, a yes/no is a
 * switch (S16.11).
 * @param {{ rows: any[], f: any, help: string, label?: (r: any) => string }} p
 */
function FigureTable({ rows, f, help, label = (r) => r.label }) {
  return html`
    <table class="t">
      <tbody>${rows.map((r) => {
        const error = f.recOf(r.key)?.error('value');
        return html`
          <tr>
            <td>${r.label}${r.corrected
              ? html`${' '}<span class="pill warn" title=${`Shipped: ${
                r.kind === 'yesno' ? (r.shipped ? 'yes' : 'no') : r.shipped
              }`}>corrected</span>`
              : null}${r.source ? html`<div class="small dim">${r.source}</div>` : null}</td>
            <td class="num">${r.kind === 'yesno'
              ? html`
                <${Switch} on=${f.on(r)} label=${label(r)} id=${r.key} help=${YESNO_HELP[r.key]}
                  onChange=${(/** @type {boolean} */ v) => f.toggle(r, v)} />
              `
              : r.kind === 'month'
              ? html`
                <${Select} style=${{ maxWidth: '200px' }} data-help=${help} id=${`f-${r.key}`}
                  aria-label=${label(r)} value=${f.shown(r)}
                  onChange=${(/** @type {string} */ v) => f.type(r, v)}
                  options=${MONTHS.map((m, i) => [String(i + 1), m])} />
              `
              : html`
                <input class="in num" style=${{ maxWidth: '200px' }} data-help=${help}
                  aria-label=${label(r)} value=${f.shown(r)}
                  onInput=${(/** @type {any} */ ev) => f.type(r, ev.currentTarget.value)} />
              `}${error ? html`<${Refusal} error=${error} />` : null}</td>
          </tr>
        `;
      })}</tbody>
    </table>
  `;
}

/**
 * Tax tables (S16.11): per year, the figures that ship with MoolaKata, each correctable if the
 * IRS changes it before an update; the shipped value again removes the correction.
 */
function TaxTables() {
  const [year, setYear] = useState(/** @type {number | null} */ (null));
  const res = useApi('/settings/tax-tables', year ? { year } : {});
  const v = /** @type {any} */ (res.data);
  const f = useFigures({
    rows: v?.rows || [],
    Rec: FigureRec,
    base: { year: v?.year },
    deps: [v?.year],
  });
  if (res.error) return html`<${Failed} error=${res.error} />`;
  if (!v || !f.draft) return html`<${Loading} />`;
  const groups = [...new Set(v.rows.map((/** @type {any} */ r) => r.group))];
  return html`
    <${DraftForm} f=${f.fd} class="card content-narrow" where="Settings › Tax Tables"
      what=${`The ${v.year} tables`} saved=${() => {
        toast('Saved');
        res.reload();
      }}>
      <h3>Tax Tables<span class="spacer"></span><${Select} style=${{ maxWidth: '100px' }}
        aria-label="Year" id="f-year" value=${String(v.year)} disabled=${f.draft.changed}
        title=${f.draft.changed ? 'Save or put back the changes first' : undefined}
        onChange=${(/** @type {string} */ y) => setYear(Number(y))}
        options=${v.years.map((/** @type {number} */ y) => [String(y), String(y)])} /></h3>
      ${groups.map((g) =>
        html`
          <h4 class="small dim mt">${g}</h4>
          <${FigureTable} f=${f} help="figure"
            rows=${v.rows.filter((/** @type {any} */ r) => r.group === g)} />
        `
      )}
    </${DraftForm}>
  `;
}

/**
 * Bitcoin models (S16.19): the published figures each model is drawn from, kept once, under
 * the model's name and source, corrected as the tax tables are.
 */
function BitcoinModels() {
  const res = useApi('/settings/bitcoin-models');
  const v = /** @type {any} */ (res.data);
  const f = useFigures({ rows: v?.rows || [], Rec: ModelFigureRec, base: {}, deps: [!!v] });
  if (res.error) return html`<${Failed} error=${res.error} />`;
  if (!v || !f.draft) return html`<${Loading} />`;
  return html`
    <${DraftForm} f=${f.fd} class="card content-narrow" where="Settings › Bitcoin Models"
      what="The bitcoin models' figures" saved=${() => {
        toast('Saved');
        res.reload();
      }}>
      <h3>Bitcoin Models</h3>
      ${v.models.map((/** @type {any} */ m) =>
        html`
          <h4 class="mt" style=${{ marginBottom: 0 }}>${m.name}</h4>
          <div class="small dim">${m.source}</div>
          <${FigureTable} f=${f} help="model-figure"
            label=${(/** @type {any} */ r) => `${m.name}: ${r.label}`}
            rows=${v.rows.filter((/** @type {any} */ r) => r.model === m.key)} />
        `
      )}
    </${DraftForm}>
  `;
}

/**
 * Past returns (S16.21): the yearly returns a projection draws whole past years from, read
 * only: each class with its series and years, the source and when they were taken, the classes
 * that ship none, and a grid of the returns by year.
 */
function PastReturns() {
  const res = useApi('/settings/past-returns');
  const v = /** @type {any} */ (res.data);
  if (res.error) return html`<${Failed} error=${res.error} />`;
  if (!v) return html`<${Loading} />`;
  const shipped = v.classes.filter((/** @type {any} */ c) => c.first != null);
  const none = v.classes.filter((/** @type {any} */ c) => c.first == null);
  const columns = [
    {
      id: 'year',
      header: 'Year',
      width: 90,
      sortable: true,
      value: (/** @type {any} */ r) => r.year,
      cell: (/** @type {any} */ r) => String(r.year),
    },
    ...shipped.map((/** @type {any} */ c) => ({
      id: c.assetClass,
      header: `${c.label} (%)`,
      width: 130,
      num: true,
      sortable: true,
      value: (/** @type {any} */ r) => asNumber(r.returns[c.assetClass]),
      cell: (/** @type {any} */ r) => String(r.returns[c.assetClass]),
    })),
  ];
  return html`
    <div class="card content-narrow">
      <h3>Past Returns</h3>
      <div data-help="past-series">${shipped.map((/** @type {any} */ c) =>
        html`
          <div class="list-item">
            <div
              class="grow">${c.label}<div class="small dim">${c.series} · ${c.first} to ${c
                .last}</div></div>
          </div>
        `
      )}</div>
      <p class="small dim">${shipped[0]?.source} · taken ${date(v.taken)}</p>
      ${none.length
        ? html`
          <p class="small dim"
            data-help="none-shipped">None shipped: ${none.map((
              /** @type {any} */ c,
            ) => c.label).join(', ')}</p>
        `
        : null}
      <${ListGrid} label="Past returns by year" name="past-returns" rows=${v.years}
        rowKey=${(/** @type {any} */ r) => String(r.year)} columns=${columns} />
    </div>
  `;
}

/** The reading queue (S9.8.7): its state, and Re-read all receipts. */
function ReadingQueue() {
  const res = useApi('/settings/documents', {}, ['document']);
  const q = /** @type {any} */ (res.data);
  const reread = useSubmit(async () => {
    await api.post('/settings/documents/reread');
    toast('Every receipt is queued to be read again');
    res.reload();
  });
  if (!q) return null;
  return html`
    <div class="card content-narrow mt">
      <h3>Reading</h3>
      ${q.fileSandbox === false
        ? html`
          <div data-help="file-sandbox">
            <${Attention} tone="info"
              icon=${html`<${Icon} name="info" />`}>Reading runs without its file sandbox on this
            host</${Attention}></div>
        `
        : null}
      <div class="list-item"><span class="grow">Waiting</span>${q.waiting + q.reading}</div>
      <div class="list-item"><span class="grow">Read</span>${q.read}</div>
      <div class="list-item"><span class="grow">Could not read</span>${q.failed}</div>
      <div class="list-item"><span class="grow">Last read</span>${q.lastRun
        ? ago(q.lastRun)
        : 'never'}</div>
      <${FormError} error=${reread.error} />
      <button type="button" class="btn" disabled=${reread.busy}
        onClick=${() => reread.run().catch(() => {})}>Re-read All Receipts</button>
    </div>
  `;
}

/** Email (S16.2): the SMTP server, its password sealed for Courier, a test, and the outbox. */
const EMAIL_KEYS = [
  'smtpHost',
  'smtpPort',
  'smtpSecurity',
  'smtpUsername',
  'smtpFrom',
  'mailDailyMost',
];

function EmailSection() {
  const fmt = useFormats();
  const res = useApi('/settings/email', {}, ['task']);
  const s = useApi('/settings');
  const courier = useApi('/settings/courier', {}, ['task']);
  const v = /** @type {any} */ (res.data);
  const values = /** @type {any} */ (s.data)?.values;
  // The password is a key of the draft too: sealed for Courier as the save goes, the box it
  // makes the value saved, never the password (S19.6.2).
  const fd = useSettingsDraft(s.data, [...EMAIL_KEYS, 'smtpPassword']);
  const rec = fd.rec;
  const [typed, setTyped] = useState('');
  const test = useSubmit(async () => {
    const r = await api.post('/settings/email/test');
    toast(`Test email sent to ${r.to}`);
  });
  if (res.error || s.error) return html`<${Failed} error=${res.error || s.error} />`;
  if (!v || !rec) return html`<${Loading} />`;
  const f = Object.fromEntries(EMAIL_KEYS.map((k) => [k, rec.get(k) ?? '']));
  // An empty box is no value, as the key was read.
  const set = (/** @type {string} */ k, num = false) => (/** @type {string} */ x) =>
    rec.set(k, num ? (x === '' ? '' : Number(x)) : x || null);
  const setPassword = (/** @type {string} */ x) => {
    setTyped(x);
    // Marks the draft changed; `seal` puts the box in its place as the save goes.
    x ? rec.set('smtpPassword', { box: '', host: '', sealedAt: '' }) : rec.revert('smtpPassword');
  };
  const cv = /** @type {any} */ (courier.data);
  const sealable = v.sealable && !!cv;
  // Sealed in this browser just before the save, for the host the save names (S19.6.2): only
  // the box is sent, which the server cannot open.
  const seal = async () => {
    if (!typed) return true;
    const host = String(rec.get('smtpHost') || '').trim().toLowerCase();
    try {
      rec.set('smtpPassword', await sealForCourier(cv || {}, 'smtpPassword', host, typed));
    } catch (e) {
      if (!(e instanceof CourierKeyUnsigned)) throw e;
      rec.refuse(
        'smtpPassword',
        msg.text('courier-key-unsigned'),
      );
      return false;
    }
    return true;
  };
  const pw = credentialState(
    v.password,
    values.smtpHost || null,
    (/** @type {any} */ t) => fmt.day(t),
  );
  const e = {
    errors: rec.errors.map((x) => (x.field === 'smtpPassword' ? { ...x, field: 'password' } : x)),
  };
  return html`
    <${DraftForm} f=${fd} class="card content-narrow" where="Settings › Email (SMTP)"
      what="These settings" before=${seal} saved=${() => {
        setTyped('');
        toast('Saved');
        res.reload();
        s.reload();
      }} extra=${() =>
        html`
          <button type="button" class="btn" disabled=${test.busy ||
            !values.smtpHost}
            onClick=${() => test.run().catch(() => {})}>Send Test Email</button>
        `}>
      <h3>Email (SMTP)</h3>
      ${values.smtpHost ? null : html`
        <${Attention} tone="info" icon=${html`<${Icon} name="info" />`}>Until a host is set,
          emails are kept in the outbox</${Attention}>
      `}
      <div class="row">
        <${Field} label="Host" id="smtp-host" error=${errAt(e, 'smtpHost')}>
          <${Input} value=${f.smtpHost} onInput=${set(
            'smtpHost',
          )} placeholder="ex: smtp.example.com" />
          </${Field}>
          <${Field} label="Port" id="smtp-port" error=${errAt(e, 'smtpPort')}>
            <${TypedInput} kind="count" value=${f.smtpPort} onInput=${set('smtpPort', true)} />
            </${Field}>
            </div>
            <${Field} label="Security" id="smtp-security" error=${errAt(e, 'smtpSecurity')}>
              <${Select} value=${f.smtpSecurity} onChange=${set('smtpSecurity')}
                options=${[['starttls', 'STARTTLS'], ['tls', 'TLS'], ['none', 'None']]} />
              </${Field}>
              <div class="row">
                <${Field} label="Username" id="smtp-username" error=${errAt(e, 'smtpUsername')}>
                  <${Input} value=${f.smtpUsername} onInput=${set(
                    'smtpUsername',
                  )} autocomplete="off" />
                  </${Field}>
                  <${Field} label="Password" id="smtp-password" error=${errAt(e, 'password')}>
                    <${Input} type="password" value=${typed} onInput=${setPassword}
                      autocomplete="new-password" disabled=${!sealable}
                      data-tip=${sealable
                        ? undefined
                        : 'Pair Courier and confirm it first (Settings › Courier).'}
                      placeholder=${v.password ? '••••••••' : ''} />
                    </${Field}>
                    <span style=${{ flex: 'none' }}><${StatePill}
                      tone=${pw.tone} why=${pw.why}>${pw.pill}</${StatePill}></span>
                    </div>
                    <${Field} label="From address" id="smtp-from" error=${errAt(e, 'smtpFrom')}>
        <${Input} value=${f.smtpFrom} onInput=${set('smtpFrom')} />
      </${Field}>
      <${Field} label="Most emails a day" id="mail-daily-most" error=${errAt(
        e,
        'mailDailyMost',
      )}>
        <${SpinInput} min=${1} max=${200} value=${f.mailDailyMost} onInput=${set(
          'mailDailyMost',
          true,
        )} />
      </${Field}>
      <${FormError} error=${test.error} />
    </${DraftForm}>
    ${values.smtpHost || v.outbox.length
      ? html`
        <div class="card content-narrow mt">
          <h3 data-help="outbox">Outbox</h3>
          <${ListGrid} label="Outbox" name="outbox" rows=${v.outbox}
            rowKey=${(/** @type {any} */ m) => m.id} empty="Nothing in the outbox"
            columns=${outboxColumns(fmt, plainSaid(v.courier), openKept)} />
        </div>
      `
      : null}
  `;
}

/**
 * A kept email opened (S16.2, S19.7.3.4), after the password again: as Courier wrote it, or its
 * kind, recipient and values until it has, for an admin to pass its link on.
 * @param {any} m
 */
async function openKept(m) {
  const out = await withReauth(() => api.get(`/settings/email/outbox/${m.id}`));
  openDialog(KeptEmailDialog, { m, text: out.text });
}

/** @param {{ close: (v?: any) => void, m: any, text: string }} p */
function KeptEmailDialog({ close, m, text }) {
  useDialogGuide('dialog-kept-email');
  return html`
    <${Dialog} title=${m.kind} close=${close}>
      <pre class="small" style=${{ whiteSpace: 'pre-wrap', wordBreak: 'break-all' }}>${text}</pre>
      </${Dialog}>
  `;
}

/**
 * The outbox's columns (S16.2): each email by its kind and recipient, when it was queued, and
 * its state, whose tooltip says its tries and next, when it was sent, why it failed, or, kept,
 * whether Courier wrote it; a kept one opens.
 * @param {any} fmt @param {string | null} away why emails wait for Courier now
 * @param {(m: any) => Promise<void>} open
 */
function outboxColumns(fmt, away, open) {
  const state = (/** @type {any} */ row) => {
    const m = { ...row, error: plainSaid(row.error) };
    if (m.state === 'kept') {
      const why = m.written
        ? 'Kept: no SMTP host is set. Courier wrote it, as it would go; open it to pass its link on.'
        : m.error
        ? `Kept: no SMTP host is set. ${m.error}. Open it to pass its link on.`
        : 'Kept: no SMTP host is set. Courier writes it once paired; open it to pass its link on.';
      return html`<${StatePill} tone="info" why=${why}>kept</${StatePill}>`;
    }
    if (m.state === 'sent') {
      return html`<${StatePill} tone="ok" why=${`The SMTP server took it ${fmt.moment(m.sentAt)}${
        m.reply ? `: ${m.reply}` : ''
      }.`}>sent</${StatePill}>`;
    }
    if (m.state === 'failed') {
      return html`<${StatePill} tone="bad" why=${`${m.error || 'Failed'}.`}>failed</${StatePill}>`;
    }
    if (away) {
      // *waiting for Courier* (S16.2): the pill says waiting, its tooltip for whom and why.
      return html`<${StatePill} tone="warn" why=${`Waiting for Courier: ${away}. It is sent once Courier answers, tried every five minutes until its time runs out.`}>waiting</${StatePill}>`;
    }
    const why = m.tries
      ? `Tried ${m.tries} ${m.tries === 1 ? 'time' : 'times'} · next at ${
        fmt.moment(m.nextAt)
      }: ${m.error}.`
      : 'Not sent yet: Courier sends it within a few minutes.';
    return html`<${StatePill} tone=${m.tries ? 'warn' : 'info'} why=${why}>waiting</${StatePill}>`;
  };
  return [
    {
      id: 'email',
      header: 'Email',
      width: 260,
      grow: true,
      sortable: true,
      value: (/** @type {any} */ m) => m.kind,
      filter: { kind: 'text', value: (/** @type {any} */ m) => `${m.kind} ${m.recipient}` },
      cell: (/** @type {any} */ m) =>
        html`<div>${m.kind}<div class="small dim">to ${m.recipient}</div></div>`,
    },
    {
      id: 'queued',
      header: 'Queued',
      width: 150,
      sortable: true,
      value: (/** @type {any} */ m) => m.queuedAt,
      cell: (/** @type {any} */ m) =>
        html`<span class="small dim">${fmt.moment(m.queuedAt)}</span>`,
    },
    {
      id: 'state',
      header: 'State',
      width: 170,
      filter: {
        kind: 'choice',
        choices: () => ['waiting', 'kept', 'sent', 'failed'].map((x) => ({ value: x, label: x })),
        value: (/** @type {any} */ m) => m.state,
      },
      cell: state,
    },
    // A kept email opens, after the password again (S16.2, S19.7.3.4); the rest have none.
    rowActions(1, (/** @type {any} */ m) => [
      m.state === 'kept'
        ? {
          glyph: 'eye',
          tip: 'Open',
          asks: true,
          onClick: () => open(m).catch((e) => toast(e.message)),
        }
        : null,
    ]),
  ];
}

const MEMPOOL = 'https://mempool.space/api';
const BLOCKSTREAM = 'https://blockstream.info/api';
const NODES = /** @type {[string, string][]} */ ([
  ['mempool', 'Public: mempool.space (Esplora)'],
  ['blockstream', 'Public: Blockstream (Esplora)'],
  ['esplora', 'Own node: mempool or Esplora'],
  ['electrum', 'Own node: Electrum server'],
  ['bitcoinNode', 'Own node: Bitcoin node (RPC)'],
  // Dev mode's made-up history, saved like any source (S17.7).
  ...(dev
    ? /** @type {[string, string][]} */ ([['stub', 'Dev mode: the stub (with --stubs)']])
    : []),
]);

const BITCOIN_KEYS = [
  'bitcoinSource',
  'bitcoinEsploraUrl',
  'bitcoinNodeHost',
  'bitcoinNodePort',
  'bitcoinNodeTls',
  'bitcoinRpcUser',
];

/** Settings › Bitcoin (S16.7, S1.6.2): where self-custody wallets are read, through Courier
 * (S19.7.2). */
function BitcoinSection() {
  const res = useApi('/settings/bitcoin', {}, ['task']);
  const s = useApi('/settings');
  // The node's password is Courier's: sealed here for it at Save, shown as Courier's view
  // says (S19.6.2).
  const courier = useApi('/settings/courier', {}, ['task']);
  const v = /** @type {any} */ (res.data);
  const fmt = useFormats();
  // The source is written by the first Save even at the suggested default: saving the section
  // is what turns wallet reading on (S16.7). The password is a key of the draft too: typed,
  // then sealed for the host the same save names, so the two change together, all or nothing.
  const fd = useSettingsDraft(s.data, [...BITCOIN_KEYS, 'bitcoinPassword'], {
    required: ['bitcoinSource'],
  });
  const rec = fd.rec;
  const [shown, setShown] = useState(/** @type {string | null} */ (null));
  // An own Esplora picked before its address is typed: the address alone can't say so, since
  // until then it is the public one's.
  const [ownEsplora, setOwnEsplora] = useState(false);
  const test = useSubmit(async () => {
    const r = await api.post('/settings/bitcoin/test');
    toast(r.answer);
    // An Electrum server's certificate, to confirm (S1.6.2.4).
    const m = /certificate SHA-256 ([0-9a-f]{64}) \(not trusted yet/.exec(r.answer);
    setShown(m ? m[1] : null);
  });
  const trust = useSubmit(async (/** @type {string} */ sha256) => {
    await api.post('/settings/bitcoin/certificate', { sha256 });
    setShown(null);
    toast('Certificate trusted');
    res.reload();
  });
  if (res.error || s.error) return html`<${Failed} error=${res.error || s.error} />`;
  if (!v || !rec) return html`<${Loading} />`;
  // The form's choices, read from the keys and put back into them.
  const url = rec.get('bitcoinEsploraUrl') || MEMPOOL;
  const source = rec.get('bitcoinSource');
  const f = {
    node: source !== 'esplora'
      ? source
      : ownEsplora || (url !== MEMPOOL && url !== BLOCKSTREAM)
      ? 'esplora'
      : url === MEMPOOL
      ? 'mempool'
      : 'blockstream',
    url: url === MEMPOOL || url === BLOCKSTREAM ? '' : url,
    host: rec.get('bitcoinNodeHost') || '',
    port: rec.get('bitcoinNodePort'),
    tls: rec.get('bitcoinNodeTls'),
    rpcUser: rec.get('bitcoinRpcUser') || '',
  };
  const setF = (/** @type {any} */ next) => {
    setOwnEsplora(next.node === 'esplora');
    const esplora = ['mempool', 'blockstream', 'esplora'].includes(next.node);
    rec.set('bitcoinSource', esplora ? 'esplora' : next.node);
    rec.set(
      'bitcoinEsploraUrl',
      next.node === 'mempool'
        ? MEMPOOL
        : next.node === 'blockstream'
        ? BLOCKSTREAM
        : next.node === 'esplora'
        ? next.url
        : rec.get('bitcoinEsploraUrl'),
    );
    rec.set('bitcoinNodeHost', next.host || null);
    rec.set('bitcoinNodePort', next.port);
    rec.set('bitcoinNodeTls', next.tls);
    rec.set('bitcoinRpcUser', next.rpcUser || null);
  };
  // The password as typed: a box once sealed, which the field no longer shows.
  const typed = rec.get('bitcoinPassword');
  const password = typeof typed === 'string' ? typed : '';
  const setPassword = (/** @type {string} */ x) =>
    x ? rec.set('bitcoinPassword', x) : rec.revert('bitcoinPassword');
  const cv = /** @type {any} */ (courier.data);
  const confirmed = cv?.state === 'paired' && !!cv?.confirmedAt && !!cv?.sealingKey;
  const cred = (cv?.credentials || []).find((/** @type {any} */ c) =>
    c.setting === 'bitcoinPassword'
  );
  const pw = credentialState(cred, f.host || null, (/** @type {any} */ t) => fmt.day(t));
  // Sealed in this browser just before the save, for the host the save names (S19.6.2): only
  // the box is sent, which the server cannot open.
  const seal = async () => {
    if (f.node !== 'bitcoinNode' || !password) return true;
    if (!confirmed) {
      rec.refuse(
        'bitcoinPassword',
        msg.text('courier-not-confirmed'),
      );
      return false;
    }
    const host = f.host.trim().toLowerCase();
    try {
      rec.set('bitcoinPassword', await sealForCourier(cv, 'bitcoinPassword', host, password));
    } catch (e) {
      if (!(e instanceof CourierKeyUnsigned)) throw e;
      rec.refuse(
        'bitcoinPassword',
        msg.text('courier-key-unsigned'),
      );
      return false;
    }
    return true;
  };
  const set = (/** @type {string} */ k, num = false) => (/** @type {any} */ x) =>
    setF({ ...f, [k]: num ? (x === '' ? '' : Number(x)) : x });
  const pick = (/** @type {string} */ node) =>
    setF({
      ...f,
      node,
      port: node === 'bitcoinNode' ? 8332 : node === 'electrum' ? 50002 : f.port,
      tls: node === 'bitcoinNode' ? false : node === 'electrum' ? true : f.tls,
    });
  const e = { errors: rec.errors };
  const own = ['electrum', 'bitcoinNode'].includes(f.node);
  return html`
    <${DraftForm} f=${fd} class="card content-narrow" where="Settings › Bitcoin"
      what="These settings" before=${() => {
        // An own Esplora's address has no default: left blank it would be read as the public
        // one's, so Save refuses it there.
        if (f.node !== 'esplora' || f.url.trim()) return seal();
        rec.refuse('bitcoinEsploraUrl', msg.text('esplora-url-required'));
        return false;
      }} saved=${() => {
        toast('Saved');
        res.reload();
        s.reload();
        courier.reload();
      }} extra=${() =>
        html`<button type="button" class="btn" disabled=${test.busy} onClick=${() =>
          test.run().catch(() => {})}>Test</button>`}>
      <h3>Bitcoin</h3>
      <${Field} label="Explorer or node" error=${errAt(e, 'bitcoinSource')}>
        <${Select} value=${f.node} onChange=${pick} options=${NODES} />
      </${Field}>
      ${f.node === 'esplora'
        ? html`
          <${Field} label="Esplora address" id="esplora-url" error=${errAt(
            e,
            'bitcoinEsploraUrl',
          )}>
            <${Input} value=${f.url} onInput=${set('url')}
              placeholder="ex: http://umbrel.local:3006/api" />
            </${Field}>
        `
        : null}
      ${own
        ? html`
          <div class="row">
            <${Field} label="Node address" id="node-host" error=${errAt(e, 'bitcoinNodeHost')}>
              <${Input} value=${f.host} onInput=${set('host')} placeholder="ex: 192.168.1.20" />
              </${Field}>
              <${Field} label="Node port" id="node-port" error=${errAt(e, 'bitcoinNodePort')}>
                <${TypedInput} kind="count" value=${f.port} onInput=${set('port', true)} />
                </${Field}>
                </div>
                <${SwitchRow} label="TLS" on=${f.tls} onChange=${set('tls')} />
        `
        : null}
      ${f.node === 'bitcoinNode'
        ? html`
          <${Field} label="RPC user" id="rpc-user" error=${errAt(e, 'bitcoinRpcUser')}>
            <${Input} value=${f.rpcUser} onInput=${set('rpcUser')} autocomplete="off" />
            </${Field}>
            <div class="row" data-help="node-password" style=${{ alignItems: 'center' }}>
              <${Field} label="Node password" id="node-password" error=${errAt(
                e,
                'bitcoinPassword',
              )}>
                <${Input} type="password" value=${password} onInput=${setPassword}
                  autocomplete="new-password" disabled=${!confirmed} data-tip=${confirmed
                    ? null
                    : 'Pair Courier and confirm it first (Settings › Courier).'} />
                </${Field}>
                <span style=${{ flex: 'none' }}><${StatePill} tone=${pw.tone} why=${pw.why}>${pw
                  .pill}</${StatePill}></span>
            </div>
        `
        : null}
      ${f.node === 'electrum' && f.tls
        ? html`<div class="list-item" data-help="certificate"><span class="grow">Certificate<div
            class="small dim mono" style=${{ wordBreak: 'break-all' }}>${
          v.certificate ? `SHA-256 ${v.certificate}` : 'Not trusted yet'
        }</div></span></div>
          ${
          v.certificateOffered || shown
            ? html`
              <div class="notice warn" role="alert">
                <${Icon} name="lock" />
                <div>${v
                    .certificateOffered
                  ? "The server's certificate changed: it is refused until you confirm the new one."
                  : 'The server presented this certificate. Confirm it only if it is your node.'}
                            <div class="small mono" style=${{ wordBreak: 'break-all' }}>SHA-256 ${v
                              .certificateOffered ||
                              shown}</div><button type="button" class="btn sm mt"
                            disabled=${trust.busy} onClick=${() =>
                              trust.run(v.certificateOffered || shown).catch(() => {})}>Trust This
                            Certificate</button></div>
              </div>
            `
            : null
        }`
        : null}
      ${s.data.records.bitcoinSource && !v.courier
        ? html`
          <div data-help="waiting-for-courier">
            <${Attention} icon=${html`<${Icon} name="alert" />`} actions=${html`
              <a class="txt" href="/ui/settings/courier">Settings › Courier</a>
            `}>Waiting for Courier</${Attention}></div>
        `
        : s.data.records.bitcoinSource
        ? html`
          <div data-help="checked">
            <${Attention} tone=${v.lastError ? 'bad' : 'info'}
              icon=${html`<${Icon} name=${v.lastError ? 'alert' : 'sync'} />`}>${v.wallets}${' '}
            wallet${v.wallets === 1 ? '' : 's'} · ${v.lastRun
              ? html`last checked ${ago(v.lastRun)}${v.lastError ? html`: ${v.lastError}` : ''}`
              : 'not checked yet'}</${Attention}></div>
        `
        : html`
          <div data-help="checked">
            <${Attention} icon=${html`<${Icon} name="alert" />`}>Not saved
            yet</${Attention}></div>
        `}
      <${FormError} error=${test.error} />
    </${DraftForm}>
  `;
}

/**
 * *Copies kept* (S16.12): the days of backups kept. Fewer than the backups there are deletes
 * some at the next backup, so it asks for the recovery phrase too, as Remove does (S16.13).
 * @param {{ close: (v?: any) => void, v: any }} p
 */
function CopiesKept({ close, v }) {
  useDialogGuide('dialog-copies-kept');
  const [n, setN] = useState(String(v.copies));
  const [words, setWords] = useState('');
  const days = new Set(v.backups.map((/** @type {any} */ b) => b.name.split('-')[1])).size;
  const fewer = Number(n) < v.copies && Number(n) < days;
  const save = useSubmit(async () => {
    close(
      await withReauth(() =>
        api.post('/settings/backups/copies', {
          copies: Number(n),
          ...(fewer ? { phrase: words } : {}),
        })
      ),
    );
  });
  return html`
    <${Dialog} title="Copies Kept" close=${close} onSubmit=${() => save.run().catch(() => {})}
      footer=${html`
        <button type="button" class="btn" data-cancel>Discard</button><button class="btn primary"
          disabled=${save.busy}>Save</button>
      `}>
      <${Field} label="Days of backups kept" error=${errAt(save.error, 'copies')}>
        <${SpinInput} min=${3} max=${365} value=${n} onInput=${setN} required />
        </${Field}>
      ${fewer
        ? html`
          <${Attention}>That is fewer than the ${days} days of backups kept: the next backup deletes
            some, which cannot be undone.</${Attention}>
          <${Field} label="Recovery phrase" error=${errAt(save.error, 'phrase')}>
            <${Input} type="secret" value=${words} onInput=${setWords} autocomplete="off"
              autocorrect="off" autocapitalize="off" spellcheck=${false} required />
            </${Field}>
        `
        : null}
      <${FormError} error=${save.error} shown=${['copies', 'phrase']} />
      </${Dialog}>
  `;
}

function Backups() {
  const fmt = useFormats();
  const res = useApi('/settings/backups', {}, ['task']);
  const s = useApi('/settings');
  const v = /** @type {any} */ (res.data);
  const fd = useSettingsDraft(s.data, ['backupTime']);
  const rec = fd.rec;
  if (res.error || s.error) return html`<${Failed} error=${res.error || s.error} />`;
  if (!v || !rec) return html`<${Loading} />`;
  return html`
    <${DraftForm} f=${fd} class="card content-narrow" where="Settings › Backups"
      what="These settings" saved=${() => {
        toast('Saved');
        s.reload();
        res.reload();
      }} extra=${() =>
        html`
          <button type="button" class="btn" disabled=${v.running}
            onClick=${() =>
              api.post('/settings/backups/run').then(() => {
                toast('Backing up now');
                res.reload(); // shows it running; the live stream says when it ends
              }, (e) => toast(e.message))}><${Icon} name="refresh" /> Backup Now</button>
        `}>
      <h3>Backups</h3>
      <div class="row">
        <${Field} label="Time of day" error=${rec.error('backupTime')}>
          <${Input} type="time" value=${rec.get('backupTime')} onInput=${(
            /** @type {string} */ x,
          ) => rec.set('backupTime', x)} />
          </${Field}>
          <div class="field" data-help="copies-kept"><label>Copies kept</label><div class="row"
            style=${{ alignItems: 'center' }}><span>${v.copies} days</span><button type="button"
            class="btn sm" onClick=${() =>
              openDialog(CopiesKept, { v }).then((r) => {
                if (r) {
                  toast('Saved');
                  res.reload();
                  s.reload();
                }
              }, (e) => toast(e.message))}>Change</button></div></div>
          </div>
          <${Attention} tone=${v.lastError ? 'bad' : 'info'} icon=${html`<${Icon} name=${
            v.lastError ? 'alert' : 'check'
          } />`}>${v.lastRun
            ? html`Last backup ${fmt.moment(v.lastRun)}${
              v.lastError ? html`: failed (${v.lastError})` : ': encrypted and verified'
            }`
            : 'No backup yet'}</${Attention}>
        <div class="list-item" data-help="directory"><span class="grow dim">Directory</span><code>${v
          .directory}</code></div>
        ${v.backups.length
          ? html`
            <div class="mt">
              <${ListGrid} label="Backups kept" name="backups" rows=${v.backups}
                rowKey=${(/** @type {any} */ b) => b.name} sort=${[{ id: 'made', desc: true }]}
                empty="No backups" columns=${backupColumns(fmt)} />
            </div>
          `
          : null}
    </${DraftForm}>
  `;
}

/** A size in MB: one decimal under 10 MB. @param {number} n */
const mb = (n) => (n / 1048576).toFixed(n < 1048576 * 10 ? 1 : 0) + ' MB';

/**
 * The backups kept (S16.12), newest first, on the grid (S12.20, #932).
 * @param {import('../kit/formats.js').Fmt} fmt
 */
const backupColumns = (fmt) => [
  {
    id: 'made',
    header: 'Made',
    width: 220,
    sortable: true,
    value: (/** @type {any} */ b) => b.made,
    cell: (/** @type {any} */ b) => fmt.moment(b.made),
  },
  {
    id: 'size',
    header: 'Size',
    width: 120,
    num: true,
    sortable: true,
    value: (/** @type {any} */ b) => asNumber(b.bytes),
    cell: (/** @type {any} */ b) => mb(b.bytes),
  },
  {
    id: 'masterKey',
    header: 'Master Key',
    width: 220,
    grow: true,
    filter: { kind: 'text', value: (/** @type {any} */ b) => b.masterKey || null },
    cell: (/** @type {any} */ b) => html`<code>${b.masterKey}</code>`,
  },
];

/** How a copy on the host opens (S15.7), in words. @param {string} opens */
function opensWith(opens) {
  return opens === 'current'
    ? 'opens with this phrase'
    : opens === 'phrase'
    ? 'opens with this phrase (an earlier data key)'
    : opens === 'previous'
    ? 'needs a previous phrase'
    : 'its keyring cannot be read';
}

/**
 * The copies on this host (S16.13, S15.7), on the grid (S12.20, #932): each with how it opens,
 * and Remove.
 * @param {import('../kit/formats.js').Fmt} fmt @param {(c: any) => Promise<void>} removeCopy
 */
const copyColumns = (fmt, removeCopy) => [
  {
    id: 'copy',
    header: 'Copy',
    width: 260,
    grow: true,
    sortable: true,
    value: (/** @type {any} */ c) => c.name,
    filter: { kind: 'text', value: (/** @type {any} */ c) => c.name },
    cell: (/** @type {any} */ c) =>
      html`<div><code>${c.name}</code><div class="small dim">${c.what}</div></div>`,
  },
  {
    id: 'made',
    header: 'Made',
    width: 200,
    sortable: true,
    value: (/** @type {any} */ c) => c.made,
    cell: (/** @type {any} */ c) => fmt.moment(c.made),
  },
  {
    id: 'size',
    header: 'Size',
    width: 100,
    num: true,
    sortable: true,
    value: (/** @type {any} */ c) => asNumber(c.bytes),
    cell: (/** @type {any} */ c) => `${(c.bytes / 1048576).toFixed(1)} MB`,
  },
  {
    id: 'opens',
    header: 'Opens',
    width: 260,
    filter: {
      kind: 'choice',
      value: (/** @type {any} */ c) => c.opens,
      choices: () =>
        ['current', 'phrase', 'previous', 'unknown'].map((x) => ({
          value: x,
          label: opensWith(x),
        })),
    },
    cell: (/** @type {any} */ c) =>
      html`<span class="small">${opensWith(c.opens)}${
        c.masterKey ? html`${' '}<code>${c.masterKey}</code>` : null
      }</span>`,
  },
  rowActions(1, (/** @type {any} */ c) => [{
    glyph: 'trash',
    tip: `Remove ${c.name}`,
    asks: true,
    cls: 'row-tool tone-deny',
    onClick: () => removeCopy(c).catch((e) => toast(e.message)),
  }]),
];

/** The server restarts for a re-encryption (S15.7.2): the locked screen waits for it. The
 * screen is loaded first, since the server stops answering for a moment. */
async function restartNow(/** @type {() => Promise<any>} */ ask) {
  await import('./locked.js');
  const out = await ask();
  disconnect();
  awaitRestart();
  return out;
}

/** Each copy on the host and what a re-encryption does with it (S15.7.2): re-encrypt by
 * default; one under an earlier phrase can only be left or deleted. */
/** @param {{ copies: any[], choices: Record<string, string>, set: (c: Record<string, string>) => void }} p */
function CopyChoices({ copies, choices, set }) {
  if (!copies.length) return null;
  return html`<div class="field" data-help="copies-at-re-encryption"><label>The copies on this host</label>
    ${
    copies.map((/** @type {any} */ c) =>
      html`
        <div class="list-item">
          <div class="grow"><code>${c.name}</code>
            <div class="small dim">${c.what} · ${opensWith(c.opens)}</div></div>
          <span
            style=${{ flex: 'none', width: '180px' }}><${Select} value=${choiceOf(
              c,
              choices,
            )} onChange=${(/** @type {string} */ x) => set({ ...choices, [c.name]: x })} options=${[
              ['reencrypt', 'Re-encrypt'],
              ['delete', 'Delete'],
              ['leave', 'Leave as it is'],
            ]} /></span>
        </div>
      `
    )
  }
    </div>`;
}

/** @param {any} c @param {Record<string, string>} choices */
const choiceOf = (c, choices) =>
  choices[c.name] ||
  (c.kind !== 'keyring' && (c.opens === 'current' || c.opens === 'phrase') ? 'reencrypt' : 'leave');

/** @param {any[]} copies @param {Record<string, string>} choices */
const chosen = (copies, choices) =>
  Object.fromEntries(copies.map((/** @type {any} */ c) => [c.name, choiceOf(c, choices)]));

/**
 * Rotate (S15.7.1): the current phrase, or a break-glass code from the host for a lost one
 * (S15.5.2), and each copy's choice; then the new phrase, shown once, and three of its words
 * typed back. The server then restarts and unlocks with the new phrase, re-encrypting first.
 * @param {{ close: (v?: any) => void, copies: any[] }} p
 */
function RotateKey({ close, copies }) {
  useDialogGuide('dialog-rotate');
  const [step, setStep] = useState('start'); // start, phrase, check
  const [lost, setLost] = useState(false);
  const [written, setWritten] = useState(false);
  const [current, setCurrent] = useState('');
  const [code, setCode] = useState('');
  const [choices, setChoices] = useState(/** @type {Record<string, string>} */ ({}));
  const [offer, setOffer] = useState(/** @type {any} */ (null));
  const [typed, setTyped] = useState(/** @type {Record<string, string>} */ ({}));
  const show = useSubmit(async () => {
    setOffer(await api.post('/settings/keys/rotate/phrase'));
    setTyped({});
    setWritten(false);
    setStep('phrase');
  });
  const rotate = useSubmit(async () => {
    close(
      await restartNow(() =>
        withReauth(() =>
          api.post('/settings/keys/rotate', {
            token: offer.token,
            words: typed,
            ...(lost ? { code } : { phrase: current }),
            copies: chosen(copies, choices),
          })
        )
      ),
    );
  });
  const back = /** @type {any} */ (rotate.error)?.code;
  if (step === 'start') {
    return html`
      <${Dialog} title="Rotate the Master Key" close=${close} onSubmit=${() =>
        show.run().catch(() => {})}
        footer=${html`
          <button type="button" class="btn" data-cancel>Cancel</button><button
            class="btn primary" disabled=${show.busy}>Show New Phrase</button>
        `}>
        ${lost
          ? html`
            <${Field} label="Break-glass code" error=${errAt(rotate.error, 'code')}>
              <${Input} value=${code} onInput=${setCode} autocomplete="off" autocapitalize="characters"
                spellcheck=${false} required />
              </${Field}>
          `
          : html`
            <${Field} label="Current recovery phrase" error=${errAt(rotate.error, 'phrase')}>
              <${Input} type="secret" value=${current} onInput=${setCurrent} autocomplete="off"
                autocorrect="off" autocapitalize="off" spellcheck=${false} required />
              </${Field}>
          `}
        <div class="notice mb" role="status" data-help="lost-phrase"><${Icon} name="info" /><div
        >Do you have the recovery phrase? <${Answers} yes="Yes, I have the recovery phrase"
          no="No, the phrase is lost" onYes=${() => setLost(false)} onNo=${() =>
            setLost(true)} /></div></div>
        <${CopyChoices} copies=${copies} choices=${choices} set=${setChoices} />
        <${FormError} error=${show.error} />
        </${Dialog}>
    `;
  }
  if (step === 'phrase') {
    return html`
      <${Dialog} title="The New Recovery Phrase" close=${close} onSubmit=${() =>
        written && setStep('check')}
        footer=${html`
          <${Action} type="submit" class="btn primary"
            why=${written ? null : KEPT_FIRST}>Continue</${Action}>
        `}>
        <${Attention}>They are shown here once.</${Attention}>
        <ol class="phrase" aria-label="The new recovery phrase">${offer.words.map((
          /** @type {string} */ w,
        ) => html`<li><b>${w}</b></li>`)}</ol>
        <div class="small dim">Fingerprint <code>${offer.fingerprint}</code> · ${offer
          .serverName} · ${date(offer.made)}</div>
        <div class="mt"><${Attention} icon=${html`<${Icon} name="alert" />`}>Keep the old phrase
          too, until every copy made under it is gone</${Attention}></div>
        <${Acknowledge} label="I have written down the 12 words" id="phrase-written"
          on=${written} onChange=${setWritten} />
        </${Dialog}>
    `;
  }
  return html`
    <${Dialog} title="Check What You Wrote" close=${close} onSubmit=${() =>
      rotate.run().catch(() => {})}
      footer=${html`
        <button type="button" class="btn" onClick=${() =>
          setStep(
            back === 'phrase-wrong' || back === 'code-wrong' ? 'start' : 'phrase',
          )}>Back</button><span
          class="spacer"></span><button type="button" class="btn" data-cancel>Cancel</button><button
          class="btn primary" disabled=${rotate.busy}>${rotate.busy
            ? 'Rotating…'
            : 'Rotate and Restart'}</button>
      `}>
      ${offer.check.map((/** @type {number} */ n) =>
        html`
          <${Field} label=${`Word ${n}`} id=${`rotate-word-${n}`}
            error=${errAt(rotate.error, `word${n}`)}>
            <${Input} value=${typed[n] || ''} onInput=${(/** @type {string} */ v) =>
              setTyped({ ...typed, [n]: v })} autocomplete="off" autocapitalize="none"
              autocorrect="off" spellcheck=${false} required />
            </${Field}>
        `
      )}
      <${FormError} error=${rotate.error} shown=${offer.check.map((/** @type {number} */ n) =>
        `word${n}`
      )} />
      </${Dialog}>
  `;
}

/** The rotation reminder's period (S16.13, S15.8.4): months, or never. */
function ReminderSetting() {
  const s = useApi('/settings');
  const fd = useSettingsDraft(s.data, ['keyReminderMonths']);
  const rec = fd.rec;
  if (!rec) return null;
  const months = Number(rec.get('keyReminderMonths'));
  const options = [0, 6, 12, 18, 24, 36, 48, 60];
  if (!options.includes(months)) options.push(months);
  return html`
    <${DraftForm} f=${fd} class="card mt" where="Settings › Key Storage" what="The reminder"
      saved=${() => {
        toast('Saved');
        s.reload();
      }}>
      <${Field} label="Remind admins to rotate after" id="rotation-reminder" help="rotation-reminder"
        error=${rec.error('keyReminderMonths')}>
        <${Select} value=${String(months)} onChange=${(/** @type {string} */ x) =>
          rec.set('keyReminderMonths', Number(x))} options=${options.sort((a, b) => a - b).map((
            m,
          ) => [String(m), m ? `${m} months` : 'Never'])} />
        </${Field}>
        </${DraftForm}>
  `;
}

/** The outcome of a re-encryption's copy, marked when the copy still opens with an old key
 * (S15.7.1.4). @param {string} o */
const leftUnder = (o) => o.startsWith('left');

function Keys() {
  const fmt = useFormats();
  const res = useApi('/settings/keys', {}, ['task']);
  const cps = useApi('/settings/keys/copies', {}, ['task']);
  const v = /** @type {any} */ (res.data);
  const copies = /** @type {any} */ (cps.data)?.copies || [];
  const [test, setTest] = useState(/** @type {any} */ (null));
  const [armed, setArmed] = useState(false);
  const verify = async () => {
    const r = await openDialog(VerifyKey);
    if (r) {
      toast(`These words open this server's key ${r.fingerprint}: recorded as checked`);
      res.reload();
    }
  };
  // The yearly alert opens Verify key itself (S12.11): /ui/settings/keys?verify.
  useEffect(() => {
    if (!new URLSearchParams(location.search).has('verify')) return;
    history.replaceState(null, '', location.pathname);
    verify().catch((e) => toast(e.message));
  }, []);
  const [choices, setChoices] = useState(/** @type {Record<string, string>} */ ({}));
  const reencrypt = useSubmit(async () => {
    await restartNow(() =>
      withReauth(() => api.post('/settings/keys/reencrypt', { copies: chosen(copies, choices) }))
    );
  });
  const rotate = () => openDialog(RotateKey, { copies }).catch((e) => toast(e.message));
  const removeCopy = async (/** @type {any} */ c) => {
    if (await openDialog(RemoveCopy, { c })) {
      toast(`${c.name} removed`);
      cps.reload();
      res.reload();
    }
  };
  const forget = async (/** @type {string} */ fp) => {
    const sure = await confirmAction({
      title: `Forget ${fp}?`,
      detail: 'A copy that needs it can no longer be opened here.',
    });
    if (!sure) return;
    await withReauth(() => api.del(`/settings/keys/previous/${encodeURIComponent(fp)}`));
    toast(`${fp} forgotten`);
    res.reload();
  };
  if (res.error) return html`<${Failed} error=${res.error} />`;
  if (!v) return html`<${Loading} />`;
  const confirmed = v.confirmations.find((/** @type {any} */ c) => c.matched);
  const needing = (/** @type {string} */ fp) =>
    copies.filter((/** @type {any} */ c) => c.masterKey === fp).length;
  const last = v.lastReencryption;
  const lastCopies = last ? Object.entries(last.copies) : [];
  return html`
    <div class="card"><h3>Key Storage<span class="spacer"></span>${test
      ? test.ok
        ? html`<span class="pill ok"><${Icon} name="lock" /> everything opens</span>`
        : html`<span class="pill bad">a problem</span>`
      : null}</h3>
        <div class="list-item"><span class="grow dim">Fingerprint</span><code>${v
          .fingerprint}</code></div>
        <div class="list-item"><span class="grow dim">Made</span>${fmt.day(v.created)} · ${v
          .ageDays} days old
          ${v.reminderMonths
            ? html`<span class="small dim"> · rotation reminder at ${v.reminderMonths} months</span>`
            : null}
          ${v.reminderDue
            ? html`
              ${' '}<${StatePill} tone="warn"
                why="Older than its rotation reminder.">rotation due</${StatePill}>
            `
            : null}</div>
        <div class="list-item"><span class="grow dim">Encrypted under it</span>the database (${(v
          .databaseBytes / 1048576).toFixed(1)} MB), ${v.documents} document file${v.documents === 1
          ? ''
          : 's'}, ${v.secrets} secret${v.secrets === 1 ? '' : 's'}</div>
        <div class="list-item"><span class="grow dim">Previous keys</span>${v.previous.length
          ? html`<span>${
            v.previous.map((/** @type {any} */ p) =>
              html`<div><code>${p.fingerprint}</code> <span class="small dim">· needed by ${
                needing(p.fingerprint)
              } ${needing(p.fingerprint) === 1 ? 'copy' : 'copies'} here${
                p.removableAfter ? `, and by the host's snapshots until it prunes them` : ''
              }</span>
            <button type="button" class="btn sm" onClick=${() =>
                forget(p.fingerprint).catch((e) => toast(e.message))}>Forget</button></div>`
            )
          }</span>`
          : html`<span class="dim">none</span>`}</div>
        <div class="list-item"><div class="grow"><span class="dim k">Copies on this host</span>
          ${copies.length
            ? html`
              <div class="mt">
                <${ListGrid} label="Copies on this host" name="host-copies" rows=${copies}
                  rowKey=${(/** @type {any} */ c) => c.name} empty="No copies"
                  columns=${copyColumns(fmt, removeCopy)} />
              </div>
            `
            : html`<span class="small dim"> none</span>`}
          <div class="small dim">${/** @type {any} */ (cps.data)?.note || ''}</div></div></div>
        <div class="list-item"><div class="grow">Recovery phrase<div class="small dim">${confirmed
          ? `Last confirmed ${
            confirmed.how === 'unlock'
              ? 'by the unlock'
              : confirmed.how === 'app'
              ? 'with Verify Key'
              : 'with moolakata keys verify'
          } on ${fmt.day(confirmed.at)}.`
          : 'Not confirmed since install.'}</div></div>
          ${confirmed
            ? html`<span class="pill ok"><${Icon} name="check" /> confirmed</span>`
            : html`<span class="pill warn">unchecked</span>`}<button type="button" class="btn sm" onClick=${() =>
            verify().catch((e) => toast(e.message))}>Verify Key</button></div>
        ${!confirmed || Date.now() - Date.parse(confirmed.at) > YEAR_MS
          ? html`<${Attention}>Without the recovery phrase, nothing here or in a backup opens.</${Attention}>`
          : null}
        ${last
          ? html`
            <div class="list-item" data-help="last-reencryption">
              <div class="grow"><span class="dim">Last re-encryption</span>
                      <div class="small">${fmt.day(last.finishedAt)}${last.why === 'rotation'
                        ? ', with a rotation'
                        : last.why === 'host'
                        ? ', on the host'
                        : ', from Settings'}${last.documentsSetAside.length ||
                          last.secretsSetAside.length
                        ? html`
                          ${''}: set aside ${last.documentsSetAside
                            .length} document files and left ${last
                            .secretsSetAside
                            .length} secrets that opened under neither key (the files are in <code
                          >documents-set-aside/</code> in the data directory)${''}
                        `
                        : ': everything opened'}.</div>
                      ${last.rotationUnfinished
                        ? html`
                          <div class="mt">
                            <${Attention} tone="bad"
                              icon=${html`<${Icon} name="alert" />`}>The rotation did not finish:
                            re-encrypted under <code>${last
                              .rotationUnfinished}</code></${Attention}></div>
                        `
                        : null}
                      ${lastCopies.length
                        ? html`<ul class="small" style=${{ margin: '4px 0 0' }}>${
                          lastCopies.map(([name, o]) =>
                            html`<li><code>${name}</code>: ${o}${
                              leftUnder(String(o))
                                ? html`
                                  ${' '}<${StatePill} tone="warn"
                                    why="A copy left under an old key still opens with the old phrase."
                                  >old key</${StatePill}>
                                `
                                : null
                            }</li>`
                          )
                        }</ul>`
                        : null}</div>
            </div>
          `
          : null}
        ${test
          ? html`<ul class="small">${
            test.checks.map((/** @type {any} */ c) =>
              html`<li>${c.ok ? '✓' : '✗'} <b>${c.name}</b>: ${c.detail}</li>`
            )
          }</ul>`
          : null}
        ${v.scheduled
          ? html`
            <div class="mt" data-help="scheduled">
              <${Attention} tone="info"
                icon=${html`<${Icon} name="refresh" />`}>A re-encryption${v.scheduled.why ===
                    'rotation'
                  ? ', brought by a rotation,'
                  : ''} waits for the restart</${Attention}>
            </div>
          `
          : null}${v.lastRestore &&
            (v.lastRestore.documentsUnopened.length || v.lastRestore.secretsUnopened.length ||
              v.lastRestore.documentsSetAside.length)
          ? html`
            <div class="mt" data-help="after-restore">
              <${Attention} tone="bad"
                icon=${html`<${Icon} name="alert" />`}>After the restore of${' '}
              <code>${v.lastRestore.source}</code>: ${v.lastRestore.documentsUnopened.length}${' '}
              documents' files do not open, ${v.lastRestore.secretsUnopened.length} secrets do not
              open, ${v.lastRestore.documentsSetAside.length} files set aside</${Attention}></div>
          `
          : null}
        <div class="toolbar mt"><button type="button" class="btn" onClick=${() =>
          api.post('/settings/keys/test').then(setTest)}>Test</button>
          ${armed || v.scheduled ? null : html`
            <button type="button" class="btn" onClick=${rotate}>Rotate</button>
            <button type="button" class="btn" onClick=${() =>
              setArmed(true)}>Re-encrypt Now</button>
          `}</div>
        ${armed
          ? html`
            <form class="mt" onSubmit=${(/** @type {Event} */ e) => {
              e.preventDefault();
              reencrypt.run().catch(() => {});
            }}>
              <${Attention}>The server restarts at once, locked.</${Attention}>
              <${CopyChoices} copies=${copies} choices=${choices} set=${setChoices} />
              <${FormError} error=${reencrypt.error} />
              <div
                class="toolbar"><button class="btn primary" disabled=${reencrypt
                  .busy}>Re-encrypt and Restart</button>
                        <button type="button" class="btn" onClick=${() =>
                          setArmed(false)}>Cancel</button></div>
            </form>
          `
          : null}
      </div>
    <${ReminderSetting} />
  `;
}

/** What the listener's own certificate means, as its pill's tooltip (S12.19.3). */
const SELF_SIGNED = 'Browsers warn about it, and its key sits in the data directory unencrypted.';

/** How the listener runs, read only, as `moolakata.toml` sets it (S13.3, S16.14). */
function ListenerRows() {
  const res = useApi('/settings/listener');
  const l = /** @type {import('../api/types.js').Listener | undefined} */ (res.data);
  if (res.error) return html`<${Failed} error=${res.error} />`;
  if (!l) return html`<${Loading} lines=${2} />`;
  const own = l.certificate === 'own';
  return html`
    <div
      class="list-item mt"><span class="grow dim">Listener</span><code>${l.mode} mode · port ${l
        .port}, in the container</code></div>
    ${l.mode === 'proxy'
      ? html`
        <div class="list-item"><span class="grow dim">Trusted proxies</span><code>${l.trustedProxies
          .join(', ') || 'none'}</code></div>
      `
      : html`
        <div class="list-item"><span class="grow dim">Certificate</span>${own
          ? html`its own, self-signed <${StatePill} tone="warn" why=${SELF_SIGNED}>for testing</${StatePill}>`
          : html`given in <code>moolakata.toml</code>`}</div>
      `}
  `;
}
