// Portfolios (requirements S5.1, S12.2.4): the user's portfolios and those shared with them, with
// All my accounts first.
import { useLocation } from 'preact-iso';
import { html } from '../app/html.js';
import { useList } from '../app/hooks.js';
import { useTitle } from '../components/frame.js';
import { useGuide } from '../components/help.js';
import { Amt } from '../kit/amount.js';
import { Avatar, Failed, Loading } from '../kit/bits.js';
import { Tile } from '../components/groups.js';
import { Icon } from '../kit/icon.js';
import { openDialog } from '../kit/dialog.js';
import { later } from '../app/later.js';
import * as msg from '../kit/words.js';

// Drawn or opened only after the first paint: loaded by import() (S17.3.4).
const PortfolioDialog = later(() => import('./portfolio-dialog.js'), 'PortfolioDialog');

export default function Portfolios() {
  useTitle('Portfolios');
  useGuide('portfolios');
  const { route } = useLocation();
  const res = useList('/portfolios', {}, ['share', 'prices', 'import']);
  const list = /** @type {any[] | null} */ (res.data);
  if (res.error) return html`<${Failed} error=${res.error} />`;
  if (!list) return html`<${Loading} lines=${4} />`;
  return html`
    <div class="toolbar"><span class="spacer"></span><button type="button" class="btn primary"
        onClick=${() =>
          openDialog(PortfolioDialog, {}).then((p) => p && route(`/ui/portfolios/${p.id}`))}>
        <${Icon} name="plus" /> New Portfolio</button></div>
    <div class="grid g2">${list.map((p) =>
      html`<a class="card" href=${`/ui/portfolios/${p.id}`} style=${{ color: 'inherit' }}>
      <h3><${Tile} group="investing" icon="pie" /><div><div>${p.name}</div><div class="small dim" style=${{
        fontWeight: 400,
      }}>${
        p.implicit
          ? 'Your accounts, and shared ones you count'
          : `${p.builtFrom.length} account${p.builtFrom.length === 1 ? '' : 's'}`
      }</div></div><span class="spacer"></span>${
        p.access.mine
          ? p.sharedWith
            ? html`<span class="mark" data-tip="Shared by me"><${Icon} name="share" /> ${p.sharedWith}</span>`
            : null
          : html`<span class="mark" data-tip=${
            msg.text('label.shared-with-me-by', {
              owner: p.ownerName,
              inactive: 'no',
              access: p.access.writable ? 'write' : 'read',
            })
          }><${Avatar} sm name=${p.ownerName}
            image=${p.ownerAvatar} id=${p.ownerId} /><${Icon} name=${
            p.access.writable ? 'pencil' : 'eye'
          } label=${p.access.writable ? 'write' : 'read'} /></span>`
      }</h3>
      <div style=${{
        fontSize: '22px',
        fontWeight: 650,
      }}><${Amt} v=${p.value} cents=${false} /></div></a>`
    )}</div>
  `;
}
