// The shared form pieces (requirements S12.15, S17.3.9.6): a form is its fields and nothing
// more. useDraft reads a form's records into a draft, and reads them again after a 412;
// DraftDialog and DraftForm ask before discarding changes, save, then save anyway or reload,
// and show what a save came to: the refusals no field shows in an info bar, under a dialog's
// title or a form's heading, its questions above the buttons; RecField draws one field of a
// record by its type.
import { useContext, useEffect, useLayoutEffect, useRef, useState } from 'preact/hooks';
import { useLocation } from 'preact-iso';
import { html } from '../app/html.js';
import { awayFrom, plainSaid, refusal, said } from '../kit/amount.js';
import { useSubmit } from '../app/hooks.js';
import { api } from '../api/client.js';
import { Draft, READ_ONLY } from '../app/draft.js';
import { Dialog, openDialog } from '../kit/dialog.js';
import { InfoBar } from '../kit/info-bar.js';
import { guardForm } from '../app/guard.js';
import {
  Field,
  Input,
  ReadValue,
  Select,
  SpinInput,
  Switch,
  TypedInput,
  useReading,
} from '../kit/fields.js';
import { OnRow, Reads } from './reads.js';
import { Action } from '../kit/state.js';
import { Failed, Loading } from '../kit/bits.js';
import { Icon } from '../kit/icon.js';
import { toast } from '../kit/toast.js';
import { useFormats } from '../kit/formats.js';
import { textOf } from '../kit/numbers.js';
import { inputSats } from '../app/sats.js';

/**
 * A form's draft: `load(draft)` reads its records into a new draft, on the first draw, when
 * `deps` change, and on `reload` (after a 412, S12.15.5), which drops the changes made.
 * @param {(draft: Draft) => Promise<any> | any} load
 * @param {any[]} [deps]
 * `post` sends the save elsewhere than the save's route: Settings' keys, which are no record
 * of the save's (S12.15).
 * @param {{ newId?: (prefix: string) => string,
 *   post?: (body: any, key: string) => Promise<any> }} [o]
 * @returns {{ draft: Draft | null, error: any, reload: () => void }}
 */
export function useDraft(load, deps = [], o = {}) {
  const [state, setState] = useState(
    /** @type {{ draft: Draft | null, error: any }} */ ({ draft: null, error: null }),
  );
  const [tick, setTick] = useState(0);
  const loadRef = useRef(load);
  loadRef.current = load;
  useEffect(() => {
    let live = true;
    const draft = new Draft({
      ...(o.newId ? { newId: o.newId } : {}),
      ...(o.post ? { post: o.post } : {}),
    });
    setState({ draft: null, error: null });
    Promise.resolve(loadRef.current(draft)).then(
      () => {
        // What the form starts with is unchanged, the new records an Add dialog makes too.
        draft.settle();
        if (live) setState({ draft, error: null });
      },
      (error) => live && setState({ draft: null, error }),
    );
    return () => {
      live = false;
    };
  }, [...deps, tick]);
  return { ...state, reload: () => setTick((t) => t + 1) };
}

/**
 * Saving a draft: what the last save came to, kept with the changes it was for, so a question
 * is confirmed only for the changes it was asked about (S12.15.4).
 * @param {Draft | null} draft
 * @param {{ before?: () => boolean | void | Promise<boolean | void>, saved: (o: any) => void }} o
 */
