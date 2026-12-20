// Adding or editing a transaction (requirements S2.6): payee, category, memo, tags and splits;
// for an investing account, trades with their instrument, quantity, price and fees; for a
// retirement account, the contribution year and who contributed.
import { useEffect, useRef, useState } from 'preact/hooks';
import { useList } from '../app/hooks.js';
import { ACCEPT, ReceiptLinkRec, uploadAll } from '../components/receipt.js';
import { html } from '../app/html.js';
import { Amt, said } from '../kit/amount.js';
import { api } from '../api/client.js';
import { FIELDS } from '../api/fields.js';
import { canAdd, READ_ONLY, Record, whyRead } from '../app/draft.js';
import { transferLotsLine } from '../app/warnings.js';
import { Dec } from '../kit/dec.js';
import { DraftDialog, RecField, useDraft } from '../components/draft-form.js';
import { useDialogGuide } from '../components/help.js';
import { NewRuleDialog } from '../components/rules.js';
import { Field, NumberInput, Seg, Switch, SwitchRow, TypedInput } from '../kit/fields.js';
import { Reads, useReadWhy } from '../components/reads.js';
import { Icon } from '../kit/icon.js';
import { date as fmtDate, money, symbol } from '../kit/format.js';
import { useFormats } from '../kit/formats.js';
import { CategoryField, useCategories } from '../components/categories.js';
import { BY_TYPE } from '../account-types/index.js';
import { TagsField } from '../components/tags.js';
import { confirmAction } from '../kit/confirm.js';
import { openDialog } from '../kit/dialog.js';
import { Action } from '../kit/state.js';
import { asNumber, ListGrid } from '../components/listgrid.js';

const BANK_KINDS = /** @type {[string, string][]} */ ([
  ['withdrawal', 'Money out'],
  ['deposit', 'Money in'],
  ['transfer', 'Transfer'],
  ['interest', 'Interest'],
  ['fee', 'Fee'],
]);
const TRADE_KINDS = /** @type {[string, string][]} */ ([
  ['buy', 'Buy'],
  ['sell', 'Sell'],
  ['dividend', 'Dividend'],
  ['reinvest', 'Reinvested dividend'],
  ['interest', 'Interest'],
  ['capital-gain', 'Capital-gain distribution'],
  ['transfer-in', 'Shares transferred in'],
  ['transfer-out', 'Shares transferred out'],
  ['reward', 'Coins received as income'],
  ['foreign-tax', 'Foreign tax paid'],
  ['deposit', 'Cash in'],
  ['withdrawal', 'Cash out'],
  ['fee', 'Fee'],
]);
const TRADE = ['buy', 'sell', 'reinvest', 'transfer-in', 'transfer-out', 'reward'];
// The other half of a pair its reader doesn't see: never sent, only changed to none.
const UNSEEN_HALF = 'unseen';
// A physical asset's items carry their purchase, improvements and sale: its account takes
// only the transfers that pay for or are paid by them (S1.10).
const ASSET_KINDS = /** @type {[string, string][]} */ ([['transfer', 'Transfer']]);

/**
 * The kinds a transaction of an account of this type may be (S2.1, S1.10).
 * @param {any} type
 */
const kindsFor = (type) => type.investing ? TRADE_KINDS : type.physical ? ASSET_KINDS : BANK_KINDS;

/**
 * The owner's own contribution to a traditional IRA, which is deductible or not (S8.6): money
 * in, not an employer's, a rollover's or a conversion's.
 * @param {Txn} r
 */
const contributes = (r) => {
  const amount = r.get('amount');
  return r.typeOf(r.get('accountId')) === 'ira' &&
    ['deposit', 'transfer'].includes(r.get('kind')) &&
    amount != null && !Dec.of(amount).isNegative() && !Dec.of(amount).isZero() &&
    [null, '', 'employee'].includes(r.get('contributionSource') ?? null);
};

const DEDUCTIBLE = /** @type {[string, string][]} */ ([
  ['', 'Not decided'],
  ['yes', 'Deductible'],
  ['no', 'Not deductible'],
]);

/**
 * Whether a contribution, or a part of it, is deductible (S8.6): a nullable boolean, not
 * decided until chosen, and never read as deductible.
 * @param {{ rec: import('../app/draft.js').Record, label: string, id: string }} p
 */
function Deductible({ rec, label, id }) {
  const v = rec.get('deductible');
  return html`
    <${Field} label=${label} help="deductible" id=${id} error=${rec.error('deductible')}>
      <${Seg} label=${label} value=${v == null ? '' : v ? 'yes' : 'no'} options=${DEDUCTIBLE}
        onChange=${(/** @type {string} */ x) =>
          rec.set('deductible', x === '' ? null : x === 'yes')} />
      </${Field}>
  `;
}

/**
 * A transaction as its dialog's draft edits it (S2.6, S12.15). Its parts are records of their
 * own (`Part`), so each keeps its id, and what pays it back with it (S2.9).
 */
