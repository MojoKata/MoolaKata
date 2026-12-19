// A grid's own filters as its column menu shows them (requirements S12.20.17): each column's
// Filter, a submenu by its kind, its box turning it off and on; Filters, the ones saved by name;
// which are in force, and whether a row holds to them all (a grid read whole), or the
// query a list the server holds is sent (one read a block at a time).
import { html } from '../html.js';
import { useState } from 'preact/hooks';
import { Dialog, openDialog } from '../dialog.js';
import { Field, Input } from '../fields.js';
import { confirmAction } from '../confirm.js';
import { blankFilter, clause, complete, given, matches, PERIODS, query } from './filter.js';
import { readKept, writeKept } from './kept.js';

/**
 * What a column may be filtered by, and how; a column with none has no Filter.
 * @typedef {{ kind: import('./filter.js').FilterKind, field?: string,
 *   value?: (row: any) => any, choices?: () => Choice[] }} FilterDef
 */
/** A choice's value and words; a category's subcategories under it. */
/** @typedef {{ value: string, label: string, children?: Choice[] }} Choice */
/** @typedef {Record<string, import('./filter.js').ColumnFilter>} Filters */
/** @typedef {{ name: string, filters: Filters }} Saved */

/** The filters in force, as a saved filter keeps them. @param {Filters} all */
export const inForce = (
  all,
) => /** @type {Filters} */ (Object.fromEntries(Object.entries(all).filter(([, f]) => f.on)));

/**
 * Whether a row holds to every filter in force (a grid read whole).
 * @param {Map<string, { filter?: FilterDef, value?: (row: any) => any }>} cols
 * @param {Filters} on @param {any} row @param {string} day
 */
export function keeps(cols, on, row, day) {
  for (const [id, f] of Object.entries(on)) {
    const c = cols.get(id), def = c?.filter;
    if (!def) continue;
    const v = def.value ? def.value(row) : c.value?.(row);
    if (!matches(def.kind, f, v, day)) return false;
  }
  return true;
}

/**
 * The query a list the server holds is sent (S13.8.5.3); null with no filter in force.
 * @param {Map<string, { filter?: FilterDef }>} cols @param {Filters} on
 */
export function queryOf(cols, on) {
  return query(
    Object.entries(on).flatMap(([id, f]) => {
      const def = cols.get(id)?.filter;
      return def ? [clause(def.field ?? id, def.kind, f)] : [];
    }),
  );
}

/**
 * The query a grid's kept filters make, as JSON, for a list the server holds to read with from
 * its first block (S12.20.17.8); undefined with none in force.
 * @param {string} name the grid's @param {Record<string, FilterDef>} defs its columns' filters
 */
export function keptQuery(name, defs) {
  const cols = new Map(Object.entries(defs).map(([id, filter]) => [id, { filter }]));
  const q = queryOf(cols, inForce(readKept(name).filters ?? {}));
  return q ? JSON.stringify(q) : undefined;
}

/**
 * A grid's filters set from outside before it opens (a link to it), each in force; the others
 * dropped, so it shows what the link names.
 * @param {string} name @param {Record<string, { kind: import('./filter.js').FilterKind, vals?: string[] }>} set
 */
export function startFilters(name, set) {
  writeKept(
    name,
    'filters',
    Object.fromEntries(
      Object.entries(set).map((
        [id, x],
      ) => [id, { ...blankFilter(x.kind), vals: x.vals ?? [], on: true }]),
    ),
  );
}

/** A choice's words, wherever it sits in the choices. @param {Choice[]} all @param {string} v */
export function said(all, v) {
  /** @param {Choice[]} cs @returns {string | null} */
  const find = (cs) => {
    for (const c of cs) {
      if (c.value === v) return c.label;
      const below = c.children ? find(c.children) : null;
      if (below !== null) return below;
    }
    return null;
  };
  return find(all) ?? v;
}

/** What is typed into a long list of choices' search, by column, while its menu is open. */
const finding = new Map();

/**
 * A column's Filter and the grid's Filters, as its menu's items.
 * @param {{ id: string, header: string, def: FilterDef, filters: Filters, saved: Saved[],
 *   current: () => Filters, change: (next: Filters, now: boolean) => void,
 *   applyNow: () => void, setSaved: (s: Saved[]) => void }} o
 * @returns {import('../menu.js').Item[]}
 */
