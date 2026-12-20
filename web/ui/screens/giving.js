// Giving (requirements S7.9, S12.2.9): the year's target and progress, donations,
// organisations, and the donor-advised fund.
import { useState } from 'preact/hooks';
import { html } from '../app/html.js';
import { useApi, useList } from '../app/hooks.js';
import { date, money, quantity } from '../kit/format.js';
import { useFormats } from '../kit/formats.js';
import { PageBody, PageHead, useTitle } from '../components/frame.js';
import { useDialogGuide, useGuide } from '../components/help.js';
import { Amt, said } from '../kit/amount.js';
import { Chips, Empty, Failed, Loading, Tabs } from '../kit/bits.js';
import { openDialog } from '../kit/dialog.js';
import { Field, Seg, Select } from '../kit/fields.js';
import { Icon } from '../kit/icon.js';
import { ShareDialog } from '../components/share.js';
import { ACCEPT, uploadAll } from '../components/receipt.js';
import { TimeChart } from '../charts/chart.js';
import { Dec, dec, num } from '../kit/dec.js';
import { canAdd, Record as Rec, whyRead } from '../app/draft.js';
import { ackNeeded } from '../app/warnings.js';
import { Action, Attention, StatePill } from '../kit/state.js';
import { FIELDS } from '../api/fields.js';
import { DraftDialog, RecField, useDraft } from '../components/draft-form.js';
import { confirmAction } from '../kit/confirm.js';
import { asNumber, ListGrid } from '../components/listgrid.js';

/** What a grant's pill and a missing acknowledgement's pill mean (S12.19.3). */
const GRANT_WHY = 'Not deducted again: its money was deducted when it went into the fund.';
const ACK_WHY = 'A gift this size needs a written acknowledgement.';

const TABS = /** @type {[string, string][]} */ ([
  ['overview', 'Overview'],
  ['donations', 'Donations'],
  ['organisations', 'Organisations'],
  ['fund', 'Donor-Advised Fund'],
]);
const KINDS = /** @type {[string, string][]} */ ([
  ['cash', 'Cash (card, cheque, transfer)'],
  ['goods', 'Goods, at fair value'],
  ['securities', 'Appreciated shares'],
  ['qcd', 'QCD from an IRA'],
  ['daf-contribution', 'Into a donor-advised fund'],
  ['daf-grant', 'Grant from a donor-advised fund'],
]);

/** @param {{ tab?: string }} p */
export default function Giving({ tab }) {
  const fmt = useFormats();
  const current = TABS.some(([k]) => k === tab) ? /** @type {string} */ (tab) : 'overview';
  const now = fmt.thisYear();
  const [year, setYear] = useState(String(now));
  // The plan shown: one's own (''), or one shared with the user that year (S7.9.1).
  const [planId, setPlanId] = useState('');
  useTitle('Giving');
  useGuide('giving-' + current);
  const res = useApi('/giving', planId ? { year, plan: planId } : { year }, ['import']);
  const v = /** @type {any} */ (res.data);
  // The plan chosen, from the choices themselves: the year's answer for it may still be on
  // its way, and a dialog opened meanwhile keeps what it was given.
  const chosen = planId ? v?.shared?.find((/** @type {any} */ p) => p.id === planId) : null;
  /** @type {Shown} */
  const shown = {
    planId: planId || null,
    // A donation into it is paid from its owner's accounts (S7.9.1).
    ownerId: chosen ? chosen.ownerId : null,
    // What is added goes into the plan shown: not one shared with the user to read.
    why: chosen ? whyRead(chosen) : null,
  };
  return html`
    <${PageHead}>
      <div class="toolbar"><${Tabs} tabs=${TABS} current=${current} base="/ui/giving" /><span
      class="spacer"></span>${v?.shared?.length
        ? html`
          <${Chips} label="Plan" value=${planId} onChange=${setPlanId} options=${[
            ['', 'Mine'],
            ...v.shared.map((/** @type {any} */ p) => [p.id, `${p.ownerName}’s`]),
          ]} />
        `
        : null}<${Chips} label="Year" value=${year} onChange=${(/** @type {string} */ y) => {
        setPlanId('');
        setYear(y);
      }} options=${[now - 1, now].map((y) => [String(y), String(y)])} /></div>
      </${PageHead}>
      <${PageBody}>
    ${res.error
      ? html`<${Failed} error=${res.error} />`
      : !v
      ? html`<${Loading} lines=${6} />`
      : current === 'overview'
      ? html`<${Overview} v=${v} shown=${shown} reload=${res.reload} />`
      : current === 'donations'
      ? html`<${Donations} year=${year} shown=${shown} reload=${res.reload} />`
      : current === 'organisations'
      ? html`<${Organisations} shown=${shown} />`
      : html`<${Fund} v=${v} year=${year} shown=${shown} />`}
    </${PageBody}>
  `;
}

/**
 * The plan shown and whether what is added may go into it.
 * @typedef {{ planId: string | null, ownerId: string | null, why: string | null }} Shown
 */

/** @param {Shown} shown */
function withPlan(shown) {
  return shown.planId ? { plan: shown.planId } : {};
}

