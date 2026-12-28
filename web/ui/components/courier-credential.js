// A credential MoolaKata Courier keeps, in the Settings section that sets it (requirements
// S19.6): whether it is set, for which host, when and by whom, whether its box waits for
// Courier, and Set…, which seals a new one in this browser for Courier and that host alone.
// Never its value: the server cannot open the box, and nothing sends a credential back.
import { useState } from 'preact/hooks';
import { html } from '../app/html.js';
import { api } from '../api/client.js';
import { useSubmit } from '../app/hooks.js';
import { courierSealingKeyIsSigned, sealedAtNow, sealForCourier } from '../app/courier-seal.js';
import { useFormats } from '../kit/formats.js';
import { Dialog, openDialog } from '../kit/dialog.js';
import { errAt, Field, FormError, Input } from '../kit/fields.js';
import { toast } from '../kit/toast.js';
import { Action, StatePill } from '../kit/state.js';
import { useDialogGuide } from './help.js';
import { withReauth } from './reauth.js';

/** Courier's refusals of a box (protocol §7), in the section's words. */
const REFUSED = /** @type {Record<string, string>} */ ({
  'box-unopened': 'it was sealed for another Courier',
  'credential-older': 'Courier holds a newer one',
  'credential-invalid': 'it was not the credential it was sent as',
});

/**
 * The credential's state, as the section shows it beside its name: its one line, and the
 * pill's tooltip saying the rest.
 * @param {any} cred the credential as Settings › Courier lists it, or none
 * @param {string | null} host the host the section names now
 * @param {(t: any) => string} day
 */
export function credentialState(cred, host, day) {
  if (!cred) return { pill: 'not set', tone: '', why: 'Not set: Courier is given none.' };
  if (cred.waiting) {
    return {
      pill: 'waiting',
      tone: 'info',
      why: 'Waiting for Courier: it takes the box at its next check, within a minute.',
    };
  }
  if (cred.problem) {
    return {
      pill: 'refused',
      tone: 'bad',
      why: `Not taken by Courier: ${REFUSED[cred.problem] || cred.problem}. Set it again.`,
    };
  }
  if (host && cred.host !== host.toLowerCase()) {
    return {
      pill: 'set elsewhere',
      tone: 'warn',
      why: `Set for ${cred.host}: enter it again for ${host}.`,
    };
  }
  return {
    pill: 'set',
    tone: 'ok',
    why: `Set ${day(cred.setAt)} by ${cred.setBy}. Sealed for ${cred.host} only.`,
  };
}

/**
 * One credential's row: its label, its state, and Set… (S19.6.2).
 * @param {{ setting: string, label: string, noun: string, courier: any, host: string | null,
 *   saved: boolean, reload: () => void, help?: string }} p
 *   `courier`, Settings › Courier's view; `host`, the host the section has saved; `saved`,
 *   whether that host is the one in the section's draft, so a box is sealed for a saved one.
 */
export function CourierCredential({ setting, label, noun, courier, host, saved, reload, help }) {
  const fmt = useFormats();
  const cred = (courier?.credentials || []).find((/** @type {any} */ c) => c.setting === setting);
  const st = credentialState(cred, host, (t) => fmt.day(t));
  const confirmed = courier?.state === 'paired' && !!courier?.confirmedAt && !!courier?.sealingKey;
  const why = !confirmed
    ? 'Pair Courier and confirm it first (Settings › Courier).'
    : !host
    ? 'Name the host first.'
    : !saved
    ? 'Save the new host first: the credential is sealed for it alone.'
    : null;
  return html`
    <div class="list-item" data-help=${help || null}>
      <span class="grow">${label}</span><${StatePill} tone=${st.tone} why=${st.why}>${st
        .pill}</${StatePill}>
      <${Action} class="btn sm" why=${why} onClick=${() =>
        openDialog(CourierCredentialDialog, { setting, label, noun, courier, host }).then((
          done,
        ) => done && reload())}>Set ${noun}…</${Action}>
    </div>
  `;
}

/**
 * Set a credential for Courier: typed here, sealed in this browser to Courier's sealing key,
 * with the host it is for, and sent as a box the server cannot open (S19.6.2). The password
 * again (S13.7.2).
 * @param {{ close: (v?: any) => void, setting: string, label: string, noun: string,
 *   courier: any, host: string }} p
 */
export function CourierCredentialDialog({ close, setting, label, noun, courier, host }) {
  useDialogGuide('dialog-courier-credential');
  const [value, setValue] = useState('');
  const save = useSubmit(async () => {
    if (!value) {
      throw Object.assign(new Error('This field is required.'), {
        errors: [{ field: 'value', code: 'required', message: 'This field is required.' }],
      });
    }
    const ok = await courierSealingKeyIsSigned(
      courier.sealingKey,
      courier.courierKey,
      courier.sealingSignature,
    );
    if (!ok) {
      throw new Error(
        "Courier's sealing key is not signed by the key an admin confirmed: nothing was sent. Pair Courier again.",
      );
    }
    const sealedAt = sealedAtNow();
    const box = await sealForCourier({ setting, host, value, sealedAt }, courier.sealingKey);
    await withReauth(() =>
      api.post(`/settings/courier/credentials/${setting}`, { box, host, sealedAt })
    );
    toast(`${label}: sealed for Courier`);
    close(true);
  });
  const e = save.error;
  return html`
    <${Dialog} title=${`Set ${noun}`} close=${() => close(false)}
      onSubmit=${() => save.run().catch(() => {})} changed=${() => !!value}
      note=${`Sealed for ${host} only, with Courier's key ${courier.fingerprint}.`}
      footer=${html`
        <button type="button" class="btn" data-cancel>Discard</button><button
          class="btn primary" disabled=${save.busy}>Seal and Send</button>
      `}>
      <${Field} label=${label} id="credential-value" error=${errAt(e, 'value')}>
        <${Input} type="password" value=${value} onInput=${setValue} autocomplete="new-password"
          autofocus />
        </${Field}>
        <${FormError} error=${e} shown=${['value']} />
        </${Dialog}>
  `;
}
