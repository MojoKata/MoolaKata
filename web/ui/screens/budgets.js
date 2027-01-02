// Budgets (requirements S7.1–S7.5): a month's categories as progress bars, income against
// spending, cash flow, a category's trend, and the recurring transactions, for one budget at a
// time. A household budget is one shared with a group at write.
import { signal } from '@preact/signals';
import { useState } from 'preact/hooks';
import { useLocation } from 'preact-iso';
import { html } from '../app/html.js';
import { api } from '../api/client.js';
import { useApi, useList, useSubmit } from '../app/hooks.js';
import { date, money } from '../kit/format.js';
import { useFormats } from '../kit/formats.js';
import { PageBody, PageHead, useTitle } from '../components/frame.js';
import { useDialogGuide, useGuide } from '../components/help.js';
import { Empty, Failed, Loading, Tabs } from '../kit/bits.js';
import { Icon } from '../kit/icon.js';
import { Dialog, openDialog } from '../kit/dialog.js';
import {
  errAt,
  Field,
  FormError,
  Input,
  Refusal,
  Select,
  SwitchRow,
  TypedInput,
} from '../kit/fields.js';
import { toast } from '../kit/toast.js';
import { BarChart, FlowChart } from '../charts/chart.js';
import { Dec, dec, num } from '../kit/dec.js';
import { READ_ONLY, Record, whyNot, whyNotAdd, whyRead } from '../app/draft.js';
import { DraftDialog, RecField, saveNow, saveOne, useDraft } from '../components/draft-form.js';
import { FIELDS } from '../api/fields.js';
import { changes } from '../app/stream.js';
import { spreadByBalance } from '../app/reserves.js';
import { Amt, said } from '../kit/amount.js';
import * as msg from '../kit/words.js';
import { CategoriesTab, CategoryField } from '../components/categories.js';
import { Action, Attention, StatePill } from '../kit/state.js';
import {
  asNumber,
  choicesOf,
  ListGrid,
  useRecEdit,
  useTyped,
  wordsOf,
} from '../components/listgrid.js';
import { rowActions } from '../kit/grid/row-actions.js';
import { RowActions } from '../kit/list-actions.js';
import { later } from '../app/later.js';

// Drawn or opened only after the first paint: loaded by import() (S17.3.4).
const ShareDialog = later(() => import('../components/share.js'), 'ShareDialog');
const TransactionDialog = later(() => import('./transaction-dialog.js'), 'TransactionDialog');

/** Money drawn as an amount, blurred in privacy mode (S12.3). @param {any} v @param {any} [o] */
const shownMoney = (v, o) => html`<span class="amt">${money(v, o)}</span>`;

/** What the uncategorized count means, its pill's tooltip (S12.19.3). */
const UNCATEGORIZED = 'Transactions without a category count nowhere until sorted: open them.';

/** Why an action on an account not shared with the viewer is off (S7.1.1, S12.19.1). */
const NOT_SHARED_SORT = 'Only someone this account is shared with can sort its transfers';
const NOT_SHARED_ASSIGN = 'Only someone this account is shared with can give what landed in it';
const NOT_SHARED_KEEP =
  'Only someone this account is shared with can keep what moved into it as its own';

const TABS = /** @type {[string, string][]} */ ([
  ['month', 'Month'],
  ['cash-flow', 'Cash Flow'],
  ['trends', 'Trends'],
  ['recurring', 'Recurring'],
  ['reimbursements', 'Reimbursements'],
]);
TABS.splice(1, 0, ['where', 'Where It Is']);
TABS.unshift(['list', 'Budgets']);
TABS.splice(TABS.length - 1, 0, ['compare', 'Compare']);
TABS.splice(3, 0, ['review', 'Review']);
// Beside the list: the household's categories, every budget's (S12.2.6).
TABS.splice(1, 0, ['categories', 'Categories']);

/** @param {Date} d */
function monthKey(d) {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;
}

/** @param {string} key */
function monthLabel(key) {
  const [y, m] = key.split('-').map(Number);
  return new Date(y, m - 1, 1).toLocaleDateString('en-US', { month: 'long', year: 'numeric' });
}

const MONTH = /^\d{4}-(0[1-9]|1[0-2])$/;

/**
 * The month list's choices (S12.2.6): next month and the twelve before it, and the month shown
 * when it is further back, as an address asked for it. The linked window offers the same, so
 * every month a linked copy holds is reached as at its source (S11.3).
 * @param {string} today @param {string} month
 * @returns {[string, string][]}
 */
export function monthOptions(today, month) {
  const [y, m] = today.split('-').map(Number);
  const months = Array.from({ length: 13 }, (_, i) => monthKey(new Date(y, m - i, 1)));
  if (!months.includes(month)) months.push(month);
  return months.map((k) => [k, monthLabel(k)]);
}

/**
 * A month a budget's screens show, kept while moving between tabs and budgets; `?month=YYYY-MM`
 * opens that month once for each address, so the month list still moves it afterwards
 * (S12.2.6).
 */
export class ShownMonth {
  constructor() {
    this.month = signal('');
    this.applied = '';
  }

  /**
   * The month to show, the address's when it asks for a new one, else this month at first.
   * @param {string | undefined} asked @param {string} today
   */
  read(asked, today) {
    if (asked && asked !== this.applied && MONTH.test(asked)) {
      this.applied = asked;
      this.month.value = asked;
    }
    if (!this.month.value) this.month.value = today.slice(0, 7);
    return this.month.value;
  }
}

/** The month shown, kept while moving between tabs and budgets. */
const showing = new ShownMonth();
const shown = showing.month;

/** @param {{ id?: string, tab?: string }} p */
export default function Budgets({ id, tab }) {
  const fmt = useFormats();
  useTitle('Budgets');
  // `?month=YYYY-MM` opens that month (S12.2.6): a tour's link to a plan line or a move.
  const { query, route } = useLocation();
  showing.read(query.month, fmt.today());
  const current = TABS.some(([k]) => k === tab) ? /** @type {string} */ (tab) : 'month';
  useGuide('budgets-' + current);
  const list = useList('/budgets', {}, ['share']);
  const budgets = /** @type {any[]} */ (list.data);
  if (list.error) return html`<${Failed} error=${list.error} />`;
  if (!budgets) return html`<${Loading} lines=${6} />`;
  const [y, m] = fmt.today().split('-').map(Number);
  const now = new Date(y, m - 1, 1);
  const newBudget = () =>
    openDialog(BudgetDialog, {}).then(async (b) => {
      if (!b) return;
      // A plan from history first, when chosen (S7.1.5); the budget is made either way.
      if (b.estimate) {
        await openDialog(EstimateDialog, { b, month: monthKey(now), months: b.estimate });
      }
      list.reload();
      route(`/ui/budgets/${b.id}/month`);
    });
  if (!budgets.length) {
    if (current === 'categories') return html`<${CategoriesTab} />`;
    return html`
      <${Empty} action=${html`
        <button type="button" class="btn primary" onClick=${newBudget}>
                  <${Icon} name="plus" /> New Budget</button>
        <a class="btn" href="/ui/budgets/none/categories">Categories</a>
      `}>No budget yet</${Empty}>
    `;
  }
  const b = budgets.find((x) => x.id === id) || budgets[0];
  return html`
    <${PageHead}>
    <div class="toolbar">
      <${Select} style=${{ maxWidth: '180px' }} aria-label="Month" id="f-month"
        value=${shown.value} onChange=${(/** @type {string} */ v) => (shown.value = v)}
        options=${monthOptions(fmt.today(), shown.value)} />
      <${Select} style=${{ maxWidth: '220px' }} aria-label="Budget" id="f-budget"
        value=${b.id} onChange=${(/** @type {string} */ v) => route(`/ui/budgets/${v}/${current}`)}
        options=${budgets.map((x) => [
          x.id,
          `${x.name}${x.access.mine ? '' : ` (${x.ownerName})`}${x.active ? ' (active)' : ''}`,
        ])} />
      <button type="button" class="icon-btn" title="Refresh: work the month out again"
        aria-label="Refresh" data-help="refresh"
        onClick=${async () => {
          await api.post(`/budgets/${b.id}/refresh`, {}, { params: { month: shown.value } });
          changes.value = { ...changes.value, refresh: (changes.value.refresh || 0) + 1 };
          toast('Worked out again');
        }}><${Icon} name="refresh" /></button>
      <span class="spacer"></span>
      <button type="button" class="btn"
        onClick=${newBudget}><${Icon} name="plus" /> New Budget</button>
    </div>
    ${!b.active
      ? html`
        <div style=${{ marginBottom: '12px' }}>
          <${Attention} icon=${html`<${Icon} name="info" />`}
            actions=${html`
              <${Action} class="btn sm" why=${whyRead(b)} onClick=${() =>
                openDialog(MakeActiveDialog, { b, from: budgets.find((x) => x.active) }).then((x) =>
                  x && list.reload()
                )}>Make Active</${Action}>
              <a class="btn sm" href=${`/ui/budgets/${b.id}/compare`}>Compare</a>
            `}>Scenario · ${b.method === 'envelope' ? 'envelope' : 'tracking'}</${Attention}></div>
      `
      : null}
    <${Tabs} tabs=${TABS} current=${current} base=${`/ui/budgets/${b.id}`} />
    </${PageHead}>
    <${PageBody}>
    ${current === 'month'
      ? html`<${ThisMonth} b=${b} month=${shown.value} reloadList=${list.reload} />`
      : current === 'cash-flow'
      ? html`<${CashFlow} b=${b} month=${shown.value} />`
      : current === 'trends'
      ? html`<${Trends} b=${b} month=${shown.value} />`
      : current === 'reimbursements'
      ? html`<${Reimbursements} b=${b} />`
      : current === 'list'
      ? html`<${BudgetList} budgets=${budgets} reload=${list.reload} />`
      : current === 'categories'
      ? html`<${CategoriesTab} />`
      : current === 'review'
      ? html`<${Review} b=${b} />`
      : current === 'compare'
      ? html`<${Compare} b=${b} budgets=${budgets} month=${shown.value} />`
      : current === 'where'
      ? html`<${WhereMoneyIs} b=${b} month=${shown.value} />`
      : html`<${Recurring} b=${b} />`}
    </${PageBody}>
  `;
}