export class Txn extends Record {
  /** @override */
  static prefix = 'Txn';
  /** @override */
  static fields = FIELDS.TxnRecord;
  /** @override */
  static defaults = {
    kind: 'withdrawal',
    payee: null,
    memo: null,
    categoryId: null,
    tagIds: [],
    leftOutOf: [],
    cleared: false,
  };
  /** @override */
  static rules = {
    // A transfer-in's basis and lots are typed with it (S2.6); the one paid back is named
    // (S2.9). What a kind doesn't have goes when it is switched: the save refuses it (R3.11).
    costBasis: { when: (/** @type {Txn} */ r) => r.get('kind') === 'transfer-in' },
    transferLots: { when: (/** @type {Txn} */ r) => r.get('kind') === 'transfer-in' },
    owedBy: { when: (/** @type {Txn} */ r) => r.get('reimbursable') != null },
    // A trade's shares, price and fees, 0 for none; other money has none (R3.11).
    quantity: { when: (/** @type {Txn} */ r) => TRADE.includes(r.get('kind')) },
    price: { when: (/** @type {Txn} */ r) => TRADE.includes(r.get('kind')) },
    fees: { when: (/** @type {Txn} */ r) => TRADE.includes(r.get('kind')) },
    // A dividend's type (S2.5), and money paid in as a contribution (S8.6).
    dividendType: {
      when: (/** @type {Txn} */ r) => ['dividend', 'reinvest'].includes(r.get('kind')),
    },
    contributionYear: {
      when: (/** @type {Txn} */ r) => ['deposit', 'transfer'].includes(r.get('kind')),
    },
    contributionSource: {
      when: (/** @type {Txn} */ r) => ['deposit', 'transfer'].includes(r.get('kind')),
    },
    // Only a contribution to a traditional IRA is deductible or not (S8.6).
    deductible: { when: contributes },
  };
  /** The kinds an account's type takes. @type {(accountId: string) => string[]} */
  kindsOf = () => [];
  /** An account's type. @type {(accountId: string) => string | undefined} */
  typeOf = () => undefined;

  /**
   * A new transaction's account takes a kind its type has: its first, otherwise. A kind that
   * is a trade starts its fees at 0, filled in as if typed: cleared, they stay blank and are
   * refused, never read as none (R3.11). @override
   */
  onSet(/** @type {string} */ name) {
    if (name === 'accountId') {
      const kinds = this.kindsOf(this.get('accountId'));
      if (!kinds.includes(this.get('kind'))) this.set('kind', kinds[0], 'accountId');
    }
    if ((name === 'accountId' || name === 'kind') && TRADE.includes(this.get('kind'))) {
      if (this.get('fees') == null) this.set('fees', '0', name);
    }
  }
}

/** A part of a transaction's amount with its own category (S2.6). */
class Part extends Record {
  /** @override */
  static prefix = 'Split';
  /** @override */
  static fields = FIELDS.SplitRecord;
  /** @override */
  static defaults = {
    categoryId: null,
    memo: null,
    reimbursable: null,
    owedBy: null,
    deductible: null,
  };
  /** @override */
  static ownedBy = ['transactionId'];
}

/** What a transaction's row shows (TxTable): read from it, the dialog leaves them out. */
const ROW = [
  'date',
  'payee',
  'categoryId',
  'accountId',
  'amount',
  'symbol',
  'quantity',
  'price',
  'tagIds',
];

/** A contribution's source, as the line says it. */
const SOURCE_SAID = /** @type {{ [k: string]: string }} */ ({
  employee: 'from its owner',
  employer: 'from an employer',
  rollover: 'a rollover',
  conversion: 'a Roth conversion',
});

/** What a transaction is called in its row. @param {any} t */
const payeeOf = (t) => symbol(t.payee || (t.symbol ? `${t.kind} ${t.symbol}` : t.kind));

/**
 * What a transaction holds beyond its row, as one line of the parts that have a value: its
 * kind, memo, parts, what is paid back, a contribution's year and source, whether it is
 * deductible, a trade's fees and basis (S12.19.5).
 * @param {{ t: Txn, parts: Part[], type: any }} p
 */
function Beyond({ t, parts, type }) {
  const cats = useCategories();
  const kinds = kindsFor(type);
  const kind = kinds.find(([k]) => k === t.get('kind'))?.[1];
  const said = [
    kind,
    t.get('memo'),
    parts.length
      ? 'split: ' +
        parts.map((p) =>
          `${cats.byId[p.get('categoryId')]?.path || 'uncategorised'} ${money(p.get('amount'))}`
        ).join(', ')
      : null,
    t.get('reimbursable') != null
      ? `${money(t.get('reimbursable'))} to be paid back${
        t.get('owedBy') ? ' by ' + t.get('owedBy') : ''
      }`
      : null,
    t.applies('contributionYear') && t.get('contributionYear')
      ? `a contribution for ${t.get('contributionYear')}`
      : null,
    t.applies('contributionSource') && t.get('contributionSource')
      ? SOURCE_SAID[t.get('contributionSource')]
      : null,
    t.applies('deductible') && t.get('deductible') != null
      ? (t.get('deductible') ? 'deductible' : 'not deductible')
      : null,
    t.get('fees') != null && !Dec.of(t.get('fees')).isZero()
      ? `fees ${money(t.get('fees'))}`
      : null,
    t.get('costBasis') != null ? `cost basis ${money(t.get('costBasis'))}` : null,
  ].filter(Boolean);
  return said.length
    ? html`<p class="small dim" style=${{ marginTop: 0 }}>${
      said.map((x, i) => html`${i ? ' · ' : ''}${x}`)
    }</p>`
    : null;
}

