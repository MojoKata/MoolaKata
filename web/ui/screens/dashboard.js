// The Dashboard (requirements S12.2.1): net worth and its change, the net-worth chart with its
// composition by account group, the accounts by group, what needs attention, and the recurring
// transactions coming up.
import { useState } from 'preact/hooks';
import { html } from '../app/html.js';
import { useApi, useList } from '../app/hooks.js';
import { ago, date } from '../kit/format.js';
import { useTitle } from '../components/frame.js';
import { useGuide } from '../components/help.js';
import { Amt, said } from '../kit/amount.js';
import { Chips, Empty, Failed, Loading } from '../kit/bits.js';
import { GROUP_LABELS, Tile } from '../components/groups.js';
import { Icon } from '../kit/icon.js';
import { AllocationChart, RANGES, TimeChart } from '../charts/chart.js';
import { openDialog } from '../kit/dialog.js';
import { num } from '../kit/dec.js';
import * as msg from '../kit/words.js';

// The New account dialog, loaded on its first use: it brings the loan, education and projection
// forms, which would more than double the first screen (S17.3.4).
const newAccount = () => import('./new-account.js').then((m) => openDialog(m.NewAccount));

const GROUP_COLORS = /** @type {Record<string, string>} */ ({
  banking: '--hue-banking',
  investing: '--hue-investing',
  retirement: '--hue-retirement',
  education: '--hue-education',
  crypto: '--hue-crypto',
  giving: '--hue-giving',
  liabilities: '--hue-liability',
  'physical-assets': '--hue-other',
});

export default function Dashboard() {
  useTitle('Dashboard');
  useGuide('dashboard');
  const [range, setRange] = useState('1Y');
  const dash = useApi('/dashboard', {}, ['prices', 'import', 'share']);
  const series = useApi('/dashboard/series', { range }, ['prices', 'import', 'share']);
  if (dash.error) return html`<${Failed} error=${dash.error} />`;
  const d = /** @type {any} */ (dash.data);
  if (!d) return html`<${Loading} lines=${6} />`;
  const s = /** @type {any} */ (series.data);
  const labels = /** @type {Record<string, string>} */ (GROUP_LABELS);
  return html`
    <div class="grid g4">
      <div class="card kpi" data-help="net-worth">
        <div class="label">Net Worth</div>
        <div class="value">
          <${Amt} v=${d.netWorth} cents=${false} />
        </div>
        <div class="delta"><${Amt} v=${d.change.day} signed /> today · <${Amt} v=${d.change.month}
          signed cents=${false} /> this month · <${Amt} v=${d.change
            .year} signed cents=${false} /> this year</div>
      </div>
      <div class="card kpi">
        <div class="label">Investments</div>
        <div class="value">
          <${Amt} v=${d.investments} cents=${false} />
        </div>
        <div class="delta">${d.investmentsDay != null
          ? html`<${Amt} v=${d.investmentsDay} signed /> today`
          : html`<span class="dim">none yet</span>`}</div>
      </div>
      <div class="card kpi">
        <div class="label">Cash</div>
        <div class="value">
          <${Amt} v=${d.cash} cents=${false} />
        </div>
        <div class="delta dim">${d.cashAccounts} account${d.cashAccounts === 1 ? '' : 's'} ·
          updated ${ago(d.lastUpdated)}</div>
      </div>
      ${d.budget
        ? html`
          <a class="card kpi" href=${`/ui/budgets/${d.budget.id}/month`} data-help="budget">
            <div class="label">${d.budget.name} · ${new Date(d.budget.month + 'T12:00:00')
              .toLocaleDateString('en-US', { month: 'long' })}</div>
            <div class="value">
              <${Amt} v=${d.budget.spent} cents=${false} />
            </div>
            <div class="bar mt" style=${{ marginTop: '8px' }}><i class=${num(d.budget.left) < 0
              ? 'over'
              : ''} style=${{
              width: `${
                Math.min(
                  1,
                  num(d.budget.spent) / Math.max(1, num(d.budget.available)),
                ) * 100
              }%`,
            }}></i></div>
            <div
              class="delta dim">${msg.shown('label.budget-available', {
                available: d.budget.available,
                left: d.budget.daysLeft || 0,
              })}${num(d.budget.unbacked) > 0
                ? html`${' · '}<span class="down"><${Amt} v=${d.budget.unbacked} cents=${false} />${' on cards, not backed'}</span>`
                : null}</div>
          </a>
        `
        : html`
          <div class="card kpi">
            <div class="label">Needs Attention</div>
            <div class="value">${d.attention.length}</div>
            <div class="delta dim">${d.attention.length ? 'see below' : 'nothing right now'}</div>
          </div>
        `}
    </div>
    <div class="grid g-main mt">
      <div class="card"><h3>Net Worth<span class="spacer"></span><${Chips} label="Range"
      value=${range} onChange=${setRange} options=${RANGES} /></h3>
      ${s
        ? html`<${TimeChart} label="Net worth over time, by account group" series=${
          s.groups.map((
            /** @type {string} */ g,
          ) => ({
            name: labels[g] || g,
            color: GROUP_COLORS[g] || '--c4',
            area: true,
            stack: 'groups',
            points: s.points.map((/** @type {any} */ p) => [p.date, p.groups[g]]),
          }))
        } />`
        : html`<${Loading} lines=${4} />`}
      </div>
      <div class="card" data-help="allocation"><h3>Allocation<span class="spacer"></span><a
      class="small" href="/ui/portfolios/all/holdings">Details</a></h3>
      ${d.allocation.length
        ? html`<${AllocationChart} label="What your accounts hold, by asset class" slices=${d.allocation} />`
        : html`<${Empty}>Nothing held yet</${Empty}>`}
      </div>
    </div>
    <div class="grid g-main mt">
      <div class="card"><h3>Accounts<span class="spacer"></span><button type="button" class="btn sm"
        onClick=${() => newAccount()}><${Icon} name="plus" /> New Account</button></h3>
        ${d.groups.length
          ? d.groups.map((/** @type {any} */ g) =>
            html`<a class="list-item" href="/ui/accounts" style=${{ color: 'inherit' }}>
              <${Tile} group=${g.group} /><div class="grow"><span class="row-name">${
              labels[g.group] || g.group
            }</span>
              <div class="row-more">${g.accounts.join(' · ')}</div></div>
              <div class="num"><b><${Amt} v=${g.total} /></b></div></a>`
          )
          : html`
            <${Empty} action=${html`
              <button type="button" class="btn primary"
                onClick=${() => newAccount()}><${Icon} name="plus" /> New Account</button>
            `}
            >No accounts yet</${Empty}>
          `}
      </div>
      <div class="grid" style=${{ alignContent: 'start' }}>
        <${Plans} />
        <div class="card" data-help="needs-attention"><h3>Needs Attention</h3>
        ${d.attention.length
          ? d.attention.map((/** @type {any} */ a) =>
            html`
              <div
                class="list-item"><${Icon} name=${INFO.includes(a.kind)
                  ? 'info'
                  : 'alert'} /><div class="grow small">${said(a.text)}</div><a href=${a
                  .link}>See</a></div>
            `
          )
          : html`<${Empty}>Nothing needs you right now</${Empty}>`}
      </div>
        ${d.upcoming.length
          ? html`
            <div class="card" data-help="upcoming"><h3>Upcoming</h3>
              ${d.upcoming.map((/** @type {any} */ u) =>
                html`
                  <div class="list-item">
                    <div class="grow small">${u.payee}<div class="dim">${date(u.date, {
                      year: false,
                    })} · ${rhythm(u.every)}</div></div>
                    <${Amt} v=${u.amount} signed />
                  </div>
                `
              )}
            </div>
          `
          : null}
      </div>
    </div>
  `;
}

