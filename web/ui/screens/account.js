// An account's page (requirements S12.2.2): Overview (its balance chart), Holdings (investing),
// Positions (investing, but a 529's and a DAF's), Transactions, Reconcile (every account kept
// from files or statements, never a loan, S1.11), Documents, Sharing and Settings, with the tabs
// its type adds.
import { useState } from 'preact/hooks';
import { html } from '../app/html.js';
import { PlansFor } from '../components/plans.js';
import { DocumentsCard } from '../components/documents-card.js';
import { LoanSummary, Schedule } from '../components/loan.js';
import { Contributions, PlanFacts, Withdrawals } from '../components/edu.js';
import { api } from '../api/client.js';
import { useApi, useList, useSubmit } from '../app/hooks.js';
import { ago, quantity, symbol } from '../kit/format.js';
import { useFormats } from '../kit/formats.js';
import { PageBody, PageHead, useTitle } from '../components/frame.js';
import { useGuide } from '../components/help.js';
import { Amt } from '../kit/amount.js';
import { Chips, Failed, Loading, Tabs } from '../kit/bits.js';
import { Tile } from '../components/groups.js';
import { Icon } from '../kit/icon.js';
import { toast } from '../kit/toast.js';
import { RANGES, TimeChart } from '../charts/chart.js';
import { BY_TYPE } from '../account-types/index.js';
import { ShareMarks } from './accounts.js';
import { KEPT_BY, LOT_METHODS } from './new-account.js';
import { whyRead } from '../app/draft.js';
import { Answers } from '../kit/state.js';
import { Items, ItemsSummary } from '../components/items.js';
import { later } from '../app/later.js';
// The dialogs the tabs open, named here so they load at this page's first quiet moment
// (S17.3.4), though the tabs that open them load on first use.
import './account-dialogs.js';
import * as msg from '../kit/words.js';

// A tab other than Overview, drawn only once chosen, loaded by import() on first use, whole,
// with the cards it draws (S17.3.4); a tab whose module also draws an Overview card (a loan's
// Schedule, Items, a 529's Contributions and Withdrawals) is static with it. The Settings
// tab's sync card and a 529's Goal card come with their tab's module.
const Holdings = later(() => import('./account-holdings.js'), 'Holdings', { kind: 'grid' });
const AccountPositions = later(() => import('./positions.js'), 'AccountPositions');
const Transactions = later(() => import('./account-transactions.js'), 'Transactions', {
  kind: 'grid',
});
const Reconcile = later(() => import('./account-reconcile.js'), 'Reconcile');
const AccountDocuments = later(() => import('./account-documents.js'), 'AccountDocuments', {
  kind: 'grid',
});
const Sharing = later(() => import('./account-sharing.js'), 'Sharing');
const Payoff = later(() => import('../components/payoff.js'), 'Payoff');
const Settings = later(() => import('./account-settings.js'), 'Settings');
const Goal = later(() => import('./projections.js'), 'EducationGoal');

