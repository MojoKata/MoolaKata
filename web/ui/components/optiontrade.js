// Recording an option trade (requirements S3.2): buy or sell, to open or to close, a contract
// by its underlying, call or put, strike and expiry.
import { useState } from 'preact/hooks';
import { html } from '../app/html.js';
import { Amt } from '../kit/amount.js';
import { canAdd, Record } from '../app/draft.js';
import { DraftDialog, RecField, useDraft } from './draft-form.js';
import { FIELDS } from '../api/fields.js';
import { api, ApiError } from '../api/client.js';
import { useList, useSubmit } from '../app/hooks.js';
import { symbol } from '../kit/format.js';
import { useFormats } from '../kit/formats.js';
import { Dialog } from '../kit/dialog.js';
import { useDialogGuide } from './help.js';
import { CountInput, errAt, Field, FormError, Seg, TypedInput } from '../kit/fields.js';
import { toast } from '../kit/toast.js';
import { dec } from '../kit/dec.js';

export const ACTIONS = /** @type {[string, string][]} */ ([
  ['buy-to-open', 'Buy to open'],
  ['sell-to-open', 'Sell to open'],
  ['buy-to-close', 'Buy to close'],
  ['sell-to-close', 'Sell to close'],
]);
const clean = (/** @type {string} */ s) => (s ? String(s).replace(/[$,\s]/g, '') : '');

/**
 * An option trade as its dialog's draft makes it (S3.2): a transaction of the trade's kind,
 * `symbol` the underlying, `quantity` the contracts and `price` the premium a share, with the
 * contract's right, strike and expiry; its amount the cash the trade comes to.
 */
/** The fees and commission a contract's trade starts with: ↺ puts them back (R3.11). */
const FEES = '0.65';

class OptionTxn extends Record {
  /** @override */
  static prefix = 'Txn';
  /** @override */
  static fields = FIELDS.TxnRecord;
  /** @override */
  static defaults = { payee: null, memo: null, multiplier: null };
}

/**
 * What a trade does to the account's cash: paid out to buy, received to sell, less fees. Its
 * fields hold only what reads as a number, or nothing (which Save refuses at its field), so
 * the sum is always one.
 */
function cashOf(/** @type {OptionTxn} */ r) {
  const gross = dec(r.get('quantity')).mul(dec(r.get('price'))).mul(100).round(2);
  const fees = dec(r.get('fees'));
  return String(r.get('kind').startsWith('buy') ? gross.neg().sub(fees) : gross.sub(fees));
}

/** Whether a trade's contracts and premium are both given, so what it comes to can be said. */
const priced = (/** @type {OptionTxn} */ r) =>
  !dec(r.get('quantity')).isZero() && !dec(r.get('price')).isZero();

/**
 * `start` fills the dialog in: a position's **Close…** gives its contract itself
 * (`instrumentId`, whose `symbol` names the dialog), its closing action and its contracts; the
 * server trades that contract as it is, an adjusted one too (S3.2, S3.10.2), so its terms
 * aren't asked. Typed by hand, the terms make a standard contract.
 * @param {{ close: (v?: any) => void, accountId?: string, start?: any }} p
 */
export function OptionTrade({ close, accountId, start }) {
  const fmt = useFormats();
  useDialogGuide('dialog-option-trade');
  const accounts = useList('/accounts');
  const list = (/** @type {any[]} */ (accounts.data) || []).filter((a) =>
    a.investing && !a.closedOn && canAdd('Txn', a)
  );
  // The account given, or the first the list offers, until another is chosen.
  const f = useDraft(async (draft) => {
    const first = accountId || (/** @type {any[]} */ ((await api.get('/accounts')).items))
      .find((a) => a.investing && !a.closedOn && canAdd('Txn', a))?.id;
    draft.add(OptionTxn, {
      accountId: first || null,
      date: fmt.today(),
      kind: start?.action || 'sell-to-open',
      ...(start?.instrumentId
        ? { instrumentId: start.instrumentId, symbol: null, right: null }
        : { symbol: '', right: 'put', strike: null, expiry: null }),
      quantity: start?.contracts || '1',
      price: null,
      fees: FEES,
    });
  }, [accountId]);
  const rec = /** @type {OptionTxn | undefined} */ (f.draft?.records[0]);
  const cash = rec ? cashOf(rec) : null;
  // A save runs only once the draft is read, so its trade is there.
  const before = () => {
    /** @type {OptionTxn} */ (rec).set('amount', cash);
  };
  return html`
    <${DraftDialog} f=${f} title=${start?.symbol ? `Close ${symbol(start.symbol)}` : 'Add Trade'}
      close=${close} what="This trade" label="Record" done="Trade recorded" before=${before}
      disabled=${!rec?.get('accountId')}>
      ${rec
        ? html`
          <div class="field" data-help="action" id="x-action"><label>Trade</label>
            <${Seg} label="Trade" value=${rec.get('kind')} onChange=${(/** @type {string} */ v) =>
              rec.set('kind', v)} options=${ACTIONS} /></div>
          <div class="row">
            <${RecField} rec=${rec} name="accountId" label="Account" id="account"
              options=${list.map((a) => [a.id, a.name])} />
            <${RecField} rec=${rec} name="date" label="Date" type="date" />
          </div>
          ${start?.instrumentId ? null : html`
            <div class="row">
              <${RecField} rec=${rec} name="symbol" label="Underlying" />
              <${RecField} rec=${rec} name="right" label="Call or put" id="right"
                options=${[['call', 'Call'], ['put', 'Put']]} />
              <${RecField} rec=${rec} name="strike" label="Strike" />
              <${RecField} rec=${rec} name="expiry" label="Expiry" type="date" />
            </div>
          `}
          <div class="row">
            <${RecField} rec=${rec} name="quantity" label="Contracts" />
            <${RecField} rec=${rec} name="price" label="Premium" />
            <${RecField} rec=${rec} name="fees" label="Fees and commission" id="fees"
              reset=${{ value: FEES, label: '$0.65' }} />
          </div>
          ${priced(rec)
            ? html`<p class="small dim">${
              dec(cash).isNegative() ? 'Paid' : 'Received'
            }: ${html`<${Amt} v=${String(dec(cash).abs())} />`}.</p>`
            : null}
        `
        : null}
    </${DraftDialog}>
  `;
}

