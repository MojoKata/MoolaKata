/// <reference lib="deno.ns" />
// A password change ends the session every tab of the browser sends with (requirements
// S13.7.1): it goes once every tab's requests in flight are answered, and what any tab asks for
// meanwhile goes with the new cookie. Each tab here is a client of its own on one channel.
import * as a from '../api/client.js?tab=a';
import * as b from '../api/client.js?tab=b';
import { join } from '../api/tabs.js';
import { equal } from '../kit/tests/assert.js';

let n = 0;
/** A channel name of the test's own, so tests never hear each other. */
const named = () => `tabs-test-${++n}`;
/** Long enough for a channel's message to arrive and be answered. */
const settle = () => new Promise((r) => setTimeout(r, 20));

/** @param {(path: string) => { status: number, body?: any }} answer each path's answer */
function browser(answer = () => ({ status: 204 })) {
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
        const got = answer(path);
        if (path === '/profile/password' && got.status === 204) jar.cookie = 'new';
        log.push(`${path} answered`);
        const body = got.status === 204 ? null : JSON.stringify(got.body ?? {});
        resolve(new Response(body, { status: got.status }));
      };
    });
  });
  return { log, answers };
}

const change = (/** @type {typeof a} */ c) => () =>
  c.api.post('/profile/password', {}, { swap: true });

Deno.test('a tab alone: the change waits for what is in flight and holds what is asked', async () => {
  const { log, answers } = browser();
  const tab = join(a, null);
  const before = a.api.get('/accounts');
  const changed = tab.changing(change(a));
  const during = a.api.get('/budgets');
  await settle();
  equal(log, ['/accounts sent (old)'], 'the change waits for the read in flight');
  answers['/accounts']();
  await settle();
  answers['/profile/password']();
  await changed;
  await settle();
  answers['/budgets']();
  await Promise.all([before, during]);
  equal(log, [
    '/accounts sent (old)',
    '/accounts answered',
    '/profile/password sent (old)',
    '/profile/password answered',
    '/budgets sent (new)',
    '/budgets answered',
  ]);
});

Deno.test('a change refused holds nothing back', async () => {
  const { log, answers } = browser(() => ({ status: 422, body: { code: 'invalid' } }));
  const tab = join(a, null);
  const changed = tab.changing(change(a)).catch((e) => e.code);
  const during = a.api.get('/budgets').catch((e) => e.code);
  await settle();
  answers['/profile/password']();
  equal(await changed, 'invalid');
  await settle();
  answers['/budgets']();
  await during;
  equal(log.filter((l) => l.endsWith(')')), [
    '/profile/password sent (old)',
    '/budgets sent (old)',
  ]);
});

Deno.test("two tabs: the change waits for the other tab's request in flight", async () => {
  const { log, answers } = browser();
  const name = named();
  const [ca, cb] = [new BroadcastChannel(name), new BroadcastChannel(name)];
  equal(a.hold === b.hold, false, 'a client of its own in each tab');
  const ta = join(a, ca), tb = join(b, cb);
  try {
    await settle(); // each knows the other is here
    const inB = b.api.get('/b/accounts');
    const changed = ta.changing(change(a));
    await settle();
    equal(log, ['/b/accounts sent (old)'], "waiting for the other tab's answer");
    const duringB = b.api.get('/b/budgets');
    const duringA = a.api.get('/a/budgets');
    await settle();
    equal(log.length, 1, 'each tab holds what it is asked for');
    answers['/b/accounts']();
    await settle();
    equal(log.at(-1), '/profile/password sent (old)');
    answers['/profile/password']();
    await changed;
    await settle();
    answers['/b/budgets']();
    answers['/a/budgets']();
    await Promise.all([inB, duringA, duringB]);
    equal(log.filter((l) => l.endsWith(')')).sort(), [
      '/a/budgets sent (new)',
      '/b/accounts sent (old)',
      '/b/budgets sent (new)',
      '/profile/password sent (old)',
    ]);
  } finally {
    ta.close(), tb.close(), ca.close(), cb.close();
  }
});