/** @param {{ v: any, shown: Shown, reload: () => void }} p */
function Overview({ v, shown, reload }) {
  const fmt = useFormats();
  const plan = v.plan;
  const editPlan = () => openDialog(PlanDialog, { v }).then((x) => x && reload());
  const record = () => openDialog(DonationDialog, { shown }).then((x) => x && reload());
  const behind = dec(v.pace).sub(dec(v.given));
  const months = v.byMonth.map((/** @type {string} */ x, /** @type {number} */ i) => [
    new Date(Date.UTC(v.year, i + 1, 0)).toISOString().slice(0, 10),
    x,
  ]).filter((/** @type {[string, string]} */ p) => p[0] <= fmt.today() || v.year < fmt.thisYear());
  const pace = months.map((/** @type {[string, string]} */ [d]) => {
    const start = Date.UTC(v.year, 0, 1);
    const days = (Date.parse(d) - start) / 86400000 + 1;
    return [d, String(Math.round(num(v.target) * days / 365))];
  });
  if (!plan) {
    return html`<${Empty} action=${html`
      <button type="button" class="btn primary"
        onClick=${editPlan}>Set a Target</button>
    `}>No giving plan for ${v.year} yet</${Empty}>
      ${
      num(v.given)
        ? html`<p class="small dim">Given so far in ${v.year}: <${Amt} v=${v.given} />.</p>`
        : null
    }`;
  }
  const most = Math.max(1, ...v.byCause.map((/** @type {any} */ c) => num(c.amount)));
  return html`
    <div class="grid g4">
      <div class="card kpi" data-help="target">
        <div class="label">Target ${v.year}</div>
        <div class="value">
          <${Amt} v=${v.target} cents=${false} />
        </div>
        <div class="delta dim">${plan.targetKind === 'percent'
          ? html`${String(plan.percent)}% of <${Amt} v=${v.income} cents=${false} /> ${
            {
              'take-home': 'take-home pay',
              gross: 'gross income',
              agi: 'estimated AGI',
            }[/** @type {'take-home'|'gross'|'agi'} */ (plan.incomeBasis)]
          }`
          : 'a fixed amount'} · ${plan.access.mine
          ? null
          : `shared by ${plan.ownerName} · `}<${Action} class="linklike" why=${whyRead(plan)}
            onClick=${() => editPlan()}>Edit</${Action}>${plan.access.shareable
              ? html`
                ${' '}· <a href="#" onClick=${(/** @type {Event} */ e) => {
                  e.preventDefault();
                  openDialog(ShareDialog, {
                    kind: 'giving-plan',
                    id: plan.id,
                    name: `Giving plan ${plan.year}`,
                  });
                }}>Share</a>
              `
              : null}</div>
      </div>
      <div class="card kpi" data-help="given">
        <div class="label">Given</div>
        <div class="value">
          <${Amt} v=${v.given} cents=${false} />
        </div>
        <div class="bar" style=${{ marginTop: '8px' }}><i style=${{
          width: `${Math.min(100, (num(v.given) / Math.max(1, num(v.target))) * 100)}%`,
        }}></i></div>
      </div>
      <div class="card kpi" data-help="pace">
        <div class="label">Pace to Date</div>
        <div class="value">
          <${Amt} v=${v.pace} cents=${false} />
        </div>
        <div class="delta">${behind.gt(0)
          ? html`<span class="down"><${Amt} v=${String(behind)} cents=${false} /> behind</span>`
          : html`<span class="up"><${Amt} v=${
            String(behind.neg())
          } cents=${false} /> ahead</span>`}</div>
      </div>
      <div class="card kpi" data-help="projected">
        <div class="label">Projected Year End</div>
        <div class="value">
          <${Amt} v=${v.projected} cents=${false} />
        </div>
        <div class="delta dim">with <${Amt} v=${v.pledged} cents=${false} /> of pledges due</div>
      </div>
    </div>
    ${v.missingAcks
      ? html`
        <div class="mt">
          <${Attention} icon=${html`<${Icon} name="alert" />`}
            actions=${html`<a class="btn sm" href="/ui/giving/donations">See Them</a>`}>${v
              .missingAcks} donation${v.missingAcks === 1
              ? ''
              : 's'} of <span class="amt">$250</span> or more without a
          written acknowledgement</${Attention}>
        </div>
      `
      : null}
    ${v.notes.map((/** @type {any} */ n) =>
      html`
        <div class="notice mt">
          <${Icon} name="info" />
          <div>${said(n)}</div>
        </div>
      `
    )}
    <div class="grid g-main mt">
      <div class="card">
        <h3>Given against the Target<span class="spacer"></span><${Action}
        class="btn sm primary" why=${shown.why} onClick=${record}><${Icon} name="plus" /> Record a
        Donation</${Action}></h3>
        <${TimeChart} label=${`Given in ${v.year} against the target`} series=${[
          { name: 'Given', color: '--hue-giving', points: months },
          { name: 'Even pace to the target', color: '--fg-muted', dash: true, points: pace },
        ]} />
        <p class="small dim">${plan.dafCounted === 'funded'
          ? 'A donor-advised fund counts when it is funded; its grants are not counted again.'
          : 'A donor-advised fund counts when it grants, not when it is funded.'}</p>
      </div>
      <div class="grid" style=${{ alignContent: 'start' }}>
        <div class="card"><h3>By Cause</h3>${v.byCause.length
          ? v.byCause.map((/** @type {any} */ c) =>
            html`<div class="list-item"><div class="grow"><div class="small">${c.label}</div><div
              class="bar" style=${{ marginTop: '6px' }}><i style=${{
              width: `${(num(c.amount) / most) * 100}%`,
              background: 'var(--hue-giving)',
            }}></i></div></div><span class="num small"><${Amt} v=${c.amount}
              cents=${false} /></span></div>`
          )
          : html`<p class="small dim">Nothing given yet.</p>`}</div>
        <div class="card"><h3>Percent of Income</h3>${v.history.map((/** @type {any} */ h) =>
          html`
            <div
              class="list-item"><span class="small" style=${{ width: '48px' }}>${h
                .year}</span><div class="grow"><div class="bar"><i style=${{
                width: `${Math.min(100, num(h.percent) * 5)}%`,
                background: 'var(--hue-giving)',
              }}></i></div></div><span class="num small" style=${{ width: '52px' }}>${h.percent ==
                  null
                ? '—'
                : `${h.percent}%`}</span></div>
          `
        )}</div>
        <div class="card"><h3>By Organisation</h3>${v.byOrganisation.map((/** @type {any} */ o) =>
          html`<div class="list-item"><span class="grow">${o.label}</span><${Amt} v=${o.amount}
            cents=${false} /></div>`
        )}</div>
      </div>
    </div>
  `;
}

