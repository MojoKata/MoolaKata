// The transactions' grid that the Transactions screen and an account's Transactions tab share
// (requirements S12.2.3, S12.20): one result of the list's filters, read a block at a time
// through its cursor (S13.8.5) and reloaded once out of date (S12.20.1.1); rows ticked, every row
// of the list included, to categorise together; a category changed in its cell (S12.20.13); a
// receipt attached from its row; a row opened in its dialog.
import { useEffect, useMemo, useRef, useState } from 'preact/hooks';
import { useList } from '../app/hooks.js';
import { html } from '../app/html.js';
import { api } from '../api/client.js';
import { changes } from '../app/stream.js';
import { gridLayouts } from '../store/prefs.js';
import { Draft } from '../app/draft.js';
import { DraftForm, useDraft } from './draft-form.js';
import { addCategory, categoryOptions, NEW, useCategories } from './categories.js';
import { ReceiptLinkRec, uploadAll } from './receipt.js';
import { date, price, quantity, symbol } from '../kit/format.js';
import { Amt, plainSaid } from '../kit/amount.js';
import { Icon } from '../kit/icon.js';
import { Dialog, openDialog } from '../kit/dialog.js';
import { toast } from '../kit/toast.js';
import { Field, Select } from '../kit/fields.js';
import { Action, StatePill } from '../kit/state.js';
import { Grid } from '../kit/grid/grid.js';
import { PagedRows } from '../kit/grid/source.js';
import { NONE, tickedCount } from '../kit/grid/selection.js';
import { TransactionDialog, Txn } from '../screens/transaction-dialog.js';

export { useCategories };

/** What a transaction is called in its row: its payee, else its kind and symbol. @param {any} t */
const payeeOf = (t) => symbol(t.payee || (t.symbol ? `${t.kind} ${t.symbol}` : t.kind));

/** The list's order as the server takes it (`-date`, `amount`, …). @param {any[]} sort */
const sortParam = (sort) => (sort[0] ? `${sort[0].desc ? '-' : ''}${sort[0].id}` : '-date');

/**
 * One result of the transactions a set of filters keeps (S12.20.1.1): its rows, read through the
 * cursor its first block gave; its order; the rows ticked; and whether it is out of date, asked
 * of the server when the live stream says transactions changed (S12.6). Another filter or order
 * is another result, its ticks cleared.
 * @param {{ [k: string]: any }} filters
 */
export function useTxResult(filters) {
  const [sort, setSort] = useState(/** @type {any[]} */ ([{ id: 'date', desc: true }]));
  const [selection, setSelection] = useState(NONE);
  const key = JSON.stringify([filters, sort]);
  const source = useMemo(
    () =>
      new PagedRows({
        fetch: (offset, limit, cursorToken) =>
          api.get('/transactions', {
            ...filters,
            sort: sortParam(sort),
            offset,
            limit,
            cursorToken: cursorToken ?? undefined,
          }),
        key: (/** @type {any} */ t) => t.id,
      }),
    [key],
  );
  useEffect(() => setSelection(NONE), [key]);
  useEffect(() => {
    if (!source.token) return;
    api.get('/transactions/newer', { ...filters, cursorToken: source.token }).then(
      (r) => r.outOfDate && source.markStale(),
      () => {},
    );
  }, [changes.value.transactions || 0, changes.value.share || 0]);
  return {
    filters,
    source,
    sort,
    setSort,
    selection,
    setSelection,
    /** A fresh result: the reload tool, or what the person did themself. */
    reload() {
      source.reset();
      setSelection(NONE);
    },
  };
}

/** @typedef {ReturnType<typeof useTxResult>} TxResult */

/**
 * Categorise the rows ticked: those ticked one by one, or every row of the result but those
 * unticked, by the result itself (S12.20.10). Resolves with how many changed.
 * @param {TxResult} result @param {string} categoryId
 */
