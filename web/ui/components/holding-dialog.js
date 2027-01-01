// A holding's dialog (requirements S5.2.3.3), from the 👁 at its row's end, read only: its name,
// its price with its source and day, Day, value, cost basis and gain; its closes and typed
// prices over the past two years with the buys ▲ and sells ▼ of the accounts in view marked;
// and its lots, each naming its account in a portfolio.
import { html } from '../app/html.js';
import { useList } from '../app/hooks.js';
import { PriceChart } from '../charts/chart.js';
import { Amt, Pct } from '../kit/amount.js';
import { Failed, Loading } from '../kit/bits.js';
import { dec } from '../kit/dec.js';
import { Dialog } from '../kit/dialog.js';
import { date, price, quantity, symbol } from '../kit/format.js';
import { Grid } from '../kit/grid/grid.js';
import { heldRows } from '../kit/grid/source.js';
import { StatePill } from '../kit/state.js';
import * as msg from '../kit/words.js';

/** What a price is, for its tooltip. @param {any} x */
export const priceSaid = (x) =>
  x.price
    ? msg.text('label.price-as-of', {
      source: x.priceSource === 'close'
        ? 'Daily close'
        : x.priceSource === 'statement'
        ? "The broker's statement value"
        : x.priceSource === 'manual'
        ? 'A typed price'
        : x.priceSource === 'fixed'
        ? 'A fixed $1'
        : x.priceSource === 'intrinsic'
        ? 'Its intrinsic value'
        : 'The last trade',
      on: x.priceAsOf,
    })
    : 'No price yet';

const WEEKDAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];

/**
 * What Day is, for its tooltip (S5.2.3.1): the change on the price's own day, that day named;
 * none where the price has nothing the day before to compare with. @param {any} x
 */
export function dayTip(x) {
  if (x.day == null) {
    return x.price ? 'No daily price the day before to compare with' : 'No price yet';
  }
  const [y, m, d] = String(x.priceAsOf).split('-').map(Number);
  const wd = WEEKDAYS[new Date(Date.UTC(y, m - 1, d)).getUTCDay()];
  return msg.text('label.change-on-day', { weekday: wd, on: x.priceAsOf });
}

/**
 * Day to two places, as the mockup shows it ("+0.62%", "+10.00%"): the server sends a whole
 * figure without its places. @param {any} x
 */
export const dayOf = (x) => (x.day == null ? null : dec(x.day).round(2));

/** Two years back from today, as the price list takes a day. */
function twoYearsAgo() {
  const d = new Date();
  d.setFullYear(d.getFullYear() - 2);
  return d.toISOString().slice(0, 10);
}

/** A figure in the dialog's line: its label over its value. @param {{ label: string, children?: any }} p */
function Figure({ label, children }) {
  return html`
    <div class="kpi">
      <div class="label">${label}</div>
      <div class="value">${children}</div>
    </div>
  `;
}

/**
 * The lots' columns: Account in a portfolio. A lot's gain is its shares at the holding's price
 * less its cost basis.
 * @param {any} h @param {boolean} portfolio
 */
function lotColumns(h, portfolio) {
  const known = (/** @type {any} */ l) => l.basis != null && !l.basisMissing;
  return [
    {
      id: 'acquired',
      header: 'Acquired',
      width: 140,
      cell: (/** @type {any} */ l) =>
        l.acquiredMissing
          ? html`<${StatePill} tone="warn" why="When they were bought is not known yet">missing</${StatePill}>`
          : date(l.acquiredOn),
    },
    {
      id: 'quantity',
      header: 'Quantity',
      width: 110,
      num: true,
      cell: (/** @type {any} */ l) => quantity(l.quantity),
    },
    {
      id: 'cps',
      header: 'Cost/Share',
      width: 120,
      num: true,
      cell: (/** @type {any} */ l) =>
        known(l) && !dec(l.quantity).isZero()
          ? html`<span class="amt">${price(dec(l.basis).div(dec(l.quantity), 4).toString())}</span>`
          : html`<span class="dim">—</span>`,
    },
    {
      id: 'gain',
      header: 'Gain',
      width: 120,
      num: true,
      cell: (/** @type {any} */ l) =>
        known(l) && h.price != null
          ? html`<${Amt} v=${
            dec(l.quantity).mul(dec(h.price)).round(2).sub(dec(l.basis))
          } signed />`
          : html`<span class="dim">—</span>`,
    },
    {
      id: 'term',
      header: 'Term',
      width: 100,
      cell: (/** @type {any} */ l) => l.acquiredMissing ? 'Unknown' : l.longTerm ? 'Long' : 'Short',
    },
    ...(portfolio
      ? [{
        id: 'account',
        header: 'Account',
        width: 180,
        grow: true,
        cell: (/** @type {any} */ l) => l.account,
      }]
      : []),
  ];
}

/**
 * `scope` is the account's or the portfolio's path (`/accounts/<id>`), whose trades are marked.
 * @param {{ close: (v?: any) => void, h: any, scope: string, portfolio: boolean }} p
 */
export function HoldingDialog({ close, h, scope, portfolio }) {
  const closes = useList(`/instruments/${h.instrumentId}/prices`, {
    from: twoYearsAgo(),
    limit: 1000,
  });
  const trades = useList(`${scope}/holdings/${h.instrumentId}/trades`, { limit: 1000 });
  const failed = closes.error || trades.error;
  return html`
    <${Dialog} title=${`${symbol(h.symbol)} · Holding`} wide=${true} close=${close}
      footer=${html`<button type="button" class="btn" data-cancel onClick=${() =>
        close()}>Close</button>`}>
      ${h.name ? html`<div class="small dim" style=${{ marginTop: '-4px' }}>${h.name}</div>` : null}
      <div class="holding-figures mt">
        <${Figure} label="Price">
          <span class="amt">${h.price != null ? price(h.price) : '—'}</span>
          <div class="small dim">${priceSaid(h)}</div>
        </${Figure}>
        <${Figure} label="Day"><span data-tip=${dayTip(h)}><${Pct} v=${dayOf(
          h,
        )} /></span></${Figure}>
        <${Figure} label="Value">${h.value != null
          ? html`<${Amt} v=${h.value} />`
          : html`<span class="dim">—</span>`}</${Figure}>
        <${Figure} label="Cost Basis">${h.costBasis != null
          ? html`<${Amt} v=${h.costBasis} />`
          : html`<span class="dim">—</span>`}</${Figure}>
        <${Figure} label="Gain">${h.gain != null
          ? html`<${Amt} v=${h.gain} signed />`
          : html`<span class="dim">—</span>`}</${Figure}>
      </div>
      <div class="mt">
        ${failed
          ? html`<${Failed} error=${failed} />`
          : closes.loading || trades.loading
          ? html`<${Loading} />`
          : html`
            <${PriceChart} label=${`${h.symbol}: price over two years, with its buys and sells`}
              closes=${closes.data || []} marks=${trades.data || []} />
          `}
      </div>
      <div class="mt">
        <${Grid} label=${msg.text('label.lots-of', { symbol: h.symbol })} columns=${lotColumns(
          h,
          portfolio,
        )}
          source=${heldRows(h.lots || [])} height="auto" readonly=${true}
          rowKey=${(/** @type {any} */ l) =>
            `${l.lotId ?? `${l.acquiredOn}:${l.quantity}`}:${l.accountId ?? ''}`}
          empty="No lots open" />
      </div>
    </${Dialog}>
  `;
}