/** @param {{ year: string, shown: Shown, reload: () => void }} p */
function Donations({ year, shown, reload }) {
  const res = useList('/giving/donations', { year, ...withPlan(shown) }, ['import']);
  const rows = /** @type {any[]} */ (res.data);
  const again = () => {
    res.reload();
    reload();
  };
  const record = (/** @type {any} */ from) =>
    openDialog(DonationDialog, { from, shown }).then((x) => x && again());
  const open = (/** @type {any} */ d) =>
    d.id ? openDialog(DonationView, { d }).then((x) => x && again()) : record(d);
  if (res.error) return html`<${Failed} error=${res.error} />`;
  if (!rows) return html`<${Loading} />`;
  return html`
    <div class="toolbar"><span class="spacer"></span><${Action} class="btn primary"
      why=${shown.why} onClick=${() => record(null)}><${Icon} name="plus" /> Record a
      Donation</${Action}></div>
    <div class="card" style=${{ padding: '4px 8px' }}>
      <${ListGrid} label="Donations" name="donations" rows=${rows} columns=${donationColumns(open)}
        rowKey=${(/** @type {any} */ d) => d.id ?? `${d.transactionId}:${d.name}:${d.amount}`}
        sort=${[{ id: 'date', desc: true }]} empty=${`No donations in ${year} yet`} />
    </div>
  `;
}

/**
 * A row's ✎, or its 👁 where it is only read, as the grid's tool (S12.20.15); shown off with
 * its reason where it can't be pressed.
 * @param {string} name @param {boolean} read @param {() => void} onClick @param {string | null} [why]
 */
const editTool = (name, read, onClick, why = null) => {
  const said = `${read ? 'View' : 'Edit'} ${name}`;
  return {
    glyph: read ? 'eye' : 'pencil',
    cls: 'row-tool',
    tip: said,
    label: said,
    disabled: !!why,
    why: why ?? undefined,
    onClick,
  };
};

/** The rows' own values of a column, as its filter's choices. @param {any[]} rows @param {(r: any) => any} of */
const choicesOf = (rows, of) =>
  [...new Set(rows.flatMap((r) => of(r) ?? []))].sort().map((v) => ({ value: v, label: v }));

/**
 * A donation as deducted: a grant's isn't, its money deducted going into the fund (S7.9.4).
 * @param {any} d
 */
const deducted = (d) =>
  d.kind === 'daf-grant' ? 'Grant' : d.deductible ? 'Deductible' : 'Not deductible';
/**
 * A donation's acknowledgement: received, missing where the tax rules need one (S8.9), or none.
 * @param {any} d
 */
const acked = (d) => d.acknowledged ? 'Received' : d.needsAck ? 'Missing' : null;
/** @param {string[]} words */
const asChoices = (words) => () => words.map((v) => ({ value: v, label: v }));

/**
 * The year's donations (S7.9.3), on the grid (S12.20, #932): those recorded, and those a
 * transaction categorised charitable suggests.
 * @param {(d: any) => void} open
 */
