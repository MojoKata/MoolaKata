// The household's categories (requirements S7.2): the tree on Budgets › Categories, a category's
// dialog (its name, parent, kind and tax tag, each locked with why when the reader may not
// change it, S7.2.3), an admin's merge (S7.2.4), and **New category…** at the end of every list
// of categories to choose from (S12.2.6).
import { useContext, useEffect, useState } from 'preact/hooks';
import { html } from '../app/html.js';
import { api } from '../api/client.js';
import { useApi, useList, useSubmit } from '../app/hooks.js';
import { Record } from '../app/draft.js';
import { changes } from '../app/stream.js';
import { FIELDS } from '../api/fields.js';
import { slug } from '../kit/format.js';
import { session } from '../store/session.js';
import { confirmAction } from '../kit/confirm.js';
import { Dialog, openDialog } from '../kit/dialog.js';
import { askToLeave, DraftDialog, RecField, saveFromQuestion, useDraft } from './draft-form.js';
import { startTour } from '../store/tour.js';
import { Field, FormError, IdPrefix, Select } from '../kit/fields.js';
import { useDialogGuide } from './help.js';
import { Icon } from '../kit/icon.js';
import { Failed, Loading } from '../kit/bits.js';
import { toast } from '../kit/toast.js';
import {
  categoryOptions,
  defaultMapping,
  mergeTargets,
  NEW,
  usesWords,
} from '../app/categories.js';
import { Action, Attention } from '../kit/state.js';
import { choicesOf, ListGrid } from './listgrid.js';
import { rowActions } from '../kit/grid/row-actions.js';

export { categoryOptions, defaultMapping, mergeTargets, NEW };

export const KINDS = /** @type {[string, string][]} */ ([
  ['expense', 'Expense'],
  ['income', 'Income'],
  ['savings', 'Savings'],
  ['transfer', 'Transfer'],
]);

export const TAX_TAGS = /** @type {[string, string][]} */ ([
  ['', 'None'],
  ['charitable', 'Charitable gifts'],
  ['medical', 'Medical and dental'],
  ['business', 'Business expenses'],
  ['childcare', 'Childcare'],
  ['education', 'Education'],
  ['loan-interest', 'Loan interest'],
  ['property-tax', 'Property tax'],
  ['retirement', 'Retirement contributions'],
]);

const KIND_NAMES = Object.fromEntries(KINDS);
const TAG_NAMES = Object.fromEntries(TAX_TAGS);

/**
 * The categories, loaded again when any page changes them, or the reader saves (whether each
 * is in use may change, S12.6).
 * @returns {{ list: any[], byId: { [id: string]: any }, loaded: boolean, error: any,
 *   reload: () => void }}
 */
export function useCategories() {
  const r = useList('/categories', {}, ['category', 'saved']);
  const list = /** @type {any[]} */ (r.data) || [];
  return {
    list,
    byId: Object.fromEntries(list.map((c) => [c.id, c])),
    loaded: !!r.data,
    error: r.error,
    reload: r.reload,
  };
}

/** This page's lists load the categories again; the stream tells the other pages. */
export function categoriesChanged() {
  changes.value = { ...changes.value, category: (changes.value.category || 0) + 1 };
}

/** A category (S7.2) as a draft saves it. */
export class CategoryRec extends Record {
  /** @override */
  static prefix = 'Cat';
  /** @override */
  static fields = FIELDS.CategoryRecord;
  /** @override */
  static defaults = { kind: 'expense', parentId: null, taxTag: null, keepDocumentsYears: null };
}

/**
 * Add a category in its own dialog, from a list outside a dialog (a transaction's row, bulk
 * categorize); resolves with the category made, or nothing.
 * @param {{ kind?: string }} [o]
 * @returns {Promise<any>}
 */
export function addCategory(o = {}) {
  return openDialog(CategoryDialog, { cat: null, kind: o.kind }).then((saved) => {
    const made = saved?.find?.((/** @type {any} */ x) => x.entity === 'Cat')?.record;
    if (made) categoriesChanged();
    return made || null;
  });
}

