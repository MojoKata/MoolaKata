// What the ui-kit is told of the app (S17.3.10.1), in a module of its own: the app says it once,
// at its start, before the fields and the dialogs are loaded, which wait for a first use or a
// quiet moment after the first paint (S17.3.4).
import { createContext } from 'preact';
import { signal } from '@preact/signals';

/**
 * What the app has said: where dialogs sit (`placeDialogs`): the part of the page kept in
 * reach beside them, its width, what they mask, and what else holds changes not saved; and a
 * chosen record's page, for a list's read link (`linkRecords`, S12.18.6.2).
 */
export const told = {
  place: {
    beside: () => /** @type {Element | null} */ (null),
    width: () => 0,
    masked: () => /** @type {HTMLElement[]} */ ([]),
    changes: () => false,
  },
  /** @type {(v: any) => string | null} */
  pageOf: () => null,
};

/** @param {Partial<typeof told.place>} p */
export function placeDialogs(p) {
  told.place = { ...told.place, ...p };
}

/** @param {(v: any) => string | null} fn */
export function linkRecords(fn) {
  told.pageOf = fn;
}

/**
 * At a form's submit, every typed input in it checks what it holds and marks what fails
 * (S12.18.3). The save goes on: the draft refuses what doesn't read, at its field, and the
 * server whatever else. Installed once, on the document, ahead of every form's own submit. It
 * needs no field's code: a field not loaded yet has drawn nothing to check.
 */
export function checkOnSubmit() {
  document.addEventListener('submit', (e) => {
    const form = /** @type {HTMLFormElement} */ (e.target);
    for (const el of form.querySelectorAll('[data-kind]')) {
      el.dispatchEvent(new CustomEvent('mk-check', { detail: { marked: false } }));
    }
  }, true);
}

/** What a dialog opened over another puts before its fields' ids ("d1-"), so they stay its own
 * (S12.15.7); the help pane reads past it. */
export const IdPrefix = createContext('');

/**
 * The overlays' hosts loaded so far, by name (dialog, confirm, menu, picker): each module says
 * its own when it loads, whoever loads it (a screen, the frame at a quiet moment, a grid's
 * column menu at its first use), so the app draws it from then on (S17.3.4).
 * @type {import('@preact/signals').Signal<Record<string, any>>}
 */
export const hostsHere = signal({});

/** @param {string} name @param {any} Host */
export function hostHere(name, Host) {
  hostsHere.value = { ...hostsHere.value, [name]: Host };
}

/**
 * Whether an open dialog holds changes not saved, once the dialogs' module has loaded and says
 * how; before then no dialog is open.
 */
export const unsaved = { inDialogs: () => false };
