// A portfolio's page (requirements S5.2): Performance (value over time with contributions apart
// from growth, against its benchmark; time- and money-weighted returns) and Holdings.
import { useState } from 'preact/hooks';
import { HoldingsGrid } from '../components/holdings-grid.js';
import { html } from '../app/html.js';
import { PlansFor } from '../components/plans.js';
import { useApi, useList } from '../app/hooks.js';
import { PageBody, PageHead, useTitle } from '../components/frame.js';
import { useGuide } from '../components/help.js';
import { Amt, Pct } from '../kit/amount.js';
import { Chips, Empty, Failed, Loading, Tabs } from '../kit/bits.js';
import { Tile } from '../components/groups.js';
import { Icon } from '../kit/icon.js';
import { openDialog } from '../kit/dialog.js';
import { AllocationChart, RANGES, TimeChart } from '../charts/chart.js';
import { BENCHMARKS } from './portfolio-dialog.js';
import { whyNot, whyRead } from '../app/draft.js';
import { Action, StatePill } from '../kit/state.js';
import { asNumber, ListGrid } from '../components/listgrid.js';
import { later } from '../app/later.js';
import * as msg from '../kit/words.js';

// Drawn or opened only after the first paint: loaded by import() (S17.3.4).
const ShareDialog = later(() => import('../components/share.js'), 'ShareDialog');
const PortfolioDialog = later(() => import('./portfolio-dialog.js'), 'PortfolioDialog');

const TABS = /** @type {[string, string][]} */ ([
  ['performance', 'Performance'],
  ['holdings', 'Holdings'],
  ['projections', 'Projections'],
]);

/** @param {{ id: string, tab?: string }} p */
export default function Portfolio({ id, tab }) {
  const current = tab === 'holdings' || tab === 'projections' ? tab : 'performance';
  const res = useApi(`/portfolios/${id}`, {}, ['share']);
  const p = /** @type {any} */ (res.data);
  useTitle(p ? p.name : 'Portfolio', [['Portfolios', '/ui/portfolios']]);
  useGuide('portfolio-' + current);
  if (res.error) return html`<${Failed} error=${res.error} />`;
  if (!p) return html`<${Loading} lines=${6} />`;
  return html`
    <${PageHead}>
      <div
        class="toolbar"><${Tile} group="investing" icon="pie" /><b style=${{ fontSize: '16px' }}>${p
          .name}</b> ${!p.access.mine
          ? html`<span class="pill">${p.ownerName} · ${p.access.writable ? 'write' : 'read'}</span>`
          : null}<span class="spacer"></span>${!p.implicit
          ? html`
            <${Action} why=${whyNot(p, 'shareable')} onClick=${() =>
              openDialog(ShareDialog, { kind: 'portfolio', id: p.id, name: p.name }).then(
                res.reload,
              )}><${Icon} name="share" /> Share</${Action}>
            <${Action} why=${whyRead(p)} onClick=${() =>
              openDialog(PortfolioDialog, { portfolio: p }).then((x) =>
                x && res.reload()
              )}>Edit</${Action}>
          `
          : null}</div>
      <${Tabs} tabs=${TABS} current=${current} base=${`/ui/portfolios/${p.id}`} />
      </${PageHead}>
      <${PageBody}>
        ${current === 'performance'
          ? html`<${Performance} p=${p} />`
          : current === 'projections'
          ? html`<${PlansFor} kind="portfolio" id=${p.id} all=${true} />`
          : html`<${Holdings} p=${p} />`}
    </${PageBody}>
  `;
}

/** The periods a portfolio's returns are given for: three and five years a year (S5.2.2). */
const PERIODS = [['1M', '1M'], ['3M', '3M'], ['YTD', 'YTD'], ['1Y', '1Y'], ['3Y', '3Y (a Year)'], [
  '5Y',
  '5Y (a Year)',
]];

/**
 * A portfolio's time-weighted returns by period (S5.2.2), on the grid (S12.20): each account's, the
 * whole portfolio's at the foot; a period with nothing invested says so.
 */
const RETURN_COLUMNS = [
  {
    id: 'account',
    header: 'Account',
    grow: true,
    value: (/** @type {any} */ r) => r.name,
    cell: (/** @type {any} */ r) => accountCell(r),
  },
  ...PERIODS.map(([k, header]) => ({
    id: k,
    header,
    width: 110,
    num: true,
    value: (/** @type {any} */ r) => asNumber(r.periods[k]),
    filter: { kind: 'number', value: (/** @type {any} */ r) => asNumber(r.periods[k]) },
    cell: (/** @type {any} */ r) =>
      html`<${Pct} v=${r.periods[k]} why=${
        r.unshared
          ? NOT_SHARED
          : r.empty.includes(k)
          ? 'Nothing was invested in this period'
          : undefined
      } />`,
  })),
];

export const NOT_SHARED = 'Not shared with you: left out of the figures';

/**
 * The accounts a portfolio is built from that aren't shared with the viewer, as rows of its
 * returns: by name, with no figures (S5.1.1, S10.3.4). The linked window draws them alike.
 * @param {any} p
 */
export const unsharedRows = (p) =>
  /** @type {any[]} */ (p.builtFrom || []).filter((a) => !a.shared).map((a) => ({
    id: a.id,
    name: a.name,
    periods: {},
    empty: [],
    unshared: true,
  }));

