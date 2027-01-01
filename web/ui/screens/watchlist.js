// The Watchlist (requirements S12.2.12): the instruments the user follows without holding them,
// theirs alone. Each shows its quote through the day where a source gives one with no key, else
// its last close (S4.4), its day's and year's change, its last 30 days and where its price
// came from, with its delay and time (S4.7). Add takes a symbol; Remove asks first (S12.16).
import { useState } from 'preact/hooks';
import { html } from '../app/html.js';
import { useApi, useSubmit } from '../app/hooks.js';
import { Record } from '../app/draft.js';
import { FIELDS } from '../api/fields.js';
import { useTitle } from '../components/frame.js';
import { useGuide } from '../components/help.js';
import { saveNow } from '../components/draft-form.js';
import { Pct } from '../kit/amount.js';
import { Failed, Loading } from '../kit/bits.js';
import { confirmAction } from '../kit/confirm.js';
import * as msg from '../kit/words.js';
import { errAt, Field, Input, Switch } from '../kit/fields.js';
import { date, price, symbol } from '../kit/format.js';
import { useFormats } from '../kit/formats.js';
import { Icon } from '../kit/icon.js';
import { Spark } from '../kit/spark.js';
import { Empty, StatePill } from '../kit/state.js';
import { toast } from '../kit/toast.js';
import { asNumber, ListGrid } from '../components/listgrid.js';
import { rowActions } from '../kit/grid/row-actions.js';

export class WatchRec extends Record {
  /** @override */
  static prefix = 'Watch';
  /** @override */
  static fields = FIELDS.WatchRecord;
}

/**
 * Where a row's price came from, and when: a quote's delay and time, or a close's day.
 * @param {any} x @param {import('../kit/formats.js').Fmt} fmt
 */
export function whence(x, fmt) {
  if (x.priceKind === 'quote') {
    // Today's by its time alone, an older one's with its day too.
    const today = fmt.day(new Date().toISOString()) === fmt.day(x.quotedAt);
    const at = today ? clockTime(x.quotedAt, fmt.timezone) : fmt.moment(x.quotedAt);
    return x.delayMinutes
      ? msg.text('label.quote-delayed', { delay: x.delayMinutes * 60, at })
      : at;
  }
  return x.priceKind === 'close' ? `close · ${date(x.closeDate)}` : '';
}

/** A moment's time of day in the time zone given: "2:45 PM".
 * @param {string} iso @param {string} timezone */
function clockTime(iso, timezone) {
  return new Intl.DateTimeFormat('en-US', { timeZone: timezone, timeStyle: 'short' })
    .format(new Date(iso));
}

/** Why a row's price is stale (S4.7), for its pill's tooltip. @param {any} x */
export function staleWhy(x) {
  return x.priceKind === 'quote'
    ? 'Older than the quote interval: the next quote could not be taken yet.'
    : 'Its last close is older than its kind allows.';
}

/**
 * The Watchlist's columns (S12.2.12): each instrument's price, its day's and year's change, its last
 * 30 days, and where its price comes from; Remove at its end.
 * @param {any} fmt @param {(x: any) => void} remove
 */
