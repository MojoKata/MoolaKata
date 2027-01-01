// Positions (requirements S3.1, S3.9, S12.2): what is held, from open to closed, with each lot's
// holding period, and gains by year, month, account, instrument or term.
import { useMemo, useState } from 'preact/hooks';
import { useLocation } from 'preact-iso';
import { html } from '../app/html.js';
import { useApi, useList } from '../app/hooks.js';
import { date, quantity, symbol } from '../kit/format.js';
import { useFormats } from '../kit/formats.js';
import { PageBody, PageHead, useTitle } from '../components/frame.js';
import { useGuide } from '../components/help.js';
import { Amt } from '../kit/amount.js';
import { Chips, Failed, Loading, Tabs } from '../kit/bits.js';
import { openDialog } from '../kit/dialog.js';
import { Icon } from '../kit/icon.js';
import { Mark, Settle } from '../components/optiontrade.js';
import { CorporateAction } from '../components/corporate.js';
import { Dec, dec, num } from '../kit/dec.js';
import { GroupButton, Strategies } from '../components/strategies.js';
import { StatePill } from '../kit/state.js';
import { Grid } from '../kit/grid/grid.js';
import { heldRows } from '../kit/grid/source.js';
import { isTicked, NONE } from '../kit/grid/selection.js';
import { choicesOf } from '../components/listgrid.js';
import { startFilters } from '../kit/grid/filtering.js';
import { later } from '../app/later.js';
import * as msg from '../kit/words.js';

// Drawn or opened only after the first paint: loaded by import() (S17.3.4).
const TradeDialog = later(() => import('./trade-dialog.js'), 'TradeDialog');

const TABS = /** @type {[string, string][]} */ ([
  ['open', 'Open'],
  ['strategies', 'Strategies'],
  ['closed', 'Closed'],
  ['trades', 'Option Trades'],
  ['gains', 'Gains'],
]);
const SOURCE = /** @type {Record<string, string>} */ ({
  manual: 'typed mark',
  intrinsic: 'intrinsic value',
  statement: 'statement',
  trade: 'last trade',
});
/** Where a price came from, as its hover says it (S12.5). @param {string} source */
const priced = (source) => {
  const said = source === 'close' ? 'daily close' : SOURCE[source] || source;
  return said.charAt(0).toUpperCase() + said.slice(1);
};
const KIND = /** @type {[string, string][]} */ ([
  ['all', 'All'],
  ['stocks', 'Stocks and funds'],
  ['options', 'Options'],
  ['crypto', 'Crypto'],
]);
const TERM = /** @type {Record<string, string>} */ ({
  short: 'Short term',
  long: 'Long term',
  mixed: 'Mixed',
  unknown: 'Unknown: when bought is missing',
});

