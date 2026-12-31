// Form fields: a label, the control, a hint and the server's refusal at that field (R3.7).
// Each control's id is "f-" and its label's slug, which the help pane follows (S12.7.3).
import { cloneElement, createContext, isValidElement } from 'preact';
import { useContext, useEffect, useRef, useState } from 'preact/hooks';
import { html } from './html.js';
import {
  amountsHidden,
  Amt,
  awayFrom,
  codeOf,
  problems,
  refusal,
  said,
  valuesOf,
} from './amount.js';
import { slug } from './format.js';
import { Icon } from './icon.js';
import { Picker, ServerPicker } from './picker.js';
import { accepts, check, cleanPaste, kindOf, readText, says } from './kinds.js';
import { hideTip, showTip } from './tooltip.js';
import {
  padded,
  shownText,
  textOf,
  typeNatural,
  typeRegister,
  ungroup,
  valueOf,
} from './numbers.js';
import { DateInput, TimeInput } from './date-input.js';
import { useFormats } from './formats.js';
import { IdPrefix, told } from './setup.js';
import * as msg from './words.js';

// The page of the record an id names, or null: a list of references reads as a link to the
// chosen record's page (S12.18.6.2). The app says how, once, with `linkRecords`, kept in
// setup.js so it is said before this module loads; so is `checkOnSubmit`.
// What a dialog opened over another puts before its fields' ids is setup.js's too, so a dialog
// needs no field's code (S17.3.4).
export { checkOnSubmit, IdPrefix, linkRecords } from './setup.js';

/**
 * Whether the fields inside draw their read persona (S12.18.6): a form or dialog shown to one
 * who can only read sets it once, and every input in it reads; its value is why, when it
 * isn't *Shared with you to read*. A control's own `readonly` wins over it.
 */
export const Reading = createContext(/** @type {boolean | string} */ (false));

/** Whether a control reads: its own `readonly`, else its form's. @param {boolean | undefined} own */
export function useReading(own) {
  const form = useContext(Reading);
  return own ?? !!form;
}

/**
 * A value in the read persona (S12.18.6): the edit control's box, unframed, its text where the
 * control's text would be, so nothing moves when a form flips between the two. Reached by Tab,
 * so the help pane follows it; named by its field's label. `href` makes it a link (a record's
 * page, a web address); `select` keeps a list's chevron space, `rows` a text box's height.
 * @param {{ text: string, href?: string | null, external?: boolean, select?: boolean,
 *   rows?: number, id?: string, style?: any, [k: string]: any }} p
 */
export function ReadValue({ text, href, external, select, rows, id, style, ...rest }) {
  const blank = text === '—' || text === NONE;
  const cls = 'in read' + (select ? ' select' : '') + (rows ? ' multi' : '') +
    (blank ? ' blank' : '');
  const named = {
    'aria-label': rest['aria-label'],
    'aria-labelledby': rest['aria-label'] || !id ? undefined : 'lbl-' + id,
    'aria-describedby': rest['aria-describedby'],
    'data-help': rest['data-help'],
    // Why it can't be changed, where it is a permission's (S12.19.1).
    'data-tip': rest['data-tip'],
    'aria-description': rest['data-tip'],
  };
  if (href && !blank) {
    return html`<span class=${cls} style=${style}><a id=${id} href=${href} ...${named}
      target=${external ? '_blank' : undefined} rel=${
      external ? 'noopener noreferrer' : undefined
    }>${text}</a></span>`;
  }
  return html`
    <span class=${cls} id=${id} role="textbox" aria-readonly="true"
      aria-multiline=${rows ? 'true' : undefined} tabindex="0" style=${{
        ...(style || {}),
        ...(rows ? { minHeight: `calc(${rows} * 1.5em + 18px)` } : {}),
      }} ...${named}>${text}</span>
  `;
}

/** What a blank that means none reads as, as its placeholder says to one who edits (S12.18.6). */
export const NONE = 'None';

/**
 * A read value's words: a blank as `—`, or as *None* where the blank means none (its
 * placeholder, *None*, says so to one who edits it, R3.11).
 * @param {string} text @param {string | undefined} placeholder
 */
export function readBlank(text, placeholder) {
  return text === '—' && placeholder === NONE ? NONE : text;
}

/**
 * A field: its label, the control, a hint and the server's refusal. `tip` is the situational
 * words about its value (why it is so, here), its label's tooltip, never a line (R3.12).
 * @param {{ label: string, id?: string, hint?: any, error?: string | null, help?: string,
 *   tip?: string | null, children: any }} p
 */
export function Field({ label, id, hint, error, help, tip, children }) {
  // A control that repeats (a split's parts) keeps a unique id and names its heading with
  // data-help instead (S12.7.3).
  // A control that names its heading itself keeps it: the help pane follows it there.
  const kids = Array.isArray(children) ? children : [children];
  const bare = (/** @type {any} */ c) => isValidElement(c) && !(/** @type {any} */ (c).props.id);
  const topic = help || /** @type {any} */ (kids.find(bare))?.props['data-help'];
  const fid = useContext(IdPrefix) + (topic ? 'x-' : 'f-') + (id || slug(label));
  const control = kids.map((c) =>
    bare(c)
      ? cloneElement(/** @type {any} */ (c), {
        id: fid,
        'data-help': topic,
        'aria-invalid': error ? 'true' : undefined,
        'aria-describedby': error ? fid + '-err' : undefined,
      })
      : c
  );
  return html`<div class="field">
    <label for=${fid} id=${'lbl-' + fid}>${
    tip ? html`<span tabindex="0" data-tip=${tip} aria-description=${tip}>${label}</span>` : label
  }</label>
    ${control}
    ${hint ? html`<div class="hint">${hint}</div>` : null}
    ${error ? html`<${Refusal} error=${error} id=${fid + '-err'} />` : null}
  </div>`;
}

