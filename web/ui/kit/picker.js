// The picker (requirements S12.18.16): one value chosen from a list, the kit's own in place of
// the browser's. Its field is a combobox that keeps the focus; its options open below it (above
// where the window has more room) as a list without a header (S12.20.18), drawn by a host beside
// the dialogs, so a dialog's picker opens over the page as a menu does. Type down moves the
// highlight; groups (a category's subcategories) open with → and close with ←.
import { signal } from '@preact/signals';
import { useEffect, useMemo, useRef, useState } from 'preact/hooks';
import { html } from './html.js';
import { Icon } from './icon.js';
import { heldRows } from './grid/source.js';
import { MAX_ROWS, useTypeDown, withMark } from './typing.js';

/**
 * An option: its value, its words (what type down matches), what it is drawn as where that is
 * more than its words (an amount beside them), what the field shows once it is chosen where
 * that is more (a subcategory's path), and its own options under it (a group).
 * @typedef {{ value: string, label: string, draw?: any, shown?: string, children?: Option[] }} Option
 */

/** A row of the list: an option and how deep it sits. @typedef {{ o: Option, depth: number, group: boolean }} Row */

/** The list's own module (its virtual rows), read the first time a picker opens. */
const listModule = signal(/** @type {null | typeof import('./grid/list.js')} */ (null));
const loadRows = () => {
  if (!listModule.value) import('./grid/list.js').then((m) => (listModule.value = m));
};

/** The open picker's list, drawn by the host. */
const shown = signal(/** @type {null | { owner: object, draw: () => any }} */ (null));

/** Draws the open picker's list: kept beside the dialogs, as the menu's host is. */
export function PickerHost() {
  return shown.value ? shown.value.draw() : null;
}

let uids = 0;

/** The rows shown: each option, and a group's own under it while it is open. @param {Option[]} options @param {Set<string>} opened */
export function rowsOf(options, opened, depth = 0) {
  /** @type {Row[]} */
  const out = [];
  for (const o of options) {
    const group = !!o.children?.length;
    out.push({ o, depth, group });
    if (group && opened.has(o.value)) out.push(...rowsOf(o.children ?? [], opened, depth + 1));
  }
  return out;
}

/** Every option, groups' own included, in order. @param {Option[]} options @returns {{ o: Option, path: string[] }[]} */
function everyOption(options, path = /** @type {string[]} */ ([])) {
  return options.flatMap((o) => [
    { o, path },
    ...everyOption(o.children ?? [], [...path, o.value]),
  ]);
}

/**
 * @param {{ value: string, onChange: (v: string) => void, options: Option[], id?: string,
 *   label?: string, disabled?: boolean, class?: string, style?: any, placeholder?: string,
 *   keepsEnter?: boolean,
 *   [k: string]: any }} p
 */