/** @param {{ tab?: string }} p */
export default function Positions({ tab }) {
  const fmt = useFormats();
  const current = TABS.some(([k]) => k === tab) ? /** @type {string} */ (tab) : 'open';
  useTitle('Positions');
  useGuide('positions-' + current);
  const { query } = useLocation();
  // A link to the lots missing a basis (the Dashboard's line) opens the Open tab with its Cost
  // column filtered to no value, and no other filter (S12.2.5), once, as Transactions'
  // ?category= does (S12.2.3); the address stays as the link had it.
  useState(() => {
    if (query.basis === 'none') startFilters('positions-open', { cost: { kind: 'amount' } });
  });
  const [kind, setKind] = useState('all');
  const res = useApi('/positions', { kind }, ['import', 'prices']);
  const v = /** @type {any} */ (res.data);
  return html`
    <${PageHead}>
    ${v
      ? html`
        <div class="grid g4">
          <div class="card kpi">
            <div class="label">Unrealized Gain</div>
            <div class="value">
              <${Amt}
                v=${v.summary.unrealized} signed cents=${false} />
            </div>
            <div class="delta dim">open
                  positions</div>
          </div>
          <div class="card kpi">
            <div class="label">Realized ${fmt.thisYear()}</div>
            <div
              class="value">
              <${Amt} v=${v.summary.realizedThisYear} signed cents=${false} />
            </div>
            <div
              class="delta dim">short <${Amt} v=${v.summary
                .realizedShort} signed cents=${false} /> · long <${Amt} v=${v.summary
                .realizedLong} signed cents=${false} /></div>
          </div>
          <div class="card kpi">
            <div class="label">Open Positions</div>
            <div class="value">${v.open
              .length}</div>
            <div class="delta dim">${v.open.filter((/** @type {any} */ r) => r.side === 'short')
              .length} short</div>
          </div>
          <div class="card kpi">
            <div class="label">Expiring within 7 Days</div>
            <div class="value">${v.summary.expiringSoon.length}</div>
            <div class="delta">${v.summary.expiringSoon.map((/** @type {any} */ x) =>
              html`
                <span class=${'pill ' + (x.inTheMoney ? 'warn' : '')}>${symbol(x.symbol)}</span>
              `
            )}</div>
          </div>
        </div>
      `
      : null}
    <div class="toolbar mt">
      <${Chips} label="Show" value=${kind} onChange=${setKind}
        options=${KIND} />
      <span class="spacer"></span>
      <button class="btn" onClick=${() =>
        openDialog(CorporateAction, {}).then((x) => x && res.reload())}>Add Corporate
        Action</button>
      <button class="btn primary" onClick=${() =>
        openDialog(TradeDialog, {}).then((x) => x && res.reload())}><${Icon} name="plus" /> Add
        Trade</button>
    </div>
    <${Tabs} tabs=${TABS} current=${current} base="/ui/positions" />
    </${PageHead}>
    <${PageBody} list=${current !== 'gains'}>
    ${res.error
      ? html`<${Failed} error=${res.error} />`
      : !v
      ? html`<${Loading} lines=${6} />`
      : current === 'open'
      ? html`<${Open} rows=${v.open} reload=${res.reload} />`
      : current === 'strategies'
      ? html`<${Strategies} />`
      : current === 'closed'
      ? html`<${Closed} rows=${v.closed} />`
      : current === 'trades'
      ? html`<${Trades} />`
      : html`<${Gains} />`}
    </${PageBody}>
  `;
}

/** A long or short position's side, as a pill. @param {string} side */
const sidePill = (side) =>
  html`<span class=${'pill ' + (side === 'short' ? 'warn' : '')}>${
    side === 'short' ? 'Short' : 'Long'
  }</span>`;

/** A grid kept in the browser by its name, its columns pinned as the screen sets them (S12.20.4).
 * @param {string} name @param {string} pin the column pinned to the start */
const kept = (name, pin) => ({ name, start: { layout: { pinned: { start: [pin] } } } });

/** A lot moved in, its day bought missing (S3.1). */
const MOVED_IN = html`${' '}<span class="small dim">moved in</span>`;

/** A position's term, as its Term column's filter checks it (S12.20.17.5). */
const TERMS = Object.entries(TERM).map(([value, label]) => ({ value, label }));

/** A lot's term: unknown where when it was bought is missing. @param {any} l */
const lotTerm = (l) => (l.longTerm == null ? 'unknown' : l.longTerm ? 'long' : 'short');
const LOT_TERMS = [
  { value: 'long', label: 'Long' },
  { value: 'short', label: 'Short' },
  { value: 'unknown', label: 'Term unknown' },
];

const SIDES = [{ value: 'long', label: 'Long' }, { value: 'short', label: 'Short' }];

/** The accounts the rows are of, by name. @param {any[]} rows */
const accountsOf = (rows) => {
  const by = new Map(rows.map((r) => [r.accountId, r.accountName ?? '']));
  return [...by].sort((a, b) => a[1].localeCompare(b[1])).map(([value, label]) => ({
    value,
    label,
  }));
};

