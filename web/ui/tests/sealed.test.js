/// <reference lib="deno.ns" />
// Credentials sealed in the browser (requirements S18.7.1, S19.6.2): a box opens with the
// sealing key for its Connection, or its setting, alone; the sealing key counts only when the
// paired service's key signed it; a browser without X25519 cannot seal. Courier's boxes are
// held to the same bytes as Courier's own code by a shared vector.
import {
  b64,
  canSeal,
  COURIER,
  open,
  seal,
  sealedAtNow,
  sealForCourier,
  sealingKeyIsSigned,
  unb64,
} from '../app/sealed.js';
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

/** A Courier: its Ed25519 key, and its sealing key signed by it as Courier signs it. */
async function courier(signedAs = COURIER.signed) {
  const { pair, pub } = await sealing();
  const key = /** @type {CryptoKeyPair} */ (await crypto.subtle.generateKey(
    { name: 'Ed25519' },
    true,
    ['sign', 'verify'],
  ));
  const label = new TextEncoder().encode(signedAs);
  const raw = unb64(pub);
  const message = new Uint8Array(label.length + raw.length);
  message.set(label, 0);
  message.set(raw, label.length);
  const signature = new Uint8Array(await crypto.subtle.sign('Ed25519', key.privateKey, message));
  return {
    pair,
    view: {
      courierKey: b64(new Uint8Array(await crypto.subtle.exportKey('raw', key.publicKey))),
      sealingKey: pub,
      sealingSignature: b64(signature),
    },
  };
}

Deno.test('a credential sealed for Courier holds its setting, host, value and time', async () => {
  const { pair, view } = await courier();
  const out = await sealForCourier(view, 'priceKey:tiingo', 'api.tiingo.com', 'k-123');
  equal(out.host, 'api.tiingo.com');
  equal(/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+00:00$/.test(out.sealedAt), true);
  const plain = JSON.parse(await open(out.box, pair.privateKey, 'priceKey:tiingo', COURIER));
  equal(plain, {
    setting: 'priceKey:tiingo',
    host: 'api.tiingo.com',
    value: 'k-123',
    sealedAt: out.sealedAt,
  });
  // Salted by its setting: it opens for no other, nor as a connector's box.
  for (const [salt, service] of [['priceKey:massive', COURIER], ['priceKey:tiingo', undefined]]) {
    let refused = false;
    try {
      await open(
        out.box,
        pair.privateKey,
        /** @type {string} */ (salt),
        /** @type {any} */ (service),
      );
    } catch {
      refused = true;
    }
    equal(refused, true);
  }
});

Deno.test('nothing is sealed for a Courier whose sealing key its own key did not sign', async () => {
  const { view } = await courier('moolakata connector sealing key\0');
  const { view: other } = await courier();
  for (
    const v of [
      view,
      { ...other, courierKey: view.courierKey },
      { ...other, sealingKey: null },
      { courierKey: null, sealingKey: null, sealingSignature: null },
    ]
  ) {
    let refused = '';
    try {
      await sealForCourier(v, 'priceKey:tiingo', 'api.tiingo.com', 'k-123');
    } catch (e) {
      refused = /** @type {Error} */ (e).message;
    }
    equal(refused.startsWith("Courier's sealing key is not signed"), true);
  }
});

Deno.test('a box is sealed at a whole second in UTC, as the server names it to Courier', () => {
  equal(sealedAtNow(Date.UTC(2026, 11, 28, 6, 55, 0, 999)), '2026-12-28T06:55:00+00:00');
  equal(sealedAtNow(Date.UTC(2026, 0, 1, 0, 0, 1)), '2026-01-01T00:00:01+00:00');
  equal(/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+00:00$/.test(sealedAtNow()), true);
});

// The shared test vector (courier/tests/test_prices_job.py): a fixed sealing key, and a box
// Courier's side sealed to it, which the browser's code opens as Courier's code does.
const VECTOR = {
  d: 'AQIDBAUGBwgJCgsMDQ4PEBESExQVFhcYGRobHB0eHyA',
  x: 'B6N8vBQgk8i3VdwbEOhstCY3StFqqFPtC9_AsrhtHHw',
  box:
    'IbDDSi2lNIULftTVvi9ww_tZlph0Zqc4ehB3Wfc-pEOQ8NDJAqpcFImGczkzdnvVa97ajs8eyxFRvPHqZCTUZJQmQJ_' +
    'jmogVywbhg5Y72sXn8XADMvv1UYND-P0SYVEPs4KbQflf6RLTqaCmAiqeFN3F5teVWAvaVx0ImSpBb3p3bK0VXLBOxp' +
    'P6RJdf_6zKiJLLa6HI7Ij-1T3BtkeUUADDtb6tCtj1WVzcok3jy8yXfsaCMZ0T',
};

Deno.test('a box Courier seals opens here as it opens in Courier', async () => {
  const sealingPrivate = await crypto.subtle.importKey(
    'jwk',
    { kty: 'OKP', crv: 'X25519', d: VECTOR.d, x: VECTOR.x },
    { name: 'X25519' },
    false,
    ['deriveBits'],
  );
  const plain = JSON.parse(await open(VECTOR.box, sealingPrivate, 'priceKey:tiingo', COURIER));
  equal(plain, {
    setting: 'priceKey:tiingo',
    host: 'api.tiingo.com',
    value: 'k-from-python',
    sealedAt: '2026-12-28T06:55:00+00:00',
  });
});
