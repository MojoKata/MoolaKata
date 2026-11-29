/// <reference lib="deno.ns" />
// A job the server runs (requirements S13.8.7) is asked after quickly at first, then each
// second, until it is done or failed; one that never ends says so once the wait is over.
import { api } from '../api/client.js';
import { finished } from '../api/jobs.js';
import { equal } from '../kit/tests/assert.js';

/**
 * Run `fn` with the API's get answering from `states` in turn (the last one again after), and
 * the timer firing at once, keeping each wait asked for.
 * @param {string[]} states @param {() => Promise<any>} fn
 */
async function asking(states, fn) {
  const get = api.get, timer = globalThis.setTimeout;
  /** @type {string[]} */
  const asked = [];
  /** @type {number[]} */
  const waits = [];
  api.get = (/** @type {string} */ path) => {
    asked.push(path);
    return Promise.resolve({ state: states[Math.min(asked.length, states.length) - 1] });
  };
  globalThis.setTimeout =
    /** @type {any} */ ((/** @type {() => void} */ f, /** @type {number} */ ms) => {
      waits.push(ms);
      f();
      return 0;
    });
  try {
    return { out: await fn(), asked, waits };
  } catch (e) {
    return { out: e, asked, waits };
  } finally {
    api.get = get;
    globalThis.setTimeout = timer;
  }
}

Deno.test('a job done at once is asked after once, with no wait', async () => {
  const r = await asking(['done'], () => finished('Job_1', 'late'));
  equal(r.out.state, 'done');
  equal(r.asked, ['/jobs/Job_1']);
  equal(r.waits, []);
});

Deno.test('a failed job ends the wait as a done one does', async () => {
  const r = await asking(['running', 'failed'], () => finished('Job_2', 'late'));
  equal(r.out.state, 'failed');
  equal(r.waits, [200]);
});

Deno.test('a slow job is asked after each 200 ms ten times, then each second', async () => {
  const states = [...Array(12).fill('running'), 'done'];
  const r = await asking(states, () => finished('Job_3', 'late'));
  equal(r.out.state, 'done');
  equal(r.waits, [...Array(10).fill(200), 1000, 1000]);
});

Deno.test('a job that never ends says so once the wait is over', async () => {
  const r = await asking(['running'], () => finished('Job_4', 'It carries on in the background.'));
  equal(r.out.message, 'It carries on in the background.');
  equal(r.asked.length, 600);
});