/** The top-level categories, for a parent. @param {any[]} list @param {string} [but] */
function parents(list, but) {
  return list.filter((c) => !c.parentId && c.id !== but);
}

/**
 * A record's category, chosen from the list, or made there with New category… (S12.2.6),
 * which opens New category over the dialog (S12.15.7): saved there, it is chosen here; left,
 * the choice stays as it was. Bare, inside a Field of a row (a split's part), it draws the
 * choice alone. `reset` names the category its **default** word fills in (R3.11).
 * @param {{ rec: any, name: string, label: string, first?: [string, string] | null,
 *   id?: string, help?: string, bare?: boolean, hint?: any, kind?: string,
 *   disabled?: boolean, only?: (c: any) => boolean, reset?: string | null }} p
 */
export function CategoryField(p) {
  const { rec, name } = p;
  const cats = useCategories();
  const value = rec.get(name);
  // While New category is open over the dialog, the list shows the choice that opened it.
  const [making, setMaking] = useState(false);
  const pick = async (/** @type {string} */ v) => {
    if (v !== NEW) return rec.input(name, v);
    setMaking(true);
    const made = await addCategory({ kind: p.kind });
    setMaking(false);
    if (made) rec.input(name, made.id);
  };
  // Bare, the Field around it names it: its id as that Field gives its control (fields.js).
  const ids = useContext(IdPrefix);
  const own = p.bare
    ? {
      id: ids + (p.help ? 'x-' : 'f-') + (p.id || slug(p.label)),
      'aria-label': p.label,
      'data-help': p.help,
    }
    : {};
  const fallback = p.reset ? cats.byId[p.reset] : null;
  const select = html`
    <${Select} value=${making ? NEW : value ?? ''} onChange=${pick} disabled=${p.disabled}
      reset=${fallback ? { value: fallback.id, label: fallback.path } : undefined}
      options=${categoryOptions(
        p.only ? cats.list.filter(p.only) : cats.list,
        p.first === undefined ? ['', 'Uncategorized'] : p.first,
      )}
      ...${own} />
  `;
  if (p.bare) return select;
  return html`
    <${Field} label=${p.label} id=${p.id} help=${p.help} hint=${p.hint}
      error=${rec.error(name)}>${select}</${Field}>
  `;
}

/**
 * Why the reader may not delete a category nothing uses (S7.2.3, S12.19.1), or null when they
 * may: a shipped category, or another user's, is an admin's to delete.
 * @param {any} c
 */
function deleteWhy(c) {
  if (c.allowed.delete) return null;
  return c.shipped
    ? 'Only admins delete a shipped category'
    : 'Only admins delete another user’s category';
}

/** Why a field is locked for the reader (S7.2.3). @param {any} c */
function lockedWhy(c) {
  if (c.serverNamed) {
    return 'This category is counted by its own rules: only admins change its parent and tax tag, and its kind stays.';
  }
  if (c.shipped) return 'Only admins change a shipped category’s parent, kind and tax tag.';
  if (c.createdById !== session.value?.user?.id) {
    return 'Only admins change another user’s category’s parent, kind and tax tag.';
  }
  return 'It is in use now: only admins change its parent, kind and tax tag.';
}

/**
 * Add or edit a category (S7.2.3). Resolves with what was saved.
 * @param {{ close: (v?: any) => void, cat: any | null, kind?: string, parentId?: string }} p
 */