/** An open position's lots, read (S3.1): a grid of their own in the row's body. */
const POSITION_LOTS = [
  {
    id: 'acquired',
    header: 'Acquired',
    filter: { kind: 'date', value: (/** @type {any} */ l) => l.acquiredOn },
    width: 220,
    cell: (/** @type {any} */ l) =>
      html`${date(l.acquiredOn)}${l.longTerm == null ? MOVED_IN : null}${
        l.heldFrom
          ? html`<div class="small dim">${
            msg.text('label.held-from-wash', { on: l.heldFrom })
          }</div>`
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
      value: (/** @type {any} */ l) => (l.longTerm == null ? null : l.days),
    },
    width: 110,
    num: true,
    cell: (/** @type {any} */ l) =>
      l.longTerm == null ? html`<span class="dim">—</span>` : `${l.days} days`,
  },
  {
    id: 'term',
    header: 'Term',
    filter: { kind: 'choice', value: lotTerm, choices: () => LOT_TERMS },
    width: 140,
    cell: (/** @type {any} */ l) =>
      l.longTerm == null
        ? html`
          <${StatePill} tone="warn" why="When bought is missing: type the day bought on the shares moved in."
          >term unknown</${StatePill}>
        `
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
        >no basis</${StatePill}>
      `,
  },
];

/**
 * An account's Positions tab (S12.2.2): this screen's tables, for it alone. The account's page
 * loads it on the tab's first use, its tables with it (S17.3.4).
 * @param {{ a: any }} p
 */
export function AccountPositions({ a }) {
  const [shown, setShown] = useState('open');
  const res = useApi('/positions', { account: a.id }, ['import', 'prices']);
  const v = /** @type {any} */ (res.data);
  return html`
    <div class="toolbar">
      <${Chips} label="Show" value=${shown} onChange=${setShown}
        options=${[['open', 'Open'], ['closed', 'Closed']]} />
    </div>
    ${res.error
      ? html`<${Failed} error=${res.error} />`
      : !v
      ? html`<${Loading} lines=${4} />`
      : shown === 'open'
      ? html`<${Open} rows=${v.open} reload=${res.reload} compact />`
      : html`<${Closed} rows=${v.closed} compact />`}
  `;
}

/**
 * The open positions; `compact` for one account's page (S12.2.2): no account column, and no
 * ticking legs to group, which the Positions screen does (S3.5.1). A position opens to its lots,
 * what it has realized so far, its **Close…** and an option's other actions (S12.20.7).
 * @param {{ rows: any[], reload: () => void, compact?: boolean }} p
 */