/** @param {{ id: string, tab?: string }} p */
export default function Account({ id, tab }) {
  const res = useApi(`/accounts/${id}`, {}, ['import', 'share', 'prices']);
  const accounts = useList('/accounts', {}, ['share']);
  const a = /** @type {any} */ (res.data);
  const type = a ? BY_TYPE[a.type] : null;
  const tabs = !a ? [] : /** @type {[string, string][]} */ ([
    ['overview', 'Overview'],
    ...(type?.loan ? [['schedule', 'Schedule'], ['payoff', 'Payoff']] : []),
    ...(type?.physical ? [['items', 'Items']] : []),
    ...(type?.investing ? [['holdings', 'Holdings']] : []),
    ...(type?.investing && !type.education && type.group !== 'giving'
      ? [['positions', 'Positions']]
      : []),
    ...(type?.education
      ? [['contributions', 'Contributions'], ['withdrawals', 'Withdrawals'], ['goal', 'Goal']]
      : []),
    ['transactions', 'Transactions'],
    ...(a.reconcilable ? [['reconcile', 'Reconcile']] : []),
    ['documents', 'Documents'],
    ['sharing', 'Sharing'],
    ['settings', 'Settings'],
  ]);
  const current = tabs.some(([k]) => k === tab) ? /** @type {string} */ (tab) : 'overview';
  useTitle(a ? a.name : 'Account', [['Accounts', '/ui/accounts']]);
  useGuide('account-' + current, a ? { type: a.type } : undefined);
  if (res.error) return html`<${Failed} error=${res.error} />`;
  if (!a) return html`<${Loading} lines=${6} />`;
  const all = /** @type {any[]} */ (accounts.data) || [a];
  return html`
    <${PageHead}>
      <div class="toolbar"><div class="acct-row"><${Tile} group=${a.group} icon=${type
        ?.icon} /><div>
      <div class="name" style=${{ fontSize: '16px' }}>${a.name}</div>
      <div class="sub">${[a.institution, a.typeLabel, a.mask ? '··' + a.mask : null].filter(Boolean)
        .join(' · ')}${a.closedOn ? ' · closed' : ''}</div>
      </div></div><${ShareMarks} a=${a} /><span class="spacer"></span>
      <div style=${{ textAlign: 'right' }}><div style=${{
        fontSize: '22px',
        fontWeight: 650,
      }}><${Amt} v=${a.balance} /></div>
        ${a.change != null
          ? html`<div class="small"><${Amt} v=${a.change} signed /> 30d</div>`
          : null}</div></div>
      <${Tabs} tabs=${tabs} current=${current} base=${`/ui/accounts/${a.id}`} />
      </${PageHead}>
      <${PageBody} list=${current === 'transactions' || current === 'holdings'}>
    ${current === 'overview' ? html`<${Overview} a=${a} reload=${res.reload} />` : null}
    ${current === 'schedule' ? html`<${Schedule} a=${a} />` : null}
    ${current === 'payoff' ? html`<${Payoff} a=${a} />` : null}
    ${current === 'items' ? html`<${Items} a=${a} />` : null}
    ${current === 'contributions' ? html`<${Contributions} a=${a} />` : null}
    ${current === 'withdrawals' ? html`<${Withdrawals} a=${a} />` : null}
    ${current === 'goal' ? html`<${Goal} a=${a} />` : null}
    ${current === 'holdings' ? html`<${Holdings} a=${a} />` : null}
    ${current === 'positions' ? html`<${AccountPositions} a=${a} />` : null}
    ${current === 'documents' ? html`<${AccountDocuments} a=${a} />` : null}
    ${current === 'transactions' ? html`<${Transactions} a=${a} all=${all} />` : null}
    ${current === 'reconcile'
      ? html`<${Reconcile} a=${a} all=${all} reload=${res.reload} />`
      : null}
    ${current === 'sharing' ? html`<${Sharing} a=${a} reload=${res.reload} />` : null}
    ${current === 'settings' ? html`<${Settings} a=${a} reload=${res.reload} />` : null}
    </${PageBody}>
  `;
}

/**
 * What is kept on the account itself but its statements (S9.3, S12.2.2): a loan's closing
 * disclosure, a card's agreement, a letter from the bank.
 * @param {{ a: any }} p
 */
function KeptOnAccount({ a }) {
  return html`
    <${DocumentsCard} kind="account" id=${a.id} why=${whyRead(
      a,
    )} list=${`/accounts/${a.id}/documents`}
      tip=${BY_TYPE[a.type]?.loan
        ? 'Upload and attach a loan document'
        : 'Upload and attach a document of the account'} />
  `;
}

/** @param {{ a: any, reload: () => void }} p */
function Overview({ a, reload }) {
  const [range, setRange] = useState('1Y');
  const series = useApi(`/accounts/${a.id}/series`, { range }, ['import', 'prices']);
  const s = /** @type {any} */ (series.data);
  return html`
    <${PlansFor} kind="account" id=${a.id} />
    ${(a.type.startsWith('crypto') || a.investing) && a.access.configurable
      ? html`<${TransferPairs} a=${a} reload=${reload} />`
      : null}
    <div class="grid g-main">
      <div class="card"><h3>${a.investing
        ? 'Value'
        : 'Balance'}<span class="spacer"></span><${Chips}
          label="Range" value=${range} onChange=${setRange} options=${RANGES} /></h3>
          ${s
            ? html`<${TimeChart} label=${msg.text('label.over-time', { name: a.name })} series=${[{
              name: a.name,
              color: `--hue-${a.group === 'liabilities' ? 'liability' : a.group}`,
              area: true,
              points: s.points.map((/** @type {any} */ p) => [p.date, p.value]),
            }]} />`
            : html`<${Loading} lines=${4} />`}</div>
      ${BY_TYPE[a.type]?.loan
        ? html`
          <div>
            <${LoanSummary} a=${a} reload=${reload} />
            <${KeptOnAccount} a=${a} />
          </div>
        `
        : BY_TYPE[a.type]?.physical
        ? html`
          <div>
            <${ItemsSummary} a=${a} />
            <${KeptOnAccount} a=${a} />
          </div>
        `
        : BY_TYPE[a.type]?.education
        ? html`
          <div class="grid" style=${{ alignContent: 'start' }}>
            <${PlanFacts} a=${a} />
            <${Details}
              a=${a} />
            <${KeptOnAccount} a=${a} />
          </div>
        `
        : html`
          <div>
            <${Details} a=${a} />
            <${KeptOnAccount} a=${a} />
          </div>
        `}
    </div>
  `;
}