const donationColumns = (open) => [
  {
    id: 'date',
    header: 'Date',
    width: 120,
    sortable: true,
    value: (/** @type {any} */ d) => d.date,
    filter: { kind: 'date', value: (/** @type {any} */ d) => d.date },
    cell: (/** @type {any} */ d) =>
      html`<span class="small dim" style=${{ whiteSpace: 'nowrap' }}>${date(d.date)}</span>`,
  },
  {
    id: 'organisation',
    header: 'Organisation',
    width: 220,
    grow: true,
    sortable: true,
    value: (/** @type {any} */ d) => d.name,
    filter: { kind: 'text', value: (/** @type {any} */ d) => d.name },
    cell: (/** @type {any} */ d) =>
      html`${d.name}${d.id ? null : html`<div class="small dim">from a transaction</div>`}`,
  },
  {
    id: 'type',
    header: 'Type',
    width: 180,
    sortable: true,
    value: (/** @type {any} */ d) => d.kindLabel,
    filter: { kind: 'text', value: (/** @type {any} */ d) => d.kindLabel },
    cell: (/** @type {any} */ d) =>
      html`<span class="small">${d.kindLabel}${
        d.symbol
          ? html`<div class="dim">${quantity(d.quantity)} ${d.symbol} · ${
            d.longTerm ? 'held over a year' : 'held under a year'
          }</div>`
          : null
      }</span>`,
  },
  {
    id: 'amount',
    header: 'Amount',
    width: 120,
    num: true,
    sortable: true,
    value: (/** @type {any} */ d) => asNumber(d.amount),
    filter: { kind: 'amount', value: (/** @type {any} */ d) => d.amount },
    cell: (/** @type {any} */ d) => html`<${Amt} v=${d.amount} />`,
  },
  {
    id: 'deductible',
    header: 'Deductible',
    width: 110,
    sortable: true,
    value: deducted,
    filter: {
      kind: 'choice',
      value: deducted,
      choices: asChoices(['Deductible', 'Not deductible', 'Grant']),
    },
    cell: (/** @type {any} */ d) =>
      d.kind === 'daf-grant'
        ? html`<${StatePill} why=${GRANT_WHY}>grant</${StatePill}>`
        : d.deductible
        ? html`<${Icon} name="check" label="Deductible" />`
        : html`<span class="pill">no</span>`,
  },
  {
    id: 'ack',
    header: 'Acknowledgement',
    width: 150,
    sortable: true,
    value: (/** @type {any} */ d) => acked(d) ?? '',
    filter: { kind: 'choice', value: acked, choices: asChoices(['Received', 'Missing']) },
    cell: (/** @type {any} */ d) =>
      d.acknowledged
        ? html`<span class="small"><${Icon} name="clip" /> received</span>`
        : d.needsAck
        ? html`<${StatePill} tone="warn" why=${ACK_WHY}>missing</${StatePill}>`
        : html`<span class="dim">—</span>`,
  },
  {
    id: 'edit',
    header: '',
    width: 48,
    cell: () => '',
    tools: (/** @type {any} */ d) =>
      !d.id || d.access.writable || d.description || d.granted != null
        ? [
          editTool(
            `${d.name}, ${date(d.date)}`,
            !!d.id && !d.access.writable,
            () => open(d),
            d.id ? null : whyRead(d),
          ),
        ]
        : [],
  },
];

/** @param {{ shown: Shown }} p */
function Organisations({ shown }) {
  const res = useList('/giving/organisations', withPlan(shown));
  const rows = /** @type {any[]} */ (res.data);
  const open = (/** @type {any} */ o) =>
    openDialog(OrganisationDialog, { o, shown }).then((x) => x && res.reload());
  if (res.error) return html`<${Failed} error=${res.error} />`;
  if (!rows) return html`<${Loading} />`;
  return html`
    <div
      class="toolbar"><span class="spacer"></span><${Action} class="btn primary"
        why=${shown.why} onClick=${() => open(null)}><${Icon} name="plus" /> Add an
        Organisation</${Action}></div>
    <div class="card" style=${{ padding: '4px 8px' }}>
      <${ListGrid} label="Organisations" name="organisations" rows=${rows}
        columns=${organisationColumns(rows, open)} rowKey=${(/** @type {any} */ o) => o.id}
        sort=${[{ id: 'organisation', desc: false }]} empty="No organisations yet" />
    </div>
  `;
}

/**
 * The organisations given to (S7.9.5), on the grid (S12.20, #932): each with its EIN, whether
 * gifts to it are deductible, its causes, its pledge and what was given it this year.
 * @param {any[]} rows @param {(o: any) => void} open
 */
