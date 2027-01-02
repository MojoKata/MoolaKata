// The transactions' grid that the Transactions screen and an account's Transactions tab share
// (requirements S12.2.3, S12.20): one result of the list's filters, read a block at a time
// through its cursor (S13.8.5) and reloaded once out of date (S12.20.1.1); rows ticked, every row
// of the list included, to categorize together or to attach documents to; a category changed in
// its cell (S12.20.13); a document attached from its row; a row opened in its dialog. Documents
// are attached from those already uploaded, never uploaded here (S9.3).
import { useEffect, useMemo, useRef, useState } from 'preact/hooks';
import { useList } from '../app/hooks.js';
import { TagChips, tagChoices, tagsById } from './tags.js';
import { html } from '../app/html.js';
import { api } from '../api/client.js';
import { Draft, whyRead } from '../app/draft.js';
import { BY_TYPE } from '../account-types/index.js';
import { DraftForm, useDraft } from './draft-form.js';
import { useResult } from './result.js';
import { addCategory, categoryOptions, NEW, useCategories } from './categories.js';
import { DocumentLinkRec } from './document-files.js';
import { date, price, quantity, symbol } from '../kit/format.js';
import { Amt, plainSaid } from '../kit/amount.js';
import { Icon } from '../kit/icon.js';
import { Dialog, openDialog } from '../kit/dialog.js';
import { toast } from '../kit/toast.js';
import { Field, Select } from '../kit/fields.js';
import { Action, StatePill } from '../kit/state.js';
import { Grid } from '../kit/grid/grid.js';
import { readKept } from '../kit/grid/kept.js';
import { keptQuery } from '../kit/grid/filtering.js';
import { NONE, tickedCount } from '../kit/grid/selection.js';
import { Txn } from './txn-record.js';
import { rowActions } from '../kit/grid/row-actions.js';
import { later } from '../app/later.js';
import * as msg from '../kit/words.js';

// Drawn or opened only after the first paint: loaded by import() (S17.3.4).
const TransactionDialog = later(
  () => import('../screens/transaction-dialog.js'),
  'TransactionDialog',
);
const DocumentPicker = later(() => import('./document-picker.js'), 'DocumentPicker');

export { useCategories };

/** What a transaction is called in its row: its payee, else its kind and symbol. @param {any} t */
const payeeOf = (t) => symbol(t.payee || (t.symbol ? `${t.kind} ${t.symbol}` : t.kind));

/** The list's own order, newest first: what Reset › Sorting returns to (S12.20.4). */
const TX_SORT = [{ id: 'date', desc: true }];

/**
 * The columns the list is filtered by, by the server (S12.2.3, S13.8.5.3); their choices are
 * the grid's.
 * @type {Record<string, import('../kit/grid/filtering.js').FilterDef>}
 */
const TX_FILTERS = {
  date: { kind: 'date' },
  payee: { kind: 'text' },
  category: { kind: 'choice' },
  account: { kind: 'choice' },
  tags: { kind: 'tags' },
  amount: { kind: 'amount' },
};

/** The list's order as the server takes it (`-date`, `amount`, …). @param {any[]} sort */
const sortParam = (sort) => (sort[0] ? `${sort[0].desc ? '-' : ''}${sort[0].id}` : '-date');

/**
 * One result of the transactions a set of filters keeps (S12.20.1.1): its rows, read through the
 * cursor its first block gave; its order; the rows ticked; and whether it is out of date, asked
 * of the server when the live stream says transactions changed (S12.6). Another filter or order
 * is another result, its ticks cleared.
 * Its order and its column filters start as its grid last kept them, by the grid's name, so the
 * first result is already of them (S12.20.4, S12.20.17.8).
 * @param {{ [k: string]: any }} given the list's own: its accounts, its search
 * @param {string} name the grid's
 */
