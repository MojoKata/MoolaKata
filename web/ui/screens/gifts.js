// Gifts (requirements S7.7, S7.8, S12.2.8): Upcoming occasions, the gift Plans the reader gives
// in (then Past plans), People, Gifts from idea to given (and received), and Spending; a plan's
// page and a person's page.
import { DocumentsCard, LinkedDocumentsCard } from '../components/documents-card.js';
import { useState } from 'preact/hooks';
import { useLocation } from 'preact-iso';
import { html } from '../app/html.js';
import { api } from '../api/client.js';
import { useApi, useList } from '../app/hooks.js';
import { date } from '../kit/format.js';
import { useFormats } from '../kit/formats.js';
import { PageBody, PageHead, useTitle } from '../components/frame.js';
import { useGuide } from '../components/help.js';
import { Amt } from '../kit/amount.js';
import { Chips, Empty, Failed, Loading, Tabs } from '../kit/bits.js';
import { openDialog } from '../kit/dialog.js';
import { Switch } from '../kit/fields.js';
import { Icon } from '../kit/icon.js';
import { RowActions } from '../kit/list-actions.js';
import { num } from '../kit/dec.js';
import { whyRead } from '../app/draft.js';
import { Action, Attention, RowTool, StatePill } from '../kit/state.js';
import { asNumber, editTool, ListGrid } from '../components/listgrid.js';
import {
  giverNames,
  named,
  personOf,
  STATUS,
  StatusPill,
  useChoices,
  within,
} from './gift-parts.js';
import { rowActions } from '../kit/grid/row-actions.js';
import { later } from '../app/later.js';

// Drawn or opened only after the first paint: loaded by import() (S17.3.4).
const GiftDialog = later(() => import('./gift-dialogs.js'), 'GiftDialog');
const PersonDialog = later(() => import('./gift-dialogs.js'), 'PersonDialog');
const PlanDialog = later(() => import('./gift-dialogs.js'), 'PlanDialog');

export { asFields, birthdayError, DAY, STATUS } from './gift-parts.js';

/** What an occasion's pill inside its lead time means (S12.19.3). */
const LEAD_WHY = 'Inside its Remind us time, so it shows on its givers’ Dashboards.';
/** What a past plan's pill means (S7.8.6). */
const PAST_WHY =
  'Its last receiver was deleted: it keeps its gifts and history, with no more dates.';

const TABS = /** @type {[string, string][]} */ ([
  ['upcoming', 'Upcoming'],
  ['plans', 'Plans'],
  ['people', 'People'],
  ['gifts', 'Gifts'],
  ['spending', 'Spending'],
]);

/** @param {{ tab?: string, id?: string }} p */
export default function Gifts({ tab, id }) {
  if (id && tab === 'plans') return html`<${PlanPage} id=${id} />`;
  if (id && tab === 'people') return html`<${PersonPage} id=${id} />`;
  return html`<${GiftTabs} tab=${tab} />`;
}

/** @param {{ tab?: string }} p */
function GiftTabs({ tab }) {
  const current = TABS.some(([k]) => k === tab) ? /** @type {string} */ (tab) : 'upcoming';
  useTitle('Gifts');
  useGuide('gifts-' + current);
  return html`
    <${PageHead}>
      <${Tabs} tabs=${TABS} current=${current} base="/ui/gifts" />
      </${PageHead}>
      <${PageBody}>
    ${current === 'upcoming' ? html`<${Upcoming} />` : null}
    ${current === 'plans' ? html`<${Plans} />` : null}
    ${current === 'people' ? html`<${People} />` : null}
    ${current === 'gifts' ? html`<${GiftList} />` : null}
    ${current === 'spending' ? html`<${Spending} />` : null}
    </${PageBody}>
  `;
}

/** A gift's status as a filter's choices and its place in their order (S7.8.2). */
const STATUS_CHOICES = () => STATUS.map(([value, label]) => ({ value, label }));
const statusRank = (/** @type {string} */ k) => STATUS.findIndex(([x]) => x === k);

/** "in 9 days", "today". @param {number} days */
const inDays = (days) => days === 0 ? 'today' : `in ${days} day${days === 1 ? '' : 's'}`;

/** A birthday's age or an anniversary's count. @param {string} occasion @param {number | null} turns */
const turning = (occasion, turns) =>
  turns
    ? occasion === 'Birthday' ? ` (turns ${turns})` : ` (${turns} year${turns === 1 ? '' : 's'})`
    : '';