const organisationColumns = (rows, open) => [
  {
    id: 'organisation',
    header: 'Organisation',
    width: 240,
    grow: true,
    sortable: true,
    value: (/** @type {any} */ o) => o.name,
    filter: { kind: 'text', value: (/** @type {any} */ o) => o.name },
    cell: (/** @type {any} */ o) => o.name,
  },
  {
    id: 'ein',
    header: 'EIN',
    width: 120,
    sortable: true,
    value: (/** @type {any} */ o) => o.ein || '',
    filter: { kind: 'text', value: (/** @type {any} */ o) => o.ein || null },
    cell: (/** @type {any} */ o) =>
      html`<span class="small dim" style=${{ whiteSpace: 'nowrap' }}>${o.ein || '—'}</span>`,
  },
  {
    id: 'deductible',
    header: 'Deductible',
    width: 110,
    sortable: true,
    value: (/** @type {any} */ o) => o.deductible ? 1 : 0,
    filter: { kind: 'bool', value: (/** @type {any} */ o) => !!o.deductible },
    cell: (/** @type {any} */ o) =>
      o.deductible
        ? html`<${Icon} name="check" label="Deductible" />`
        : html`<span class="pill">no</span>`,
  },
  {
    id: 'causes',
    header: 'Causes',
    width: 160,
    filter: {
      kind: 'tags',
      value: (/** @type {any} */ o) => o.causes,
      choices: () => choicesOf(rows, (o) => o.causes),
    },
    cell: (/** @type {any} */ o) =>
      html`<span class="small">${o.causes.join(', ') || html`<span class="dim">—</span>`}</span>`,
  },
  {
    id: 'pledge',
    header: 'Pledge',
    width: 150,
    sortable: true,
    value: (/** @type {any} */ o) => asNumber(o.pledge),
    filter: { kind: 'amount', value: (/** @type {any} */ o) => o.pledge },
    cell: (/** @type {any} */ o) =>
      html`<span class="small">${
        o.pledge
          ? html`<${Amt} v=${o.pledge} cents=${false} /> a ${o.pledgeEvery}`
          : html`<span class="dim">—</span>`
      }</span>`,
  },
  {
    id: 'given',
    header: 'Given This Year',
    width: 140,
    num: true,
    sortable: true,
    value: (/** @type {any} */ o) => asNumber(o.given),
    filter: { kind: 'amount', value: (/** @type {any} */ o) => o.given },
    cell: (/** @type {any} */ o) => html`<${Amt} v=${o.given} cents=${false} />`,
  },
  {
    id: 'edit',
    header: '',
    width: 48,
    cell: () => '',
    tools: (/** @type {any} */ o) =>
      o.access.writable || o.notes ? [editTool(o.name, !o.access.writable, () => open(o))] : [],
  },
];

/** @param {{ v: any, year: string, shown: Shown }} p */
function Fund({ v, year, shown }) {
  const res = useList('/giving/donations', { year, ...withPlan(shown) });
  const grants = (/** @type {any[]} */ (res.data) || []).filter((d) => d.kind === 'daf-grant');
  if (!v.funds.length) {
    return html`<${Empty}>No donor-advised fund. Add one as an account of
      type <b>Donor-advised fund</b>: contributions to it are deducted when made, and its grants
      are not deducted again.</${Empty}>`;
  }
  return html`
    ${v.funds.map((/** @type {any} */ f) =>
      html`
        <div class="grid g4 mt">
          <div class="card kpi">
            <div class="label">${f.name}</div>
            <div class="value">
              <${Amt}
                v=${f.balance} cents=${false} />
            </div>
            <div class="delta dim">${f.institution ||
              'the fund'} · not in net worth</div>
          </div>
          <div class="card kpi">
            <div class="label">Contributed ${v.year}</div>
            <div class="value">
              <${Amt}
                v=${f.contributed} cents=${false} />
            </div>
            <div class="delta dim">deducted this year</div>
          </div>
          <div class="card kpi">
            <div class="label">Granted ${v.year}</div>
            <div class="value">
              <${Amt}
                v=${f.granted} cents=${false} />
            </div>
            <div class="delta dim">not deducted again</div>
          </div>
          <div class="card kpi">
            <div class="label">Account</div>
            <div class="value small"><a
                  href=${`/ui/accounts/${f.accountId}`}>Holdings and Transactions</a></div>
          </div>
        </div>
      `
    )}
    <div class="card mt"><h3>Grants</h3>${grants.length
      ? grants.map((g) =>
        html`
          <div
            class="list-item"><div class="grow">${g.name}<div class="small dim">${date(
              g.date,
            )}</div></div><span class=${'pill ' + (g.granted ? 'ok' : 'info')}>${g.granted
              ? 'paid'
              : 'pending'}</span> <${Amt} v=${g.amount} cents=${false} /></div>
        `
      )
      : html`<${Empty}>No grants in ${year}</${Empty}>`}
      <p class="small dim">${v.plan?.dafCounted === 'granted'
        ? 'This plan counts the fund toward the target when it grants.'
        : "This plan counts the fund toward the target when it's funded, so grants aren't counted again."}</p>
    </div>
  `;
}

/** A year's giving plan (S7.9.1). */
class GivingPlanRec extends Rec {
  /** @override */
  static prefix = 'GvPln';
  /** @override */
  static fields = FIELDS.GivingPlanRecord;
  /** @override */
  static defaults = {
    targetKind: 'percent',
    percent: Dec.parse('10'),
    amount: null,
    incomeBasis: 'take-home',
    income: null,
    dafCounted: 'funded',
  };
  /** @override */
  static rules = {
    percent: { when: (/** @type {GivingPlanRec} */ r) => r.get('targetKind') === 'percent' },
    amount: { when: (/** @type {GivingPlanRec} */ r) => r.get('targetKind') === 'amount' },
    income: { when: (/** @type {GivingPlanRec} */ r) => r.get('incomeBasis') !== 'take-home' },
  };
}