/** A series' rhythm as the Upcoming card words it: *monthly*, *every 2 weeks*. */
function rhythm(/** @type {string} */ every) {
  return /** @type {Record<string, string>} */ ({
    week: 'weekly',
    month: 'monthly',
    quarter: 'quarterly',
    year: 'yearly',
  })[every] || (every === 'twice a month' ? every : `every ${every}`);
}

/** The Needs Attention lines that are work to do rather than something wrong. */
const INFO = ['uncategorized', 'documents-inbox'];

const TONE =
  /** @type {Record<string, string>} */ ({ 'on track': 'ok', ahead: 'ok', behind: 'warn' });

/**
 * The active plans (S6.8.1): each with its status, headline and a small chart of the actual
 * balance against the baseline's median.
 */
function Plans() {
  const res = useList('/dashboard/plans', {}, ['import', 'prices', 'share']);
  const rows = /** @type {any[]} */ (res.data);
  if (!rows || !rows.length) return null;
  return html`
    <div class="card" data-help="plans"><h3>Plans<span class="spacer"></span><a class="small"
      href="/ui/projections">Projections</a></h3>
      ${rows.map((p) =>
        html`<a class="list-item" href=${`/ui/projections/${p.id}`} style=${{ color: 'inherit' }}>
          <div class="grow"><span class="row-name">${p.name}</span> ${
          p.status && p.status !== 'untracked'
            ? html`<span class=${'pill ' + (TONE[p.status] || '')}>${p.status}</span>`
            : null
        }<div class="row-more">${said(p.headline)}${
          p.sharedBy ? ' · ' + msg.text('label.shared-by', { by: p.sharedBy }) : ''
        }</div></div>
          <${Spark} actual=${p.actual} baseline=${p.baseline} behind=${
          p.status === 'behind'
        } /></a>`
      )}
    </div>
  `;
}

/**
 * A small line of the actual balance against the baseline's median.
 * @param {{ actual: [string, number][], baseline: [string, number][], behind: boolean }} p
 */
function Spark({ actual, baseline, behind }) {
  const pts = [...actual, ...baseline];
  if (pts.length < 2) return null;
  const t = (/** @type {string} */ d) => new Date(d).getTime();
  const xs = pts.map(([d]) => t(d));
  const ys = pts.map(([, v]) => num(v));
  const [x0, x1] = [Math.min(...xs), Math.max(...xs)];
  const [y0, y1] = [Math.min(...ys), Math.max(...ys)];
  const line = (/** @type {[string, number][]} */ list) =>
    list.map(([d, v]) =>
      `${((t(d) - x0) / (x1 - x0 || 1) * 100).toFixed(1)},${
        (28 - (num(v) - y0) / (y1 - y0 || 1) * 26).toFixed(1)
      }`
    ).join(' ');
  return html`
    <svg width="100" height="30" viewBox="0 0 100 30" aria-hidden="true">
      <polyline points=${line(baseline)} fill="none" stroke="var(--fg-muted)" stroke-dasharray="3 2"
        stroke-width="1" />
      <polyline points=${line(actual)} fill="none" stroke=${behind
        ? 'var(--ask)'
        : 'var(--accent)'} stroke-width="2" />
    </svg>
  `;
}
