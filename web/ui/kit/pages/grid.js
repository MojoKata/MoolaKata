// The ui-kit's page for the data grid (#680): open positions held whole, opening to their lots;
// 50,000 transactions fetched as they come into view; a wide report with grouped headers,
// frozen columns, spans and cell ranges; a list put in order by hand; and the states of a grid
// with nothing in it, with rows that didn't load, and read.
import { useMemo, useReducer, useRef, useState } from 'preact/hooks';
import { html } from '../html.js';
import { Grid } from '../grid/grid.js';
import { Gallery } from '../grid/gallery.js';
import { readKept } from '../grid/kept.js';
import { groupedRows, heldRows, PagedRows } from '../grid/source.js';
import { ReloadTool } from '../grid/reload.js';
import { NONE, tickedCount } from '../grid/selection.js';
import { moveItem } from '../grid/order.js';
import { Select, Switch, TypedInput } from '../fields.js';
import { DateInput } from '../date-input.js';
import { TagInput } from '../tags.js';
import { date, money, quantity } from '../format.js';
import { Demo, Page, show } from './parts.js';

/** A little generator of the same numbers every time, so the pages draw the same. */
function seeded(/** @type {number} */ n) {
  let s = n;
  return () => (s = (s * 1103515245 + 12345) % 2147483648) / 2147483648;
}

const WORDS = ['Global', 'Pacific', 'Summit', 'Harbor', 'Granite', 'Cedar', 'Atlas', 'Beacon'];
const KINDS = ['Index Fund', 'Growth ETF', 'Holdings Inc.', 'Bond Market ETF', 'Bancorp'];
const ACCOUNTS = ['Schwab Brokerage ••4417', 'Schwab Roth IRA ••0932', 'Joint Taxable ••7781'];

/** @param {number} days */
const held = (days) => (days >= 365 ? `${Math.floor(days / 365)}y ${days % 365}d` : `${days}d`);
const amt = (/** @type {number} */ n, sign = false) => money(n.toFixed(2), { sign });