const columns = (fmt, remove) => [
  {
    id: 'symbol',
    header: 'Symbol',
    width: 150,
    sortable: true,
    value: (/** @type {any} */ x) => x.symbol,
    filter: { kind: 'text', value: (/** @type {any} */ x) => x.symbol },
    cell: (/** @type {any} */ x) =>
      html`<b>${symbol(x.symbol)}</b>${
        x.unknownSymbol
          ? html`<div class="small" style=${{ color: 'var(--ask)' }}>${
            msg.text('state.symbol-unknown', { symbol: symbol(x.symbol) })
          }</div>`
          : null
      }`,
  },
  {
    id: 'name',
    header: 'Name',
    width: 220,
    grow: true,
    sortable: true,
    value: (/** @type {any} */ x) => x.name || '',
    filter: { kind: 'text', value: (/** @type {any} */ x) => x.name || null },
    cell: (/** @type {any} */ x) => html`<span class="dim">${x.name || ''}</span>`,
  },
  {
    id: 'price',
    header: 'Price',
    width: 110,
    num: true,
    sortable: true,
    value: (/** @type {any} */ x) => asNumber(x.price),
    filter: { kind: 'amount', value: (/** @type {any} */ x) => x.price },
    cell: (/** @type {any} */ x) => html`<span class="amt">${price(x.price)}</span>`,
  },
  {
    id: 'day',
    header: 'Day',
    width: 90,
    num: true,
    sortable: true,
    value: (/** @type {any} */ x) => asNumber(x.dayChange),
    filter: { kind: 'number', value: (/** @type {any} */ x) => x.dayChange },
    cell: (/** @type {any} */ x) => html`<${Pct} v=${x.dayChange} />`,
  },
  {
    id: 'year',
    header: '1Y',
    width: 90,
    num: true,
    sortable: true,
    value: (/** @type {any} */ x) => asNumber(x.yearChange),
    filter: { kind: 'number', value: (/** @type {any} */ x) => x.yearChange },
    cell: (/** @type {any} */ x) => html`<${Pct} v=${x.yearChange} />`,
  },
  {
    id: 'spark',
    header: '30 Days',
    width: 120,
    num: true,
    cell: (/** @type {any} */ x) =>
      html`<${Spark} values=${x.spark} label=${`${symbol(x.symbol)}, the last 30 days`} />`,
  },
  {
    id: 'source',
    header: 'Source',
    width: 200,
    filter: { kind: 'text', value: (/** @type {any} */ x) => x.source || null },
    cell: (/** @type {any} */ x) =>
      html`<span class="small dim" style=${{ whiteSpace: 'nowrap' }}>${x.source || '—'}${
        x.priceKind
          ? html`<div>${whence(x, fmt)}${
            x.stale
              ? html`${' '}<${StatePill} tone="warn" why=${staleWhy(x)}>stale</${StatePill}>`
              : null
          }</div>`
          : null
      }</span>`,
  },
  rowActions(1, (/** @type {any} */ x) => [{
    glyph: 'x',
    cls: 'row-tool',
    tip: `Remove ${symbol(x.symbol)}`,
    label: `Remove ${symbol(x.symbol)}`,
    asks: true,
    onClick: () => remove(x),
  }]),
];

export default function Watchlist() {
  useTitle('Watchlist');
  useGuide('watchlist');
  const fmt = useFormats();
  const res = useApi('/watchlist', {}, ['prices', 'quotes']);
  const [typed, setTyped] = useState('');
  const [coin, setCoin] = useState(false);
  const add = useSubmit(async () => {
    await saveNow((d) => void d.add(WatchRec, { symbol: typed, coin }));
    setTyped('');
    setCoin(false);
    res.reload();
  });
  const v = /** @type {any} */ (res.data);
  const remove = async (/** @type {any} */ x) => {
    const sure = await confirmAction({ title: `Remove ${symbol(x.symbol)} from Your Watchlist?` });
    if (!sure) return;
    try {
      await saveNow((d) => d.remove(d.load(WatchRec, x)));
      res.reload();
    } catch (e) {
      toast(/** @type {any} */ (e).message);
    }
  };
  return html`
    <form class="toolbar watch-add" onSubmit=${(/** @type {Event} */ e) => {
      e.preventDefault();
      add.run().catch(() => {});
    }}>
      <${Field} label="Symbol" error=${errAt(add.error, 'symbol')}>
        <${Input} value=${typed} onInput=${setTyped} placeholder="ex: AAPL" autocomplete="off"
          style=${{ maxWidth: '160px' }} />
        </${Field}>
        <span class="watch-coin"><${Switch} on=${coin} onChange=${setCoin} label="Coin" /><label
          for="f-coin" class="small">Coin</label></span>
        <button class="btn primary" disabled=${add.busy}><${Icon} name="plus" /> Add</button>
        <span class="spacer"></span>
        ${v
          ? html`<span class="small dim">${
            v.quoting
              ? msg.text('label.watch-quotes-every', { every: v.quoteMinutes * 60 })
              : 'Daily closes'
          }</span>`
          : null}
      </form>
      ${res.error
        ? html`<${Failed} error=${res.error} />`
        : !v
        ? html`<${Loading} lines=${4} />`
        : v.items.length
        ? html`
          <${ListGrid} label="Watchlist" name="watchlist" rows=${v.items}
            rowKey=${(/** @type {any} */ x) => x.id ?? x.symbol} columns=${columns(fmt, remove)} />
        `
        : html`<${Empty}>Nothing on your Watchlist yet</${Empty}>`}
  `;
}
