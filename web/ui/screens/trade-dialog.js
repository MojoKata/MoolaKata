// Recording a trade (requirements S3.2, S12.2.5): shares of a stock, ETF or fund, an option, or
// coins, the kind chosen in the dialog by its chips, never taken from the Positions screen's
// Show filter. Each kind keeps a draft of its own, so a kind left and chosen again still holds
// what was typed in it; Record saves the one shown. Shares and coins are bought and sold as the
// transaction dialog does it, with its record and a sale's lots picked (S2.3); an option as its
// own form does (S3.2).
import { useState } from 'preact/hooks';
import { html } from '../app/html.js';
import { useList } from '../app/hooks.js';
import { canAdd } from '../app/draft.js';
import { api } from '../api/client.js';
import { BY_TYPE } from '../account-types/index.js';
import { Amt } from '../kit/amount.js';
import { Chips } from '../kit/bits.js';
import { dec } from '../kit/dec.js';
import { symbol } from '../kit/format.js';
import { useFormats } from '../kit/formats.js';
import { DraftDialog, RecField, useDraft } from '../components/draft-form.js';
import { useDialogGuide } from '../components/help.js';
import { isBitcoin, LotPicks } from '../components/lot-picks.js';
import { optionCash, OptionFields, useOptionDraft } from '../components/optiontrade.js';
import { Txn } from './transaction-dialog.js';

/** The kinds of trade, as the dialog's chips name them. */
export const KINDS = /** @type {[string, string][]} */ ([
  ['stock', 'Stock / ETF'],
  ['option', 'Option'],
  ['crypto', 'Crypto'],
]);

/** A trade of shares or coins: bought or sold. */
const SIDES = /** @type {[string, string][]} */ ([['buy', 'Buy'], ['sell', 'Sell']]);

/**
 * Whether an account is offered for a trade of shares or coins: an investing account, open,
 * that may take it, and one that holds that kind, as the transactions' own rules refuse a kind
 * an account doesn't hold (S1.1, S2.1): coins in a crypto exchange's or a wallet's, a stock,
 * ETF or fund in any other.
 * @param {string} kind `stock` or `crypto` @param {any} a an account, as `/accounts` lists it
 */
export function takesShares(kind, a) {
  if (!a.investing || a.closedOn || !canAdd('Txn', a)) return false;
  return (BY_TYPE[a.type]?.group === 'crypto') === (kind === 'crypto');
}

/**
 * A trade of shares or coins, as the transaction dialog's record makes it (S2.6): its account,
 * symbol, buy or sell, quantity, price, fees and day; its amount the cash it comes to.
 * @param {any} t
 */
function shareCash(t) {
  const gross = dec(t.get('quantity')).mul(dec(t.get('price'))).round(2);
  const fees = dec(t.get('fees'));
  return String(t.get('kind') === 'buy' ? gross.neg().sub(fees) : gross.sub(fees));
}

/**
 * The draft of a trade of shares or coins: the account given when it holds the kind, else the
 * first that does; `start` a position's **Close…**: its symbol, the trade that closes it and
 * all it holds.
 * @param {string} kind @param {Promise<any>} listed @param {string | undefined} accountId
 * @param {any} start
 */
function useShareDraft(kind, listed, accountId, start) {
  const fmt = useFormats();
  return useDraft(async (draft) => {
    const items = /** @type {any[]} */ ((await listed).items);
    const fits = items.filter((a) => takesShares(kind, a));
    const t = /** @type {Txn} */ (draft.add(Txn, {
      accountId: (fits.find((a) => a.id === accountId) || fits[0])?.id || null,
      date: fmt.today(),
      kind: start?.action || 'buy',
      symbol: start?.symbol || null,
      quantity: start?.quantity || null,
      price: null,
      fees: '0',
    }));
    // A buy or a sale, whichever account is chosen.
    t.kindsOf = () => SIDES.map(([k]) => k);
    t.typeOf = (id) => items.find((a) => a.id === id)?.type;
  }, [accountId]);
}

/**
 * The kind of shares an account of this type holds, which its own **Add Trade** opens on
 * (S12.2.5): coins in a crypto exchange or a wallet, a stock, ETF or fund in any other.
 * @param {string} type
 */