export function filterItems(o) {
  const f = o.filters[o.id] ?? blankFilter(o.def.kind);
  /** A change to this column's filter: in force only once complete (S12.20.17.1). */
  // Each change from the filters as they are now, not as the menu last drew them: a key typed
  // and a press may come before it draws again.
  const set = (/** @type {Partial<typeof f>} */ part, now = true) => {
    const all = o.current();
    const next = { ...(all[o.id] ?? blankFilter(o.def.kind)), ...part };
    next.on = complete(o.def.kind, next);
    o.change({ ...all, [o.id]: next }, now);
  };
  const filter = {
    label: 'Filter',
    check: f.on,
    // Nothing given at all is the no-value filter, which only the box itself puts in force.
    why: f.on
      ? 'Turn the filter off'
      : given(f)
      ? complete(o.def.kind, f)
        ? 'Turn the filter on again'
        : 'Finish the filter to put it in force'
      : 'Keep the rows with no value',
    onToggle: () => {
      const on = !f.on && (complete(o.def.kind, f) || !given(f));
      if (on !== f.on) o.change({ ...o.filters, [o.id]: { ...f, on } }, true);
    },
    sub: () => form(o.def, o.current()[o.id] ?? f, set, o.header, o.applyNow),
  };
  const now = JSON.stringify(inForce(o.filters));
  const at = o.saved.findIndex((s) => JSON.stringify(s.filters) === now);
  const filters = {
    label: 'Filters',
    icon: 'bookmark',
    sub: () => [
      ...o.saved.map((s, i) => ({
        label: s.name,
        check: i === at,
        // Its box puts it in force in place of what is there, or turns it off.
        onToggle: () =>
          o.change(
            i === at
              ? Object.fromEntries(
                Object.entries(o.filters).map(([k, x]) => [k, { ...x, on: false }]),
              )
              : structuredClone(s.filters),
            true,
          ),
        remove: () => o.setSaved(o.saved.filter((_, j) => j !== i)),
        removeLabel: `Remove ${s.name}`,
      })),
      ...(o.saved.length ? [{ divider: true }] : []),
      {
        label: 'Save…',
        disabled: at >= 0 || now === '{}',
        why: at >= 0 ? 'These filters are saved already' : 'No filter is in force to save',
        onSelect: () => save(o),
      },
    ],
  };
  return [filter, filters];
}

/** Save… : a name for the filters in force, asked first where it is taken. @param {any} o */
async function save(o) {
  const name = await openDialog(SaveDialog, {});
  if (!name) return;
  const at = o.saved.findIndex((/** @type {Saved} */ s) => s.name === name);
  if (at >= 0 && !await confirmAction({ title: `Replace the Saved Filter “${name}”?` })) return;
  const keep = { name, filters: inForce(o.filters) };
  o.setSaved(
    at >= 0 ? o.saved.map((/** @type {Saved} */ s, i) => (i === at ? keep : s)) : [
      ...o.saved,
      keep,
    ],
  );
}

/** @param {{ close: (v?: string) => void }} p */
function SaveDialog({ close }) {
  const [name, setName] = useState('');
  return html`
    <${Dialog} title="Save Filters" close=${close} changed=${() => name !== ''}
      onSubmit=${() => name.trim() && close(name.trim())}
      footer=${html`
        <button type="button" class="btn" data-cancel>Cancel</button>
        <button type="submit" class="btn primary">Save</button>
      `}>
      <${Field} label="Name" id="filters-name">
        <${Input} value=${name} onInput=${setName} placeholder="ex: Large expenses" />
        </${Field}>
        </${Dialog}>
  `;
}

const MATCHES = /** @type {Record<string, [string, string][]>} */ ({
  text: [['contains', 'Contains'], ['equals', 'Equals'], ['startsWith', 'Starts with'], [
    'endsWith',
    'Ends with',
  ]],
  number: [['equals', 'Equals'], ['atLeast', 'At least'], ['atMost', 'At most'], [
    'between',
    'Between',
  ]],
  date: [['on', 'On'], ['onOrAfter', 'On or after'], ['onOrBefore', 'On or before'], [
    'between',
    'Between',
  ]],
});

/**
 * Filter's submenu: its kind's form (S12.20.17.2–6).
 * @param {FilterDef} def @param {import('./filter.js').ColumnFilter} f
 * @param {(part: any, now?: boolean) => void} set @param {string} header
 * @param {() => void} applyNow
 * @returns {import('../menu.js').Item[]}
 */