export function useTxResult(given, name) {
  const [sort, setSort] = useState(() => /** @type {any[]} */ (readKept(name).sort ?? TX_SORT));
  const [filter, setFilter] = useState(() => keptQuery(name, TX_FILTERS));
  const [selection, setSelection] = useState(NONE);
  const filters = useMemo(() => ({ ...given, filter }), [given, filter]);
  const { source, key, reload } = useResult(
    '/transactions',
    { ...filters, sort: sortParam(sort) },
    ['transactions', 'share'],
  );
  useEffect(() => setSelection(NONE), [key]);
  return {
    filters,
    /** The grid's column filters, as the server takes them. @param {object | null} q */
    setQuery: (q) => setFilter(q ? JSON.stringify(q) : undefined),
    source,
    sort,
    setSort,
    selection,
    setSelection,
    /** A fresh result: the reload tool, or what the person did themself. */
    reload() {
      reload();
      setSelection(NONE);
    },
  };
}

/** @typedef {ReturnType<typeof useTxResult>} TxResult */

/**
 * Categorize the rows ticked: those ticked one by one, or every row of the result but those
 * unticked, by the result itself (S12.20.10). Resolves with how many changed.
 * @param {TxResult} result @param {string} categoryId
 */
async function categorizeTicked(result, categoryId) {
  const { selection, source, filters } = result;
  const body = selection.all
    ? {
      result: { ...filters, cursorToken: source.token, unticked: [...selection.ids] },
      categoryId: categoryId || null,
    }
    : { ids: [...selection.ids], categoryId: categoryId || null };
  const r = await api.post('/transactions/categorize', body);
  return r.changed;
}

/**
 * Attach documents already uploaded to the rows ticked, as `categorizeTicked` takes them
 * (S12.2.3). Resolves with how many rows took one.
 * @param {TxResult} result @param {string[]} documentIds
 */
async function attachTicked(result, documentIds) {
  const { selection, source, filters } = result;
  const body = selection.all
    ? {
      result: { ...filters, cursorToken: source.token, unticked: [...selection.ids] },
      documentIds,
    }
    : { ids: [...selection.ids], documentIds };
  const r = await api.post('/transactions/attach', body);
  return r.changed;
}

/** @param {{ close: (v?: any) => void, count: number }} p */
function CategorizeDialog({ close, count }) {
  const cats = useCategories();
  const [chosen, setChosen] = useState('');
  // While New category is open over it, the list shows the choice that opened it; left, the
  // choice is as it was (S12.2.6).
  const [making, setMaking] = useState(false);
  const pick = async (/** @type {string} */ v) => {
    if (v !== NEW) return setChosen(v);
    setMaking(true);
    const made = await addCategory();
    setMaking(false);
    if (made) setChosen(made.id);
  };
  return html`
    <${Dialog} title=${`Categorize ${count} Transaction${count === 1 ? '' : 's'}`} close=${close}
      footer=${html`
        <button type="button" class="btn" data-cancel onClick=${() => close()}>Cancel</button>
        <button type="button" class="btn primary" onClick=${() =>
          close({ categoryId: chosen })}>Categorize</button>
      `}>
      <${Field} label="Category">
        <${Select} value=${making ? NEW : chosen} onChange=${pick}
          options=${categoryOptions(cats.list)} />
        </${Field}>
        </${Dialog}>
  `;
}

/**
 * The actions on the ticked rows, the count ticked beside them (S12.20.10): off until a row is.
 * @param {{ result: TxResult }} p
 */