export function CategoryDialog({ close, cat, kind, parentId }) {
  useDialogGuide('dialog-edit-category');
  const cats = useCategories();
  const f = useDraft((draft) => {
    if (cat) draft.load(CategoryRec, cat);
    else draft.add(CategoryRec, { name: '', kind: kind || 'expense', parentId: parentId || null });
  }, [cat?.id]);
  const draft = f.draft;
  const rec = /** @type {CategoryRec | undefined} */ (draft?.records[0]);
  const locked = !!cat && !cat.allowed.change;
  const hasKids = !!cat && cats.list.some((c) => c.parentId === cat.id);
  return html`
    <${DraftDialog} f=${f} title=${cat ? `Edit ${cat.path}` : 'New Category'} close=${close}
      what="This category"
      done=${cat ? 'Category saved' : 'Category added'}
      saved=${(/** @type {any} */ o) => {
        toast(cat ? 'Category saved' : 'Category added');
        categoriesChanged();
        close(o.saved);
      }}
      extra=${({ save }) =>
        cat?.inUse
          ? html`<${FindThem} cat=${cat} close=${close} leave=${async () =>
            !f.draft?.changed ||
            await askToLeave('this category', () => {}, () => saveFromQuestion(save))} />`
          // Offered once the category is read into the draft it deletes from.
          : cat && !cat.serverNamed && draft && rec
          ? html`<${Action} class="btn danger" why=${deleteWhy(cat)} onClick=${async () => {
            const sure = await confirmAction({
              title: `Delete ${cat.path}?`,
              detail: 'Nothing uses it, so nothing else changes.',
            });
            if (!sure) return;
            draft.remove(rec);
            const out = await save.run().catch(() => null);
            if (out?.status !== 'saved') draft.unremove(rec);
          }}>Delete</${Action}>`
          : null}>
      ${rec
        ? html`
          <${RecField} rec=${rec} name="name" label="Name" />
          <${RecField} rec=${rec} name="parentId" label="Under"
            disabled=${locked || hasKids} options=${[
              ['', 'Nothing: a top-level category'],
              ...parents(cats.list, cat?.id).map((c) => [c.id, c.path]),
            ]} tip=${hasKids
              ? 'It has categories of its own, so it stays at the top.'
              : locked
              ? lockedWhy(cat)
              : undefined} />
          <div class="row">
            <${RecField} rec=${rec} name="kind" label="Kind"
              disabled=${locked || cat?.serverNamed} options=${KINDS} />
            <${RecField} rec=${rec} name="taxTag" label="Tax tag"
              disabled=${locked} options=${TAX_TAGS} />
          </div>
          ${cat?.inUse ? html`<${InUse} cat=${cat} />` : null}
        `
        : null}
    </${DraftDialog}>
  `;
}

/**
 * A category in use: how many uses the reader can see and how many they can't (S12.2.6).
 * @param {{ cat: any }} p
 */
function InUse({ cat }) {
  const u = /** @type {any} */ (useApi(`/categories/${cat.id}/uses`, {}, ['category', 'saved'])
    .data);
  const then = cat.allowed.merge
    ? 'Merge it into another category rather than delete it.'
    : 'An admin can merge it into another category.';
  const words = u ? `: ${usesWords(u.seen, u.unseen)}` : '';
  return html`<p class="small dim in-use">${`In use${words}. ${then}`}</p>`;
}

/**
 * Find them: closes the dialog (asking first if it holds changes) and starts the Find uses
 * tour (S12.17.6); there while the reader can see a use.
 * @param {{ cat: any, close: (v?: any) => void, leave: () => Promise<boolean> }} p
 */
function FindThem({ cat, close, leave }) {
  const u = /** @type {any} */ (useApi(`/categories/${cat.id}/uses`, {}, ['category']).data);
  if (!u?.seen) return null;
  return html`<button type="button" class="btn" onClick=${async () => {
    if (!(await leave())) return;
    close();
    startTour({ kind: 'uses', catId: cat.id });
  }}>Find Them</button>`;
}

/**
 * An admin's merge of a category into another (S7.2.4): each of its own categories moves
 * across or merges into one of the other's; the budgets whose plans change are named first.
 * @param {{ close: (v?: any) => void, cat: any }} p
 */
