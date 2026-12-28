/// <reference lib="deno.ns" />
// Credentials sealed for MoolaKata Courier (requirements S19.6.2), through the one sealing module
// (app/sealed.js): a box opens with the sealing key for its setting alone and holds the host and
// time it was sealed with; the sealing key counts only when the confirmed Courier key signed it,
// under Courier's label; the time is written in whole seconds of UTC.
import {
  b64,
  COURIER,
  CourierKeyUnsigned,
  open,
  seal,
  sealedAtNow,
  sealForCourier,
  sealingKeyIsSigned,
  unb64,
} from '../app/sealed.js';
import { equal } from '../kit/tests/assert.js';

const SIGNED = new TextEncoder().encode('moolakata courier sealing key\0');

async function sealing() {
  const pair = /** @type {CryptoKeyPair} */ (await crypto.subtle.generateKey(
    { name: 'X25519' },
    true,
    ['deriveBits'],
  ));
  const pub = b64(new Uint8Array(await crypto.subtle.exportKey('raw', pair.publicKey)));
  return { pair, pub };
}

Deno.test('a box opens for its setting alone, holding its host and when it was sealed', async () => {
  const { pair, pub } = await sealing();
  const c = {
    setting: 'bitcoinPassword',
    host: 'node.lan',
    value: 'hunter2',
    sealedAt: '2026-12-27T21:00:00+00:00',
  };
  const box = await seal(JSON.stringify(c), pub, c.setting, COURIER);
  equal(JSON.parse(await open(box, pair.privateKey, 'bitcoinPassword', COURIER)), c);
  let refused = false;
  try {
    await open(box, pair.privateKey, 'smtpPassword', COURIER);
  } catch {
    refused = true;
  }
  equal(refused, true);
});

Deno.test("the sealing key counts only signed by the Courier key, under Courier's label", async () => {
  const { pub } = await sealing();
  const courier = /** @type {CryptoKeyPair} */ (await crypto.subtle.generateKey(
    { name: 'Ed25519' },
    true,
    ['sign', 'verify'],
  ));
  const courierPub = b64(new Uint8Array(await crypto.subtle.exportKey('raw', courier.publicKey)));
  const raw = unb64(pub);
  const message = new Uint8Array(SIGNED.length + raw.length);
  message.set(SIGNED, 0);
  message.set(raw, SIGNED.length);
  const sig = b64(new Uint8Array(await crypto.subtle.sign('Ed25519', courier.privateKey, message)));
  equal(await sealingKeyIsSigned(pub, courierPub, sig, COURIER), true);
  const { pub: other } = await sealing();
  equal(await sealingKeyIsSigned(other, courierPub, sig, COURIER), false);
  equal(await sealingKeyIsSigned(pub, 'AAAA', sig, COURIER), false);
  // The connector's label signs nothing for Courier.
  const connector = new TextEncoder().encode('moolakata connector sealing key\0');
  const theirs = new Uint8Array(connector.length + raw.length);
  theirs.set(connector, 0);
  theirs.set(raw, connector.length);
  const wrong = b64(
    new Uint8Array(await crypto.subtle.sign('Ed25519', courier.privateKey, theirs)),
  );
  equal(await sealingKeyIsSigned(pub, courierPub, wrong, COURIER), false);
  // Nor is anything sealed to it: the section says why.
  let refused = null;
  try {
    await sealForCourier(
      { courierKey: courierPub, sealingKey: pub, sealingSignature: wrong },
      'bitcoinPassword',
      'node.lan',
      'hunter2',
    );
  } catch (e) {
    refused = e;
  }
  equal(refused instanceof CourierKeyUnsigned, true);
});

Deno.test('a box is timed in whole seconds of UTC', () => {
  equal(sealedAtNow(Date.UTC(2026, 11, 27, 21, 0, 5, 731)), '2026-12-27T21:00:05+00:00');
});