/** How much of a lot a sale takes, picked (S2.3, specific identification): a record of the sale. */
class Pick extends Record {
  /** @override */
  static prefix = 'LotPk';
  /** @override */
  static fields = FIELDS.LotPickRecord;
  /** @override */
  static defaults = { quantity: null };
  /** @override */
  static ownedBy = ['saleId'];
}

/**
 * `start` fills a new transaction, such as a trade a statement shows but doesn't read
 * (S1.3.3.8). Opened from its row (`fromRow`) by one who may only read it, the fields the row
 * shows are left out (S12.18.6.5); `budgets`, it opens for what is theirs in it, its leaving
 * out of their own budgets, under one line of what it holds beyond its row (S12.19.5).
 * @param {{ close: (v?: any) => void, txn?: any, start?: any, accounts: any[],
 *   accountId?: string, fromRow?: boolean, budgets?: boolean }} p
 */
export function TransactionDialog({ close, txn, start, accounts, accountId, fromRow, budgets }) {
  const fmt = useFormats();
  useDialogGuide('dialog-transaction');
  const editing = !!txn;
  const readOnly = editing && !txn.access.writable;
  // One who reads it and has budgets that count it: their leave-outs, nothing else (S12.19.5).
  const own = readOnly && !!budgets;
  const writable = accounts.filter((a) => canAdd('Txn', a));
  const kindsOf = (/** @type {string} */ id) => {
    const type = BY_TYPE[accounts.find((a) => a.id === id)?.type] || BY_TYPE.checking;
    return kindsFor(type).map(([k]) => k);
  };
  const f = useDraft(async (draft) => {
    if (editing) {
      const got = await api.get(`/transactions/${txn.id}`);
      // Paired with a half the reader doesn't see: its id unread, the pair still undone by
      // a change to none (S1.7).
      const pair = got.transferId ?? (got.transferPaired ? UNSEEN_HALF : null);
      draft.load(Txn, { ...got, transferWithId: pair });
      const t = /** @type {Txn} */ (draft.records[0]);
      for (const sp of t.get('splits') || []) draft.load(Part, { ...sp, transactionId: t.id });
      for (const p of got.picks || []) draft.load(Pick, { ...p, saleId: t.id });
      return;
    }
    const acct = accountId || writable[0]?.id || '';
    const kind = kindsOf(acct)[0];
    const t = draft.add(Txn, {
      accountId: acct,
      date: fmt.today(),
      kind,
      fees: TRADE.includes(kind) ? '0' : null,
    });
    // What a statement shows, typed in as a person would type it.
    for (const [k, v] of Object.entries(start || {})) {
      if (k in Txn.fields && v !== '' && v != null) t.input(k, String(v));
    }
  }, [txn?.id]);
  const draft = f.draft;
  const t = /** @type {Txn | undefined} */ (draft?.records.find((r) => r instanceof Txn));
  if (t) {
    t.kindsOf = kindsOf;
    t.typeOf = (id) => accounts.find((a) => a.id === id)?.type;
  }
  const parts = /** @type {Part[]} */ (
    (draft?.records || []).filter((r) => r instanceof Part && !r.removed)
  );
  const account = accounts.find((a) => a.id === t?.get('accountId')) || { type: 'checking' };
  const type = BY_TYPE[account.type] || BY_TYPE.checking;
  const kind = t?.get('kind') || '';
  const trade = TRADE.includes(kind);
  // What a corporate action, an assignment or an exercise made keeps the figures it made it
  // with; its notes change (S2.4.7, S3.4).
  const fixed = editing ? txn.figuresFixed || null : null;
  // Bitcoin is typed and shown in the person's unit, BTC or sats (S1.6.4).
  const btc = isBitcoin(t);
  const total = parts.reduce((x, r) => x.add(Dec.of(r.get('amount') ?? 0)), Dec.parse('0'));
  const left = t && t.get('amount') != null ? Dec.of(t.get('amount')).sub(total) : total.neg();
  const deleting = !!t?.removed;
  /** Split…: a part, the category moving to the parts, and the marks with them. */
  const addPart = () => {
    if (!t || !draft) return;
    if (!parts.length) {
      t.set('categoryId', null);
      t.set('reimbursable', null);
      if (t.applies('deductible')) t.set('deductible', null);
    }
    draft.add(Part, { transactionId: t.id, amount: null });
  };
  return html`
    <${DraftDialog} f=${f} close=${close} what="This transaction"
      title=${own
        ? `${payeeOf(txn)} · ${fmtDate(txn.date)} · ${money(txn.amount)}`
        : readOnly
        ? 'Transaction'
        : editing
        ? 'Edit Transaction'
        : 'Add Transaction'}
      done=${deleting ? 'Deleted' : editing ? 'Saved' : 'Added'}
      label=${editing ? 'Save' : 'Add'}
      confirm=${deleting ? 'Delete it anyway' : 'Change it anyway'}
      saveWhy=${!own && readOnly && !draft?.changed ? READ_ONLY : null}
      disabled=${own && !draft?.changed}
      extra=${({ save }) =>
        own
          ? html`<span class="spacer"></span><button type="button" class="btn" onClick=${() =>
            close()}>Close</button>`
          : readOnly
          ? html`<${Action} class="btn danger" why=${READ_ONLY}>Delete</${Action}><span
            class="spacer"></span><button type="button" class="btn" onClick=${() =>
            close()}>Close</button>`
          : html`
            ${editing
              ? html`
                <button type="button" class="btn danger" disabled=${save.busy || !t || !draft}
                  onClick=${async () => {
                    if (!t || !draft) return;
                    const withStock = ['assign', 'exercise'].includes(txn.kind);
                    // A typed reinvestment is its income and the buy: deleting either deletes
                    // both (S2.4.8, S2.5).
                    const reinvested = txn.reinvestmentId ||
                      (txn.kind === 'reinvest' && !txn.imported);
                    const sure = await confirmAction({
                      title: withStock
                        ? 'Delete this transaction and its stock trade?'
                        : reinvested
                        ? 'Delete the reinvestment and its income?'
                        : 'Delete this transaction?',
                    });
                    if (!sure) return;
                    draft.remove(t);
                    const r = await save.run().catch(() => null);
                    // Refused or stale, it stays: only a question keeps the delete waiting.
                    if (r?.status !== 'asks' && r?.status !== 'saved') draft.unremove(t);
                  }}>Delete</button>
              `
              : null}
            ${editing && txn.transferPaired
              // An action's legs stay paired: shown off, saying why (S2.4.7).
              ? html`
                <${Action} class="btn" why=${fixed} disabled=${save.busy || !t}
                  onClick=${async () => {
                    // Enabled once the transaction's draft is loaded, so a click is never lost.
                    if (!t) return;
                    // The match undone through the save, with whatever else was changed here.
                    t.set('transferWithId', null);
                    const r = await save.run().catch(() => null);
                    if (r?.status !== 'asks' && r?.status !== 'saved') t.revert('transferWithId');
                  }}>Not a Transfer</${Action}>
              `
              : null}
            ${editing && !trade && !txn.transferPaired && (txn.payeeRaw || txn.payee)
              ? html`<button type="button" class="btn" onClick=${() =>
                // New rule opens over this dialog, which stays as it is (S2.7.6, S12.15.7).
                openDialog(NewRuleDialog, {
                  fill: {
                    payeeMatch: txn.payeeRaw || txn.payee,
                    categoryId: t?.get('categoryId') || null,
                  },
                })}>Make a Rule</button>`
              : null}<span class="spacer" style=${{ flex: 1 }}></span>
            <button type="button" class="btn" data-cancel>Cancel</button>
          `}>
      ${t && own
        ? html`
          <${Beyond} t=${t} parts=${parts} type=${type} />
          <${InBudgets} txn=${txn} rec=${t} />
          ${txn.receipts && draft
            ? html`<${TxnReceipts} txn=${txn} draft=${draft} canWrite=${false} />`
            : null}
        `
        : t
        ? html`
          <${Reads} why=${readOnly} row=${fromRow ? ROW : []}>
            ${!editing
              ? html`
                <${RecField} rec=${t} name="accountId" label="Account"
                  options=${writable.map((a) => [a.id, a.name])} />
              `
              : null}
            ${fixed ? html`<p class="small dim" style=${{ marginTop: 0 }}>${fixed}</p>` : null}
            <div class="row">
              <${RecField} rec=${t} name="date" label="Date" disabled=${!!fixed} why=${fixed} />
              <${RecField} rec=${t} name="kind" label="Kind"
                options=${kindsFor(type)} disabled=${!!fixed} why=${fixed} />
            </div>
            ${trade
              ? html`
                <div class="row">
                  <${RecField} rec=${t} name="symbol" label="Symbol" disabled=${editing} />
                  <${RecField} rec=${t} name="quantity" label="Quantity" bitcoin=${btc}
                    disabled=${!!fixed} why=${fixed} />
                  <${RecField} rec=${t} name="price" label="Price" disabled=${!!fixed}
                    why=${fixed} />
                </div>
              `
              : null}
            ${kind === 'sell' && type.investing && draft
              ? html`<${LotPicks} t=${t} draft=${draft} saleId=${editing ? txn.id : null} />`
              : null}
            ${kind === 'transfer-out' && type.investing && draft
              ? html`<${GivenLots} t=${t} draft=${draft} />`
              : null}
            <div class="row">
              <${RecField} rec=${t} name="amount" label="Amount" disabled=${!!fixed} why=${fixed} />
              ${trade
                ? html`
                  <${RecField} rec=${t} name="fees" label="Fees" disabled=${!!fixed}
                    why=${fixed} />
                `
                : null}
            </div>
            ${kind === 'transfer-in' ? html`<${TransferLots} t=${t} btc=${btc} />` : null}
            ${!trade
              ? html`
                <${RecField} rec=${t} name="payee" label="Payee" disabled=${!!fixed}
                  why=${fixed} />
              `
              : null}
            ${!trade && !parts.length
              ? html`<${CategoryField} rec=${t} name="categoryId" label="Category" />`
              : null}
            ${!trade
              ? html`
                <div class="field">
                  <div class="toolbar" style=${{ marginBottom: 0 }}>
                    <span class="small dim">${parts.length
                      ? 'Split across categories'
                      : ''}</span><span class="spacer"></span>
                    <${Action} class="btn sm" why=${readOnly ? READ_ONLY : null}
                      onClick=${addPart}>${parts.length ? 'Add a Part' : 'Split…'}</${Action}>
                  </div>
                  ${parts.map((r, i) =>
                    html`
                      <div class="row" key=${r.key} style=${{ alignItems: 'end' }}>
                        <${Field} label=${'Part ' + (i + 1) + ' category'} help="split"
                          id=${'split-' + i + '-category'} error=${r.error('categoryId')}>
                          <${CategoryField} rec=${r} name="categoryId" bare
                            id=${'split-' + i + '-category'} help="split" label=${'Part ' +
                              (i + 1) + ' category'} />
                          </${Field}>
                          <${Field} label=${'Part ' + (i + 1) + ' amount'} help="split"
                            id=${'split-' + i + '-amount'} error=${r.error('amount')}>
                            <${RecField} rec=${r} name="amount" bare label=${'Part ' + (i + 1) +
                              ' amount'} />
                            </${Field}>
                            ${t.applies('deductible')
                              ? html`
                                <${Deductible} rec=${r} label=${'Part ' + (i + 1) + ' deductible'}
                                  id=${'split-' + i + '-deductible'} />
                              `
                              : null}
                            <${Action} class="icon-btn" aria-label=${'Remove part ' +
                              (i + 1)} why=${readOnly ? READ_ONLY : null}
                              onClick=${() => draft?.remove(r)}
                              style=${{ marginBottom: '14px' }}>×</${Action}>
                            </div>
                    `
                  )}
                  ${parts.length
                    ? html`<div class=${'small ' + (left.isZero() ? 'dim' : 'err')}>${
                      left.isZero()
                        ? 'The parts add up.'
                        : html`<${Amt} v=${String(left)} /> still to place`
                    }</div>`
                    : null}
                  ${t.error('splits')
                    ? html`<div class="err">${said(t.error('splits'))}</div>`
                    : null}
                </div>
              `
              : null}
            ${type.contributions && kind === 'deposit'
              ? html`
                <div class="row">
                  <${RecField} rec=${t} name="contributionYear" label="Contribution year" />
                  <${Field} label="Contributed by" id="contribution-source">
                    <${RecField} rec=${t} name="contributionSource" bare label="Contributed by"
                      options=${[
                        ['', '—'],
                        ['employee', 'Me'],
                        ['employer', 'My employer'],
                        ['rollover', 'A rollover'],
                        ['conversion', 'A Roth conversion'],
                      ]} />
                    </${Field}>
                    </div>
              `
              : null}
            ${t.applies('deductible') && !parts.length
              ? html`<${Deductible} rec=${t} label="Deductible" id="deductible" />`
              : null}
            <${RecField} rec=${t} name="memo" label="Memo" />
            ${draft ? html`<${TagsField} rec=${t} draft=${draft} />` : null}
            ${!type.investing && !parts.length
              ? html`
                <${SwitchRow} label="Reimbursable"
                  on=${t.get('reimbursable') != null} onChange=${(/** @type {boolean} */ on) =>
                    t.set(
                      'reimbursable',
                      on && t.get('amount') != null && Dec.of(t.get('amount')).isNegative()
                        ? Dec.of(t.get('amount')).neg()
                        : null,
                    )} />
                ${t.get('reimbursable') != null
                  ? html`
                    <div class="row">
                      <${RecField} rec=${t} name="reimbursable" label="Reimbursable amount" />
                      <${RecField} rec=${t} name="owedBy" label="Owed by" />
                    </div>
                  `
                  : null}
              `
              : null}
          </${Reads}>
          ${editing ? html`<${InBudgets} txn=${txn} rec=${t} />` : null}
          ${editing && draft
            ? html`<${TxnReceipts} txn=${txn} draft=${draft} canWrite=${!readOnly} />`
            : null}
        `
        : null}
    </${DraftDialog}>
  `;
}

