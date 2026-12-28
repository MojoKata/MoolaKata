// A price source as a draft adds, changes or removes it (requirements S4.2): Settings › Prices,
// and the welcome's step that turns on the sources needing no key (S12.14.1). A source's key is
// no part of its record: it is sealed in this browser for MoolaKata Courier, which fetches the
// source, and sent on its own (S19.6.2), so the server keeps only a box it cannot open.
import { useEffect, useState } from 'preact/hooks';
import { html } from '../app/html.js';
import { Record } from '../app/draft.js';
import { FIELDS } from '../api/fields.js';
import { api } from '../api/client.js';
import { useApi, useSubmit } from '../app/hooks.js';
import { canSeal, sealForCourier } from '../app/sealed.js';
import { Dialog } from '../kit/dialog.js';
import { errAt, Field, FormError, Input } from '../kit/fields.js';
import { Icon } from '../kit/icon.js';
import { Attention, StatePill } from '../kit/state.js';
import { toast } from '../kit/toast.js';
import { saveNow } from './draft-form.js';
import { useDialogGuide } from './help.js';
import { withReauth } from './reauth.js';

export class SrcRec extends Record {
  /** @override */
  static prefix = 'Src';
  /** @override */
  static fields = FIELDS.SourceRecord;
}

/**
 * Courier's state where Settings › Prices names it (S19.7.1, S19.10.3): nothing while it is
 * ready; with none paired, or one not confirmed, no source it fetches is asked.
 * @param {{ courier: string }} p
 */
export function CourierState({ courier }) {
  if (courier === 'ready') return null;
  const why = courier === 'none'
    ? 'Sources that call out are fetched by MoolaKata Courier, and none is paired: none of them is asked, and no key can be set. Pair one in Settings › Courier.'
    : 'Courier is paired and not confirmed yet: none of the sources it fetches is asked, and no key can be set, until an admin confirms it in Settings › Courier.';
  return html`
    <span
      data-help="no-courier"><${StatePill} tone="warn" why=${why}>${courier === 'none'
        ? 'no Courier'
        : 'unconfirmed'}</${StatePill}></span>
  `;
}

/** Why Courier did not take the last key sealed, by its code (courier-protocol.md §7). */
const REFUSED = {
  'box-unopened': 'Courier could not open it: it was sealed for another Courier. Set it again.',
  'credential-older': 'Courier holds a key sealed after this one.',
  'credential-invalid': 'Courier did not take it: set it again.',
};

/**
 * A source's key in Settings › Prices (S4.2.3, S19.6.2): none needed; set, with when, by whom
 * and the one host it is sealed for, in its tooltip; waiting for Courier to take it; refused by
 * Courier; or not set. Set Key is off, with why, until a Courier is confirmed.
 * @param {{ src: any, courier: string, fmt: import('../kit/formats.js').Fmt,
 *   setKey: () => void }} p
 */
export function KeyCell({ src, courier, fmt, setKey }) {
  if (!src.needsKey) return html`<span class="small dim">none needed</span>`;
  const k = src.key;
  const ready = courier === 'ready';
  const off = ready ? undefined : 'Pair and confirm Courier first: Settings › Courier.';
  const change = html`
    <button type="button" class="linklike small" disabled=${!ready}
      data-tip=${off} onClick=${setKey}>change</button>
  `;
  if (!k) {
    return html`<span class="small"><button type="button" class="btn sm" disabled=${!ready}
      data-tip=${off} onClick=${setKey}>Set Key</button></span>`;
  }
  const by = `${fmt.moment(k.sealedAt)} by ${k.sealedBy}`;
  if (k.waiting) {
    return html`<span class="small"><${StatePill} tone="info" why=${`Sealed ${by} for ${k.host} only: waiting for Courier to take it.`}>waiting</${StatePill}>
      ${change}</span>`;
  }
  const set = k.setAt
    ? `set ${fmt.moment(k.setAt)} by ${k.setBy || k.sealedBy} · sealed for ${k.host} only`
    : '';
  if (k.problem) {
    const why = /** @type {{ [code: string]: string }} */ (REFUSED)[k.problem] ||
      REFUSED['credential-invalid'];
    return html`<span class="small"><${StatePill} tone="bad" why=${
      set ? `${why} The key ${set} is still used.` : why
    }>refused</${StatePill}> ${change}</span>`;
  }
  return html`<span class="small"><span class="pill ok" tabindex="0" data-tip=${set}><${Icon}
    name="lock" /> set</span> ${change}</span>`;
}

/** The key as a source gives it (R3.11): what a paste carries around it is trimmed. */
export function keyProblem(/** @type {string} */ key) {
  const k = key.trim();
  if (!k) return 'This field is required.';
  if (k.length < 8 || k.length > 200 || /\s/.test(k)) {
    return 'Must be the key as the source gives it: 8 to 200 characters, with no spaces.';
  }
  return null;
}

/**
 * A source's key (S4.2.3, S19.6.2): typed, sealed here for MoolaKata Courier with the one host
 * it may be sent to, and sent with the password again; the source is turned on with it.
 * @param {{ close: (v?: any) => void, src: any }} p
 */
export function SetKey({ close, src }) {
  useDialogGuide('dialog-source-key');
  const courier = useApi('/settings/courier');
  const [key, setKey] = useState('');
  const [sealable, setSealable] = useState(/** @type {boolean | null} */ (null));
  useEffect(() => {
    canSeal().then(setSealable);
  }, []);
  const save = useSubmit(async () => {
    const problem = keyProblem(key);
    if (problem) {
      throw Object.assign(new Error(problem), {
        errors: [{ field: 'apiKey', code: 'key-invalid', message: problem }],
      });
    }
    const body = await sealForCourier(
      /** @type {any} */ (courier.data),
      src.keySetting,
      src.keyHost,
      key.trim(),
    );
    await withReauth(() =>
      api.post(`/settings/courier/credentials/${encodeURIComponent(src.keySetting)}`, body)
    );
    if (!src.enabled) {
      // A key turns the source on with it.
      await saveNow((d) => void d.load(SrcRec, src).set('enabled', true));
    }
    toast(`${src.label}'s key is sealed for Courier and the source is on`);
    close(true);
  });
  const e = save.error;
  return html`
    <${Dialog} title=${`${src.label}'s Key`} close=${close} onSubmit=${() =>
      save.run().catch(() => {})}
      footer=${html`
        <button type="button" class="btn" data-cancel>Discard</button><button class="btn primary"
          disabled=${save.busy || !courier.data || sealable === false}>Save</button>
      `}>
      ${sealable === false
        ? html`<${Attention} icon=${html`<${Icon} name="alert" />`}>This browser cannot seal a
          key: open Settings in a current browser.</${Attention}>`
        : null}
      <p class="small" data-help="key-sealed-for" style=${{ margin: '0 0 12px' }}>Sealed for <b
        class="mono">${src.keyHost}</b> only</p>
      <${Field} label="API key" error=${errAt(e, 'apiKey')}>
        <${Input} type="secret" value=${key} autocomplete="off" onInput=${setKey} />
      </${Field}>
      ${src.keyUrl
        ? html`
          <p class="small"><a href=${src.keyUrl} target="_blank" rel="noopener noreferrer"
            >Get a free key</a></p>
        `
        : null}
      <${FormError} error=${e} shown=${['apiKey']} />
    </${Dialog}>
  `;
}