/** @param {{ b: any, month: string, reloadList: () => void }} p */
function ThisMonth({ b, month, reloadList }) {
  const res = useApi(`/budgets/${b.id}/month`, { month }, ['import', 'share', 'refresh']);
  const v = /** @type {any} */ (res.data);
  if (res.error) return html`<${Failed} error=${res.error} />`;
  if (!v) return html`<${Loading} lines=${6} />`;
  const spend = v.rows.filter((/** @type {any} */ r) => r.kind === 'expense' && !r.target);
  const reserveRows = v.rows.filter((/** @type {any} */ r) => r.target);
  const accts = useList('/accounts');
  const names = Object.fromEntries(
    (/** @type {any[]} */ (accts.data) || []).map((a) => [a.id, a.name]),
  );
  const income = v.rows.filter((/** @type {any} */ r) => r.kind === 'income');
  const saving = v.rows.filter((/** @type {any} */ r) => r.kind === 'savings');
  // The Spent card (S7.3.12): spending against the monthly lines and outside the plan, of what
  // those lines had available; yearly lines are compared with their year, named beside.
  const left = dec(v.left);
  const spentInMonth = dec(v.available).sub(left);
  const sort = async (/** @type {string} */ txnId) => {
    const [txn, accounts] = await Promise.all([
      api.get(`/transactions/${txnId}`),
      api.get('/accounts'),
    ]);
    const done = await openDialog(TransactionDialog, { txn, accounts: accounts.items });
    if (done) res.reload();
  };
  const edit = () => openDialog(PlanDialog, { b, month }).then((x) => x && res.reload());
  const estimate = () =>
    openDialog(EstimateDialog, { b, month, months: 6 }).then((x) => x && res.reload());
  // Moves are the budget's own setting; one who may not make them sees them off (S12.19.1).
  const canMove = !!b.moves;
  const moveWhy = whyNotAdd('BdgMv', b);
  // Every card the budget counts comes with its id, shared with the viewer or not, so its line
  // can be covered (S10.3.4).
  const moveTo = (/** @type {string} */ to = '') =>
    openDialog(MoveDialog, { b, month, rows: v.rows, to, cards: v.cards }).then((x) =>
      x && res.reload()
    );
  const envelope = b.method === 'envelope';
  const setAside = v.cards.reduce(
    (/** @type {any} */ s, /** @type {any} */ x) => s.add(dec(x.setAside)),
    dec('0'),
  );
  const notBacked = v.cards.reduce(
    (/** @type {any} */ s, /** @type {any} */ x) => s.add(dec(x.notBacked)),
    dec('0'),
  );
  const unmove = async (/** @type {any} */ m) => {
    await saveNow((d) => d.remove(d.load(MoveRec, { ...m, budgetId: b.id })));
    toast('Move deleted');
    res.reload();
  };
  const settings = () =>
    openDialog(BudgetSettingsDialog, { b }).then((x) => {
      if (x) {
        reloadList();
        res.reload();
      }
    });
  return html`
    ${envelope
      ? html`
        <div class="grid g3">
          <div class="card kpi" data-help="to-budget">
            <div class="label">To Budget</div>
            <div class=${'value amt' + (dec(v.toBudget).isNegative() ? ' down' : '')}>${money(
              v.toBudget,
              { cents: false },
            )}</div>
            <div class="delta dim">${dec(v.toBudget).isNegative()
              ? 'more is assigned than there is'
              : 'left to hand out'}${canMove
              ? html`
                ${' '}· <${Action} class="linklike" why=${moveWhy}
                  onClick=${() => moveTo()}>Assign</${Action}>
              `
              : null}</div>
          </div>
          <div class="card kpi">
            <div class="label">${msg.text('label.assigned-in', {
              month: monthLabel(month).split(' ')[0],
            })}</div>
            <div class="value amt">${money(dec(v.assigned).add(dec(v.assignedByMoves)), {
              cents: false,
            })}</div>
            <div class="delta dim">${msg.shown('label.assigned-by', {
              plan: v.assigned,
              moves: v.assignedByMoves,
            })}</div>
          </div>
          <div class="card kpi">
            <div class="label">Set Aside for Cards</div>
            <div class="value amt">${money(setAside, { cents: false })}</div>
            <div class=${'delta' + (notBacked.gt(0) ? ' down' : ' dim')}>${notBacked.gt(0)
              ? html`${shownMoney(String(notBacked))} owed, not backed`
              : 'every card backed'}</div>
          </div>
        </div>
      `
      : html`
        <div class="grid g3">
          <div class="card kpi">
            <div class="label">Income</div>
            <div class="value amt">${money(v.income, {
              cents: false,
            })}</div>
            <div class="delta dim">expected ${shownMoney(v.expectedIncome, { cents: false })}</div>
          </div>
          <div class="card kpi">
            <div class="label">Spent</div>
            <div class="value amt">${money(spentInMonth.toString(), {
              cents: false,
            })}</div>
            <div
              class="delta dim">${msg.shown('label.spent-of-available', {
                available: v.available,
                left: left.abs().toString(),
                over: left.isNegative() ? 'yes' : 'no',
                days: v.daysLeft || 0,
                yearly: dec(v.yearlySpent).gt(0) ? 'yes' : 'no',
                spent: v.yearlySpent ?? '0',
              })}</div>
          </div>
          <div class="card kpi">
            <div class="label">Saved</div>
            <div class="value amt">${money(v.saved, { cents: false })}</div>
          </div>
        </div>
      `}
    <div class="card mt">
      <h3>${envelope ? 'Envelopes' : 'Categories'}<span
      class="spacer"></span><span class="small dim" style=${{ fontWeight: 400 }}>${b.access.mine
        ? b.sharedWith ? msg.text('label.shared-with', { with: b.sharedWith }) : 'yours'
        : msg.text('label.owners-access', {
          owner: b.ownerName,
          access: b.access.writable ? 'write' : 'read',
        })}</span><${Action}
        class="btn sm" why=${whyNot(b, 'shareable')} onClick=${() =>
          openDialog(ShareDialog, { kind: 'budget', id: b.id, name: b.name }).then(
            reloadList,
          )}><${Icon} name="share" /> Share</${Action}>
      <${Action} class="btn sm" why=${whyRead(b)} onClick=${settings}>Settings</${Action}>
      <${Action} class="btn sm" why=${whyRead(b)} onClick=${estimate}>Estimate from
        History…</${Action}>
      <${Action} class="btn sm" why=${whyRead(b)} onClick=${edit}>Edit Plan</${Action}></h3>
      ${spend.length
        ? spend.map((/** @type {any} */ r) =>
          html`
            <${BudgetRow} r=${r} cover=${canMove ? () => moveTo(r.categoryId) : null}
              coverWhy=${moveWhy} />
          `
        )
        : html`<${Empty} action=${html`
          <${Action} class="btn sm" why=${whyRead(b)}
            onClick=${edit}>Plan It</${Action}>
        `}>Nothing planned this month</${Empty}>`}
      ${v.cards.length
        ? html`<h4 class="small dim mt">Cards</h4>${
          v.cards.map((/** @type {any} */ x) =>
            html`
              <div class="budget-row">
                <div>${x.name} <span class="pill">payment</span></div>
                <div class="bar"><i style=${{
                  width: `${
                    num(x.owed) > 0 ? Math.min(1, num(x.setAside) / num(x.owed)) * 100 : 100
                  }%`,
                }}></i></div>
                <div
                  class="num small amt">${money(x.setAside)} <span class="dim">${msg.text(
                    'label.set-aside-of-owed',
                    { owed: x.owed },
                  )}</span>${dec(x.notBacked).gt(0)
                    ? html`<div class="down">${
                      msg.shown('label.owed-not-backed', { owed: x.notBacked })
                    }</div>${
                      canMove
                        ? html`
                          <div>
                            <${Action} class="linklike" data-help="cover-from"
                              why=${moveWhy} onClick=${() =>
                                moveTo('card:' + x.accountId)}>Cover from…</${Action}></div>
                        `
                        : null
                    }`
                    : null}</div>
              </div>
            `
          )
        }`
        : null}
      ${reserveRows.length
        ? html`<h4 class="small dim mt">Reserves</h4>${
          reserveRows.map((/** @type {any} */ r) =>
            html`<${ReserveRow} r=${r} held=${names[r.heldInId]} />`
          )
        }`
        : null}
      ${v.unplanned.length
        ? html`<h4 class="small dim mt">Not in the Plan</h4>${
          v.unplanned.map((/** @type {any} */ u) =>
            html`
              <div class="budget-row">
                <div>${u.label}</div>
                <div></div>
                <div class="num small amt">${money(u.spent)}</div>
              </div>
            `
          )
        }`
        : null}
      ${saving.length
        ? html`<h4 class="small dim mt">Savings</h4>${
          saving.map((/** @type {any} */ r) => html`<${BudgetRow} r=${r} />`)
        }`
        : null}
      ${income.length
        ? html`<h4 class="small dim mt">Income</h4>${
          income.map((/** @type {any} */ r) =>
            html`
              <div class="budget-row">
                <div>${r.label}</div>
                <div class="bar"><i style=${{
                  width: `${Math.min(1, num(r.actual) / Math.max(1, num(r.planned))) * 100}%`,
                }}></i></div>
                <div class="num small amt">${money(r.actual)} <span class="dim">of ${money(
                  r.planned,
                  { cents: false },
                )}</span></div>
              </div>
            `
          )
        }`
        : null}
    </div>
    ${canMove || v.moves.length
      ? html`
        <div class="card mt"><h3>${msg.text('title.moves-in', {
          month: monthLabel(month).split(' ')[0],
        })}<span
          class="spacer"></span>${canMove
            ? html`<${Action} class="btn sm" why=${moveWhy} onClick=${() => moveTo()}><${Icon}
            name="plus" /> Move</${Action}>`
            : null}</h3>
          ${v.moves.length
            ? v.moves.map((/** @type {any} */ m) =>
              html`
                <div class="list-item">
                  <div class="grow">${shownMoney(m.amount)} from ${m.fromLabel} to ${m.toLabel}<div
                    class="small dim">${date(m.createdAt.slice(0, 10))} · ${m.byName}${m.note
                      ? ` · “${m.note}”`
                      : ''}</div></div>
                  <${RowActions} actions=${[
                    {
                      glyph: 'trash',
                      tip: 'Delete',
                      label: 'Delete the move',
                      tone: 'deny',
                      why: whyRead(b),
                      onClick: () => unmove(m).catch((e) => toast(e.message)),
                    },
                  ]} />
                </div>
              `
            )
            : html`<${Empty}>None this month</${Empty}>`}
        </div>
      `
      : null}
    ${v.moved.length
      ? html`
        <div class="card mt"><h3>Left or Entered the Budget</h3>
          ${v.moved.map((/** @type {any} */ m) =>
            m.transactionId
              ? html`
                <div class="list-item">
                  <div class="grow">${date(m.date)} · ${dec(m.amount).isNegative()
                    ? `${m.accountName} → ${m.otherAccountName}`
                    : `${m.otherAccountName} → ${m.accountName}`}<div class="small dim">${m.payee ||
                    'a transfer'}</div></div>
                  <span class="num amt">${money(m.amount)}</span>
                  <${RowActions} actions=${[
                    {
                      glyph: 'pencil',
                      tip: 'Sort',
                      asks: true,
                      help: 'sort',
                      onClick: () => sort(m.transactionId),
                    },
                  ]} />
                </div>
              `
              // An account not shared with the viewer: its rows added into one, no
              // transaction to sort (S7.1.1).
              : html`
                <div class="list-item">
                  <div class="grow">${m.accountName}<div class="small dim">${dec(m.amount)
                      .isNegative()
                    ? 'left the budget'
                    : 'entered the budget'}</div></div>
                  <span class="num amt">${money(m.amount)}</span>
                  <${RowActions} actions=${[
                    {
                      glyph: 'pencil',
                      tip: 'Sort',
                      asks: true,
                      help: 'sort',
                      why: NOT_SHARED_SORT,
                    },
                  ]} />
                </div>
              `
          )}
        </div>
      `
      : null}
    ${v.uncategorized
      ? html`<p class="small"><a class="pill warn" href="/ui/transactions?category=none"
        data-tip=${UNCATEGORIZED} aria-description=${UNCATEGORIZED}>${v.uncategorized} uncategorized</a></p>`
      : null}
  `;
}

/** @param {{ r: any, cover?: (() => void) | null, coverWhy?: string | null }} p */
function BudgetRow({ r, cover, coverWhy }) {
  const p = num(r.planned) > 0 ? num(r.actual) / num(r.planned) : 1;
  return html`
    <div class="budget-row">
      <div>${r.label}${r.cadence === 'year'
        ? html`${' '}<span class="pill">year</span>`
        : null}</div>
      <div class="bar" role="meter" aria-valuemin="0" aria-valuemax=${r.planned}
        aria-valuenow=${r
          .actual}
        aria-label=${r.label}><i class=${r.state === 'over'
          ? 'over'
          : r.state === 'near'
          ? 'warn'
          : ''} style=${{ width: `${Math.min(p, 1) * 100}%` }}></i></div>
      <div
        class="num small amt">${money(r.actual)} <span class="dim">of ${money(r.planned, {
          cents: false,
        })}</span>${r.state === 'over'
          ? html`${' '}<span class="pill bad">over</span>`
          : null}${r.state === 'over' && cover
          ? html`
            <div>
              <${Action} class="linklike" data-help="cover-from" why=${coverWhy}
                onClick=${cover}>Cover from…</${Action}></div>
          `
          : null}${num(r.moved)
          ? html`<div class="dim">${
            msg.shown('label.line-moved', {
              way: dec(r.moved).gt(0) ? 'in' : 'out',
              amount: dec(r.moved).abs().toString(),
            })
          }</div>`
          : null}${num(
            r.carried,
          )
          ? html`<div class="dim">${
            msg.shown('label.rolled-over', {
              way: dec(r.carried).gt(0) ? 'in' : 'out',
              amount: dec(r.carried).abs().toString(),
            })
          }</div>`
          : null}${r.fromPlan
          ? html`<div class="dim">planned by your <a href=${
            r.fromPlan === 'gifts' ? '/ui/gifts/plans' : '/ui/giving'
          }>${r.fromPlan === 'gifts' ? 'gift plans' : 'giving plan'}</a></div>`
          : null}${r.projectionName
          ? html`<div class="dim">${r.projectionName} assumes ${
            shownMoney(r.projectionMonthly, {
              cents: false,
            })
          }</div>`
          : null}</div>
    </div>
  `;
}

