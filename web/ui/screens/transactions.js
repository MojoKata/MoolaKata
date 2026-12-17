// Transactions (requirements S12.2.3): the Transactions tab, every account's transactions
// together, filtered by account, category, date, amount, payee and tag, with bulk categorise and
// Import; and the Rules tab (S12.2.3.2), each at its own address.
import { useEffect, useRef, useState } from 'preact/hooks';
import { useLocation } from 'preact-iso';
import { html } from '../app/html.js';
import { canAdd } from '../app/draft.js';
import { api } from '../api/client.js';
import { useApi, useList } from '../app/hooks.js';
import { changes } from '../app/stream.js';
import { useTitle } from '../components/frame.js';
import { useGuide } from '../components/help.js';
import { Empty, Failed, Loading, Tabs } from '../kit/bits.js';
import { Icon } from '../kit/icon.js';
import { openDialog } from '../kit/dialog.js';
import { offsetOf, Pager } from '../kit/pager.js';
import { TxTable, useCategories } from '../components/txtable.js';
import { pageSize } from '../store/prefs.js';
import { ImportDialog } from './import.js';
import { RulesTab } from '../components/rules.js';
import { TransactionDialog } from './transaction-dialog.js';
import { Field, TypedInput } from '../kit/fields.js';
import { check, KINDS } from '../kit/kinds.js';
import { Dec } from '../kit/dec.js';
import { Action, StatePill } from '../kit/state.js';

const EMPTY = { account: '', category: '', from: '', to: '', min: '', max: '', payee: '', tag: '' };

const TABS = /** @type {[string, string, string][]} */ ([
  ['list', 'Transactions', '/ui/transactions'],
  ['rules', 'Rules', '/ui/transactions/rules'],
]);

/** @param {{ tab?: string, id?: string }} p */
export default function Transactions({ tab, id }) {
  useTitle('Transactions');
  const current = tab === 'rules' ? 'rules' : 'list';
  return html`
    <${Tabs} tabs=${TABS} current=${current} base="/ui/transactions" />
    ${current === 'rules' ? html`<${RulesTab} id=${id} />` : html`<${TransactionList} />`}
  `;
}