export function TxActions({ result }) {
  const n = tickedCount(result.selection, result.source.count);
  return html`
    <span class="small dim" role="status">${n ? `${n} ticked` : ''}</span>
    <${Action} class="btn sm" why=${n ? null : 'Tick the transactions to categorize first'}
      onClick=${async () => {
        const got = await openDialog(CategorizeDialog, { count: n });
        if (!got) return;
        const changed = await categorizeTicked(result, got.categoryId);
        toast(`${changed} transaction${changed === 1 ? '' : 's'} categorized`);
        result.reload();
      }}>Categorize…</${Action}>
    <${Action} class="btn sm" why=${n ? null : 'Tick the transactions to attach it to first'}
      onClick=${async () => {
        const got = await openDialog(DocumentPicker, { count: n });
        if (!got?.length) return;
        const changed = await attachTicked(result, got.map((r) => r.id));
        toast(
          changed
            ? msg.text('result.documents-attached', {
              documents: got.length,
              transactions: changed,
            })
            : 'Attached to those already',
        );
        result.reload();
      }}>Attach…</${Action}>
  `;
}

/** A transaction's category cell may change: the reader's, one category, no trade or transfer. */
const canCategorize = (/** @type {any} */ t) =>
  t.access.writable && !t.splits.length && !t.transferId && !t.symbol;

/**
 * Attach documents already uploaded to one transaction, picked (S12.2.3): saved at once, as its
 * dialog would save them.
 * @param {any} t @param {() => void} done
 */
async function attachTo(t, done) {
  const got = await openDialog(DocumentPicker, { count: 1 });
  if (!got?.length) return;
  const draft = new Draft();
  for (const r of got) {
    draft.add(DocumentLinkRec, { documentId: r.id, kind: 'transaction', itemId: t.id });
  }
  const saved = await draft.save();
  if (saved.status === 'saved') done();
  else toast(saved.status === 'refused' ? saved.message : msg.text('document-not-attached'));
}

/**
 * `name` keeps the grid's sort and columns in the browser (S12.20.4).
 * @param {{ result: TxResult, name: string, showAccount?: boolean, onChanged: () => void,
 *   accounts?: any[], label?: string, empty?: string }} p
 */