/**
 * A refusal at its field, or beside what it is about: its words, and the code and values its
 * element carries for a test to read (`data-code`, `data-values`, S17.3.11).
 * @param {{ error: import('./amount.js').Words | null | undefined, id?: string }} p
 */
export function Refusal({ error, id }) {
  if (!error) return null;
  return html`
    <div class="err" id=${id} role="alert" data-code=${codeOf(error)}
      data-values=${valuesOf(error)}>${said(error)}</div>
  `;
}

/**
 * A text input bound to a value. A password input carries an eye button that shows what was
 * typed and hides it again (S12.1.3); so does a `secret`, a secret that isn't the person's own
 * sign-in, drawn blurred rather than as a password, so a password manager leaves it alone. `prefix` and `suffix` are a unit shown in the field
 * (S12.18.9); `num` sets its text at the right, as a number's is.
 * @param {{ value: any, onInput: (v: string) => void, type?: string, placeholder?: string,
 *   bad?: boolean, autocomplete?: string, id?: string, inputmode?: string, required?: boolean,
 *   readonly?: boolean, prefix?: string, suffix?: string, num?: boolean, [k: string]: any }} p
 */
export function Input(
  { value, onInput, type = 'text', placeholder, bad, readonly, prefix, suffix, num, ...rest },
) {
  const [shown, setShown] = useState(false);
  const secret = type === 'secret';
  if (useReading(readonly)) {
    const v = String(value ?? '');
    return html`
      <${ReadValue} text=${v === ''
        ? readBlank('—', placeholder)
        : type === 'password' || secret
        ? '••••••••'
        : v}
        ...${rest} />
    `;
  }
  // A secret that isn't the person's own sign-in (a recovery phrase, an API key, a bank's
  // password) is plain text drawn blurred: a password manager offers nothing for it, and fills
  // nothing into it (S12.1.3).
  const keep = secret
    ? {
      autocomplete: 'off',
      spellcheck: false,
      autocapitalize: 'off',
      'data-1p-ignore': 'true',
      'data-lpignore': 'true',
      'data-bwignore': 'true',
      'data-form-type': 'other',
    }
    : {};
  const input = html`
    <input class=${'in' + (bad ? ' bad' : '') + (num ? ' num' : '') +
      (secret && !shown ? ' veiled' : '')} type=${type === 'password' && !shown
      ? 'password'
      : secret || type === 'password'
      ? 'text'
      : type} value=${value ?? ''} ...${keep}
      placeholder=${placeholder} onInput=${(/** @type {any} */ e) => onInput(e.currentTarget.value)}
      ...${rest} />
  `;
  if (prefix || suffix) {
    // A unit in the field (S12.18.9): neither typed nor stored; a click on it is the field's.
    return html`
      <span class=${'unit-in' + (prefix ? ' pre' : '') + (suffix ? ' post' : '')}
        style=${suffix ? { '--unit-w': `${String(suffix).length + 1}ch` } : undefined}>${prefix
          ? html`<span class="unit pre" aria-hidden="true">${prefix}</span>`
          : null}${input}${suffix
          ? html`<span class="unit post" aria-hidden="true">${suffix}</span>`
          : null}</span>
    `;
  }
  if (type !== 'password' && !secret) return input;
  const what = secret ? 'it' : 'password';
  return html`<span class="pw">${input}<button type="button" class="icon-btn"
    aria-label=${shown ? `Hide ${what}` : `Show ${what}`} aria-pressed=${shown ? 'true' : 'false'}
    onClick=${() => setShown(!shown)}><${Icon} name=${
    shown ? 'eye-off' : 'eye'
  } /></button></span>`;
}

/**
 * @typedef {{ text: string, value: string, label: string }} Fill
 * A value a button fills in: its word, the value, and its name, which is its tooltip and what a
 * screen reader says ("Use last year's: 4,200.00").
 */

/**
 * A field whose special values are controls that fill it in, never meanings of a blank or a 0
 * (R3.11). Inside it, at its end, × clears it (`clear`), while it holds something. Under it, at
 * its right, a row of words that read as links: **min** (from `min`; an amount only, a
 * count's least being quicker typed), **default** (`reset`), **max** (from `max`), or **all**
 * for a count (`noun` given), then any other value in `fill`, a dot between each. Each names its
 * value as its tooltip and to a screen reader ("Min: $0.00", "Use the default: 30 days",
 * "All: 2 contracts"; `format` shows it as the field does), and is off, grayed, while the field
 * holds its value. It draws the controls only: `<TypedInput>` checks what is typed.
 * @param {{ value: string, onInput: (v: string) => void, clear?: boolean,
 *   reset?: { value: string, label: string }, min?: number | string, max?: number | string,
 *   noun?: string, format?: (n: any) => string, fill?: Fill[], id?: string, words?: boolean,
 *   inputmode?: string, type?: string, placeholder?: string, bad?: boolean, [k: string]: any }} p
 */
