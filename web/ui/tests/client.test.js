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

// A password change ends this browser's session and sets a new one (S13.7.1): it goes once the
// requests in flight are answered, and one asked for meanwhile goes with the new cookie.
const tick = () => new Promise((r) => setTimeout(r, 0));

/** @param {(path: string) => { status: number, body?: any }} answer each path's answer */
function held(answer) {
  const jar = { cookie: 'old' };
  /** @type {string[]} */
  const log = [];
  /** @type {Record<string, () => void>} */
  const answers = {};
  globalThis.fetch = /** @type {any} */ ((/** @type {string} */ url) => {
    const path = url.slice('/ui/api'.length);
    log.push(`${path} sent (${jar.cookie})`);
    return new Promise((resolve) => {
      answers[path] = () => {
        const a = answer(path);
        if (path === '/profile/password' && a.status === 204) jar.cookie = 'new';
        log.push(`${path} answered`);
        const body = a.status === 204 ? null : JSON.stringify(a.body ?? {});
        resolve(new Response(body, { status: a.status }));
      };
    });
  });
  return { log, answers };
}

const CHANGE = { currentPassword: 'a', newPassword: 'b' };

Deno.test('a session swap waits for what is in flight and holds what is asked meanwhile', async () => {
  const { log, answers } = held(() => ({ status: 204 }));
  const before = api.get('/accounts');
  const change = api.post('/profile/password', CHANGE, { swap: true });
  const during = api.get('/budgets');
  await tick();
  equal(log, ['/accounts sent (old)'], 'the change waits for the read in flight');
  answers['/accounts']();
  await before;
  await tick();
  equal(log.at(-1), '/profile/password sent (old)');
  answers['/profile/password']();
  await change;
  await tick();
  answers['/budgets']();
  await during;
  equal(log, [
    '/accounts sent (old)',
    '/accounts answered',
    '/profile/password sent (old)',
    '/profile/password answered',
    '/budgets sent (new)',
    '/budgets answered',
  ]);
});

Deno.test('a swap refused, or one in flight that fails, holds nothing back', async () => {
  const { log, answers } = held((p) =>
    p === '/accounts' ? { status: 500 } : { status: 422, body: { code: 'invalid' } }
  );
  const before = api.get('/accounts').catch((e) => e.status);
  const change = api.post('/profile/password', CHANGE, { swap: true }).catch((e) => e.code);
  const during = api.get('/budgets').catch((e) => e.code);
  await tick();
  answers['/accounts']();
  equal(await before, 500);
  await tick();
  answers['/profile/password']();
  equal(await change, 'invalid');
  await tick();
  answers['/budgets']();
  equal(await during, 'invalid');
  equal(log.filter((l) => l.endsWith(')')), [
    '/accounts sent (old)',
    '/profile/password sent (old)',
    '/budgets sent (old)',
  ]);
});