/** An option's end: expired, assigned (short) or exercised (long) (S3.4, S3.6). */
/** @param {{ close: (v?: any) => void, row: any }} p */
export function Settle({ close, row }) {
  useDialogGuide('dialog-option-settle');
  const short = row.side === 'short';
  const held = dec(row.quantity).abs().toNumber(); // contracts: a whole number
  const [f, setF] = useState({
    how: row.inTheMoney === false ? 'expired' : short ? 'assign' : 'exercise',
    // Opened from an option's row, which has its expiry (S3.4).
    date: row.expiry,
    contracts: '',
  });
  const set = (/** @type {string} */ k) => (/** @type {any} */ x) => setF({ ...f, [k]: x });
  const save = useSubmit(async () => {
    // A blank is refused at its field, never sent (R3.11): its **all** fills in those held.
    if (!clean(f.contracts)) {
      const required = { field: 'contracts', code: 'required', message: 'Required.' };
      throw new ApiError(422, { detail: 'Required.', errors: [required] });
    }
    await api.post(`/accounts/${row.accountId}/options/${row.instrumentId}/settle`, {
      how: f.how,
      date: f.date,
      contracts: clean(f.contracts),
    });
    toast(`${symbol(row.symbol)}: recorded`);
    close(true);
  });
  const e = save.error;
  return html`
    <${Dialog} title=${`${symbol(row.symbol)}: What Happened?`} close=${close} onSubmit=${() =>
      save.run().catch(() => {})}
      footer=${html`<button class="btn primary" disabled=${save.busy}>Record</button>`}>
      <div class="field" data-help="how" id="x-how"><label>It was</label>
        <${Seg} label="It was" value=${f.how} onChange=${set('how')} options=${[
          ['expired', 'Expired worthless'],
          short ? ['assign', 'Assigned'] : ['exercise', 'Exercised'],
        ]} /></div>
      <div class="row">
        <${Field} label="On" id="settle-date" error=${errAt(e, 'date')}>
          <${TypedInput} kind="date"
            value=${f.date} onInput=${set('date')} />
          </${Field}>
          <${Field} label="Contracts" id="settle-contracts" error=${errAt(e, 'contracts')}>
            <${CountInput} value=${f.contracts} onInput=${set('contracts')} max=${held}
              noun="contracts" />
            </${Field}>
            </div>
            <${FormError} error=${e} shown=${['date', 'contracts']} />
            </${Dialog}>
  `;
}

/** A typed mark for an option the source doesn't price (S3.7, S4.5). */
/** @param {{ close: (v?: any) => void, row: any }} p */
export function Mark({ close, row }) {
  const fmt = useFormats();
  useDialogGuide('dialog-option-mark');
  // A price typed for a day is changed; a day without one gets one (S4.10).
  const [day, setDay] = useState(fmt.today());
  const f = useDraft(async (draft) => {
    const closes = await api.get(`/instruments/${row.instrumentId}/prices`, {
      from: day,
      to: day,
    });
    const mine = closes.items.find((/** @type {any} */ c) => c.id && c.date === day);
    if (mine) draft.load(TypedPriceRec, { ...mine, instrumentId: row.instrumentId });
    else draft.add(TypedPriceRec, { instrumentId: row.instrumentId, date: day });
  }, [row.instrumentId, day]);
  const rec = f.draft?.records[0];
  return html`
    <${DraftDialog} f=${f} title=${`Mark ${symbol(row.symbol)}`} close=${close} what="This mark"
      done=${`${symbol(row.symbol)}: marked`}>
      <div class="row">
        <${Field} label="On" id="mark-date" error=${rec?.error('date')}>
          <${TypedInput} kind="date" value=${day} onInput=${setDay} />
        </${Field}>
        ${rec
          ? html`
            <${RecField} rec=${rec} name="close" label="Mark" id="mark-price" />
          `
          : null}
      </div>
    </${DraftDialog}>
  `;
}

/** A price its typer typed for a day (S4.10). */
class TypedPriceRec extends Record {
  /** @override */
  static prefix = 'TyPrc';
  /** @override */
  static fields = FIELDS.TypedPriceRecord;
}
