// A sale's lots picked (requirements S2.3, specific identification) and a gift of shares' lots
// (S7.9.3): shared by the transaction dialog and the trade dialog, which record buys and sales
// alike.
import { useEffect } from 'preact/hooks';
import { Refusal } from '../kit/fields.js';
import { html } from '../app/html.js';
import { useList } from '../app/hooks.js';
import { Record } from '../app/draft.js';
import { FIELDS } from '../api/fields.js';
import { Amt } from '../kit/amount.js';
import { Dec } from '../kit/dec.js';
import { quantity } from '../kit/format.js';
import { useFormats } from '../kit/formats.js';
import { RecField } from './draft-form.js';
import { asNumber, ListGrid, useRecEdit } from './listgrid.js';
import * as msg from '../kit/words.js';

/** How much of a lot a sale takes, picked (S2.3, specific identification): a record of the sale. */
export class Pick extends Record {
  /** @override */
  static prefix = 'LotPk';
  /**
   * A Take left empty is no pick (S2.3), never a blank refused: a new one isn't sent, a saved
   * one emptied is taken away (`LotPicks`), so none goes to the server without its quantity.
   * @override
   */
  static fields = {
    ...FIELDS.LotPickRecord,
    quantity: { ...FIELDS.LotPickRecord.quantity, nullable: true },
  };
  /** @override */
  static defaults = { quantity: null };
  /** @override */
  static ownedBy = ['saleId'];
}

/**
 * Whether a trade's instrument is bitcoin.
 * @param {import('../app/draft.js').Record | undefined} t
 */
export const isBitcoin = (t) => String(t?.get('symbol') || '').trim().toUpperCase() === 'BTC';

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

/** What isn't picked goes by, as the lots say it (S2.3): the account's method, or first in. */
const REST = /** @type {{ [k: string]: string }} */ ({
  fifo: "What is not picked goes by the account's method: FIFO.",
  lifo: "What is not picked goes by the account's method: LIFO.",
  hifo: "What is not picked goes by the account's method: HIFO.",
  'first-in': 'What is not picked goes first in.',
});

/**
 * A sale's lots (S2.3): the lots held on its day, each with how many the sale takes from it;
 * typed, the sale is specific identification, and what isn't picked goes by the account's lot
 * method (first in under specific identification, and for a listed share under average cost).
 * A fund's or coin's shares sold at average cost are one pool, with no lots to pick. A lot a
 * wash sale split is listed whole. A pick is a record of the sale, made once a quantity is
 * typed.
 * @param {{ t: import('../app/draft.js').Record, draft: any, saleId: string | null }} p
 */
export function LotPicks({ t, draft, saleId }) {
  const fmt = useFormats();
  const edit = useRecEdit();
  const symbol = String(t.get('symbol') || '').trim().toUpperCase();
  const btc = isBitcoin(t);
  /** A quantity as the lots show it: bitcoin in the person's unit. @param {Dec | string} q */
  const qty = (q) => (btc ? fmt.bitcoin(String(q)) : quantity(String(q)));
  const date = t.get('date');
  const accountId = t.get('accountId');
  const res = useList(
    symbol && date && accountId ? `/accounts/${accountId}/lots` : null,
    saleId ? { date, saleId } : { date },
  );
  const lots = (/** @type {any[]} */ (res.data) || []).filter((l) => l.symbol === symbol);
  const rest = lots[0]?.restBy;
  const averaged = rest === 'average';
  const picks =
    /** @type {Pick[]} */ (draft.records.filter((/** @type {any} */ r) =>
      r instanceof Pick && r.get('saleId') === t.id
    ));
  const pickOf = (/** @type {any} */ l) => picks.find((x) => x.get('lotId') === l.lotId);
  // Each lot listed has its pick, made only once a quantity is typed (an optional record).
  useEffect(() => {
    if (averaged) return;
    for (const l of lots) {
      if (!picks.some((p) => p.get('lotId') === l.lotId)) {
        // Settled: an empty pick is no change of the person's, and isn't sent.
        draft.add(Pick, { saleId: t.id, lotId: l.lotId }, { optional: true }).settle();
      }
    }
  }, [lots.map((l) => l.lotId).join(), t.id, averaged]);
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
  const over = !averaged && sold != null && taken.cmp(sold) > 0;
  // The picks' state, in one status line: a pool with none to pick, none picked, or how many.
  const state = averaged
    ? 'Average cost: no lots to pick'
    : taken.isZero()
    ? "None picked: the account's lot method chooses."
    : `${qty(taken)} of ${sold != null ? qty(sold) : '?'} picked. ` +
      (over ? 'More than the sale.' : REST[rest] || '');
  return html`
    <fieldset class="field" style=${{ border: 0, padding: 0, margin: '0 0 14px' }}>
      <legend class="small" style=${{ color: 'var(--fg-dim)' }}>Lots</legend>
      ${averaged ? null : html`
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
              edit: edit(
                pickOf,
                'quantity',
                (/** @type {any} */ l, /** @type {Pick} */ pick) =>
                  html`
                    <${RecField} rec=${pick} name="quantity" bare help="take" bitcoin=${btc}
                      label=${msg.text('label.take-from-lot', { on: l.acquiredOn })} />
                  `,
              ),
            },
          ]} />
      `}
      ${refused ? html`<${Refusal} error=${refused} />` : null}
      <div class=${'small ' + (over ? 'err' : 'dim')} role="status">${state}</div>
    </fieldset>
  `;
}

/**
 * A gift of shares' lots (S7.9.3), listed as a sale lists its picks: each lot it gave, when it
 * was bought, how many were held, their cost and term on the day, and how many were given.
 * The donation names them, so they are read here, never changed.
 * @param {{ t: import('../app/draft.js').Record, draft: any }} p
 */
export function GivenLots({ t, draft }) {
  const fmt = useFormats();
  const btc = isBitcoin(t);
  /** @param {Dec | string} q */
  const qty = (q) => (btc ? fmt.bitcoin(String(q)) : quantity(String(q)));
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