/**
 * A returns row's account, one not shared with the viewer marked so.
 * @param {any} r
 */
export const accountCell = (r) =>
  r.unshared ? html`${r.name} <${StatePill} why=${NOT_SHARED}>not shared</${StatePill}>` : r.name;

/** @param {{ p: any }} props */
function Performance({ p }) {
  const [range, setRange] = useState('1Y');
  const series = useApi(`/portfolios/${p.id}/series`, { metric: 'value', range }, [
    'prices',
    'import',
  ]);
  const returns = useList(`/portfolios/${p.id}/returns`, {}, ['prices', 'import']);
  const s = /** @type {any} */ (series.data);
  const rows = /** @type {any[]} */ (returns.data);
  const bench = BENCHMARKS.find(([k]) => k === p.benchmark)?.[1] || p.benchmark;
  return html`
    <div class="grid g4">
      <div class="card kpi">
        <div class="label">Value</div>
        <div class="value">
          <${Amt} v=${s?.end ?? p.value} cents=${false} />
        </div>
        <div class="delta dim">${p.builtFrom.length} account${p.builtFrom.length === 1
          ? ''
          : 's'}</div>
      </div>
      <div class="card kpi" data-help="time-weighted-return">
        <div class="label">Time-Weighted Return (${range})</div>
        <div class="value">${s ? html`<${Pct} v=${s.twr} />` : '…'}</div>
      </div>
      <div class="card kpi" data-help="money-weighted-return">
        <div class="label">Money-Weighted (IRR)</div>
        <div class="value">${s ? html`<${Pct} v=${s.irr} />` : '…'}</div>
      </div>
      <div class="card kpi">
        <div class="label">Contributed (${range})</div>
        <div class="value">${s ? html`<${Amt} v=${s.contributed} cents=${false} />` : '…'}</div>
        <div class="delta dim">${s
          ? html`growth <${Amt} v=${s.growth} signed cents=${false} />`
          : ''}</div>
      </div>
    </div>
    <div
      class="card mt"><h3>Value over Time<span class="spacer"></span><${Chips} label="Range" value=${range} onChange=${setRange} options=${RANGES} /></h3>
      ${series.error
        ? html`<${Failed} error=${series.error} />`
        : s
        ? html`<${TimeChart} tall label=${`${p.name}: value, net contributions and benchmark`} series=${[
          {
            name: p.name,
            color: '--accent',
            area: true,
            points: s.points.map((/** @type {any} */ x) => [x.date, x.value]),
          },
          {
            name: `Benchmark: ${bench}`,
            color: '--c10',
            dash: true,
            points: s.points.filter((/** @type {any} */ x) => x.benchmark != null)
              .map((/** @type {any} */ x) => [x.date, x.benchmark]),
          },
          {
            name: 'Net contributions',
            color: '--fg-muted',
            points: s.points.map((/** @type {any} */ x) => [x.date, x.contributions]),
          },
        ]} />${
          s.points.length && s.points.every((/** @type {any} */ x) => x.benchmark == null)
            ? html`<${Empty}>No prices for the benchmark yet</${Empty}>`
            : null
        }`
        : html`<${Loading} lines=${4} />`}</div>
    <div class="card mt"><h3>Returns by Period</h3>
      ${!rows ? html`<${Loading} />` : html`
        <${ListGrid} label="Time-weighted returns by period" name="portfolio-returns"
          rows=${[...rows.slice(0, -1), ...unsharedRows(p)]} foot=${rows.slice(-1)}
          columns=${RETURN_COLUMNS} rowKey=${(/** @type {any} */ r) => r.id} />
      `}</div>
  `;
}

/** @param {{ p: any }} props */
function Holdings({ p }) {
  const res = useApi(`/portfolios/${p.id}/holdings`, {}, ['prices', 'import']);
  const h = /** @type {any} */ (res.data);
  if (res.error) return html`<${Failed} error=${res.error} />`;
  if (!h) return html`<${Loading} />`;
  if (!h.holdings.length && !h.others.length) {
    return html`<${Empty}>Nothing held in these accounts yet</${Empty}>`;
  }
  return html`
    ${h.allocation.length
      ? html`
        <div class="card" data-help="allocation">
          <h3>Allocation</h3>
          <${AllocationChart} label=${`${p.name}: what it holds, by asset class`}
            slices=${h.allocation} />
        </div>
      `
      : null}
    <div class="mt">
      <${HoldingsGrid} name="portfolio-holdings" label=${msg.text('label.holdings-of', {
        name: p.name,
      })}
        holdings=${h.holdings} others=${h.others} weights=${true} accounts=${true}
        lots=${true}
        scope=${`/portfolios/${p.id}`}
        foot=${[
          { label: 'Cash in these accounts', value: h.cash },
          { label: 'Total', value: h.total },
          ...(h.optionsValue != null
            ? [{
              label: 'Options · capital at risk',
              value: h.optionsValue,
              note: msg.shown('label.at-risk', {
                unlimited: h.capitalAtRiskUnlimited ? 'yes' : 'no',
                risk: h.capitalAtRisk ?? '0',
              }),
            }]
            : []),
        ]} />
    </div>
  `;
}