export function MergeDialog({ close, cat }) {
  useDialogGuide('dialog-merge-category');
  const cats = useCategories();
  const targets = mergeTargets(cat, cats.list);
  const [into, setInto] = useState('');
  const [mapping, setMapping] = useState(/** @type {{ [id: string]: string }} */ ({}));
  const [budgets, setBudgets] = useState(/** @type {string[] | null} */ (null));
  const [problem, setProblem] = useState(/** @type {any} */ (null));
  const kids = cats.list.filter((c) => c.parentId === cat.id);
  const theirs = cats.list.filter((c) => into && c.parentId === into);
  const choose = (/** @type {string} */ v) => {
    setInto(v);
    setMapping(defaultMapping(kids, cats.list.filter((c) => v && c.parentId === v)));
  };
  useEffect(() => {
    setBudgets(null);
    setProblem(null);
    if (!into) return;
    let live = true;
    api.post(`/categories/${cat.id}/merge-preview`, { into, children: mapping }).then(
      (r) => live && setBudgets(r.budgets),
      (e) => live && setProblem(e),
    );
    return () => {
      live = false;
    };
  }, [into, JSON.stringify(mapping)]);
  const run = useSubmit(async () => {
    const target = cats.byId[into];
    const sure = await confirmAction({
      title: `Merge ${cat.path} into ${target?.path}?`,
      detail: 'Everything filed under it moves, for every user, and it is deleted.',
    });
    if (!sure) return;
    const out = await api.post(`/categories/${cat.id}/merge`, { into, children: mapping }, {
      version: cat.version,
    });
    toast(`Merged into ${out.into.path}`);
    categoriesChanged();
    close(out);
  });
  const err = (/** @type {string} */ field) =>
    [run.error, problem].flatMap((e) => e?.errors || []).find((/** @type {any} */ x) =>
      x.field === field
    )?.message;
  return html`
    <${Dialog} title=${`Merge ${cat.path}`} close=${close} wide=${kids.length > 0}
      onSubmit=${() => run.run().catch(() => {})}
      footer=${html`
        <button type="button" class="btn" data-cancel>Cancel</button><button class="btn danger"
          disabled=${run.busy || !into || !!problem}>Merge</button>
      `}>
      ${!cats.loaded ? html`<${Loading} lines=${3} />` : html`
        <${Attention}>Everything filed under ${cat.path} moves, for every user, and ${cat
          .path} is deleted.</${Attention}>
        <${Field} label="Into" id="merge-into" error=${err('into')}
          hint=${`${KIND_NAMES[cat.kind]}${kids.length ? ' · top level' : ''}`}>
          <${Select} value=${into} onChange=${choose} options=${[
            ['', 'Choose…'],
            ...targets.map((c) => [c.id, c.path]),
          ]} />
        </${Field}>
        ${into && kids.length
          ? html`
            <h4 data-help="merge-children">Its Categories</h4>
            ${kids.map((k) =>
              html`
                <${Field} label=${k.name} id=${'merge-child-' +
                  k.id} help="merge-children"
                  error=${err('children.' + k.id)}>
                  <${Select} value=${mapping[k.id] ?? k.id} onChange=${(/** @type {string} */ v) =>
                    setMapping({ ...mapping, [k.id]: v })} options=${[
                    [k.id, `${k.name} (moves across)`],
                    ...theirs.map((t) => [t.id, t.name]),
                  ]} />
                  </${Field}>
              `
            )}
          `
          : null}
        ${into && budgets
          ? html`<p class="small" data-help="merge-budgets">${
            budgets.length
              ? html`The plans of ${budgets.join(', ')} change: where a budget plans both, it plans
                  both amounts in one line.`
              : 'No budget you can see plans it.'
          }</p>`
          : null}
        ${problem && !problem.errors?.some((/** @type {any} */ x) => x.field)
          ? html`<${FormError} error=${problem} />`
          : null}
        <${FormError} error=${run.error?.errors?.some((/** @type {any} */ x) => x.field)
          ? null
          : run.error} />
      `}
    </${Dialog}>
  `;
}

/** Who added a category: shipped, you, or the user by name. @param {any} c */
const addedBy = (c) =>
  c.shipped ? 'shipped' : c.createdById === session.value?.user?.id ? 'you' : c.createdByName;