function useSave(draft, o) {
  const [last, setLast] = useState(/** @type {{ outcome: any, at: string } | null} */ (null));
  // The saves begun: a dialog's bar closed by its ✕ is back with the next (S12.15.4).
  const [runs, setRuns] = useState(0);
  // The form as it is when the answer comes: a record removed just before the save (a
  // dialog's Delete) is said as deleted, not as it was drawn when the save began.
  const latest = useRef(o);
  latest.current = o;
  const at = () => (draft ? draft.fingerprint() : '');
  // An answer stands while the draft holds what was sent; a refusal stays at its fields.
  const outcome = last && (last.outcome.status !== 'asks' || last.at === at())
    ? last.outcome
    : null;
  const save = useSubmit(async () => {
    if (!draft) return;
    // It may wait: a credential is sealed for Courier just before the save carries it (S19.6.2).
    if ((await latest.current.before?.()) === false) return;
    setRuns((n) => n + 1);
    const confirmAsks = last?.outcome.status === 'asks' && last.at === at();
    const r = await draft.save({ confirmAsks });
    setLast({ outcome: r, at: at() });
    if (r.status === 'saved') latest.current.saved(r);
    return r;
  });
  return { save, outcome, runs, clear: () => setLast(null) };
}

/**
 * The refusals a save came to that no field drew (S12.15.4): one that belongs to no record, one
 * at a field the form doesn't draw, its field's label after it, one at a record as a whole that
 * it doesn't draw itself; each said once.
 * @param {Draft} draft
 */
function unshownOf(draft) {
  const all = [
    draft.formError,
    ...draft.records.flatMap((r) => r.unshown().map((e) => awayFrom(e, r.labels()))),
  ]
    .filter(Boolean);
  return [...new Map(all.map((m) => [plainSaid(m), m])).values()];
}

/**
 * What a save came to that it asks of the person, above the buttons: its questions, listed
 * together (S12.15.4), or the password again (S13.7.2), given which `again` saves again.
 * @param {{ outcome: any, draft: Draft | null, again: () => void }} p
 */
function SaveOutcome({ outcome, draft, again }) {
  if (outcome?.status === 'refused' && draft?.reauth && again) {
    return html`<${Reauth} again=${again} />`;
  }
  if (outcome?.status === 'asks') {
    return html`
      <div class="notice warn" role="alert">
        <${Icon} name="alert" />
        <div>Saving this asks ${outcome.asks.length === 1 ? 'one thing' : 'these'} first:<ol
            class="asks">${outcome.asks.map((/** @type {any} */ a) =>
              html`<li>${said(refusal(a))}</li>`
            )}</ol></div>
      </div>
    `;
  }
  return null;
}

/**
 * The info bar of a form or dialog (S12.15.4, S12.15.5): what its last save came to that no
 * field shows (a refusal of the whole save or record, one at a field it doesn't draw, one it
 * couldn't send) or the record changed meanwhile. Read once the fields are drawn, as they say
 * which refusals they show (a tab brought forward draws its own). It stays while fields are
 * edited; its ✕ closes it until the next save.
 * @param {Draft | null} draft @param {ReturnType<typeof useSave>} s @param {string} what
 */
function useBar(draft, { save, outcome, runs }, what) {
  const [unshown, setUnshown] = useState(/** @type {any[]} */ ([]));
  useLayoutEffect(() => {
    const now = draft && !(outcome?.status === 'refused' && draft.reauth) ? unshownOf(draft) : [];
    const key = (/** @type {any[]} */ ms) => ms.map((m) => plainSaid(m)).join('\n');
    if (key(now) !== key(unshown)) setUnshown(now);
  });
  const [shutAt, setShutAt] = useState(-1);
  const failed = save.error
    ? [`${save.error.message}${save.error.errorId ? ` (${save.error.errorId})` : ''}`]
    : [];
  const stale = outcome?.status === 'stale';
  if (shutAt === runs || !(stale || unshown.length || failed.length)) return null;
  const words = stale
    ? html`${what} changed since you opened this, so nothing was saved. <b>Reload</b> shows the
      latest; what you changed here is lost.`
    : [...unshown, ...failed].map((m, i) => html`${i ? ' ' : ''}${said(m)}`);
  return html`<${InfoBar} kind="error" close=${() => setShutAt(runs)}>${words}</${InfoBar}>`;
}

/**
 * A form's heading and the rest of it: the bar goes between them (S12.15.4). The heading is
 * its first element when that is one (h2 to h4).
 * @param {any} children @returns {[any, any[]]}
 */