/** Whether a trade's instrument is bitcoin. @param {Txn | undefined} t */
const isBitcoin = (t) => String(t?.get('symbol') || '').trim().toUpperCase() === 'BTC';

/**
 * A lot's own columns (S3.5), on the grid (S12.20): when it was bought, how many were held, their
 * cost and their term on the day.
 * @param {(q: any) => string} qty a quantity as the lots show it
 */
const lotColumns = (qty) => [
  {
    id: 'bought',
    header: 'Bought',
    width: 120,
    value: (/** @type {any} */ l) => l.acquiredOn,
    cell: (/** @type {any} */ l) => l.acquiredOn,
  },
  {
    id: 'held',
    header: 'Held',
    width: 140,
    num: true,
    value: (/** @type {any} */ l) => asNumber(l.quantity),
    cell: (/** @type {any} */ l) => qty(l.quantity),
  },
  {
    id: 'cost',
    header: 'Cost',
    width: 130,
    num: true,
    value: (/** @type {any} */ l) => asNumber(l.basis),
    cell: (/** @type {any} */ l) => (l.basis == null ? 'missing' : html`<${Amt} v=${l.basis} />`),
  },
  {
    id: 'term',
    header: 'Term',
    width: 90,
    value: (/** @type {any} */ l) => (l.longTerm ? 'long' : 'short'),
    filter: {
      kind: 'choice',
      value: (/** @type {any} */ l) => (l.longTerm ? 'long' : 'short'),
      choices: () => [{ value: 'long', label: 'long' }, { value: 'short', label: 'short' }],
    },
    cell: (/** @type {any} */ l) => (l.longTerm ? 'long' : 'short'),
  },
];