function Upcoming() {
  const res = useList('/gifts/upcoming');
  const plans = useList('/gift-plans');
  const rows = /** @type {any[]} */ (res.data);
  if (res.error) return html`<${Failed} error=${res.error} />`;
  if (!rows) return html`<${Loading} />`;
  const planOf = (/** @type {string} */ id) =>
    (/** @type {any[]} */ (plans.data) || []).find((x) => x.id === id);
  const add = (/** @type {any} */ u) => {
    const p = planOf(u.planId);
    if (!p) return;
    openDialog(GiftDialog, { start: within(p, { year: Number(u.date.slice(0, 4)) }) }).then(
      res.reload,
    );
  };
  const open = (/** @type {any} */ g) => openDialog(GiftDialog, { gift: g }).then(res.reload);
  return html`
    <div class="card"><h3>Next 60 Days</h3>
      ${rows.length
        ? rows.map((u) =>
          html`
            <div class="list-item" style=${{ alignItems: 'flex-start' }}>
              <div class="tile t-giving">
                <${Icon} name="gift" />
              </div>
              <div class="grow"><a class="row-name" href=${`/ui/gifts/plans/${u.planId}`}>${u
                .title}${turning(u.occasion, u.turns)}</a>
                <div class="row-more">${date(u.date)} · ${inDays(u.days)}${u.inLead
                  ? html`${' '}· <${StatePill} tone="warn" why=${LEAD_WHY}>soon</${StatePill}>`
                  : null}</div>
                <div class="small" style=${{ marginTop: '4px' }}>${u.receivers.length > 1
                  ? u.receivers.map((/** @type {any} */ r) => `${named(r.person)}: ${r.missing}`)
                    .join(' · ')
                  : u.missing}</div>
                ${u.gifts.length
                  ? html`
                    <div class="toolbar" style=${{ margin: '6px 0 0', flexWrap: 'wrap' }}>${u.gifts
                      .map((/** @type {any} */ g) =>
                        html`
                          <button type="button" class="chip"
                            onClick=${() => open(g)}>${g
                              .description} <${StatusPill} status=${g.status} /></button>
                        `
                      )}</div>
                  `
                  : null}</div>
              <div
                class="num small"><b><${Amt} v=${u.planned} /></b><div class="dim">${u.budget
                  ? html`of <${Amt} v=${u.budget} cents=${false} />`
                  : 'no budget'}</div></div>
              <${RowActions} actions=${[
                {
                  glyph: 'plus',
                  tip: 'Add Gift',
                  label: `Add a gift to ${u.title}`,
                  asks: true,
                  onClick: () => add(u),
                },
              ]} />
            </div>
          `
        )
        : html`<${Empty}>No occasions in the next 60 days</${Empty}>`}
    </div>
  `;
}

/**
 * The people the reader lists, by id, with their relation to them (S10.10.5).
 * @param {string[]} [reloadOn]
 */
function usePersons(reloadOn = []) {
  const res = useList('/persons', {}, reloadOn);
  const byId = new Map((/** @type {any[]} */ (res.data) || []).map((x) => [x.id, x]));
  return { ...res, byId };
}

/** A plan's receivers, each with their relation to the reader. @param {{ plan: any, persons: Map<string, any> }} p */
function ReceiverNames({ plan, persons }) {
  return html`${
    plan.people.map((/** @type {any} */ r, /** @type {number} */ i) => {
      const rel = persons.get(r.id)?.relation;
      return html`${i ? html`<br />` : null}${named(r)}${
        rel && !r.deleted ? html`${' '}<span class="dim">· ${rel}</span>` : null
      }`;
    })
  }`;
}

function Plans() {
  const fmt = useFormats();
  const res = useList('/gift-plans');
  const persons = usePersons();
  const who = useChoices();
  const rows = /** @type {any[]} */ (res.data);
  if (res.error) return html`<${Failed} error=${res.error} />`;
  if (!rows) return html`<${Loading} />`;
  const mine = rows.filter((x) => x.access.writable);
  const now = mine.filter((x) => !x.past);
  const past = mine.filter((x) => x.past);
  const edit = (/** @type {any} */ x) => openDialog(PlanDialog, { plan: x }).then(res.reload);
  const receivers = (/** @type {any} */ x) =>
    x.people.map((/** @type {any} */ r) => r.name).join(', ') || null;
  // The plans on the grid (S12.20, #932): each its receivers, givers, next date and spending.
  const columns = [
    {
      id: 'plan',
      header: 'Plan',
      width: 240,
      grow: true,
      sortable: true,
      value: (/** @type {any} */ x) => x.title,
      filter: { kind: 'text', value: (/** @type {any} */ x) => x.title },
      cell: (/** @type {any} */ x) =>
        html`<a href=${`/ui/gifts/plans/${x.id}`}><b>${x.title}</b></a><div class="small dim">${
          x
              .occasion === 'holiday'
            ? 'Holiday'
            : x.occasionLabel
        }</div>`,
    },
    {
      id: 'receivers',
      header: 'Receivers',
      width: 200,
      filter: { kind: 'text', value: receivers },
      cell: (/** @type {any} */ x) =>
        html`<span class="small"><${ReceiverNames} plan=${x} persons=${persons.byId} /></span>`,
    },
    {
      id: 'givers',
      header: 'Givers',
      width: 180,
      filter: { kind: 'text', value: (/** @type {any} */ x) => giverNames(x, who).join(', ') },
      cell: (/** @type {any} */ x) =>
        html`<span class="small">${giverNames(x, who).join(', ')}</span>`,
    },
    {
      id: 'next',
      header: 'Next',
      width: 130,
      sortable: true,
      value: (/** @type {any} */ x) => x.next?.date ?? null,
      filter: { kind: 'date', value: (/** @type {any} */ x) => x.next?.date ?? null },
      cell: (/** @type {any} */ x) =>
        html`<span class="small" style=${{ whiteSpace: 'nowrap' }}>${
          x.next
            ? html`${date(x.next.date)}<div class="dim">${inDays(x.next.days)}</div>`
            : html`<span class="dim">—</span>`
        }</span>`,
    },
    {
      id: 'spent',
      header: `Spent ${fmt.thisYear()}`,
      width: 130,
      num: true,
      sortable: true,
      value: (/** @type {any} */ x) => asNumber(x.spent),
      filter: { kind: 'amount', value: (/** @type {any} */ x) => x.spent },
      cell: (/** @type {any} */ x) =>
        html`
          <${Amt} v=${x.spent} cents=${false} />
          <div class="small dim">${x.budget
            ? html`of <${Amt} v=${x.budget} cents=${false} />`
            : 'no budget'}</div>
        `,
    },
    rowActions(1, (/** @type {any} */ x) => [editTool(x.title, false, () => edit(x))]),
  ];
  return html`
    <div class="card" style=${{ padding: '4px 8px' }}>
      <h3 style=${{ padding: '8px 8px 0' }}>Plans<span class="spacer"></span><button class="btn sm"
        onClick=${() => edit(null)}><${Icon} name="plus" /> New Gift Plan</button></h3>
      <${ListGrid} label="Plans" name="gift-plans" rows=${now} columns=${columns}
        rowKey=${(/** @type {any} */ x) => x.id} empty="No gift plans yet" />
    </div>
    ${past.length
      ? html`
        <div class="card mt" style=${{ padding: '4px 8px' }}>
          <h3 style=${{ padding: '8px 8px 0' }} data-help="past-plans">Past Plans</h3>
          <${ListGrid} label="Past plans" name="gift-plans-past" rows=${past} columns=${columns}
            rowKey=${(/** @type {any} */ x) => x.id} />
        </div>
      `
      : null}
  `;
}