/**
 * The month's review (S7.14): last month's loose ends, each with its action; Mark reviewed, and
 * a reviewed month flagged when its figures later change. Months are never locked.
 * @param {{ b: any }} p
 */
function Review({ b }) {
  const fmt = useFormats();
  const [y, m] = fmt.today().split('-').map(Number);
  const [month, setMonth] = useState(monthKey(new Date(y, m - 2, 1)));
  const res = useApi(`/budgets/${b.id}/review`, { month }, ['import', 'refresh']);
  const v = /** @type {any} */ (res.data);
  const mark = useSubmit(async () => {
    await api.post(`/budgets/${b.id}/review`, { month: month + '-01' });
    toast(msg.text('result.month-reviewed', { month: monthLabel(month) }));
    res.reload();
  });
  if (res.error) return html`<${Failed} error=${res.error} />`;
  if (!v) return html`<${Loading} lines=${5} />`;
  const write = b.access.writable;
  const months = Array.from({ length: 12 }, (_, i) => monthKey(new Date(y, m - 2 - i, 1)));
  // An overspent line is covered by a move in the month reviewed (S7.14, S7.11.1): Move Money
  // opens on that month's figures, the line where the money goes. Moves are the budget's own
  // setting; one who may not make them sees Cover From… off (S12.19.1). What is to move has no
  // action: that transfer is made at the bank (S7.10.4).
  const moveWhy = whyNotAdd('BdgMv', b);
  const cover = async (/** @type {string} */ to) => {
    const mv = await api.get(`/budgets/${b.id}/month`, { month });
    const done = await openDialog(MoveDialog, { b, month, rows: mv.rows, to, cards: mv.cards });
    if (done) res.reload();
  };
  return html`
    <div class="toolbar">
      <${Select} style=${{ maxWidth: '180px' }} aria-label="Month reviewed"
        id="f-month-reviewed" value=${month} onChange=${setMonth}
        options=${months.map((x) => [x, monthLabel(x)])} />
      <span class="spacer"></span><${Action} class="btn primary" disabled=${mark.busy}
        why=${write ? null : READ_ONLY} onClick=${() => mark.run().catch(() => {})}><${Icon}
        name="check" /> ${v.reviewed ? 'Review Again' : 'Mark Reviewed'}</${Action}>
    </div>
    ${v.reviewed
      ? html`
        <div style=${{ marginBottom: '12px' }}>${v.reviewed.changes.length
          ? html`<${Attention} icon=${html`<${Icon} name="alert" />`}>Changed since reviewed:${' '}
            ${v.reviewed.changes.join('; ')}</${Attention}>`
          : html`<${StatePill} tone="ok" why=${`Reviewed ${
            date(v.reviewed.at.slice(0, 10))
          } by ${v.reviewed.byName}`}><${Icon} name="check" /> Reviewed</${StatePill}>`}</div>
      `
      : null}
    <div class="card"><h3>${monthLabel(month)}</h3>
      ${v.overspent.map((/** @type {any} */ o) =>
        html`
          <div
            class="list-item"><${Icon} name="alert" /><div class="grow">${o.label} was ${shownMoney(
              o.over,
            )} over</div>${b.moves
              ? html`
                <${RowActions} actions=${[
                  {
                    glyph: 'move',
                    tip: 'Cover From',
                    asks: true,
                    help: 'cover-from',
                    why: moveWhy,
                    onClick: () => cover(o.categoryId).catch((e) => toast(e.message)),
                  },
                ]} />
              `
              : null}</div>
        `
      )}
      ${v.toMove.map((/** @type {any} */ x) =>
        html`
          <div
            class="list-item">
            <${Icon} name="sync" />
            <div class="grow">${msg.shown('label.review-to-move', {
              amount: dec(x.toMove).abs().toString(),
              way: x.fromName ? 'between' : dec(x.toMove).gt(0) ? 'to' : 'back',
              from: x.fromName ?? '',
              account: x.accountName,
            })}</div>
          </div>
        `
      )}
      ${v.uncategorized
        ? html`
          <div
            class="list-item"><${Icon} name="tx" /><div class="grow">${msg.text(
              'label.uncategorized-count',
              { n: v.uncategorized },
            )}</div><a
                    href="/ui/transactions?category=none">Sort</a></div>
        `
        : null}
      ${v.moved
        ? html`
          <div
            class="list-item"><${Icon} name="link" /><div class="grow">${msg.text(
              'label.transfers-without-category',
              { n: v.moved },
            )}</div><a
                    href=${`/ui/budgets/${b.id}/month`}>Sort</a></div>
        `
        : null}
      ${v.toBudget != null && !dec(v.toBudget).isZero()
        ? html`
          <div
            class="list-item"><${Icon} name="info" /><div class="grow">${msg.shown(
              'label.left-in-to-budget',
              { amount: v.toBudget },
            )}</div><a href=${`/ui/budgets/${b.id}/month`}>Assign</a></div>
        `
        : null}
      ${!v.overspent.length && !v.toMove.length && !v.uncategorized && !v.moved &&
          (v.toBudget == null || dec(v.toBudget).isZero())
        ? html`<${Empty}>${
          msg.text('label.nothing-left-to-do', { month: monthLabel(month) })
        }</${Empty}>`
        : null}
    </div>
    ${v.history.length
      ? html`
        <div class="card mt"><h3>Months Reviewed</h3>
          ${v.history.map((/** @type {any} */ h) =>
            html`
              <div class="list-item">
                <div
                  class="grow">${monthLabel(h.month.slice(0, 7))}${h
                      .changes.length
                    ? html`${' '}<${StatePill} tone="warn" why="It changed after it was reviewed.">changed</${StatePill}>`
                    : null}<div class="small dim">reviewed ${date(h.at.slice(0, 10))} by ${h
                    .byName}${h.changes.length ? ` · ${h.changes.join('; ')}` : ''}</div></div>
              </div>
            `
          )}
        </div>
      `
      : null}
  `;
}

/**
 * The budgets the user can see: the one they follow, and the scenarios beside it (S7.12).
 * @param {{ budgets: any[], reload: () => void }} p
 */
function BudgetList({ budgets, reload }) {
  const { route } = useLocation();
  const active = budgets.find((x) => x.active);
  const item = (/** @type {any} */ x) =>
    html`
      <div class="list-item wraps">
        <div
          class="grow"><span class="row-name">${x
            .name}</span> <span class="pill">${x.method === 'envelope'
            ? 'Envelope'
            : 'Tracking'}</span>${x.active ? html`${' '}<span class="pill ok">active</span>` : null}
          <div class="row-more">${msg.text('label.accounts-count', {
            n: x.accountIds.length,
          })}${x.reserves ? ' · reserves' : ''}${x.moves ? ' · moves' : ''} · ${x.access.mine
            ? (x.sharedWith ? msg.text('label.shared-with', { with: x.sharedWith }) : 'yours')
            : msg.text('label.owners', { owner: x.ownerName })}</div></div>
        <a href=${`/ui/budgets/${x.id}/month`}>Open</a>
        <${RowActions} actions=${[
          // The active budget has nothing to make active: its place is kept (S12.20.19.2).
          x.active ? null : {
            glyph: 'star',
            tip: 'Make Active',
            asks: true,
            onClick: () =>
              openDialog(MakeActiveDialog, { b: x, from: active }).then((y) => y && reload()),
          },
          {
            glyph: 'copy',
            tip: 'Copy as Scenario',
            asks: true,
            onClick: () =>
              openDialog(CopyDialog, { b: x }).then((y) => {
                if (!y) return;
                reload();
                route(`/ui/budgets/${y.id}/month`);
              }),
          },
        ]} />
      </div>
    `;
  return html`
    <div class="grid g2">
      <div class="card"><h3>Active</h3>
        ${active ? item(active) : html`<${Empty}>None</${Empty}>`}</div>
      <div class="card"><h3>Scenarios</h3>
        ${budgets.filter((x) => !x.active).map(item)}
        ${budgets.some((x) => !x.active) ? null : html`<${Empty}>None yet</${Empty}>`}</div>
    </div>
  `;
}

/** The user's own record, as Make active sets the budget they follow (S7.12.1). */
class FollowRec extends Record {
  /** @override */
  static prefix = 'User';
  /** @override */
  static fields = FIELDS.UserRecord;
}

/**
 * Make a budget the one the user follows (S7.12.1): nothing is rewritten.
 * @param {{ close: (v?: any) => void, b: any, from?: any }} p
 */
function MakeActiveDialog({ close, b, from }) {
  useDialogGuide('dialog-make-active');
  const save = useSubmit(async () => {
    const me = await api.get('/profile');
    const was = { id: me.id, version: me.version, activeBudgetId: me.activeBudgetId };
    await saveOne(FollowRec, was, { activeBudgetId: b.id });
    toast(msg.text('result.budget-followed', { name: b.name }));
    close(true);
  });
  return html`
    <${Dialog} title="Make This Budget Active?" close=${close}
      onSubmit=${() => save.run().catch(() => {})}
      footer=${html`
        <button type="button" class="btn" data-cancel>Cancel</button><button class="btn primary"
          disabled=${save.busy}>Make Active</button>
      `}>
      <p style=${{ marginTop: 0 }}><b>${b.name}</b> becomes the budget you follow${from
        ? html`, in place of <b>${from.name}</b>, which stays as a scenario`
        : ''}.</p>
      <${FormError} error=${save.error} />
      </${Dialog}>
  `;
}

/**
 * Copy as scenario (S7.12.4): the same accounts and plan, in the method chosen.
 * @param {{ close: (v?: any) => void, b: any }} p
 */
function CopyDialog({ close, b }) {
  useDialogGuide('dialog-copy');
  const [name, setName] = useState(
    `${b.name}, ${b.method === 'envelope' ? 'tracking' : 'envelope'}`,
  );
  const [method, setMethod] = useState(b.method === 'envelope' ? 'tracking' : 'envelope');
  const [withMoves, setWithMoves] = useState(true);
  const save = useSubmit(async () => {
    const out = await api.post(`/budgets/${b.id}/copy`, { name, method, withMoves }, {
      idempotent: true,
    });
    toast('Copied as a scenario');
    close(out);
  });
  return html`
    <${Dialog} title="Copy as Scenario" close=${close} onSubmit=${() => save.run().catch(() => {})}
      footer=${html`
        <button type="button" class="btn" data-cancel>Cancel</button><button class="btn primary"
          disabled=${save.busy}>Copy</button>
      `}>
      <${Field} label="Name" error=${errAt(save.error, 'name')}>
        <${Input} value=${name} onInput=${setName} required />
        </${Field}>
        <${Field} label="Method" error=${errAt(save.error, 'method')}>
          <${Select} value=${method} onChange=${setMethod} options=${METHODS} />
          </${Field}>
          <${SwitchRow} label="Bring this month's moves" on=${withMoves} onChange=${setWithMoves} />
          <${FormError} error=${save.error} shown=${['name', 'method']} />
          </${Dialog}>
  `;
}

/**
 * The budget beside another, per category, for a month or the year to it (S7.12.3).
 * @param {{ b: any, budgets: any[], month: string }} p
 */