/**
 * A sale's lots (S2.3): the lots held on its day, each with how many the sale takes from it;
 * typed, the sale is specific identification, and what isn't picked goes oldest first. A lot
 * a wash sale split is listed whole. A pick is a record of the sale, made once a quantity is
 * typed.
 * @param {{ t: Txn, draft: any, saleId: string | null }} p
 */
function LotPicks({ t, draft, saleId }) {
  const fmt = useFormats();
  // What a lot's Take held when its cell's change began: Escape puts it back (S12.20.13).
  const before = useRef(/** @type {Map<string, any>} */ (new Map()));
  const symbol = String(t.get('symbol') || '').trim().toUpperCase();
  const btc = isBitcoin(t);
  /** A quantity as the lots show it: bitcoin in the person's unit. @param {Dec | string} q */
  const qty = (q) => (btc ? fmt.bitcoin(String(q)) : String(q));
  const date = t.get('date');
  const accountId = t.get('accountId');
  const res = useList(
    symbol && date && accountId ? `/accounts/${accountId}/lots` : null,
    saleId ? { date, saleId } : { date },
  );
  const lots = (/** @type {any[]} */ (res.data) || []).filter((l) => l.symbol === symbol);
  const picks =
    /** @type {Pick[]} */ (draft.records.filter((/** @type {any} */ r) =>
      r instanceof Pick && r.get('saleId') === t.id
    ));
  const pickOf = (/** @type {any} */ l) => picks.find((x) => x.get('lotId') === l.lotId);
  // Each lot listed has its pick, made only once a quantity is typed (an optional record).
  useEffect(() => {
    for (const l of lots) {
      if (!picks.some((p) => p.get('lotId') === l.lotId)) {
        // Settled: an empty pick is no change of the person's, and isn't sent.
        draft.add(Pick, { saleId: t.id, lotId: l.lotId }, { optional: true }).settle();
      }
    }
  }, [lots.map((l) => l.lotId).join(), t.id]);
  // A pick read with the sale and emptied is taken away; typed again, it comes back.
  const emptied = picks.map((p) => `${p.id}:${p.get('quantity') == null}`).join();
  useEffect(() => {
    for (const p of picks) {
      if (p.state !== 'read') continue;
      const empty = p.get('quantity') == null;
      if (empty && !p.removed) draft.remove(p);
      else if (!empty && p.removed) draft.unremove(p);
    }
  }, [emptied]);
  if (!symbol || !lots.length) return null;
  const taken = picks.filter((p) => !p.removed && p.get('quantity') != null).reduce(
    (x, p) => x.add(Dec.of(p.get('quantity'))),
    Dec.parse('0'),
  );
  const sold = t.get('quantity') != null ? Dec.of(t.get('quantity')) : null;
  const refused = picks.map((p) => p.error('quantity') || p.error('lotId') || p.error(null))
    .find(Boolean);
  const over = sold != null && taken.cmp(sold) > 0;
  return html`
    <fieldset class="field" style=${{ border: 0, padding: 0, margin: '0 0 14px' }}>
      <legend class="small" style=${{ color: 'var(--fg-dim)' }}>Lots</legend>
      <${ListGrid} label="Lots" name="sale-lots" rows=${lots} readonly=${false}
        rowKey=${(/** @type {any} */ l) => l.lotId} sort=${[{ id: 'bought', desc: false }]}
        columns=${[
          ...lotColumns(qty),
          {
            id: 'take',
            header: 'Take',
            width: 150,
            num: true,
            help: 'take',
            value: (/** @type {any} */ l) => asNumber(pickOf(l)?.get('quantity')),
            cell: (/** @type {any} */ l) => {
              const q = pickOf(l)?.get('quantity');
              return q == null ? '' : qty(q);
            },
            edit: {
              can: (/** @type {any} */ l) => !!pickOf(l),
              draw: (/** @type {any} */ l) => {
                const pick = /** @type {Pick} */ (pickOf(l));
                if (!before.current.has(l.lotId)) before.current.set(l.lotId, pick.get('quantity'));
                return html`
                  <${RecField} rec=${pick} name="quantity" bare help="take" bitcoin=${btc}
                    label=${`Take from the lot bought ${l.acquiredOn}`} />
                `;
              },
              keep: (/** @type {any} */ l) => before.current.delete(l.lotId),
              drop: (/** @type {any} */ l) => {
                if (!before.current.has(l.lotId)) return;
                pickOf(l)?.set('quantity', before.current.get(l.lotId));
                before.current.delete(l.lotId);
              },
              error: (/** @type {any} */ l) => pickOf(l)?.error('quantity') ?? null,
            },
          },
        ]} />
      ${refused ? html`<div class="err">${said(refused)}</div>` : null}
      <div class=${'small ' + (over ? 'err' : 'dim')}>${taken.isZero()
        ? "None picked: the account's lot method chooses."
        : `${qty(taken)} of ${sold != null ? qty(sold) : '?'} picked. ` +
          (over ? 'More than the sale.' : "What isn't picked goes oldest first.")}</div>
    </fieldset>
  `;
}