export function ValueInput(
  {
    value,
    onInput,
    clear,
    reset,
    min,
    max,
    noun,
    format = String,
    fill = [],
    bad,
    words: shown = true,
    ...rest
  },
) {
  const v = value ?? '';
  const words = /** @type {Fill[]} */ (shown
    ? [
      min != null && !noun
        ? { text: 'min', value: String(min), label: `Min: ${format(min)}` }
        : null,
      reset
        ? { text: 'default', value: reset.value, label: `Use the default: ${reset.label}` }
        : null,
      max != null
        ? noun
          ? { text: 'all', value: String(max), label: `All: ${format(max)} ${noun}` }
          : { text: 'max', value: String(max), label: `Max: ${format(max)}` }
        : null,
      ...fill,
    ].filter((x) => x !== null)
    : []);
  const clears = clear && v !== '';
  if (!clear && !words.length) {
    return html`<${Input} value=${v} onInput=${onInput} bad=${bad} ...${rest} />`;
  }
  const ends = clears
    ? html`<span class="value-ends"><button type="button" class="icon-btn" aria-label="Clear"
        data-tip="Clear" onClick=${(/** @type {any} */ e) => fillIn(e, '', onInput)}><${Icon}
          name="x" /></button></span>`
    : null;
  const bar = words.length ? fillWords(words, v, onInput) : null;
  return html`
    <span
      class="value-input"><span class=${'value-in' +
        (clears
          ? ' ends-1'
          : '')}><${Input} value=${v} onInput=${onInput} bad=${bad} ...${rest} />${ends}</span>${bar}</span>
  `;
}

/**
 * A value filled in, and the focus to its field: the button may go, or go off, under it.
 * @param {any} e @param {string} to @param {(v: string) => void} onInput
 */
function fillIn(e, to, onInput) {
  const field = /** @type {HTMLElement | null} */ (e.currentTarget.closest('.value-input')
    ?.querySelector('input, .picker'));
  onInput(to);
  field?.focus();
}

/**
 * The words under a field that fill it in (R3.11), a dot between each, each off while the field
 * holds its value.
 * @param {Fill[]} words @param {string} value @param {(v: string) => void} onInput
 */
function fillWords(words, value, onInput) {
  return html`<span class="value-bar">${
    words.map((f, i) =>
      html`
        ${i
          ? html`<span class="sep" aria-hidden="true">·</span>`
          : null}<button type="button" class="link-btn" aria-label=${f.label} data-tip=${f.label}
          disabled=${value === f.value} onClick=${(/** @type {any} */ e) =>
            fillIn(e, f.value, onInput)}>${f.text}</button>
      `
    )
  }</span>`;
}

/**
 * What a typed input does with what reaches it (S12.18): a key outside its kind's characters
 * is refused and marked; a paste, or text put in whole (autofill, dictation), is cleaned first
 * and taken whole or refused whole; any change clears the mark; the value is checked when the
 * field is left, at Enter, and at Save (a form's submit asks every typed input in it,
 * `checkOnSubmit`). `mark` is the current mark; `onMark` sets it.
 * A number that groups as it is typed (`way`, S12.18.8) is typed through `typeNatural` or
 * `typeRegister`: the field shows it grouped and its value is the text without the commas.
 * @param {{ kind: string, bounds: import('./kinds.js').Bounds,
 *   format?: (n: any) => string, mark: string | null, onMark: (m: string | null) => void,
 *   onInput: (v: string) => void, onCommit?: (v: string, ok: boolean) => void,
 *   way?: import('./numbers.js').Way | null, now?: string }} p
 */
