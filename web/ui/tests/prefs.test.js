/// <reference lib="deno.ns" />
// Reset State (S12.2.16): everything MoolaKata keeps in the browser (`mk-`), a tab's too, is
// forgotten, nothing else's, and the page starts again.
import { equal } from '../kit/tests/assert.js';

/** A browser's storage, as plain as it needs to be. */
class Kept {
  constructor(/** @type {Record<string, string>} */ start) {
    Object.assign(this, start);
  }
  /** @param {string} k */
  removeItem(k) {
    delete /** @type {any} */ (this)[k];
  }
}

Deno.test('Reset State forgets what MoolaKata keeps, here and in the tab, and starts again', async () => {
  const local = /** @type {any} */ (new Kept({
    'mk-grid-transactions': '{"sort":[]}',
    'mk-sidebar-collapsed': 'true',
    'their-own': 'kept',
  }));
  const tab = /** @type {any} */ (new Kept({ 'mk-tour': '{}', 'theirs-too': 'kept' }));
  const was = { local: globalThis.localStorage, tab: globalThis.sessionStorage };
  Object.defineProperty(globalThis, 'localStorage', { value: local, configurable: true });
  Object.defineProperty(globalThis, 'sessionStorage', { value: tab, configurable: true });
  try {
    const { startAgain } = await import('../store/prefs.js');
    let reloaded = 0;
    startAgain(() => reloaded++);
    equal(Object.keys(local).filter((k) => k.startsWith('mk-')), []);
    equal(local['their-own'], 'kept');
    equal(Object.keys(tab), ['theirs-too']);
    equal(reloaded, 1);
  } finally {
    Object.defineProperty(globalThis, 'localStorage', { value: was.local, configurable: true });
    Object.defineProperty(globalThis, 'sessionStorage', { value: was.tab, configurable: true });
  }
});