function positions(/** @type {number} */ n) {
  const r = seeded(680);
  return Array.from({ length: n }, (_, i) => {
    const sym = String.fromCharCode(65 + (i % 26), 65 + ((i * 7) % 26), 65 + ((i * 13) % 26)) +
      (i % 10);
    const price = 5 + Math.floor(r() * 50000) / 100;
    const lots = Array.from({ length: 1 + Math.floor(r() * 4) }, (_, k) => {
      const q = 1 + Math.floor(r() * 300), days = 3 + Math.floor(r() * 3000);
      const acquired = new Date(Date.UTC(2026, 11, 1) - days * 86400000).toISOString().slice(0, 10);
      return { id: `p${i}l${k}`, acquired, days, quantity: q, cost: q * price * (0.6 + r() * 0.8) };
    });
    const qty = lots.reduce((a, l) => a + l.quantity, 0);
    const cost = lots.reduce((a, l) => a + l.cost, 0);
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
const TOTAL_ROW = {
  id: 'total',
  symbol: 'Total',
  name: `${POSITIONS.length} positions`,
  account: '',
  quantity: null,
  value: POSITIONS.reduce((a, p) => a + p.value, 0),
  gain: POSITIONS.reduce((a, p) => a + p.gain, 0),
  days: null,
};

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
    sortable: true,
    // What each row is: always shown, listed shown off in the Columns submenu.
    hideable: false,
    filter: { kind: 'text', value: (/** @type {any} */ p) => p.symbol },
    cell: (/** @type {any} */ p) =>
      html`<div class="grid-two"><b>${p.symbol}</b><div class="small dim">${p.name}</div></div>`,
  },
  {
    id: 'account',
    header: 'Account',
    width: 200,
    grow: true,
    sortable: true,
    // By institution, its accounts under it, as a category's subcategories are (S12.20.17.5).
    filter: {
      kind: 'choice',
      value: (/** @type {any} */ p) => [p.account, p.account.split(' ')[0]],
      choices: () => [
        {
          value: 'Schwab',
          label: 'Schwab',
          children: ACCOUNTS.filter((a) => a.startsWith('Schwab')).map((a) => ({
            value: a,
            label: a,
          })),
        },
        ...ACCOUNTS.filter((a) => !a.startsWith('Schwab')).map((a) => ({ value: a, label: a })),
      ],
    },
    cell: (/** @type {any} */ p) => html`<span class="dim">${p.account}</span>`,
  },
  {
    id: 'quantity',
    header: 'Quantity',
    width: 100,
    num: true,
    sortable: true,
    filter: { kind: 'number', value: (/** @type {any} */ p) => p.quantity },
    cell: (/** @type {any} */ p) => (p.quantity == null ? '' : quantity(String(p.quantity))),
  },
  {
    id: 'value',
    header: 'Market Value',
    width: 140,
    num: true,
    sortable: true,
    filter: { kind: 'amount', value: (/** @type {any} */ p) => p.value },
    cell: (/** @type {any} */ p) => amt(p.value),
  },
  {
    id: 'gain',
    header: 'Unrealized',
    width: 140,
    num: true,
    sortable: true,
    filter: { kind: 'amount', value: (/** @type {any} */ p) => p.gain },
    cell: (/** @type {any} */ p) =>
      html`<span class=${`amt ${p.gain < 0 ? 'down' : 'up'}`}>${amt(p.gain, true)}</span>`,
  },
  {
    id: 'days',
    header: 'Held',
    width: 90,
    num: true,
    sortable: true,
    filter: { kind: 'number', value: (/** @type {any} */ p) => p.days },
    cell: (/** @type {any} */ p) => (p.days == null ? '' : held(p.days)),
  },
];

const LOT_COLUMNS = [
  {
    id: 'acquired',
    header: 'Acquired',
    width: 130,
    filter: { kind: 'date', value: (/** @type {any} */ l) => l.acquired },
    cell: (/** @type {any} */ l) => date(l.acquired),
  },
  {
    id: 'quantity',
    header: 'Quantity',
    width: 100,
    num: true,
    cell: (/** @type {any} */ l) => quantity(String(l.quantity)),
  },
  {
    id: 'held',
    header: 'Held',
    width: 90,
    num: true,
    cell: (/** @type {any} */ l) => held(l.days),
  },
  {
    id: 'cost',
    header: 'Cost Basis',
    width: 130,
    num: true,
    cell: (/** @type {any} */ l) => amt(l.cost),
  },
];

/** A position's lots, the body its row opens to: a grid of its own, read. @param {any} p */
function Lots(p) {
  const rows = useMemo(() => heldRows(p.lots), [p]);
  return html`
    <div class="grid-lots">
      <${Grid} label=${`Lots of ${p.symbol}`} height="auto"
        readonly=${true} rowHeight=${32} columns=${LOT_COLUMNS} source=${rows}
        rowKey=${(/** @type {any} */ l) => l.id} />
    </div>
  `;
}

/** 50,000 transactions, as a server would page them: newest first or oldest, 150 ms away. */
const TOTAL = 50000;
function transaction(/** @type {number} */ i) {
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
/**
 * The demo's server, as it is now: transactions that arrived since the page opened, newest
 * first, above the 50,000; and those deleted, by their place among the 50,000.
 */
const SERVER = { arrived: 0, deleted: /** @type {number[]} */ ([]) };
/** @param {number} n */
function arrival(n) {
  return {
    id: `a${n}`,
    date: '2026-12-02',
    payee: `Arrived ${n + 1}`,
    account: ACCOUNTS[0],
    amount: '-9.99',
  };
}
/**
 * A page of the list as a server reads one result (S13.8.5): its first read names the arrivals
 * it found in its cursor, and a later one reads no arrival after them; a deletion shifts it.
 * @param {boolean} oldest @param {number} offset @param {number} limit
 * @param {string | null} [cursor]
 */
function serverPage(oldest, offset, limit, cursor = null) {
  const cut = cursor === null ? SERVER.arrived : Number(cursor.slice(1));
  const gone = [...SERVER.deleted].sort((a, b) => a - b);
  const total = cut + TOTAL - gone.length;
  /** The row at a place, newest first. @param {number} k */
  const at = (k) => {
    if (k < cut) return arrival(cut - 1 - k);
    let i = k - cut;
    for (const d of gone) if (d <= i) i++;
    return transaction(i);
  };
  return new Promise((done) =>
    setTimeout(() => {
      const items = [];
      for (let k = offset; k < Math.min(total, offset + limit); k++) {
        items.push(at(oldest ? total - 1 - k : k));
      }
      done({ items, total, cursorToken: `a${cut}` });
    }, 150)
  );
}
/** The demo's out-of-date check: arrivals after the result's cursor. @param {string} cursor */
const outOfDate = (cursor) => SERVER.arrived > Number(cursor.slice(1));

/** The gallery's cards, four to a block: the first block answered at once, the rest held. */
const CARDS = 12;
/**
 * A block of the gallery's cards, as a server would page them.
 * @param {number} offset @param {number} limit
 */
function cardPage(offset, limit) {
  const items = [];
  for (let k = offset; k < Math.min(CARDS, offset + limit); k++) {
    items.push({ id: `c${k}`, name: `Receipt ${k + 1}` });
  }
  return { items, total: CARDS, cursorToken: 'c' };
}

/** A year's spending by account and category: each account's rows, then its subtotal. */
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const CATEGORIES = ['Groceries', 'Dining', 'Fuel', 'Utilities', 'Travel', 'Gifts', 'Health'];
function report() {
  const r = seeded(2026);
  const rows = [];
  for (let a = 0; a < 28; a++) {
    const account = `${WORDS[a % 8]} ${['Checking', 'Card', 'Savings'][a % 3]} ••${1000 + a * 37}`;
    const sums = MONTHS.map(() => 0);
    // The first account's lines run past a screenful, so its merged cell is drawn clipped
    // when its first row scrolls away.
    const lines = a === 0
      ? [...CATEGORIES, ...Array.from({ length: 18 }, (_, k) => `Other ${k + 1}`)]
      : CATEGORIES;
    for (const category of lines) {
      const m = MONTHS.map(() => Math.round(r() * 60000) / 100);
      m.forEach((v, i) => (sums[i] += v));
      rows.push({ id: `${a}:${category}`, account, category, m, sub: false });
    }
    rows.push({ id: `${a}:sub`, account, category: `${account} subtotal`, m: sums, sub: true });
  }
  return rows;
}
const REPORT = report();
const total = (/** @type {number[]} */ m, from = 0, to = 12) =>
  m.slice(from, to).reduce((a, v) => a + v, 0);
const REPORT_COLUMNS = [
  {
    id: 'account',
    header: 'Account',
    width: 200,
    // A subtotal has no account of its own, so it never joins the rows merged above it.
    value: (/** @type {any} */ x) => (x.sub ? null : x.account),
    // Past eight accounts: its Filter has a search at its top (S12.20.17.5).
    filter: {
      kind: 'choice',
      value: (/** @type {any} */ x) => x.account,
      choices: () =>
        [...new Set(REPORT.map((x) => x.account))].map((a) => ({ value: a, label: a })),
    },
    spanRows: true,
    // A subtotal's label runs across Account and Category.
    spanColumns: (/** @type {any} */ x) => (x.sub ? 2 : 1),
    cell: (/** @type {any} */ x) =>
      x.sub ? html`<b>${x.category}</b>` : html`<span class="dim">${x.account}</span>`,
  },
  {
    id: 'category',
    header: 'Category',
    width: 140,
    value: (/** @type {any} */ x) => x.category,
    cell: (/** @type {any} */ x) => x.category,
  },
  ...[0, 1, 2, 3].map((q) => ({
    id: `q${q + 1}`,
    header: `Q${q + 1}`,
    columns: [
      ...MONTHS.slice(q * 3, q * 3 + 3).map((name, k) => ({
        id: name.toLowerCase(),
        header: name,
        width: 96,
        num: true,
        value: (/** @type {any} */ x) => x.m[q * 3 + k],
        cell: (/** @type {any} */ x) =>
          x.sub ? html`<b>${amt(x.m[q * 3 + k])}</b>` : amt(x.m[q * 3 + k]),
      })),
      {
        id: `q${q + 1}total`,
        header: 'Total',
        width: 110,
        num: true,
        cell: (/** @type {any} */ x) => html`<b>${amt(total(x.m, q * 3, q * 3 + 3))}</b>`,
      },
    ],
  })),
  {
    id: 'year',
    header: 'Year',
    width: 120,
    num: true,
    cell: (/** @type {any} */ x) => html`<b>${amt(total(x.m))}</b>`,
  },
];

/** Rows edited in place with the kit's fields, one kind of value a column. */
const EDIT_TAGS = [
  { key: 'Tag_work', label: 'work' },
  { key: 'Tag_trips', label: 'work trips' },
  { key: 'Tag_coffee', label: 'coffee' },
  { key: 'Tag_medical', label: 'medical' },
];
const CATS = /** @type {[string, string][]} */ ([
  ['groceries', 'Groceries'],
  ['fuel', 'Fuel'],
  ['dining', 'Dining'],
  ['travel', 'Travel'],
  ['health', 'Health'],
]);
const EDITABLE = Array.from({ length: 12 }, (_, i) => ({
  id: `e${i}`,
  date: new Date(Date.UTC(2026, 10, 30) - i * 86400000).toISOString().slice(0, 10),
  payee: `${WORDS[i % 8]} ${['Market', 'Hardware', 'Pharmacy', 'Fuel', 'Books'][i % 5]}`,
  category: CATS[i % 5][0],
  tags: i % 3 ? ['Tag_work'] : [],
  amount: (-(i * 13.7 + 4)).toFixed(2),
  shares: String(i * 1.5),
  rate: (i * 0.25).toFixed(2),
  reviewed: i % 2 === 0,
  // Reconciled: its amount stays as the statement has it.
  reconciled: i === 4,
}));

/** Rows with tools in every place: a few accounts' transactions under their headers. */
const TOOLED = Array.from({ length: 14 }, (_, i) => ({
  id: `k${i}`,
  account: ['Checking ••1120', 'Savings ••5512', 'Card ••9087'][i % 3],
  payee: `${WORDS[i % 8]} ${['Market', 'Hardware', 'Pharmacy', 'Fuel', 'Books'][i % 5]}`,
  amount: -(i * 23.5 + 8.25),
  favourite: i % 4 === 0,
  receipt: i % 3 === 1,
  reconciled: i % 5 === 2,
})).sort((a, b) => a.account.localeCompare(b.account));

const PLAN = [
  'Housing',
  'Groceries',
  'Utilities',
  'Transport',
  'Insurance',
  'Health',
  'Dining',
  'Gifts',
  'Giving',
  'Travel',
  'Education',
  'Savings',
].map((name, i) => ({ id: `c${i}`, name, monthly: (i + 1) * 137.5 }));

/** The held demo's name, under which the browser keeps its sort and columns. */
const HELD = 'kit-held';

export default function GridPage() {
  // 1. Open positions.
  // Kept in the browser by its name (S12.20.4): its sort, which the page reads to sort its rows,
  // and its columns, which the grid keeps itself.
  const [sort, setSort] = useState(
    () => /** @type {{ id: string, desc: boolean }[]} */ (readKept(HELD).sort ?? []),
  );
  const [opened, setOpened] = useState(/** @type {Set<string>} */ (new Set()));
  const [ticked, setTicked] = useState(NONE);
  const [line, setLine] = useState('nothing yet');
  const rows = useMemo(() => heldRows(sorted(POSITIONS, sort)), [sort]);
  const flowRows = useMemo(() => heldRows(POSITIONS), []);

  // 2. Transactions.
  const [tsort, setTsort] = useState(/** @type {{ id: string, desc: boolean }[]} */ ([]));
  const [tlayout, setTlayout] = useState(/** @type {any} */ ({}));
  const [tticked, setTticked] = useState(NONE);
  const [kept, setKept] = useState(/** @type {Map<string, string>} */ (new Map()));
  const [typed, setTyped] = useState(/** @type {Map<string, string>} */ (new Map()));
  const [tline, setTline] = useState('nothing yet');
  const oldest = tsort[0]?.id === 'date' && !tsort[0].desc;
  const source = useMemo(
    () =>
      new PagedRows({
        fetch: (offset, limit, cursor) => serverPage(oldest, offset, limit, cursor),
        key: (/** @type {any} */ t) => t.id,
      }),
    [oldest],
  );
  // What the live stream would say: the list's data changed, so its out-of-date check is asked.
  const changed = () => {
    if (source.token && outOfDate(source.token)) source.markStale();
  };
  const amountOf = (/** @type {any} */ t) => kept.get(t.id) ?? t.amount;
  const forget = (/** @type {string} */ id) => {
    const next = new Map(typed);
    next.delete(id);
    setTyped(next);
  };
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
      // Filtered by the server: the query it would be sent is said beside the grid.
      filter: { kind: 'text' },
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
          forget(t.id);
        },
        drop: (/** @type {any} */ t) => {
          forget(t.id);
          setTline(show({ dropped: t.id }));
        },
      },
    },
  ], [kept, typed]);

  // 3. The wide report.
  const [cells, setCells] = useState(/** @type {any[]} */ ([]));
  const [rlayout, setRlayout] = useState(
    /** @type {any} */ ({ pinned: { start: ['account', 'category'], end: ['year'] } }),
  );
  const [rline, setRline] = useState('nothing yet');
  const reportRows = useMemo(() => heldRows(REPORT), []);

  // 4. The plan, in the person's order.
  const [plan, setPlan] = useState(PLAN);
  const [pline, setPline] = useState('nothing yet');
  const planRows = useMemo(() => heldRows(plan), [plan]);

  // A day's transactions under its own header.
  const byDay = useMemo(
    () =>
      groupedRows(
        Array.from({ length: 600 }, (_, i) => transaction(i * 3)),
        (/** @type {any} */ t) => t.date,
      ),
    [],
  );

  // Edited in place with the kit's fields: what is typed is held apart until kept.
  const [edited, setEdited] = useState(EDITABLE);
  const typedIn = useRef(/** @type {Map<string, any>} */ (new Map()));
  const [, retype] = useReducer((n) => n + 1, 0);
  const [eline, setEline] = useState('nothing yet');
  const editRows = useMemo(() => heldRows(edited), [edited]);
  // Pinned at both ends, so the keys are seen to cross from the pinned cells to the scrolled.
  const [editLayout, setEditLayout] = useState(
    /** @type {import('../grid/grid.js').Layout} */ ({
      pinned: { start: ['date'], end: ['reviewed'] },
    }),
  );
  /**
   * A column whose cells are changed with a kit field.
   * @param {string} id @param {string} header @param {number} width
   * @param {(v: any) => any} shown @param {(v: any, set: (v: any) => void, label: string) => any} field
   */
  const field = (id, header, width, shown, field, { can, ...more } = /** @type {any} */ ({})) => ({
    id,
    header,
    width,
    ...more,
    cell: (/** @type {any} */ r) => shown(r[id]),
    edit: {
      draw: (/** @type {any} */ r) => {
        const k = `${r.id}:${id}`;
        return field(
          typedIn.current.has(k) ? typedIn.current.get(k) : r[id],
          (v) => {
            typedIn.current.set(k, v);
            retype(0);
          },
          `${header} of ${r.payee}`,
        );
      },
      keep: (/** @type {any} */ r) => {
        const k = `${r.id}:${id}`;
        if (typedIn.current.has(k)) {
          const v = typedIn.current.get(k);
          typedIn.current.delete(k);
          setEdited((rows) => rows.map((x) => (x.id === r.id ? { ...x, [id]: v } : x)));
          setEline(show({ kept: k, value: v }));
        }
      },
      drop: (/** @type {any} */ r) => {
        typedIn.current.delete(`${r.id}:${id}`);
        setEline(show({ dropped: `${r.id}:${id}` }));
        retype(0);
      },
      can,
    },
  });
  const editColumns = useMemo(() => [
    field(
      'date',
      'Date',
      150,
      (v) => date(v),
      (v, set, label) => html`<${DateInput} value=${v} onInput=${set} aria-label=${label} />`,
    ),
    field(
      'payee',
      'Payee',
      180,
      (v) => v,
      (v, set, label) =>
        html`<${TypedInput} kind="text" value=${v} onInput=${set} aria-label=${label} />`,
      {
        grow: true,
      },
    ),
    field(
      'category',
      'Category',
      150,
      (v) => CATS.find(([k]) => k === v)?.[1] ?? '',
      (v, set, label) =>
        html`<${Select} value=${v} onChange=${set} options=${CATS} aria-label=${label} />`,
    ),
    field(
      'tags',
      'Tags',
      200,
      (v) =>
        html`<span class="dim">${
          v.map((k) => EDIT_TAGS.find((t) => t.key === k)?.label).join(', ')
        }</span>`,
      (v, set, label) =>
        html`
          <${TagInput} value=${v} items=${EDIT_TAGS} onChange=${set} autoGrow=${false}
            aria-label=${label} />
        `,
    ),
    field('amount', 'Amount', 130, (v) => money(v, { sign: true }), (v, set, label) =>
      html`
        <${TypedInput} kind="money" negative=${true} value=${v} onInput=${set}
          aria-label=${label} />
      `, { num: true, can: (/** @type {any} */ r) => !r.reconciled }),
    field(
      'shares',
      'Shares',
      110,
      (v) => quantity(v),
      (v, set, label) =>
        html`<${TypedInput} kind="quantity" value=${v} onInput=${set} aria-label=${label} />`,
      {
        num: true,
      },
    ),
    field('rate', 'Rate', 100, (v) => `${v}%`, (v, set, label) =>
      html`
        <${TypedInput} kind="percent" suffix="%" value=${v} onInput=${set}
          aria-label=${label} />
      `, { num: true }),
    field(
      'reviewed',
      'Reviewed',
      110,
      (v) => (v ? 'Yes' : 'No'),
      (v, set, label) => html`<${Switch} on=${v} onChange=${set} label=${label} />`,
    ),
  ], []);

  // Tools in every place, each alignment and option; a click is reported.
  const [toolLine, setToolLine] = useState('nothing yet');
  const byAccount = useMemo(
    () => groupedRows(TOOLED, (/** @type {any} */ t) => t.account),
    [],
  );
  // Each press counted, so a key held down is seen to press a tool once.
  const presses = useRef(0);
  const said = (/** @type {string} */ tool, /** @type {string} */ of) => () =>
    setToolLine(show({ tool, of, presses: ++presses.current }));
  const toolColumns = useMemo(() => [
    {
      id: 'payee',
      header: 'Payee',
      width: 240,
      grow: true,
      cell: (/** @type {any} */ t) => t.payee,
      headTools: [
        { at: 'start', glyph: 'info', passive: true, tip: 'Who was paid' },
        { glyph: 'copy', tip: 'Copy the payees', onClick: said('copy', 'payees') },
        { glyph: 'star', tip: 'Favourites first', order: 200, onClick: said('star', 'payees') },
      ],
      tools: (/** @type {any} */ t) => [
        ...(t.favourite
          ? [{ at: 'start', glyph: 'star', passive: true, cls: 'tone-ask', tip: 'A favourite' }]
          : []),
        { at: 'content', glyph: 'external', tip: `Open ${t.payee}`, onClick: said('open', t.id) },
        ...(t.receipt
          ? [{ at: 'content', glyph: 'clip', passive: true, tip: 'Receipt attached' }]
          : []),
      ],
      totalTools: () => [{ at: 'content', glyph: 'info', passive: true, tip: 'Every account' }],
    },
    {
      id: 'amount',
      header: 'Amount',
      width: 150,
      num: true,
      cell: (/** @type {any} */ t) => amt(t.amount, true),
      value: (/** @type {any} */ t) => t.amount,
      // The guide's section the help pane opens at, the header focused or hovered.
      help: 'amount',
      headTools: [{ at: 'content', glyph: 'info', passive: true, tip: 'In US dollars' }],
      tools: (/** @type {any} */ t) =>
        t.amount < -200
          ? [{ at: 'content', glyph: 'alert', passive: true, cls: 'tone-deny', tip: 'Over $200' }]
          : [],
      totalTools: (/** @type {any} */ t) => [
        { at: 'start', glyph: 'refresh', tip: 'Count again', onClick: said('count', t.id) },
        { at: 'content', glyph: 'info', passive: true, tip: 'The sum of the rows' },
      ],
    },
    {
      id: 'actions',
      header: 'Actions',
      width: 150,
      sortable: false,
      tools: (/** @type {any} */ t) => [
        { glyph: 'pencil', tip: 'Edit', onClick: said('edit', t.id) },
        { glyph: 'copy', tip: 'Copy', shown: 'hover', onClick: said('copy', t.id) },
        {
          glyph: 'x',
          tip: 'Delete',
          disabled: t.reconciled,
          why: 'Reconciled: it stays',
          onClick: said('delete', t.id),
        },
        {
          at: 'start',
          glyph: 'bell',
          tip: 'Remind me',
          cls: 'kit-remind',
          onClick: said('remind', t.id),
        },
      ],
    },
  ], []);
  const tooledTotal = useMemo(() => ({
    id: 'total',
    payee: 'Total',
    amount: TOOLED.reduce((n, t) => n + t.amount, 0),
  }), []);

  // 5–7. The states.
  const empty = useMemo(() => heldRows([]), []);
  const [failing] = useState(() => {
    let tries = 0;
    return new PagedRows({
      fetch: (offset, limit) =>
        ++tries === 1
          ? Promise.reject(new Error('the server is not answering'))
          : serverPage(false, offset, Math.min(limit, 40)).then((p) => ({ ...p, total: 40 })),
    });
  });
  const few = useMemo(() => heldRows(Array.from({ length: 6 }, (_, i) => transaction(i))), []);
  const refused = (/** @type {any} */ t) =>
    t.id === 't2' ? 'An amount of a transfer must be negative: refused at Save.' : null;

  // 8. A gallery: a card whose block hasn't come yet is drawn as a placeholder, with no id.
  const [held] = useState(() => /** @type {(() => void)[]} */ ([]));
  const [cards] = useState(() =>
    new PagedRows({
      block: 4,
      fetch: (offset, limit) =>
        offset === 0 ? Promise.resolve(cardPage(offset, limit)) : new Promise(
          (/** @type {(page: ReturnType<typeof cardPage>) => void} */ done) =>
            held.push(() => done(cardPage(offset, limit))),
        ),
    })
  );

  return html`
    <${Page} title="Data grid" about=${html`Rows drawn as they come into view, from a list held
      whole or fetched a block at a time. The header and every row share one column template.
      A row opens to a body of its own height, which may be a grid of its own. Columns are
      grouped, frozen, sized, moved and hidden; given a name, the grid keeps its sort and layout in
      the browser, and its menu resets them to the screen's own. Rows are
      ticked, all of a list included, and put in order by hand; cells are selected in ranges and
      merged where neighbours are equal. One cell is in the tab order; the keys move it.`}
      keys=${[
        ['Arrows', 'Move the active cell; ↑ from the first row reaches the header.'],
        ['Home, End', "The row's first or last cell; with Ctrl or Cmd, the first or last row."],
        ['Page Up, Page Down', 'A screenful up or down.'],
        [
          'Enter',
          'On a header: sort by it. On the first cell of a row that opens: open or close it.',
        ],
        [
          '↓, ↑ around an opened row',
          'To its body and back; Enter goes into a grid in it, Escape comes out.',
        ],
        [
          'Enter, F2',
          'On a cell that can be edited: edit it. Enter keeps the edit, Escape drops it.',
        ],
        [
          'Space',
          'Ticks or unticks the row; on the header, all of them. Shift ticks the rows between.',
        ],
        [
          'Alt+↓',
          "On a header: the column's menu (sort, pin, move; Reset and Columns, each a submenu).",
        ],
        ['↑, ↓, →, ←', 'In a menu: the items; → opens a submenu, ← and Escape close it.'],
        ['Ctrl+Shift+←, →', 'On a header: move the column within its group, the keyboard with it.'],
        ['Alt+↑, ↓', 'In a list put in order by hand: move the row.'],
        ['Shift+arrows, Ctrl+A', 'Where cells are selected in ranges: grow the range; select all.'],
      ]}
      props=${[
        ['label', 'string', "The grid's name, for screen readers."],
        [
          'columns',
          'Column[]',
          'id, header, width, min, grow, num, sortable, hideable, help, filter { kind, field, value, choices }, cell, value, spanRows, spanColumns, edit { draw, keep, drop, error }; or a group: id, header, columns.',
        ],
        [
          'source',
          'RowSource',
          'heldRows(rows), or new PagedRows({ fetch, key }): fetch(offset, limit, cursorToken) reads one result; with key, block edges are checked. Beside the grid, <ReloadTool source> shows once it is stale.',
        ],
        [
          'rowKey',
          '(row) => string',
          "A row's identity, kept across sorts and drawn as its data-id; row.id where not given. A total or a group's header has none.",
        ],
        ['sort, onSort', 'SortBy[]', "The sort; the caller's where given."],
        ['layout, onLayout', 'Layout', "The columns' order, widths, hidden and pinned ones."],
        [
          'onFilters',
          '(query) => void',
          'Where the rows are read a block at a time: the column filters in force as a query document (null for none), for the server; the grid filters rows read whole itself.',
        ],
        [
          'name, start',
          'string, { sort, layout }',
          "Keeps the sort and layout in the browser (mk-grid-name); start is the screen's own, what Reset returns to.",
        ],
        [
          'opened, onOpened, body',
          'Set, (row) => any',
          'The rows opened, and what a row opens to.',
        ],
        ['selection, onSelect', 'Selection', 'The rows ticked: ids, or all but ids.'],
        ['cells, onCells', 'ranges', 'The cells selected, in ranges (rows held whole).'],
        ['onMoveRow', '(from, to) => void', 'A row put in a new place, by drag or by Alt+↑ ↓.'],
        ['top, foot', 'rows', 'Rows frozen above or below the rest: a total.'],
        [
          'empty, readonly, height',
          '',
          "What an empty grid says; read; its box's height by default, 'auto' for a few rows drawn whole, 'flow' as tall as its rows in a page that scrolls.",
        ],
      ]}>
      <${Demo} id="held" title="Held whole: open positions" report=${line}
        note="2,000 positions, Instrument frozen, a total at the foot; tick rows (the second can't be: canTick); ▸ or Enter opens a row to its lots, a grid of their own.">
        <div class="grid-demo">
          <${Grid} label="Open positions" columns=${POSITION_COLUMNS} source=${rows}
            sort=${sort} foot=${[TOTAL_ROW]}
            name=${HELD} start=${{ layout: { pinned: { start: ['symbol'] } } }}
            onLayout=${(/** @type {any} */ l) => setLine(show({ layout: l }))}
            selection=${ticked} onSelect=${(/** @type {any} */ s) => {
              setTicked(s);
              setLine(show({ ticked: tickedCount(s, POSITIONS.length) }));
            }} canTick=${(/** @type {any} */ p) => p.id !== POSITIONS[1].id}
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
        <${Demo} id="flow" title="As tall as its rows, in a page that scrolls"
          note="height 'flow': the box scrolls, not the grid; its 2,000 rows are drawn as they come into view, its header held at the box's top and its total at its bottom, and it still scrolls sideways.">
          <div class="flow-page" tabindex="-1">
            <p class="small dim">What sits above the grid in the page, which scrolls away.</p>
            <${Grid} label="Positions in a page" columns=${POSITION_COLUMNS} source=${flowRows}
              rowKey=${(/** @type {any} */ p) => p.id} foot=${[TOTAL_ROW]} height="flow"
              readonly=${true} />
            <p class="small dim">What sits below it.</p>
          </div>
          </${Demo}>
          <${Demo} id="paged" title="Fetched as it comes into view: transactions" report=${tline}
            note="50,000 rows, 100 a request, 150 ms each; sort by Date; tick all, though most aren't fetched; Enter or a double click on an Amount edits it. A transaction that arrives shows the reload tool at once; one deleted, once a block read after it doesn't meet the one held beside it. The rows in view stay as they are.">
            <div class="toolbar grid-demo-bar">
              <button type="button" class="btn sm" onClick=${() => {
                SERVER.arrived++;
                changed();
              }}>A Transaction Arrives</button>
              <button type="button" class="btn sm" onClick=${() => {
                SERVER.deleted.push(SERVER.deleted.length * 7);
                changed();
              }}>One Is Deleted</button>
              <span class="spacer"></span>
              <${ReloadTool} source=${source} />
            </div>
            <div class="grid-demo">
              <${Grid} label="Transactions" columns=${tcolumns} source=${source}
                rowKey=${(/** @type {any} */ t) => t.id} sort=${tsort}
                onFilters=${(/** @type {any} */ q) => setTline(show({ filter: q }))}
                layout=${tlayout} onLayout=${(/** @type {any} */ l) => {
                  setTlayout(l);
                  setTline(show({ layout: l }));
                }}
                selection=${tticked} onSelect=${(/** @type {any} */ s) => {
                  setTticked(s);
                  setTline(show({ ticked: tickedCount(s, TOTAL), all: s.all }));
                }}
                onSort=${(/** @type {any} */ s) => {
                  setTsort(s);
                  setTline(show({ sort: s }));
                }} />
            </div>
            </${Demo}>
            <${Demo} id="report" title="Wide: a year by account" report=${rline}
              note="Months grouped by quarter; Account and Category frozen at the start, Year at the end; an account's rows merged; a subtotal's label across two columns; drag or Shift+arrows to select cells.">
              <div class="grid-demo">
                <${Grid} label="Spending by month" columns=${REPORT_COLUMNS} source=${reportRows}
                  rowKey=${(/** @type {any} */ x) => x.id} rowHeight=${36}
                  layout=${rlayout} onLayout=${(/** @type {any} */ l) => {
                    setRlayout(l);
                    setRline(show({ layout: l }));
                  }}
                  cells=${cells} onCells=${(/** @type {any[]} */ c) => {
                    setCells(c);
                    const last = c[c.length - 1];
                    setRline(
                      show(
                        last
                          ? {
                            from: [last.anchorRowId, last.anchorColumnId],
                            to: [last.focusRowId, last.focusColumnId],
                          }
                          : { cells: 'none' },
                      ),
                    );
                  }} />
              </div>
              </${Demo}>
              <${Demo} id="order" title="Put in order by hand: a plan's lines" report=${pline}
                note="Drag a row by ⋮⋮, or Alt+↑ ↓; the list is never sorted.">
                <div class="grid-demo small">
                  <${Grid} label="Plan lines" source=${planRows} rowKey=${(/** @type {any} */ c) =>
                    c.id}
                    rowHeight=${36}
                    columns=${[
                      {
                        id: 'name',
                        header: 'Line',
                        width: 200,
                        grow: true,
                        cell: (/** @type {any} */ c) => c.name,
                      },
                      {
                        id: 'monthly',
                        header: 'Monthly',
                        width: 140,
                        num: true,
                        cell: (/** @type {any} */ c) => amt(c.monthly),
                      },
                    ]}
                    onMoveRow=${(/** @type {number} */ from, /** @type {number} */ to) => {
                      const next = moveItem(plan, from, to);
                      setPlan(next);
                      setPline(show(next.map((c) => c.name)));
                    }} />
                </div>
                </${Demo}>
                <${Demo} id="grouped" title="Grouped: transactions by day"
                  note="A day's header leads its rows; while any of them show, it stays at the top, its foot going no lower than the foot of the day's last row, which takes it off.">
                  <div class="grid-demo">
                    <${Grid} label="Transactions by day" source=${byDay} rowHeight=${36}
                      rowKey=${(/** @type {any} */ t) => t.id ?? t.key}
                      group=${(/** @type {any} */ g) =>
                        html`${date(g.key)} <span class="dim">· ${g.rows.length} transactions · ${
                          money(g.rows.reduce((a, t) => a + Number(t.amount), 0).toFixed(2), {
                            sign: true,
                          })
                        }</span>`}
                      columns=${[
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
                          width: 220,
                          cell: (/** @type {any} */ t) =>
                            html`<span class="dim">${t.account}</span>`,
                        },
                        {
                          id: 'amount',
                          header: 'Amount',
                          width: 140,
                          num: true,
                          cell: (/** @type {any} */ t) => money(t.amount, { sign: true }),
                        },
                      ]} />
                  </div>
                  </${Demo}>
                  <${Demo} id="edit" title="Edited in place with the kit's fields"
                    report=${eline}
                    note="Each column changed with its kind's field: a date, text, a list, tags, an amount, a quantity, a percent, a switch. Date is pinned to the start and Reviewed to the end. Enter, F2 or a double click edits; Tab and Shift+Tab keep it and edit the next or previous cell; Enter keeps, Escape drops. The fifth row is reconciled, drawn dim: its Amount never opens, and Tab passes it.">
                    <div class="grid-demo">
                      <${Grid} label="Transactions to change" columns=${editColumns} source=${editRows}
                        rowKey=${(/** @type {any} */ t) => t.id} layout=${editLayout}
                        onLayout=${setEditLayout}
                        rowClass=${(/** @type {any} */ t) => t.reconciled ? 'dim' : undefined} />
                    </div>
                    </${Demo}>
                    <${Demo} id="tools" title="Tools in every place" report=${toolLine}
                      note="Tools at a cell's start, its end and beside its content (after the words, before the figures); in headers, beside the column menu (one ordered after it); in a group's header; in the frozen rows above and below. Passive ones only show, with a tooltip; Copy shows on its row's hover; Delete is off on a reconciled row; Remind me wears the page's own class. Left and right go through them; Enter or Space presses one.">
                      <div class="grid-demo">
                        <${Grid} label="Transactions with tools" source=${byAccount}
                          rowHeight=${40}
                          rowKey=${(/** @type {any} */ t) => t.id ?? t.key} columns=${toolColumns}
                          top=${[{ id: 'planned', payee: 'Planned', amount: -1500 }]}
                          foot=${[tooledTotal]}
                          group=${(/** @type {any} */ g) =>
                            html`${g.key} <span class="dim">· ${g.rows.length} transactions</span>`}
                          groupTools=${(/** @type {any} */ g) => [
                            { at: 'start', glyph: 'wallet', passive: true, tip: 'An account' },
                            { glyph: 'plus', tip: `Add to ${g.key}`, onClick: said('add', g.key) },
                            {
                              glyph: 'sync',
                              tip: 'Sync',
                              shown: 'hover',
                              onClick: said('sync', g.key),
                            },
                          ]} />
                      </div>
                      </${Demo}>
                      <${Demo} id="empty" title="Nothing in it">
                        <div class="grid-demo tiny">
                          <${Grid} label="Watchlist" source=${empty} rowKey=${(
                            /** @type {any} */ r,
                          ) => r.id}
                            empty="No instruments on the watchlist yet." columns=${tcolumns.slice(
                              0,
                              3,
                            )} />
                        </div>
                        </${Demo}>
                        <${Demo} id="failed" title="Rows that didn't load"
                          note="The first request fails; Try Again asks once more.">
                          <div class="grid-demo tiny">
                            <${Grid} label="Transactions that failed" source=${failing}
                              rowKey=${(/** @type {any} */ t) => t.id} columns=${tcolumns.slice(
                                0,
                                3,
                              )} />
                          </div>
                          </${Demo}>
                          <${Demo} id="read" title="Read, with a refused value"
                            note="Shared to read: nothing edits. A value the server refused at Save is marked, its reason its tooltip.">
                            <div class="grid-demo tiny">
                              <${Grid} label="Transactions shared to read" source=${few}
                                readonly=${true}
                                rowKey=${(/** @type {any} */ t) => t.id}
                                columns=${[
                                  ...tcolumns.slice(0, 3),
                                  { ...tcolumns[3], edit: { ...tcolumns[3].edit, error: refused } },
                                ]} />
                            </div>
                            </${Demo}>
                            <${Demo} id="gallery" title="A gallery, its cards still coming"
                              note="Cards wrapped into rows, a block of four at a time: the first block comes at once, the rest when asked for. A card not yet read is a placeholder, with no data-id; each card read carries its record's.">
                              <div class="toolbar grid-demo-bar">
                                <button type="button" class="btn sm"
                                  onClick=${() =>
                                    held.splice(0).forEach((f) => f())}>Load the Rest</button>
                              </div>
                              <div class="flow-page" tabindex="-1">
                                <${Gallery} label="Receipts in blocks" source=${cards}
                                  min=${140}
                                  rowHeight=${48}
                                  placeholder=${() =>
                                    html`<div class="kit-card dim">Loading…</div>`}
                                  card=${(/** @type {any} */ c) =>
                                    html`<div class="kit-card">${c.name}</div>`} />
                              </div>
                              </${Demo}>
                              </${Page}>
  `;
}
