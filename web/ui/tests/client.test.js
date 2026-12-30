/// <reference lib="deno.ns" />
// A route outside the save that would move a filed year's gains (requirements S2.8.2): the
// client asks once, and sends the request again confirmed only if the person agrees.
import { api, CONFIRM_HEADER, readLinked, whenClosedYear } from '../api/client.js';
import { equal } from '../kit/tests/assert.js';

/** @param {{ status: number, body: any }[]} answers */
function serving(answers) {
  /** @type {{ headers: Record<string, string> }[]} */
  const sent = [];
  globalThis.fetch = /** @type {any} */ ((/** @type {string} */ _url, /** @type {any} */ init) => {
    sent.push({ headers: init.headers });
    const a = answers.shift() || { status: 500, body: {} };
    return Promise.resolve(new Response(JSON.stringify(a.body), { status: a.status }));
  });
  return sent;
}

const REFUSED = {
  status: 409,
  body: { code: 'closed-year', detail: 'This changes the realized gains of 2025…', years: [2025] },
};

Deno.test('a refusal for a filed year is asked, and sent again confirmed on yes', async () => {
  const sent = serving([REFUSED, { status: 200, body: { ok: true } }]);
  /** @type {any[]} */
  const asked = [];
  whenClosedYear((p) => {
    asked.push(p);
    return Promise.resolve(true);
  });
  const got = await api.post('/tax-books/TaxBk_1/accept', {});
  equal(got, { ok: true });
  equal(asked.map((p) => p.years), [[2025]]);
  equal(sent.map((s) => s.headers[CONFIRM_HEADER] || null), [null, 'closed-year']);
});

Deno.test('on no, nothing is sent again and the refusal stands', async () => {
  const sent = serving([REFUSED]);
  whenClosedYear(() => Promise.resolve(false));
  let code = null;
  try {
    await api.post('/tax-books/TaxBk_1/accept', {});
  } catch (e) {
    code = /** @type {any} */ (e).code;
  }
  equal(code, 'closed-year');
  equal(sent.length, 1);
});

// A linked household's window (S12.10): a screen's read is answered from the copy, and what the
// frame reads of this server's own (its badges, a new alert's toast, S12.11.4) is this server's.
Deno.test('in a linked window a screen reads the copy and the frame reads this server', async () => {
  /** @type {string[]} */
  const urls = [];
  globalThis.fetch = /** @type {any} */ ((/** @type {string} */ url) => {
    urls.push(url);
    return Promise.resolve(new Response('{}', { status: 200 }));
  });
  readLinked('Link_1');
  try {
    for (const p of ['/tax-books/TaxBk_1', '/alerts', '/badges', '/linked/Link_1/files']) {
      await api.get(p);
    }
    await api.post('/alerts/Alert_1/dismiss', {});
  } finally {
    readLinked(null);
  }
  equal(urls, [
    '/ui/api/linked/Link_1/doc?path=%2Ftax-books%2FTaxBk_1',
    '/ui/api/alerts',
    '/ui/api/badges',
    '/ui/api/linked/Link_1/files',
    '/ui/api/alerts/Alert_1/dismiss',
  ]);
});