/** A plan's spending per year against its budget (S7.8.4), on the grid (S12.20, #932). */
const YEAR_COLUMNS = [
  {
    id: 'year',
    header: 'Year',
    width: 80,
    grow: true,
    sortable: true,
    value: (/** @type {any} */ y) => y.year,
    cell: (/** @type {any} */ y) => String(y.year),
  },
  {
    id: 'spent',
    header: 'Spent',
    width: 110,
    num: true,
    sortable: true,
    value: (/** @type {any} */ y) => asNumber(y.spent),
    cell: (/** @type {any} */ y) => html`<${Amt} v=${y.spent} cents=${false} />`,
  },
  {
    id: 'budget',
    header: 'Budget',
    width: 110,
    num: true,
    sortable: true,
    value: (/** @type {any} */ y) => asNumber(y.budget),
    cell: (/** @type {any} */ y) =>
      y.budget != null
        ? html`<${Amt} v=${y.budget} cents=${false} />`
        : html`<span class="dim">none</span>`,
  },
];

/** A plan's page (S12.2.8): its people, its gifts, its spending per year and its Activity. */
/** @param {{ id: string }} p */
function PlanPage({ id }) {
  const loc = useLocation();
  const res = useApi(`/gift-plans/${id}`);
  const x = /** @type {any} */ (res.data);
  useTitle(x ? x.title : 'Gift Plan', [['Gifts', '/ui/gifts/plans']]);
  useGuide('gifts-plan');
  const persons = usePersons();
  const who = useChoices();
  const gifts = useList('/gifts', { plan: id });
  const years = useList(`/gift-plans/${id}/years`);
  const acts = useApi('/activity', { plan: id, limit: 20 });
  const fmt = useFormats();
  if (res.error) return html`<${Failed} error=${res.error} />`;
  if (!x) return html`<${Loading} lines=${6} />`;
  const reload = () => {
    res.reload();
    gifts.reload();
    years.reload();
    acts.reload();
  };
  const edit = () =>
    openDialog(PlanDialog, { plan: x }).then(async (out) => {
      // Deleted, or left by the reader (S7.7.5): it is no longer theirs to show.
      const gone = out === 'deleted' ||
        (!!out && !(await api.get(`/gift-plans/${id}`).then(() => true, () => false)));
      if (gone) loc.route('/ui/gifts/plans');
      else reload();
    });
  const add = () => openDialog(GiftDialog, { start: within(x) }).then(reload);
  const open = (/** @type {any} */ g) =>
    openDialog(GiftDialog, { gift: g, fromRow: true }).then(reload);
  const list = /** @type {any[]} */ (gifts.data) || [];
  const order = Object.fromEntries(STATUS.map(([k], i) => [k, i]));
  const yrs = /** @type {any[]} */ (years.data) || [];
  const thisYear = yrs[0];
  const items = /** @type {any[]} */ (/** @type {any} */ (acts.data)?.items || []);
  return html`
    <div
      class="toolbar"><div class="tile t-giving"><${Icon} name="gift" /></div><div>${x
          .occasion === 'holiday'
        ? 'Holiday'
        : x.occasionLabel}${x.next ? ` · ${date(x.next.date)}, ${inDays(x.next.days)}` : ''}${x.past
        ? html`${' '}<${StatePill} why=${PAST_WHY}>past</${StatePill}>`
        : null}</div><span class="spacer"></span><${Action} why=${whyRead(x)}
        onClick=${edit}><${Icon} name="pencil" /> Edit Plan</${Action}></div>
    <div class="grid g3">
      <div class="card"><h3>Receivers</h3>${x.people.length
        ? x.people.map((/** @type {any} */ r) => {
          const b = x.receiverBudgets.find((/** @type {any} */ y) => y.personId === r.id);
          return html`
            <div class="list-item"><div class="grow">${r.deleted
              ? named(r)
              : html`<a href=${`/ui/gifts/people/${r.id}`}>${r.name}</a>`}${persons.byId.get(
                r.id,
              )?.relation && !r.deleted
              ? html`<div class="small dim">${persons.byId.get(r.id).relation}</div>`
              : null}</div>${b?.amount != null
              ? html`<span class="small"><${Amt} v=${b.amount} cents=${false} /> a year</span>`
              : null}</div>
          `;
        })
        : html`<${Empty}>None left</${Empty}>`}</div>
      <div class="card"><h3>Givers</h3>${giverNames(x, who).map((n) =>
        html`<div class="list-item"><span class="grow">${n}</span></div>`
      )}</div>
      <div class="card"><h3>Linked Readers</h3>${x.readers.length
        ? html`
          ${x.readers.map((/** @type {string} */ r) =>
            html`<div class="list-item"><span class="grow">${who.name(r)}</span></div>`
          )}<div class="list-item"><span class="grow small dim">Include receipts</span><${Switch}
                    on=${x.includeReceipts} label="Include receipts" readonly=${true}
                    onChange=${() => {}} /></div><div
            class="list-item"><span class="grow small dim">Include documents</span><${Switch}
                    on=${x.includeDocuments} label="Include documents" readonly=${true}
                    onChange=${() => {}} /></div>
        `
        : html`<${Empty}>None</${Empty}>`}</div>
    </div>
    <div class="grid g-main mt">
      <div class="card"><h3>Gifts<span class="spacer"></span>${x.past
        ? null
        : html`<${Action} class="btn sm" why=${whyRead(x)} onClick=${add}><${Icon}
          name="plus" /> Add Gift</${Action}>`}</h3>
        ${gifts.error
          ? html`<${Failed} error=${gifts.error} />`
          : !gifts.data
          ? html`<${Loading} lines=${3} />`
          : x.people.map((/** @type {any} */ r) => {
            const own = list.filter((g) => g.people.some((/** @type {any} */ p) => p.id === r.id))
              .sort((a, b) => order[a.status] - order[b.status]);
            return html`
              <h4 style=${{ margin: '12px 0 2px' }}>${named(r)}</h4>
              ${own.length
                ? own.map((g) =>
                  html`
                    <div class="list-item"><div class="grow">${g.description}<div
                      class="small dim">${g.occasionYear || 'No year'}${g.people.length > 1
                        ? ` · with ${
                          g.people.filter((/** @type {any} */ p) => p.id !== r.id).map(named)
                            .join(', ')
                        }`
                        : ''}</div></div><${StatusPill} status=${g.status} /><span
                      class="num small" style=${{ width: '80px' }}>${g.cost
                        ? html`<${Amt} v=${g.cost} />`
                        : null}</span><${RowTool} name=${g.description}
                      read=${!g.access.writable} onClick=${() => open(g)} /></div>
                  `
                )
                : html`<div class="small dim" style=${{ padding: '6px 0' }}>No gifts yet</div>`}
            `;
          })}</div>
      <div class="card"><h3>Spending</h3>${years.error
        ? html`<${Failed} error=${years.error} />`
        : html`
          <${ListGrid} label="Spending per year" name="gift-plan-years" rows=${yrs}
            columns=${YEAR_COLUMNS} rowKey=${(/** @type {any} */ y) => String(y.year)}
            sort=${[{ id: 'year', desc: true }]} empty="Nothing spent yet" />
          ${thisYear && thisYear.receivers.length > 1
            ? html`
              <h4 style=${{ margin: '14px 0 2px' }}>Per Receiver, ${thisYear.year}</h4>
              ${thisYear.receivers.map((/** @type {any} */ r) =>
                html`
                  <div class="list-item">
                    <div class="grow">${named(r.person)}${r.budget
                      ? html`<div class="bar" style=${{ marginTop: '6px' }}><i style=${{
                        width: `${Math.min(100, (num(r.spent) / num(r.budget)) * 100)}%`,
                      }}></i></div>`
                      : null}</div>
                    <div class="num small"><b><${Amt} v=${r.spent}
                      cents=${false} /></b><div class="dim">${r.budget
                        ? html`of <${Amt} v=${r.budget} cents=${false} />`
                        : 'no budget'}</div></div>
                  </div>
                `
              )}
            `
            : null}
        `}</div>
    </div>
    <div class="card mt"><h3>Activity</h3>${acts.error
      ? html`<${Failed} error=${acts.error} />`
      : !acts.data
      ? html`<${Loading} lines=${3} />`
      : items.length
      ? items.map((a) =>
        html`
          <div class="list-item"><span class="mark">${a.actorName}</span><span
            class="grow">${a.text}</span><span class="small dim">${fmt.moment(a.at)}</span></div>
        `
      )
      : html`<${Empty}>Nothing yet</${Empty}>`}</div>
  `;
}