export function typedHandlers({ kind, bounds, format, mark, onMark, onInput, onCommit, way, now }) {
  const k = kindOf(kind);
  /** What the field holds: its text, less a number's grouping. @param {HTMLInputElement} el */
  const read = (el) => (way ? ungroup(el.value) : el.value);
  /** One key or paste, typed as the field's way takes it. @param {HTMLInputElement} el @param {import('./numbers.js').Op} op */
  const type = (el, op) => {
    if (!way) return;
    const end = el.value.length;
    const next = (way.entry === 'register' ? typeRegister : typeNatural)(
      { text: el.value, start: el.selectionStart ?? end, end: el.selectionEnd ?? end },
      op,
      way,
    );
    if (next.refused) {
      onMark(next.refused);
      el.setAttribute('data-tip', next.refused);
      showTip(el);
      return;
    }
    el.value = next.text;
    el.setSelectionRange(next.start, next.end);
    if (mark) hideTip();
    onMark(null);
    onInput(ungroup(next.text));
  };
  const refuse = (/** @type {HTMLElement} */ el) => {
    const why = says(k, bounds);
    onMark(why);
    el.setAttribute('data-tip', why);
    showTip(el);
  };
  /** Put text in at the selection, cleaned, or refuse it whole. @param {HTMLInputElement} el @param {string} text */
  const put = (el, text) => {
    const clean = cleanPaste(k, bounds, text);
    if (clean === null) return refuse(el);
    if (way) {
      // A paste is a whole value (S12.18.8.3): a register's is read as an amount, not as cents.
      if (way.entry === 'register') {
        // Text that doesn't read as an amount stays as it is, marked when the field is left.
        el.value = k.read(clean) ? clean : shownText(clean, way);
        el.setSelectionRange(el.value.length, el.value.length);
        onMark(null);
        hideTip();
        onInput(ungroup(el.value));
      } else type(el, { insert: clean });
      return;
    }
    const end = el.value.length;
    el.setRangeText(clean, el.selectionStart ?? end, el.selectionEnd ?? end, 'end');
    onMark(null);
    hideTip();
    onInput(el.value);
  };
  const commit = (/** @type {string} */ v) => {
    const m = check(k, bounds, v, format, now);
    onMark(m);
    onCommit?.(v, !m);
    return m;
  };
  return {
    'data-kind': kind,
    onBeforeInput: (/** @type {InputEvent} */ e) => {
      const el = /** @type {HTMLInputElement} */ (e.currentTarget);
      if (
        way && (e.inputType === 'deleteContentBackward' || e.inputType === 'deleteContentForward')
      ) {
        e.preventDefault();
        type(el, e.inputType === 'deleteContentBackward' ? { back: true } : { forward: true });
        return;
      }
      if (!k.chars || !e.data) return;
      if (e.inputType !== 'insertText' && e.inputType !== 'insertReplacementText') return;
      if (accepts(k, bounds, e.data)) {
        if (way) {
          e.preventDefault();
          // A key is typed; text put in whole (autofill, dictation) is a whole value, as a
          // paste is (S12.18.2).
          if ([...e.data].length > 1) put(el, e.data);
          else type(el, { insert: e.data });
        }
        return;
      }
      e.preventDefault();
      // One key is refused; more at once is put in as a paste is.
      if ([...e.data].length > 1) put(el, e.data);
      else refuse(el);
    },
    onPaste: (/** @type {ClipboardEvent} */ e) => {
      if (!k.chars) return;
      e.preventDefault();
      put(
        /** @type {HTMLInputElement} */ (e.currentTarget),
        e.clipboardData?.getData('text') ?? '',
      );
    },
    onDrop: (/** @type {DragEvent} */ e) => {
      if (k.chars) e.preventDefault();
    },
    onInput: (/** @type {string} */ v) => {
      if (mark) hideTip();
      onMark(null);
      // What reaches here past the keys above (a word deleted, a cut, an undo) is read again.
      onInput(way ? ungroup(v).replace(/[^\d.-]/g, '') : v);
    },
    onBlur: (/** @type {any} */ e) => {
      const el = /** @type {HTMLInputElement} */ (e.currentTarget);
      if (way && way.entry === 'natural') {
        const pad = padded(el.value, way);
        if (pad !== el.value) {
          el.value = pad;
          onInput(ungroup(pad));
        }
      }
      commit(read(el));
    },
    onKeyDown: (/** @type {KeyboardEvent} */ e) => {
      if (e.key === 'Enter') commit(read(/** @type {HTMLInputElement} */ (e.currentTarget)));
    },
    'onmk-check': (/** @type {CustomEvent} */ e) => {
      if (commit(read(/** @type {HTMLInputElement} */ (e.currentTarget)))) e.detail.marked = true;
    },
  };
}

/**
 * A field for one kind of value (S12.18): an amount, a quantity, a percent, a count, a
 * duration, a date, a time of day, a web address or text, over `<ValueInput>`'s controls.
 * `min` and `max` bound it (and give Min, Max or All; a date's bound its calendar instead);
 * `above` (a value it must be more than) and `atMost` bound it with no button; a field takes a
 * negative only where its least allows one, or `negative` says so. `mark` is a mark the screen
 * sets (a bound another field sets), shown as this field's own are: a red border and a tooltip.
 * `onCommit` hears the value when the field is left or Enter is pressed, with whether it
 * passed: a field with no Save takes it then.
 *
 * An amount or a quantity groups as it is typed (S12.18.8): `entry` says how (`register` for
 * dollars, `natural` for the rest, as its kind has it; `none` types it as text), and `places`
 * how many places it has. `prefix` and `suffix` are its unit, shown in the field (S12.18.9):
 * an amount's `$` is its kind's, `prefix={null}` leaves it out. A date's `today` and `tomorrow`
 * are in its `timezone`, its part of the page's (`Formats`), or the person's.
 * @param {{ kind?: string, value: string, onInput: (v: string) => void,
 *   onCommit?: (v: string, ok: boolean) => void, mark?: string | null, negative?: boolean,
 *   above?: number | string, atMost?: number | string, min?: number | string, max?: number | string, noun?: string, format?: (n: any) => string,
 *   clear?: boolean, reset?: { value: string, label: string }, fill?: Fill[], bad?: boolean,
 *   entry?: 'natural' | 'register' | 'none', places?: number | null, prefix?: string | null,
 *   suffix?: string | null, readonly?: boolean, timezone?: string, [k: string]: any }} p
 */