export function TxGrid(
  { result, name, showAccount = true, onChanged, accounts = [], label, empty },
) {
  const cats = useCategories();
  const options = categoryOptions(cats.list);
  const tagList = useList('/tags');
  const tagMap = tagsById(tagList.data);
  // A category changed in its cell is the draft's (S12.20.13): shown at once, saved with the
  // others by Save, refused at its cell; the result itself is the server's as read. The draft
  // lives as long as the grid: another result (a filter, an order) keeps the changes not yet
  // saved and the grid as it is, its menu open on it.
  const f = useDraft(() => {}, []);
  const draft = f.draft;
  const typed = useRef(/** @type {Map<string, string>} */ (new Map()));
  const [, retype] = useState(0);
  const recOf = (/** @type {any} */ t) => /** @type {Txn | null} */ (draft?.get(t.id) ?? null);
  const categoryOf = (/** @type {any} */ t) => {
    const rec = recOf(t);
    return rec ? rec.get('categoryId') : t.categoryId;
  };
  // The accounts the reader's own budgets count: a transaction they only read, on one of them,
  // has their leave-outs to edit (S12.19.5).
  const budgets = useList('/budgets');
  const counted = new Set(
    (/** @type {any[]} */ (budgets.data) || []).filter((b) => b.access.writable)
      .flatMap((b) => b.accountIds),
  );
  const open = (/** @type {any} */ t) =>
    openDialog(TransactionDialog, {
      txn: t,
      accounts,
      fromRow: true,
      budgets: !t.access.writable && counted.has(t.accountId),
    }).then((v) => v && onChanged());
  // Whether a bitcoin wallet's transactions may be listed, and with them Keep It (S1.6.2.7).
  const chain = accounts.some((a) => BY_TYPE[a.type]?.wallet);

  const columns = useMemo(() => [
    {
      id: 'date',
      header: 'Date',
      width: 104,
      sortable: true,
      filter: TX_FILTERS.date,
      cell: (/** @type {any} */ t) => html`<span class="dim">${date(t.date)}</span>`,
    },
    {
      id: 'payee',
      header: 'Payee',
      width: 160,
      grow: true,
      sortable: true,
      filter: TX_FILTERS.payee,
      cell: (/** @type {any} */ t) =>
        html`
          <div>${payeeOf(t)}</div>${t.symbol && t.quantity
            ? html`<div class="small dim">${quantity(t.quantity)} ${symbol(t.symbol)}${
              t.price ? [' at ', html`<span class="amt">${price(t.price)}</span>`] : null
            }</div>`
            : null}${t.transferPaired
            ? html`<div class="small dim"><${Icon} name="tx" /> transfer${
              // Paired with an account the reader doesn't see: paired, never where (S1.7).
              t.transferAccountName
                ? ' ' + msg.text('label.transfer-with', { account: t.transferAccountName })
                : ' · an account you do not see'}</div>`
            : null}${// A reinvested dividend typed once is its income and the buy, one action (S2.4.8).
          t.reinvestmentId
            ? html`<div class="small dim"><${Icon} name="tx" /> reinvested</div>`
            : t.kind === 'reinvest' && !t.imported
            ? html`<div class="small dim"><${Icon} name="tx" /> income reinvested</div>`
            : null}${t.amountWas
            ? html`
              <div class="small">
                <${StatePill} tone="warn"
                  why="A later import brought another amount for it: check which is right."
                >changed</${StatePill}></div>
            `
            : null}${t.offChainAt
            ? html`
              <div class="small">
                <${StatePill} tone="warn"
                  why="No longer on the chain: the explorer missed it on two reads in a row, so keep it or delete it."
                >gone</${StatePill}></div>
            `
            : null}
        `,
    },
    {
      id: 'category',
      header: 'Category',
      width: 160,
      // Each category with its subcategories under it (S12.20.17.5).
      filter: {
        ...TX_FILTERS.category,
        choices: () =>
          cats.list.filter((c) => !c.parentId).map((c) => ({
            value: c.id,
            label: c.name,
            children: cats.list.filter((k) => k.parentId === c.id).map((k) => ({
              value: k.id,
              label: k.name,
            })),
          })),
      },
      cell: (/** @type {any} */ t) => {
        if (t.splits.length) return html`<span class="pill">Split ${t.splits.length} ways</span>`;
        if (t.transferId || t.symbol) return html`<span class="dim small">—</span>`;
        const id = categoryOf(t);
        return id
          ? html`<span class="pill">${cats.byId[id]?.path}</span>`
          : html`<span class="pill warn">Uncategorized</span>`;
      },
      edit: {
        can: canCategorize,
        draw: (/** @type {any} */ t) =>
          html`
            <${Select} value=${typed.current.get(t.id) ?? categoryOf(t) ?? ''} keepsEnter=${true}
              aria-label=${msg.text('label.category-of', { what: payeeOf(t) })} options=${options}
              onChange=${async (/** @type {string} */ v) => {
                if (v !== NEW) {
                  typed.current.set(t.id, v);
                  return retype((n) => n + 1);
                }
                // New category… opens its dialog, which takes the focus and so ends the cell's
                // change; made, the category goes into the draft, for Save as any other.
                const made = await addCategory();
                if (made && draft) (recOf(t) ?? draft.load(Txn, t)).set('categoryId', made.id);
                retype((n) => n + 1);
              }} />
          `,
        keep: (/** @type {any} */ t) => {
          if (!typed.current.has(t.id) || !draft) return;
          const v = /** @type {string} */ (typed.current.get(t.id));
          typed.current.delete(t.id);
          if (v === (categoryOf(t) ?? '')) return;
          (recOf(t) ?? draft.load(Txn, t)).set('categoryId', v || null);
        },
        error: (/** @type {any} */ t) => {
          const said = recOf(t)?.error('categoryId');
          return said ? plainSaid(said) : null;
        },
        drop: (/** @type {any} */ t) => {
          typed.current.delete(t.id);
          retype((n) => n + 1);
        },
      },
    },
    ...(showAccount
      ? [{
        id: 'account',
        header: 'Account',
        width: 130,
        filter: {
          ...TX_FILTERS.account,
          choices: () => accounts.map((/** @type {any} */ a) => ({ value: a.id, label: a.name })),
        },
        cell: (/** @type {any} */ t) => html`<span class="small dim">${t.accountName}</span>`,
      }]
      : []),
    {
      id: 'tags',
      header: 'Tags',
      width: 140,
      // The tags the reader sees (S2.6.1), each a chip in its look (S2.6.1.5).
      filter: {
        ...TX_FILTERS.tags,
        choices: () => tagChoices(tagList.data),
      },
      cell: (/** @type {any} */ t) =>
        html`<${TagChips} ids=${t.tagIds} names=${t.tags} byId=${tagMap} />`,
    },
    {
      id: 'document',
      header: 'Document',
      width: 76,
      cell: () => '',
      tools: (/** @type {any} */ t) =>
        t.documents
          ? [{
            glyph: 'clip',
            passive: true,
            tip: `${t.documents} document${t.documents === 1 ? '' : 's'}`,
          }]
          : t.access.writable
          ? [{
            glyph: 'clip',
            cls: 'tone-dim',
            tip: 'Attach a document',
            label: msg.text('label.attach-document-to', { payee: payeeOf(t) }),
            onClick: () => attachTo(t, onChanged),
          }]
          : [],
    },
    {
      id: 'amount',
      header: 'Amount',
      width: 112,
      num: true,
      sortable: true,
      filter: TX_FILTERS.amount,
      cell: (/** @type {any} */ t) =>
        html`
          <${Amt} v=${t.amount} signed />${t.reconciled
            ? html`<div class="small dim"><${Icon} name="lock" /> reconciled</div>`
            : t.cleared
            ? html`<div class="small dim"><${Icon} name="check" /> cleared</div>`
            : null}
        `,
    },
    // Keep It is a bitcoin transaction's the explorer no longer finds (S1.6.2.7), shown off to
    // one who only reads it; its place is kept only where a wallet's transactions may be listed.
    rowActions(chain ? 2 : 1, (/** @type {any} */ t) => {
      const theirs = !t.access.writable && counted.has(t.accountId);
      const name = payeeOf(t);
      const said = theirs
        ? msg.text('label.leave-out-of-budgets', { name })
        : msg.text('label.edit-or-view', { access: t.access.writable ? 'write' : 'read', name });
      return [
        ...(t.offChainAt
          ? [{
            glyph: 'check',
            tip: 'Keep It',
            help: 'keep-it',
            label: `Keep ${name}`,
            disabled: !!whyRead(t),
            why: whyRead(t) ?? undefined,
            onClick: () =>
              api.post(`/transactions/${t.id}/keep`, undefined, { version: t.version }).then(
                () => {
                  toast('Kept');
                  onChanged();
                },
                (/** @type {any} */ x) => toast(x.message),
              ),
          }]
          : []),
        {
          glyph: t.access.writable || theirs ? 'pencil' : 'eye',
          tip: said,
          asks: true,
          onClick: () => open(t),
        },
      ];
    }),
  ], [cats, draft, showAccount, budgets.data, accounts, tagList.data]);

  return html`
    <${DraftForm} f=${f} where=${label ?? 'Transactions'} what="These transactions"
      discard=${() => draft?.revertAll()}
      saved=${() => toast('Saved')}>
      <div class="tx-grid fill">
        <${Grid} label=${label ?? 'Transactions'} columns=${columns} source=${result.source}
          rowKey=${(/** @type {any} */ t) => t.id} sort=${result.sort} onSort=${result.setSort}
          selection=${result.selection} onSelect=${result.setSelection}
          name=${name} start=${{ sort: TX_SORT, layout: { pinned: { end: ['actions'] } } }}
          onFilters=${result.setQuery}
          empty=${empty ?? 'No transactions match'} />
      </div>
      </${DraftForm}>
  `;
}