/**
 * The household's categories (S7.2, S12.2.6), on the grid (S12.20, #932): one row each, its
 * subcategories under it, sorted by path so each parent leads its own. A subcategory names its
 * parent before it, so the tree reads however the list is sorted or filtered. Its row actions
 * are Merge, an admin's, and Edit.
 * @param {any[]} rows @param {boolean} admin
 */
const categoryColumns = (rows, admin) => [
  {
    id: 'category',
    header: 'Category',
    width: 300,
    grow: true,
    sortable: true,
    value: (/** @type {any} */ c) => c.path,
    filter: { kind: 'text', value: (/** @type {any} */ c) => c.path },
    cell: (/** @type {any} */ c) =>
      c.parentId
        ? html`<span class="dim">${c.path.slice(0, c.path.length - c.name.length)}</span>${c.name}`
        : html`<b>${c.name}</b>`,
  },
  {
    id: 'kind',
    header: 'Kind',
    width: 130,
    sortable: true,
    value: (/** @type {any} */ c) => KIND_NAMES[c.kind],
    filter: {
      kind: 'choice',
      value: (/** @type {any} */ c) => c.kind,
      choices: () => KINDS.map(([value, label]) => ({ value, label })),
    },
    cell: (/** @type {any} */ c) => KIND_NAMES[c.kind],
  },
  {
    id: 'taxTag',
    header: 'Tax Tag',
    width: 200,
    sortable: true,
    value: (/** @type {any} */ c) => (c.taxTag ? TAG_NAMES[c.taxTag] : ''),
    filter: {
      kind: 'choice',
      value: (/** @type {any} */ c) => c.taxTag || null,
      choices: () => TAX_TAGS.filter(([v]) => v).map(([value, label]) => ({ value, label })),
    },
    cell: (/** @type {any} */ c) =>
      c.taxTag ? html`<span class="pill">${TAG_NAMES[c.taxTag]}</span>` : null,
  },
  {
    id: 'addedBy',
    header: 'Added By',
    width: 140,
    sortable: true,
    value: addedBy,
    filter: {
      kind: 'choice',
      value: addedBy,
      choices: () => choicesOf(rows, addedBy),
    },
    cell: (/** @type {any} */ c) => html`<span class="small dim">${addedBy(c)}</span>`,
  },
  // Merge is an admin's (S7.2.4), so others never see it; to an admin it is off, with why, on a
  // category counted by its own rules, which is never merged away (S7.2.3).
  rowActions(admin ? 2 : 1, (/** @type {any} */ c) => [
    ...(admin
      ? [{
        glyph: 'merge',
        tip: 'Merge',
        asks: true,
        label: `Merge ${c.path}`,
        disabled: !c.allowed.merge,
        why: 'Counted by its own rules: it is never merged away',
        onClick: () => openDialog(MergeDialog, { cat: c }),
      }]
      : []),
    {
      glyph: 'pencil',
      tip: `Edit ${c.path}`,
      asks: true,
      onClick: () => openDialog(CategoryDialog, { cat: c }),
    },
  ]),
];

/** Budgets › Categories (S12.2.6): the household's tree, every user's. */
export function CategoriesTab() {
  const cats = useCategories();
  if (cats.error) return html`<${Failed} error=${cats.error} />`;
  if (!cats.loaded) return html`<${Loading} lines=${8} />`;
  return html`
    <div class="toolbar">
      <span class="spacer"></span>
      <button type="button" class="btn" onClick=${() => addCategory()}><${Icon}
        name="plus" /> Add Category</button>
    </div>
    <${ListGrid} label="Categories" name="categories" rows=${cats.list}
      rowKey=${(/** @type {any} */ c) => c.id} sort=${[{ id: 'category', desc: false }]}
      empty="No categories yet" columns=${categoryColumns(
        cats.list,
        !!session.value?.user?.admin,
      )} />
  `;
}
