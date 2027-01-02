// What an account or a portfolio holds, in a data grid (requirements S12.2.2, S12.2.4, S12.20):
// each security with its quantity, price (its source and day the tooltip), Day, value, cost
// basis and gain; a portfolio's loans and items each a row of their own, with each row's weight;
// Cash and Total frozen at the foot. A holding opens to its lots (S12.20.7), a portfolio's
// naming their accounts, and its 👁 to the holding's dialog (S5.2.3).
import { useMemo } from 'preact/hooks';
import { html } from '../app/html.js';
import { Amt, Pct } from '../kit/amount.js';
import { openDialog } from '../kit/dialog.js';
import { dayOf, dayTip, HoldingDialog, priceSaid } from './holding-dialog.js';
import { date, price, quantity, symbol } from '../kit/format.js';
import { useFormats } from '../kit/formats.js';
import { StatePill } from '../kit/state.js';
import { Grid } from '../kit/grid/grid.js';
import { heldRows } from '../kit/grid/source.js';
import { rowActions } from '../kit/grid/row-actions.js';
import * as msg from '../kit/words.js';

/** Days from a day to today. @param {string} day */
const daysSince = (day) => Math.max(0, Math.round((Date.now() - Date.parse(day)) / 86400000));

/** A lot's term, as its Term column's filter checks it (S12.20.17.5). */
const TERMS = [
  { value: 'long', label: 'Long' },
  { value: 'short', label: 'Short' },
  { value: 'unknown', label: 'Term unknown' },
];

/** @param {any} l */
const termOf = (l) => (l.acquiredMissing ? 'unknown' : l.longTerm ? 'long' : 'short');

/** A holding's own figure; another row (an item, a loan) has none. @param {(x: any) => any} get */
const held = (get) => (/** @type {any} */ x) => (x.row === 'holding' ? get(x) : null);

/** An account holding's lots, read (S3.1): a grid of their own in the row's body. */
const LOT_COLUMNS = [
  {
    id: 'acquired',
    header: 'Acquired',
    filter: { kind: 'date', value: (/** @type {any} */ l) => l.acquiredOn },
    width: 160,
    cell: (/** @type {any} */ l) =>
      html`${date(l.acquiredOn)}${
        l.standIn
          ? html`
            ${' '}<${StatePill}
              why="From the broker's positions: earlier history was not imported">stand-in</${StatePill}>
          `
          : null
      }`,
  },
  {
    id: 'quantity',
    header: 'Quantity',
    filter: { kind: 'number', value: (/** @type {any} */ l) => l.quantity },
    width: 120,
    num: true,
    cell: (/** @type {any} */ l) => quantity(l.quantity),
  },
  {
    id: 'held',
    header: 'Held',
    filter: {
      kind: 'number',
      value: (/** @type {any} */ l) => (l.acquiredMissing ? null : daysSince(l.acquiredOn)),
    },
    width: 110,
    num: true,
    cell: (/** @type {any} */ l) =>
      l.acquiredMissing
        ? html`<span class="dim">—</span>`
        : `${daysSince(l.acquiredOn).toLocaleString()} days`,
  },
  {
    id: 'term',
    header: 'Term',
    filter: {
      kind: 'choice',
      value: termOf,
      choices: () => TERMS,
    },
    width: 130,
    cell: (/** @type {any} */ l) =>
      l.acquiredMissing
        ? html`<${StatePill} tone="warn" why="When they were bought is not known yet">term unknown</${StatePill}>`
        : l.longTerm
        ? 'Long'
        : 'Short',
  },
  {
    id: 'basis',
    header: 'Cost Basis',
    filter: { kind: 'amount', value: (/** @type {any} */ l) => l.basis },
    width: 140,
    num: true,
    cell: (/** @type {any} */ l) =>
      l.basis ? html`<${Amt} v=${l.basis} />` : html`
        <${StatePill} tone="warn" why="Moved in without its cost: type it on the shares moved in."
        >missing</${StatePill}>
      `,
  },
];

/** A portfolio's lot names its account (S5.2.3.2). */
const LOT_ACCOUNT = {
  id: 'account',
  header: 'Account',
  filter: { kind: 'text', value: (/** @type {any} */ l) => l.account },
  width: 180,
  cell: (/** @type {any} */ l) => l.account,
};

/**
 * `scope` is the account's or the portfolio's path (`/accounts/<id>`), for the holding's
 * dialog; `accounts` says it is a portfolio's, its holdings naming their accounts.
 * @param {{ name: string, label: string, holdings: any[], others?: any[],
 *   foot: { label: string, value: any, note?: any }[], weights?: boolean, accounts?: boolean,
 *   lots?: boolean, empty?: string, fill?: boolean, scope: string }} p
 */