export function Picker(p) {
  const { value, onChange, options } = p;
  const listId = useMemo(() => `pick${++uids}`, []);
  const field = useRef(/** @type {HTMLButtonElement | null} */ (null));
  const owner = useMemo(() => ({}), []);
  const [open, setOpen] = useState(false);
  const [opened, setOpened] = useState(/** @type {Set<string>} */ (new Set()));
  const [active, setActive] = useState(-1);
  const all = useMemo(() => everyOption(options), [options]);
  const rows = useMemo(() => rowsOf(options, opened), [options, opened]);
  const chosen = all.find((x) => x.o.value === String(value ?? ''))?.o;
  /** Opens a group holding option `v`, so type down or the chosen one can show it. @param {string} v */
  const reveal = (v) => {
    const path = all.find((x) => x.o.value === v)?.path ?? [];
    if (path.every((g) => opened.has(g))) return rowsOf(options, opened);
    const next = new Set([...opened, ...path]);
    setOpened(next);
    return rowsOf(options, next);
  };
  const typed = useTypeDown({
    count: all.length,
    // Type down goes through every option, a closed group's too (S12.18.16.2): its places are
    // those of every option in order, mapped onto the rows shown as it lands.
    wordsAt: (i) => all[i]?.o.label,
    active: Math.max(0, all.findIndex((x) => x.o === rows[active]?.o)),
    setActive: (i) => {
      const v = all[i].o.value;
      const now = reveal(v);
      setActive(now.findIndex((r) => r.o.value === v));
    },
  });
  // Typed-down places are in every option's order; the list marks the one highlighted.
  const markAt = (/** @type {number} */ i) =>
    i === active ? typed.mark(all.findIndex((x) => x.o === rows[i]?.o)) : 0;

  // Shown off (`disabled`, or `aria-disabled` where it keeps the focus for its tooltip):
  // it doesn't open.
  const off = !!p.disabled || p['aria-disabled'] === true || p['aria-disabled'] === 'true';
  const show = () => {
    if (off) return;
    loadRows();
    // Every group opens with the list: all its options in reach of the keys and the pointer.
    const every = new Set(all.filter((x) => x.o.children?.length).map((x) => x.o.value));
    setOpened(every);
    const now = rowsOf(options, every);
    setActive(Math.max(0, now.findIndex((r) => r.o.value === chosen?.value)));
    typed.reset();
    setOpen(true);
  };
  const hide = () => {
    setOpen(false);
    typed.reset();
  };
  const pick = (/** @type {Row} */ r) => {
    hide();
    if (r.o.value !== String(value ?? '')) onChange(r.o.value);
    field.current?.focus();
  };
  /** @param {KeyboardEvent} e */
  const onKey = (e) => {
    const k = e.key;
    if (!open) {
      // In a grid's cell, Enter keeps the cell's change (S12.20.13): it passes on.
      if (k === 'Enter' && p.keepsEnter) return;
      if (['ArrowDown', 'ArrowUp', 'Enter', ' '].includes(k)) {
        e.preventDefault();
        show();
      }
      return;
    }
    const step = (/** @type {number} */ to) => {
      e.preventDefault();
      typed.reset();
      setActive(Math.max(0, Math.min(rows.length - 1, to)));
    };
    if (k === 'ArrowDown') return step(active + 1);
    if (k === 'ArrowUp') return step(active - 1);
    if (k === 'Home') return step(0);
    if (k === 'End') return step(rows.length - 1);
    if (k === 'PageDown') return step(active + MAX_ROWS);
    if (k === 'PageUp') return step(active - MAX_ROWS);
    const r = rows[active];
    if (k === 'ArrowRight' && r?.group && !opened.has(r.o.value)) {
      e.preventDefault();
      typed.reset();
      return setOpened(new Set([...opened, r.o.value]));
    }
    if (k === 'ArrowLeft' && r) {
      e.preventDefault();
      typed.reset();
      // Closes the group, or goes up to the group holding it.
      if (r.group && opened.has(r.o.value)) {
        const next = new Set(opened);
        next.delete(r.o.value);
        return setOpened(next);
      }
      for (let i = active - 1; i >= 0; i--) {
        if (rows[i].depth < r.depth) return setActive(i);
      }
      return;
    }
    if (k === 'Enter') {
      e.preventDefault();
      if (r) pick(r);
      return;
    }
    if (k === 'Escape') {
      e.preventDefault();
      e.stopPropagation();
      return hide();
    }
    if (k === 'Tab') return hide();
    if (typed.key(e)) e.preventDefault();
  };

  // The list, drawn by the host while open, below the field or above where there's more room.
  useEffect(() => {
    if (!open) {
      if (shown.value?.owner === owner) shown.value = null;
      return;
    }
    const at = field.current?.getBoundingClientRect();
    if (!at) return;
    const below = innerHeight - at.bottom - 8, above = at.top - 8;
    const up = below < Math.min(rows.length, MAX_ROWS) * 34 && above > below;
    const room = (up ? above : below) - 6;
    shown.value = {
      owner,
      draw: () => {
        const Rows = listModule.value?.Rows;
        return !Rows ? null : html`
          <div class="picker-pop" onMouseDown=${(/** @type {MouseEvent} */ e) =>
            e.preventDefault()} style=${{
            left: `${at.left}px`,
            minWidth: `${at.width}px`,
            ...(up ? { bottom: `${innerHeight - at.top + 2}px` } : { top: `${at.bottom + 2}px` }),
          }}>
            <${Rows} id=${listId} role="listbox" labelledBy=${fieldId}
              source=${heldRows(rows)} rowKey=${(/** @type {Row} */ r) => r.o.value}
              active=${active} room=${room} mark=${markAt}
              chosen=${(/** @type {Row} */ r) => r.o.value === String(value ?? '')}
              onHover=${(/** @type {number} */ i) => setActive(i)}
              onPick=${(/** @type {number} */ _i, /** @type {Row} */ r) => pick(r)}
              draw=${(/** @type {Row} */ r, /** @type {number} */ n) =>
                html`
                  <span class="pick-row"
                    style=${{ paddingLeft: `${r.depth * 16}px` }}>${r.group
                      ? html`<span class="pick-tw" aria-hidden="true">${
                        opened.has(r.o.value) ? '▾' : '▸'
                      }</span>`
                      : null}<span class="pick-words">${r.o.draw ??
                      withMark(r.o.label, n)}</span></span>
                `} />
          </div>
        `;
      },
    };
  });
  useEffect(() => () => {
    if (shown.value?.owner === owner) shown.value = null;
  }, []);
  // A press anywhere else closes it; the field keeps the focus, so leaving it closes it too.
  useEffect(() => {
    if (!open) return;
    const away = (/** @type {MouseEvent} */ e) => {
      const t = /** @type {Node} */ (e.target);
      if (!field.current?.contains(t) && !document.querySelector('.picker-pop')?.contains(t)) {
        hide();
      }
    };
    document.addEventListener('mousedown', away, true);
    return () => document.removeEventListener('mousedown', away, true);
  }, [open]);

  const {
    value: _v,
    onChange: _c,
    options: _o,
    label: _l,
    class: cls,
    placeholder,
    keepsEnter: _k,
    ...rest
  } = p;
  // Always an id: the list names the field it belongs to, and the field is found again by it.
  const fieldId = p.id ?? `${listId}-field`;
  return html`
    <button type="button" class=${'in picker' + (cls ? ' ' + cls : '')} role="combobox" ref=${field}
      aria-haspopup="listbox" aria-expanded=${String(open)} aria-controls=${open
        ? listId
        : undefined}
      aria-activedescendant=${open && active >= 0 && active < rows.length
        ? `${listId}-${active}`
        : undefined}
      data-value=${String(value ?? '')}
      onClick=${() => (open ? hide() : show())} onKeyDown=${onKey}
      onBlur=${() => open && hide()} ...${rest} id=${fieldId}>
      <span class="pick-shown">${chosen
        ? chosen.shown ?? chosen.draw ?? chosen.label
        : placeholder ?? ''}</span><${Icon} name="chev" cls="pick-chev" />
    </button>
  `;
}