function Compare({ b, budgets, month }) {
  const others = budgets.filter((x) => x.id !== b.id);
  const [other, setOther] = useState(
    (others.find((x) => x.active) || others[0])?.id || '',
  );
  const [span, setSpan] = useState('month');
  const res = useApi(other ? `/budgets/${b.id}/compare` : '', { other, month, span });
  const v = /** @type {any} */ (res.data);
  if (!others.length) {
    return html`<${Empty}>Only one budget so far</${Empty}>`;
  }
  const otherName = others.find((x) => x.id === other)?.name || '';
  // A side's Left: a reserve's balance (S7.12.3), else what is available less what was spent.
  const leftOf = (/** @type {any} */ a, /** @type {any} */ s, /** @type {any} */ held) =>
    held != null ? dec(held) : a == null ? null : dec(a).sub(dec(s));
  const sides = (/** @type {any} */ r) => [
    [r.available, r.spent, leftOf(r.available, r.spent, r.balance), r.balance != null],
    [
      r.otherAvailable,
      r.otherSpent,
      leftOf(r.otherAvailable, r.otherSpent, r.otherBalance),
      r.otherBalance != null,
    ],
  ];
  const differs = (/** @type {any} */ r) =>
    ['available', 'spent', 'balance'].some((k) => {
      const o = 'other' + k[0].toUpperCase() + k.slice(1);
      return (r[k] == null) !== (r[o] == null) || (r[k] != null && !dec(r[k]).eq(dec(r[o])));
    });
  const amt = (/** @type {any} */ v, /** @type {boolean} */ signed = false) =>
    v == null ? '—' : html`<${Amt} v=${String(v)} signed=${signed} />`;
  const sum = (/** @type {any[]} */ rows, /** @type {number} */ k, /** @type {number} */ i) =>
    rows.reduce((t, r) => (sides(r)[k][i] == null ? t : t.add(dec(sides(r)[k][i]))), Dec.of(0));
  return html`
    <div class="toolbar">
      <span class="small dim">${b.name} beside</span>
      <${Select} style=${{ maxWidth: '220px' }} aria-label="Compared with" id="f-compared-with"
        value=${other} onChange=${setOther} options=${others.map((x) => [x.id, x.name])} />
      <${Select} style=${{ maxWidth: '160px' }} aria-label="Range" id="f-range"
        value=${span} onChange=${setSpan} options=${[
          ['month', monthLabel(month)],
          ['year', msg.text('label.year-to-month', { month: monthLabel(month).split(' ')[0] })],
        ]} />
    </div>
    ${res.error
      ? html`<${Failed} error=${res.error} />`
      : !v
      ? html`<${Loading} lines=${6} />`
      : html`
        <div class="card" style=${{ padding: '4px 8px' }}>
          <${ListGrid} label="Budgets compared" name="budgets-compared" rows=${v.rows}
            foot=${[{ total: true }]} rowKey=${(/** @type {any} */ r) => r.label}
            columns=${[
              {
                id: 'line',
                header: 'Line',
                grow: true,
                value: (/** @type {any} */ r) => r.label,
                filter: { kind: 'text', value: (/** @type {any} */ r) => r.label },
                cell: (/** @type {any} */ r) =>
                  r.total ? html`<b>Total</b>` : html`${r.label}${
                    r.balance != null ||
                      r.otherBalance != null
                      ? html`${' '}<span class="pill">reserve</span>`
                      : null
                  }${
                    differs(r)
                      ? html`
                        ${' '}<${StatePill} tone="warn"
                          why="The two budgets part on this line.">differs</${StatePill}>
                      `
                      : null
                  }`,
              },
              ...[0, 1].flatMap((k) =>
                [[0, `${k ? otherName : b.name}: Available`], [1, 'Spent'], [2, 'Left']].map((
                  [i, header],
                ) => ({
                  id: `${k}-${i}`,
                  header,
                  width: 140,
                  num: true,
                  value: (/** @type {any} */ r) => asNumber(sides(r)[k][i]),
                  cell: (/** @type {any} */ r) =>
                    r.total
                      ? html`<b>${amt(sum(v.rows, k, Number(i)), i === 2)}</b>`
                      : i === 2 && !sides(r)[k][3]
                      ? amt(sides(r)[k][2], true)
                      : amt(sides(r)[k][i]),
                }))
              ),
            ]} />
        </div>
        <div class="kv mt">
          ${[[b.name, v.toBudget], [otherName, v.otherToBudget]].map(([name, x]) =>
            html`
              <div>
                <div class="k">${name}: To Budget</div>
                <div class="v">${x == null
                  ? html`<span class="dim" data-tip="A tracking budget has none">none</span>`
                  : html`<${Amt} v=${x} signed />`}</div>
              </div>
            `
          )}
        </div>
      `}
  `;
}

/**
 * A move (S7.11): an amount from one category, a reserve among them, to another for the month;
 * in an envelope budget, from or to To Budget.
 * @param {{ close: (v?: any) => void, b: any, month: string, rows: any[], to: string,
 *   cards?: any[] }} p
 */
function MoveDialog({ close, b, month, rows, to, cards = [] }) {
  useDialogGuide('dialog-move');
  const planned = rows.filter((r) => !r.fromPlan && r.kind !== 'income');
  const left = (/** @type {any} */ r) => dec(r.target ? r.balance : r.remaining);
  const envelope = b.method === 'envelope';
  const sources = planned.filter((r) => left(r).gt(0) && r.categoryId !== to).sort((x, y) =>
    left(y).sub(left(x)).isNegative() ? -1 : 1
  );
  const start = to || planned.find((r) => r.state === 'over')?.categoryId || '';
  const f = useDraft((draft) => {
    const over = planned.find((r) => r.categoryId === start);
    const card = cards.find((x) => 'card:' + x.accountId === start);
    const mv = draft.add(MoveRec, {
      budgetId: b.id,
      month: month + '-01',
      fromCategoryId: sources[0]?.categoryId || null,
      toCategoryId: start && !start.startsWith('card:') ? start : null,
      cardId: start.startsWith('card:') ? start.slice(5) : null,
      note: null,
    });
    const amount = card
      ? card.notBacked
      : over && over.state === 'over'
      ? dec(over.remaining).abs()
      : null;
    if (amount != null) mv.set('amount', Dec.of(amount));
  }, []);
  const rec = /** @type {MoveRec | undefined} */ (f.draft?.records[0]);
  const from = rec?.get('fromCategoryId') || '';
  const dest = rec?.get('cardId') ? 'card:' + rec.get('cardId') : rec?.get('toCategoryId') || '';
  const label = (/** @type {any} */ r) =>
    `${r.label}${r.target ? ' (reserve)' : ''}: ${money(left(r).abs())} ${
      left(r).isNegative() ? 'over' : 'left'
    }`;
  // An option naming what is left or over: its name alone, and the amount, for privacy mode
  // (S12.3).
  const option = (/** @type {any} */ r) => [r.categoryId, label(r), {
    name: `${r.label}${r.target ? ' (reserve)' : ''}`,
    amount: String(left(r).abs()),
  }];
  return html`
    <${DraftDialog} f=${f} title=${`Move Money: ${monthLabel(month)}`} close=${close}
      what="This move" done="Moved">
      ${rec
        ? html`
          <div class="row">
            <${Field} label="From" error=${rec.error('fromCategoryId')}>
              <${Select} value=${from} onChange=${(/** @type {string} */ v) =>
                rec.set('fromCategoryId', v || null)} options=${[
                ...(envelope ? [['', 'To Budget']] : []),
                ...sources.map(option),
              ]} />
              </${Field}>
              <${Field} label="To" error=${rec.error('toCategoryId') || rec.error('cardId')}>
                <${Select} value=${dest} onChange=${(/** @type {string} */ v) => {
                  rec.set('toCategoryId', v && !v.startsWith('card:') ? v : null);
                  rec.set('cardId', v.startsWith('card:') ? v.slice(5) : null);
                }} options=${[
                  ...(envelope ? [['', 'To Budget']] : [['', 'Choose a category']]),
                  ...planned.filter((r) => r.categoryId !== from).map(option),
                  ...cards.map((x) => [
                    'card:' + x.accountId,
                    msg.text('label.card-payment-not-backed', {
                      card: x.name,
                      amount: x.notBacked,
                    }),
                    { name: msg.text('label.card-payment', { card: x.name }), amount: x.notBacked },
                  ]),
                ]} />
                </${Field}>
                </div>
                <${RecField} rec=${rec} name="amount" label="Amount to move" />
                <${RecField} rec=${rec} name="note" label="Note" />
                <p class="small dim">For ${monthLabel(month)} only.</p>
        `
        : null}
    </${DraftDialog}>
  `;
}

/**
 * A reserve's month (S7.10): its balance against its target, what was put in, spent and moved.
 * @param {{ r: any, held?: string }} p
 */
function ReserveRow({ r, held }) {
  const p = num(r.target) > 0 ? Math.max(0, num(r.balance)) / num(r.target) : 0;
  return html`
    <div class="budget-row">
      <div>${r.label} <span class="pill">reserve</span></div>
      <div class="bar" role="meter" aria-valuemin="0" aria-valuemax=${r.target}
        aria-valuenow=${r.balance}
        aria-label=${r.label}><i class=${r.state === 'over' ? 'over' : ''} style=${{
          width: `${Math.min(p, 1) * 100}%`,
        }}></i></div>
      <div class="num small amt">${money(r.balance, { cents: false })} <span class="dim">of ${money(
        r.target,
        { cents: false },
      )}</span>${r.state === 'funded'
        ? html`${' '}<span class="pill ok">Funded</span>`
        : html`<span class="dim" style=${{ marginLeft: '4px' }}>${Math.round(p * 100)}%</span>`}
        <div class="dim">${msg.text('label.reserve-put-in', {
          put: dec(r.putIn).gt(0) ? 'yes' : 'no',
          putIn: r.putIn ?? '0',
          spent: dec(r.actual).gt(0) ? 'yes' : 'no',
          actual: r.actual ?? '0',
          moved: num(r.moved) ? (dec(r.moved).gt(0) ? 'in' : 'out') : 'none',
          amount: dec(r.moved ?? '0').abs().toString(),
        })}</div>
        <div class="dim">in ${held || "the budget's accounts"}</div></div>
    </div>
  `;
}

/**
 * Where the money is (S7.10.4): each account reserves are held in, what is to move there or
 * back, the money landed there waiting to be given, and each card's payments.
 * @param {{ b: any, month: string }} p
 */
