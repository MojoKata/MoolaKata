// The chart wrapper (requirements S17.4): Apache ECharts, loaded by a native import() only when
// a chart first draws, themed from tokens.css in both themes, with a table view a screen reader
// can read (S12.8) and no animation when the system asks for reduced motion.
import { useEffect, useRef, useState } from 'preact/hooks';
import { html } from '../app/html.js';
import { date, money, short } from '../kit/format.js';
import { theme } from '../store/prefs.js';
import { floats, num } from '../kit/dec.js';

/** @type {Promise<typeof import('echarts')> | null} */
let loading = null;
function echarts() {
  loading ??= import('echarts');
  return loading;
}

/**
 * A chart's ECharts instance, on an element of its own: drawn once the library has come, only
 * if the chart is still shown and its element still in the page; disposed when it goes, and
 * before the table takes its place (`leave`), so nothing ECharts does to its element (drawing
 * late, being disposed, clearing it) ever touches the table.
 * @param {boolean} table @param {any[]} deps @param {(chart: any) => void} draw
 */
function useEcharts(table, deps, draw) {
  const box = useRef(/** @type {HTMLDivElement | null} */ (null));
  const inst = useRef(/** @type {any} */ (null));
  useEffect(() => {
    const el = box.current;
    if (table || !el) return;
    let live = true;
    const observer = new ResizeObserver(() => inst.current?.resize());
    echarts().then((ec) => {
      // Come after the switch to the table, or after its element went: nothing to draw.
      if (!live || box.current !== el || !el.isConnected) return;
      inst.current = ec.init(el, null, { renderer: 'svg' });
      draw(inst.current);
      observer.observe(el);
    });
    return () => {
      live = false;
      observer.disconnect();
      inst.current?.dispose();
      inst.current = null;
    };
  }, [table, ...deps]);
  const leave = () => {
    inst.current?.dispose();
    inst.current = null;
  };
  return { box, leave };
}

