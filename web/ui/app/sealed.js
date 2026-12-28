// Credentials sealed in the browser (requirements S18.7.1 for the MoolaKata Connector, S19.6.2
// for MoolaKata Courier; docs/connector-protocol.md §4.3, docs/courier-protocol.md §5): an
// X25519 sealed box made here, with WebCrypto, that only the service's sealing key opens.
// MoolaKata keeps the box as it is.
//
//   box = ephemeral public key (32) ‖ nonce (12) ‖ AES-256-GCM ciphertext, base64url
//   key = HKDF-SHA256(X25519(ephemeral, sealing key), salt, info = the service's label)
//
// The connector's salt is the Connection's id; Courier's, the setting the credential is for.

/** Each service's labels: what its key signs of its sealing key, and the HKDF info. */
export const CONNECTOR = {
  signed: 'moolakata connector sealing key\0',
  label: 'moolakata connector credential',
};
export const COURIER = {
  signed: 'moolakata courier sealing key\0',
  label: 'moolakata courier credential',
};

/** @param {string} s */
export function unb64(s) {
  const pad = s.length % 4 ? '='.repeat(4 - (s.length % 4)) : '';
  const bin = atob(s.replace(/-/g, '+').replace(/_/g, '/') + pad);
  return Uint8Array.from(bin, (ch) => ch.charCodeAt(0));
}

/** @param {Uint8Array} b */
export function b64(b) {
  let bin = '';
  for (const x of b) bin += String.fromCharCode(x);
  return btoa(bin).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

/** Whether this browser can seal (X25519 in WebCrypto). */
export async function canSeal() {
  try {
    await crypto.subtle.generateKey({ name: 'X25519' }, false, ['deriveBits']);
    return true;
  } catch {
    return false;
  }
}

/**
 * Whether the sealing key is the paired service's own: signed by the key whose fingerprint an
 * admin confirmed (S18.4.5, S19.5.2). Nothing is sealed to a key that is not.
 * @param {string} sealingKey base64url
 * @param {string} signerKey base64url, Ed25519: the connector's action key, Courier's key
 * @param {string} signature base64url
 * @param {{ signed: string }} [service] CONNECTOR by default
 */
export async function sealingKeyIsSigned(sealingKey, signerKey, signature, service = CONNECTOR) {
  try {
    const key = await crypto.subtle.importKey(
      'raw',
      unb64(signerKey),
      { name: 'Ed25519' },
      false,
      [
        'verify',
      ],
    );
    const signed = new TextEncoder().encode(service.signed);
    const sealing = unb64(sealingKey);
    const message = new Uint8Array(signed.length + sealing.length);
    message.set(signed, 0);
    message.set(sealing, signed.length);
    return await crypto.subtle.verify({ name: 'Ed25519' }, key, unb64(signature), message);
  } catch {
    return false;
  }
}

/**
 * Seal `plaintext` to a service's sealing key.
 * @param {string} plaintext
 * @param {string} sealingKey the service's X25519 public key, base64url
 * @param {string} salt the Connection's id, or the setting it is for
 * @param {{ label: string }} [service] CONNECTOR by default
 * @returns {Promise<string>} the box, base64url
 */
export async function seal(plaintext, sealingKey, salt, service = CONNECTOR) {
  const recipient = await crypto.subtle.importKey(
    'raw',
    unb64(sealingKey),
    { name: 'X25519' },
    false,
    [],
  );
  const once = /** @type {CryptoKeyPair} */ (await crypto.subtle.generateKey(
    { name: 'X25519' },
    true,
    ['deriveBits'],
  ));
  const shared = await crypto.subtle.deriveBits(
    { name: 'X25519', public: recipient },
    once.privateKey,
    256,
  );
  const key = await deriveKey(shared, salt, service.label);
  const nonce = crypto.getRandomValues(new Uint8Array(12));
  const sealed = new Uint8Array(
    await crypto.subtle.encrypt(
      { name: 'AES-GCM', iv: nonce },
      key,
      new TextEncoder().encode(plaintext),
    ),
  );
  const pub = new Uint8Array(await crypto.subtle.exportKey('raw', once.publicKey));
  const box = new Uint8Array(32 + 12 + sealed.length);
  box.set(pub, 0);
  box.set(nonce, 32);
  box.set(sealed, 44);
  return b64(box);
}

/**
 * Open a box with the sealing private key: the service's job, here for the tests.
 * @param {string} box
 * @param {CryptoKey} sealingPrivate
 * @param {string} salt
 * @param {{ label: string }} [service] CONNECTOR by default
 */
export async function open(box, sealingPrivate, salt, service = CONNECTOR) {
  const raw = unb64(box);
  const pub = await crypto.subtle.importKey('raw', raw.slice(0, 32), { name: 'X25519' }, false, []);
  const shared = await crypto.subtle.deriveBits(
    { name: 'X25519', public: pub },
    sealingPrivate,
    256,
  );
  const key = await deriveKey(shared, salt, service.label);
  const plain = await crypto.subtle.decrypt(
    { name: 'AES-GCM', iv: raw.slice(32, 44) },
    key,
    raw.slice(44),
  );
  return new TextDecoder().decode(plain);
}

/**
 * @param {ArrayBuffer} shared
 * @param {string} salt
 * @param {string} label
 */
async function deriveKey(shared, salt, label) {
  const base = await crypto.subtle.importKey('raw', shared, 'HKDF', false, ['deriveKey']);
  return crypto.subtle.deriveKey(
    {
      name: 'HKDF',
      hash: 'SHA-256',
      salt: new TextEncoder().encode(salt),
      info: new TextEncoder().encode(label),
    },
    base,
    { name: 'AES-GCM', length: 256 },
    false,
    ['encrypt', 'decrypt'],
  );
}

/**
 * When a box for Courier is sealed, in whole seconds of UTC (`2026-12-28T06:55:00+00:00`):
 * Courier files a box only when the moment sealed in it is the one the server hands it over
 * with, compared as moments, whatever form each writes it in (courier-protocol.md §5.2).
 * @param {number} [now] milliseconds since the epoch
 */
export function sealedAtNow(now = Date.now()) {
  return new Date(Math.floor(now / 1000) * 1000).toISOString().replace('.000Z', '+00:00');
}

/** A Courier whose sealing key is not signed by the Courier key an admin confirmed. */
export class CourierKeyUnsigned extends Error {}

/**
 * A credential sealed for Courier (S19.6.2), once its sealing key is checked against the
 * Courier key an admin confirmed, with the setting it is for, the one host it may be sent to
 * and the time; the box and what names it, to send to the setting's route. The one way every
 * section that sets a credential of Courier's seals it: Settings › Prices, Bitcoin, Email.
 * @param {{ courierKey?: string | null, sealingKey?: string | null,
 *   sealingSignature?: string | null }} courier Settings › Courier's view
 * @param {string} setting
 * @param {string} host
 * @param {string} value
 * @returns {Promise<{ box: string, host: string, sealedAt: string }>}
 */
export async function sealForCourier(courier, setting, host, value) {
  const { courierKey, sealingKey, sealingSignature } = courier;
  if (
    !courierKey || !sealingKey || !sealingSignature ||
    !(await sealingKeyIsSigned(sealingKey, courierKey, sealingSignature, COURIER))
  ) {
    throw new CourierKeyUnsigned(
      "Courier's sealing key is not signed by the key an admin confirmed: pair Courier again.",
    );
  }
  const sealedAt = sealedAtNow();
  const plain = JSON.stringify({ setting, host, value, sealedAt });
  return { box: await seal(plain, sealingKey, setting, COURIER), host, sealedAt };
}
