// An investing account's Holdings tab (requirements S12.2.2): what it holds, with its lots,
// and Add Trade. Loaded when the tab is first opened (S17.3.4), its grid with it.
import { html } from '../app/html.js';
import { useApi } from '../app/hooks.js';
import { whyNotAdd } from '../app/draft.js';
import { openDialog } from '../kit/dialog.js';
import { Empty, Failed, Loading } from '../kit/bits.js';
import { Icon } from '../kit/icon.js';
import { Action, Attention } from '../kit/state.js';
import { kindHeld } from '../account-types/index.js';
import { HoldingsGrid } from '../components/holdings-grid.js';
import { TradeDialog } from './account-dialogs.js';
import * as msg from '../kit/words.js';

/** @param {{ a: any }} p */
export function Holdings({ a }) {
  const res = useApi(`/accounts/${a.id}/holdings`, {}, ['import', 'prices']);
  const h = /** @type {any} */ (res.data);
  if (res.error) return html`<${Failed} error=${res.error} />`;
  if (!h) return html`<${Loading} />`;
  const trade = html`
    <div
      class="toolbar"><span class="spacer"></span><${Action} class="btn sm"
      why=${whyNotAdd('Txn', a)} onClick=${() =>
        openDialog(TradeDialog, { accountId: a.id, kind: kindHeld(a.type) }).then((x) =>
          x && res.reload()
        )}>Add Trade</${Action}></div>
  `;
  if (!h.holdings.length) {
    return html`${trade}<${Empty}>Nothing held yet</${Empty}>`;
  }
  return html`
    ${trade}
    <${HoldingsGrid} name="account-holdings" label=${msg.text('label.holdings-of', {
      name: a.name,
    })} fill=${true}
      holdings=${h.holdings} lots=${true} scope=${`/accounts/${a.id}`}
      foot=${[{ label: 'Cash', value: h.cash }, { label: 'Total', value: h.total }]} />
      ${h.problems.length
        ? html`
          <div class="mt">
            <${Attention} icon=${html`<${Icon} name="alert" />`}>${msg.text(
              'label.things-to-check',
              { n: h.problems.length },
            )}</${Attention}></div>
        `
        : null}
  `;
}
