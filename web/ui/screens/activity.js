// Activity (requirements S10.8): the changes worth showing, newest first, filtered by account
// and person; amounts are never named.
import { useEffect, useState } from 'preact/hooks';
import { html } from '../app/html.js';
import { api } from '../api/client.js';
import { useApi, useList } from '../app/hooks.js';
import { changes } from '../app/stream.js';
import { useFormats } from '../kit/formats.js';
import { useTitle } from '../components/frame.js';
import { useGuide } from '../components/help.js';
import { Avatar, Empty, Failed, Loading } from '../kit/bits.js';
import { offsetOf, Pager } from '../kit/pager.js';
import { pageSize } from '../store/prefs.js';

/**
 * Who made an entry (S10.8): the user, System as a pill (S10.1.10), and what they acted
 * through, a connector, an access token or the host.
 * @param {{ a: any }} props
 */
function Who({ a }) {
  return html`${
    a.system ? html`<span class="pill">${a.actorName}</span>` : html`
      <span
        class="mark"><${Avatar} sm name=${a.actorName} image=${a.actorAvatar} id=${a
          .actorId} /> ${a.actorName}</span>
    `
  }${a.via ? html`<span class="dim">, via ${a.via}</span>` : null}`;
}

export default function Activity() {
  const fmt = useFormats();
  useTitle('Activity');
  useGuide('activity');
  const [account, setAccount] = useState('');
  const [page, setPage] = useState(1);
  const [newer, setNewer] = useState(0);
  const accounts = useList('/accounts');
  const res = useApi('/activity', {
    account: account || undefined,
    limit: pageSize.value,
    offset: offsetOf(page, pageSize.value, newer),
  });
  const d = /** @type {any} */ (res.data);
  const first = d?.items?.[0]?.id;
  useEffect(() => {
    if (first && page === 1) {
      api.get('/activity/newer', { since: first, account: account || undefined }).then(
        (r) => setNewer(r.count),
        () => {},
      );
    }
  }, [first, Object.values(changes.value).reduce((a, b) => a + b, 0)]);
  return html`
    <div class="toolbar"><label class="sr-only" for="f-account">Account</label>
      <select class="in" id="f-account" style=${{ maxWidth: '240px' }} value=${account}
        onChange=${(/** @type {any} */ e) => {
          setAccount(e.currentTarget.value);
          setPage(1);
        }}><option value="">Everything</option>
        ${(/** @type {any[]} */ (accounts.data) || []).map((a) =>
          html`<option value=${a.id}>${a.name}</option>`
        )}</select></div>
    ${res.error
      ? html`<${Failed} error=${res.error} />`
      : !d
      ? html`<${Loading} lines=${8} />`
      : d.items.length
      ? html`
        <div class="card" style=${{ padding: '4px 8px' }}>
          <table class="t">
            <caption class="sr-only">Activity</caption>
            <thead>
              <tr>
                <th>When</th>
                <th>Who</th>
                <th>What</th>
              </tr>
            </thead>
            <tbody>${d.items.map((/** @type {any} */ a) =>
              html`
                <tr>
                  <td class="dim small" style=${{ whiteSpace: 'nowrap' }}>${fmt.moment(a.at)}</td>
                  <td>
                    <${Who} a=${a} />
                  </td>
                  <td>${a.text}</td>
                </tr>
              `
            )}</tbody>
          </table>
        </div>
      `
      : html`<${Empty}>Nothing yet</${Empty}>`}
    ${d
      ? html`
        <${Pager} label="activity" size=${pageSize} shown=${d.items.length} page=${page} total=${d
          .total}
          newer=${newer}
          onNewer=${() => {
            setNewer(0);
            setPage(1);
            res.reload();
          }} onPage=${setPage} />
      `
      : null}
  `;
}