export function HoldingsGrid(p) {
  const fmt = useFormats();
  // Held whole: the same source while the same rows, so the grid keeps its place.
  const source = useMemo(
    () =>
      heldRows([
        ...p.holdings.map((x) => ({ ...x, row: 'holding' })),
        ...(p.others ?? []).map((x) => ({ ...x, row: 'other' })),
      ]),
    [p.holdings, p.others],
  );
  const keyOf = (/** @type {any} */ x) =>
    x.row === 'holding' ? x.instrumentId : `${x.accountId}:${x.kind}:${x.name}`;
  const columns = [
    {
      id: 'symbol',
      header: 'Symbol',
      filter: {
        kind: 'text',
        value: (/** @type {any} */ x) => (x.row === 'holding' ? x.symbol : x.name),
      },
      width: 170,
      cell: (/** @type {any} */ x) =>
        x.row === 'foot'
          ? html`<b>${x.label}</b>`
          : x.row === 'other'
          ? html`<b>${x.name}</b><div class="small dim">${x.account}</div>`
          : html`<b>${symbol(x.symbol)}</b>${
            x.stale
              ? html`
                ${' '}<${StatePill} tone="warn"
                  why="Its price is past its source's threshold">stale</${StatePill}>
              `
              : null
          }${
            x.unknownSymbol
              ? html`<div class="small" style=${{ color: 'var(--ask)' }}>${
                msg.text('state.symbol-unknown', { symbol: symbol(x.symbol) })
              }</div>`
              : null
          }${
            p.accounts && x.accounts?.length
              ? html`<div class="small dim">${x.accounts.join(', ')}</div>`
              : null
          }`,
    },
    {
      id: 'name',
      header: 'Name',
      filter: {
        kind: 'text',
        value: (/** @type {any} */ x) => (x.row === 'holding' ? x.name : null),
      },
      width: 200,
      grow: true,
      cell: (/** @type {any} */ x) =>
        html`<span class="dim">${
          x.row === 'holding'
            ? x.name || ''
            : x.row === 'other'
            ? (x.kind === 'loan' ? 'Owed on the loan' : 'Item')
            : ''
        }</span>`,
    },
    {
      id: 'quantity',
      header: 'Quantity',
      filter: { kind: 'number', value: held((x) => x.quantity) },
      width: 120,
      num: true,
      cell: (/** @type {any} */ x) =>
        x.row !== 'holding'
          ? ''
          : x.symbol === 'BTC'
          ? fmt.bitcoin(x.quantity)
          : quantity(x.quantity),
    },
    {
      id: 'price',
      header: 'Price',
      filter: { kind: 'amount', value: held((x) => x.price) },
      width: 110,
      num: true,
      cell: (/** @type {any} */ x) =>
        x.row !== 'holding'
          ? ''
          : html`<span class="amt" data-tip=${priceSaid(x)}>${
            x.price ? price(x.price) : '—'
          }</span>`,
    },
    {
      id: 'day',
      header: 'Day',
      filter: { kind: 'number', value: held((x) => x.day) },
      width: 90,
      num: true,
      cell: (/** @type {any} */ x) =>
        x.row !== 'holding'
          ? ''
          : html`<span data-tip=${dayTip(x)}><${Pct} v=${dayOf(x)} /></span>`,
    },
    {
      id: 'value',
      header: 'Value',
      filter: { kind: 'amount', value: (/** @type {any} */ x) => x.value },
      width: 130,
      num: true,
      cell: (/** @type {any} */ x) =>
        x.value == null
          ? html`<span class="dim">—</span>`
          : html`<${Amt} v=${x.value} />${
            x.note ? html`<div class="small dim">${x.note}</div>` : null
          }`,
    },
    {
      id: 'cost',
      header: 'Cost Basis',
      filter: { kind: 'amount', value: held((x) => x.costBasis) },
      width: 130,
      num: true,
      cell: (/** @type {any} */ x) =>
        x.row !== 'holding' ? '' : x.costBasis ? html`<${Amt} v=${x.costBasis} />` : html`
          <${StatePill} tone="warn"
            why="Some of its shares have no cost basis yet">basis missing</${StatePill}>
        `,
    },
    {
      id: 'gain',
      header: 'Gain',
      filter: { kind: 'amount', value: held((x) => x.gain) },
      width: 120,
      num: true,
      cell: (/** @type {any} */ x) =>
        x.row !== 'holding'
          ? ''
          : x.gain != null
          ? html`<${Amt} v=${x.gain} signed />`
          : html`<span class="dim">—</span>`,
    },
    ...(p.weights
      ? [{
        id: 'weight',
        header: 'Weight',
        filter: { kind: 'number', value: (/** @type {any} */ x) => x.weight },
        width: 90,
        num: true,
        cell: (/** @type {any} */ x) =>
          x.row === 'foot'
            ? ''
            : x.weight != null
            ? `${x.weight}%`
            : html`<span class="dim">—</span>`,
      }]
      : []),
    rowActions(1, (/** @type {any} */ x) =>
      x.row === 'holding'
        ? [{
          glyph: 'eye',
          cls: 'row-tool',
          tip: `View ${x.symbol}`,
          label: `View ${x.symbol}`,
          asks: true,
          onClick: () =>
            openDialog(HoldingDialog, { h: x, scope: p.scope, portfolio: !!p.accounts }),
        }]
        : []),
  ];
  const lotsOf = (/** @type {any} */ x) =>
    html`
      <${Grid} label=${msg.text('label.lots-of', { symbol: x.symbol })} name=${p.accounts
        ? 'portfolio-lots'
        : 'holding-lots'}
        columns=${p.accounts ? [...LOT_COLUMNS, LOT_ACCOUNT] : LOT_COLUMNS}
        source=${heldRows(x.lots)}
        rowKey=${(/** @type {any} */ l) =>
          `${l.lotId ?? `${l.acquiredOn}:${l.quantity}`}:${l.accountId ?? ''}`}
        height="auto" readonly=${true} />
    `;
  // An account's Holdings is a list page, its grid filling the window; a portfolio's flows with
  // the page (S12.20.16).
  return html`
    <div class=${p.fill ? 'fill' : ''}>
      <${Grid} label=${p.label} columns=${columns} source=${source} rowKey=${keyOf}
        height=${p.fill ? undefined : 'flow'} readonly=${true}
        foot=${p.foot.map((f) => ({ ...f, row: 'foot' }))}
        body=${p.lots ? lotsOf : undefined}
        hasBody=${(/** @type {any} */ x) => x.row === 'holding' && !!x.lots?.length}
        name=${p.name} start=${{ layout: { pinned: { start: ['symbol'] } } }}
        empty=${p.empty ?? 'Nothing held yet'} />
    </div>
  `;
}