function WhereMoneyIs({ b, month }) {
  const res = useApi(`/budgets/${b.id}/where`, { month }, ['import', 'refresh']);
  // Giving landed money or keeping it as the account's own is a move: one who may not make
  // moves sees them off, saying why (S12.19.1).
  const moveWhy = whyNotAdd('BdgMv', b);
  const w = /** @type {any} */ (res.data);
  if (res.error) return html`<${Failed} error=${res.error} />`;
  if (!w) return html`<${Loading} lines=${6} />`;
  if (!w.heldIn.length && !w.cards.length) {
    return html`<${Empty}>No reserve held in an account, and no card</${Empty}>`;
  }
  // What landed in an account not shared with the viewer comes with no transaction: it is
  // shown, not theirs to give or keep, its actions off (S7.1.1). A transfer in kept as the account's own:
  // a move to no category (S7.10.4).
  const keepOwn = async (/** @type {any} */ x) => {
    try {
      await saveNow((d) =>
        d.add(LandedRec, {
          budgetId: b.id,
          month: x.date,
          transactionId: x.transactionId,
          amount: String(x.amount),
        })
      );
      toast("Kept as the account's own");
      res.reload();
    } catch (e) {
      toast(/** @type {any} */ (e).message);
    }
  };
  // A row of an account not shared with the viewer has no date or payee: its rows are added
  // into one (S7.1.1).
  const what = (/** @type {any} */ x, /** @type {string} */ word) =>
    x.date ? `${x.payee || word}, ${date(x.date)}` : 'in all';
  const assign = (/** @type {any} */ h, /** @type {any} */ x) =>
    openDialog(AssignDialog, { b, h, landed: x, month }).then((y) => y && res.reload());
  return html`
    <div class="grid g2">${w.heldIn.map((/** @type {any} */ h) =>
      html`
        <div class="card"><h3>${h.accountName}<span class="spacer"></span><span class="small dim"
          style=${{ fontWeight: 400 }}>reserves are held here</span></h3>
          ${h.reserves.map((/** @type {any} */ r) =>
            html`<div class="list-item"><span class="grow">${r.label}</span><span
              class="amt">${money(r.balance)}</span></div>`
          )}
          <div class="list-item"><b class="grow">The reserves</b><b class="amt">${money(
            h.total,
          )}</b></div>
          <div class="list-item"><span class="grow dim">Moved in from the budget's accounts</span><span
            class="amt">${money(h.movedIn)}</span></div>
          ${dec(h.reservesFlow).isZero()
            ? null
            : html`<div class="list-item"><span class="grow dim">Spent or refunded from here in their
              categories</span><span class="amt">${money(h.reservesFlow)}</span></div>`}
          ${dec(h.given).gt(0)
            ? html`<div class="list-item"><span class="grow dim">Landed money given to them</span><span
              class="amt">${money(h.given)}</span></div>`
            : null}
          ${h.transfers.map((/** @type {any} */ x) =>
            html`
              <div
                class="list-item"><span class="grow">${x.kept
                  ? "Kept as the account's own"
                  : 'Moved in'}<div class="small dim">${shownMoney(x.amount)} ${what(
                    x,
                    'a transfer',
                  )}</div></span>${x.kept ? null : html`
                  <${RowActions} actions=${[
                    {
                      glyph: 'bank',
                      tip: "Keep as Account's Own",
                      help: 'keep-own',
                      why: x.transactionId ? moveWhy : NOT_SHARED_KEEP,
                      onClick: () => keepOwn(x),
                    },
                  ]} />
                `}</div>
            `
          )}
          ${h.unassigned.map((/** @type {any} */ x) =>
            html`
              <div
                class="list-item"><span class="grow">Unassigned<div class="small dim">${shownMoney(
                  x.free,
                )} ${what(x, 'landed')}</div></span><${RowActions} actions=${[
                  {
                    glyph: 'target',
                    tip: 'Assign',
                    asks: true,
                    help: 'unassigned',
                    why: x.transactionId ? moveWhy : NOT_SHARED_ASSIGN,
                    onClick: () => assign(h, x),
                  },
                ]} /></div>
            `
          )}
          <div class="list-item"><span class="grow dim">The account's balance${dec(h.balance).lt(
              dec(h.total),
            )
            ? html`<div class="small down" data-help="shortfall">${
              msg.shown('label.short-of-reserves', {
                amount: dec(h.total).sub(dec(h.balance)).toString(),
              })
            }</div>`
            : null}</span><span class="amt">${money(h.balance)}</span></div>
          ${h.limit
            ? html`
              <div
                class="list-item"><span class="grow dim">Withdrawals this month</span>${h
                  .withdrawals} of ${h.limit} allowed</div>
            `
            : null}
          ${w.sayToMove
            ? h.between.map((/** @type {any} */ x) =>
              html`
                <div class="notice warn mt">
                  <${Icon} name="alert" />
                  <div>${msg.shown('note.reserve-between', {
                    amount: x.amount,
                    from: x.fromName,
                    to: x.toName,
                  })}</div>
                </div>
              `
            )
            : null}
          ${!w.sayToMove
            ? html`
              <div class="mt">
                <${StatePill}
                  why="These are this scenario's own figures: only the active budget says what to move."
                >scenario</${StatePill}></div>
            `
            : dec(h.toMove).isZero() && h.between.length
            ? null
            : dec(h.toMove).isZero()
            ? html`
              <div class="mt">
                <${StatePill} tone="ok" why="The reserves' money is here."
                >backed</${StatePill}></div>
            `
            : html`
              <div class="notice warn mt">
                <${Icon} name="alert" />
                <div>${msg.shown('note.reserve-to-move', {
                  amount: dec(h.toMove).abs().toString(),
                  way: dec(h.toMove).gt(0) ? 'in' : 'back',
                  named: h.movedFromName ? 'yes' : 'no',
                  from: h.movedFromName ?? '',
                  account: h.accountName,
                  over: h.overLimit ? 'yes' : 'no',
                  nth: (h.withdrawals ?? 0) + 1,
                  limit: h.limit ?? 0,
                })}</div>
              </div>
            `}
        </div>
      `
    )}
    ${w.cards.map((/** @type {any} */ c) =>
      html`
        <div class="card"><h3>${c.accountName}<span class="spacer"></span><span class="small dim"
          style=${{ fontWeight: 400 }}>${c.paidFromName
            ? msg.text('label.paid-from', { account: c.paidFromName })
            : 'no payments yet'}</span></h3>
          <div class="list-item"><span class="grow dim">Owed</span><span class="amt">${money(
            c.owed,
          )}</span></div>
          <div class="list-item"><span class="grow dim">Paid this month</span><span
            class="amt">${money(c.paid)}</span></div>
          ${!dec(c.charges).isZero()
            ? html`<div class="list-item"><span class="grow dim">Interest and fees</span><span
              class="amt">${money(c.charges)}</span></div>`
            : null}
        </div>
      `
    )}</div>
  `;
}

/**
 * Landed money given as a move (S7.10.5): to a reserve held where it landed, or to no
 * category, kept as the account's own. Its month is the transaction's.
 */
class LandedRec extends Record {
  /** @override */
  static prefix = 'BdgMv';
  /** @override */
  static fields = FIELDS.MoveRecord;
  /** @override */
  static defaults = { fromCategoryId: null, toCategoryId: null, cardId: null, note: null };
}

/** Whether a line gives nothing: empty, or zero. @param {any} v */
const nothing = (v) => {
  try {
    return v == null || v === '' || dec(v).isZero();
  } catch {
    return false;
  }
};

/**
 * Landed money given to the reserves held where it landed, a line each, or kept as the
 * account's own (S7.10.5): a move for each line given something, saved together, in the
 * month shown, whatever month it landed in.
 * @param {{ close: (v?: any) => void, b: any, h: any, landed: any, month: string }} p
 */
function AssignDialog({ close, b, h, landed, month }) {
  useDialogGuide('dialog-assign');
  const free = String(landed.free);
  const f = useDraft((draft) => {
    const base = {
      budgetId: b.id,
      month: month + '-01',
      transactionId: landed.transactionId,
    };
    const shares = spreadByBalance(free, h.reserves);
    h.reserves.forEach((/** @type {any} */ r, /** @type {number} */ i) =>
      draft.add(LandedRec, { ...base, toCategoryId: r.categoryId, amount: shares[i] })
    );
    draft.add(LandedRec, { ...base, toCategoryId: null, amount: '0' });
  }, [landed.transactionId]);
  const lines = /** @type {LandedRec[]} */ (f.draft?.records || []);
  const spread = () => {
    const shares = spreadByBalance(free, h.reserves);
    lines.forEach((r, i) => r.set('amount', i < shares.length ? shares[i] : '0'));
  };
  // A line given nothing makes no move.
  const before = () => {
    for (const r of lines) {
      if (nothing(r.get('amount'))) {
        if (!r.removed) f.draft?.remove(r);
      } else if (r.removed) f.draft?.unremove(r);
    }
    if (lines.every((r) => r.removed)) return false;
  };
  let given = dec(0);
  for (const r of lines) {
    try {
      given = given.add(dec(r.get('amount') || 0));
    } catch { /* typed, not yet a number */ }
  }
  return html`
    <${DraftDialog} f=${f} title="Assign Landed Money" close=${close} what="This assignment"
      done="Assigned" before=${before}>
      <p style=${{ marginTop: 0 }}>${shownMoney(landed.amount)} ${landed.payee || 'landed'} in ${h
        .accountName} on ${date(landed.date)}.</p>
      ${lines.length
        ? html`
          ${h.reserves.map((/** @type {any} */ r, /** @type {number} */ i) =>
            html`
              <${RecField} rec=${lines[i]} name="amount" label=${r.label}
                id=${'assign-' + r.categoryId} help="reserve" />
            `
          )}
          <${RecField} rec=${lines[lines.length - 1]} name="amount"
            label="Kept as the account's own" id="assign-own" help="own" />
          <div
            class="toolbar"><span class="small dim">${shownMoney(String(given))} of ${shownMoney(
              free,
            )} given</span><span class="spacer"></span><button
            type="button" class="btn sm" onClick=${spread}>Spread by Balance</button></div>
        `
        : null}
    </${DraftDialog}>
  `;
}

/** @param {{ b: any, month: string }} p */
function CashFlow({ b, month }) {
  const res = useApi(`/budgets/${b.id}/cash-flow`, { month });
  const f = /** @type {any} */ (res.data);
  if (res.error) return html`<${Failed} error=${res.error} />`;
  if (!f) return html`<${Loading} lines=${6} />`;
  return html`
    <div class="card"><h3>${monthLabel(month)}: Where the Money Went</h3>
      ${f.sources.length || f.uses.length
        ? html`
          <${FlowChart} label=${`Cash flow, ${monthLabel(month)}`} sources=${f.sources}
            uses=${f.uses} />
        `
        : html`<${Empty}>No categorized income or spending this month</${Empty}>`}
      <p class="small dim">In ${shownMoney(f.income)} · out ${shownMoney(f.spending)}</p>
    </div>
  `;
}

/** @param {{ b: any, month: string }} p */
function Trends({ b, month }) {
  const cats = useList('/categories');
  const [category, setCategory] = useState('');
  const res = useList(`/budgets/${b.id}/trends`, { month, category: category || undefined });
  const t = /** @type {any[]} */ (res.data);
  const options = /** @type {[string, string][]} */ ([
    ['', 'All spending'],
    ...(/** @type {any[]} */ (cats.data) || []).filter((c) => c.kind === 'expense').map((
      c,
    ) => [c.id, c.path]),
  ]);
  return html`
    <div class="card"><h3>Spending by Month<span class="spacer"></span>
      <${Select} style=${{ maxWidth: '220px' }} aria-label="Category" id="f-category"
        value=${category} onChange=${setCategory} options=${options} /></h3>
      ${res.error
        ? html`<${Failed} error=${res.error} />`
        : !t
        ? html`<${Loading} lines=${6} />`
        : html`
          <${BarChart} label="Planned and actual spending by month"
            periods=${t.map((p) =>
              new Date(p.month + 'T12:00:00').toLocaleDateString('en-US', { month: 'short' })
            )}
            series=${[
              { name: 'Planned', color: '--border-strong', values: t.map((p) => p.planned) },
              { name: 'Actual', color: '--c8', values: t.map((p) => p.actual) },
            ]} />
        `}
    </div>
  `;
}

/**
 * Rows keyed by their place: an account not shared with the viewer gives rows with no ids
 * (S7.1.1).
 * @param {any[]} rows
 */
const keyed = (rows) => rows.map((r, i) => ({ ...r, key: String(i) }));

/** How far the last one was from the usual amount, in words, a fraction of it. @param {any} r */
const changedBy = (r) =>
  msg.text('label.recurring-changed-by', {
    by: Math.abs(num(r.lastAmount) / num(r.usual) - 1),
    way: dec(r.lastAmount).abs().gt(dec(r.usual).abs()) ? 'higher' : 'lower',
  });

/**
 * A recurring row's payee and account; an account not shared with the viewer is a row, by its
 * name, of what its series of money in come to a month, and one of its money out (S7.5.3). The
 * linked window draws it alike.
 * @param {any} r
 */
export const recurringPayee = (r) =>
  r.payee == null
    ? html`
      <div>${r.accountName} <${StatePill}
          why=${msg.text('state.recurring-not-shared', {
            way: dec(r.usual).lt(0) ? 'out' : 'in',
          })}>not shared</${StatePill}></div>
    `
    : html`<div>${r.payee}<div class="small dim">${r.accountName}</div></div>`;

/** What is recurring (S7.5), on the grid (S12.20, #932). */
const RECURRING_COLUMNS = [
  {
    id: 'payee',
    header: 'Payee',
    width: 260,
    grow: true,
    sortable: true,
    value: (/** @type {any} */ r) => r.payee ?? r.accountName,
    filter: { kind: 'text', value: (/** @type {any} */ r) => r.payee ?? r.accountName },
    cell: (/** @type {any} */ r) => recurringPayee(r),
  },
  {
    id: 'every',
    header: 'Every',
    width: 130,
    sortable: true,
    value: (/** @type {any} */ r) => r.every,
    cell: (/** @type {any} */ r) => html`<span class="dim">${r.every}</span>`,
  },
  {
    id: 'next',
    header: 'Next',
    width: 130,
    sortable: true,
    value: (/** @type {any} */ r) => r.next,
    filter: { kind: 'date', value: (/** @type {any} */ r) => r.next },
    cell: (/** @type {any} */ r) => date(r.next),
  },
  {
    id: 'expected',
    header: 'Expected',
    width: 130,
    num: true,
    sortable: true,
    value: (/** @type {any} */ r) => asNumber(r.usual),
    filter: { kind: 'amount', value: (/** @type {any} */ r) => r.usual },
    cell: (/** @type {any} */ r) => html`<span class="amt">${money(r.usual)}</span>`,
  },
  {
    id: 'state',
    header: '',
    width: 140,
    cell: (/** @type {any} */ r) =>
      r.missed ? html`<span class="pill bad">missed</span>` : r.changed
        ? html`
          <${StatePill} tone="warn"
            why="How far the last one was from the usual amount.">${changedBy(r)}</${StatePill}>
        `
        : null,
  },
];

