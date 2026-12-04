// Gifts (requirements S7.7, S7.8, S12.2.8): Upcoming occasions, People, Gifts from idea to given
// (and received), and Spending by person, occasion and year.
import { useEffect, useState } from 'preact/hooks';
import { html } from '../app/html.js';
import { api } from '../api/client.js';
import { useApi, useList, useSubmit } from '../app/hooks.js';
import { date } from '../kit/format.js';
import { useFormats } from '../kit/formats.js';
import { useTitle } from '../components/frame.js';
import { useDialogGuide, useGuide } from '../components/help.js';
import { Amt } from '../kit/amount.js';
import { Chips, Empty, Failed, Loading, Tabs } from '../kit/bits.js';
import { openDialog } from '../kit/dialog.js';
import { Field, Input, ReadValue, Seg, Select } from '../kit/fields.js';
import { Reads } from '../components/reads.js';
import { Icon } from '../kit/icon.js';
import { ShareDialog } from '../components/share.js';
import { toast } from '../kit/toast.js';
import { ACCEPT, uploadAll } from '../components/receipt.js';
import { dec, num } from '../kit/dec.js';
import { READ_ONLY, Record as Rec, whyNot, whyRead } from '../app/draft.js';
import { birthYearDiffers } from '../app/warnings.js';
import { FIELDS } from '../api/fields.js';
import { DraftDialog, RecField, useDraft } from '../components/draft-form.js';
import { confirmAction } from '../kit/confirm.js';
import { Action, Attention, RowTool, StatePill } from '../kit/state.js';
import { TagInput } from '../kit/tags.js';

/** What an occasion's pill inside its reminder time means (S12.19.3). */
const LEAD_WHY = 'Closer than the reminder time on their gift plan.';

const TABS = /** @type {[string, string][]} */ ([
  ['upcoming', 'Upcoming'],
  ['people', 'People'],
  ['gifts', 'Gifts'],
  ['spending', 'Spending'],
]);
export const STATUS = /** @type {[string, string][]} */ ([
  ['idea', 'Idea'],
  ['planned', 'Planned'],
  ['bought', 'Bought'],
  ['given', 'Given'],
  ['received', 'Received'],
]);
const TONE = /** @type {Record<string, string>} */ ({
  idea: '',
  planned: 'info',
  bought: 'ok',
  given: 'ok',
  received: '',
});

/** @param {{ status: string }} p */
function StatusPill({ status }) {
  return html`<span class=${'pill ' + (TONE[status] || '')}>${
    STATUS.find(([k]) => k === status)?.[1]
  }</span>`;
}

/** @param {{ tab?: string }} p */
export default function Gifts({ tab }) {
  const current = TABS.some(([k]) => k === tab) ? /** @type {string} */ (tab) : 'upcoming';
  useTitle('Gifts');
  useGuide('gifts-' + current);
  return html`
    <${Tabs} tabs=${TABS} current=${current} base="/ui/gifts" />
    ${current === 'upcoming' ? html`<${Upcoming} />` : null}
    ${current === 'people' ? html`<${People} />` : null}
    ${current === 'gifts' ? html`<${GiftList} />` : null}
    ${current === 'spending' ? html`<${Spending} />` : null}
  `;
}

function Upcoming() {
  const res = useList('/gifts/upcoming');
  const rows = /** @type {any[]} */ (res.data);
  if (res.error) return html`<${Failed} error=${res.error} />`;
  if (!rows) return html`<${Loading} />`;
  const add = (/** @type {any} */ u) =>
    openDialog(GiftDialog, {
      start: u
        ? { people: [u.person.id], occasion: u.key, occasionYear: u.date.slice(0, 4) }
        : null,
    }).then(res.reload);
  const open = (/** @type {any} */ g) => openDialog(GiftDialog, { gift: g }).then(res.reload);
  return html`
    <div class="card"><h3>Next 60 Days<span class="spacer"></span><button class="btn sm"
      onClick=${() => add(null)}><${Icon} name="plus" /> Add a Gift</button></h3>
      ${rows.length
        ? rows.map((u) =>
          html`
            <div class="list-item" style=${{ alignItems: 'flex-start' }}>
              <div class="tile t-giving">
                <${Icon} name="gift" />
              </div>
              <div class="grow"><span class="row-name">${u.person.name} · ${u.label}${u.turns
                ? ` (${
                  u.label === 'Birthday'
                    ? `turns ${u.turns}`
                    : `${u.turns} year${u.turns === 1 ? '' : 's'}`
                })`
                : ''}</span>
                          <div class="row-more">${date(u.date)} · ${u.days === 0
                            ? 'today'
                            : `in ${u.days} day${u.days === 1 ? '' : 's'}`}${u.inLead
                            ? html`
                              ${' '}· <${StatePill} tone="warn"
                                why=${LEAD_WHY}>soon</${StatePill}>
                            `
                            : null}</div>
                          <div class="toolbar" style=${{
                            margin: '6px 0 0',
                            flexWrap: 'wrap',
                          }}>${u.gifts.length
                            ? u.gifts.map((/** @type {any} */ g) =>
                              html`
                                <button type="button" class="chip"
                                  onClick=${() => open(g)}>${g
                                    .description} <${StatusPill} status=${g.status} /></button>
                              `
                            )
                            : html`<span class="small dim">${u.missing}</span>`}</div></div>
              <div
                class="num small"><b><${Amt} v=${u.planned} /></b>${u.budget
                  ? html`<div class="dim">of <${Amt} v=${u.budget} cents=${false} /></div>`
                  : null}<button class="btn sm mt" onClick=${() =>
                  add(
                    u,
                  )} aria-label=${`Add a gift for ${u.person.name}'s ${u.label.toLowerCase()}`}>Add</button></div>
            </div>
          `
        )
        : html`<${Empty}>Nothing in the next 60 days</${Empty}>`}
    </div>
  `;
}

