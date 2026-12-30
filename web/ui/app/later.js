// What the frame loads after its first paint (requirements S17.3.4): the kit's dialogs, menus,
// pickers and question, and its fields, by import() at the first quiet moment once a screen has
// drawn, so they are usually there before their first use; a use that comes sooner loads them
// at once and waits for them.
import { signal } from '@preact/signals';
import { useEffect, useState } from 'preact/hooks';
import { html } from './html.js';

/**
 * The kit's hosts, once loaded: each draws what its module opens (a dialog, a menu, a picker's
 * list, the question asked before a destructive action).
 * @type {import('@preact/signals').Signal<null | {
 *   dialog: typeof import('../kit/dialog.js'), menu: typeof import('../kit/menu.js'),
 *   picker: typeof import('../kit/picker.js'), confirm: typeof import('../kit/confirm.js') }>}
 */
export const hosts = signal(null);

/** @type {Promise<NonNullable<typeof hosts.value>> | null} */
let loading = null;

/** The kit's hosts, loaded once: the frame draws them as soon as they are here. */
export function loadHosts() {
  loading ??= Promise.all([
    import('../kit/dialog.js'),
    import('../kit/menu.js'),
    import('../kit/picker.js'),
    import('../kit/confirm.js'),
  ]).then(([dialog, menu, picker, confirm]) => (hosts.value = { dialog, menu, picker, confirm }));
  return loading;
}

/**
 * The kit's `openMenu`, for a screen: the menus load after the first paint, so a press before
 * then waits for them, the menu placed by the element pressed.
 * @param {Event} e @param {any} items @param {any} [o]
 */
export function openMenu(e, items, o) {
  const at = /** @type {any} */ ({ currentTarget: e.currentTarget });
  return loadHosts().then(({ menu }) => menu.openMenu(at, items, o));
}

/** Whether nothing is loaded ahead of its use (`holdPreloads`). */
let held = false;

/**
 * Loads nothing ahead of its use: a linked household's window, whose page its source's release
 * draws, loads only the files that release carries (S11.10.1.1), never this server's own ahead
 * of time while it changes over.
 */
export function holdPreloads() {
  held = true;
}

/**
 * Runs `fn` at the browser's first quiet moment, or within two seconds whatever happens; never
 * while preloads are held.
 * @param {() => void} fn
 */
export function whenIdle(fn) {
  const run = () => held || fn();
  if ('requestIdleCallback' in globalThis) requestIdleCallback(run, { timeout: 2000 });
  else setTimeout(run, 200);
}

/**
 * What waits for a quiet moment after the first paint: the hosts, then the modules given (the
 * kit's fields, a screen's dialogs and forms), each by import().
 * @param {(() => Promise<any>)[]} [more]
 */
export function loadLater(more = []) {
  // A first press may open one sooner (a grid's column menu loads the kit's menus itself): the
  // hosts start loading with it, so what it opens is drawn.
  for (const type of ['pointerdown', 'keydown']) {
    addEventListener(type, () => held || loadHosts(), { once: true, capture: true });
  }
  whenIdle(() => {
    loadHosts();
    for (const load of more) load().catch(() => {});
  });
}

/** How many modules load ahead of their use just now (`later`). */
let preloading = 0;

/**
 * A component of another module, which a screen draws or opens only after its first paint (a
 * dialog, a tab's body, a form): its module loads by import() at a quiet moment once the screen
 * that names it has loaded, and at once if it is drawn sooner, drawing nothing until it is here
 * (S17.3.4). `openDialog(X, …)` and `<${X} … />` take it as they take the component itself.
 * One loaded ahead loads nothing ahead in turn: what it names (a dialog's own dialogs) is a use
 * further off, loaded at its use, so a screen's quiet moment never loads the whole app.
 * @param {() => Promise<any>} load the module, by import()
 * @param {string} name the component's export
 * @returns {any}
 */
export function later(load, name) {
  /** @type {any} */
  let got = null;
  /** @type {Promise<any> | null} */
  let loading = null;
  const get = () => (loading ??= load().then((m) => {
    got = m[name];
    return got;
  }));
  /** @param {any} props */
  function Later(props) {
    const [, ready] = useState(false);
    // Drawn empty, it draws again once the module is here, even when a load ahead of its use
    // brings it between this draw and the effect.
    const drawn = !!got;
    useEffect(() => {
      if (!drawn) get().then(() => ready(true));
    }, []);
    return got ? html`<${got} ...${props} />` : null;
  }
  Later.load = get;
  if (!preloading) {
    whenIdle(() => {
      preloading++;
      get().catch(() => {}).finally(() => preloading--);
    });
  }
  return Later;
}
