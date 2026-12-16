// The ui-kit's page for the data grid (#680): open positions held whole, opening to their lots;
// and 50,000 transactions fetched as they come into view, sorted by the server they come from,
// with an amount edited in its cell.
import { useMemo, useState } from 'preact/hooks';
import { html } from '../html.js';
import { Grid } from '../grid/grid.js';
import { heldRows, PagedRows } from '../grid/source.js';
import { TypedInput } from '../fields.js';
import { date, money, quantity } from '../format.js';
import { Demo, Page, show } from './parts.js';

/** A little generator of the same numbers every time, so the pages draw the same. */
function seeded(n) {
  let s = n;
  return () => (s = (s * 1103515245 + 12345) % 2147483648) / 2147483648;
}

const WORDS = ['Global', 'Pacific', 'Summit', 'Harbor', 'Granite', 'Cedar', 'Atlas', 'Beacon'];
const KINDS = ['Index Fund', 'Growth ETF', 'Holdings Inc.', 'Bond Market ETF', 'Bancorp'];
const ACCOUNTS = ['Schwab Brokerage ••4417', 'Schwab Roth IRA ••0932', 'Joint Taxable ••7781'];

/** @param {number} days */
const held = (days) => (days >= 365 ? `${Math.floor(days / 365)}y ${days % 365}d` : `${days}d`);

function positions(n) {
  const r = seeded(680);
  return Array.from({ length: n }, (_, i) => {
    const sym = String.fromCharCode(65 + (i % 26), 65 + ((i * 7) % 26), 65 + ((i * 13) % 26)) +
      (i % 10);
    const price = 5 + Math.floor(r() * 50000) / 100;
    const lots = Array.from({ length: 1 + Math.floor(r() * 4) }, (_, k) => {
      const q = 1 + Math.floor(r() * 300), days = 3 + Math.floor(r() * 3000);
      const acquired = new Date(Date.UTC(2026, 11, 1) - days * 86400000).toISOString().slice(0, 10);
      return {
        k,
        acquired,
        days,
        quantity: String(q),
        cost: (q * price * (0.6 + r() * 0.8)).toFixed(2),
      };
    });
    const qty = lots.reduce((a, l) => a + Number(l.quantity), 0);
    const cost = lots.reduce((a, l) => a + Number(l.cost), 0);
    return {
      id: `p${i}`,
      symbol: sym,
      name: `${WORDS[i % 8]} ${WORDS[(i * 3) % 8]} ${KINDS[i % 5]}`,
      account: ACCOUNTS[i % 3],
      quantity: qty,
      value: qty * price,
      gain: qty * price - cost,
      days: Math.max(...lots.map((l) => l.days)),
      lots,
    };
  });
}

const POSITIONS = positions(2000);

/** @param {any[]} rows @param {{ id: string, desc: boolean }[]} sort */
function sorted(rows, sort) {
  const s = sort[0];
  if (!s) return rows;
  const out = [...rows].sort((a, b) =>
    a[s.id] < b[s.id] ? -1 : a[s.id] > b[s.id] ? 1 : a.id < b.id ? -1 : 1
  );
  return s.desc ? out.reverse() : out;
}

const POSITION_COLUMNS = [
  {
    id: 'symbol',
    header: 'Instrument',
    width: 240,
    grow: true,
    sortable: true,
    cell: (/** @type {any} */ p) =>
      html`<div class="grid-two"><b>${p.symbol}</b><div class="small dim">${p.name}</div></div>`,
  },
  {
    id: 'account',
    header: 'Account',
    width: 200,
    sortable: true,
    cell: (/** @type {any} */ p) => html`<span class="dim">${p.account}</span>`,
  },
  {
    id: 'quantity',
    header: 'Quantity',
    width: 100,
    num: true,
    sortable: true,
    cell: (/** @type {any} */ p) => quantity(String(p.quantity)),
  },
  {
    id: 'value',
    header: 'Market Value',
    width: 130,
    num: true,
    sortable: true,
    cell: (/** @type {any} */ p) => money(p.value.toFixed(2)),
  },
  {
    id: 'gain',
    header: 'Unrealized',
    width: 130,
    num: true,
    sortable: true,
    cell: (/** @type {any} */ p) =>
      html`<span class=${`amt ${p.gain < 0 ? 'down' : 'up'}`}>${
        money(p.gain.toFixed(2), { sign: true })
      }</span>`,
  },
  {
    id: 'days',
    header: 'Held',
    width: 90,
    num: true,
    sortable: true,
    cell: (/** @type {any} */ p) => held(p.days),
  },
];

