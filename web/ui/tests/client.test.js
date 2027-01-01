/// <reference lib="deno.ns" />
// A route outside the save that would move a filed year's gains (requirements S2.8.2): the
// client asks once, and sends the request again confirmed only if the person agrees.
import {
  api,
  CONFIRM_HEADER,
  FILED_GAINS,
  hold,
  readLinked,
  whenClosedYear,
} from '../api/client.js';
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
  body: {
    code: 'confirmation-needed',
    years: [2025],
    confirm: [{ recordId: '', code: FILED_GAINS, text: 'Change the realized gains of 2025…? …' }],
  },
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
  equal(sent.map((s) => s.headers[CONFIRM_HEADER] || null), [null, FILED_GAINS]);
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
  equal(code, 'confirmation-needed');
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

// A hold for a session swap (S13.7.1, `api/tabs.js`): what is asked for meanwhile waits for its
// end, and its drain waits for what was already sent; the request it is for goes through it.
const tick = () => new Promise((r) => setTimeout(r, 0));

function served() {
  /** @type {string[]} */
  const log = [];
  /** @type {Record<string, () => void>} */
  const answers = {};
  globalThis.fetch = /** @type {any} */ ((/** @type {string} */ url) => {
    const path = url.slice('/ui/api'.length);
    log.push(`${path} sent`);
    return new Promise((resolve) => {
      answers[path] = () => {
        log.push(`${path} answered`);
        resolve(new Response('{}', { status: 200 }));
      };
    });
  });
  return { log, answers };
}

Deno.test('a hold keeps what is asked for until it ends, and drains what was sent', async () => {
  const { log, answers } = served();
  const before = api.get('/accounts');
  const h = hold();
  let drained = false;
  h.drained.then(() => (drained = true));
  const during = api.get('/budgets');
  const through = api.post('/profile/password', {}, { swap: true });
  await tick();
  equal(log, ['/accounts sent', '/profile/password sent'], 'held, but the swap itself');
  equal(drained, false);
  answers['/accounts']();
  await before;
  await tick();
  equal(drained, true, 'what was sent is answered');
  answers['/profile/password']();
  await through;
  h.resume();
  await tick();
  answers['/budgets']();
  await during;
  equal(log.at(-2), '/budgets sent');
});

Deno.test("a file's answer is a Blob", async () => {
  globalThis.fetch =
    /** @type {any} */ (() =>
      Promise.resolve(new Response(new Uint8Array([1, 2, 3]), { status: 200 })));
  const b = await api.blob('/documents/Doc_1/thumbnail');
  equal(b instanceof Blob ? b.size : null, 3);
});