/** @param {{ close: (v?: any) => void, v: any }} p */
function PlanDialog({ close, v }) {
  useDialogGuide('dialog-giving-plan');
  const f = useDraft((draft) => {
    if (v.plan) draft.load(GivingPlanRec, v.plan);
    else draft.add(GivingPlanRec, { year: v.year });
  }, [v.plan?.id]);
  const rec = /** @type {GivingPlanRec | undefined} */ (f.draft?.records[0]);
  return html`
    <${DraftDialog} f=${f} title=${`Giving Plan ${v.year}`} close=${close} what="This plan"
      done="Giving plan saved">
      ${rec
        ? html`
          <div class="field" data-help="target-kind" id="x-target-kind"><label>Target</label>
            <${Seg} label="Target" value=${rec.get('targetKind')} onChange=${(
              /** @type {string} */ x,
            ) => rec.set('targetKind', x)} options=${[
              ['percent', 'Percent of income'],
              ['amount', 'A fixed amount'],
            ]} /></div>
          ${rec.get('targetKind') === 'percent'
            ? html`
              <div class="row">
                <${RecField} rec=${rec} name="percent" label="Percent of income" id="percent" />
                <${RecField} rec=${rec} name="incomeBasis" label="Income" id="income-basis"
                  options=${[
                    ['take-home', 'Income transactions (take-home)'],
                    ['gross', 'Gross income, typed'],
                    ['agi', 'AGI estimate, typed'],
                  ]} />
              </div>
              <${RecField} rec=${rec} name="income" id="income"
                label=${rec.get('incomeBasis') === 'gross' ? 'Gross income' : 'AGI estimate'} />
            `
            : html`<${RecField} rec=${rec} name="amount" label="Target amount" id="amount" />`}
          <${RecField} rec=${rec} name="dafCounted" label="Count the donor-advised fund"
            id="daf-counted" options=${[
              ['funded', 'When it is funded'],
              ['granted', 'When it grants'],
            ]} />
        `
        : null}
    </${DraftDialog}>
  `;
}

/** A donation (S7.9.2): recorded whole, then changed after the fact. */
class DonationRec extends Rec {
  /** @override */
  static prefix = 'Dnatn';
  /** @override */
  static fields = FIELDS.DonationRecord;
  /** @override */
  static defaults = {
    organisationId: null,
    amount: null,
    description: null,
    transactionId: null,
    fromAccountId: null,
    dafAccountId: null,
    lotId: null,
    quantity: null,
    acknowledged: false,
    granted: null,
    notes: null,
    receiptIds: [],
    planId: null,
  };
  /** @override */
  static rules = {
    organisationId: {
      when: (/** @type {DonationRec} */ r) => r.get('kind') !== 'daf-contribution',
    },
    dafAccountId: {
      when: (/** @type {DonationRec} */ r) =>
        ['daf-contribution', 'daf-grant'].includes(r.get('kind')),
    },
    description: { when: (/** @type {DonationRec} */ r) => r.get('kind') === 'goods' },
    // Goods are given, not paid for, and a grant is paid by its fund (S7.9.3).
    fromAccountId: {
      when: (/** @type {DonationRec} */ r) => !['goods', 'daf-grant'].includes(r.get('kind')),
    },
    // A grant recorded is a grant made.
    granted: {
      when: (/** @type {DonationRec} */ r) => r.get('kind') === 'daf-grant',
      setWhen: (/** @type {DonationRec} */ r) =>
        r.state === 'new' && r.get('kind') === 'daf-grant' && r.get('granted') == null,
      value: true,
    },
  };
}