function TransactionList() {
  useGuide('transactions');
  const { query } = useLocation();
  const [f, setF] = useState({ ...EMPTY, category: query.category || '' });
  const [typing, setTyping] = useState(f.payee);
  const [page, setPage] = useState(1);
  // The result's cursor, from its first answer: every page after it reads the same result, so
  // transactions that arrive meanwhile shift none of them (S13.8.5). A ref: taking it reads
  // nothing.
  const cursor = useRef(/** @type {string | null} */ (null));
  const [stale, setStale] = useState(false);
  const cats = useCategories();
  const accounts = useList('/accounts', {}, ['share']);
  const filters = {
    account: f.account ? [f.account] : undefined,
    category: f.category || undefined,
    from: f.from || undefined,
    to: f.to || undefined,
    min: f.min || undefined,
    max: f.max || undefined,
    payee: f.payee || undefined,
    tag: f.tag || undefined,
  };
  const params = {
    ...filters,
    limit: pageSize.value,
    offset: offsetOf(page, pageSize.value),
    cursorToken: cursor.current ?? undefined,
  };
  const res = useApi('/transactions', params, []);
  const d = /** @type {any} */ (res.data);
  // Taken from the first answer of a result: not from the one a restart left showing.
  const left = useRef(/** @type {unknown} */ (null));
  if (!cursor.current && d?.cursorToken && res.data !== left.current) {
    cursor.current = d.cursorToken;
  }
  const all = /** @type {any[]} */ (accounts.data) || [];
  const addWhy = all.some((a) => canAdd('Txn', a))
    ? null
    : 'No account here takes transactions from you';

  useEffect(() => {
    const t = setTimeout(() => set('payee')(typing), 300);
    return () => clearTimeout(t);
  }, [typing]);
  useEffect(() => {
    // Rows that arrive while reading aren't slipped into the pages: once some the filters keep
    // came, the reload tool says the result is out of date (S12.20.1.1).
    if (!cursor.current) return;
    api.get('/transactions/newer', { ...filters, cursorToken: cursor.current }).then(
      (r) => setStale(r.outOfDate),
      () => {},
    );
  }, [changes.value.import || 0, changes.value.saved || 0, changes.value.share || 0]);

  /** A new result, read from its first page: the filters changed, or the person asked. */
  const restart = () => {
    cursor.current = null;
    left.current = res.data;
    setStale(false);
    setPage(1);
  };
  const set = (/** @type {string} */ k) => (/** @type {string} */ v) => {
    setF({ ...f, [k]: v });
    restart();
  };
  // The amount's bounds as typed: taken when left or at Enter, once they pass (S12.18.4); At
  // most under At least is marked, and the list stays as it was.
  const [bounds, setBounds] = useState({ min: f.min, max: f.max });
  const [cross, setCross] = useState(/** @type {string | null} */ (null));
  // Clearing the filters draws their inputs afresh, their marks gone with what they held.
  const [cleared, setCleared] = useState(0);
  const typeBound = (/** @type {'min' | 'max'} */ k) => (/** @type {string} */ v) => {
    setBounds((b) => ({ ...b, [k]: v }));
    setCross(null);
  };
  const takeBounds = () => {
    const passes = (/** @type {string} */ v) => !check(KINDS.money, { min: 0 }, v);
    const lo = passes(bounds.min) ? bounds.min.trim() : f.min;
    const hi = passes(bounds.max) ? bounds.max.trim() : f.max;
    if (lo && hi && Dec.parse(hi).lt(Dec.parse(lo))) return setCross('Below At least.');
    if (lo !== f.min || hi !== f.max) {
      setF({ ...f, min: lo, max: hi });
      restart();
    }
  };
  const fresh = () => {
    restart();
    res.reload();
  };
  const field = (/** @type {string} */ id) => ({ id: 'f-' + id });
  return html`
    <div class="toolbar">
      <label class="sr-only" for="f-search">Search payee or memo</label>
      <input class="in" ...${field('search')} style=${{
        maxWidth: '240px',
      }} placeholder="Search payee or memo…"
        value=${typing} onInput=${(/** @type {any} */ e) => setTyping(e.currentTarget.value)} />
      <label class="sr-only" for="f-account">Account</label>
      <select class="in" ...${field('account')} style=${{ width: '170px' }} value=${f.account}
        onChange=${(/** @type {any} */ e) => set('account')(e.currentTarget.value)}>
        <option value="">All accounts</option>${all.map((a) =>
          html`<option value=${a.id}>${a.name}</option>`
        )}</select>
      <label class="sr-only" for="f-category">Category</label>
      <select class="in" ...${field('category')} style=${{ width: '190px' }} value=${f.category}
        onChange=${(/** @type {any} */ e) => set('category')(e.currentTarget.value)}>
        <option value="">All categories</option><option value="none">Uncategorised</option>
        ${cats.list.map((c) => html`<option value=${c.id}>${c.path}</option>`)}</select>
      <span class="spacer"></span>
      <${Action} why=${addWhy}
        onClick=${() =>
          openDialog(ImportDialog, { accounts: all }).then(
            fresh,
          )}><${Icon} name="upload" /> Import</${Action}>
      <${Action} class="btn primary" why=${addWhy}
        onClick=${() =>
          openDialog(TransactionDialog, { accounts: all }).then((v) =>
            v && fresh()
          )}><${Icon} name="plus" /> Add</button>
    </div>
    <details class="mt" style=${{ marginBottom: '12px' }}>
      <summary class="small">More filters</summary>
      <div class="row mt" key=${cleared}>
        <${Field} label="From" id="from">
          <${TypedInput} kind="date" value=${f.from}
            onInput=${set('from')} />
          </${Field}>
          <${Field} label="To" id="to">
            <${TypedInput} kind="date" value=${f.to}
              onInput=${set('to')} />
            </${Field}>
            <${Field} label="At least" id="min">
              <${TypedInput} kind="money" min=${0}
                value=${bounds.min} placeholder="any" onInput=${typeBound('min')}
                onCommit=${takeBounds} />
              </${Field}>
              <${Field} label="At most" id="max"><${TypedInput} kind="money" min=${0}
          value=${bounds.max} placeholder="any" mark=${cross} onInput=${typeBound('max')}
          onCommit=${takeBounds} /></${Field}>
        <div class="field"><label for="f-tag">Tag</label><input class="in" id="f-tag" value=${f.tag}
          onInput=${(/** @type {any} */ e) =>
            set('tag')(e.currentTarget.value.trim().toLowerCase())} /></div>
      </div>
      <button type="button" class="btn sm" onClick=${() => {
        setF(EMPTY);
        setBounds({ min: '', max: '' });
        setCross(null);
        setCleared((n) => n + 1);
        setTyping('');
        restart();
      }}>Clear the Filters</button>
    </details>
    ${f.category === 'none' && d?.items.length
      ? html`
        <div style=${{ marginBottom: '12px' }}>
          <${StatePill} tone="warn"
            why="Select rows to categorise them together.">${d
              .total} uncategorised</${StatePill}></div>
      `
      : null}
    ${res.error
      ? html`<${Failed} error=${res.error} />`
      : !d
      ? html`<${Loading} lines=${8} />`
      : d.items.length
      ? html`<${TxTable} rows=${d.items} onChanged=${res.reload} accounts=${all} />`
      : html`<${Empty}>${all.length ? 'No transactions match' : 'No accounts yet'}</${Empty}>`}
    ${d
      ? html`
        <${Pager} label="tx" size=${pageSize} shown=${d.items.length} page=${page} total=${d.total}
          stale=${stale} onReload=${fresh} onPage=${setPage} />
      `
      : null}
  `;
}
