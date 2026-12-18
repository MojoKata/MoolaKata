// Activity (requirements S10.8, S12.2.13): the changes worth showing, newest first, in a data
// grid read as one result (S12.20.1.1), filtered by account; amounts are never named.
import { useMemo, useState } from 'preact/hooks';
import { html } from '../app/html.js';
import { useList } from '../app/hooks.js';
import { useFormats } from '../kit/formats.js';
import { useTitle } from '../components/frame.js';
import { useGuide } from '../components/help.js';
import { useResult } from '../components/result.js';
import { Avatar } from '../kit/bits.js';
import { Grid } from '../kit/grid/grid.js';
import { ReloadTool } from '../kit/grid/reload.js';
import { gridLayouts } from '../store/prefs.js';

/**
 * Who made an entry (S10.8): the user, System as a pill (S10.1.10), and under them what they
 * acted through, a connector, an access token or the host.
 * @param {{ a: any }} props
 */
function Who({ a }) {
  return html`<div>${
    a.system ? html`<span class="pill">${a.actorName}</span>` : html`
      <span
        class="mark"><${Avatar} sm name=${a.actorName} image=${a.actorAvatar} id=${a
          .actorId} /> ${a.actorName}</span>
    `
  }</div>${a.via ? html`<div class="small dim">via ${a.via}</div>` : null}`;
}

export default function Activity() {
  const fmt = useFormats();
  useTitle('Activity');
  useGuide('activity');
  const [account, setAccount] = useState('');
  const accounts = useList('/accounts');
  // One result of the filter, in the grid (S12.20.1.1): another account is another result.
  const { source, reload } = useResult('/activity', { account: account || undefined }, [
    'activity',
  ]);
  const columns = useMemo(() => [
    {
      id: 'when',
      header: 'When',
      width: 150,
      cell: (/** @type {any} */ a) => html`<span class="dim small">${fmt.moment(a.at)}</span>`,
    },
    {
      id: 'affected',
      header: 'Affected',
      width: 180,
      cell: (/** @type {any} */ a) =>
        a.subjectName ? html`<span class="dim">${a.subjectName}</span>` : html`
          <span
            class="dim">—</span>
        `,
    },
    {
      id: 'action',
      header: 'Action',
      width: 320,
      grow: true,
      cell: (/** @type {any} */ a) => a.text,
    },
    {
      id: 'who',
      header: 'Who',
      width: 190,
      cell: (/** @type {any} */ a) => html`<${Who} a=${a} />`,
    },
  ], [fmt]);
  return html`
    <div class="toolbar"><label class="sr-only" for="f-account">Account</label>
      <select class="in" id="f-account" style=${{ maxWidth: '240px' }} value=${account}
        onChange=${(/** @type {any} */ e) => setAccount(e.currentTarget.value)}>
        <option value="">Everything</option>
        ${(/** @type {any[]} */ (accounts.data) || []).map((a) =>
          html`<option value=${a.id}>${a.name}</option>`
        )}</select>
      <span class="spacer"></span>
      <${ReloadTool} source=${source} onReload=${reload} />
    </div>
    <div style=${{ height: 'calc(100vh - 190px)', minHeight: '320px' }}>
      <${Grid} label="Activity" columns=${columns} source=${source}
        rowKey=${(/** @type {any} */ a) => a.id}
        layout=${gridLayouts.value.activity ?? {}}
        onLayout=${(/** @type {any} */ l) => {
          gridLayouts.value = { ...gridLayouts.value, activity: l };
        }}
        empty="Nothing yet" />
    </div>
  `;
}