function headed(children) {
  const all = [children].flat(Infinity);
  const at = all.findIndex((c) =>
    c != null && c !== false && !(typeof c === 'string' && !c.trim())
  );
  const first = all[at];
  return first && /^h[2-4]$/.test(first.type) ? [first, all.slice(at + 1)] : [null, all];
}

/**
 * The password again, above the buttons, for a save that needs it (S13.7.2): given, the save
 * goes again.
 * @param {{ again: () => void }} p
 */
function Reauth({ again }) {
  const [password, setPassword] = useState('');
  const go = useSubmit(async () => {
    await api.post('/session/reauth', { password });
    setPassword('');
    again();
  });
  return html`
    <div class="notice warn" role="alert">
      <${Icon} name="lock" />
      <div class="grow">
        <div>This needs your password again: it was given over 10 minutes ago.</div>
        <div class="row" style=${{ alignItems: 'end' }}>
          <${Field} label="Your password" id="reauth-password" error=${go.error?.message}>
            <${Input} type="password" value=${password} onInput=${setPassword}
              autocomplete="current-password" />
            </${Field}>
            <button type="button" class="btn sm" style=${{ marginBottom: '14px' }}
              disabled=${go.busy || !password} onClick=${() =>
                go.run().catch(() => {})}>Continue</button>
            </div>
            </div>
            </div>
  `;
}

/**
 * The button that saves, saves anyway once asked, or reloads once stale.
 * @param {{ outcome: any, busy: boolean, ready: boolean, label: string, confirm: string,
 *   reload: () => void, disabled?: boolean }} p
 */
function SaveButton({ outcome, busy, ready, label, confirm, reload, disabled }) {
  if (outcome?.status === 'stale') {
    // The draw after the click makes this button Save before the click is done with it: its
    // default is kept from submitting the form, which would send the changes Reload drops
    // (S12.15.5).
    return html`<button type="button" class="btn primary" onClick=${(/** @type {Event} */ e) => {
      e.preventDefault();
      reload();
    }}>Reload</button>`;
  }
  return html`<button class="btn primary" disabled=${busy || !ready || disabled}>${
    outcome?.status === 'asks' ? confirm : label
  }</button>`;
}

/**
 * A dialog that edits a draft (S12.15): Escape, ✕, Discard or Back ask before discarding its
 * changes (S12.15.8.1: Discard beside Save, unless `discard` is false for a dialog whose
 * `extra` closes it another way); Save sends them, Save anyway confirms the questions asked, Reload reads the records
 * again after a 412. `f` is what `useDraft` gave. `before` runs ahead of a save (false stops
 * it); `changed` replaces the draft's own answer for a dialog that puts its choices into the
 * draft only when it saves. `extra` draws the footer's other buttons, given the save (a
 * Delete removes its record and saves); `saveWhy` shows the save's button off, saying why
 * (S12.19.1); `read` draws every field in it in its read persona (S12.18.6), its Save off
 * for that reason (*Shared with you to read*, or the words it is), leaving out a field with
 * nothing in it and those its row shows (`row`, opened from one).
 * @param {{ f: ReturnType<typeof useDraft>, title: string, close: (v?: any) => void,
 *   what: string, done?: Done, label?: string, confirm?: string, wide?: boolean, note?: any,
 *   before?: () => boolean | void | Promise<boolean | void>, changed?: () => boolean, disabled?: boolean,
 *   saved?: (o: any) => void, saveWhy?: string | null, read?: boolean | string,
 *   row?: string[], discard?: boolean,
 *   extra?: (s: { save: any, outcome: any }) => any, children: any }} p
 */
/**
 * @typedef {string | ((draft: any) => string)} Done
 * What a save says once done: words, or words worked out from what was saved, at that moment
 * (Ungroup removes the strategy in the click that saves it).
 */

/** Why a form that reads saves nothing (S12.19.1). @param {boolean | string | undefined} read */
function readWhy(read) {
  return typeof read === 'string' ? read : read ? READ_ONLY : null;
}