export function Open({ rows, reload, compact = false }) {
  const fmt = useFormats();
  const [ticked, setTicked] = useState(NONE);
  const keyOf = (/** @type {any} */ r) => r.accountId + r.instrumentId;
  const source = useMemo(() => heldRows(rows), [rows]);
  const chosen = rows.filter((r) => isTicked(ticked, keyOf(r)));
  const columns = [
    {
      id: 'instrument',
      header: 'Instrument',
      filter: { kind: 'text', value: (/** @type {any} */ r) => r.symbol },
      width: 230,
      grow: true,
      cell: (/** @type {any} */ r) =>
        html`<div><b>${symbol(r.symbol)}</b>${
          r.daysToExpiry != null
            ? html`${' '}<span class=${'pill ' + (r.daysToExpiry <= 7 ? 'warn' : '')}>${
              r.daysToExpiry < 0 ? 'expired' : `${r.daysToExpiry}d`
            }</span>${
              r.inTheMoney != null
                ? html`${' '}<span class="small dim">${r.inTheMoney ? 'ITM' : 'OTM'}</span>`
                : null
            }`
            : null
        }${
          r.stale
            ? html`
              ${' '}<${StatePill} tone="warn" why="Its price is past its source's threshold"
              >stale</${StatePill}>
            `
            : null
        }</div>${r.name ? html`<div class="small dim">${r.name}</div>` : null}${
          r
              .unknownSymbol
            ? html`<div class="small" style=${{ color: 'var(--ask)' }}>${
              msg.text('state.symbol-unknown', { symbol: symbol(r.symbol) })
            }</div>`
            : null
        }`,
    },
    ...(compact ? [] : [{
      id: 'account',
      header: 'Account',
      filter: {
        kind: 'choice',
        value: (/** @type {any} */ r) => r.accountId,
        choices: () => accountsOf(rows),
      },
      width: 160,
      cell: (/** @type {any} */ r) => html`<span class="small dim">${r.accountName}</span>`,
    }]),
    {
      id: 'side',
      header: 'Side',
      width: 80,
      filter: { kind: 'choice', value: (/** @type {any} */ r) => r.side, choices: () => SIDES },
      cell: (/** @type {any} */ r) => sidePill(r.side),
    },
    {
      id: 'quantity',
      header: 'Quantity',
      filter: { kind: 'number', value: (/** @type {any} */ r) => r.quantity },
      width: 120,
      num: true,
      cell: (/** @type {any} */ r) =>
        r.symbol === 'BTC' ? fmt.bitcoin(r.quantity) : quantity(r.quantity),
    },
    {
      id: 'cost',
      header: 'Cost',
      filter: { kind: 'amount', value: (/** @type {any} */ r) => r.cost },
      width: 120,
      num: true,
      cell: (/** @type {any} */ r) =>
        r.cost ? html`<${Amt} v=${r.cost} />` : html`
          <${StatePill} tone="warn" why="Some of its lots have no cost basis yet"
          >missing</${StatePill}>
        `,
    },
    {
      id: 'value',
      header: 'Market Value',
      filter: { kind: 'amount', value: (/** @type {any} */ r) => r.value },
      width: 140,
      num: true,
      cell: (/** @type {any} */ r) =>
        html`<span data-tip=${
          r.priceAsOf
            ? msg.text('label.price-as-of', { source: priced(r.priceSource), on: r.priceAsOf })
            : 'No price yet'
        }>${r.value ? html`<${Amt} v=${r.value} />` : '—'}</span>${
          SOURCE[
              r.priceSource
            ]
            ? html`<div class="small dim">${SOURCE[r.priceSource]}</div>`
            : null
        }`,
    },
    {
      id: 'unrealized',
      header: 'Unrealized',
      filter: { kind: 'amount', value: (/** @type {any} */ r) => r.unrealized },
      width: 130,
      num: true,
      cell: (/** @type {any} */ r) =>
        r.unrealized
          ? html`
            <${Amt} v=${r.unrealized} signed />
            <div class="small">${r.unrealizedPct}%</div>
          `
          : html`<span class="dim">—</span>`,
    },
    {
      id: 'term',
      header: 'Term',
      filter: { kind: 'choice', value: (/** @type {any} */ r) => r.term, choices: () => TERMS },
      width: 150,
      cell: (/** @type {any} */ r) =>
        html`<span class="small">${TERM[r.term]}</span><div class="small dim">${r.days} days</div>`,
    },
  ];
  const body = (/** @type {any} */ r) =>
    html`
      <${Grid} label=${msg.text('label.lots-of', {
        symbol: r.symbol,
      })} name="position-lots" columns=${POSITION_LOTS} source=${heldRows(
        r.lots,
      )}
        rowKey=${(/** @type {any} */ l) => `${l.acquiredOn}:${l.quantity}:${l.basis}`}
        height="auto" readonly=${true} />
      ${num(r.realized)
        ? html`<div class="small dim mt">Realized so far: <${Amt} v=${r.realized} signed /></div>`
        : null}
      <div
        class="toolbar mt">${r.expiry
          ? html`<span class="small dim">Expires ${date(r.expiry)}</span>`
          : null}<span class="spacer"></span><button type="button" class="btn sm" onClick=${() =>
          openDialog(TradeDialog, { accountId: r.accountId, start: closing(r) }).then((x) =>
            x && reload()
          )}>Close…</button>${r.expiry
          ? html`
            <button type="button" class="btn sm" onClick=${() =>
              openDialog(Settle, { row: r }).then((x) => x && reload())}
            >Expired, Assigned or Exercised…</button><button type="button" class="btn sm"
              onClick=${() =>
                openDialog(Mark, { row: r }).then((x) => x && reload())}>Type Mark…</button>
          `
          : null}</div>
    `;
  return html`
    ${compact ? null : html`
      <div
        class="toolbar"><span class="spacer"></span><span class="small dim" role="status">${chosen
            .length
          ? `${chosen.length} ticked`
          : ''}</span><${GroupButton} rows=${chosen} done=${() => {
          setTicked(NONE);
          reload();
        }} /></div>
    `}
    <div class=${compact ? '' : 'fill'}>
      <${Grid} label="Open positions" columns=${columns}
        source=${source} rowKey=${keyOf} height=${compact ? 'flow' : undefined} readonly=${true}
        body=${body}
        selection=${compact ? undefined : ticked} onSelect=${compact ? undefined : setTicked}
        ...${kept(compact ? 'account-positions-open' : 'positions-open', 'instrument')}
        empty="Nothing open" />
    </div>
  `;
}