function People() {
  const fmt = useFormats();
  const year = fmt.thisYear();
  const loc = useLocation();
  const res = useList('/persons', {}, ['share']);
  const plans = useList('/gift-plans');
  const spend = useApi('/gifts/spending', { year: String(year) });
  const given = useList('/gifts', { status: 'given' });
  const rows = /** @type {any[]} */ (res.data);
  if (res.error) return html`<${Failed} error=${res.error} />`;
  if (!rows) return html`<${Loading} />`;
  const mine = (/** @type {any[]} */ (plans.data) || []).filter((x) => x.access.writable);
  const spent = new Map(
    ((/** @type {any} */ (spend.data))?.byPerson || []).map((/** @type {any} */ x) => [
      x.person.id,
      x.spent,
    ]),
  );
  // The last gift given to each, newest year first.
  const last = (/** @type {string} */ pid) =>
    (/** @type {any[]} */ (given.data) || []).filter((g) =>
      g.people.some((/** @type {any} */ p) => p.id === pid)
    ).sort((a, b) => (b.occasionYear || 0) - (a.occasionYear || 0))[0];
  const add = () =>
    openDialog(PersonDialog, { person: null }).then((out) => {
      res.reload();
      const pid = personOf(out);
      if (pid) loc.route(`/ui/gifts/people/${pid}`);
    });
  const edit = (/** @type {any} */ p) => openDialog(PersonDialog, { person: p }).then(res.reload);
  const theirs = (/** @type {any} */ p) => mine.filter((x) => x.receivers.includes(p.id));
  const lastSaid = (/** @type {any} */ p) => {
    const g = last(p.id);
    return g ? `${g.description} · ${g.occasionLabel} ${g.occasionYear || ''}` : null;
  };
  // The people on the grid (S12.20, #932): each with their birthday, the plans they receive
  // in, this year's spending on them and the last gift given them.
  const columns = [
    {
      id: 'person',
      header: 'Person',
      width: 200,
      sortable: true,
      value: (/** @type {any} */ p) => p.name,
      filter: { kind: 'text', value: (/** @type {any} */ p) => p.name },
      cell: (/** @type {any} */ p) =>
        html`
          <span style=${{ whiteSpace: 'nowrap' }}><a href=${`/ui/gifts/people/${p.id}`}><b>${p
            .name}</b></a>${p.private
            ? html`${' '}<span class="pill">private</span>`
            : null}</span><div
            class="small dim">${p.relation || ''}</div>
        `,
    },
    {
      id: 'birthday',
      header: 'Birthday',
      width: 130,
      sortable: true,
      // By the day of the year it falls on.
      value: (/** @type {any} */ p) => p.birthMonth ? birthdayOf(p).slice(5) : null,
      cell: (/** @type {any} */ p) =>
        html`<span class="small" style=${{ whiteSpace: 'nowrap' }}>${
          p.birthMonth
            ? date(birthdayOf(p), { year: !!p.birthYear })
            : html`<span class="dim">—</span>`
        }</span>`,
    },
    {
      id: 'plans',
      header: 'Plans',
      width: 200,
      filter: {
        kind: 'text',
        value: (/** @type {any} */ p) => theirs(p).map((x) => x.title).join(', ') || null,
      },
      cell: (/** @type {any} */ p) => {
        const list = theirs(p);
        return html`<span class="small">${
          list.length
            ? list.map((x, i) =>
              html`${i ? html`<br />` : null}<a href=${`/ui/gifts/plans/${x.id}`}>${x.title}</a>`
            )
            : html`<span class="dim">—</span>`
        }</span>`;
      },
    },
    {
      id: 'spent',
      header: `Spent ${year}`,
      width: 120,
      num: true,
      sortable: true,
      value: (/** @type {any} */ p) => asNumber(spent.get(p.id) || '0'),
      filter: { kind: 'amount', value: (/** @type {any} */ p) => spent.get(p.id) || '0' },
      cell: (/** @type {any} */ p) => html`<${Amt} v=${spent.get(p.id) || '0'} cents=${false} />`,
    },
    {
      id: 'last',
      header: 'Last Gift',
      width: 220,
      grow: true,
      filter: { kind: 'text', value: lastSaid },
      cell: (/** @type {any} */ p) => html`<span class="small dim">${lastSaid(p) ?? '—'}</span>`,
    },
    rowActions(1, (/** @type {any} */ p) => [editTool(p.name, !p.access.writable, () => edit(p))]),
  ];
  return html`
    <div class="card" style=${{ padding: '4px 8px' }}>
      <h3 style=${{ padding: '8px 8px 0' }}>People<span class="spacer"></span><button class="btn sm"
        onClick=${add}><${Icon} name="plus" /> Add Person</button></h3>
      <${ListGrid} label="People" name="gift-people" rows=${rows} columns=${columns}
        rowKey=${(/** @type {any} */ p) => p.id} empty="No people yet" />
    </div>
  `;
}