/**
 * A gift of shares' lots (S7.9.3), listed as a sale lists its picks: each lot it gave, when it
 * was bought, how many were held, their cost and term on the day, and how many were given.
 * The donation names them, so they are read here, never changed.
 * @param {{ t: Txn, draft: any }} p
 */
function GivenLots({ t, draft }) {
  const fmt = useFormats();
  const btc = isBitcoin(t);
  /** @param {Dec | string} q */
  const qty = (q) => (btc ? fmt.bitcoin(String(q)) : String(q));
  const picks =
    /** @type {Pick[]} */ (draft.records.filter((/** @type {any} */ r) =>
      r instanceof Pick && r.get('saleId') === t.id
    ));
  const res = useList(
    picks.length ? `/accounts/${t.get('accountId')}/lots` : null,
    { date: t.get('date'), saleId: t.id },
  );
  const lots = /** @type {any[]} */ (res.data) || [];
  const given = picks.map((p) => [p, lots.find((l) => l.lotId === p.get('lotId'))])
    .filter(([, l]) => l);
  if (!given.length) return null;
  return html`
    <fieldset class="field" style=${{ border: 0, padding: 0, margin: '0 0 14px' }}>
      <legend class="small" style=${{ color: 'var(--fg-dim)' }}>Lots given</legend>
      <${ListGrid} label="Lots given" name="gift-lots" rows=${given.map(([p, l]) => ({
        ...l,
        given: p.get('quantity'),
      }))}
        rowKey=${(/** @type {any} */ l) => l.lotId} sort=${[{ id: 'bought', desc: false }]}
        columns=${[
          ...lotColumns(qty),
          {
            id: 'given',
            header: 'Given',
            width: 140,
            num: true,
            value: (/** @type {any} */ l) => asNumber(l.given),
            cell: (/** @type {any} */ l) => qty(l.given),
          },
        ]} />
    </fieldset>
  `;
}