/** A position's lots, the body its row opens to. @param {any} p */
function Lots(p) {
  return html`
    <div class="grid-lots" role="table" aria-label=${`Lots of ${p.symbol}`}>
      <div role="row" class="h"><span role="columnheader">Acquired</span><span role="columnheader"
        class="num">Quantity</span><span role="columnheader" class="num">Held</span><span
        role="columnheader" class="num">Cost Basis</span></div>
      ${p.lots.map((/** @type {any} */ l) =>
        html`<div role="row"><span role="cell">${date(l.acquired)}</span><span role="cell"
          class="num">${quantity(l.quantity)}</span><span role="cell" class="num">${
          held(l.days)
        }</span><span
          role="cell" class="num">${money(l.cost)}</span></div>`
      )}
    </div>
  `;
}

/** 50,000 transactions, as a server would page them: sorted by date or amount, 150 ms away. */
const TOTAL = 50000;
function transaction(i) {
  const r = seeded(i + 1);
  r();
  return {
    id: `t${i}`,
    date: new Date(Date.UTC(2026, 11, 1) - Math.floor(i / 20) * 86400000).toISOString().slice(
      0,
      10,
    ),
    payee: `${WORDS[i % 8]} ${['Market', 'Hardware', 'Pharmacy', 'Fuel', 'Books'][i % 5]}`,
    account: ACCOUNTS[i % 3],
    amount: (-(r() * 400 + 1)).toFixed(2),
  };
}
/** @param {string} sort @param {number} offset @param {number} limit */
function serverPage(sort, offset, limit) {
  return new Promise((done) =>
    setTimeout(() => {
      const items = [];
      for (let k = offset; k < Math.min(TOTAL, offset + limit); k++) {
        // Newest first by default; oldest first reads the list from its far end.
        items.push(transaction(sort === 'date' ? TOTAL - 1 - k : k));
      }
      done({ items, total: TOTAL });
    }, 150)
  );
}