async function categoriseTicked(result, categoryId) {
  const { selection, source, filters } = result;
  const body = selection.all
    ? {
      result: { ...filters, cursorToken: source.token, unticked: [...selection.ids] },
      categoryId: categoryId || null,
    }
    : { ids: [...selection.ids], categoryId: categoryId || null };
  const r = await api.post('/transactions/categorise', body);
  return r.changed;
}

/** @param {{ close: (v?: any) => void, count: number }} p */
function CategoriseDialog({ close, count }) {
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
    <${Dialog} title=${`Categorise ${count} Transaction${count === 1 ? '' : 's'}`} close=${close}
      footer=${html`
        <button type="button" class="btn" data-cancel onClick=${() => close()}>Cancel</button>
        <button type="button" class="btn primary" onClick=${() =>
          close({ categoryId: chosen })}>Categorise</button>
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
    <${Action} class="btn sm" why=${n ? null : 'Tick the transactions to categorise first'}
      onClick=${async () => {
        const got = await openDialog(CategoriseDialog, { count: n });
        if (!got) return;
        const changed = await categoriseTicked(result, got.categoryId);
        toast(`${changed} transaction${changed === 1 ? '' : 's'} categorised`);
        result.reload();
      }}>Categorise…</${Action}>
  `;
}

/** A transaction's category cell may change: the reader's, one category, no trade or transfer. */
const canCategorise = (/** @type {any} */ t) =>
  t.access.writable && !t.splits.length && !t.transferId && !t.symbol;

/**
 * Upload files and attach them to one transaction (S9.3): saved at once, as its dialog would.
 * @param {any} t @param {() => void} done
 */
function attachTo(t, done) {
  const pick = document.createElement('input');
  pick.type = 'file';
  pick.multiple = true;
  pick.addEventListener('change', async () => {
    const made = await uploadAll(/** @type {FileList} */ (pick.files));
    if (!made.length) return;
    const draft = new Draft();
    for (const r of made) {
      draft.add(ReceiptLinkRec, { receiptId: r.id, kind: 'transaction', itemId: t.id });
    }
    const saved = await draft.save();
    if (saved.status === 'saved') done();
    else toast(saved.status === 'refused' ? saved.message : 'The receipt was not attached');
  });
  pick.click();
}

/**
 * `name` keeps the grid's columns as arranged, in the browser (S17.3.7).
 * @param {{ result: TxResult, name: string, showAccount?: boolean, onChanged: () => void,
 *   accounts?: any[], label?: string, empty?: string, height?: string }} p
 */
export function TxGrid(
  { result, name, showAccount = true, onChanged, accounts = [], label, empty, height },
) {
  const cats = useCategories();
  const options = categoryOptions(cats.list);
  // A category changed in its cell is the draft's (S12.20.13): shown at once, saved with the
  // others by Save, refused at its cell; the result itself is the server's as read.
  const f = useDraft(() => {}, [result.source]);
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

  const columns = useMemo(() => [
    {
      id: 'date',
      header: 'Date',
      width: 104,
      sortable: true,
      cell: (/** @type {any} */ t) => html`<span class="dim">${date(t.date)}</span>`,
    },
    {
      id: 'payee',
      header: 'Payee',
      width: 160,
      grow: true,
      sortable: true,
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
                ? ' with ' + t.transferAccountName
                : " · an account you don't see"}</div>`
            : null}${// A reinvested dividend typed once is its income and the buy, one action (S2.4.8).
          t.reinvestmentId
            ? html`<div class="small dim"><${Icon} name="tx" /> reinvested</div>`
            : t.kind === 'reinvest' && !t.imported
            ? html`<div class="small dim"><${Icon} name="tx" /> income reinvested</div>`
            : null}${t.tags.length
            ? html`<div class="small">${
              t.tags.map((/** @type {string} */ g) => html`<span class="pill">${g}</span>${' '}`)
            }</div>`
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
      tools: (/** @type {any} */ t) =>
        t.offChainAt && t.access.writable
          ? [{
            text: 'Keep It',
            tip: 'Keep It: it stays though the chain no longer has it',
            label: `Keep ${payeeOf(t)}`,
            cls: 'btn sm',
            onClick: () =>
              api.post(`/transactions/${t.id}/keep`, undefined, { version: t.version }).then(
                () => {
                  toast('Kept');
                  onChanged();
                },
                (/** @type {any} */ x) => toast(x.message),
              ),
          }]
          : [],
    },
    {
      id: 'category',
      header: 'Category',
      width: 160,
      cell: (/** @type {any} */ t) => {
        if (t.splits.length) return html`<span class="pill">Split ${t.splits.length} ways</span>`;
        if (t.transferId || t.symbol) return html`<span class="dim small">—</span>`;
        const id = categoryOf(t);
        return id
          ? html`<span class="pill">${cats.byId[id]?.path}</span>`
          : html`<span class="pill warn">Uncategorised</span>`;
      },
      edit: {
        can: canCategorise,
        draw: (/** @type {any} */ t) =>
          html`
            <${Select} value=${typed.current.get(t.id) ?? categoryOf(t) ?? ''}
              aria-label=${'Category of ' + payeeOf(t)} options=${options}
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
        cell: (/** @type {any} */ t) => html`<span class="small dim">${t.accountName}</span>`,
      }]
      : []),
    {
      id: 'receipt',
      header: 'Receipt',
      width: 76,
      cell: () => '',
      tools: (/** @type {any} */ t) =>
        t.receipts
          ? [{
            glyph: 'clip',
            passive: true,
            tip: `${t.receipts} receipt${t.receipts === 1 ? '' : 's'}`,
          }]
          : t.access.writable
          ? [{
            glyph: 'clip',
            cls: 'tone-dim',
            tip: 'Attach a receipt',
            label: `Attach a receipt to ${payeeOf(t)}`,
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
      cell: (/** @type {any} */ t) =>
        html`
          <${Amt} v=${t.amount} signed />${t.reconciled
            ? html`<div class="small dim"><${Icon} name="lock" /> reconciled</div>`
            : t.cleared
            ? html`<div class="small dim"><${Icon} name="check" /> cleared</div>`
            : null}
        `,
    },
    {
      id: 'actions',
      header: '',
      width: 48,
      cell: () => '',
      tools: (/** @type {any} */ t) => {
        const theirs = !t.access.writable && counted.has(t.accountId);
        const name = payeeOf(t);
        const said = theirs
          ? `Leave ${name} out of your budgets`
          : `${t.access.writable ? 'Edit' : 'View'} ${name}`;
        return [{
          glyph: t.access.writable || theirs ? 'pencil' : 'eye',
          cls: 'row-tool',
          tip: said,
          label: said,
          onClick: () => open(t),
        }];
      },
    },
  ], [cats, draft, showAccount, budgets.data, accounts]);

  return html`
    <${DraftForm} f=${f} where=${label ?? 'Transactions'} what="These transactions"
      discard=${() => draft?.revertAll()}
      saved=${() => toast('Saved')}>
      <div class="tx-grid" style=${{ height: height ?? 'calc(100vh - 320px)', minHeight: '320px' }}>
        <${Grid} label=${label ?? 'Transactions'} columns=${columns} source=${result.source}
          rowKey=${(/** @type {any} */ t) => t.id} sort=${result.sort} onSort=${result.setSort}
          selection=${result.selection} onSelect=${result.setSelection}
          layout=${gridLayouts.value[name] ?? { pinned: { end: ['actions'] } }}
          onLayout=${(/** @type {any} */ l) => {
            gridLayouts.value = { ...gridLayouts.value, [name]: l };
          }}
          empty=${empty ?? 'No transactions match'} />
      </div>
      </${DraftForm}>
  `;
}