/**
 * The budgets counting a transaction, what it counts as in each, and each one's leave-out
 * (S7.3.5), kept in the transaction's draft: the category is the transaction's, the same in
 * every budget.
 * @param {{ txn: any, rec: Txn }} p
 */
function InBudgets({ txn, rec }) {
  const res = useList(`/transactions/${txn.id}/budgets`);
  const rows = /** @type {any[]} */ (res.data) || [];
  if (!rows.length) return null;
  const out = /** @type {string[]} */ (rec.get('leftOutOf') || []);
  const flip = (/** @type {any} */ r, /** @type {boolean} */ on) =>
    rec.set(
      'leftOutOf',
      on ? [...out, r.budgetId] : out.filter((x) => x !== r.budgetId),
    );
  return html`
    <fieldset class="field" style=${{ border: 0, padding: 0, margin: '0 0 14px' }}>
      <legend class="small" style=${{ color: 'var(--fg-dim)' }}>In budgets</legend>
      ${rows.map((r) => {
        const left = out.includes(r.budgetId);
        return html`
          <div
            class="list-item"><span class="grow">${r.name}<div class="small dim">${left
              ? 'left out: counts nowhere in it'
              : `counts in ${
                r.countsAs || 'nothing yet: uncategorised'
              }`}</div></span> <span class="small dim">Leave out</span>
                    <${Switch} on=${left} onChange=${(/** @type {boolean} */ on) => flip(r, on)}
                      label=${`Leave out of ${r.name}`} help="leave-out"
                      why=${whyRead(r)} /></div>
        `;
      })}
    </fieldset>
  `;
}