/** A person's birthday as a day, in the year 2000 where their year isn't known. @param {any} p */
const birthdayOf = (p) =>
  `${p.birthYear || 2000}-${String(p.birthMonth).padStart(2, '0')}-${
    String(p.birthDay).padStart(2, '0')
  }`;

/** A person's page (S12.2.8): their details, the plans they receive in, ideas and history. */
/** @param {{ id: string }} p */
function PersonPage({ id }) {
  const loc = useLocation();
  const res = useApi(`/persons/${id}`);
  const x = /** @type {any} */ (res.data);
  useTitle(x ? x.name : 'Person', [['Gifts', '/ui/gifts/people']]);
  useGuide('gifts-person');
  const plans = useList('/gift-plans');
  const gifts = useList('/gifts', { person: id });
  if (res.error) return html`<${Failed} error=${res.error} />`;
  if (!x) return html`<${Loading} lines=${6} />`;
  const all = /** @type {any[]} */ (gifts.data) || [];
  const ideas = all.filter((g) => g.status === 'idea');
  const given = all.filter((g) => g.status === 'given' || g.status === 'bought')
    .sort((a, b) => (b.occasionYear || 0) - (a.occasionYear || 0));
  const theirs = (/** @type {any[]} */ (plans.data) || []).filter((p) =>
    p.access.writable && p.receivers.includes(id)
  );
  const reload = () => {
    res.reload();
    gifts.reload();
  };
  const edit = () =>
    openDialog(PersonDialog, { person: x }).then((out) => {
      if (out === 'deleted') loc.route('/ui/gifts/people');
      else reload();
    });
  const open = (/** @type {any} */ g) =>
    openDialog(GiftDialog, { gift: g, fromRow: true }).then(reload);
  const birthday = x.birthMonth ? `birthday ${date(birthdayOf(x), { year: !!x.birthYear })}` : '';
  const about = [x.relation ? x.relation[0].toUpperCase() + x.relation.slice(1) : '', birthday]
    .filter(Boolean).join(' · ');
  return html`
    <div
      class="toolbar"><div class="tile t-giving"><${Icon} name="users" /></div><div>${about}${x
          .private
        ? html`${' '}<span class="pill">private</span>`
        : null}</div><span class="spacer"></span><${Action} why=${whyRead(
          x,
        )} onClick=${edit}><${Icon}
        name="pencil" /> Edit Person</${Action}></div>
    <div class="grid g2">
      <div class="card"><h3>Plans They Receive In</h3>${theirs.length
        ? theirs.map((p) =>
          html`
            <a class="list-item" href=${`/ui/gifts/plans/${p.id}`} style=${{ color: 'inherit' }}>
              <div class="tile t-giving"><${Icon} name="gift" /></div>
              <div class="grow"><span class="row-name">${p.title}</span><div class="row-more">${p
                  .next
                ? `${date(p.next.date)}, ${inDays(p.next.days)}`
                : '—'}</div></div></a>
          `
        )
        : html`<${Empty}>None you give in</${Empty}>`}</div>
      <div class="card"><h3>Ideas</h3>${ideas.length
        ? ideas.map((g) =>
          html`
            <div
              class="list-item"><div class="grow">${g.description}<div class="small dim">${g
                .planTitle || 'Direct'}</div></div><span class="num small">${g.cost
                ? html`<${Amt} v=${g.cost} />`
                : null}</span><${RowTool} name=${g.description} read=${!g.access.writable}
              onClick=${() => open(g)} /></div>
          `
        )
        : html`<${Empty}>No ideas yet</${Empty}>`}</div>
    </div>
    <div class="card mt" style=${{ padding: '4px 8px' }}>
      <h3 style=${{ padding: '8px 8px 0' }}>Given over the Years</h3>
      <${ListGrid} label="Given over the years" name="gift-person-given" rows=${given}
        columns=${givenColumns(id)} rowKey=${(/** @type {any} */ g) => g.id}
        sort=${[{ id: 'year', desc: true }]} empty="Nothing given yet" />
    </div>
    <${DocumentsCard} kind="person" id=${id} why=${whyRead(x)} list=${`/persons/${id}/documents`}
      tip="Upload and attach a document of the person" />
    <${LinkedDocumentsCard} id=${id} />
  `;
}

