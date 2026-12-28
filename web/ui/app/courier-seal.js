// Credentials sealed for MoolaKata Courier (requirements S19.6.2, docs/courier-protocol.md §5.1):
// an X25519 sealed box made here, in the browser, with WebCrypto, that only Courier's sealing
// key opens. The server keeps the box as it is and hands it to Courier. Every section that sets
// a credential Courier keeps (Settings › Bitcoin's node password, Email's SMTP password, a price
// source's key) seals it with this.
//
//   box = ephemeral public key (32) ‖ nonce (12) ‖ AES-256-GCM ciphertext, base64url
//   key = HKDF-SHA256(X25519(ephemeral, sealing key), salt = the setting's name,
//                     info = "moolakata courier credential")
//   plaintext = {"setting", "host", "value", "sealedAt"}, as JSON
import { b64, unb64 } from './sealed.js';

const LABEL = 'moolakata courier credential';
const SIGNED = new TextEncoder().encode('moolakata courier sealing key\0');

/**
 * Whether the sealing key is the paired Courier's own: signed by the Courier key whose
 * fingerprint an admin confirmed (S19.5.2). Nothing is sealed to a key that is not.
 * @param {string} sealingKey base64url, X25519
 * @param {string} courierKey base64url, Ed25519
 * @param {string} signature base64url
 */
export async function courierSealingKeyIsSigned(sealingKey, courierKey, signature) {
  try {
    const key = await crypto.subtle.importKey(
      'raw',
      unb64(courierKey),
      { name: 'Ed25519' },
      false,
      [
        'verify',
      ],
    );
    const sealing = unb64(sealingKey);
    const message = new Uint8Array(SIGNED.length + sealing.length);
    message.set(SIGNED, 0);
    message.set(sealing, SIGNED.length);
    return await crypto.subtle.verify({ name: 'Ed25519' }, key, unb64(signature), message);
  } catch {
    return false;
  }
}

/**
 * When a box is sealed, as the server writes it back to Courier (whole seconds, UTC, `+00:00`),
 * so Courier finds the box's own time and the one it is sent with the same (protocol §5.2).
 * @param {number} [now] milliseconds since the epoch
 */
export function sealedAtNow(now = Date.now()) {
  return new Date(Math.floor(now / 1000) * 1000).toISOString().replace('.000Z', '+00:00');
}

/**
 * @param {ArrayBuffer} shared
 * @param {string} setting
 */
async function deriveKey(shared, setting) {
  const base = await crypto.subtle.importKey('raw', shared, 'HKDF', false, ['deriveKey']);
  return crypto.subtle.deriveKey(
    {
      name: 'HKDF',
      hash: 'SHA-256',
      salt: new TextEncoder().encode(setting),
      info: new TextEncoder().encode(LABEL),
    },
    base,
    { name: 'AES-GCM', length: 256 },
    false,
    ['encrypt', 'decrypt'],
  );
}

/**
 * Seal a credential for Courier: its setting, the one host it may be sent to, its value and
 * when it was sealed (S19.6.2, S19.6.3).
 * @param {{ setting: string, host: string, value: string, sealedAt: string }} c
 * @param {string} sealingKey Courier's X25519 public key, base64url
 * @returns {Promise<string>} the box, base64url
 */
export async function sealForCourier(c, sealingKey) {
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
  const key = await deriveKey(shared, c.setting);
  const nonce = crypto.getRandomValues(new Uint8Array(12));
  const plain = JSON.stringify({
    setting: c.setting,
    host: c.host,
    value: c.value,
    sealedAt: c.sealedAt,
  });
  const sealed = new Uint8Array(
    await crypto.subtle.encrypt(
      { name: 'AES-GCM', iv: nonce },
      key,
      new TextEncoder().encode(plain),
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
 * Open a box with the sealing private key: Courier's job, here for the tests.
 * @param {string} box
 * @param {CryptoKey} sealingPrivate
 * @param {string} setting
 */
export async function openForCourier(box, sealingPrivate, setting) {
  const raw = unb64(box);
  const pub = await crypto.subtle.importKey('raw', raw.slice(0, 32), { name: 'X25519' }, false, []);
  const shared = await crypto.subtle.deriveBits(
    { name: 'X25519', public: pub },
    sealingPrivate,
    256,
  );
  const key = await deriveKey(shared, setting);
  const plain = await crypto.subtle.decrypt(
    { name: 'AES-GCM', iv: raw.slice(32, 44) },
    key,
    raw.slice(44),
  );
  return JSON.parse(new TextDecoder().decode(plain));
}