/** @param {{ close: (v?: any) => void, from?: any, shown: Shown }} p */
function DonationDialog({ close, from, shown }) {
  const fmt = useFormats();
  useDialogGuide('dialog-donation');
  const orgs = useList('/giving/organisations', withPlan(shown));
  const accounts = useList('/accounts');
  const f = useDraft((draft) => {
    const d = draft.add(DonationRec, {
      kind: 'cash',
      date: from?.date || fmt.today(),
      transactionId: from?.transactionId || null,
      planId: shown.planId,
    });
    if (from?.amount) d.input('amount', String(from.amount));
  }, []);
  const rec = /** @type {DonationRec | undefined} */ (f.draft?.records[0]);
  // The lot chosen, with its price for the shares' market value.
  const [lot, setLot] = useState('');
  const kind = rec?.get('kind') || 'cash';
  const fromId = rec?.get('fromAccountId') || '';
  const all = /** @type {any[]} */ (accounts.data) || [];
  const writable = all.filter((a) => !a.closedOn && canAdd('Txn', a));
  // Into another's plan, paid from, and its fund among, its owner's accounts (S7.9.1).
  const payers = shown.ownerId ? writable.filter((a) => a.ownerId === shown.ownerId) : writable;
  const funds = payers.filter((a) => a.type === 'daf');
  const shares = kind === 'securities' ||
    (kind === 'daf-contribution' && payers.find((a) => a.id === fromId)?.investing);
  const holdings = useApi(shares && fromId ? `/accounts/${fromId}/holdings` : null);
  /** @type {any[]} */
  const lots = [];
  for (const h of /** @type {any} */ (holdings.data)?.holdings || []) {
    for (const l of h.lots) {
      if (!l.lotId) continue;
      const named = `${h.symbol} · ${quantity(l.quantity)} · bought ${date(l.acquiredOn)}`;
      const held = l.longTerm ? ' · held over a year' : '';
      lots.push([
        `${l.lotId}|${h.price || ''}`,
        `${named}${l.basis ? ` · basis ${money(l.basis, { cents: false })}` : ''}${held}`,
        // Its basis apart, for privacy mode (S12.3).
        ...(l.basis ? [{ name: `${named}${held}`, amount: l.basis }] : []),
      ]);
    }
  }
  const price = lot.split('|')[1];
  const sources = kind === 'securities'
    ? payers.filter((a) => a.investing && a.type !== 'daf')
    : kind === 'qcd'
    ? payers.filter((a) => ['ira', '401k', '403b', '457b'].includes(a.type))
    : payers.filter((a) => a.type !== 'daf' && (a.group === 'banking' || a.investing));
  return html`
    <${DraftDialog} f=${f} title=${from ? `Record ${from.name}` : 'Record a Donation'}
      close=${close} what="This donation" done="Donation recorded" before=${() => {
        // Shares come from a lot; money and goods from no lot.
        if (!shares && rec) rec.set('lotId', null);
        if (!shares && rec) rec.set('quantity', null);
      }}>
      ${rec
        ? html`
          <${RecField} rec=${rec} name="kind" label="Type" id="kind"
            options=${from ? KINDS.filter(([k]) => k === 'cash') : KINDS} />
          <div class="row">
            <${RecField} rec=${rec} name="organisationId" label="Organisation"
              id="organisation" options=${[
                ['', 'Choose…'],
                ...(/** @type {any[]} */ (orgs.data) || []).map((o) => [o.id, o.name]),
              ]} />
            <${RecField} rec=${rec} name="date" label="Date" type="date" />
          </div>
          <${RecField} rec=${rec} name="dafAccountId" label="Donor-advised fund" id="fund"
            options=${[
              ['', funds.length ? 'Choose…' : 'Add one as an account first'],
              ...funds.map((a) => [a.id, a.name]),
            ]} />
          ${from || kind === 'goods' || kind === 'daf-grant' ? null : html`
            <${RecField} rec=${rec} name="fromAccountId" label="From account" id="from-account"
              options=${[
                ['', kind === 'cash' ? 'Not recorded here' : 'Choose…'],
                ...sources.map((a) => [a.id, a.name]),
              ]} />
          `}
          ${shares
            ? html`
              <${Field} label="From lot" id="lot" error=${rec.error('lotId')}>
                <${Select} value=${lot} onChange=${(/** @type {string} */ x) => {
                  setLot(x);
                  rec.set('lotId', x.split('|')[0] || null);
                }} options=${[
                  ['', lots.length ? 'Choose…' : 'No lots in that account'],
                  ...lots,
                ]} />
                </${Field}>
                <div class="row">
                  <${RecField} rec=${rec} name="quantity" label="Shares" id="quantity"
                    onEdit=${() => {
                      const q = rec.get('quantity');
                      if (price && q != null) {
                        rec.set('amount', dec(price).mul(Dec.of(q)).round(2), 'quantity');
                      }
                    }} />
                  <${RecField} rec=${rec} name="amount" label="Market value" id="amount" />
                </div>
            `
            : html`
              <${RecField} rec=${rec} name="amount" id="amount"
                label=${kind === 'goods' ? 'Fair market value' : 'Amount'} />
            `}
          <${RecField} rec=${rec} name="description" label="What was given" id="description" />
          <${RecField} rec=${rec} name="acknowledged" label="Acknowledgement received"
            hint=${ackNeeded(rec.get('amount')) ? 'A written acknowledgement is needed.' : null} />
        `
        : null}
    </${DraftDialog}>
  `;
}

/**
 * A recorded donation: what changes after the fact, its acknowledgement and a grant paid,
 * edited in a draft and saved with Save.
 * @param {{ close: (v?: any) => void, d: any }} p
 */