/** @param {{ a: any }} p */
function Details({ a }) {
  const kept = KEPT_BY.find(([k]) => a.keptBy.includes(k))?.[1] || a.keptBy.join(', ');
  return html`
    <div class="card facts"><h3>Details</h3>
        <div class="list-item"><span class="grow dim">Type</span>${a.typeLabel}</div>
        <div class="list-item"><span class="grow dim">Institution</span>${a.institution ||
          '—'}</div>
        <div class="list-item"><span class="grow dim">Kept current by</span>${kept}</div>
        ${a.investing
          ? html`<div class="list-item"><span class="grow dim">Lot method</span>${
            LOT_METHODS.find(([k]) => k === a.lotMethod)?.[1]
          }</div>`
          : null}
        ${a.optionsValue != null
          ? html`<div class="list-item"><span class="grow dim" data-help="capital-at-risk">Options ·
              capital at risk</span><span><${Amt} v=${a.optionsValue} /> · ${
            a.capitalAtRiskUnlimited ? 'unlimited' : html`<${Amt} v=${a.capitalAtRisk} />`
          }</span></div>`
          : null}
        <div class="list-item"><span class="grow dim">Tax treatment</span>${a.tax || '—'}</div>
        <div class="list-item"><span class="grow dim">Opening balance</span><span><${Amt} v=${a
          .openingWorkedOut} />${a.openingStandIn
          ? html`
            <div class="small dim"
              data-tip="Worked out from the earliest balance the institution reported, standing in for history before the first import">stand-in</div>
          `
          : null}</span></div>
        <div class="list-item"><span class="grow dim">Owner</span>${a.ownerName}</div>
        <div class="list-item"><span class="grow dim">Last updated</span>${ago(
          a.lastUpdated,
        )}</div>
      </div>
  `;
}

/**
 * Shares, funds or coins moved between the owner's accounts, proposed as pairs (S1.7.1):
 * confirmed, they arrive with the lots they left with.
 * @param {{ a: any, reload: () => void }} p
 */
function TransferPairs({ a, reload }) {
  const fmt = useFormats();
  const res = useList('/transfers/bitcoin', {}, ['import']);
  const rows = /** @type {any[]} */ (res.data || []).filter((x) =>
    x.fromAccount === a.name || x.toAccount === a.name
  );
  const act = useSubmit(async (/** @type {any} */ x, /** @type {boolean} */ confirm) => {
    await api.post(`/transfers/bitcoin/${x.id}`, { confirm }, { version: x.version });
    toast(confirm ? 'Matched: they carry their lots' : 'Not a transfer between your accounts');
    res.reload();
    reload();
  });
  return html`${
    rows.map((x) =>
      html`
        <div class="notice mb" role="status">
          <${Icon} name="info" />
          <div>${msg.shown('note.holding-moved', {
            what: x.symbol === 'BTC'
              ? fmt.bitcoin(x.sats, true)
              : `${quantity(x.quantity)} ${symbol(x.symbol)}`,
            from: x.fromAccount,
            left: x.fromDate,
            to: x.toAccount,
            arrived: x.toDate,
          })} <${Answers} yes="Yes, pair them as one transfer" no="No, it is not a transfer"
              busy=${act.busy} onYes=${() => act.run(x, true).catch(() => {})}
              onNo=${() => act.run(x, false).catch(() => {})} /></div>
        </div>
      `
    )
  }`;
}
