/// <reference lib="deno.ns" />
// Credentials sealed for MoolaKata Courier (requirements S19.6.2, docs/courier-protocol.md §5):
// a box opens with Courier's sealing key for its setting alone, under Courier's label, and holds
// the setting, the host it is bound to (lower case), the value and when it was sealed; nothing
// is sealed to a key the confirmed Courier key did not sign.
import { LABEL, sealForCourier, SIGNED } from '../app/courier-sealed.js';
import { b64, open, unb64 } from '../app/sealed.js';
import { equal } from '../kit/tests/assert.js';

async function courier() {
  const sealing = /** @type {CryptoKeyPair} */ (await crypto.subtle.generateKey(
    { name: 'X25519' },
    true,
    ['deriveBits'],
  ));
  const signer = /** @type {CryptoKeyPair} */ (await crypto.subtle.generateKey(
    { name: 'Ed25519' },
    true,
    ['sign', 'verify'],
  ));
  const sealingKey = b64(new Uint8Array(await crypto.subtle.exportKey('raw', sealing.publicKey)));
  const courierKey = b64(new Uint8Array(await crypto.subtle.exportKey('raw', signer.publicKey)));
  const label = new TextEncoder().encode(SIGNED);
  const raw = unb64(sealingKey);
  const message = new Uint8Array(label.length + raw.length);
  message.set(label, 0);
  message.set(raw, label.length);
  const sig = new Uint8Array(await crypto.subtle.sign('Ed25519', signer.privateKey, message));
  return {
    view: { courierKey, sealingKey, sealingSignature: b64(sig) },
    sealing,
  };
}

Deno.test('a credential sealed for Courier opens for its setting and holds its host', async () => {
  const { view, sealing } = await courier();
  const out = await sealForCourier(view, 'smtpPassword', ' SMTP.Fastmail.com ', 'app password');
  equal(out.host, 'smtp.fastmail.com');
  equal(Number.isNaN(Date.parse(out.sealedAt)), false);
  const plain = JSON.parse(await open(out.box, sealing.privateKey, 'smtpPassword', LABEL));
  equal(plain, {
    setting: 'smtpPassword',
    host: 'smtp.fastmail.com',
    value: 'app password',
    sealedAt: out.sealedAt,
  });
  // Another setting's salt, or the connector's label, opens nothing.
  const connector = 'moolakata connector credential';
  for (const [salt, label] of [['bitcoinPassword', LABEL], ['smtpPassword', connector]]) {
    let refused = false;
    try {
      await open(out.box, sealing.privateKey, salt, label);
    } catch {
      refused = true;
    }
    equal(refused, true);
  }
});

Deno.test('nothing is sealed to a key the confirmed Courier did not sign', async () => {
  const { view } = await courier();
  const other = await courier();
  for (
    const bad of [
      { ...view, sealingKey: other.view.sealingKey },
      { ...view, sealingSignature: null },
      {},
    ]
  ) {
    let said = '';
    try {
      await sealForCourier(bad, 'smtpPassword', 'smtp.fastmail.com', 'x');
    } catch (e) {
      said = /** @type {Error} */ (e).message;
    }
    equal(said.startsWith("Not sealed: Courier's sealing key is not signed"), true);
  }
});
