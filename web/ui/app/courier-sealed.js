// Credentials sealed for MoolaKata Courier (requirements S19.6.2, docs/courier-protocol.md §5),
// for every Settings section that sets one (the SMTP password, a price source's key, a Bitcoin
// node's password): the box is made here, in the browser, to Courier's sealing key once its
// signature by the Courier key an admin confirmed checks, and holds the setting, the host it is
// bound to, the value and when it was sealed. The server keeps the box, which it cannot open.
//
//   box = sealed.js's box, salt = the setting's name, info = "moolakata courier credential"
//   plaintext = {"setting", "host", "value", "sealedAt"}, JSON
import { seal, sealingKeyIsSigned } from './sealed.js';

const LABEL = 'moolakata courier credential';
const SIGNED = 'moolakata courier sealing key\0';

/**
 * A credential sealed for Courier, as a section's save or `POST
 * /settings/courier/credentials/{setting}` carries it: the box, the host it is bound to, and
 * when it was sealed, which names it.
 * @param {{ courierKey?: string | null, sealingKey?: string | null,
 *   sealingSignature?: string | null }} courier `GET /settings/courier`'s answer
 * @param {string} setting
 * @param {string} host
 * @param {string} value
 * @returns {Promise<{ box: string, host: string, sealedAt: string }>}
 */
export async function sealForCourier(courier, setting, host, value) {
  const { courierKey, sealingKey, sealingSignature } = courier;
  if (
    !courierKey || !sealingKey || !sealingSignature ||
    !(await sealingKeyIsSigned(sealingKey, courierKey, sealingSignature, SIGNED))
  ) {
    throw new Error(
      "Not sealed: Courier's sealing key is not signed by the Courier confirmed. Pair Courier again in Settings › Courier.",
    );
  }
  const bound = host.trim().toLowerCase();
  const sealedAt = new Date().toISOString();
  const plain = JSON.stringify({ setting, host: bound, value, sealedAt });
  return { box: await seal(plain, sealingKey, setting, LABEL), host: bound, sealedAt };
}

export { LABEL, SIGNED };