Deno.test('a tab that never answers holds the change no longer than its wait', async () => {
  const { log, answers } = browser();
  const name = named();
  const [ca, frozen] = [new BroadcastChannel(name), new BroadcastChannel(name)];
  const ta = join(a, ca, { answerMs: 60 });
  try {
    frozen.postMessage({ kind: 'here', from: 'frozen' });
    await settle();
    const changed = ta.changing(change(a));
    await settle();
    equal(log, [], 'waiting for its answer');
    await new Promise((r) => setTimeout(r, 80));
    equal(log, ['/profile/password sent (old)'], 'its wait over');
    answers['/profile/password']();
    await changed;
  } finally {
    ta.close(), ca.close(), frozen.close();
  }
});

Deno.test('a hold ends when the changing tab goes, or after its longest wait', async () => {
  const { log, answers } = browser();
  const name = named();
  const [cb, other] = [new BroadcastChannel(name), new BroadcastChannel(name)];
  const tb = join(b, cb, { holdMs: 60 });
  try {
    other.postMessage({ kind: 'changing', from: 'gone', id: 'c1' });
    await settle();
    const first = b.api.get('/b/first');
    await settle();
    equal(log, [], 'held for the change');
    other.postMessage({ kind: 'bye', from: 'gone' });
    await settle();
    equal(log, ['/b/first sent (old)'], 'its tab went');
    answers['/b/first']();
    other.postMessage({ kind: 'changing', from: 'frozen', id: 'c2' });
    await settle();
    const second = b.api.get('/b/second');
    await new Promise((r) => setTimeout(r, 80));
    equal(log.at(-1), '/b/second sent (old)', 'its longest wait over');
    answers['/b/second']();
    await Promise.all([first, second]);
  } finally {
    tb.close(), cb.close(), other.close();
  }
});

Deno.test('a tab that goes mid-change holds it no longer', async () => {
  const { log, answers } = browser();
  const name = named();
  const [ca, other] = [new BroadcastChannel(name), new BroadcastChannel(name)];
  // Its wait far past the test's: only the other tab's going lets the change go.
  const ta = join(a, ca, { answerMs: 60_000 });
  try {
    other.postMessage({ kind: 'here', from: 'leaving' });
    await settle();
    const changed = ta.changing(change(a));
    await settle();
    equal(log, [], 'waiting for its answer');
    other.postMessage({ kind: 'bye', from: 'leaving' });
    await settle();
    equal(log, ['/profile/password sent (old)'], 'its tab went');
    answers['/profile/password']();
    await changed;
  } finally {
    ta.close(), ca.close(), other.close();
  }
});

Deno.test('a tab closed lets go of what it holds for another tab', async () => {
  const { log, answers } = browser();
  const name = named();
  const [cb, other] = [new BroadcastChannel(name), new BroadcastChannel(name)];
  const tb = join(b, cb);
  try {
    other.postMessage({ kind: 'changing', from: 'other', id: 'c1' });
    await settle();
    const asked = b.api.get('/b/asked');
    await settle();
    equal(log, [], 'held for the change');
    tb.close();
    await settle();
    equal(log, ['/b/asked sent (old)'], 'let go as it closed');
    answers['/b/asked']();
    await asked;
  } finally {
    cb.close(), other.close();
  }
});

Deno.test('a tab hears neither an empty message nor its own', () => {
  browser();
  const heard = { listener: /** @type {((e: any) => void) | null} */ (null) };
  /** @type {any[]} */
  const sent = [];
  // A channel that hands each tab back what it says, as no browser's does.
  const echo = /** @type {any} */ ({
    postMessage: (/** @type {any} */ m) => {
      sent.push(m);
      heard.listener?.({ data: m });
    },
    addEventListener: (/** @type {string} */ _, /** @type {any} */ f) => (heard.listener = f),
    removeEventListener: () => (heard.listener = null),
  });
  const ta = join(a, echo);
  try {
    heard.listener?.({ data: null });
    // Its own hello, heard back, says nothing more: no "here" to itself.
    equal(sent.map((m) => m.kind), ['hello']);
  } finally {
    ta.close();
  }
});