/**
 * The closing trades; `compact` for one account's page (S12.2.2), without the account column;
 * what they realized together at the foot.
 * @param {{ rows: any[], compact?: boolean }} p
 */
export function Closed({ rows, compact = false }) {
  const source = useMemo(() => heldRows(rows), [rows]);
  const columns = [
    {
      id: 'instrument',
      header: 'Instrument',
      filter: { kind: 'text', value: (/** @type {any} */ r) => r.symbol },
      width: 200,
      grow: true,
      cell: (/** @type {any} */ r) =>
        r.foot
          ? html`<b>${r.foot}</b>`
          : html`<b>${symbol(r.symbol)}</b> <span class="small dim">${quantity(r.quantity)}</span>`,
    },
    ...(compact ? [] : [{
      id: 'account',
      header: 'Account',
      filter: {
        kind: 'choice',
        value: (/** @type {any} */ r) => r.accountId,
        choices: () => accountsOf(rows),
      },
      width: 160,
      cell: (/** @type {any} */ r) => html`<span class="small dim">${r.accountName ?? ''}</span>`,
    }]),
    {
      id: 'opened',
      header: 'Opened',
      filter: { kind: 'date', value: (/** @type {any} */ r) => r.opened },
      width: 110,
      cell: (
        /** @type {any} */ r,
      ) => (r.foot ? '' : html`<span class="small dim">${date(r.opened)}</span>`),
    },
    {
      id: 'closed',
      header: 'Closed',
      filter: { kind: 'date', value: (/** @type {any} */ r) => r.closed },
      width: 110,
      cell: (
        /** @type {any} */ r,
      ) => (r.foot ? '' : html`<span class="small dim">${date(r.closed)}</span>`),
    },
    {
      id: 'how',
      header: 'How',
      filter: {
        kind: 'choice',
        value: (/** @type {any} */ r) => r.how,
        choices: () => choicesOf(rows, (r) => r.how),
      },
      width: 150,
      cell: (/** @type {any} */ r) => html`<span class="small">${r.how ?? ''}</span>`,
    },
    {
      id: 'proceeds',
      header: 'Proceeds',
      filter: { kind: 'amount', value: (/** @type {any} */ r) => r.proceeds },
      width: 120,
      num: true,
      cell: (/** @type {any} */ r) => (r.foot ? '' : html`<${Amt} v=${r.proceeds} />`),
    },
    {
      id: 'cost',
      header: 'Cost',
      filter: { kind: 'amount', value: (/** @type {any} */ r) => r.cost },
      width: 120,
      num: true,
      cell: (/** @type {any} */ r) =>
        r.foot ? '' : r.cost ? html`<${Amt} v=${r.cost} />` : html`
          <${StatePill} tone="warn" why="Some of its lots have no cost basis yet"
          >missing</${StatePill}>
        `,
    },
    {
      id: 'realized',
      header: 'Realized',
      filter: { kind: 'amount', value: (/** @type {any} */ r) => r.realized },
      width: 140,
      num: true,
      cell: (/** @type {any} */ r) =>
        html`${r.realized ? html`<${Amt} v=${r.realized} signed />` : '—'}${
          num(r.washDisallowed)
            ? html`
              <div class="small">
                <${StatePill} tone="warn" why="Wash sale">W</${StatePill}> <${Amt}
                            v=${r.washDisallowed} /> disallowed</div>
            `
            : null
        }`,
    },
    {
      id: 'term',
      header: 'Term',
      filter: { kind: 'choice', value: (/** @type {any} */ r) => r.term, choices: () => TERMS },
      width: 140,
      cell: (/** @type {any} */ r) =>
        html`<span class="small">${r.foot ? '' : TERM[r.term]}</span>`,
    },
  ];
  return html`
    <div class=${compact ? '' : 'fill'}>
      <${Grid} label="Closing trades" columns=${columns} source=${source}
        rowKey=${(/** @type {any} */ r) =>
          `${r.accountId}:${r.instrumentId}:${r.closed}:${r.quantity}`}
        height=${compact ? 'flow' : undefined} readonly=${true}
        foot=${(/** @type {any[]} */ shown) =>
          shown.length
            ? [{
              foot: 'Realized, all shown',
              realized: String(Dec.sum(shown.map((r) => dec(r.realized)))),
            }]
            : []}
        ...${kept(compact ? 'account-positions-closed' : 'positions-closed', 'instrument')}
        empty="Nothing closed yet" />
    </div>
  `;
}