function DonationView({ close, d }) {
  useDialogGuide('dialog-donation');
  // Opened from its row by one who may only read it: what the row shows is left out
  // (S12.18.6.5).
  const onRow = !d.access.writable;
  const f = useDraft((draft) => {
    draft.load(DonationRec, { ...d, receiptIds: [] });
  }, [d.id]);
  const rec = /** @type {DonationRec | undefined} */ (f.draft?.records[0]);
  const [busy, setBusy] = useState(false);
  const [kept, setKept] = useState(0);
  const send = async (/** @type {FileList} */ files) => {
    if (!rec) return;
    setBusy(true);
    try {
      const made = await uploadAll(files);
      rec.set('receiptIds', [...(rec.get('receiptIds') || []), ...made.map((r) => r.id)]);
      if (made.length) rec.set('acknowledged', true, 'receiptIds');
      setKept(kept + made.length);
    } finally {
      setBusy(false);
    }
  };
  return html`
    <${DraftDialog} f=${f} title=${`${d.kindLabel} · ${d.name}`} close=${close}
      what="This donation" read=${whyRead(d) || false} row=${onRow ? DONATION_ROW : []}
      done=${rec?.removed ? 'Donation deleted' : 'Saved'}
      extra=${({ save }) =>
        rec
          ? html`
            <${Action} class="btn danger" why=${whyRead(d)} disabled=${save.busy}
              onClick=${async () => {
                if (!rec || !f.draft) return;
                if (!(await confirmAction({ title: 'Delete This Donation?' }))) return;
                f.draft.remove(rec);
                const r = await save.run().catch(() => null);
                if (r?.status !== 'saved') f.draft.unremove(rec);
              }}>Delete</${Action}><span class="spacer"></span>
          `
          : null}>
      ${onRow ? null : html`
        <div class="list-item"><span class="grow dim">Date</span>${date(d.date)}</div>
        <div class="list-item"><span class="grow dim">Amount</span><${Amt} v=${d.amount} /></div>
      `}
      ${d.symbol && !onRow
        ? html`
          <div
            class="list-item"><span class="grow dim">Shares</span>${quantity(d.quantity)} ${d
              .symbol} · basis <${Amt} v=${d.basis} /></div>
        `
        : null}
      ${d.description
        ? html`<div class="list-item"><span class="grow dim">Given</span>${d.description}</div>`
        : null}
      ${onRow ? null : html`<div class="list-item"><span class="grow dim">Deductible</span>${
        d
            .deductible
          ? 'yes'
          : 'no'
      }</div>`}
      ${rec && d.kind === 'daf-grant'
        ? html`<${RecField} rec=${rec} name="granted" label="Paid by the fund" />`
        : null}
      ${rec
        ? html`<${RecField} rec=${rec} name="acknowledged" label="Acknowledgement received" />`
        : null}
      ${!rec ? null : !d.access.writable
        ? html`
          <div class="toolbar">
            <${Action} class="btn sm" why=${whyRead(d)}><${Icon}
                    name="clip" /> Attach the Acknowledgement</${Action}></div>
        `
        : html`
          <div
            class="toolbar"><label class="btn sm" for="f-ack-files"><${Icon} name="clip" /> ${busy
              ? 'Uploading…'
              : kept
              ? `${kept} acknowledgement${kept === 1 ? '' : 's'} to keep on Save`
              : 'Attach the Acknowledgement'}</label><input id="f-ack-files" class="sr-only"
              type="file" accept=${ACCEPT} data-help="acknowledgement" onChange=${(
                /** @type {any} */ ev,
              ) => {
                send(ev.currentTarget.files);
                ev.currentTarget.value = '';
              }} /></div>
        `}
    </${DraftDialog}>
  `;
}

/** An organisation given to (S7.9.5). */
class OrganisationRec extends Rec {
  /** @override */
  static prefix = 'Orgzn';
  /** @override */
  static fields = FIELDS.OrganisationRecord;
  /** @override */
  static defaults = {
    ein: null,
    deductible: true,
    causes: [],
    pledge: null,
    pledgeEvery: 'month',
    notes: null,
    planId: null,
  };
  /** @override */
  static rules = {
    pledgeEvery: { when: (/** @type {OrganisationRec} */ r) => r.get('pledge') != null },
  };
}

/** What an organisation's row shows: read from it, the dialog leaves them out (S12.18.6.5). */
const ORG_ROW = ['name', 'ein', 'deductible', 'causes', 'pledge', 'pledgeEvery'];
/** What a donation's row shows. */
const DONATION_ROW = ['acknowledged'];

/** @param {{ close: (v?: any) => void, o: any, shown: Shown }} p */
function OrganisationDialog({ close, o, shown }) {
  useDialogGuide('dialog-organisation');
  const f = useDraft((draft) => {
    if (o) draft.load(OrganisationRec, o);
    else draft.add(OrganisationRec, { name: '', planId: shown.planId });
  }, [o?.id]);
  const rec = /** @type {OrganisationRec | undefined} */ (f.draft?.records[0]);
  const canWrite = !o || o.access.writable;
  return html`
    <${DraftDialog} f=${f} title=${o ? o.name : 'Add an Organisation'} close=${close}
      row=${o ? ORG_ROW : []}
      what="This organisation" done="Saved" read=${!canWrite}>
      ${rec
        ? html`
          <${RecField} rec=${rec} name="name" label="Name" />
          <${RecField} rec=${rec} name="ein" label="EIN" placeholder="none" />
          <${RecField} rec=${rec} name="deductible" label="Deductible" />
          <${RecField} rec=${rec} name="causes" label="Causes" />
          <div class="row">
            <${RecField} rec=${rec} name="pledge" label="Pledge" placeholder="none" />
            <${RecField} rec=${rec} name="pledgeEvery" label="Every" id="pledge-every"
              options=${[['month', 'Month'], ['year', 'Year']]} />
          </div>
          <${RecField} rec=${rec} name="notes" label="Notes" rows=${2} />
        `
        : null}
    </${DraftDialog}>
  `;
}