/**
 * What awaits being paid back (S2.9), oldest first, on the grid (S12.20, #932): each with
 * Pair Payback.
 * @param {any[]} rows @param {(r: any) => void} pair
 */
const awaitingColumns = (rows, pair) => [
  {
    id: 'spent',
    header: 'Spent',
    width: 120,
    sortable: true,
    value: (/** @type {any} */ r) => r.date ?? null,
    filter: { kind: 'date', value: (/** @type {any} */ r) => r.date ?? null },
    cell: (/** @type {any} */ r) => (r.date ? date(r.date) : '—'),
  },
  {
    id: 'payee',
    header: 'Payee',
    width: 240,
    grow: true,
    sortable: true,
    value: (/** @type {any} */ r) => r.payee ?? '',
    filter: { kind: 'text', value: (/** @type {any} */ r) => r.payee ?? null },
    cell: (/** @type {any} */ r) =>
      html`<div>${r.payee || '—'}${
        r.splitId ? html`${' '}<span class="small dim">(one part)</span>` : null
      }<div class="small dim">${r.accountName}</div></div>`,
  },
  {
    id: 'category',
    header: 'Category',
    width: 180,
    sortable: true,
    value: (/** @type {any} */ r) => r.category ?? '',
    filter: {
      kind: 'choice',
      value: (/** @type {any} */ r) => r.category ?? null,
      choices: () => choicesOf(rows, (r) => r.category),
    },
    cell: (/** @type {any} */ r) => r.category || '—',
  },
  {
    id: 'owedBy',
    header: 'Owed By',
    width: 150,
    sortable: true,
    value: (/** @type {any} */ r) => r.owedBy ?? '',
    filter: { kind: 'text', value: (/** @type {any} */ r) => r.owedBy ?? null },
    cell: (/** @type {any} */ r) => r.owedBy || '—',
  },
  {
    id: 'awaited',
    header: 'Awaited',
    width: 130,
    num: true,
    sortable: true,
    value: (/** @type {any} */ r) => asNumber(r.awaited),
    filter: { kind: 'amount', value: (/** @type {any} */ r) => r.awaited },
    cell: (/** @type {any} */ r) =>
      html`<div class="amt">${money(r.awaited)}${
        dec(r.paidBack).gt(0)
          ? html`<div class="small dim">of ${money(r.reimbursable)}</div>`
          : null
      }</div>`,
  },
  {
    id: 'age',
    header: 'Age',
    width: 100,
    sortable: true,
    value: (/** @type {any} */ r) => r.ageDays ?? null,
    filter: { kind: 'number', value: (/** @type {any} */ r) => r.ageDays ?? null },
    cell: (/** @type {any} */ r) =>
      r.ageDays == null ? '—' : `${r.ageDays} day${r.ageDays === 1 ? '' : 's'}`,
  },
  rowActions(1, (/** @type {any} */ r) => [{
    glyph: 'link',
    tip: 'Pair Payback',
    asks: true,
    help: 'pair',
    disabled: !r.offers.length,
    why: r.spendingId ? 'No deposit to pair it with yet' : 'In an account not shared with you',
    onClick: () => pair(r),
  }]),
];

/** @param {{ b: any }} p */
function Recurring({ b }) {
  const res = useList(`/budgets/${b.id}/recurring`, {}, ['import']);
  const rows = /** @type {any[]} */ (res.data);
  if (res.error) return html`<${Failed} error=${res.error} />`;
  if (!rows) return html`<${Loading} lines=${6} />`;
  if (!rows.length) {
    return html`<${Empty}>Nothing recurring found yet</${Empty}>`;
  }
  return html`
    <${ListGrid} label="Recurring" name="budget-recurring" rows=${keyed(rows)}
      rowKey=${(/** @type {any} */ r) => r.key} empty="Nothing recurring found yet"
      columns=${RECURRING_COLUMNS} />
  `;
}

/**
 * What the budget's accounts await being paid back (S2.9), oldest first, with the deposits that
 * may pay each back. An account not shared with the viewer is one row, by its name alone
 * (S7.1.1).
 * @param {{ b: any }} p
 */
function Reimbursements({ b }) {
  const res = useList(`/budgets/${b.id}/reimbursements`, {}, ['import']);
  const rows = /** @type {any[]} */ (res.data);
  if (res.error) return html`<${Failed} error=${res.error} />`;
  if (!rows) return html`<${Loading} lines=${4} />`;
  if (!rows.length) {
    return html`<${Empty}>Nothing awaits being paid back</${Empty}>`;
  }
  const pair = (/** @type {any} */ r) =>
    openDialog(PairDialog, { item: r }).then((x) => x && res.reload());
  return html`
    <h3>Awaiting Reimbursement</h3>
    <${ListGrid} label="Awaiting reimbursement" name="budget-reimbursements" rows=${keyed(rows)}
      rowKey=${(/** @type {any} */ r) => r.key} sort=${[{ id: 'spent', desc: false }]}
      empty="Nothing awaits being paid back" columns=${awaitingColumns(rows, pair)} />
  `;
}

/** A deposit paired with spending it pays back (S2.9.2): made, or deleted to unpair. */
class PairRec extends Record {
  /** @override */
  static prefix = 'Rmbrs';
  /** @override */
  static fields = FIELDS.PairIn;
}

/**
 * Pair a deposit with spending awaiting being paid back.
 * @param {{ close: (v?: any) => void, item: any }} p
 */
function PairDialog({ close, item }) {
  useDialogGuide('dialog-pair');
  // The most a deposit pays back: what is awaited, or what is left of it.
  const most = (/** @type {any} */ o) =>
    o ? (dec(o.free).lt(dec(item.awaited)) ? o.free : item.awaited) : item.awaited;
  const f = useDraft((draft) => {
    const first = item.offers[0];
    const r = draft.add(PairRec, {
      spendingId: item.spendingId,
      splitId: item.splitId,
      paybackId: first?.transactionId || null,
    });
    r.set('amount', Dec.of(most(first)));
  }, []);
  const rec = /** @type {PairRec | undefined} */ (f.draft?.records[0]);
  const pick = rec?.get('paybackId');
  return html`
    <${DraftDialog} f=${f} title="Pair Payback" close=${close} what="This pairing"
      done="Paired: that much is paid back" disabled=${!pick}>
      <p style=${{ marginTop: 0 }}>${item.payee || 'Spending'}, ${date(item.date)}: ${shownMoney(
        item.awaited,
      )} awaited${item.owedBy ? ` from ${item.owedBy}` : ''}.</p>
      ${rec
        ? html`
          <fieldset class="field" style=${{ border: 0, padding: 0, margin: '0 0 14px' }}>
            <legend class="small" style=${{
              color: 'var(--fg-dim)',
            }}>Deposits that may pay it back</legend>
            ${item.offers.map((/** @type {any} */ o) =>
              html`<label class="list-item" style=${{ cursor: 'pointer' }}><input type="radio"
                name="payback" data-help="deposits" checked=${o.transactionId === pick}
                onChange=${() => {
                rec.set('paybackId', o.transactionId);
                rec.set('amount', Dec.of(most(o)));
              }} /><span class="grow">${o.payee || 'A deposit'}<div class="small dim">${
                date(o.date)
              } · ${o.accountName}</div></span><span class="amt">${money(o.free)}</span></label>`
            )}
            ${rec.error('paybackId') ? html`<${Refusal} error=${rec.error('paybackId')} />` : null}
          </fieldset>
          <${RecField} rec=${rec} name="amount" label="Pays back" />
        `
        : null}
    </${DraftDialog}>
  `;
}

/**
 * The accounts a budget covers, with a note naming those it leaves out that often get transfers
 * from them (S7.3.2).
 * @param {{ ids: Set<string>, setIds: (s: Set<string>) => void, error?: string | null }} p
 */
function AccountsPicker({ ids, setIds, error }) {
  const accounts = useList('/accounts');
  const outside = useList('/budgets/left-out', { accountIds: [...ids].sort() });
  const left = /** @type {any[]} */ (outside.data) || [];
  const list = /** @type {any[]} */ (accounts.data) || [];
  return html`
    <fieldset class="field" style=${{ border: 0, padding: 0, margin: '0 0 14px' }}>
      <legend class="small" style=${{ color: 'var(--fg-dim)' }}>Accounts</legend>
      ${list.filter((a) => !a.investing).map((a) =>
        html`<label class="list-item" style=${{ cursor: 'pointer' }}><input type="checkbox"
          data-help="accounts" checked=${ids.has(a.id)} onChange=${() => {
          const next = new Set(ids);
          next.has(a.id) ? next.delete(a.id) : next.add(a.id);
          setIds(next);
        }} /><span class="grow">${a.name} <span class="small dim">${
          a.institution || ''
        }</span></span></label>`
      )}
      ${error ? html`<${Refusal} error=${error} />` : null}
    </fieldset>
    ${left.map((x) =>
      html`
        <div style=${{ marginBottom: '12px' }}>
          <${Attention} tone="info"
            icon=${html`<${Icon} name="info" />`}
            actions=${html`
              <button type="button" class="btn sm"
                onClick=${() => setIds(new Set([...ids, x.accountId]))}>Include It</button>
            `}>${msg.text('note.gets-transfers', {
              name: x.name,
              n: x.transfers,
            })}</${Attention}></div>
      `
    )}
  `;
}

const METHODS = /** @type {[string, string][]} */ ([
  ['tracking', 'Tracking: a plan against what is spent'],
  ['envelope', 'Envelope: hand out the money you have'],
]);

/**
 * A new budget: its name, method, options and accounts, and whether to plan it from history.
 * Each account is a record of its own, counted from the budget's start (S7.1.7).
 * @param {{ close: (v?: any) => void }} p
 */
function BudgetDialog({ close }) {
  useDialogGuide('dialog-budget');
  const [estimate, setEstimate] = useState('6');
  const f = useDraft((draft) => {
    draft.add(BudgetRec, { name: '', method: 'tracking', reserves: true, moves: true });
  }, []);
  const rec = /** @type {BudgetRec | undefined} */ (f.draft?.records[0]);
  const counted = /** @type {any[]} */ (f.draft?.records || []).filter((r) =>
    r instanceof BudgetAccountRec && !r.removed
  );
  const setIds = (/** @type {Set<string>} */ v) => {
    if (!f.draft || !rec) return;
    for (const r of counted) if (!v.has(r.get('accountId'))) f.draft.remove(r);
    const have = new Set(counted.map((r) => r.get('accountId')));
    for (const id of v) {
      if (!have.has(id)) f.draft.add(BudgetAccountRec, { budgetId: rec.id, accountId: id });
    }
  };
  return html`
    <${DraftDialog} f=${f} title="New Budget" wide close=${close} what="This budget"
      saved=${(/** @type {any} */ o) => {
        toast('Budget made');
        close({ ...o.saved[0].record, estimate: Number(estimate) || 0 });
      }}>
      ${rec
        ? html`
          <${RecField} rec=${rec} name="name" label="Name" />
          <${RecField} rec=${rec} name="method" label="Method" options=${METHODS} />
          <${RecField} rec=${rec} name="reserves" label="Reserves" />
          <${RecField} rec=${rec} name="moves" label="Moves" disabled=${rec.get('method') ===
            'envelope'} />
          <${AccountsPicker} ids=${new Set(counted.map((r) => r.get('accountId')))}
            setIds=${setIds} error=${counted.map((r) => r.error('accountId')).find(Boolean)} />
          <${Field} label="Estimate from history">
            <${Select} value=${estimate} onChange=${setEstimate} options=${[
              ['0', 'Do not estimate'],
              ['3', 'The last 3 months'],
              ['6', 'The last 6 months'],
              ['12', 'The last 12 months'],
            ]} />
            </${Field}>
        `
        : null}
    </${DraftDialog}>
  `;
}