function Trades() {
  const res = useList('/positions/option-trades', {}, ['import', 'prices']);
  const rows = /** @type {any[]} */ (res.data);
  const source = useMemo(() => heldRows(rows || []), [rows]);
  if (res.error) return html`<${Failed} error=${res.error} />`;
  if (!rows) return html`<${Loading} lines=${4} />`;
  const columns = [
    {
      id: 'contract',
      header: 'Contract',
      filter: { kind: 'text', value: (/** @type {any} */ r) => r.symbol },
      width: 240,
      grow: true,
      cell: (/** @type {any} */ r) =>
        html`<b>${symbol(r.symbol)}</b> ${sidePill(r.side)} <span class="small dim">×${
          quantity(r.contracts)
        }</span>${
          r.adjustedFrom
            ? html`<div class="small dim">adjusted ${date(r.adjustedOn)} from ${
              symbol(r.adjustedFrom)
            }</div>`
            : null
        }`,
    },
    {
      id: 'account',
      header: 'Account',
      filter: {
        kind: 'choice',
        value: (/** @type {any} */ r) => r.accountId,
        choices: () => accountsOf(rows || []),
      },
      width: 160,
      cell: (/** @type {any} */ r) => html`<span class="small dim">${r.accountName}</span>`,
    },
    {
      id: 'opened',
      header: 'Opened',
      filter: { kind: 'date', value: (/** @type {any} */ r) => r.opened },
      width: 110,
      cell: (/** @type {any} */ r) => html`<span class="small dim">${date(r.opened)}</span>`,
    },
    {
      id: 'closed',
      header: 'Closed',
      filter: { kind: 'date', value: (/** @type {any} */ r) => r.closed },
      width: 150,
      cell: (/** @type {any} */ r) =>
        r.closed
          ? html`<span class="small"><span class="dim">${date(r.closed)}</span> ${r.how}</span>`
          : html`<span class="pill">open</span>`,
    },
    {
      id: 'in',
      header: 'Premium In',
      filter: { kind: 'amount', value: (/** @type {any} */ r) => r.premiumIn },
      width: 120,
      num: true,
      cell: (/** @type {any} */ r) => html`<${Amt} v=${r.premiumIn} />`,
    },
    {
      id: 'out',
      header: 'Premium Out',
      filter: { kind: 'amount', value: (/** @type {any} */ r) => r.premiumOut },
      width: 120,
      num: true,
      cell: (/** @type {any} */ r) => html`<${Amt} v=${r.premiumOut} />`,
    },
    {
      id: 'pl',
      header: 'P/L',
      filter: { kind: 'amount', value: (/** @type {any} */ r) => r.pl },
      width: 120,
      num: true,
      cell: (/** @type {any} */ r) =>
        html`${r.pl ? html`<${Amt} v=${r.pl} signed />` : '—'}${
          r.closed ? null : html`<div class="small dim">if closed now</div>`
        }`,
    },
    {
      id: 'capital',
      header: 'Capital Required',
      filter: { kind: 'amount', value: (/** @type {any} */ r) => r.capitalRequired },
      width: 140,
      num: true,
      help: 'capital-required',
      headTools: [{ glyph: 'info', passive: true, tip: CAPITAL, cls: 'tone-dim' }],
      cell: (/** @type {any} */ r) => html`<${Amt} v=${r.capitalRequired} cents=${false} />`,
    },
    {
      id: 'return',
      header: 'Return on It',
      filter: { kind: 'number', value: (/** @type {any} */ r) => r.returnPct },
      width: 120,
      help: 'capital-required',
      num: true,
      cell: (/** @type {any} */ r) => (r.returnPct != null ? `${r.returnPct}%` : '—'),
    },
  ];
  return html`
    <div class="fill">
      <${Grid} label="Option trades" columns=${columns} source=${source}
        rowKey=${(/** @type {any} */ r) => `${r.accountId}:${r.symbol}:${r.opened}`}
        readonly=${true}
        ...${kept('positions-option-trades', 'contract')}
        empty="No option trades yet" />
    </div>
  `;
}