export function TypedInput(
  {
    kind = 'text',
    value,
    onInput,
    onCommit,
    mark: outer,
    negative,
    above,
    atMost,
    bad,
    readonly,
    entry,
    timezone,
    places,
    prefix,
    suffix,
    ...rest
  },
) {
  const [mark, setMark] = useState(/** @type {string | null} */ (null));
  const k = kindOf(kind);
  if (useReading(readonly)) {
    // Read, the value as its kind shows it; a web address is a link. Its controls go: they
    // fill in what is typed.
    const { id, style, 'aria-label': label, 'aria-describedby': described } = rest;
    const text = readBlank(readText(kind, value, rest.format), rest.placeholder);
    return html`
      <${ReadValue} text=${text} id=${id} style=${style} aria-label=${label}
        aria-describedby=${described} data-help=${rest['data-help']}
        href=${kind === 'url' && !k.read(String(value ?? '').trim()) ? value : null}
        external=${kind === 'url'} />
    `;
  }
  const least = above ?? rest.min;
  const bounds = {
    negative: negative ?? (least == null || Number(least) < 0),
    min: rest.min,
    max: rest.max,
    above,
    atMost,
  };
  const shown = mark || outer || null;
  const how = entry ?? k.entry;
  /** @type {import('./numbers.js').Way | null} */
  const way = how && how !== 'none' && k.numeric
    ? {
      entry: how,
      places: places !== undefined ? places : k.places ?? null,
      negative: !!bounds.negative,
    }
    : null;
  // Today where this field is: its own time zone, its part of the page's, or the person's.
  const now = useFormats({ timezone }).today();
  const handlers = typedHandlers({
    kind,
    bounds,
    format: rest.format,
    mark,
    onMark: setMark,
    onInput,
    onCommit,
    way,
    now,
  });
  // The mark is the field's tooltip, and its description for a screen reader.
  const marked = {
    bad: bad || !!shown,
    'data-tip': shown || undefined,
    'aria-description': shown || undefined,
    'aria-invalid': shown || bad || rest['aria-invalid'] ? 'true' : undefined,
  };
  if (kind === 'date' || kind === 'time') {
    // Typed as people write them (S12.18.10, S12.18.11); a date's bounds bound its calendar.
    // Its **default** and other values to fill in are words under it, as any field's (R3.11).
    const { min, max, clear: _c, reset, fill = [], noun: _n, format: _fm, type: _t, ...pass } =
      rest;
    const C = kind === 'date' ? DateInput : TimeInput;
    const control = html`
      <${C} value=${value} min=${min} max=${max} today=${kind === 'date' ? now : undefined}
        ...${pass} ...${handlers}
        onBeforeInput=${undefined} onPaste=${undefined} onDrop=${undefined} ...${marked} />
    `;
    const words = /** @type {Fill[]} */ ([
      reset
        ? { text: 'default', value: reset.value, label: `Use the default: ${reset.label}` }
        : null,
      ...fill,
    ].filter((x) => x !== null));
    if (!words.length) return control;
    return html`<span class="value-input"><span class="value-in">${control}</span>${
      fillWords(words, String(value ?? ''), handlers.onInput)
    }</span>`;
  }
  if (way) {
    const unit = prefix === undefined ? k.prefix : prefix;
    return html`
      <${ValueInput} value=${shownText(value ?? '', way)} inputmode=${k.inputmode} num=${true}
        prefix=${unit || undefined} suffix=${suffix || undefined} ...${rest} ...${handlers}
        ...${marked} />
    `;
  }
  return html`
    <${ValueInput} value=${value} inputmode=${k.inputmode} prefix=${prefix || undefined}
      suffix=${suffix || undefined} num=${!!suffix || !!prefix} ...${rest} ...${handlers}
      ...${marked} />
  `;
}

/**
 * A number held as its caller asks (S17.3.10.2): `valueType` `dec` (an exact decimal's text, the
 * default), `number` (a JS number in whole units: refused past 15 significant digits) or
 * `minor` (a BigInt of the smallest unit, `minorDigits` places below a whole one). `show` is
 * how many places what is shown and typed sits from what is held: bitcoin held in BTC and
 * shown in sats is 8; held in sats and shown in BTC, with `minor` and 8 `minorDigits`, 0.
 * `onChange` hears what is held, or null for a blank; text that can't be held yet is kept and
 * marked. `bitcoin` makes it a bitcoin amount (held in BTC, or in sats with `minor`), typed and
 * shown in its `bitcoinUnit`, its part of the page's (`Formats`), or the person's, with that
 * unit after it. The rest is `<TypedInput>`'s (a `quantity` by default).
 * @param {{ value: any, onChange: (v: any) => void, valueType?: 'dec' | 'number' | 'minor',
 *   minorDigits?: number, show?: number, kind?: string, bitcoin?: boolean,
 *   bitcoinUnit?: 'btc' | 'sats', [k: string]: any }} p
 */
export function NumberInput(
  {
    value,
    onChange,
    valueType,
    minorDigits,
    show,
    kind = 'quantity',
    bitcoin,
    bitcoinUnit,
    ...rest
  },
) {
  const unit = useFormats({ bitcoinUnit }).bitcoinUnit;
  const sats = !!bitcoin && unit === 'sats';
  const held = {
    valueType,
    minorDigits: minorDigits ?? (bitcoin ? 8 : undefined),
    show: show ?? (bitcoin ? (sats ? 8 : 0) : undefined),
  };
  // Typed to the places what is held has, and no more (S12.18.8): sats are whole.
  const places = rest.places !== undefined
    ? rest.places
    : held.minorDigits != null && valueType !== 'number'
    ? Math.max(0, held.minorDigits - (held.show ?? 0))
    : undefined;
  const suffix = rest.suffix ?? (bitcoin ? (sats ? 'sats' : 'BTC') : undefined);
  const [text, setText] = useState(() => textOf(value, held));
  const [mark, setMark] = useState(/** @type {string | null} */ (null));
  // What this field last said it holds: a value the caller sets otherwise is shown afresh, and
  // so is one shown another way (the bitcoin unit changed).
  const sent = useRef(/** @type {any} */ (value));
  const way = useRef(`${held.show}|${held.minorDigits}`);
  if (
    String(value ?? '') !== String(sent.current ?? '') ||
    way.current !== `${held.show}|${held.minorDigits}`
  ) {
    sent.current = value;
    way.current = `${held.show}|${held.minorDigits}`;
    const t = textOf(value, held);
    if (t !== text) setText(t);
  }
  const why = valueType === 'number'
    ? msg.text('digits-too-many', { n: 15 })
    : msg.text('places-too-many', { n: (held.minorDigits ?? 0) - (held.show ?? 0) });
  return html`
    <${TypedInput} kind=${kind} value=${text} mark=${mark || rest.mark} onInput=${(
      /** @type {string} */ t,
    ) => {
      setText(t);
      const v = valueOf(t, held);
      if (v === undefined && /^-?\d+(\.\d*)?$/.test(t)) {
        setMark(why);
        return;
      }
      setMark(null);
      if (v === undefined) return;
      sent.current = v;
      onChange(v);
    }}
      ...${rest} suffix=${suffix} places=${places} />
  `;
}

