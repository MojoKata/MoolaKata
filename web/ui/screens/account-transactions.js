// An account's Transactions tab (requirements S12.2.2): its transactions on the grid, with
// Import and Add. Loaded when the tab is first opened (S17.3.4), its grid with it.
import { useMemo } from 'preact/hooks';
import { html } from '../app/html.js';
import { whyNotAdd } from '../app/draft.js';
import { openDialog } from '../kit/dialog.js';
import { Icon } from '../kit/icon.js';
import { Action } from '../kit/state.js';
import { ReloadTool } from '../kit/grid/reload.js';
import { TxActions, TxGrid, useTxResult } from '../components/txtable.js';
import { ImportDialog, TransactionDialog } from './account-dialogs.js';
import * as msg from '../kit/words.js';

/** @param {{ a: any, all: any[] }} p */
export function Transactions({ a, all }) {
  // The account's transactions as one result, in the grid (S12.20.1.1); what the person does
  // themself here (an import, a transaction added) reads it afresh.
  const result = useTxResult(useMemo(() => ({ account: [a.id] }), [a.id]), 'account-transactions');
  const why = whyNotAdd('Txn', a);
  return html`
    <div class="toolbar">
      <${Action} why=${why}
        onClick=${() =>
          openDialog(ImportDialog, {
            accounts: all,
            accountId: a.id,
          }).then(result.reload)}><${Icon} name="upload" /> Import</${Action}>
        <${Action} class="btn primary" why=${why}
          onClick=${() =>
            openDialog(TransactionDialog, { accounts: all, accountId: a.id })
              .then((v) => v && result.reload())}><${Icon} name="plus" /> Add</${Action}>
        <span class="spacer"></span>
        <${TxActions} result=${result} />
        <${ReloadTool} source=${result.source} onReload=${result.reload} />
      </div>
        <${TxGrid} result=${result} name="account-transactions" showAccount=${false}
          onChanged=${result.reload} accounts=${all} empty="No transactions yet"
          label=${msg.text('label.transactions-of', { name: a.name })} />
  `;
}