/** What Capital Required counts, for its header's tooltip (its guide says more). */
const CAPITAL =
  'What the trade tied up: a long option its premium; a short one the strike on every share its contracts cover.';

/** Why a gain has no term (S3.1), and how to give it one. */
const UNKNOWN_TERM =
  'Lots whose day bought is missing, so their term is not known: type each lot’s day bought on the shares moved in.';

/** How to count a lot left out of the unrealized gains (S3.9). */
const NO_BASIS = 'Their gain is not known: add each lot’s cost basis on the shares moved in.';

/**
 * The trade that closes an open position, of its kind (S3.2, S12.2.5). An option's is its
 * contract itself, which an adjusted one (its own root, S3.10.2) needs: buy to close a short
 * one, sell to close a long one, all its contracts. Shares' or coins' is their symbol: a sale of
 * all held, or a buy of all owed for a short position.
 * @param {any} r
 */
function closing(r) {
  // As a person types it: "2", not the API's "2.0".
  const all = String(dec(r.quantity).abs()).replace(/\.0*$|(\.\d*?)0+$/, '$1');
  const short = r.side === 'short';
  if (r.instrumentClass === 'option') {
    return {
      kind: 'option',
      symbol: r.symbol,
      instrumentId: r.instrumentId,
      action: short ? 'buy-to-close' : 'sell-to-close',
      contracts: all,
    };
  }
  return {
    kind: r.instrumentClass === 'crypto' ? 'crypto' : 'stock',
    symbol: r.symbol,
    action: short ? 'buy' : 'sell',
    quantity: all,
  };
}