/**
 * A small whole number stepped up and down (a few months, a gap limit, contracts): the field,
 * and at its right end a pair of chevrons that step it by `step`, as ↑ and ↓ do (Page Up and
 * Page Down by ten steps), held within `min` and `max`, each chevron off at its end; a step
 * lands on a multiple of `step` (37 ↑ by 5 is 40). A blank steps from `min` (or 0). The focus stays in the field; what is typed is checked as a count's
 * is. The rest is `<TypedInput>`'s.
 * @param {{ value: string, onInput: (v: string) => void, min?: number, max?: number,
 *   step?: number, id?: string, [k: string]: any }} p
 */
export function SpinInput({ value, onInput, min, max, step = 1, ...rest }) {
  if (useReading(rest.readonly)) {
    return html`<${TypedInput} kind="count" value=${value} onInput=${onInput} ...${rest} />`;
  }
  const n = /^-?\d+$/.test(String(value ?? '').trim()) ? Number(value) : null;
  const held = (/** @type {number} */ x) =>
    Math.min(max ?? Infinity, Math.max(min ?? -Infinity, x));
  /** By a number of steps, landing on a multiple of the step (37 ↑ by 5 is 40), within the
   * bounds; a blank steps from the least. @param {number} by */
  const stepBy = (by) => {
    if (n === null) return onInput(String(held(min ?? 0)));
    const k = Math.round(by / step);
    onInput(String(held((k > 0 ? Math.floor(n / step) : Math.ceil(n / step)) * step + k * step)));
  };
  /** A chevron clicked: a step, and the focus in the field. @param {any} e @param {number} by */
  const click = (e, by) => {
    stepBy(by);
    /** @type {HTMLElement | null} */ (e.currentTarget.closest('.spin-in')?.querySelector('input'))
      ?.focus();
  };
  const atMost = max != null && n !== null && n >= max;
  const atLeast = min != null && n !== null && n <= min;
  const keep = (/** @type {MouseEvent} */ e) => e.preventDefault();
  return html`
    <span class="spin-in"
      onKeyDown=${(/** @type {KeyboardEvent} */ e) => {
        const by =
          { ArrowUp: step, ArrowDown: -step, PageUp: 10 * step, PageDown: -10 * step }[e.key];
        if (by === undefined || e.altKey || e.ctrlKey || e.metaKey) return;
        e.preventDefault();
        stepBy(by);
      }}><${TypedInput} kind="count" value=${value} onInput=${onInput} words=${false}
          negative=${min == null || min < 0} min=${min} max=${max} role="spinbutton"
          aria-valuenow=${n ??
            undefined} aria-valuemin=${min} aria-valuemax=${max} ...${rest} /><span
          class="spin-btns"><button type="button" class="up" tabindex="-1" disabled=${atMost}
            aria-label=${`Up ${step}`} data-tip=${`Up ${step} (↑)`} onMouseDown=${keep}
            onClick=${(/** @type {any} */ e) =>
              click(e, step)}><${Icon} name="chev" /></button><button type="button"
            class="down" tabindex="-1" disabled=${atLeast} aria-label=${`Down ${step}`}
            data-tip=${`Down ${step} (↓)`} onMouseDown=${keep} onClick=${(/** @type {any} */ e) =>
              click(e, -step)}><${Icon} name="chev" /></button></span></span>
  `;
}

/**
 * A count from 1 to `max`, empty until one is typed, with **All** right after it (R3.11).
 * @param {{ value: string, onInput: (v: string) => void, max: number, noun: string,
 *   id?: string }} p
 */
export function CountInput({ value, onInput, max, noun, ...rest }) {
  return html`
    <${TypedInput} kind="count" value=${value} onInput=${onInput} min=${1} max=${max}
      noun=${noun} ...${rest} />
  `;
}

/** An option's name alone and the amount it names (S12.3). @typedef {{ name: string, amount: string }} Priced */

/** An amount as an option's words write it: `$2,400`, `-$12.50`. */
const AMOUNT_IN = /-?\$[\d,]+(?:\.\d+)?/;