/**
 * What was given to a person over the years (S7.8.4), on the grid (S12.20, #932): each gift's
 * year, who else it was for, its plan, status and cost.
 * @param {string} id the person's
 */
const givenColumns = (id) => [
  {
    id: 'year',
    header: 'Year',
    width: 80,
    sortable: true,
    value: (/** @type {any} */ g) => g.occasionYear ?? null,
    filter: { kind: 'number', value: (/** @type {any} */ g) => g.occasionYear ?? null },
    cell: (/** @type {any} */ g) => g.occasionYear ? String(g.occasionYear) : '',
  },
  {
    id: 'gift',
    header: 'Gift',
    width: 240,
    grow: true,
    sortable: true,
    value: (/** @type {any} */ g) => g.description,
    filter: { kind: 'text', value: (/** @type {any} */ g) => g.description },
    cell: (/** @type {any} */ g) =>
      html`${g.description}${
        g.people.length > 1
          ? html`<div class="small dim">with ${
            g.people.filter((/** @type {any} */ p) => p.id !== id).map(named).join(', ')
          }</div>`
          : null
      }`,
  },
  {
    id: 'plan',
    header: 'Plan',
    width: 200,
    sortable: true,
    value: (/** @type {any} */ g) => g.planTitle ?? '',
    filter: { kind: 'text', value: (/** @type {any} */ g) => g.planTitle ?? 'Direct' },
    cell: (/** @type {any} */ g) =>
      html`<span class="small">${
        g.planId
          ? html`<a href=${`/ui/gifts/plans/${g.planId}`}>${g.planTitle}</a>`
          : html`<span class="dim">Direct · ${g.occasionLabel}</span>`
      }</span>`,
  },
  {
    id: 'status',
    header: 'Status',
    width: 110,
    sortable: true,
    value: (/** @type {any} */ g) => statusRank(g.status),
    filter: { kind: 'choice', value: (/** @type {any} */ g) => g.status, choices: STATUS_CHOICES },
    cell: (/** @type {any} */ g) => html`<${StatusPill} status=${g.status} />`,
  },
  {
    id: 'cost',
    header: 'Cost',
    width: 110,
    num: true,
    sortable: true,
    value: (/** @type {any} */ g) => asNumber(g.cost),
    filter: { kind: 'amount', value: (/** @type {any} */ g) => g.cost },
    cell: (/** @type {any} */ g) => g.cost ? html`<${Amt} v=${g.cost} />` : '',
  },
];