/** @param {Done} done @param {any} draft */
function doneText(done, draft) {
  return typeof done === 'function' ? done(draft) : done;
}

export function DraftDialog(p) {
  const { f, close } = p;
  const draft = f.draft;
  // Read, its Save is off for the reading's reason, unless it gives another.
  const saveWhy = p.saveWhy ?? readWhy(p.read);
  // The fields come once the records are read, or later where the dialog waits on more: the
  // first takes the focus as it is drawn (S12.1.3), if the focus is still where the dialog put
  // it on opening. Moved meanwhile (into the guide), it stays where it was taken.
  const opened = useRef(/** @type {Element | null} */ (null));
  useEffect(() => {
    // After the dialog's own first focus: a child's effects run before its parent's.
    opened.current = document.activeElement;
  }, []);
  useEffect(() => {
    const at = opened.current;
    if (!at) return;
    // Its own dialog; one that put the focus nowhere is the top one, as it opens (S12.15.7).
    const box = (at.closest('.dialog') || [...document.querySelectorAll('.dialog')].at(-1))
      ?.querySelector('.body');
    if (!box) return;
    const first = box.querySelector(
      'input:not([type=hidden]):not(:disabled),.picker:not(:disabled),textarea:not(:disabled)',
    );
    if (!first) return;
    opened.current = null;
    const now = document.activeElement;
    if (!box.contains(now) && (now === at || !now || now === document.body)) {
      /** @type {HTMLElement} */ (first).focus();
    }
  });
  const saving = useSave(draft, {
    before: p.before,
    saved: p.saved || ((o) => {
      if (p.done) toast(doneText(p.done, draft));
      close(o.saved);
    }),
  });
  const { save, outcome, clear } = saving;
  const bar = useBar(draft, saving, p.what);
  return html`
    <${Dialog} title=${p.title} wide=${p.wide} close=${close} note=${p.note} bar=${bar}
      changed=${p.changed || (() => !!draft?.changed)}
      save=${saveWhy ? undefined : () => saveFromQuestion(save)}
      onSubmit=${() => saveWhy || save.run().catch(() => {})}
      footer=${html`
        ${p.extra?.({ save, outcome }) || null}${p.read
          ? html`<button type="button" class="btn" onClick=${() => close()}>Close</button>`
          : p.discard === false
          ? null
          : html`<button type="button" class="btn" data-cancel>Discard</button>`}${saveWhy
          ? html`<${Action} class="btn primary" why=${saveWhy}>${p.label || 'Save'}</${Action}>`
          : html`
            <${SaveButton} outcome=${outcome} busy=${save.busy} ready=${!!draft}
              disabled=${p.disabled} label=${p.label || 'Save'}
              confirm=${p.confirm || 'Save anyway'} reload=${() => {
                clear();
                f.reload();
              }} />
          `}
      `}>
      ${f.error
        ? html`<${Failed} error=${f.error} />`
        : !draft
        ? html`<${Loading} lines=${4} />`
        : html`<${Reads} why=${p.read} row=${p.row}>${p.children}</${Reads}>`}
      <${SaveOutcome} outcome=${outcome} draft=${draft}
        again=${() => save.run().catch(() => {})} />
    </${Dialog}>
  `;
}

/**
 * A save asked for from the question before changes are lost: whether it saved. A refusal or
 * a question stays with the form, which shows it (S12.15.6).
 * @param {{ run: () => Promise<any> }} save
 */
export async function saveFromQuestion(save) {
  try {
    return (await save.run())?.status === 'saved';
  } catch {
    return false;
  }
}

/**
 * The question before a screen's form loses its changes (S12.15.6): Keep editing (focused, and
 * what Escape answers), Discard, or Save. Closes with 'discard', 'save' or nothing.
 * `answered` hears the answer as it is given, before the dialog has gone.
 * @param {{ close: (v?: any) => void, where: string, answered?: () => void }} p
 */
