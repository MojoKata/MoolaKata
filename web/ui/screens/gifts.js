// Gifts (requirements S7.7, S7.8, S12.2.8): Upcoming occasions, the gift Plans the reader gives
// in (then Past plans), People, Gifts from idea to given (and received), and Spending; a plan's
// page and a person's page.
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
import { num } from '../kit/dec.js';
import { whyRead } from '../app/draft.js';
import { Action, Attention, RowTool, StatePill } from '../kit/state.js';
import {
  GiftDialog,
  giverNames,
  named,
  PersonDialog,
  personOf,
  PlanDialog,
  STATUS,
  StatusPill,
  useChoices,
  within,
} from './gift-dialogs.js';

export { asFields, DAY, STATUS } from './gift-dialogs.js';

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
                  : 'no budget'}</div><button class="btn sm mt" onClick=${() =>
                  add(u)} aria-label=${`Add a gift to ${u.title}`}>Add Gift</button></div>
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
  /** @param {any[]} list @param {string} next @param {string} caption */
  const table = (list, next, caption) =>
    html`
      <div class="table-wrap">
        <table class="t">
          <caption class="sr-only">${caption}</caption>
          <thead>
            <tr>
              <th>Plan</th>
              <th>Receivers</th>
              <th>Givers</th>
              <th>${next}</th>
              <th class="num">Spent ${fmt.thisYear()}</th>
              <th></th>
            </tr>
          </thead>
          <tbody>${list.map((x) =>
            html`
              <tr>
                <td><a href=${`/ui/gifts/plans/${x.id}`}><b>${x.title}</b></a><div
                  class="small dim">${x.occasion === 'holiday' ? 'Holiday' : x
                    .occasionLabel}</div></td>
                <td class="small">
                  <${ReceiverNames} plan=${x} persons=${persons.byId} />
                </td>
                <td class="small">${giverNames(x, who).join(', ')}</td>
                <td class="small" style=${{ whiteSpace: 'nowrap' }}>${x.next
                  ? html`${date(x.next.date)}<div class="dim">${inDays(x.next.days)}</div>`
                  : html`<span class="dim">—</span>`}</td>
                <td class="num">
                  <${Amt} v=${x.spent} cents=${false} />
                  <div class="small dim">${x
                      .budget
                    ? html`of <${Amt} v=${x.budget} cents=${false} />`
                    : 'no budget'}</div>
                </td>
                <td class="tool">
                  <${RowTool} name=${x.title} onClick=${() => edit(x)} />
                </td>
              </tr>
            `
          )}</tbody>
        </table>
      </div>
    `;
  return html`
    <div class="card" style=${{ padding: '4px 8px' }}>
      <h3 style=${{ padding: '8px 8px 0' }}>Plans<span class="spacer"></span><button class="btn sm"
        onClick=${() => edit(null)}><${Icon} name="plus" /> New Gift Plan</button></h3>
      ${now.length ? table(now, 'Next', 'Plans') : html`<${Empty}>No gift plans yet</${Empty}>`}
    </div>
    ${past.length
      ? html`
        <div class="card mt" style=${{ padding: '4px 8px' }}>
          <h3 style=${{ padding: '8px 8px 0' }} data-help="past-plans">Past Plans</h3>
          ${table(past, 'Next', 'Past plans')}
        </div>
      `
      : null}
  `;
}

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
        ? html`${
          x.readers.map((/** @type {string} */ r) =>
            html`<div class="list-item"><span class="grow">${who.name(r)}</span></div>`
          )
        }<div class="list-item"><span class="grow small dim">Include receipts</span><${Switch}
          on=${x.includeReceipts} label="Include receipts" readonly=${true}
          onChange=${() => {}} /></div>`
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
        : yrs.length
        ? html`
          <table class="t">
            <caption class="sr-only">Spending per year</caption>
            <thead>
              <tr>
                <th>Year</th>
                <th class="num">Spent</th>
                <th class="num">Budget</th>
              </tr>
            </thead>
            <tbody>${yrs.map((y) =>
              html`
                <tr>
                  <td>${y.year}</td>
                  <td class="num">
                    <${Amt} v=${y.spent} cents=${false} />
                  </td>
                  <td class="num">${y.budget != null
                    ? html`<${Amt} v=${y.budget} cents=${false} />`
                    : html`<span class="dim">none</span>`}</td>
                </tr>
              `
            )}</tbody>
          </table>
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
        `
        : html`<${Empty}>Nothing spent yet</${Empty}>`}</div>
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
  return html`
    <div class="card" style=${{ padding: '4px 8px' }}>
      <h3 style=${{ padding: '8px 8px 0' }}>People<span class="spacer"></span><button class="btn sm"
        onClick=${add}><${Icon} name="plus" /> Add Person</button></h3>
      ${rows.length
        ? html`
          <div class="table-wrap">
            <table class="t">
              <caption class="sr-only">People</caption>
              <thead>
                <tr>
                  <th>Person</th>
                  <th>Birthday</th>
                  <th>Plans</th>
                  <th class="num">Spent ${year}</th>
                  <th>Last Gift</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>${rows.map((p) => {
                const theirs = mine.filter((x) => x.receivers.includes(p.id));
                const g = last(p.id);
                return html`
                  <tr>
                    <td
                      style=${{ whiteSpace: 'nowrap' }}><a href=${`/ui/gifts/people/${p.id}`}><b>${p
                        .name}</b></a>${p.private
                        ? html`${' '}<span class="pill">private</span>`
                        : null}<div class="small dim">${p.relation || ''}</div></td>
                    <td class="small" style=${{ whiteSpace: 'nowrap' }}>${p.birthMonth
                      ? date(
                        `${p.birthYear || 2000}-${String(p.birthMonth).padStart(2, '0')}-${
                          String(p.birthDay).padStart(2, '0')
                        }`,
                        { year: !!p.birthYear },
                      )
                      : html`<span class="dim">—</span>`}</td>
                    <td class="small">${theirs.length
                      ? theirs.map((x, i) =>
                        html`${
                          i ? html`<br />` : null
                        }<a href=${`/ui/gifts/plans/${x.id}`}>${x.title}</a>`
                      )
                      : html`<span class="dim">—</span>`}</td>
                    <td class="num">
                      <${Amt} v=${spent.get(p.id) || '0'} cents=${false} />
                    </td>
                    <td class="small dim">${g
                      ? `${g.description} · ${g.occasionLabel} ${g.occasionYear || ''}`
                      : '—'}</td>
                    <td class="tool">
                      <${RowTool} name=${p.name} read=${!p.access.writable} onClick=${() =>
                        edit(p)} />
                    </td>
                  </tr>
                `;
              })}</tbody>
            </table>
          </div>
        `
        : html`<${Empty}>No people yet</${Empty}>`}
    </div>
  `;
}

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
  const birthday = x.birthMonth
    ? `birthday ${
      date(
        `${x.birthYear || 2000}-${String(x.birthMonth).padStart(2, '0')}-${
          String(x.birthDay).padStart(2, '0')
        }`,
        { year: !!x.birthYear },
      )
    }`
    : '';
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
      ${given.length
        ? html`
          <div class="table-wrap">
            <table class="t">
              <caption class="sr-only">Given over the years</caption>
              <thead>
                <tr>
                  <th>Year</th>
                  <th>Gift</th>
                  <th>Plan</th>
                  <th>Status</th>
                  <th class="num">Cost</th>
                </tr>
              </thead>
              <tbody>${given.map((g) =>
                html`
                  <tr>
                    <td>${g.occasionYear}</td>
                    <td>${g.description}${g.people.length > 1
                      ? html`<div class="small dim">with ${
                        g.people.filter((/** @type {any} */ p) => p.id !== id).map(named).join(', ')
                      }</div>`
                      : null}</td>
                    <td class="small">${g.planId
                      ? html`<a href=${`/ui/gifts/plans/${g.planId}`}>${g.planTitle}</a>`
                      : html`<span class="dim">Direct · ${g.occasionLabel}</span>`}</td>
                    <td>
                      <${StatusPill} status=${g.status} />
                    </td>
                    <td class="num">${g.cost ? html`<${Amt} v=${g.cost} />` : null}</td>
                  </tr>
                `
              )}</tbody>
            </table>
          </div>
        `
        : html`<${Empty}>Nothing given yet</${Empty}>`}
    </div>
  `;
}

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
        open(null)}><${Icon} name="plus" /> Add a Gift</button></div>
    ${res.error ? html`<${Failed} error=${res.error} />` : !rows ? html`<${Loading} />` : rows
        .length
      ? html`
        <div class="card" style=${{ padding: '4px 8px' }}>
          <div class="table-wrap">
            <table class="t">
              <caption class="sr-only">Gifts</caption>
              <thead>
                <tr>
                  <th>For</th>
                  <th>Plan</th>
                  <th>Occasion</th>
                  <th>Gift</th>
                  <th>Status</th>
                  <th class="num">Cost</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>${rows.map((g) =>
                html`
                  <tr>
                    <td style=${{ whiteSpace: 'nowrap' }}>${g.status === 'received'
                      ? 'From '
                      : ''}${g.people.map(named).join(', ')}</td>
                    <td class="small">${g.planId
                      ? html`<a href=${`/ui/gifts/plans/${g.planId}`}>${g.planTitle}</a>`
                      : html`<span class="dim"><i>Direct</i></span>`}</td>
                    <td class="small" style=${{ whiteSpace: 'nowrap' }}>${g
                      .occasionLabel}${g.occasionYear ? ` ${g.occasionYear}` : ''}</td>
                    <td>${g.description}${g.status === 'received' && g.thankYou
                      ? html`${' '}<span class="small dim">· thanked</span>`
                      : null}</td>
                    <td>
                      <${StatusPill} status=${g.status} />
                    </td>
                    <td class="num">${g.cost
                      ? html`<${Amt} v=${g.cost} />`
                      : html`<span class="dim">—</span>`}</td>
                    <td class="tool">
                      ${g.access.writable || g.notes || g.store || g.link || g.paid || g.cash ||
                          g.thankYou || g.status === 'received' || g.documents?.length
                        ? html`
                          <${RowTool} name=${g.description}
                            read=${!g.access.writable} onClick=${() => open(g)} />
                        `
                        : null}
                    </td>
                  </tr>
                `
              )}</tbody>
            </table>
          </div>
        </div>
      `
      : html`<${Empty}>No gifts${status ? ' with that status' : ''} yet</${Empty}>`}
  `;
}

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
