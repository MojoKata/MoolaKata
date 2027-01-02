// A credential MoolaKata Courier keeps, as the Settings section that sets it shows it
// (requirements S19.6): whether it is set, for which host, when and by whom, and whether its box
// waits for Courier. Never its value: the server cannot open the box, and nothing sends a
// credential back.

import * as msg from '../kit/words.js';

/** Courier's refusals of a box (protocol §7), in the section's words. */
const REFUSED = /** @type {Record<string, string>} */ ({
  'box-unopened': 'it was sealed for another Courier',
  'credential-older': 'Courier holds a newer one',
  'credential-unnamed': 'it named no setting',
  'credential-unsealed': 'it was not a sealed box with when it was sealed',
  'credential-other': 'it was not the credential it was sent as',
  'price-key-invalid':
    'it was not a key as the source gives it, 8 to 200 characters with no spaces',
  'answer-invalid': 'its answer was not one Courier gives',
});

/**
 * The credential's state, as its pill: its word, its tone, and its tooltip saying the rest.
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
  if (host && cred.host !== host.trim().toLowerCase()) {
    return {
      pill: 'set elsewhere',
      tone: 'warn',
      why: msg.text('state.credential-set-elsewhere', { set: cred.host, host }),
    };
  }
  return {
    pill: 'set',
    tone: 'ok',
    why: msg.text('state.credential-set', { on: day(cred.setAt), by: cred.setBy, host: cred.host }),
  };
}