export function LeaveDialog({ close, where, answered }) {
  const answer = (/** @type {string | undefined} */ how) => {
    answered?.();
    close(how);
  };
  return html`
    <${Dialog} title="Save Your Changes?" close=${() => answer(undefined)} footer=${html`
      <button type="button" class="btn" autofocus onClick=${() => answer(undefined)}>Keep
        Editing</button>
      <button type="button" class="btn danger" onClick=${() => answer('discard')}>Discard</button>
      <button type="button" class="btn primary" onClick=${() => answer('save')}>Save</button>
    `}>
      <p class="small dim">What you changed in ${where} is not saved. Save it, or discard it and
        go on.</p>
      </${Dialog}>
  `;
}

/**
 * Asks before a screen's form loses its changes, and saves when told to: whether to go on.
 * @param {string} where @param {() => void} answered @param {() => Promise<boolean>} saveIt
 */
export async function askToLeave(where, answered, saveIt) {
  const how = await openDialog(LeaveDialog, { where, answered });
  if (how === 'discard') return true;
  if (how === 'save') return saveIt();
  return false;
}

/**
 * The box that scrolls an element: the nearest around it that clips, as a sticky part's is
 * (S12.1.5: the page's body, or the content); none, the window.
 * @param {Element} el
 */
function scrollerOf(el) {
  for (let n = el.parentElement; n; n = n.parentElement) {
    if (/auto|scroll|hidden/.test(getComputedStyle(n).overflowY)) return n;
  }
  return null;
}

/**
 * Whether a part of a screen's form held at an edge of what scrolls (S12.15.9) is held there
 * now, for the line drawn toward the fields only then. An observer hears it cross the edge, so
 * nothing is worked out as the page scrolls: cut by a line 1px inside the edge, it is held
 * there, or carried past it by the form's end.
 * @param {'top' | 'bottom'} edge
 * @returns {[(el: Element | null) => void, boolean]}
 */
function useStuck(edge) {
  const [el, setEl] = useState(/** @type {Element | null} */ (null));
  const [stuck, setStuck] = useState(false);
  useEffect(() => {
    if (!el) return;
    const top = edge === 'top';
    const io = new IntersectionObserver(([e]) => {
      const r = e.rootBounds;
      setStuck(
        !!r && e.intersectionRatio < 1 &&
          (top ? e.boundingClientRect.top < r.top : e.boundingClientRect.bottom > r.bottom),
      );
    }, {
      root: scrollerOf(el),
      rootMargin: top ? '-1px 0px 0px 0px' : '0px 0px -1px 0px',
      threshold: 1,
    });
    io.observe(el);
    return () => io.disconnect();
  }, [el]);
  return [setEl, stuck];
}

/**
 * A screen's form that edits a draft (Settings, Profile; S12.15): its own Save, and while it
 * holds changes, moving elsewhere in the app, Back or leaving the page asks first. `where`
 * names it in the question ("Settings › General").
 * `extra` draws the buttons beside Save, given the save (a Delete removes its record and saves);
 * `class` styles the form (a card). `changed` replaces the draft's own answer (a new record
 * not yet saved is a change, S12.2.3.2.2). `discard`, given, shows Discard and Save only
 * while the form holds changes (S12.2.3.2.1); Discard calls it. `read` draws every field in
 * its read persona (S12.18.6). Its heading and info bar are held at the top of what scrolls,
 * its buttons at the bottom while they have something to do, or always with `hold` (an action
 * of its own, a projection's Run; S12.15.9).
 * @param {{ f: ReturnType<typeof useDraft>, where: string, what: string,
 *   read?: boolean | string, hold?: boolean,
 *   label?: string, confirm?: string, before?: () => boolean | void | Promise<boolean | void>,
 *   saved: (o: any) => void, extra?: (s: { save: any, outcome: any }) => any,
 *   changed?: () => boolean, discard?: () => void, class?: string, children: any }} p
 */