function GiftList() {
  const [status, setStatus] = useState('');
  const res = useList('/gifts', { status: status || undefined });
  const rows = /** @type {any[]} */ (res.data);
  const open = (/** @type {any} */ g) =>
    openDialog(GiftDialog, { gift: g, fromRow: !!g }).then(res.reload);
  return html`
    <div class="toolbar"><${Chips} label="Show" value=${status} onChange=${setStatus}
      options=${[['', 'All'], ...STATUS]} /><span class="spacer"></span><button
      class="btn primary" onClick=${() =>
        open(null)}><${Icon} name="plus" /> Add Gift</button></div>
    ${res.error ? html`<${Failed} error=${res.error} />` : !rows ? html`<${Loading} />` : html`
      <div class="card" style=${{ padding: '4px 8px' }}>
        <${ListGrid} label="Gifts" name="gifts" rows=${rows} columns=${giftColumns(open)}
          rowKey=${(/** @type {any} */ g) => g.id}
          empty=${`No gifts${status ? ' with that status' : ''} yet`} />
      </div>
    `}
  `;
}

/** Whether a gift's row opens it: to change it, or to read what it holds beyond the row. @param {any} g */
const opens = (g) =>
  g.access.writable || g.notes || g.store || g.link || g.paid || g.cash || g.thankYou ||
  g.status === 'received' || g.documents?.length;

/**
 * Every gift the reader sees (S7.8), on the grid (S12.20, #932): who it is for (or from), its
 * plan, occasion, status and cost.
 * @param {(g: any) => void} open
 */
const giftColumns = (open) => [
  {
    id: 'for',
    header: 'For',
    width: 180,
    sortable: true,
    value: (/** @type {any} */ g) => g.people.map(named).join(', '),
    filter: { kind: 'text', value: (/** @type {any} */ g) => g.people.map(named).join(', ') },
    cell: (/** @type {any} */ g) =>
      html`<span style=${{ whiteSpace: 'nowrap' }}>${g.status === 'received' ? 'From ' : ''}${
        g
          .people.map(named).join(', ')
      }</span>`,
  },
  {
    id: 'plan',
    header: 'Plan',
    width: 200,
    sortable: true,
    value: (/** @type {any} */ g) => g.planTitle ?? '',
    filter: { kind: 'text', value: (/** @type {any} */ g) => g.planTitle ?? 'Direct' },
    cell: (/** @type {any} */ g) =>
      html`<span class="small">${
        g.planId
          ? html`<a href=${`/ui/gifts/plans/${g.planId}`}>${g.planTitle}</a>`
          : html`<span class="dim"><i>Direct</i></span>`
      }</span>`,
  },
  {
    id: 'occasion',
    header: 'Occasion',
    width: 160,
    sortable: true,
    value: (/** @type {any} */ g) =>
      `${g.occasionLabel}${g.occasionYear ? ` ${g.occasionYear}` : ''}`,
    filter: { kind: 'text', value: (/** @type {any} */ g) => g.occasionLabel },
    cell: (/** @type {any} */ g) =>
      html`<span class="small" style=${{ whiteSpace: 'nowrap' }}>${g.occasionLabel}${
        g
            .occasionYear
          ? ` ${g.occasionYear}`
          : ''
      }</span>`,
  },
  {
    id: 'gift',
    header: 'Gift',
    width: 220,
    grow: true,
    sortable: true,
    value: (/** @type {any} */ g) => g.description,
    filter: { kind: 'text', value: (/** @type {any} */ g) => g.description },
    cell: (/** @type {any} */ g) =>
      html`${g.description}${
        g.status === 'received' && g.thankYou
          ? html`${' '}<span class="small dim">· thanked</span>`
          : null
      }`,
  },
  {
    id: 'status',
    header: 'Status',
    width: 110,
    sortable: true,
    value: (/** @type {any} */ g) => statusRank(g.status),
    cell: (/** @type {any} */ g) => html`<${StatusPill} status=${g.status} />`,
  },
  {
    id: 'cost',
    header: 'Cost',
    width: 110,
    num: true,
    sortable: true,
    value: (/** @type {any} */ g) => asNumber(g.cost),
    filter: { kind: 'amount', value: (/** @type {any} */ g) => g.cost },
    cell: (/** @type {any} */ g) =>
      g.cost ? html`<${Amt} v=${g.cost} />` : html`<span class="dim">—</span>`,
  },
  rowActions(
    1,
    (/** @type {any} */ g) =>
      opens(g) ? [editTool(g.description, !g.access.writable, () => open(g))] : [],
  ),
];