export default function GridPage() {
  const [sort, setSort] = useState(/** @type {{ id: string, desc: boolean }[]} */ ([]));
  const [opened, setOpened] = useState(/** @type {Set<string>} */ (new Set()));
  const [line, setLine] = useState('nothing yet');
  const rows = useMemo(() => heldRows(sorted(POSITIONS, sort)), [sort]);

  const [tsort, setTsort] = useState(/** @type {{ id: string, desc: boolean }[]} */ ([]));
  const [kept, setKept] = useState(/** @type {Map<string, string>} */ (new Map()));
  const [typed, setTyped] = useState(/** @type {Map<string, string>} */ (new Map()));
  const [tline, setTline] = useState('nothing yet');
  const source = useMemo(
    () =>
      new PagedRows({
        fetch: (offset, limit) =>
          serverPage(tsort[0]?.id === 'date' && !tsort[0].desc ? 'date' : '', offset, limit),
      }),
    [tsort],
  );
  const amountOf = (/** @type {any} */ t) => kept.get(t.id) ?? t.amount;
  const tcolumns = useMemo(() => [
    {
      id: 'date',
      header: 'Date',
      width: 120,
      sortable: true,
      cell: (/** @type {any} */ t) => date(t.date),
    },
    {
      id: 'payee',
      header: 'Payee',
      width: 260,
      grow: true,
      cell: (/** @type {any} */ t) => t.payee,
    },
    {
      id: 'account',
      header: 'Account',
      width: 200,
      cell: (/** @type {any} */ t) => html`<span class="dim">${t.account}</span>`,
    },
    {
      id: 'amount',
      header: 'Amount',
      width: 140,
      num: true,
      cell: (/** @type {any} */ t) =>
        html`<span class=${kept.has(t.id) ? 'grid-edited' : ''}>${
          money(amountOf(t), { sign: true })
        }</span>`,
      edit: {
        draw: (/** @type {any} */ t) =>
          html`
            <${TypedInput} kind="money" negative=${true} aria-label=${`Amount of ${t.payee}`}
              value=${typed.get(t.id) ?? amountOf(t)}
              onInput=${(/** @type {string} */ v) => setTyped(new Map(typed).set(t.id, v))} />
          `,
        keep: (/** @type {any} */ t) => {
          const v = typed.get(t.id);
          if (v !== undefined && v !== amountOf(t)) {
            setKept(new Map(kept).set(t.id, v));
            setTline(show({ kept: t.id, amount: v }));
          }
          const next = new Map(typed);
          next.delete(t.id);
          setTyped(next);
        },
        drop: (/** @type {any} */ t) => {
          const next = new Map(typed);
          next.delete(t.id);
          setTyped(next);
          setTline(show({ dropped: t.id }));
        },
      },
    },
  ], [kept, typed]);

  return html`
    <${Page} title="Data grid" about=${html`Rows drawn as they come into view, from a list held
      whole or fetched a block at a time. The header and every row share one column template.
      A row opens to a body of its own height. A column that can be edited is edited in its
      cell. One cell is in the tab order; the keys move it.`}
      keys=${[
        ['Arrows', 'Move the active cell; ↑ from the first row reaches the header.'],
        ['Home, End', "The row's first or last cell; with Ctrl or Cmd, the first or last row."],
        ['Page Up, Page Down', 'A screenful up or down.'],
        [
          'Enter, Space',
          'On a header: sort by it. On the first cell of a row that opens: open or close it.',
        ],
        [
          'Enter, F2',
          'On a cell that can be edited: edit it. Enter keeps the edit, Escape drops it.',
        ],
      ]}
      props=${[
        ['label', 'string', "The grid's name, for screen readers."],
        [
          'columns',
          'Column[]',
          'id, header, width, min, grow, num, sortable, cell(row), edit { draw, keep, drop }.',
        ],
        [
          'source',
          'RowSource',
          'heldRows(rows), or new PagedRows({ fetch }) for a list fetched as it comes into view.',
        ],
        ['rowKey', '(row) => string', "A row's identity, kept across sorts."],
        ['sort, onSort', 'SortBy[]', "The sort, the caller's: the grid says what was asked for."],
        [
          'opened, onOpened, body',
          'Set, (row) => any',
          'The rows opened, and what a row opens to.',
        ],
      ]}>
      <${Demo} id="held" title="Held whole: open positions" report=${line}
        note="2,000 positions; sort by a header; ▸ or Enter on the first cell opens a row to its lots.">
        <div class="grid-demo">
          <${Grid} label="Open positions" columns=${POSITION_COLUMNS} source=${rows}
            rowKey=${(/** @type {any} */ p) => p.id} sort=${sort}
            onSort=${(/** @type {any} */ s) => {
              setSort(s);
              setOpened(new Set());
              setLine(show({ sort: s }));
            }}
            opened=${opened} body=${Lots}
            onOpened=${(/** @type {Set<string>} */ o) => {
              setOpened(o);
              setLine(show({ opened: [...o] }));
            }} />
        </div>
        </${Demo}>
        <${Demo} id="paged" title="Fetched as it comes into view: transactions" report=${tline}
          note="50,000 rows, 100 a request, 150 ms each; sort by Date; Enter or a double click on an Amount edits it.">
          <div class="grid-demo">
            <${Grid} label="Transactions" columns=${tcolumns} source=${source}
              rowKey=${(/** @type {any} */ t) => t.id} sort=${tsort}
              onSort=${(/** @type {any} */ s) => {
                setTsort(s);
                setTline(show({ sort: s }));
              }} />
          </div>
          </${Demo}>
          </${Page}>
  `;
}