/**
 * The receipts attached to a transaction (S9.3), each opening its file, and a way to add one:
 * uploaded at once, into the inbox, and attached by the transaction's draft when it is saved.
 * @param {{ txn: any, draft: any, canWrite: boolean }} p
 */
function TxnReceipts({ txn, draft, canWrite }) {
  const res = useList(`/transactions/${txn.id}/receipts`);
  const rows = /** @type {any[]} */ (res.data) || [];
  const [names, setNames] = useState(/** @type {{ [id: string]: string }} */ ({}));
  const adding = /** @type {ReceiptLinkRec[]} */ (
    draft.records.filter((/** @type {any} */ x) => x instanceof ReceiptLinkRec && !x.removed)
  );
  const add = async (/** @type {FileList} */ files) => {
    const made = await uploadAll(files);
    setNames((was) => ({ ...was, ...Object.fromEntries(made.map((r) => [r.id, r.fileName])) }));
    for (const r of made) {
      if (rows.some((x) => x.id === r.id)) continue; // the same file, attached already
      draft.add(ReceiptLinkRec, { receiptId: r.id, kind: 'transaction', itemId: txn.id });
    }
  };
  return html`
    <div class="field" data-help="receipts" id="x-receipts">
      <div class="small" style=${{ color: 'var(--fg-dim)', marginBottom: '6px' }}>Receipts</div>
      <div class="toolbar" style=${{ flexWrap: 'wrap', margin: 0 }}>
        ${rows.map((r) =>
          html`
            <a class="pill" href=${`/ui/api/receipts/${r.id}/file`} target="_blank"
              rel="noopener">${r.payee || r.fileName}</a>
          `
        )}
        ${adding.map((x) =>
          html`
            <span class="pill info" title="Attached when you save">${names[x.get('receiptId')] ||
              'Receipt'}</span><button type="button"
              class="icon-btn" aria-label="Don't attach it"
              onClick=${() => draft.remove(x)}><${Icon} name="x" /></button>
          `
        )}
        ${!canWrite
          ? html`<${Action} class="btn sm" why=${READ_ONLY}>Add a Receipt</${Action}>`
          : html`
            <label class="btn sm" for="f-add-receipt">Add a receipt</label>
            <input id="f-add-receipt" class="sr-only" type="file" multiple accept=${ACCEPT}
              onChange=${(/** @type {any} */ e) => {
                add(e.currentTarget.files);
                e.currentTarget.value = '';
              }} />
          `}
      </div>
    </div>
  `;
}

/**
 * Shares moved in, lot by lot (S2.2): when each was bought, how many, and what it
 * cost. None typed, they arrive as one lot whose day bought is missing until it is. Bitcoin's
 * are typed in the person's unit (`btc`).
 * @param {{ t: Txn, btc: boolean }} p
 */
function TransferLots({ t, btc }) {
  const why = useReadWhy();
  const rows = /** @type {any[]} */ (t.get('transferLots') || []);
  /** @param {any[]} next */
  const put = (next) => t.set('transferLots', next.length ? next : null);
  /** @param {number} i @param {string} k @param {string} v */
  const edit = (i, k, v) => put(rows.map((r, j) => (j === i ? { ...r, [k]: v || null } : r)));
  return html`
    <div class="field" id="f-transfer-lots">
      <label>Lots, as bought</label>
      ${rows.map((r, i) =>
        html`
          <div class="row">
            <${TypedInput} kind="date" value=${r.acquiredOn || ''} aria-label=${`Lot ${
              i + 1
            }: bought on`}
              onInput=${(/** @type {string} */ v) => edit(i, 'acquiredOn', v)} />
            <${NumberInput} value=${r.quantity ?? null} bitcoin=${btc} aria-label=${`Lot ${
              i + 1
            }: quantity`}
              placeholder="quantity" onChange=${(/** @type {string | null} */ v) =>
                edit(i, 'quantity', v ?? '')} />
            <${TypedInput} kind="money" value=${r.costBasis || ''} aria-label=${`Lot ${
              i + 1
            }: cost basis`}
              placeholder="cost basis" onInput=${(/** @type {string} */ v) =>
                edit(i, 'costBasis', v)} />
            <${Action} class="btn sm" why=${why} onClick=${() =>
              put(rows.filter((_, j) => j !== i))}>Remove</${Action}>
          </div>
        `
      )}
      <div class="toolbar"><span class="small dim">${transferLotsLine(rows)}</span><span
        class="spacer"></span><${Action} class="btn sm" why=${why} onClick=${() =>
          put([...rows, {
            acquiredOn: null,
            quantity: null,
            costBasis: null,
          }])}>Add a Lot</${Action}></div>
    </div>
  `;
}