/** The first day of the month `n` months from `m` (YYYY-MM-DD). @param {string} m @param {number} n */
function addMonths(m, n) {
  const d = new Date(Number(m.slice(0, 4)), Number(m.slice(5, 7)) - 1 + n, 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-01`;
}

/**
 * The months a change to a budget's accounts can count from: since the budget began, or one
 * of the last twelve months, this one first.
 * @param {string} thisMonth
 * @returns {[string, string][]}
 */
function fromChoices(thisMonth) {
  /** @type {[string, string][]} */
  const out = [];
  for (let i = 0; i < 12; i++) {
    const m = addMonths(thisMonth, -i);
    const name = new Date(m + 'T12:00:00').toLocaleDateString('en-US', {
      month: 'long',
      year: 'numeric',
    });
    out.push([m, i === 0 ? `${name} (this month)` : name]);
  }
  out.push(['start', 'Since the budget began']);
  return out;
}

/**
 * A budget's name, options and accounts, and where its money comes from (S7.1.6). Its accounts
 * are records over months (S7.1.7): one added counts from the month chosen, one taken out ends
 * the month before it, so earlier months keep what they counted (R3.10).
 * @param {{ close: (v?: any) => void, b: any }} p
 */
function BudgetSettingsDialog({ close, b }) {
  const fmt = useFormats();
  useDialogGuide('dialog-budget-settings');
  const accounts = useList('/accounts');
  const list = /** @type {any[]} */ (accounts.data) || [];
  const byId = Object.fromEntries(list.map((a) => [a.id, a]));
  const thisMonth = fmt.today().slice(0, 7) + '-01';
  const [from, setFrom] = useState(thisMonth);
  // The accounts ticked or unticked here, applied to the records from the month chosen.
  const [wanted, setWanted] = useState(/** @type {Set<string> | null} */ (null));
  const f = useDraft(async (draft) => {
    const [x, rows] = await Promise.all([
      api.get(`/budgets/${b.id}`),
      api.get(`/budgets/${b.id}/accounts`),
    ]);
    draft.load(BudgetRec, x);
    for (const r of rows.items) draft.load(BudgetAccountRec, r);
  }, [b.id]);
  const rec = /** @type {BudgetRec | undefined} */ (f.draft?.records[0]);
  const rows =
    /** @type {BudgetAccountRec[]} */ ((f.draft?.records || []).filter((r) =>
      r instanceof BudgetAccountRec
    ));
  // An account's open record: the one still counting, or made here.
  const open = (/** @type {string} */ id) =>
    rows.find((r) => r.get('accountId') === id && !r.removed && !r.get('untilMonth')) ||
    rows.find((r) => r.get('accountId') === id && r.state === 'new' && !r.removed) || null;
  const counting = new Set(
    rows.filter((r) => r.state !== 'new' && !r.get('untilMonth')).map((r) => r.get('accountId')),
  );
  const ids = wanted || counting;
  /** @param {Set<string>} next @param {string} month */
  const apply = (next, month) => {
    const draft = f.draft;
    if (!draft || !rec) return;
    const first = month === 'start' ? null : month;
    // One added here and still wanted keeps what was chosen for it (where it is paid from),
    // counted from the month chosen now.
    const kept = new Set();
    for (const r of rows) {
      if (r.state === 'new') {
        if (r.removed || !next.has(r.get('accountId'))) draft.remove(r);
        else {
          r.set('fromMonth', first);
          kept.add(r.get('accountId'));
        }
      } else {
        if (r.removed) draft.unremove(r);
        r.revert('untilMonth');
      }
    }
    for (const r of rows) {
      const id = r.get('accountId');
      if (r.state === 'new' || r.get('untilMonth') || next.has(id)) continue;
      // Taken out: never counted, when it began then or later; else it ends the month before.
      if (!first || (r.get('fromMonth') && r.get('fromMonth') >= first)) draft.remove(r);
      else r.set('untilMonth', addMonths(first, -1));
    }
    for (const id of next) {
      if (!counting.has(id) && !kept.has(id)) {
        draft.add(BudgetAccountRec, { budgetId: rec.id, accountId: id, fromMonth: first });
      }
    }
  };
  const inBudget = [...ids].map((x) => byId[x]).filter(Boolean);
  const learned = Object.fromEntries(b.roles.map((/** @type {any} */ r) => [r.accountId, r]));
  // What a budget covers is a setting (S7.1): its accounts.
  const owner = b.access.configurable;
  const choices = (/** @type {any} */ a, /** @type {string} */ k) => {
    const r = learned[a.id];
    const auto = k === 'paidFromId' ? r?.paidFromId : r?.movedFromId;
    return [
      ['', `As its history says${auto && byId[auto] ? `: ${byId[auto].name}` : ''}`],
      ...inBudget.filter((x) => x.id !== a.id && x.type !== 'credit-card').map((x) => [
        x.id,
        x.name,
      ]),
    ];
  };
  const set = (/** @type {string} */ id, /** @type {string} */ k) => (/** @type {string} */ v) =>
    open(id)?.set(k, v || null);
  const changedAccounts = wanted !== null &&
    (wanted.size !== counting.size || [...wanted].some((x) => !counting.has(x)));
  return html`
    <${DraftDialog} f=${f} title=${`${b.name}: Settings`} wide close=${close} what="This budget"
      done="Saved" note=${`${
        b.method === 'envelope' ? 'An envelope' : 'A tracking'
      } budget: it keeps its method.`}>
      ${rec
        ? html`
          <${RecField} rec=${rec} name="name" label="Name" />
          <${RecField} rec=${rec} name="reserves" label="Reserves" />
          <${RecField} rec=${rec} name="moves" label="Moves" disabled=${b.method === 'envelope'} />
          ${owner
            ? html`
              <${AccountsPicker} ids=${ids} setIds=${(/** @type {Set<string>} */ v) => {
                setWanted(v);
                apply(v, from);
              }} error=${rows.map((r) => r.error('fromMonth') || r.error('accountId')).find(
                Boolean,
              )} />
              ${changedAccounts
                ? html`
                  <${Field} label="The change counts from">
                    <${Select} value=${from} options=${fromChoices(thisMonth)}
                      data-help="counts-from" onChange=${(/** @type {string} */ v) => {
                        setFrom(v);
                        apply(ids, v);
                      }} />
                    </${Field}>
                `
                : null}
            `
            : null}
          <fieldset class="field" style=${{ border: 0, padding: 0, margin: '0 0 14px' }}>
            <legend class="small" style=${{ color: 'var(--fg-dim)' }}>Where money comes
              from</legend>
            ${[
              ...inBudget.filter((a) => a.type === 'credit-card'),
              ...inBudget.filter((a) => a.type !== 'credit-card'),
            ].map((a) =>
              a.type === 'credit-card'
                ? html`<div class="list-item"><span class="grow">${a.name}<div class="small dim k"
                  >paid from</div></span><${Select} value=${open(a.id)?.get('paidFromId') || ''}
                  onChange=${set(a.id, 'paidFromId')} options=${choices(a, 'paidFromId')}
                  aria-label=${`${a.name}: paid from`} data-help="paid-from" /></div>`
                : ['savings', 'money-market'].includes(a.type)
                ? html`<div class="list-item"><span class="grow">${a.name}<div class="small dim k"
                  >money for its reserves moves from</div></span><${Select}
                  value=${open(a.id)?.get('movedFromId') || ''} onChange=${
                  set(
                    a.id,
                    'movedFromId',
                  )
                } options=${choices(a, 'movedFromId')} aria-label=${`${a.name}: moved from`}
                  data-help="moved-from" /></div>`
                : null
            )}
            ${rows.map((r) => r.error('paidFromId') || r.error('movedFromId')).find(Boolean)
              ? html`<div class="err">${
                said(
                  rows.map((r) => r.error('paidFromId') || r.error('movedFromId')).find(Boolean),
                )
              }</div>`
              : null}
          </fieldset>
        `
        : null}
    </${DraftDialog}>
  `;
}

/** A budget (S7.1), as its dialogs' drafts edit it. */
class BudgetRec extends Record {
  /** @override */
  static prefix = 'Bdgt';
  /** @override */
  static fields = FIELDS.BudgetRecord;
  /** @override */
  static rules = {
    // An envelope budget always has moves (S7.1.4).
    moves: {
      setWhen: (/** @type {BudgetRec} */ r) => r.get('method') === 'envelope' && !r.get('moves'),
      value: true,
    },
  };
}

/** An account a budget counts, over months (S7.1.7), with its roles (S7.1.6). */
class BudgetAccountRec extends Record {
  /** @override */
  static prefix = 'BdgAc';
  /** @override */
  static fields = FIELDS.BudgetAccountRecord;
  /** @override */
  static ownedBy = ['budgetId'];
}

/** A move between categories for a month (S7.11): made, or deleted to undo it. */
class MoveRec extends Record {
  /** @override */
  static prefix = 'BdgMv';
  /** @override */
  static fields = FIELDS.MoveRecord;
}

/**
 * A plan line as a dialog's draft edits it (S7.1.2, S12.15): stored as it was read, changed
 * from the month the dialog plans from, and taken out (`out`) from then; an amount of 0 keeps
 * it in the plan, putting nothing in.
 */
class PlanLine extends Record {
  /** @override */
  static prefix = 'BdgLn';
  /** @override */
  static fields = FIELDS.LineIn;
  /** @override */
  static defaults = {
    amount: Dec.parse('0.00'),
    out: false,
    cadence: 'month',
    rollover: false,
    overspend: 'carry',
    projectionId: null,
    target: null,
    heldInId: null,
  };
  /** @override */
  static rules = {
    // A reserve is a monthly line in a budget with reserves; its money is held somewhere.
    target: { when: (/** @type {PlanLine} */ r) => r.reserves && r.get('cadence') === 'month' },
    heldInId: { when: (/** @type {PlanLine} */ r) => r.get('target') != null },
    // A projection follows a savings category only.
    projectionId: {
      when: (/** @type {PlanLine} */ r) => r.kinds[r.get('categoryId')] === 'savings',
    },
  };
  /** @override */
  static removal = (/** @type {PlanLine} */ r) => ({
    out: true,
    target: null,
    heldInId: null,
    fromMonth: r.asOf,
  });
  /** The first day of the month the dialog plans from: each change holds from then. */
  asOf = '';
  reserves = false;
  /** Each category's kind, for the rules. @type {{ [id: string]: string }} */
  kinds = {};

  /** @override */
  changes() {
    const out = super.changes();
    if (this.state !== 'new' && Object.keys(out).length) out.fromMonth = this.asOf;
    return out;
  }
}

/**
 * The plan in force in a month, read as stored into a draft (never the month's figures, which
 * carry remainders and moves), with the categories for its rules and labels.
 * @param {any} b @param {string} month
 */
function usePlanDraft(b, month) {
  const f = useDraft(async (draft) => {
    const p = await api.get(`/budgets/${b.id}/plan`, { month });
    for (const ln of p.lines) draft.load(PlanLine, ln);
  }, [b.id, month]);
  const cats = useList('/categories');
  const kinds = Object.fromEntries(
    (/** @type {any[]} */ (cats.data) || []).map((c) => [c.id, c.kind]),
  );
  const paths = Object.fromEntries(
    (/** @type {any[]} */ (cats.data) || []).map((c) => [c.id, c.path]),
  );
  const draft = f.draft;
  if (draft) {
    for (const r of /** @type {PlanLine[]} */ (draft.records)) {
      r.asOf = month + '-01';
      r.reserves = !!b.reserves;
      r.kinds = kinds;
    }
  }
  /** A new line, from the month planned. @param {any} [data] */
  const add = (data = {}) => {
    const r = /** @type {PlanLine} */ (
      draft?.add(PlanLine, { budgetId: b.id, fromMonth: month + '-01', categoryId: '', ...data })
    );
    r.asOf = month + '-01';
    r.reserves = !!b.reserves;
    r.kinds = kinds;
    return r;
  };
  return { f, draft, add, kinds, paths, cats };
}

/**
 * A plan estimated from history (S7.1.5): each proposed line kept, changed or dropped, then
 * saved into the plan from the month shown on. Lines it doesn't propose stay as they are.
 * @param {{ close: (v?: any) => void, b: any, month: string, months: number }} p
 */
function EstimateDialog({ close, b, month, months }) {
  useDialogGuide('dialog-estimate');
  const [span, setSpan] = useState(String(months));
  const res = useList(`/budgets/${b.id}/estimate`, { months: span });
  const found = /** @type {any[]} */ (res.data) || [];
  const [drop, setDrop] = useState(/** @type {Set<string>} */ (new Set()));
  const [amounts, setAmounts] = useState(/** @type {{ [id: string]: string }} */ ({}));
  const p = usePlanDraft(b, month);
  const typed = useTyped();
  // A proposal's line in the plan's draft, once it is applied: its refusal, at Save.
  const lineOf = (
    /** @type {any} */ x,
  ) => /** @type {PlanLine | undefined} */ (p.draft?.records.find((y) =>
    y.get('categoryId') === x.categoryId && y.state === 'new'
  ) || p.draft?.records.find((y) => y.get('categoryId') === x.categoryId));
  // The proposals chosen, put into the plan's draft as it saves: an existing line takes the
  // amount and cadence, and keeps the rest of what it has (its target, where it is held).
  const apply = () => {
    const draft = p.draft;
    if (!draft) return false;
    draft.revertAll();
    const byCat = new Map(
      /** @type {PlanLine[]} */ (draft.records).map((r) => [r.get('categoryId'), r]),
    );
    for (const x of found) {
      if (drop.has(x.categoryId)) continue;
      const typed = amounts[x.categoryId];
      const r = byCat.get(x.categoryId) || p.add({ categoryId: x.categoryId });
      if (typed === undefined) r.set('amount', x.amount);
      else if (!r.input('amount', typed)) return false;
      r.set('cadence', x.cadence);
      if (r.state === 'new' && b.reserves && x.target) r.set('target', x.target);
    }
    return true;
  };
  const changed = () => drop.size > 0 || Object.keys(amounts).length > 0;
  return html`
    <${DraftDialog} f=${p.f} title="Plan from History" wide close=${close} changed=${changed}
      before=${apply} what="The plan" done="Plan saved"
      disabled=${!found.length}>
      <${Field} label="Months to average" id="months">
        <${Select} value=${span} onChange=${(/** @type {string} */ v) => setSpan(v)} options=${[
          ['3', 'The last 3 months'],
          ['6', 'The last 6 months'],
          ['12', 'The last 12 months'],
        ]} /></${Field}>
      ${res.error
        ? html`<${Failed} error=${res.error} />`
        : !res.data
        ? html`<${Loading} lines=${4} />`
        : !found.length
        ? html`<${Empty}>Nothing to go by yet</${Empty}>`
        : html`
          <${ListGrid} label="Lines from your spending" name="budget-estimate" rows=${found}
            readonly=${false} rowKey=${(/** @type {any} */ x) => x.categoryId}
            selection=${{ all: true, ids: drop }}
            onSelect=${(/** @type {import('../kit/grid/selection.js').Selection} */ s) =>
              // Kept: every line but those unticked (the header's box ticks them all again).
              setDrop(
                s.all
                  ? new Set(s.ids)
                  : new Set(found.map((x) => x.categoryId).filter((k) => !s.ids.has(k))),
              )}
            columns=${[
              {
                id: 'category',
                header: 'Category',
                grow: true,
                value: (/** @type {any} */ x) => x.label,
                filter: { kind: 'text', value: (/** @type {any} */ x) => x.label },
                cell: (/** @type {any} */ x) => x.label,
              },
              {
                id: 'amount',
                header: 'Amount',
                width: 140,
                num: true,
                help: 'amount',
                value: (/** @type {any} */ x) => asNumber(amounts[x.categoryId] ?? x.amount),
                cell: (/** @type {any} */ x) =>
                  amounts[x.categoryId] === undefined
                    ? html`<${Amt} v=${x.amount} />`
                    : '$' + amounts[x.categoryId],
                edit: {
                  draw: (/** @type {any} */ x) =>
                    html`
                      <${TypedInput} kind="money" value=${typed.has(x.categoryId)
                        ? typed.get(x.categoryId)
                        : amounts[x.categoryId] ?? money(x.amount).slice(1)}
                        onInput=${(/** @type {string} */ v) => typed.set(x.categoryId, v)}
                        aria-label=${`${x.label}: amount`} data-help="amount" />
                    `,
                  keep: (/** @type {any} */ x) => {
                    if (typed.has(x.categoryId)) {
                      setAmounts({ ...amounts, [x.categoryId]: typed.take(x.categoryId) });
                    }
                  },
                  drop: (/** @type {any} */ x) => typed.take(x.categoryId),
                  error: (/** @type {any} */ x) => lineOf(x)?.error('amount') ?? null,
                },
              },
              {
                id: 'every',
                header: 'Every',
                width: 90,
                value: (/** @type {any} */ x) => x.cadence,
                cell: (/** @type {any} */ x) => wordsOf(EVERY, x.cadence),
              },
              {
                id: 'from',
                header: 'From',
                width: 320,
                cell: (/** @type {any} */ x) =>
                  html`<span class="small dim">${said(x.detail)}${
                    x.target
                      ? html`; ${msg.shown('label.reserve-toward', { target: x.target })}`
                      : ''
                  }</span>`,
              },
            ]} />
        `}
    </${DraftDialog}>
  `;
}

/** How often a plan's line comes round (S7.3). */
const EVERY = /** @type {[string, string][]} */ ([['month', 'Month'], ['year', 'Year']]);
/** What an envelope's overspending does (S7.13). */
const OVERSPENT = /** @type {[string, string][]} */ ([
  ['carry', 'Carried negative'],
  ['next', "From next month's To Budget"],
]);

/**
 * The plan from the month shown on: a line per category, monthly or yearly, rolling over or
 * not. Earlier months keep the plan they had. Edited as a draft of the lines as stored, so a
 * dialog saved unchanged changes nothing (S12.15).
 * @param {{ close: (v?: any) => void, b: any, month: string }} p
 */
function PlanDialog({ close, b, month }) {
  useDialogGuide('dialog-plan');
  const projections = useList('/projections');
  const p = usePlanDraft(b, month);
  const draft = p.draft;
  const accounts = useList('/accounts');
  const heldOptions = /** @type {[string, string][]} */ ([
    ['', '—'],
    ...(/** @type {any[]} */ (accounts.data) || []).filter((a) =>
      b.accountIds.includes(a.id) && a.type !== 'credit-card'
    ).map((a) => [a.id, a.name]),
  ]);
  const plans = /** @type {[string, string][]} */ ([
    ['', 'None'],
    ...(/** @type {any[]} */ (projections.data) || []).filter((x) => x.active).map((x) => [
      x.id,
      x.name,
    ]),
  ]);
  const envelope = b.method === 'envelope';
  const taken = new Set(
    (draft?.records || []).filter((r) => !r.removed && r instanceof PlanLine).map((r) =>
      r.get('categoryId')
    ),
  );
  const rows = /** @type {PlanLine[]} */ (
    (draft?.records || []).filter((r) => !r.removed && r instanceof PlanLine)
  );
  const edit = useRecEdit();
  // A line added and left without a category is no line.
  const before = () => {
    for (const r of rows) if (r.state === 'new' && !r.get('categoryId')) draft?.remove(r);
  };
  return html`
    <${DraftDialog} f=${p.f} title=${msg.text('title.plan-from', { month: monthLabel(month) })} wide
      close=${close}
      before=${before} what="The plan" done="Plan saved">
      <${ListGrid} label="The plan's lines" name="budget-plan" rows=${rows} readonly=${false}
        rowKey=${(/** @type {any} */ r) => r.key} columns=${[
          {
            id: 'category',
            header: 'Category',
            grow: true,
            help: 'category',
            value: (/** @type {any} */ r) => p.paths[r.get('categoryId')] || '',
            filter: {
              kind: 'text',
              value: (/** @type {any} */ r) => p.paths[r.get('categoryId')] || '',
            },
            cell: (/** @type {any} */ r) =>
              r.get('categoryId')
                ? p.paths[r.get('categoryId')] || 'A category'
                : html`<span class="dim">Choose a category</span>`,
            // A new line's category is chosen in its cell; a line kept names its own.
            edit: edit((/** @type {any} */ r) => r, 'categoryId', (/** @type {any} */ r) =>
              html`
                <${CategoryField} rec=${r} name="categoryId" bare label="Category"
                  help="category" id=${'plan-' + r.key} first=${['', 'Choose a category']}
                  only=${(/** @type {any} */ c) =>
                    c.kind !== 'transfer' && (c.id === r.get('categoryId') || !taken.has(c.id))} />
              `, (/** @type {any} */ r) => r.state === 'new'),
          },
          {
            id: 'amount',
            header: 'Amount',
            width: 130,
            num: true,
            help: 'amount',
            value: (/** @type {any} */ r) => asNumber(r.get('amount')),
            cell: (/** @type {any} */ r) =>
              r.get('amount') == null ? '' : html`<${Amt} v=${r.get('amount')} />`,
            edit: edit(
              (/** @type {any} */ r) => r,
              'amount',
              (/** @type {any} */ r) =>
                html`<${RecField} rec=${r} name="amount" bare label="Amount" help="amount" />`,
            ),
          },
          {
            id: 'every',
            header: 'Every',
            width: 110,
            help: 'every',
            value: (/** @type {any} */ r) => r.get('cadence'),
            cell: (/** @type {any} */ r) => wordsOf(EVERY, r.get('cadence')),
            edit: edit((/** @type {any} */ r) => r, 'cadence', (/** @type {any} */ r) =>
              html`
                <${RecField} rec=${r} name="cadence" bare label="Every" help="every"
                  options=${EVERY} keepsEnter=${true} />
              `),
          },
          {
            id: 'rollover',
            header: 'Rollover',
            width: 100,
            help: 'rollover',
            // A yes or no, its switch live in the cell (S12.20.13).
            cell: (/** @type {any} */ r) =>
              html`
                <${RecField} rec=${r} name="rollover" bare label="Rollover" help="rollover"
                  disabled=${r.get('cadence') === 'year'} />
              `,
          },
          ...(envelope
            ? [{
              id: 'overspend',
              header: 'Overspent',
              width: 200,
              help: 'overspent',
              cell: (/** @type {any} */ r) => wordsOf(OVERSPENT, r.get('overspend')),
              edit: edit((/** @type {any} */ r) => r, 'overspend', (/** @type {any} */ r) =>
                html`
                  <${RecField} rec=${r} name="overspend" bare label="Overspent" help="overspent"
                    options=${OVERSPENT} keepsEnter=${true} />
                `),
            }]
            : []),
          ...(b.reserves
            ? [
              {
                id: 'target',
                header: 'Target',
                width: 120,
                num: true,
                help: 'target',
                value: (/** @type {any} */ r) => asNumber(r.get('target')),
                cell: (/** @type {any} */ r) =>
                  r.get('target') == null
                    ? html`<span class="dim">none</span>`
                    : html`<${Amt} v=${r.get('target')} />`,
                edit: edit((/** @type {any} */ r) => r, 'target', (/** @type {any} */ r) =>
                  html`
                    <${RecField} rec=${r} name="target" bare label="Target" help="target"
                      placeholder="none" />
                  `),
              },
              {
                id: 'held-in',
                header: 'Held In',
                width: 180,
                help: 'held-in',
                cell: (/** @type {any} */ r) => wordsOf(heldOptions, r.get('heldInId')),
                edit: edit((/** @type {any} */ r) => r, 'heldInId', (/** @type {any} */ r) =>
                  html`
                    <${RecField} rec=${r} name="heldInId" bare label="Held in" help="held-in"
                      options=${heldOptions} keepsEnter=${true} />
                  `),
              },
            ]
            : []),
          {
            id: 'projection',
            header: 'Projection',
            width: 180,
            help: 'projection',
            cell: (/** @type {any} */ r) => wordsOf(plans, r.get('projectionId')),
            edit: edit((/** @type {any} */ r) => r, 'projectionId', (/** @type {any} */ r) =>
              html`
                <${RecField} rec=${r} name="projectionId" bare label="Projection"
                  help="projection" options=${plans} keepsEnter=${true} />
              `),
          },
          rowActions(1, (/** @type {any} */ r) => [{
            glyph: 'x',
            cls: 'row-tool',
            label: `Remove ${p.paths[r.get('categoryId')] || 'the line'}`,
            tip: 'Remove',
            onClick: () => draft?.remove(r),
          }]),
        ]} />
      ${rows.map((r) =>
        r.error(null)
          ? html`
            <div class="err" role="alert">${p.paths[r.get('categoryId')] || 'A new line'}: ${said(
              r.error(null),
            )}</div>
          `
          : null
      )}
      <button type="button" class="btn sm mt" onClick=${() => p.add()}>
        <${Icon} name="plus" /> Add Category</button>
      </${DraftDialog}>
  `;
}