export function DraftForm(p) {
  const { f } = p;
  const draft = f.draft;
  const { route } = useLocation();
  const saving = useSave(draft, {
    before: p.before,
    saved: p.saved,
  });
  const { save, outcome, clear } = saving;
  const bar = useBar(draft, saving, p.what);
  const [head, rest] = headed(p.children);
  const has = p.changed || (() => !!draft?.changed);
  const changedRef = useRef(/** @type {() => boolean} */ (() => false));
  changedRef.current = has;
  const saveRef = useRef(save);
  saveRef.current = save;
  useEffect(
    () =>
      guardForm({
        has: () => changedRef.current(),
        where: p.where,
        // The save as it stands when asked: the guard is set once, before the draft loads.
        ask: (where, answered) =>
          askToLeave(where, answered, () => saveFromQuestion(saveRef.current)),
        route,
      }),
    [p.where],
  );
  const [headAt, headStuck] = useStuck('top');
  const [footAt, footStuck] = useStuck('bottom');
  const extra = p.extra?.({ save, outcome }) || null;
  // The buttons held in view while they have something to do: changes, a refusal or question
  // shown, an action beside Save (S12.15.9).
  const hold = !!(p.hold || extra || has() || bar ||
    ['refused', 'asks', 'stale'].includes(outcome?.status));
  return html`
    <form class=${p.class || 'draft-form'} onSubmit=${(/** @type {Event} */ e) => {
      e.preventDefault();
      if (!p.read) save.run().catch(() => {});
    }}>
      ${f.error
        ? html`<${Failed} error=${f.error} />`
        : !draft
        ? html`<${Loading} lines=${4} />`
        : html`${
          head || bar
            ? html`<div class=${
              headStuck ? 'form-head stuck' : 'form-head'
            } ref=${headAt}>${head}${bar}</div>`
            : null
        }<${Reads} why=${p.read}>${rest}</${Reads}>`}
      <${SaveOutcome} outcome=${outcome} draft=${draft}
        again=${() => save.run().catch(() => {})} />
      <div class=${`toolbar mt form-foot${hold ? ' stick' : ''}${
        hold && footStuck ? ' stuck' : ''
      }`}
        ref=${footAt}>
        ${extra}<span class="spacer"></span>
        ${p.read
          ? html`<${Action} class="btn primary" why=${readWhy(p.read)}>${
            p.label ||
            'Save'
          }</${Action}>`
          : p.discard && !has() && outcome?.status !== 'stale'
          ? null
          : html`
            ${p.discard
              ? html`<button type="button" class="btn" onClick=${() => {
                clear();
                p.discard?.();
              }}>Discard</button>`
              : null}
            <${SaveButton} outcome=${outcome} busy=${save.busy} ready=${!!draft}
              label=${p.label || 'Save'} confirm=${p.confirm || 'Save anyway'} reload=${() => {
                clear();
                f.reload();
              }} />
          `}
      </div>
    </form>
  `;
}

/** The typed input (S12.18) for each type a record's field may have. */
const KIND = /** @type {{ [type: string]: string }} */ ({
  money: 'money',
  quantity: 'quantity',
  percent: 'percent',
  int: 'count',
  date: 'date',
});