/** @param {string} name */
function token(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

/**
 * A line or area chart of money over time.
 * @param {{ label: string, series: { name: string, color: string, points: [string, string][],
 *   dash?: boolean, area?: boolean, stack?: string }[], tall?: boolean }} p
 */
export function TimeChart({ label, series: given, tall }) {
  const series = floats(given);
  const [table, setTable] = useState(false);
  const themeNow = theme.value;

  const { box, leave } = useEcharts(table, [
    themeNow,
    JSON.stringify(series.map((s) => [s.name, s.points.length, s.points[s.points.length - 1]])),
  ], (/** @type {any} */ chart) => {
    const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
    const values = series.flatMap((s) => s.points.map(([, v]) => num(v)));
    const flat = values.every((v) => v === values[0]);
    // The step between the ticks ECharts chose, read once it has laid the axis out.
    const step = () => {
      const ticks = chart?.getModel().getComponent('yAxis').axis.scale.getTicks() || [];
      return ticks.length > 1 ? Math.abs(ticks[1].value - ticks[0].value) : 0;
    };
    chart.setOption({
      animation: !reduce,
      grid: { left: 64, right: 16, top: 16, bottom: 28 },
      textStyle: { fontFamily: token('--sans'), color: token('--fg-muted') },
      tooltip: {
        trigger: 'axis',
        backgroundColor: token('--bg-4'),
        borderColor: token('--border-strong'),
        textStyle: { color: token('--fg') },
        valueFormatter: (/** @type {number} */ v) => money(v.toFixed(2)),
      },
      xAxis: {
        type: 'time',
        axisLine: { lineStyle: { color: token('--border') } },
        axisLabel: { color: token('--fg-muted') },
      },
      yAxis: {
        type: 'value',
        scale: true,
        // A flat line (an account at $0) gets whole-dollar ticks, not $0.2 steps.
        minInterval: flat ? 1 : 0,
        splitLine: { lineStyle: { color: token('--border') } },
        axisLabel: {
          color: token('--fg-muted'),
          formatter: (/** @type {number} */ v) => short(v, step()),
        },
      },
      series: series.map((s) => ({
        name: s.name,
        type: 'line',
        stack: s.stack,
        // Every value stacks onto the running total, negatives too, so a stack's top edge is
        // the total (net worth: assets less liabilities).
        stackStrategy: s.stack ? 'all' : undefined,
        showSymbol: false,
        data: s.points.map(([d, v]) => [d, num(v)]),
        lineStyle: {
          color: token(s.color) || s.color,
          width: s.dash ? 1.5 : 2,
          type: s.dash ? 'dashed' : 'solid',
        },
        itemStyle: { color: token(s.color) || s.color },
        areaStyle: s.area ? { opacity: s.stack ? 0.55 : 0.12 } : undefined,
      })),
    }, true);
  });

  const days = [...new Set(series.flatMap((s) => s.points.map(([d]) => d)))].sort();
  const lookup = series.map((s) => new Map(s.points));
  return html`<div>
    ${
    table
      ? html`
        <div class="chart-table table-wrap" key="table">
          <table class="t">
            <caption class="sr-only">${label}</caption>
            <thead>
              <tr><th>Date</th>${series.map((s) => html`<th class="num">${s.name}</th>`)}</tr>
            </thead>
            <tbody>${days.map((d) =>
              html`<tr><td>${date(d)}</td>${
                lookup.map((m) =>
                  html`<td class="num amt">${m.has(d) ? money(m.get(d)) : '—'}</td>`
                )
              }</tr>`
            )}</tbody>
          </table>
        </div>
      `
      : html`
        <div class=${'chart-box amt' + (tall ? ' tall' : '')} ref=${box} role="img"
          aria-label=${label} key="chart"></div>
      `
  }
    <div class="chart-tools">
      ${
    series.length > 1
      ? html`<div class="legend">${
        series.map((s) =>
          html`<span><i style=${{ background: `var(${s.color})` }}></i>${s.name}</span>`
        )
      }</div><span class="spacer"></span>`
      : null
  }
      <button type="button" class="linklike small" aria-pressed=${table ? 'true' : 'false'}
        onClick=${() => {
    if (!table) leave();
    setTable(!table);
  }}>${table ? 'Show as chart' : 'Show as table'}</button>
    </div>
  </div>`;
}

/** The range chips charts share (S5.2.1). */
export const RANGES = /** @type {[string, string][]} */ ([
  ['1M', '1M'],
  ['3M', '3M'],
  ['YTD', 'YTD'],
  ['1Y', '1Y'],
  ['5Y', '5Y'],
  ['All', 'All'],
]);

/**
 * Any other chart: ECharts with the given option, behind the same table view.
 * @param {{ label: string, option: (token: (n: string) => string) => any, head: string[],
 *   rows: string[][], legend?: [string, string][], deps: any[] }} p
 */
function Chart({ label, option, head, rows, legend, deps }) {
  const [table, setTable] = useState(false);
  const themeNow = theme.value;
  const { box, leave } = useEcharts(table, [themeNow, ...deps], (/** @type {any} */ chart) => {
    const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
    chart.setOption({
      animation: !reduce,
      textStyle: { fontFamily: token('--sans'), color: token('--fg-muted') },
      tooltip: {
        backgroundColor: token('--bg-4'),
        borderColor: token('--border-strong'),
        textStyle: { color: token('--fg') },
      },
      ...option(token),
    }, true);
  });
  return html`<div>
    ${
    table
      ? html`
        <div class="chart-table table-wrap" key="table">
          <table class="t">
            <caption class="sr-only">${label}</caption>
            <thead>
              <tr>${head.map((h, i) => html`<th class=${i ? 'num' : ''}>${h}</th>`)}</tr>
            </thead>
            <tbody>${rows.map((r) =>
              html`<tr>${r.map((v, i) => html`<td class=${i ? 'num amt' : ''}>${v}</td>`)}</tr>`
            )}</tbody>
          </table>
        </div>
      `
      : html`<div class="chart-box amt" ref=${box} role="img" aria-label=${label} key="chart"></div>`
  }
    <div class="chart-tools">
      ${
    legend
      ? html`<div class="legend">${
        legend.map(([name, color]) =>
          html`<span><i style=${{ background: `var(${color})` }}></i>${name}</span>`
        )
      }</div>`
      : null
  }<span class="spacer"></span>
      <button type="button" class="linklike small" aria-pressed=${table ? 'true' : 'false'}
        onClick=${() => {
    if (!table) leave();
    setTable(!table);
  }}>${table ? 'Show as chart' : 'Show as table'}</button>
    </div>
  </div>`;
}

/**
 * Each asset class as an allocation names it (S5.2.4), in its order, with its color. Real
 * estate is drawn in the theme's neutral rather than a palette key (S12.8.1).
 */
export const ASSET_CLASSES = /** @type {[string, string, string][]} */ ([
  ['usStocks', 'US stocks', '--c8'],
  ['intlStocks', 'International stocks', '--c6'],
  ['bonds', 'Bonds', '--c10'],
  ['cash', 'Cash', '--c5'],
  ['crypto', 'Crypto', '--c3'],
  ['realEstate', 'Real estate', '--fg-muted'],
  ['metals', 'Metals', '--c12'],
  ['other', 'Other', '--c2'],
]);

/**
 * What is held by asset class (S5.2.4): a donut of each class's share, its legend naming each
 * with its share, and a table of each class's value and share.
 * @param {{ label: string, slices: { assetClass: string, value: string, weight: string }[] }} p
 */
export function AllocationChart({ label, slices }) {
  const meta = new Map(ASSET_CLASSES.map(([k, name, color]) => [k, { name, color }]));
  const other = { name: 'Other', color: '--c2' };
  const rows = slices.map((s) => ({ ...(meta.get(s.assetClass) || other), ...s }));
  return html`
    <${Chart} label=${label}
      legend=${rows.map((r) => [`${r.name} ${r.weight}%`, r.color])}
      head=${['Asset class', 'Value', 'Share']}
      rows=${rows.map((r) => [r.name, money(r.value), `${r.weight}%`])}
      deps=${[JSON.stringify(slices)]}
      option=${(/** @type {(n: string) => string} */ t) => ({
        tooltip: {
          trigger: 'item',
          backgroundColor: t('--bg-4'),
          borderColor: t('--border-strong'),
          textStyle: { color: t('--fg') },
          formatter: (/** @type {any} */ x) =>
            `${x.name}: ${money(x.data.amount)} · ${x.data.weight}%`,
        },
        series: [{
          type: 'pie',
          radius: ['55%', '80%'],
          avoidLabelOverlap: true,
          label: { show: false },
          data: rows.map((r) => ({
            name: r.name,
            value: num(r.value),
            amount: r.value,
            weight: r.weight,
            itemStyle: { color: t(r.color) },
          })),
        }],
      })} />
  `;
}

/**
 * Bars per period, one series beside another: planned against actual spending (S7.4).
 * @param {{ label: string, periods: string[], series: { name: string, color: string,
 *   values: string[] }[] }} p
 */
export function BarChart({ label, periods, series: given }) {
  const series = floats(given);
  return html`
    <${Chart} label=${label} legend=${series.map((s) => [s.name, s.color])}
      head=${['', ...series.map((s) => s.name)]}
      rows=${periods.map((p, i) => [p, ...series.map((s) => money(s.values[i]))])}
      deps=${[JSON.stringify([periods, series])]}
      option=${(/** @type {(n: string) => string} */ t) => ({
        grid: { left: 64, right: 16, top: 16, bottom: 28 },
        tooltip: {
          trigger: 'axis',
          backgroundColor: t('--bg-4'),
          borderColor: t('--border-strong'),
          textStyle: { color: t('--fg') },
          valueFormatter: (/** @type {number} */ v) => money(v.toFixed(2)),
        },
        xAxis: {
          type: 'category',
          data: periods,
          axisLine: { lineStyle: { color: t('--border') } },
          axisLabel: { color: t('--fg-muted') },
        },
        yAxis: {
          type: 'value',
          splitLine: { lineStyle: { color: t('--border') } },
          axisLabel: { color: t('--fg-muted'), formatter: (/** @type {number} */ v) => short(v) },
        },
        series: series.map((s) => ({
          name: s.name,
          type: 'bar',
          barMaxWidth: 18,
          data: s.values.map(num),
          itemStyle: { color: t(s.color) || s.color, borderRadius: [3, 3, 0, 0] },
        })),
      })} />
  `;
}

/**
 * Where the money went: income on the left flowing into spending on the right (S7.4).
 * @param {{ label: string, sources: { name: string, amount: string }[],
 *   uses: { name: string, amount: string }[] }} p
 */
export function FlowChart({ label, sources: s0, uses: u0 }) {
  const sources = floats(s0), uses = floats(u0);
  const colors = ['--c8', '--c5', '--c10', '--c3', '--c6', '--c12', '--c2', '--c4'];
  const total = sources.reduce((a, s) => a + num(s.amount), 0);
  return html`
    <${Chart} label=${label} head=${['', 'Amount']}
      rows=${[
        ...sources.map((s) => [`In: ${s.name}`, money(s.amount)]),
        ...uses.map((u) => [`Out: ${u.name}`, money(u.amount)]),
      ]}
      deps=${[JSON.stringify([sources, uses])]}
      option=${(/** @type {(n: string) => string} */ t) => ({
        tooltip: {
          backgroundColor: t('--bg-4'),
          borderColor: t('--border-strong'),
          textStyle: { color: t('--fg') },
          valueFormatter: (/** @type {number} */ v) => money(v.toFixed(2)),
        },
        series: [{
          type: 'sankey',
          left: 8,
          right: 120,
          top: 8,
          bottom: 8,
          nodeGap: 10,
          draggable: false,
          label: { color: t('--fg'), fontSize: 12 },
          lineStyle: { color: 'gradient', opacity: 0.35 },
          data: [
            ...sources.map((s, i) => ({
              name: s.name,
              itemStyle: { color: t(colors[i % colors.length]) },
            })),
            { name: 'Income', itemStyle: { color: t('--accent') } },
            ...uses.map((u, i) => ({
              name: u.name,
              itemStyle: { color: t(colors[(i + 2) % colors.length]) },
            })),
          ],
          // Every source into one Income node, which spreads into the uses in proportion.
          links: [
            ...sources.map((s) => ({ source: s.name, target: 'Income', value: num(s.amount) })),
            ...uses.map((u) => ({
              source: 'Income',
              target: u.name,
              value: Math.min(num(u.amount), total || num(u.amount)),
            })),
          ],
        }],
      })} />
  `;
}

/**
 * A projection's fan (S6.4.2): the 10th–90th and 25th–75th percentile bands with the median,
 * by year; or, for a model with bear, base and bull cases, those three paths instead.
 * @param {{ label: string, years: number[], p: Record<string, number[]>,
 *   paths?: Record<string, number[]> | null, marks?: [number, string][] }} p
 */
export function FanChart({ label, years, p: p0, paths: paths0, marks = [] }) {
  const p = floats(p0), paths = floats(paths0);
  const lines = paths && Object.keys(paths).length ? paths : null;
  const fmt = (/** @type {number} */ v) => money(String(Math.round(v)), { cents: false });
  return html`
    <${Chart} label=${label}
      legend=${lines
        ? [['Bear', '--c3'], ['Base', '--accent'], ['Bull', '--c5']]
        : [['Median', '--accent'], ['25th–75th percentile', '--accent'], [
          '10th–90th percentile',
          '--fg-muted',
        ]]}
      head=${lines ? ['Year', 'Bear', 'Base', 'Bull'] : ['Year', '10th', 'Median', '90th']}
      rows=${years.map((y, i) =>
        lines
          ? [String(y), fmt(lines.bear[i]), fmt(lines.base[i]), fmt(lines.bull[i])]
          : [String(y), fmt(p['10'][i]), fmt(p['50'][i]), fmt(p['90'][i])]
      )}
      deps=${[JSON.stringify([years, p['50'], lines])]}
      option=${(/** @type {(n: string) => string} */ t) => {
        const accent = t('--accent');
        const band = (
          /** @type {number[]} */ lo,
          /** @type {number[]} */ hi,
          /** @type {string} */ stack,
          /** @type {number} */ opacity,
        ) => [
          {
            type: 'line',
            data: lo,
            stack,
            symbol: 'none',
            lineStyle: { opacity: 0 },
            tooltip: { show: false },
          },
          {
            type: 'line',
            data: hi.map((v, i) => v - lo[i]),
            stack,
            symbol: 'none',
            lineStyle: { opacity: 0 },
            areaStyle: { color: accent, opacity },
            tooltip: { show: false },
          },
        ];
        return {
          grid: { left: 72, right: 16, top: 16, bottom: 28 },
          tooltip: {
            trigger: 'axis',
            backgroundColor: t('--bg-4'),
            borderColor: t('--border-strong'),
            textStyle: { color: t('--fg') },
            valueFormatter: (/** @type {number} */ v) => fmt(v),
          },
          xAxis: {
            type: 'category',
            data: years.map(String),
            axisLine: { lineStyle: { color: t('--border') } },
            axisLabel: { color: t('--fg-muted') },
          },
          yAxis: {
            type: 'value',
            splitLine: { lineStyle: { color: t('--border') } },
            axisLabel: { color: t('--fg-muted'), formatter: (/** @type {number} */ v) => short(v) },
          },
          series: lines
            ? [
              ['Bear', lines.bear, '--c3'],
              ['Base', lines.base, '--accent'],
              ['Bull', lines.bull, '--c5'],
            ].map(([name, data, color]) => ({
              name,
              type: 'line',
              data,
              symbol: 'none',
              lineStyle: { color: t(/** @type {string} */ (color)), width: 2 },
              itemStyle: { color: t(/** @type {string} */ (color)) },
            }))
            : [
              ...band(p['10'], p['90'], 'outer', 0.12),
              ...band(p['25'], p['75'], 'inner', 0.2),
              {
                name: 'Median',
                type: 'line',
                data: p['50'],
                symbol: 'none',
                lineStyle: { color: accent, width: 2.5 },
                itemStyle: { color: accent },
                markLine: marks.length
                  ? {
                    symbol: 'none',
                    label: { color: t('--fg-muted'), formatter: '{b}' },
                    lineStyle: { color: t('--border-strong'), type: 'dashed' },
                    data: marks.map(([year, name]) => ({ xAxis: String(year), name })),
                  }
                  : undefined,
              },
            ],
        };
      }} />
  `;
}

/** A retirement's three buckets (S6.5), in their order, each with its color. */
export const BUCKETS = /** @type {[string, string, string][]} */ ([
  ['taxable', 'Taxable', '--c8'],
  ['deferred', 'Tax-deferred', '--c10'],
  ['free', 'Tax-free', '--c5'],
]);

/**
 * A retirement's balance by bucket (S6.5.5): the median run's taxable, tax-deferred and
 * tax-free balances stacked by year, under its fan, with the first RMD year marked.
 * @param {{ label: string, years: number[], buckets: Record<string, (number | string)[]>,
 *   marks?: [number, string][] }} p
 */
export function BucketsChart({ label, years, buckets: given, marks = [] }) {
  const b = floats(given);
  const fmt = (/** @type {number} */ v) => money(String(Math.round(v)), { cents: false });
  return html`
    <${Chart} label=${label} legend=${BUCKETS.map(([, name, color]) => [name, color])}
      head=${['Year', ...BUCKETS.map(([, name]) => name)]}
      rows=${years.map((y, i) => [String(y), ...BUCKETS.map(([k]) => fmt(b[k][i]))])}
      deps=${[JSON.stringify([years, b, marks])]}
      option=${(/** @type {(n: string) => string} */ t) => ({
        grid: { left: 72, right: 16, top: 16, bottom: 28 },
        tooltip: {
          trigger: 'axis',
          backgroundColor: t('--bg-4'),
          borderColor: t('--border-strong'),
          textStyle: { color: t('--fg') },
          valueFormatter: (/** @type {number} */ v) => fmt(v),
        },
        xAxis: {
          type: 'category',
          data: years.map(String),
          axisLine: { lineStyle: { color: t('--border') } },
          axisLabel: { color: t('--fg-muted') },
        },
        yAxis: {
          type: 'value',
          splitLine: { lineStyle: { color: t('--border') } },
          axisLabel: { color: t('--fg-muted'), formatter: (/** @type {number} */ v) => short(v) },
        },
        series: BUCKETS.map(([k, name, color], i) => ({
          name,
          type: 'line',
          stack: 'buckets',
          data: b[k],
          symbol: 'none',
          lineStyle: { color: t(color), width: 1 },
          itemStyle: { color: t(color) },
          areaStyle: { color: t(color), opacity: 0.55 },
          markLine: i === 0 && marks.length
            ? {
              symbol: 'none',
              label: { color: t('--fg-muted'), formatter: '{b}' },
              lineStyle: { color: t('--border-strong'), type: 'dashed' },
              data: marks.map(([year, mark]) => ({ xAxis: String(year), name: mark })),
            }
            : undefined,
        })),
      })} />
  `;
}

/**
 * A projection's mix by year (S6.4.3.4): each asset class's share of the whole stacked by year,
 * as its Mix over Time moves it, under its fan, with each point marked by its date or age.
 * The shares come as fractions, drawn as percentages; a class held in no year is not sent.
 * @param {{ label: string, years: number[], mix: Record<string, (number | string)[]>,
 *   marks?: [number, string][] }} p
 */
export function MixChart({ label, years, mix: given, marks = [] }) {
  const m = floats(given);
  const classes = ASSET_CLASSES.filter(([k]) => k in m);
  const pct = (/** @type {number} */ v) => `${Math.round(v * 100)}%`;
  return html`
    <${Chart} label=${label} legend=${classes.map(([, name, color]) => [name, color])}
      head=${['Year', ...classes.map(([, name]) => name)]}
      rows=${years.map((y, i) => [String(y), ...classes.map(([k]) => pct(m[k][i]))])}
      deps=${[JSON.stringify([years, m, marks])]}
      option=${(/** @type {(n: string) => string} */ t) => ({
        grid: { left: 48, right: 16, top: 16, bottom: 28 },
        tooltip: {
          trigger: 'axis',
          backgroundColor: t('--bg-4'),
          borderColor: t('--border-strong'),
          textStyle: { color: t('--fg') },
          valueFormatter: (/** @type {number} */ v) => pct(v),
        },
        xAxis: {
          type: 'category',
          data: years.map(String),
          axisLine: { lineStyle: { color: t('--border') } },
          axisLabel: { color: t('--fg-muted') },
        },
        yAxis: {
          type: 'value',
          min: 0,
          max: 1,
          splitLine: { lineStyle: { color: t('--border') } },
          axisLabel: { color: t('--fg-muted'), formatter: (/** @type {number} */ v) => pct(v) },
        },
        series: classes.map(([k, name, color], i) => ({
          name,
          type: 'line',
          stack: 'mix',
          data: m[k],
          symbol: 'none',
          lineStyle: { color: t(color), width: 1 },
          itemStyle: { color: t(color) },
          areaStyle: { color: t(color), opacity: 0.55 },
          markLine: i === 0 && marks.length
            ? {
              symbol: 'none',
              label: { color: t('--fg-muted'), formatter: '{b}' },
              lineStyle: { color: t('--border-strong'), type: 'dashed' },
              data: marks.map(([year, mark]) => ({ xAxis: String(year), name: mark })),
            }
            : undefined,
        })),
      })} />
  `;
}

/**
 * Several paths by year on one chart, each its own color: projections' median paths side by
 * side (S6.6). A year a path has no figure for (it runs shorter) is left blank.
 * @param {{ label: string, years: number[],
 *   paths: { name: string, color: string, values: (number | string | null)[] }[] }} p
 */
export function PathsChart({ label, years, paths: given }) {
  const paths = given.map((x) => ({
    ...x,
    values: x.values.map((v) => v == null ? null : num(v)),
  }));
  const fmt = (/** @type {number | null} */ v) =>
    v == null ? '—' : money(String(Math.round(v)), { cents: false });
  return html`
    <${Chart} label=${label} legend=${paths.map((x) => [x.name, x.color])}
      head=${['Year', ...paths.map((x) => x.name)]}
      rows=${years.map((y, i) => [String(y), ...paths.map((x) => fmt(x.values[i] ?? null))])}
      deps=${[JSON.stringify([years, paths])]}
      option=${(/** @type {(n: string) => string} */ t) => ({
        grid: { left: 72, right: 16, top: 16, bottom: 28 },
        tooltip: {
          trigger: 'axis',
          backgroundColor: t('--bg-4'),
          borderColor: t('--border-strong'),
          textStyle: { color: t('--fg') },
          valueFormatter: (/** @type {number} */ v) => fmt(v),
        },
        xAxis: {
          type: 'category',
          data: years.map(String),
          axisLine: { lineStyle: { color: t('--border') } },
          axisLabel: { color: t('--fg-muted') },
        },
        yAxis: {
          type: 'value',
          splitLine: { lineStyle: { color: t('--border') } },
          axisLabel: { color: t('--fg-muted'), formatter: (/** @type {number} */ v) => short(v) },
        },
        series: paths.map((x) => ({
          name: x.name,
          type: 'line',
          data: x.values,
          symbol: 'none',
          lineStyle: { color: t(x.color), width: 2 },
          itemStyle: { color: t(x.color) },
        })),
      })} />
  `;
}

/** A day as a year and its fraction: 2026-07-02 is about 2026.5. */
const yearOf = (/** @type {string} */ day) => {
  const d = new Date(day + 'T00:00:00Z');
  const first = Date.UTC(d.getUTCFullYear(), 0, 1);
  return d.getUTCFullYear() + (d.getTime() - first) / (365.25 * 86400000);
};

/**
 * The bitcoin models side by side on a log scale, with the price history behind them
 * (S6.3.1.1): each path starts from today's price, the history's last close.
 * @param {{ rows: { model: string, path: [number, number][] }[], history: [string, any][],
 *   names: Record<string, string> }} p
 */
export function ModelsChart({ rows: given, history: closes, names }) {
  const rows = floats(given);
  const history = closes.map(([day, v]) => /** @type {[number, number]} */ ([yearOf(day), num(v)]));
  const colors = ['--c8', '--c6', '--c3', '--c10', '--c5'];
  // A path's first point is today's price: drawn where the history ends.
  const last = history.length ? history[history.length - 1][0] : 0;
  const shift = last ? last - Math.floor(last) : 0;
  const fmt = (/** @type {number} */ v) =>
    v >= 1e9
      ? `$${(v / 1e9).toFixed(1)}B`
      : v >= 1e6
      ? `$${(v / 1e6).toFixed(1)}M`
      : v >= 1e3
      ? `$${Math.round(v / 1e3)}K`
      : `$${Math.round(v)}`;
  const years = [
    ...new Set([...history.map(([y]) => Math.floor(y)), ...(rows[0]?.path.map(([y]) => y) || [])]),
  ];
  const closeIn = (/** @type {number} */ y) => {
    const inYear = history.filter(([x]) => Math.floor(x) === y);
    return inYear.length ? fmt(inYear[inYear.length - 1][1]) : '';
  };
  return html`
    <${Chart} label="Bitcoin's price history and the models' median paths, log scale"
      legend=${[
        ['Price history', '--fg'],
        ...rows.map((r, i) => [names[r.model] || r.model, colors[i % colors.length]]),
      ]}
      head=${['Year', 'Price history', ...rows.map((r) => names[r.model] || r.model)]}
      rows=${years.map((y) => [
        String(y),
        closeIn(y),
        ...rows.map((r) => {
          const at = r.path.find(([x]) => x === y);
          return at ? fmt(at[1]) : '';
        }),
      ])}
      deps=${[JSON.stringify(rows.map((r) => r.path.length)), history.length]}
      option=${(/** @type {(n: string) => string} */ t) => ({
        grid: { left: 64, right: 16, top: 16, bottom: 28 },
        tooltip: {
          trigger: 'axis',
          backgroundColor: t('--bg-4'),
          borderColor: t('--border-strong'),
          textStyle: { color: t('--fg') },
          valueFormatter: (/** @type {number} */ v) => fmt(v),
        },
        xAxis: {
          type: 'value',
          min: years.length ? years[0] : undefined,
          max: years.length ? years[years.length - 1] + shift : undefined,
          minInterval: 1,
          axisLabel: {
            color: t('--fg-muted'),
            formatter: (/** @type {number} */ y) => String(Math.floor(y)),
          },
          splitLine: { show: false },
        },
        yAxis: {
          type: 'log',
          splitLine: { lineStyle: { color: t('--border') } },
          axisLabel: { color: t('--fg-muted'), formatter: fmt },
        },
        series: [
          {
            name: 'Price history',
            type: 'line',
            symbol: 'none',
            data: history,
            lineStyle: { color: t('--fg'), width: 1 },
            itemStyle: { color: t('--fg') },
          },
          ...rows.map((r, i) => ({
            name: names[r.model] || r.model,
            type: 'line',
            symbol: 'none',
            data: r.path.map(([y, v]) => [y + shift, v]),
            lineStyle: { color: t(colors[i % colors.length]), width: 2 },
            itemStyle: { color: t(colors[i % colors.length]) },
          })),
        ],
      })} />
  `;
}

/**
 * A holding's price over time, its buys ▲ and sells ▼ marked on it (S5.2.3.3): each mark's
 * tooltip its day, quantity, price and account. The table view lists the trades.
 * @param {{ label: string, closes: { date: string, close: string }[],
 *   marks: { date: string, side: 'buy' | 'sell', quantity: string, price: string | null,
 *   account: string }[] }} p
 */
export function PriceChart({ label, closes, marks }) {
  const line = closes.map((c) => /** @type {[string, number]} */ ([c.date, num(c.close)]));
  // A mark sits on the trade's own price, or the close of its day when it has none.
  const at = new Map(line);
  const point = (/** @type {any} */ m) => [m.date, m.price != null ? num(m.price) : at.get(m.date)];
  const said = (/** @type {any} */ m) =>
    `${m.side === 'buy' ? 'Bought' : 'Sold'} ${m.quantity} at ${
      m.price != null ? money(m.price) : '—'
    } on ${date(m.date)} · ${m.account}`;
  const side = (/** @type {'buy' | 'sell'} */ s, /** @type {(n: string) => string} */ t) => ({
    name: s === 'buy' ? 'Buys' : 'Sells',
    type: 'scatter',
    symbol: 'triangle',
    symbolSize: 11,
    symbolRotate: s === 'buy' ? 0 : 180,
    itemStyle: { color: t(s === 'buy' ? '--ok' : '--deny') },
    tooltip: { trigger: 'item', formatter: (/** @type {any} */ x) => x.data.said },
    data: marks.filter((m) => m.side === s && point(m)[1] != null).map((m) => ({
      value: point(m),
      said: said(m),
    })),
  });
  return html`
    <${Chart} label=${label}
      legend=${[['Price', '--c8'], ['▲ Buys', '--ok'], ['▼ Sells', '--deny']]}
      head=${['Date', 'Trade', 'Quantity', 'Price', 'Account']}
      rows=${marks.map((m) => [
        date(m.date),
        m.side === 'buy' ? 'Buy' : 'Sell',
        String(m.quantity),
        m.price != null ? money(m.price) : '—',
        m.account,
      ])}
      deps=${[line.length, line[line.length - 1]?.[1], marks.length]}
      option=${(/** @type {(n: string) => string} */ t) => ({
        grid: { left: 64, right: 16, top: 16, bottom: 28 },
        tooltip: {
          trigger: 'axis',
          backgroundColor: t('--bg-4'),
          borderColor: t('--border-strong'),
          textStyle: { color: t('--fg') },
          valueFormatter: (/** @type {number} */ v) => money(v.toFixed(2)),
        },
        xAxis: {
          type: 'time',
          axisLine: { lineStyle: { color: t('--border') } },
          axisLabel: { color: t('--fg-muted') },
        },
        yAxis: {
          type: 'value',
          scale: true,
          splitLine: { lineStyle: { color: t('--border') } },
          axisLabel: { color: t('--fg-muted'), formatter: (/** @type {number} */ v) => short(v) },
        },
        series: [
          {
            name: 'Price',
            type: 'line',
            showSymbol: false,
            data: line,
            lineStyle: { color: t('--c8'), width: 2 },
            itemStyle: { color: t('--c8') },
          },
          side('buy', t),
          side('sell', t),
        ],
      })} />
  `;
}
