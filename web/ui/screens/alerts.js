// Alerts (requirements S12.11): open ones first, newest first, then those resolved in the last
// 90 days.
import { html } from '../app/html.js';
import { api } from '../api/client.js';
import { useApi } from '../app/hooks.js';
import { useFormats } from '../kit/formats.js';
import { useTitle } from '../components/frame.js';
import { useGuide } from '../components/help.js';
import { Empty, Failed, Loading } from '../kit/bits.js';
import { useLocation } from 'preact-iso';
import { Icon } from '../kit/icon.js';
import { RowActions } from '../kit/list-actions.js';
import { toast } from '../kit/toast.js';
import { plainSaid, said } from '../kit/amount.js';

const EMAILS = /** @type {Record<string, string>} */ ({
  each: 'each alert',
  daily: 'a daily summary',
  none: 'none',
});

export default function Alerts() {
  const fmt = useFormats();
  const { route } = useLocation();
  useTitle('Alerts');
  useGuide('alerts');
  const res = useApi('/alerts', {}, ['alert']);
  const d = /** @type {any} */ (res.data);
  if (res.error) return html`<${Failed} error=${res.error} />`;
  if (!d) return html`<${Loading} lines=${5} />`;
  const dismiss = (/** @type {any} */ a) =>
    api.post(`/alerts/${a.id}/dismiss`).then(() => {
      toast('Dismissed for you');
      res.reload();
    }, (e) => toast(e.message));
  // A fix made from the alert itself: the records its path lists, deleted in one save (Leave
  // Them Out, S1.9.3). The loan's module, which holds it, is loaded only for it (S17.3.4).
  const act = (/** @type {any} */ a) =>
    import('../components/loan.js').then((m) => m.leaveOut(a.actPath)).then(() => {
      toast('Done');
      res.reload();
    }, (e) => toast(e.message));
  const row = (/** @type {any} */ a) =>
    html`
      <div class="list-item" style=${{ alignItems: 'flex-start' }}>
        <div class=${'tile ' + (a.resolvedAt ? 't-other' : 't-liability')}><${Icon} name=${a
          .icon} /></div>
        <div class="grow"><span class="row-name">${said(a.title)}</span>
          <div class="row-more">${a.about ? [...said(a.about), ' · '] : ''}opened ${fmt.moment(
            a.openedAt,
          )}${a
              .resolvedAt
            // Every alert resolved keeps why (S12.11.2: cleared, or the fix made from it).
            ? ` · resolved ${fmt.moment(a.resolvedAt)}: ${plainSaid(a.resolution)}`
            : ''}</div></div>
        ${a.resolvedAt
          ? html`<span class="pill ok">resolved</span>`
          // Its row actions (S12.20.19), each in its place down the list: the page that fixes
          // it, the fix made from here, and Dismiss.
          : html`<${RowActions} actions=${[
            a.link
              ? { glyph: 'arrow-right', tip: a.fix || 'See It', onClick: () => route(a.link) }
              : null,
            a.act ? { glyph: 'check', tip: a.act, tone: 'accent', onClick: () => act(a) } : null,
            { glyph: 'x', tip: 'Dismiss', onClick: () => dismiss(a) },
          ]} />`}
      </div>
    `;
  return html`
    <div class="card"><h3>Open</h3>
      ${d.open.length ? d.open.map(row) : html`<${Empty}>Nothing needs you</${Empty}>`}</div>
    <div class="card mt"><h3>Resolved<span class="spacer"></span><span class="small dim"
      style=${{ fontWeight: 400 }}>kept 90 days</span></h3>
      ${d.resolved.length
        ? d.resolved.map(row)
        : html`<${Empty}>None in the last 90 days</${Empty}>`}</div>
    <p class="small dim">Emails: ${EMAILS[d.emails] || d.emails} · change it in <a
      href="/ui/profile">Profile</a>.</p>
  `;
}
