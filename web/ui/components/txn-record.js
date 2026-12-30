// A transaction as a draft holds it (requirements S2.1, S12.15): its record, in a module of its
// own, so a screen that makes or edits one without its dialog loads no dialog (S17.3.4).
import { FIELDS } from '../api/fields.js';
import { Record } from '../app/draft.js';
import { Dec } from '../kit/dec.js';

/** The kinds that are trades: their shares, price and fees. */
export const TRADE = ['buy', 'sell', 'reinvest', 'transfer-in', 'transfer-out', 'reward'];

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