/**
 * One field of a record, drawn by its type (S17.3.9.6): its kind's typed input for money,
 * quantities, whole numbers and dates (`kind` names another, a web address), a list for a
 * choice or a reference (`options`, as [value, label]), a switch for yes or no; bound to the
 * record: its value, what was typed, its mark and its refusal; hidden while a rule says it
 * doesn't apply. `bare` draws the control alone (a table's cell), named by `label` and `help`.
 * `id` names the control where its label alone wouldn't (`f-` and the id, S12.7.3).
 * `reset` gives a field with a default its ↺, which puts the default back; `min`, `max`
 * (with `noun` for a count), `clear` and `fill` give its other controls (R3.11); `above`, `atMost`
 * and `negative` bound it without one. A number is typed as its kind is (S12.18.8: dollars from
 * the cents, the rest as written; `entry` says otherwise), its unit in the field (S12.18.9: an
 * amount's `$`, a percent's `%`, `unit` for a quantity's own). `spin` steps a small whole number
 * between `min` and `max` with chevrons and ↑ ↓. `bitcoin` makes a quantity held in BTC a
 * bitcoin amount, shown and typed in the person's unit (S1.6.4), with **BTC** or **sats** after
 * it; sats are whole. `tip` is its label's tooltip: why its value is so, here (R3.12).
 * @param {{ rec: import('../app/draft.js').Record, name: string, label: string, id?: string,
 *   'data-help'?: string, 'aria-invalid'?: string, 'aria-describedby'?: string,
 *   options?: ([string, string] | string | any)[], hint?: any, tip?: string | null,
 *   help?: string, bare?: boolean,
 *   server?: import("../kit/picker.js").Server,
 *   type?: string, placeholder?: string, disabled?: boolean, why?: string | null,
 *   onEdit?: () => void,
 *   style?: any, rows?: number, reset?: { value: string, label: string }, kind?: string,
 *   min?: number | string, max?: number | string, above?: number | string,
 *   atMost?: number | string,
 *   negative?: boolean, noun?: string,
 *   format?: (n: any) => string, clear?: boolean, fill?: import('../kit/fields.js').Fill[],
 *   mark?: string | null, readonly?: boolean, unit?: string, prefix?: string | null,
 *   entry?: 'natural' | 'register' | 'none', spin?: boolean, bitcoin?: boolean }} p
 */
