// Transactions (requirements S12.2.3): the Transactions tab, every account's transactions
// together, searched by payee or memo and filtered by the grid's columns, with bulk categorize
// and Import; the Rules tab (S12.2.3.2); and the Tags tab (S12.2.3.3), each at its own address.
import { useEffect, useMemo, useState } from 'preact/hooks';
import { useLocation } from 'preact-iso';
import { html } from '../app/html.js';
import { canAdd } from '../app/draft.js';
import { useList } from '../app/hooks.js';
import { PageBody, PageHead, useTitle } from '../components/frame.js';
import { useGuide } from '../components/help.js';
import { Empty, Tabs } from '../kit/bits.js';
import { Icon } from '../kit/icon.js';
import { openDialog } from '../kit/dialog.js';
import { ReloadTool } from '../kit/grid/reload.js';
import { TxActions, TxGrid, useTxResult } from '../components/txtable.js';
import { startFilters } from '../kit/grid/filtering.js';
import { Action, StatePill } from '../kit/state.js';
import { later } from '../app/later.js';

// Drawn or opened only after the first paint: loaded by import() (S17.3.4).
const ImportDialog = later(() => import('./import.js'), 'ImportDialog');
const RulesTab = later(() => import('../components/rules.js'), 'RulesTab', { kind: 'grid' });
const TagsTab = later(() => import('../components/tags-tab.js'), 'TagsTab', { kind: 'grid' });
const TransactionDialog = later(() => import('./transaction-dialog.js'), 'TransactionDialog');

/** The Category column filtered to no value: the transactions still needing one (S7.3.1). */
const NEEDING = JSON.stringify({ category: { $eq: null } });

const TABS = /** @type {[string, string, string][]} */ ([
  ['list', 'Transactions', '/ui/transactions'],
  ['rules', 'Rules', '/ui/transactions/rules'],
  ['tags', 'Tags', '/ui/transactions/tags'],
]);

/** @param {{ tab?: string, id?: string }} p */
export default function Transactions({ tab, id }) {
  useTitle('Transactions');
  const current = tab === 'rules' || tab === 'tags' ? tab : 'list';
  return html`
    <${PageHead}>
      <${Tabs} tabs=${TABS} current=${current} base="/ui/transactions" />
      </${PageHead}>
      <${PageBody} list=${current === 'list'}>
    ${current === 'rules'
      ? html`<${RulesTab} id=${id} />`
      : current === 'tags'
      ? html`<${TagsTab} />`
      : html`<${TransactionList} />`}
    </${PageBody}>
  `;
}

function TransactionList() {
  useGuide('transactions');
  const { query } = useLocation();
  // A link to a category's transactions, or to those still needing one, opens the list with its
  // Category column filtered to it, and no other filter (S12.2.3); the address stays as the
  // link had it.
  useState(() => {
    if (!query.category) return;
    startFilters('transactions', {
      category: { kind: 'choice', vals: query.category === 'none' ? [] : [query.category] },
    });
  });
  const [payee, setPayee] = useState('');
  const [typing, setTyping] = useState('');
  const accounts = useList('/accounts', {}, ['share']);
  const given = useMemo(() => ({ payee: payee || undefined }), [payee]);
  // One result of the search and the column filters, in the grid (S12.20.1.1): another filter
  // is another result.
  const result = useTxResult(given, 'transactions');
  const [, redraw] = useState(0);
  useEffect(() => result.source.listen(() => redraw((n) => n + 1)), [result.source]);
  const all = /** @type {any[]} */ (accounts.data) || [];
  const addWhy = all.some((a) => canAdd('Txn', a))
    ? null
    : 'No account here takes transactions from you';

  useEffect(() => {
    const t = setTimeout(() => setPayee(typing.trim()), 300);
    return () => clearTimeout(t);
  }, [typing]);
  // What the person did themself (an import, a transaction added): a fresh result.
  const fresh = () => result.reload();
  const needing = result.filters.filter === NEEDING;
  return html`
    <div class="toolbar">
      <label class="sr-only" for="f-search">Search payee or memo</label>
      <input class="in" id="f-search" style=${{
        maxWidth: '240px',
      }} placeholder="Search payee or memo…"
        value=${typing} onInput=${(/** @type {any} */ e) => setTyping(e.currentTarget.value)} />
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
    <div class="toolbar">
      ${needing && result.source.count
        ? html`
          <${StatePill} tone="warn"
            why="Tick rows to categorize them together.">${result
              .source.count} uncategorized</${StatePill}>
        `
        : null}
      <span class="spacer"></span>
      <${TxActions} result=${result} />
      <${ReloadTool} source=${result.source} onReload=${result.reload} />
    </div>
    ${accounts.data && !all.length
      ? html`<${Empty}>No accounts yet</${Empty}>`
      : html`<${TxGrid} result=${result} name="transactions" onChanged=${fresh} accounts=${all} />`}
  `;
}