export const kindHeld = (type) => (BY_TYPE[type]?.group === 'crypto' ? 'crypto' : 'stock');

/**
 * `accountId` and `kind` an account's own **Add Trade** (its Holdings), opening on the kind it
 * holds (`kindHeld`); without them on Option (S12.2.5). `start` a position's **Close…**: its
 * `kind` (stock, option or crypto), its symbol naming the dialog, and what the kind's draft
 * starts with.
 * @param {{ close: (v?: any) => void, accountId?: string, start?: any, kind?: string }} p
 */
export function TradeDialog({ close, accountId, start, kind: opening }) {
  const [kind, setKind] = useState(start?.kind || opening || 'option');
  useDialogGuide(kind === 'option' ? 'dialog-option-trade' : 'dialog-trade');
  const accounts = /** @type {any[]} */ (useList('/accounts').data) || [];
  // One read of the accounts for every kind's draft to start from.
  const [listed] = useState(() => api.get('/accounts'));
  const from = (/** @type {string} */ k) => (start?.kind === k ? start : undefined);
  const drafts = /** @type {{ [k: string]: ReturnType<typeof useDraft> }} */ ({
    stock: useShareDraft('stock', listed, accountId, from('stock')),
    option: useOptionDraft(listed, accountId, from('option')),
    crypto: useShareDraft('crypto', listed, accountId, from('crypto')),
  });
  const f = drafts[kind];
  const rec = /** @type {any} */ (f.draft?.records[0]);
  const option = kind === 'option';
  // A save runs only once the draft is read, so its trade is there.
  const before = () => {
    rec.set('amount', option ? optionCash(rec) : shareCash(rec));
  };
  return html`
    <${DraftDialog} f=${f} title=${from(kind)?.symbol
      ? `Close ${symbol(start.symbol)}`
      : 'Add Trade'}
      close=${close} what="This trade" label="Record" done="Trade recorded" before=${before}
      changed=${() => Object.values(drafts).some((d) => !!d.draft?.changed)}
      disabled=${!rec?.get('accountId')}>
      <div class="toolbar" data-help="kind">
        <${Chips} label="Kind" value=${kind} onChange=${setKind} options=${KINDS} />
      </div>
      ${!rec
        ? null
        : option
        ? html`<${OptionFields} rec=${rec} accounts=${accounts} start=${from('option')} />`
        : html`
          <${ShareFields} t=${rec} draft=${f.draft} accounts=${accounts.filter((a) =>
            takesShares(kind, a)
          )} />
        `}
    </${DraftDialog}>
  `;
}

/**
 * A trade of shares or coins' fields (S2.6): the account, symbol, buy or sell, quantity (bitcoin
 * in the person's unit, S1.6.4), price, fees and day; a sale's lots to pick (S2.3); and the cash
 * it comes to once its quantity and price are given.
 * @param {{ t: Txn, draft: any, accounts: any[] }} p
 */
function ShareFields({ t, draft, accounts }) {
  const cash = dec(shareCash(t));
  const priced = !dec(t.get('quantity')).isZero() && !dec(t.get('price')).isZero();
  return html`
    <${RecField} rec=${t} name="accountId" label="Account" id="account"
      options=${accounts.map((a) => [a.id, a.name])} />
    <div class="row">
      <${RecField} rec=${t} name="symbol" label="Symbol" />
      <${RecField} rec=${t} name="kind" label="Action" id="side" options=${SIDES} />
    </div>
    <div class="row">
      <${RecField} rec=${t} name="quantity" label="Quantity" bitcoin=${isBitcoin(t)} />
      <${RecField} rec=${t} name="price" label="Price" />
      <${RecField} rec=${t} name="fees" label="Fees" />
    </div>
    <${RecField} rec=${t} name="date" label="Date" type="date" />
    ${t.get('kind') === 'sell' ? html`<${LotPicks} t=${t} draft=${draft} saleId=${null} />` : null}
    ${priced
      ? html`<p class="small dim">${cash.isNegative() ? 'Paid' : 'Received'}: <${Amt}
          v=${String(cash.abs())} />.</p>`
      : null}
  `;
}
