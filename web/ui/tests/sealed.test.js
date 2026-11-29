/// <reference lib="deno.ns" />
// Credentials sealed for the connector (requirements S18.7.1): a box opens with the sealing
// key for its Connection alone; the sealing key counts only when the paired action key signed
// it; a browser without X25519 can't seal.
import { b64, canSeal, open, seal, sealingKeyIsSigned, unb64 } from '../app/sealed.js';
import { equal } from '../kit/tests/assert.js';

const SIGNED = new TextEncoder().encode('moolakata connector sealing key\0');

async function sealing() {
  const pair = /** @type {CryptoKeyPair} */ (await crypto.subtle.generateKey(
    { name: 'X25519' },
    true,
    ['deriveBits'],
  ));
  const pub = b64(new Uint8Array(await crypto.subtle.exportKey('raw', pair.publicKey)));
  return { pair, pub };
}

Deno.test('a box opens with its sealing key for its Connection, and for no other', async () => {
  const { pair, pub } = await sealing();
  const box = await seal('hunter2', pub, 'Conn_1');
  equal(await open(box, pair.privateKey, 'Conn_1'), 'hunter2');
  let refused = false;
  try {
    await open(box, pair.privateKey, 'Conn_2');
  } catch {
    refused = true;
  }
  equal(refused, true);
});

Deno.test('the sealing key counts only signed by the action key', async () => {
  const { pub } = await sealing();
  const action = /** @type {CryptoKeyPair} */ (await crypto.subtle.generateKey(
    { name: 'Ed25519' },
    true,
    ['sign', 'verify'],
  ));
  const actionPub = b64(new Uint8Array(await crypto.subtle.exportKey('raw', action.publicKey)));
  const sealingRaw = unb64(pub);
  const message = new Uint8Array(SIGNED.length + sealingRaw.length);
  message.set(SIGNED, 0);
  message.set(sealingRaw, SIGNED.length);
  const sig = b64(new Uint8Array(await crypto.subtle.sign('Ed25519', action.privateKey, message)));
  equal(await sealingKeyIsSigned(pub, actionPub, sig), true);
  const { pub: other } = await sealing();
  equal(await sealingKeyIsSigned(other, actionPub, sig), false);
  // An action key that isn't one at all is no signature either.
  equal(await sealingKeyIsSigned(pub, 'AAAA', sig), false);
});

Deno.test('base64url without padding reads back whatever its length', () => {
  for (const n of [0, 1, 2, 3, 4, 32]) {
    const bytes = Uint8Array.from({ length: n }, (_, i) => i * 7);
    equal([...unb64(b64(bytes))], [...bytes]);
  }
});

Deno.test('a browser without X25519 cannot seal', async () => {
  equal(await canSeal(), true);
  const subtle = crypto.subtle;
  const was = subtle.generateKey;
  /** @type {any} */ (subtle).generateKey = () => Promise.reject(new Error('NotSupportedError'));
  try {
    equal(await canSeal(), false);
  } finally {
    /** @type {any} */ (subtle).generateKey = was;
  }
});
