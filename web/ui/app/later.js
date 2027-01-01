// What the frame loads after its first paint (requirements S17.3.4): the kit's dialogs, menus,
// pickers and questions, and its fields, by import() at the first quiet moment once a screen has
// drawn, so they are usually there before their first use; a use that comes sooner loads them
// at once and waits for them.
import { signal } from '@preact/signals';
import { useEffect, useState } from 'preact/hooks';
import { html } from './html.js';
import { Icon } from '../kit/icon.js';
import { Skeleton } from '../kit/skeleton.js';

/**
 * A screen or a part whose module did not load (S17.3.4): the browser keeps a failed import()
 * for the page's life, so it says so in its place, and Reload loads the page again. Its words
 * are the table's, whose module is no part of the frame's first paint: almost always loaded by
 * then (every screen has it), else Reload stands alone.
 * @param {{ screen?: boolean }} p
 */
export function NotLoaded({ screen = false }) {
  const [words, setWords] = useState('');
  useEffect(() => {
    import('../kit/words.js').then(
      (msg) => setWords(msg.text('module-not-loaded', { what: screen ? 'screen' : 'part' })),
      () => {},
    );
  }, []);
  return html`
    <div class="notice bad" role="alert" data-code="module-not-loaded">
      <${Icon} name="alert" />
      <div class="grow">${words}</div>
      <button type="button" class="btn sm" onClick=${() => location.reload()}>Reload</button>
    </div>
  `;
}

/**
 * A screen's module, loaded by import() on its first visit (`lazy`'s loader): one that does not
 * load draws NotLoaded in the screen's place.
 * @param {() => Promise<any>} load
 */
export function screenModule(load) {
  return () => load().catch(() => ({ default: () => html`<${NotLoaded} screen />` }));
}

/**
 * @typedef {{ dialog: typeof import('../kit/dialog.js'), menu: typeof import('../kit/menu.js'),
 *   picker: typeof import('../kit/picker.js'), confirm: typeof import('../kit/confirm.js'),
 *   questions: typeof import('../kit/questions.js') }} Hosts
 */

/** @type {Promise<Hosts> | null} */
let loading = null;

/**
 * The kit's overlays (a dialog, a menu, a picker's list, the question asked before a
 * destructive action, a save's questions), loaded once. Each module says its host as it loads (kit/setup.js's
 * `hostsHere`), and the frame draws it from then on.
 */
export function loadHosts() {
  loading ??= Promise.all([
    import('../kit/dialog.js'),
    import('../kit/menu.js'),
    import('../kit/picker.js'),
    import('../kit/confirm.js'),
    import('../kit/questions.js'),
  ]).then(
    ([dialog, menu, picker, confirm, questions]) => ({
      dialog,
      menu,
      picker,
      confirm,
      questions,
    }),
    (e) => {
      // Kept failed by the browser for the page's life: the frame says so (`hostsFailed`).
      hostsFailed.value = true;
      throw e;
    },
  );
  return loading;
}

/** Whether the kit's overlays did not load: no dialog, menu or picker opens until a reload. */
export const hostsFailed = signal(false);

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
  whenIdle(() => {
    loadHosts().catch(() => {}); // said by the frame (`hostsFailed`)
    for (const load of more) load().catch(() => {});
  });
}

/**
 * A part's kind (`later`): as given, else a dialog's by its name, else a card.
 * @param {string} name @param {{ kind?: 'grid' | 'card' | 'dialog' | 'lines' | null }} o
 */
const kindOf = (name, o) =>
  o.kind === undefined ? (/Dialog$/.test(name) ? 'dialog' : 'card') : o.kind;

/** How many modules load ahead of their use just now (`later`). */
let preloading = 0;

/**
 * A component of another module, which a screen draws or opens only after its first paint (a
 * dialog, a tab's body, a form): its module loads by import() at a quiet moment once the screen
 * that names it has loaded, and at once if it is drawn sooner, drawing nothing until it is here
 * (S17.3.4). `openDialog(X, …)` and `<${X} … />` take it as they take the component itself.
 * One loaded ahead loads nothing ahead in turn: what it names (a dialog's own dialogs) is a use
 * further off, loaded at its use, so a screen's quiet moment never loads the whole app. While
 * its module loads it draws its kind's skeleton (`kind`: a grid, a card, a dialog's body, or
 * none for a part with no size of its own).
 * @param {() => Promise<any>} load the module, by import()
 * @param {string} name the component's export
 * @param {{ kind?: 'grid' | 'card' | 'dialog' | 'lines' | null }} [o]
 * @returns {any}
 */
export function later(load, name, o = {}) {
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
    const [failed, ready] = useState(/** @type {boolean | null} */ (null));
    // Drawn empty, it draws again once the module is here, even when a load ahead of its use
    // brings it between this draw and the effect.
    const drawn = !!got;
    useEffect(() => {
      if (!drawn) get().then(() => ready(false), () => ready(true));
    }, []);
    if (got) return html`<${got} ...${props} />`;
    // Its module did not load, and the browser keeps that for the page's life: said in its
    // place, a dialog's in a dialog's frame, which Close takes away.
    if (failed && kindOf(name, o) === 'dialog') {
      return html`
        <div class="scrim">
          <div class="dialog" role="dialog" aria-label="Not loaded">
            <${NotLoaded} />
            <footer><button type="button" class="btn" onClick=${() =>
              props.close?.()}>Close</button></footer>
          </div>
        </div>
      `;
    }
    if (failed) return html`<${NotLoaded} />`;
    // Its skeleton is the busy marker while its module loads (S17.3.4), so a page waiting to
    // settle (moolakata.dev.settled: the browser tests, S17.5.8, and the generated mockup's
    // crawl, S12.9) waits for what the module asks for once it is here; an import() is no fetch
    // it counts. A dialog's is in a dialog's frame; a part with no size of its own is marked
    // busy, drawing nothing.
    const kind = kindOf(name, o);
    return kind ? html`<${Skeleton} kind=${kind} />` : html`<span hidden aria-busy="true"></span>`;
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