function form(def, f, set, header, applyNow) {
  const sep = { divider: true };
  const negate = { label: 'Negate', check: f.neg, onToggle: () => set({ neg: !f.neg }) };
  /** A typed field: taken after a short pause, at once on Enter. */
  const field = (/** @type {'a' | 'b'} */ which, /** @type {string} */ kind, label = header) => ({
    field: {
      kind,
      value: f[which],
      label: which === 'b' ? `${label}, and` : label,
      negative: def.kind === 'amount' || def.kind === 'number',
      // As written, not from the cents up: a filter's amount is the one typed.
      entry: 'natural',
      placeholder: which === 'b' ? 'and' : undefined,
      onInput: (/** @type {string} */ v) => set({ [which]: v, period: '' }, false),
      onEnter: applyNow,
    },
  });
  const radios = (/** @type {string} */ kind) =>
    MATCHES[kind].map(([v, l]) => ({
      label: l,
      radio: true,
      check: !f.period && f.match === v,
      onToggle: () => set({ match: v, period: '' }),
    }));
  if (def.kind === 'text') {
    // Exact case: letters compared as written, case and accents (S12.20.17.2).
    const exact = { label: 'Exact case', check: f.exact, onToggle: () => set({ exact: !f.exact }) };
    return [field('a', 'text'), sep, ...radios('text'), sep, exact, negate];
  }
  if (def.kind === 'number' || def.kind === 'amount') {
    const kind = def.kind === 'amount' ? 'money' : 'quantity';
    return [
      field('a', kind),
      ...(f.match === 'between' ? [field('b', kind)] : []),
      sep,
      ...radios('number'),
      sep,
      ...(def.kind === 'amount'
        ? [{ label: 'Either sign', check: f.either, onToggle: () => set({ either: !f.either }) }]
        : []),
      negate,
    ];
  }
  if (def.kind === 'date') {
    return [
      field('a', 'date'),
      ...(f.match === 'between' && !f.period ? [field('b', 'date')] : []),
      sep,
      ...radios('date'),
      sep,
      ...PERIODS.map(([v, l]) => ({
        label: l,
        radio: true,
        check: f.period === v,
        onToggle: () => set({ period: f.period === v ? '' : v, a: '', b: '' }),
      })),
      sep,
      negate,
    ];
  }
  // Choices: a check a value, a category's subcategories in a submenu of its own; checking it
  // checks them all (S12.20.17.5). Yes or no has no Negate (S12.20.17.6).
  const all = def.choices?.() ?? [];
  const values = (/** @type {Choice} */ c) => [c.value, ...(c.children ?? []).map((k) => k.value)];
  // A group's check is all of its own: unchecking one of them unchecks it, and checking the
  // last of them checks it again.
  const toggle = (/** @type {Choice} */ c, /** @type {Choice | undefined} */ group) => {
    const on = !f.vals.includes(c.value);
    const vs = values(c);
    let next = on ? [...new Set([...f.vals, ...vs])] : f.vals.filter((v) => !vs.includes(v));
    if (group) {
      const all = (group.children ?? []).every((k) => next.includes(k.value));
      next = all ? [...new Set([...next, group.value])] : next.filter((v) => v !== group.value);
    }
    set({ vals: next });
  };
  /** @returns {import('../menu.js').Item} */
  const item = (/** @type {Choice} */ c, /** @type {Choice | undefined} */ group) => ({
    label: c.label,
    check: f.vals.includes(c.value),
    onToggle: () => toggle(c, group),
    ...(c.children?.length ? { sub: () => c.children?.map((k) => item(k, c)) ?? [] } : {}),
  });
  // A list longer than eight has a search at its top (S12.20.17.5).
  const q = String(finding.get(header) ?? '').toLowerCase();
  const search = all.length > 8
    ? [{
      field: {
        value: finding.get(header) ?? '',
        label: `Find in ${header}`,
        placeholder: 'Find',
        onInput: (/** @type {string} */ v) => finding.set(header, v),
      },
    }]
    : [];
  const listed = q
    ? all.filter((c) =>
      c.label.toLowerCase().includes(q) ||
      (c.children ?? []).some((k) => k.label.toLowerCase().includes(q))
    )
    : all;
  return [
    ...search,
    ...listed.map((c) => item(c, undefined)),
    ...(def.kind === 'bool' ? [] : [sep]),
    ...(def.kind === 'tags'
      ? [{ label: 'All of these', check: f.all, onToggle: () => set({ all: !f.all }) }]
      : []),
    ...(def.kind === 'bool' ? [] : [negate]),
  ];
}