/** A row of an amount against its budget: a bar when there is a budget. */
/** @param {{ name: any, spent: any, budget?: any }} p */
function Against({ name, spent, budget }) {
  const share = budget ? Math.min(100, (num(spent) / Math.max(num(budget), 0.01)) * 100) : 0;
  return html`
    <div class="list-item">
      <div class="grow">${name}${budget
        ? html`<div class="bar" style=${{ marginTop: '6px' }}><i style=${{
          width: `${share}%`,
        }}></i></div>`
        : null}</div>
      <div class="num small"><b><${Amt} v=${spent} cents=${false} /></b>${budget
        ? html`<div class="dim">of <${Amt} v=${budget} cents=${false} /></div>`
        : null}</div>
    </div>
  `;
}

function Spending() {
  const fmt = useFormats();
  const now = fmt.thisYear();
  const [year, setYear] = useState(String(now));
  const res = useApi('/gifts/spending', { year });
  const v = /** @type {any} */ (res.data);
  if (res.error) return html`<${Failed} error=${res.error} />`;
  if (!v) return html`<${Loading} />`;
  const most = Math.max(1, ...v.byYear.map((/** @type {any} */ y) => num(y.amount)));
  return html`
    <div class="toolbar">
      <${Chips} label="Year" value=${year} onChange=${setYear}
        options=${[now - 2, now - 1, now].map((y) => [String(y), String(y)])} />
    </div>
    ${v.flagged.map((/** @type {any} */ f) =>
      html`<${Attention} icon=${html`<${Icon} name="alert" />`}>${named(f.person)}: <${Amt}
        v=${f.given} cents=${false} /> given in ${v.year}, above the <${Amt} v=${f.exclusion}
        cents=${false} /> exclusion · Form 709</${Attention}>`
    )}
    <div class="grid g-main mt">
      <div class="grid" style=${{ alignContent: 'start' }}>
        <div class="card"><h3>By Plan, ${v.year}</h3>${v.byPlan.length
          ? v.byPlan.map((/** @type {any} */ p) =>
            html`<${Against} name=${html`<a href=${`/ui/gifts/plans/${p.planId}`}>${p.title}</a>`} spent=${p.spent} budget=${p.budget} />`
          )
          : html`<${Empty}>No gift plans yet</${Empty}>`}</div>
        <div class="card"><h3>By Person, ${v.year}</h3>${v.byPerson.length
          ? v.byPerson.map((/** @type {any} */ p) =>
            html`<${Against} name=${named(p.person)} spent=${p.spent} />`
          )
          : html`<${Empty}>No people yet</${Empty}>`}</div>
      </div>
      <div class="grid" style=${{ alignContent: 'start' }}>
        <div class="card"><h3>By Occasion, ${v.year}</h3>${v.byOccasion.length
          ? v.byOccasion.map((/** @type {any} */ o) =>
            html`
              <div
                class="list-item"><span class="grow">${o.label}</span><${Amt} v=${o
                  .amount} cents=${false} /></div>
            `
          )
          : html`<${Empty}>Nothing bought or given yet</${Empty}>`}</div>
        <div class="card"><h3>By Year</h3>${v.byYear.map((/** @type {any} */ y) =>
          html`
            <div
              class="list-item"><span class="small" style=${{ width: '48px' }}>${y
                .label}</span><div class="grow"><div class="bar"><i style=${{
                width: `${(num(y.amount) / most) * 100}%`,
                background: 'var(--hue-giving)',
              }}></i></div></div><span class="num small" style=${{ width: '72px' }}><${Amt}
                v=${y.amount} cents=${false} /></span></div>
          `
        )}</div>
      </div>
    </div>
  `;
}
