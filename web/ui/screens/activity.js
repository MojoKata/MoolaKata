// Activity (requirements S10.8, S12.2.13): the changes worth showing, newest first, in a data
// grid read as one result (S12.20.1.1), filtered by its columns on the server; amounts are
// never named.
import { useMemo, useState } from 'preact/hooks';
import { html } from '../app/html.js';
import { useList } from '../app/hooks.js';
import { useFormats } from '../kit/formats.js';
import { PageBody, useTitle } from '../components/frame.js';
import { useGuide } from '../components/help.js';
import { useResult } from '../components/result.js';
import { Avatar } from '../kit/bits.js';
import { Grid } from '../kit/grid/grid.js';
import { ReloadTool } from '../kit/grid/reload.js';
import { keptQuery } from '../kit/grid/filtering.js';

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

/** Affected's groups, each kind of thing an entry may be about (S12.2.13). */
const KINDS = /** @type {Record<string, string>} */ ({
  account: 'Accounts',
  portfolio: 'Portfolios',
  projection: 'Projections',
  budget: 'Budgets',
  person: 'People',
  user: 'Users',
  group: 'Groups',
  link: 'Linked servers',
  'giving-plan': 'Giving plans',
  'tax-book': 'Tax books',
  'gift-plan': 'Gift plans',
});

/**
 * The columns the list is filtered by, by the server (S12.2.13, S13.8.5.3).
 * @type {Record<string, import('../kit/grid/filtering.js').FilterDef>}
 */
const FILTERS = {
  when: { kind: 'date', field: 'at' },
  affected: { kind: 'choice', field: 'affected' },
  action: { kind: 'text', field: 'action' },
};

/**
 * What the reader's entries are about, by kind: a kind's check holds all of it.
 * @param {any[]} subjects
 * @returns {import('../kit/grid/filtering.js').Choice[]}
 */
const affectedChoices = (subjects) => {
  /** @type {Map<string, import('../kit/grid/filtering.js').Choice[]>} */
  const by = new Map();
  for (const x of subjects) {
    by.set(x.kind, [...(by.get(x.kind) ?? []), { value: `${x.kind}:${x.id}`, label: x.name }]);
  }
  return [...by].map(([kind, children]) => ({
    value: kind,
    label: KINDS[kind] ?? kind,
    children,
  })).sort((a, b) => a.label.localeCompare(b.label));
};

export default function Activity() {
  const fmt = useFormats();
  useTitle('Activity');
  useGuide('activity');
  const subjects = useList('/activity/subjects', {}, ['activity']);
  // One result of the column filters, in the grid (S12.20.1.1): another filter is another
  // result; the first is already of those the grid kept.
  const [filter, setFilter] = useState(() => keptQuery('activity', FILTERS));
  const { source, reload } = useResult('/activity', { filter }, ['activity']);
  const columns = useMemo(() => [
    {
      id: 'when',
      header: 'When',
      width: 150,
      // The day in the reader's time zone (S12.2.13).
      filter: FILTERS.when,
      cell: (/** @type {any} */ a) => html`<span class="dim small">${fmt.moment(a.at)}</span>`,
    },
    {
      id: 'affected',
      header: 'Affected',
      width: 180,
      filter: {
        ...FILTERS.affected,
        choices: () => affectedChoices(/** @type {any[]} */ (subjects.data) || []),
      },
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
      // Its kind's own words, or the name of what it is about.
      filter: FILTERS.action,
      cell: (/** @type {any} */ a) => a.text,
    },
    {
      id: 'who',
      header: 'Who',
      width: 190,
      cell: (/** @type {any} */ a) => html`<${Who} a=${a} />`,
    },
  ], [fmt, subjects.data]);
  return html`
    <${PageBody} list=${true}>
      <div class="toolbar">
        <span class="spacer"></span>
        <${ReloadTool} source=${source} onReload=${reload} />
      </div>
      <div class="fill">
        <${Grid} label="Activity" columns=${columns} source=${source}
          rowKey=${(/** @type {any} */ a) => a.id}
          name="activity"
          onFilters=${(/** @type {any} */ q) => setFilter(q ? JSON.stringify(q) : undefined)}
          empty="Nothing yet" />
      </div>
      </${PageBody}>
  `;
}