/**
 * A list to choose one from: the kit's picker (S12.18.16), never the browser's own. Read, the
 * chosen option's words in the list's place; one naming a record with a page of its own (an
 * account, a budget) is a link to it, when it is among the options, so one the reader may open.
 * `clear` gives it a ×, left of its chevron, that clears it back to its blank. `reset` gives it
 * a **default** word under it, as a typed field's (R3.11).
 * An option that names an amount gives a third part, its name alone and the amount: the option
 * keeps its words and draws the amount in them as every amount is drawn, blurred while privacy
 * mode is on (S12.3.2).
 * @param {{ value: any, onChange: (v: string) => void,
 *   options: ([string, string] | [string, string, Priced] | string | import('./picker.js').Option)[],
 *   id?: string, readonly?: boolean, clear?: boolean,
 *   reset?: { value: string, label: string }, server?: import('./picker.js').Server,
 *   [k: string]: any }} p
 * With `server`, the options are its own first, then a list the server holds (S12.18.16.5).
 */
export function Select({ value, onChange, options, readonly, clear, reset, server, ...rest }) {
  const reading = useReading(readonly);
  const hidden = amountsHidden.value;
  /** @type {import('./picker.js').Option[]} */
  const listed = options.map((o) => {
    // A plain value (a word, a year) is its own words; an object is an option already.
    if (!Array.isArray(o)) {
      return o !== null && typeof o === 'object' ? o : { value: String(o), label: String(o) };
    }
    const [v, l, priced] = o;
    if (!priced) return { value: String(v), label: String(l) };
    // Its words as they are, the amount in them drawn as an amount, blurred in privacy mode.
    const m = AMOUNT_IN.exec(l);
    const amt = html`<span class="pick-amount"><${Amt} v=${priced.amount} /></span>`;
    return {
      value: String(v),
      label: l,
      draw: m
        ? html`${l.slice(0, m.index)}${amt}${l.slice(m.index + m[0].length)}`
        : html`${priced.name} ${amt}`,
    };
  });
  if (reset && !reading) {
    const words = [{
      text: 'default',
      value: reset.value,
      label: `Use the default: ${reset.label}`,
    }];
    const inner = html`
      <${Select} value=${value} onChange=${onChange} options=${options}
        clear=${clear} ...${rest} />
    `;
    // With `clear` the list comes in its own box already.
    return html`<span class="value-input">${
      clear ? inner : html`<span class="value-in sel">${inner}</span>`
    }${fillWords(words, String(value ?? ''), onChange)}</span>`;
  }
  if (reading) {
    const v = String(value ?? '');
    const chosen = options.map((o) => (Array.isArray(o) ? o : null)).find((o) => o?.[0] === v);
    // A group's own included (a subcategory).
    const flat = (/** @type {import('./picker.js').Option[]} */ os) =>
      os.flatMap((o) => [o, ...flat(o.children ?? [])]);
    const plain = flat(listed).find((o) => o.value === v);
    // A blank reads as blank, whatever its option says ("None", "Choose…").
    // One from a list the server holds: its words asked of the server.
    if (server && v && !plain) {
      return html`
        <${ServerWords} server=${server} value=${v} id=${rest.id} style=${rest.style}
          aria-label=${rest['aria-label']} data-help=${rest['data-help']} />
      `;
    }
    const text = v === ''
      ? '—'
      : plain
      ? (hidden && chosen?.[2] ? chosen[2].name : chosen?.[1] ?? plain.shown ?? plain.label) ||
        '—'
      : 'Not shared with you';
    const read = html`
      <${ReadValue} text=${text} select href=${plain ? told.pageOf(v) : null} id=${rest.id}
        style=${rest.style} aria-label=${rest['aria-label']}
        aria-describedby=${rest['aria-describedby']} data-help=${rest['data-help']} />
    `;
    const priced = hidden ? chosen?.[2] : undefined;
    return priced
      ? html`
        <span
          class="sel-priced">${read}<span class="sel-amount small dim"><${Amt} v=${priced
            .amount} /></span></span>
      `
      : read;
  }
  const picker = server
    ? html`
      <${ServerPicker} value=${value ?? ''} onChange=${onChange} lead=${listed} server=${server}
        ...${rest} />
    `
    : html`
      <${Picker} value=${value ?? ''} onChange=${onChange} options=${listed} ...${rest} />
    `;
  // × clears it back to its blank (`clear`, while it holds something), left of its chevron.
  if (!clear || value == null || value === '') {
    return clear ? html`<span class="value-in sel">${picker}</span>` : picker;
  }
  return html`<span class="value-in sel ends-1">${picker}<span class="value-ends"><button
      type="button" class="icon-btn" aria-label="Clear" data-tip="Clear"
      onClick=${(/** @type {any} */ e) => {
    const field = /** @type {HTMLElement | null} */ (e.currentTarget.closest('.value-in')
      ?.querySelector('.picker'));
    onChange('');
    field?.focus();
  }}><${Icon} name="x" /></button></span></span>`;
}

/**
 * A value from a list the server holds, read: its words, asked of the server once.
 * @param {{ server: import('./picker.js').Server, value: string, [k: string]: any }} p
 */
function ServerWords({ server, value, ...rest }) {
  const [words, setWords] = useState(/** @type {string | null} */ (null));
  useEffect(() => {
    server.words(value).then(setWords, () => setWords('Not shared with you'));
  }, [value]);
  return html`<${ReadValue} text=${words ?? '…'} select ...${rest} />`;
}

/**
 * A switch: a button with role=switch. `why` shows it off, saying why (S12.19.1): it stays in
 * reach of the keyboard and its tooltip gives the reason.
 * One switch per row of a table names its heading with help, keeping a unique id.
 * Read, its footprint holds a check or a dash, never a live switch (S12.18.6).
 * @param {{ on: boolean, onChange: (v: boolean) => void, label: string, id?: string,
 *   disabled?: boolean, help?: string, why?: string | null, readonly?: boolean }} p
 */