function Gains() {
  const fmt = useFormats();
  const now = fmt.thisYear();
  const [by, setBy] = useState('year');
  const [year, setYear] = useState('');
  const res = useApi('/positions/gains', { by, year: year || undefined }, ['import', 'prices']);
  const v = /** @type {any} */ (res.data);
  /** @param {any[]} rows @param {string} title @param {any} [after] */
  const table = (rows, title, after = null) => {
    // A lot whose day bought is missing has no term (S3.1): its own column, only then (S3.9).
    const unknown = rows.some((g) => g.unknownTerm != null);
    const columns = [
      { id: 'label', header: '', width: 200, grow: true, cell: (/** @type {any} */ g) => g.label },
      {
        id: 'short',
        header: 'Short Term',
        width: 130,
        num: true,
        cell: (/** @type {any} */ g) => html`<${Amt} v=${g.shortTerm} signed />`,
      },
      {
        id: 'long',
        header: 'Long Term',
        width: 130,
        num: true,
        cell: (/** @type {any} */ g) => html`<${Amt} v=${g.longTerm} signed />`,
      },
      ...(unknown
        ? [{
          id: 'unknown',
          header: 'Unknown Term',
          width: 140,
          num: true,
          headTools: [{ glyph: 'info', passive: true, tip: UNKNOWN_TERM, cls: 'tone-dim' }],
          cell: (/** @type {any} */ g) =>
            g.unknownTerm != null ? html`<${Amt} v=${g.unknownTerm} signed />` : '',
        }]
        : []),
      {
        id: 'total',
        header: 'Total',
        width: 130,
        num: true,
        cell: (/** @type {any} */ g) => html`<b><${Amt} v=${g.total} signed /></b>`,
      },
    ];
    return html`
      <div class="card" style=${{ padding: '4px 8px' }}><h3 style=${{
        padding: '8px 8px 0',
      }}>${title}</h3>
        <${Grid} label=${title} name=${title.startsWith('Realized')
          ? 'gains-realized'
          : 'gains-unrealized'}
          columns=${columns} source=${heldRows(rows)}
          rowKey=${(/** @type {any} */ g) => g.label} height="flow" readonly=${true}
          empty="None." />${after}</div>
    `;
  };
  // Lots without a cost basis have no gain to count (S3.9): named under the table, grouped
  // as it is: "MSFT (2 lots)" by instrument, "IRA: MSFT (1 lot); Joint: …" by account.
  const lotsOf = (/** @type {any} */ x) =>
    `${symbol(x.symbol)} (${x.lots} lot${x.lots === 1 ? '' : 's'})`;
  /** @type {Map<string, string[]>} */
  const byAccount = new Map();
  for (const x of v?.leftOut || []) {
    const k = x.accountName ?? '';
    byAccount.set(k, [...(byAccount.get(k) || []), lotsOf(x)]);
  }
  const named = [...byAccount].map(([acct, xs]) => (acct ? `${acct}: ` : '') + xs.join(', '))
    .join('; ');
  const leftOut = named
    ? html`
      <p class="small dim" style=${{ padding: '0 8px' }} data-tip=${NO_BASIS}
        aria-description=${NO_BASIS}>Left out, no cost basis: ${named}</p>
    `
    : null;
  return html`
    <div
      class="toolbar"><${Chips} label="By" value=${by} onChange=${setBy} options=${[
        ['year', 'Year'],
        ['month', 'Month'],
        ['account', 'Account'],
        ['instrument', 'Instrument'],
        ['term', 'Term'],
      ]} /><span class="spacer"></span><${Chips} label="Year" value=${year} onChange=${setYear}
      options=${[
        ['', 'All years'],
        ...[now - 2, now - 1, now].map((y) => [String(y), String(y)]),
      ]} /></div>
    ${res.error ? html`<${Failed} error=${res.error} />` : !v ? html`<${Loading} />` : html`
      <div class=${v.unrealized.some((/** @type {any} */ g) => g.unknownTerm != null)
        ? 'grid' // a fourth figure's column needs the width: one table above the other
        : 'grid g2'}>${table(v.realized, 'Realized')}${table(
          v.unrealized,
          by === 'instrument' ? 'Unrealized, by instrument' : 'Unrealized, by account',
          leftOut,
        )}</div>
    `}
  `;
}