/**
 * The gift plans the caller sees, each with its person (S7.7): two lists, joined here by the
 * plan's `personId`, as each record comes from its own route. A person the caller can't see
 * is the plan's name for them, and no more (R3.14).
 * @param {string[]} [reloadOn]
 */
function usePlans(reloadOn = []) {
  const plans = useList('/gift-plans', {}, reloadOn);
  const persons = useList('/persons', {}, reloadOn);
  const byId = new Map(
    (/** @type {any[]} */ (persons.data) || []).map((x) => [x.id, x]),
  );
  const rows = plans.data && persons.data
    ? /** @type {any[]} */ (plans.data).map((plan) => ({
      plan,
      person: byId.get(plan.personId) ||
        { id: plan.personId, name: plan.personName, unseen: true },
    }))
    : null;
  return {
    rows,
    error: plans.error || persons.error,
    reload: () => {
      plans.reload();
      persons.reload();
    },
  };
}

function People() {
  const res = usePlans(['share']);
  const rows = res.rows;
  if (res.error) return html`<${Failed} error=${res.error} />`;
  if (!rows) return html`<${Loading} />`;
  const open = (/** @type {any} */ row) => openDialog(PersonDialog, { row }).then(res.reload);
  return html`
    <div class="card" style=${{ padding: '4px 8px' }}>
      <h3 style=${{ padding: '8px 8px 0' }}>People<span class="spacer"></span><button class="btn sm"
        onClick=${() => open(null)}><${Icon} name="plus" /> Add a Gift Plan</button></h3>
      ${rows.length
        ? html`
          <div class="table-wrap">
            <table class="t">
              <caption class="sr-only">People</caption>
              <thead>
                <tr>
                  <th>Person</th>
                  <th>Next</th>
                  <th class="num">Budget</th>
                  <th class="num">Spent This Year</th>
                  <th>Last Gift</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>${rows.map(({ plan: p, person }) =>
                html`
                  <tr>
                    <td style=${{ whiteSpace: 'nowrap' }}><b>${person.name}</b>${person.private
                      ? html`${' '}<span class="pill">private</span>`
                      : null}<div class="small dim">${[
                      person.relation,
                      p.access.mine ? null : `shared by ${p.ownerName}`,
                    ].filter(Boolean).join(' · ')}</div></td>
                    <td class="small">${p.next
                      ? html`${p.next.label} · ${
                        date(p.next.date)
                      }<div class="dim">in ${p.next.days} days</div>`
                      : html`<span class="dim">—</span>`}</td>
                    <td class="num">${p.giftBudget
                      ? html`<${Amt} v=${p.giftBudget} cents=${false} />`
                      : html`<span class="dim">—</span>`}</td>
                    <td class="num">
                      <${Amt} v=${p.spent} cents=${false} />
                    </td>
                    <td class="small dim">${p.lastGift || '—'}</td>
                    <td class="tool">
                      <${RowTool} name=${`the gift plan for ${person.name}`}
                        read=${!p.access.writable} onClick=${() => open({ plan: p, person })} />
                    </td>
                  </tr>
                `
              )}</tbody>
            </table>
          </div>
        `
        : html`<${Empty}>No people yet</${Empty}>`}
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
            <table
              class="t">
              <caption class="sr-only">Gifts</caption>
              <thead>
                <tr>
                  <th>For</th>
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
                      : ''}${g
                      .people.map(named).join(', ')}</td>
                    <td class="small" style=${{ whiteSpace: 'nowrap' }}>${g
                      .occasionLabel}${g.occasionYear ? ` ${g.occasionYear}` : ''}</td>
                    <td>${g.description}${g.status === 'received' && g.thankYou
                      ? html`${' '}<span class="small dim">· thanked</span>`
                      : null}</td>
                    <td>
                      <${StatusPill} status=${g.status} />
                    </td>
                    <td class="num">${g.cost ? html`<${Amt} v=${g.cost} />` : html`
                      <span
                        class="dim">—</span>
                    `}</td>
                    <td class="tool">
                      ${g.access.writable || g.notes || g.store || g.link || g.paid || g.cash ||
                          g.thankYou ||
                          g.documents?.length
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

/** A person by name, a deleted one as *Lisa (deleted)* (S7.8.6). */
const named = (/** @type {{ name: string, deleted?: boolean }} */ p) =>
  p.deleted ? `${p.name} (deleted)` : p.name;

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
    ${v.flagged.length
      ? v.flagged.map((/** @type {any} */ f) =>
        html`<${Attention} icon=${html`<${Icon} name="alert" />`}>${named(f.person)}: <${Amt}
          v=${f.given} cents=${false} /> given in ${v.year}, above the <${Amt} v=${f.exclusion}
          cents=${false} /> exclusion · Form 709</${Attention}>`
      )
      : null}
    <div class="grid g-main mt">
      <div class="card"><h3>By Person, ${v.year}</h3>${v.byPerson.length
        ? v.byPerson.map((/** @type {any} */ p) => {
          const share = p.budget ? Math.min(100, (num(p.spent) / num(p.budget)) * 100) : 0;
          return html`
            <div class="list-item">
              <div class="grow">${named(p.person)}${p.budget
                ? html`<div class="bar" style=${{ marginTop: '6px' }}><i style=${{
                  width: `${share}%`,
                }}></i></div>`
                : null}</div>
              <div class="num small"><b><${Amt} v=${p.spent} cents=${false} /></b>${p
                  .budget
                ? html`<div class="dim">of <${Amt} v=${p.budget} cents=${false} /></div>`
                : null}</div>
            </div>
          `;
        })
        : html`<${Empty}>No people yet</${Empty}>`}</div>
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

/** A person, as a gift plan's dialog edits them (S10.10.1). */
class PersonRec extends Rec {
  /** @override */
  static prefix = 'Persn';
  /** @override */
  static fields = FIELDS.PersonRecord;
  /** @override */
  static defaults = {
    name: '',
    sex: null,
    birthMonth: null,
    birthDay: null,
    birthYear: null,
    diedOn: null,
    private: false,
    differentPerson: false,
  };
}

/** A gift plan (S7.7): it goes with its person. */
class PlanRec extends Rec {
  /** @override */
  static prefix = 'GfPln';
  /** @override */
  static fields = FIELDS.PlanRecord;
  /** @override */
  static defaults = {
    giftBudget: null,
    birthdayBudget: null,
    weddingBudget: null,
    leadDays: 14,
    notes: null,
  };
  /** @override */
  static ownedBy = ['personId'];
}

/** A plan's occasion: a holiday, or an anniversary or other occasion on a day (S7.7.1). */
class OccasionRec extends Rec {
  /** @override */
  static prefix = 'Occsn';
  /** @override */
  static fields = FIELDS.OccasionRecord;
  /** @override */
  static defaults = { name: null, holiday: null, month: null, day: null, year: null, budget: null };
  /** @override */
  static ownedBy = ['giftPlanId'];
}

/** A day as typed, "2018-10-20" or "10-20" without the year, shown back the same way. */
export const DAY = {
  /** @param {string} s */
  read(s) {
    if (!s.trim()) return { value: { month: null, day: null, year: null } };
    const m = s.trim().match(/^(?:(\d{4})-)?(\d{1,2})-(\d{1,2})$/);
    if (!m) return { error: 'Type 2018-10-20, or 10-20 without the year.' };
    return { value: { year: m[1] ? Number(m[1]) : null, month: Number(m[2]), day: Number(m[3]) } };
  },
  /** @param {number | null} y @param {number | null} m @param {number | null} d */
  show: (y, m, d) =>
    m ? `${y ? y + '-' : ''}${String(m).padStart(2, '0')}-${String(d).padStart(2, '0')}` : '',
};

/** @param {string} prefix */
export const asFields = (/** @type {any} */ v, /** @type {string} */ prefix) =>
  Object.fromEntries(
    Object.entries(v).map(([k, x]) => [prefix + k[0].toUpperCase() + k.slice(1), x]),
  );

/**
 * A gift plan and its person (S7.7, S10.10), two records edited in one draft: `row` is the
 * plan as `/gift-plans` reads it and its person as `/persons` does, or none for a new one.
 * @param {{ close: (v?: any) => void, row: { plan: any, person: any } | null }} p
 */
function PersonDialog({ close, row }) {
  const planRow = row?.plan;
  const p = row?.person;
  // A person the caller can't see: the plan names them, and shows no more of them (R3.14).
  const unseen = !!p?.unseen;
  useDialogGuide('dialog-person');
  const hols = useList('/holidays');
  const f = useDraft(async (draft) => {
    if (!p) {
      const who = draft.add(PersonRec);
      draft.add(PlanRec, { personId: who.id });
      return;
    }
    const [x, who] = await Promise.all([
      api.get(`/gift-plans/${planRow.id}`),
      unseen ? null : api.get(`/persons/${p.id}`),
    ]);
    if (who) {
      draft.load(PersonRec, {
        id: who.id,
        version: who.version,
        access: who.access,
        ...Object.fromEntries(Object.keys(PersonRec.defaults).map((k) => [k, who[k] ?? null])),
        private: who.private,
        differentPerson: false,
      });
    }
    draft.load(PlanRec, {
      id: x.id,
      version: x.version,
      access: x.access,
      personId: x.personId,
      giftBudget: x.giftBudget,
      birthdayBudget: x.birthdayBudget,
      weddingBudget: x.weddingBudget,
      leadDays: x.leadDays,
      notes: x.notes,
    });
    for (const o of x.occasions) draft.load(OccasionRec, { ...o, giftPlanId: x.id });
  }, [planRow?.id]);
  const draft = f.draft;
  const who = /** @type {PersonRec | undefined} */ (
    draft?.records.find((r) => r instanceof PersonRec)
  );
  const plan = /** @type {PlanRec | undefined} */ (
    draft?.records.find((r) => r instanceof PlanRec)
  );
  const occasions = /** @type {OccasionRec[]} */ (
    (draft?.records || []).filter((r) => r instanceof OccasionRec)
  );
  const dated = occasions.filter((o) => !o.removed && o.get('kind') !== 'holiday');
  // A plan budgeted per occasion: each holiday it gives for has a budget of its own (S7.7.1).
  const chosen = occasions.filter((o) => !o.removed && o.get('kind') === 'holiday');
  const holidayLabel = (/** @type {string} */ key) =>
    (/** @type {any[]} */ (hols.data) || []).find((h) => h.key === key)?.label || key;
  const canWrite = !planRow || planRow.access.writable;
  const ownPerson = !p || (!unseen && p.access.writable);
  // One person, once (S10.10.3): a name already here shows that person instead.
  const [clash, setClash] = useState(/** @type {any} */ (null));
  const [using, setUsing] = useState(false);
  useEffect(() => {
    if (!who || who.state !== 'new' || !who.error('name')) return;
    api.get('/persons/clash', { name: who.get('name'), birthYear: who.get('birthYear') ?? '' })
      .then(setClash, () => {});
  }, [who?.error('name')]);
  /** The plan for someone already here: the new person goes. */
  const use = () => {
    if (!who || !plan || !draft) return;
    plan.set('personId', clash.id);
    draft.remove(who);
    setUsing(true);
  };
  /** Typing the name again: the one already here was for the name before. Once used, the
   * person reads, so the name can't be typed again. */
  const unuse = () => setClash(null);
  const holiday = (/** @type {string} */ key) =>
    occasions.find((o) => o.get('kind') === 'holiday' && o.get('holiday') === key);
  const toggle = (/** @type {string} */ key) => {
    if (!draft || !plan) return;
    const o = holiday(key);
    if (!o) draft.add(OccasionRec, { giftPlanId: plan.id, kind: 'holiday', holiday: key });
    else if (o.removed) draft.unremove(o);
    else draft.remove(o);
  };
  const join = useSubmit(async (/** @type {any} */ r) => {
    await api.post(`/persons/${p.id}/join`, { userId: r.id });
    toast(`${r.name} on ${r.server} is ${p.name} here`);
    close(true);
  });
  const ask = useSubmit(async () => {
    await api.post(`/persons/${clash.id}/ask-to-share`);
    toast(`Asked ${clash.createdBy || 'an admin'} to share ${clash.name}`);
    close();
  });
  const rels = useApi(p && !unseen ? `/persons/${p.id}/relations` : null, {});
  const relations = /** @type {any[]} */ ((/** @type {any} */ (rels.data))?.items || []);
  const birthday = who
    ? who.typed('birthday') ??
      DAY.show(who.get('birthYear'), who.get('birthMonth'), who.get('birthDay'))
    : '';
  const deleting = (plan?.removed && !using) ? (who?.removed ? 'person' : 'plan') : '';
  return html`
    <${DraftDialog} f=${f} wide close=${close} what="This gift plan"
      title=${p ? `Gift plan for ${p.name}` : 'New Gift Plan'}
      done=${deleting === 'person'
        ? `${p?.name} deleted`
        : deleting
        ? 'Gift plan deleted'
        : p
        ? 'Saved'
        : `${who?.get('name') || 'They'} added`}
      saveWhy=${canWrite ? null : READ_ONLY}
      extra=${({ save }) => {
        /** Delete the plan, or the person with it (S7.8.6): asked first, then saved. */
        const drop = async (/** @type {string} */ what) => {
          if (!draft) return;
          const sure = await confirmAction({
            title: what === 'person' ? `Delete ${p.name} for everyone?` : 'Delete the plan?',
          });
          if (!sure) return;
          const r = /** @type {any} */ (what === 'person' ? who : plan);
          draft.remove(r);
          const out = await save.run().catch(() => null);
          if (out?.status !== 'asks' && out?.status !== 'saved') draft.unremove(r);
        };
        return html`${
          planRow
            ? html`<${Action} why=${whyNot(planRow, 'shareable')} onClick=${() =>
              openDialog(ShareDialog, {
                kind: 'gift-plan',
                id: planRow.id,
                name: `Gift plan for ${p.name}`,
              })}><${Icon} name="share" /> Share</${Action}>`
            : null
        }${
          planRow
            ? html`
              <${Action} class="btn danger" why=${whyNot(planRow, 'deletable')}
                disabled=${save.busy} onClick=${() => drop('plan')}>Delete Plan</${Action}>
            `
            : null
        }${
          p && !p.userId && !unseen
            ? html`
              <${Action} class="btn danger" why=${whyNot(p, 'deletable')} disabled=${save.busy}
                onClick=${() => drop('person')}>Delete Person</${Action}>
            `
            : null
        }<span class="spacer"></span>`;
      }}>
      ${(p?.sameAs || []).map((/** @type {any} */ r) =>
        html`
          <div key=${r.id} style=${{ marginBottom: '12px' }}>
            <${Attention} tone="info"
              icon=${html`<${Icon} name="link" />`} actions=${html`
                <button type="button" class="btn sm"
                  disabled=${join.busy} onClick=${() =>
                    join.run(r).catch(() => {})}>Join Them</button>
              `}>${r.name} on ${r.server} may be${' '}
                    ${p.name}</${Attention}></div>
        `
      )}
      ${plan && (who || unseen)
        ? html`
          <${Reads} why=${canWrite ? false : READ_ONLY} row=${row ? PLAN_ROW : []}>
            ${who
              ? html`
                <${Reads} row=${row ? PLAN_ROW : []} why=${!canWrite
                  ? READ_ONLY
                  : !ownPerson
                  ? 'Only its owner changes the person'
                  : using
                  ? 'Already here: change their details once this plan is saved'
                  : false}>
                  <div class="card" style=${{
                    margin: '0 0 12px',
                    padding: '10px 12px',
                    minWidth: 0,
                  }} data-help="the-person">
                    <div class="small dim">The person${p?.private
                      ? ' (private: listed only for those it is shared with)'
                      : ''}</div>
                    <div class="row">
                      <${RecField} rec=${who} name="name" label="Name" onEdit=${unuse} />
                      <${RecField} rec=${who} name="sex" label="Sex" options=${[
                        ['', 'Choose…'],
                        ['female', 'Female'],
                        ['male', 'Male'],
                      ]} />
                      <${Field} label="Birthday" error=${who.error('birthday') ||
                        who.error('birthDay') || who.error('birthMonth') || who.error('birthYear')}
                        hint=${birthYearDiffers(clash, using, who.get('differentPerson'))
                          ? 'A birth year that differs from theirs.'
                          : null}>
                                  <${Input} value=${birthday} placeholder="YYYY-MM-DD" onInput=${(
                                    /** @type {string} */ v,
                                  ) =>
                                    who.inputAs(
                                      'birthday',
                                      v,
                                      (t) => {
                                        const r = DAY.read(t);
                                        return 'error' in r
                                          ? r
                                          : { value: asFields(r.value, 'birth') };
                                      },
                                    )} />
                                </${Field}>
                              </div>
                              <div class="row">
                                <${RecField} rec=${who} name="diedOn" label="Died on" id="died-on" type="date" />
                                ${!p || p.canMakePrivate
                                  ? html`
                                    <${RecField} rec=${who} name="private" label="Private" />
                                  `
                                  : null}
                              </div>
                              <div class="small">${p?.relation
                                ? html`<b>${
                                  p.relation[0].toUpperCase() + p.relation.slice(1)
                                }</b> to you, worked
                  out from relationships.`
                                : 'How they’re related to you is worked out from relationships.'}</div>
                              ${relations.length
                                ? html`
                                  <div class="small dim" data-help="their-relationships"
                                    style=${{
                                      marginTop: '6px',
                                    }}>${p.name.split(' ')[0]}'s family and friends: ${relations
                                      .map((
                                        /** @type {any} */ r,
                                      ) => `${r.name} (${r.label || r.word})`).join(', ')}</div>
                                `
                                : null}
                            </div></${Reads}>
              `
              : html`
                <div class="card" style=${{ margin: '0 0 12px', padding: '10px 12px', minWidth: 0 }}
                  data-help="the-person">
                  <div class="small dim">The person</div>
                  <${ReadValue} aria-label="Name" text=${p?.name} />
                </div>
              `}
            ${clash && !using
              ? html`
                <div class="notice" role="status">
                  <${Icon} name="info" />
                  <div><b>${clash.name} is already here</b>${clash.visible
                    ? html`. <button type="button" class="btn sm" onClick=${use}>Use ${clash.name}</button>`
                    : html`
                      ${''}, kept private by ${clash.createdBy || 'someone'}. <button type="button"
                        class="btn sm" disabled=${ask.busy} onClick=${() =>
                          ask.run().catch(() => {})}>Ask to Share</button>
                    `} <button type="button" class="btn sm" onClick=${() =>
                    who?.set('differentPerson', true)}>A Different Person</button></div>
                </div>
              `
              : using
              ? html`
                <div class="notice">
                  <${Icon} name="info" />
                  <div>A gift plan for ${who?.get('name')}, who is already here.</div>
                </div>
              `
              : null}
            <div class="row">
              <${RecField} rec=${plan} name="giftBudget" label="Yearly gift budget" id="gift-budget"
                placeholder="none" />
              <${RecField} rec=${plan} name="birthdayBudget" label="Birthday budget"
                id="birthday-budget" placeholder="none" />
              <${RecField} rec=${plan} name="weddingBudget" label="Wedding anniversary budget"
                id="wedding-budget" placeholder="none" />
            </div>
            <div class="field" data-help="holidays" id="x-holidays"><label>Holidays</label>
              ${canWrite
                ? html`<div class="chips" style=${{ flexWrap: 'wrap' }}>${
                  (/** @type {any[]} */ (hols.data) || []).map((h) => {
                    const on = !!holiday(h.key) && !holiday(h.key)?.removed;
                    return html`
                      <button type="button" class=${'chip' + (on ? ' on' : '')}
                        aria-pressed=${on ? 'true' : 'false'} onClick=${() => toggle(h.key)}>${h
                          .label}</button>
                    `;
                  })
                }</div>`
                : html`<${ReadValue} aria-label="Holidays" text=${
                  (/** @type {any[]} */ (hols.data) || []).filter((h) =>
                    holiday(h.key) && !holiday(h.key)?.removed
                  ).map((h) => h.label).join(', ') || '—'
                } />`}</div>
            ${chosen.length
              ? html`
                <div class="row" style=${{ flexWrap: 'wrap' }}>${chosen.map((o) => {
                  const label = `${holidayLabel(o.get('holiday'))} budget`;
                  return html`
                    <${Field} key=${o.key} label=${label} help="holiday-budget"
                      id=${'holiday-budget-' + o.get('holiday')} error=${o.error('budget')}>
                      <${RecField} rec=${o} name="budget" bare label=${label}
                        placeholder="none" />
                      </${Field}>
                  `;
                })}</div>
              `
              : null}
            <div class="toolbar"><b class="small" data-help="dates">Anniversaries and other
                dates</b><span class="spacer"></span><${Action} class="btn sm"
                why=${canWrite ? null : READ_ONLY} onClick=${() =>
                  draft?.add(OccasionRec, { giftPlanId: plan.id, kind: 'anniversary' })}><${Icon}
                name="plus" /> Add a Date</${Action}></div>
            ${dated.map((o, i) =>
              html`
                <div class="row" key=${o.key}>
                  <${Field} label="What" help="dates" id=${'date-kind-' + i}>
                    <${RecField} rec=${o} name="kind" bare label="What" options=${[
                      ['anniversary', 'Anniversary'],
                      ['custom', 'Other occasion'],
                    ]} />
                    </${Field}>
                    <${Field} label="Called" help="dates" id=${'date-name-' + i}
                      error=${o.error('name')}>
                      <${RecField} rec=${o} name="name" bare label="Called" />
                      </${Field}>
                      <${Field} label="On" help="dates" id=${'date-on-' + i}
                        error=${o.error('on') || o.error('month') || o.error('day')}>
                        <${Input} value=${o.typed('on') ??
                          DAY.show(o.get('year'), o.get('month'), o.get('day'))}
                          placeholder="YYYY-MM-DD" aria-label="On"
                          onInput=${(/** @type {string} */ v) => o.inputAs('on', v, DAY.read)} />
                        </${Field}>
                        <${Field} label="Budget" help="dates" id=${'date-budget-' + i}
                          error=${o.error('budget')}>
                          <${RecField} rec=${o} name="budget" bare label="Budget" />
                          </${Field}>
                          <${Action} class="icon-btn" aria-label="Remove the date"
                            why=${canWrite ? null : READ_ONLY} onClick=${() => draft?.remove(o)}>
                            <${Icon} name="x" />
                            </${Action}>
                            </div>
              `
            )}
            <${RecField} rec=${plan} name="leadDays" label="Remind me" id="lead-days" options=${[
              ['7', '7 days before'],
              ['14', '14 days before'],
              ['30', '30 days before'],
            ]} />
            <${RecField} rec=${plan} name="notes" label="Notes" rows=${3} />
          </${Reads}>
        `
        : null}
      ${p ? html`<${History} p=${p} />` : null}
    </${DraftDialog}>
  `;
}

/** What was given a person in past years, so it isn't given twice. */
/** @param {{ p: any }} p */
function History({ p }) {
  const res = useList('/gifts', { person: p.id, status: 'given' });
  const rows = /** @type {any[]} */ (res.data) || [];
  if (!rows.length) return null;
  return html`<h4 style=${{ margin: '14px 0 8px' }} data-help="given-before">Given Before</h4>
    ${
    rows.map((g) =>
      html`<div class="list-item"><span class="grow">${g.description}<span class="small dim"
        >${' '}· ${g.occasionLabel} ${g.occasionYear || ''}</span></span>${
        g.cost ? html`<${Amt} v=${g.cost} />` : null
      }</div>`
    )
  }`;
}

/** A gift (S7.8), as its dialog's draft edits it, its receipts kept with it. */
class GiftRec extends Rec {
  /** @override */
  static prefix = 'Gift';
  /** @override */
  static fields = FIELDS.GiftRecord;
  /** @override */
  static defaults = {
    occasion: null,
    occasionYear: null,
    status: 'idea',
    cost: null,
    transactionId: null,
    store: null,
    link: null,
    notes: null,
    cash: false,
    thankYou: false,
    receiptIds: [],
  };
  /** @override */
  static rules = {
    // A thank-you is for a gift received.
    thankYou: {
      when: (/** @type {GiftRec} */ r) => r.get('status') === 'received',
      otherwise: false,
    },
  };
}

/** What a gift plan's row shows: read from it, the dialog leaves them out (S12.18.6.5). */
const PLAN_ROW = ['name', 'giftBudget', 'private'];
/** What a gift's row shows. */
const GIFT_ROW = ['description', 'status', 'cost', 'people', 'occasion'];

/** @param {{ close: (v?: any) => void, gift?: any, start?: any, fromRow?: boolean }} p */
function GiftDialog({ close, gift, start, fromRow }) {
  const fmt = useFormats();
  useDialogGuide('dialog-gift');
  const people = usePlans();
  const buys = useList('/gifts/purchases');
  const f = useDraft((draft) => {
    if (gift) {
      draft.load(GiftRec, {
        ...gift,
        people: gift.people.map((/** @type {any} */ p) => p.id),
        transactionId: gift.paid?.transactionId ?? null,
        receiptIds: gift.documents.map((/** @type {any} */ d) => d.id),
      });
      return;
    }
    draft.add(GiftRec, {
      description: '',
      people: start?.people || [],
      occasion: start?.occasion || null,
      occasionYear: start?.occasionYear || null,
      status: start ? 'planned' : 'idea',
    });
  }, [gift?.id]);
  const rec = /** @type {GiftRec | undefined} */ (f.draft?.records[0]);
  // Each person with a plan, with their plan's occasions.
  const list = (people.rows || []).map(({ plan, person }) => ({
    ...person,
    occasions: plan.occasions,
  }));
  // The people to choose from, and those the gift already names whom no plan here is for,
  // named by the gift whether or not the caller sees them (R3.14).
  const choices = [
    ...list.map((p) => ({ key: p.id, label: p.name })),
    ...(gift?.people || []).filter((/** @type {any} */ p) => !list.some((x) => x.id === p.id))
      .map((/** @type {any} */ p) => ({ key: p.id, label: named(p) })),
  ];
  const canWrite = !gift || gift.access.writable;
  const year = fmt.thisYear();
  const who = /** @type {string[]} */ (rec?.get('people') || []);
  // The occasions of the chosen people, this year and next.
  const chosen = list.filter((p) => who.includes(p.id));
  /** @type {[string, string][]} */
  const occasions = [['', 'No date (an idea)']];
  for (const y of [year, year + 1]) {
    const keys = new Map();
    for (const p of chosen) {
      if (p.birthMonth) keys.set('birthday', 'Birthday');
      if (p.wedding) keys.set('wedding', 'Wedding anniversary');
      for (const o of p.occasions) {
        keys.set(o.kind === 'holiday' ? `holiday:${o.holiday}` : `occasion:${o.id}`, o.label);
      }
    }
    for (const [k, l] of keys) occasions.push([`${k}|${y}`, `${l} ${y}`]);
  }
  const occasion = rec?.get('occasion') ? `${rec.get('occasion')}|${rec.get('occasionYear')}` : '';
  if (occasion && !occasions.some(([k]) => k === occasion)) {
    occasions.push([occasion, `${gift?.occasionLabel || 'Occasion'} ${rec?.get('occasionYear')}`]);
  }
  const [busy, setBusy] = useState(false);
  const ids = /** @type {string[]} */ (rec?.get('receiptIds') || []);
  const send = async (/** @type {FileList} */ files) => {
    setBusy(true);
    try {
      const made = await uploadAll(files);
      rec?.set('receiptIds', [...ids, ...made.map((r) => r.id)]);
    } finally {
      setBusy(false);
    }
  };
  const received = rec?.get('status') === 'received';
  // Read from its row, what the row shows is left out (S12.18.6.5).
  const onRow = !!fromRow && !canWrite;
  return html`
    <${DraftDialog} f=${f} close=${close} what="This gift" saveWhy=${canWrite ? null : READ_ONLY}
      title=${gift ? gift.description : 'Add a Gift'}
      done=${rec?.removed ? 'Gift deleted' : 'Gift saved'}
      extra=${({ save }) =>
        gift
          ? html`
            <${Action} class="btn danger" why=${whyRead(gift)} disabled=${save.busy}
              onClick=${async () => {
                if (!rec || !f.draft) return;
                if (!(await confirmAction({ title: 'Delete This Gift?' }))) return;
                f.draft.remove(rec);
                const r = await save.run().catch(() => null);
                if (r?.status !== 'saved') f.draft.unremove(rec);
              }}>Delete</${Action}><span class="spacer"></span>
          `
          : null}>
      ${rec
        ? html`
          <${Reads} why=${!canWrite} row=${fromRow ? GIFT_ROW : []}>
            ${onRow
              ? null
              : html`<div class="field" data-help="status" id="x-status"><label>Status</label>
              <${Seg} label="Status" value=${rec.get('status')} onChange=${(
                /** @type {string} */ v,
              ) => rec.set('status', v)} options=${STATUS} /></div>`}
            ${onRow ? null : html`
              <${Field} label=${received ? 'From' : 'For'} id="people" error=${rec.error('people')}>
                <${TagInput} value=${who} items=${choices}
                  onChange=${(/** @type {string[]} */ keys) => rec.set('people', keys)}
                  noun=${['person', 'people']} readonly=${!canWrite} />
                </${Field}>
            `}
            ${onRow ? null : html`
              <${Field} label="Occasion" error=${rec.error('occasionYear')}>
                <${Select} value=${occasion} onChange=${(/** @type {string} */ v) => {
                  const [occ, y] = v ? v.split('|') : [null, null];
                  rec.set('occasion', occ);
                  rec.set('occasionYear', y ? Number(y) : null);
                }} options=${occasions} />
                </${Field}>
            `}
            <${RecField} rec=${rec} name="description" label="Description" />
            ${received
              ? html`<${RecField} rec=${rec} name="thankYou" label="Thank-you sent" />`
              : html`
                <div class="row">
                  <${RecField} rec=${rec} name="cost" label="Cost" />
                  <${Field} label="Paid with" id="paid-with" error=${rec.error('transactionId')}>
                    <${Select} value=${rec.get('transactionId') || ''} onChange=${(
                      /** @type {string} */ x,
                    ) => {
                      const t = (/** @type {any[]} */ (buys.data) || []).find((b) =>
                        b.transactionId === x
                      );
                      rec.set('transactionId', x || null);
                      if (rec.get('cost') == null && t) {
                        rec.set('cost', dec(t.amount).neg(), 'transactionId');
                      }
                    }} options=${[
                      ['', 'Typed, or not bought yet'],
                      ...(gift?.paid &&
                          !(/** @type {any[]} */ (buys.data) || []).some((b) =>
                            b.transactionId === gift.paid.transactionId
                          )
                        ? [[
                          gift.paid.transactionId,
                          `${gift.paid.payee || 'Purchase'} · ${date(gift.paid.date)}`,
                        ]]
                        : []),
                      ...(/** @type {any[]} */ (buys.data) || []).map((b) => [
                        b.transactionId,
                        `${b.payee || 'Purchase'} · ${date(b.date)} · ${b.accountName} ${b.amount}`,
                      ]),
                    ]} />
                    </${Field}>
                    </div>
                    <${RecField} rec=${rec} name="cash" label="Given in money" />
                    <div class="row">
                      <${RecField} rec=${rec} name="store" label="Where bought" id="store" />
                      <${RecField} rec=${rec} name="link" label="Link" kind="url"
                        placeholder="ex: https://example.com/item" />
                    </div>
              `}
            <${RecField} rec=${rec} name="notes" label="Notes" rows=${2} />
          </${Reads}>
          ${gift && !canWrite
            ? html`
              <div class="toolbar">
                <${Action} class="btn sm" why=${READ_ONLY}><${Icon}
                            name="clip" /> Attach a Receipt</${Action}></div>
            `
            : gift
            ? html`
              <div class="toolbar"><label class="btn sm" for="f-gift-files"><${Icon}
                name="clip" /> ${busy
                  ? 'Uploading…'
                  : `Attach a Receipt${ids.length ? ` (${ids.length})` : ''}`}</label><input
                  id="f-gift-files" class="sr-only" type="file" multiple accept=${ACCEPT}
                  data-help="receipts" onChange=${(/** @type {any} */ ev) => {
                    send(ev.currentTarget.files);
                    ev.currentTarget.value = '';
                  }} /></div>
            `
            : null}
        `
        : null}
    </${DraftDialog}>
  `;
}