export function Switch({ on, onChange, label, id, disabled, help, why, readonly }) {
  const ids = useContext(IdPrefix);
  if (useReading(readonly)) {
    return html`
      <span class=${'switch read' + (on ? ' on' : '')} role="switch" aria-readonly="true"
        aria-checked=${on ? 'true' : 'false'} aria-label=${label} tabindex="0"
        id=${ids + (help ? 'x-' : 'f-') + (id || slug(label))} data-help=${help}><${Icon}
        name=${on ? 'check' : 'minus'} /></span>
    `;
  }
  return html`
    <button type="button" class=${'switch' + (on ? ' on' : '')} role="switch"
      aria-checked=${on ? 'true' : 'false'} aria-label=${label} id=${ids + (help ? 'x-' : 'f-') +
        (id || slug(label))} data-help=${help}
      disabled=${disabled}
      aria-disabled=${why ? 'true' : undefined} data-tip=${why || undefined}
      aria-description=${why || undefined} onClick=${() => why || onChange(!on)}></button>
  `;
}

/**
 * A row with a label and a switch, as Settings and account forms use. `why` shows the switch
 * off, saying why, as its tooltip (S12.19.1).
 * @param {{ label: string, hint?: string, on: boolean, onChange: (v: boolean) => void,
 *   disabled?: boolean, readonly?: boolean, why?: string | null }} p
 */
export function SwitchRow({ label, hint, on, onChange, disabled, readonly, why }) {
  return html`
    <div
      class="list-item"><span class="grow">${label}${hint
        ? html`<div class="small dim">${hint}</div>`
        : null}</span><${Switch} on=${on} onChange=${onChange} label=${label} disabled=${disabled}
          readonly=${readonly} why=${why} /></div>
  `;
}

/**
 * An acknowledgment the person ticks (S12.15.8.4): a checkbox carrying a promise ("I've saved
 * the recovery codes"), which holds the dialog's Done off until it is ticked (`KEPT_FIRST`). A
 * setting that is on or off is a switch instead.
 * @param {{ label: string, id: string, on: boolean, onChange: (v: boolean) => void }} p
 */
export function Acknowledge({ label, id, on, onChange }) {
  const ids = useContext(IdPrefix);
  return html`
    <label class="list-item acknowledge" style=${{
      cursor: 'pointer',
    }}><input type="checkbox" id=${ids + 'f-' + id}
      checked=${on} onChange=${(/** @type {any} */ e) =>
        onChange(e.currentTarget.checked)} /><span class="grow">${label}</span></label>
  `;
}

/** Why a dialog's Done is off before its acknowledgment is ticked (S12.15.8.4). */
export const KEPT_FIRST = 'Tick the box once they are kept';

/**
 * A segmented choice, such as None · Read · Write.
 * Read, the chosen one's words. `off` shows a choice off for now, its tooltip saying why
 * (S12.19.1): a gift in a plan can't be received.
 * @param {{ value: string, onChange: (v: string) => void, options: [string, string][],
 *   label: string, disabled?: string[], readonly?: boolean, off?: { [v: string]: string } }} p
 */
export function Seg({ value, onChange, options, label, disabled = [], readonly, off = {} }) {
  if (useReading(readonly)) {
    const chosen = options.find(([v]) => v === value);
    return html`<${ReadValue} text=${chosen ? chosen[1] : '—'} aria-label=${label} />`;
  }
  return html`<div class="seg" role="radiogroup" aria-label=${label}>${
    options.map(([v, l]) =>
      html`
        <button type="button" role="radio" aria-checked=${value === v ? 'true' : 'false'}
          class=${value === v ? 'on' : ''} disabled=${disabled.includes(v)}
          aria-disabled=${off[v] ? 'true' : undefined} data-tip=${off[v] || undefined}
          aria-description=${off[v] || undefined}
          onClick=${() => off[v] || onChange(v)}>${l}</button>
      `
    )
  }</div>`;
}

/**
 * The server's refusal of the form as a whole, or of fields this form doesn't show.
 * @param {{ error: any, shown?: string[] }} p
 */
export function FormError({ error, shown = [] }) {
  if (!error) return null;
  const errs = (error.errors || []).filter((/** @type {any} */ e) => !shown.includes(e.field));
  // Away from their fields, each names its field where its words don't (S12.15.4).
  const text = errs.length
    ? errs.map((/** @type {any} */ e, /** @type {number} */ i) =>
      html`${i ? ' ' : ''}${said(awayFrom({ field: e.field, message: refusal(e) }))}`
    )
    : error.message;
  if (error.errors?.length && !errs.length) return null;
  const codes = errs.map((/** @type {any} */ e) => e.code).filter(Boolean).join(' ') ||
    error.code || undefined;
  return html`<div class="notice bad" role="alert" data-code=${codes}>${text}${
    error.errorId ? html`${' '}<span class="small dim">(${error.errorId})</span>` : null
  }</div>`;
}

/**
 * The refusal at a field from an ApiError, if any: every problem found there, listed when
 * there are several (S12.15.4).
 * @param {any} error
 * @param {string} field
 */
export function errAt(error, field) {
  const at = (error?.errors || []).filter((/** @type {any} */ x) => x.field === field);
  return at.length ? problems(at.map(refusal)) : null;
}