export function RecField(p) {
  const { rec, name } = p;
  const reading = useReading(p.readonly);
  const sats = useFormats().bitcoinUnit === 'sats';
  const onRow = useContext(OnRow);
  if (!rec.applies(name)) return null;
  // Read, a field its row already shows is left out (S12.18.6.5).
  if (reading && onRow.has(name)) return null;
  const spec = rec.spec(name);
  const error = rec.error(name);
  const edited = () => p.onEdit?.();
  /** @type {any} */
  let control;
  if (spec.type === 'bool') {
    control = html`
      <${Switch} on=${!!rec.get(name)} label=${p.label} help=${p.bare
        ? p.help
        : undefined} disabled=${p.disabled} why=${p.why}
        readonly=${reading}
        onChange=${(/** @type {boolean} */ v) => {
          rec.set(name, v);
          edited();
        }} />
    `;
    if (p.bare) return control;
    return html`<div class="list-item"><span class="grow">${p.label}${
      p.hint ? html`<div class="small dim">${p.hint}</div>` : null
    }</span>${control}</div>`;
  }
  // Bare, the control takes what a Field around it gives it: its id, its help, its refusal.
  const named = p.bare
    ? Object.fromEntries(
      Object.entries({
        'aria-label': p.label,
        'data-help': p.help ?? p['data-help'],
        id: p.id,
        'aria-invalid': p['aria-invalid'],
        'aria-describedby': p['aria-describedby'],
      }).filter(([, v]) => v !== undefined),
    )
    : {};
  if (p.options || spec.type === 'choice' || spec.type === 'ref') {
    const options = p.options || (spec.choices || []).map(String);
    control = html`
      <${Select} value=${rec.get(name) ?? ''} options=${options} server=${p.server}
        disabled=${p.disabled} readonly=${reading} aria-invalid=${error ? 'true' : undefined}
        ...${named}
        onChange=${(/** @type {string} */ v) => {
          rec.input(name, v);
          edited();
        }} />
    `;
  } else if (p.rows && reading) {
    control = html`<${ReadValue} text=${rec.shown(name) || '—'} rows=${p.rows} ...${named} />`;
  } else if (p.rows) {
    control = html`
      <textarea class="in" rows=${p.rows} disabled=${p.disabled} ...${named}
        onInput=${(/** @type {any} */ e) => {
          rec.input(name, e.currentTarget.value);
          edited();
        }}>${rec.shown(name)}</textarea>
    `;
  } else {
    const kind = p.kind || (p.type === 'date' ? 'date' : KIND[spec.type] || 'text');
    // A percent shows its "%" as its unit, and the record reads the number (S12.18.5, S12.18.9);
    // a quantity's unit is the field's own (`unit`: shares, days).
    const pct = kind === 'percent';
    const typed = rec.typed(name);
    // Bitcoin in sats is shown and typed 8 places from the BTC the record holds.
    const held = p.bitcoin && sats ? { minorDigits: 8, show: 8 } : null;
    const shown = typed ?? (held ? textOf(rec.shown(name), held) : rec.shown(name));
    // A small whole number, stepped between its bounds (`spin`).
    if (p.spin) {
      control = html`
        <${SpinInput} value=${shown} min=${p.min} max=${p.max} bad=${!!error}
          placeholder=${p.placeholder} disabled=${p.disabled} readonly=${reading} ...${named}
          onInput=${(/** @type {string} */ v) => {
            rec.input(name, v);
            edited();
          }} />
      `;
    } else {
      control = html`
        <${TypedInput} kind=${kind} value=${shown} bad=${!!error} reset=${p.reset}
          min=${p.min} max=${p.max} above=${p.above} atMost=${p.atMost} negative=${p.negative}
          noun=${p.noun}
          format=${p.format} suffix=${pct ? '%' : p.bitcoin ? (sats ? 'sats' : 'BTC') : p.unit}
          places=${p.bitcoin ? (sats ? 0 : 8) : undefined} prefix=${p.prefix} entry=${p.entry}
          clear=${p.clear} fill=${p.fill} mark=${p.mark} type=${p.type === 'date'
            ? undefined
            : p.type} placeholder=${p.placeholder}
          disabled=${p.disabled} style=${p.style} readonly=${reading}
          ...${named} onInput=${(/** @type {string} */ v) => {
            if (held) inputSats(rec, name, v, held);
            else rec.input(name, v, pct ? v.trim().replace(/%$/, '') : v);
            edited();
          }} />
      `;
    }
  }
  if (p.bare) return control;
  return html`
    <${Field} label=${p.label} id=${p.id} hint=${p.hint} tip=${p.tip} error=${error}
      help=${p.help}>${control}</${Field}>
  `;
}

/**
 * One record saved at once, as a switch or a choice saves it: `existing` (its id, version and
 * fields as read) changed to `values`, or made from them when there is none.
 * @param {new (...a: any[]) => import('../app/draft.js').Record} Cls
 * @param {any} existing
 * @param {{ [name: string]: any }} values
 */
export function saveOne(Cls, existing, values) {
  return saveNow((d) => {
    if (!existing?.id) return void d.add(Cls, values);
    const r = d.load(Cls, existing);
    for (const [k, v] of Object.entries(values)) r.set(k, v);
  });
}

/**
 * A record made or deleted at once, through the save (S13.8.11): a list's own Delete, or a
 * small form of one field beside it. Anything but a save is thrown, with its reasons.
 * @param {(draft: Draft) => void} fill @returns {Promise<any[]>}  what was saved
 */
export async function saveNow(fill) {
  const draft = new Draft();
  fill(draft);
  const o = await draft.save();
  if (o.status === 'saved') return o.saved;
  const reasons = o.status === 'asks'
    ? o.asks.map((/** @type {any} */ a) => plainSaid(refusal(a)))
    : o.status === 'stale'
    ? ['This record changed since this page read it: reload it and try again.']
    : draft.records.flatMap((r) => r.errors.map((e) => plainSaid(e.message))).concat(
      draft.formError ? [plainSaid(draft.formError)] : [],
    );
  throw Object.assign(
    new Error(reasons.join(' ') || 'Nothing was saved: not every change is accepted.'),
    {
      errors: draft.records.flatMap((r) => r.errors),
    },
  );
}
