// Projections (requirements S6): the active plans being followed and the scenarios, one at a
// time below them with its fan or paths, its answer, the assumptions in full, and its inputs.
// A model, not a forecast.
import * as msg from '../kit/words.js';
import { useEffect, useRef, useState } from 'preact/hooks';
import { useLocation } from 'preact-iso';
import { html } from '../app/html.js';
import { awayFrom, said } from '../kit/amount.js';
import { api } from '../api/client.js';
import { useApi, useList, useSubmit } from '../app/hooks.js';
import { date, money } from '../kit/format.js';
import { useFormats } from '../kit/formats.js';
import { useTitle } from '../components/frame.js';
import { useDialogGuide, useGuide } from '../components/help.js';
import { Chips, Empty, Failed, Loading } from '../kit/bits.js';
import { Icon } from '../kit/icon.js';
import { Dialog, openDialog } from '../kit/dialog.js';
import {
  errAt,
  Field,
  FormError,
  Input,
  ReadValue,
  Seg,
  Select,
  SpinInput,
  Switch,
  TypedInput,
  useReading,
} from '../kit/fields.js';
import { toast } from '../kit/toast.js';
import { BucketsChart, FanChart, MixChart, PathsChart, TimeChart } from '../charts/chart.js';
import { copied, num } from '../kit/dec.js';
import { Record as Rec, whyNot } from '../app/draft.js';
import { DraftForm, saveNow, saveOne, useDraft } from '../components/draft-form.js';
import { FIELDS } from '../api/fields.js';
import { Action, StatePill } from '../kit/state.js';
import { MODEL_NAMES } from '../app/models.js';
import { ListGrid } from '../components/listgrid.js';
import { later, openMenu } from '../app/later.js';

// Drawn or opened only after the first paint: loaded by import() (S17.3.4).
const ShareDialog = later(() => import('../components/share.js'), 'ShareDialog');

const GOAL = /** @type {Record<string, [string, string]>} */ ({
  retirement: ['Retirement', 'retire'],
  savings: ['Savings target', 'target'],
  education: ['Education', 'grad'],
});
const TILE = /** @type {Record<string, string>} */ ({
  retirement: 'retirement',
  savings: 'banking',
  education: 'education',
});
export const COST_BASIS = /** @type {[string, string][]} */ ([
  ['public', 'Public four-year, in-state (shipped average)'],
  ['private', 'Private nonprofit four-year (shipped average)'],
  ['typed', 'Typed'],
]);
// A retirement's buckets as the screen names them, and the order its needs are drawn from,
// the one it starts with first (S6.5.4).
const BUCKET_NAMES = /** @type {Record<string, string>} */ ({
  taxable: 'taxable',
  deferred: 'tax-deferred',
  free: 'tax-free',
});
export const DRAW_FROM = ['taxable', 'deferred', 'free'];
const DRAW_ORDERS = [
  DRAW_FROM,
  ['taxable', 'free', 'deferred'],
  ['deferred', 'taxable', 'free'],
  ['deferred', 'free', 'taxable'],
  ['free', 'taxable', 'deferred'],
  ['free', 'deferred', 'taxable'],
];
/** An order in words: *taxable, then tax-deferred, then tax-free*. @param {string[]} [o] */
const drawOrder = (o) => (o || DRAW_FROM).map((k) => BUCKET_NAMES[k]).join(', then ');
/** @param {string} s */
const capital = (s) => s.charAt(0).toUpperCase() + s.slice(1);
const TONE = /** @type {Record<string, string>} */ ({
  'on track': 'ok',
  ahead: 'ok',
  behind: 'warn',
});

/** @param {number} x */
const pct = (x) => `${Math.round(num(x) * 100)}%`;
/** @param {number} v */
const dollars = (v) => money(String(Math.round(num(v))), { cents: false });
/** Dollars drawn as an amount, blurred in privacy mode (S12.3). @param {number} v */
const shown = (v) => html`<span class="amt">${dollars(v)}</span>`;

/** @param {{ id?: string }} p */
export default function Projections({ id }) {
  useTitle('Projections');
  useGuide('projections');
  const loc = useLocation();
  const list = useList('/projections', {}, ['share']);
  const rows = /** @type {any[]} */ (list.data);
  if (list.error) return html`<${Failed} error=${list.error} />`;
  if (!rows) return html`<${Loading} lines=${6} />`;
  const create = () =>
    openDialog(NewProjection, {}).then((p) => {
      if (p) {
        list.reload();
        loc.route(`/ui/projections/${p.id}`);
      }
    });
  const comparing = id === 'compare';
  const current = comparing
    ? null
    : rows.find((r) => r.id === id) || rows.find((r) => r.active) || rows[0];
  const active = rows.filter((r) => r.active);
  const scenarios = rows.filter((r) => !r.active);
  const item = (/** @type {any} */ r) =>
    html`
      <a class=${'list-item' + (current && r.id === current.id ? ' sel' : '')}
        href=${`/ui/projections/${r.id}`} style=${{ color: 'inherit' }}>
            <div class=${'tile t-' + (TILE[r.goal] || 'banking')}><${Icon}
              name=${GOAL[r.goal]?.[1] || 'target'} /></div>
            <div class="grow"><span class="row-name">${r.name}</span> ${r.status
              ? html`<span class=${'pill ' + (TONE[r.status] || '')}>${r.status}</span>`
              : null}
              <div class="row-more">${said(r.headline)} · on ${r.builtOnLabel}${r.access.mine
                ? ''
                : ` · shared by ${r.ownerName}`}</div></div></a>
    `;
  return html`
    <div class="grid g2">
      <div class="card"><h3>Active</h3>
        ${active.length ? active.map(item) : html`<${Empty}>None yet</${Empty}>`}</div>
      <div class="card">
        <h3>Scenarios<span class="spacer"></span><${Action} class="btn sm" why=${comparable(rows)
          ? null
          : 'Compare needs two or more projections of one goal type.'}
        onClick=${() => loc.route('/ui/projections/compare')}>Compare</${Action}><button
        type="button" class="btn sm" onClick=${create}><${Icon} name="plus" /> New
        Projection</button></h3>
        ${scenarios.length ? scenarios.map(item) : html`<${Empty}>None</${Empty}>`}</div>
    </div>
    ${comparing
      ? html`<${Compare} rows=${rows} />`
      : current
      ? html`<${Detail} key=${current.id} id=${current.id} reloadList=${list.reload} />`
      : html`<${Empty} action=${html`<button type="button" class="btn primary" onClick=${create}>
          <${Icon} name="plus" /> New Projection</button>`}>No projections yet</${Empty}>`}
  `;
}

/** Whether some goal type has two or more projections to compare (S6.6). @param {any[]} rows */
function comparable(rows) {
  return Object.keys(GOAL).some((g) => rows.filter((r) => r.goal === g).length > 1);
}

// Each goal's figures in a row of Compare: its chance, its median at its target, and the
// monthly saving that would reach it (S6.6, S6.2).
const COMPARED = /** @type {Record<string, [string, string, string | null]>} */ ({
  retirement: ['Chance the Money Lasts', 'Median at Retirement', null],
  savings: ['Chance of the Target', 'Median by the Date', 'Monthly Saving for a 90% Chance'],
  education: ['Funded', 'Median When School Starts', 'Monthly Saving to Fund It'],
});
const COLORS = ['--c8', '--c5', '--c10', '--c3', '--c6', '--c12', '--c2', '--c4'];

/**
 * Projections compared (S6.6), on the grid (S12.20): each one's name and kind, then its goal's
 * figures; one with no answer yet says why across them.
 * @param {[string, string, string | null]} cols
 */
const comparedColumns = (cols) => {
  const figures = cols.filter(Boolean).length;
  return [
    {
      id: 'projection',
      header: 'Projection',
      grow: true,
      value: (/** @type {any} */ x) => x.name,
      filter: { kind: 'text', value: (/** @type {any} */ x) => x.name },
      cell: (/** @type {any} */ x) =>
        html`<a href=${`/ui/projections/${x.id}`}>${x.name}</a>${
          x.result.answer
            ? html`${' '}<span class="pill">${x.active ? 'active' : 'scenario'}</span>`
            : null
        }`,
    },
    ...cols.filter(Boolean).map((header, i) => ({
      id: `figure-${i}`,
      header,
      width: 200,
      num: true,
      spanColumns: i === 0 ? (/** @type {any} */ x) => (x.result.answer ? 1 : figures) : undefined,
      cell: (/** @type {any} */ x) =>
        x.result.answer
          ? compared(x.result.answer)[i]
          : i === 0
          ? html`<span class="dim">${said(x.headline)}</span>`
          : '',
    })),
  ];
};

/** Its figures, each amount drawn as one, blurred in privacy mode (S12.3). @param {any} a */
function compared(a) {
  if (a.kind === 'retirement') {
    return [
      `${pct(a.chance)} to ${a.horizonAge}`,
      html`${shown(a.atRetirement)} (${a.retireYear})`,
      null,
    ];
  }
  const needed = a.neededMonthly === null ? 'none reaches it' : shown(a.neededMonthly);
  if (a.kind === 'education') {
    return [`${Math.round(num(a.funded))}%`, html`${shown(a.atStart)} (${a.firstYear})`, needed];
  }
  return [pct(a.chance), html`${shown(a.atTarget)} (${date(a.date)})`, needed];
}

/**
 * Compare (S6.6): two or more projections of one goal type side by side, each one's answer
 * in a row and their median paths on one chart, each worked out as it is when opened.
 * @param {{ rows: any[] }} p
 */
function Compare({ rows }) {
  useGuide('projections');
  const goals = Object.keys(GOAL).filter((g) => rows.filter((r) => r.goal === g).length > 1);
  const [goal, setGoal] = useState(goals[0] || 'retirement');
  const of = rows.filter((r) => r.goal === goal);
  const [picked, setPicked] = useState(/** @type {string[]} */ (of.map((r) => r.id)));
  const chosen = of.filter((r) => picked.includes(r.id));
  const [got, setGot] = useState(/** @type {Record<string, any>} */ ({}));
  const [error, setError] = useState(/** @type {any} */ (null));
  const want = chosen.map((r) => r.id).filter((i) => !got[i]);
  useEffect(() => {
    let live = true;
    Promise.all(want.map((i) => api.get(`/projections/${i}`))).then((xs) => {
      if (live && xs.length) {
        setGot((g) => ({ ...g, ...Object.fromEntries(xs.map((x) => [x.id, x])) }));
      }
    }, (e) => live && setError(e));
    return () => {
      live = false;
    };
  }, [want.join()]);
  const choose = (/** @type {string} */ g) => {
    setGoal(g);
    setPicked(rows.filter((r) => r.goal === g).map((r) => r.id));
  };
  const flip = (/** @type {string} */ i) =>
    setPicked(picked.includes(i) ? picked.filter((x) => x !== i) : [...picked, i]);
  const ready = chosen.map((r) => got[r.id]).filter(Boolean);
  const drawn = ready.filter((x) => x.result.answer);
  const cols = COMPARED[goal];
  const years = [...new Set(drawn.flatMap((x) => x.result.years))].sort((a, b) => a - b);
  return html`
    <div class="toolbar mt"><b style=${{ fontSize: '16px' }}>Compare</b>
      <${Chips} label="Goal type" value=${goal} onChange=${choose}
        options=${goals.map((g) => [g, GOAL[g][0]])} /></div>
    <div class="card mt" data-help="compare">
      <div class="chips" role="group" aria-label="Projections to compare">${of.map((r) =>
        html`
          <button type="button" class=${'chip' + (picked.includes(r.id) ? ' on' : '')}
            aria-pressed=${picked.includes(r.id) ? 'true' : 'false'} onClick=${() => flip(r.id)}>${r
              .name}</button>
        `
      )}</div>
      ${error
        ? html`<${Failed} error=${error} />`
        : chosen.length < 2
        ? html`<${Empty}>Choose two or more to compare</${Empty}>`
        : ready.length < chosen.length
        ? html`<${Loading} lines=${chosen.length} />`
        : html`
          <div class="mt">
            <${ListGrid} label="Their answers" name="projections-compared" rows=${ready}
              rowKey=${(/** @type {any} */ x) => x.id} columns=${comparedColumns(cols)} />
          </div>
        `}
    </div>
    ${!error && chosen.length > 1 && ready.length === chosen.length
      ? html`
        <div class="card mt">
          <h3>Median Paths</h3>
          <${PathsChart} label="Their median paths by year" years=${years} paths=${drawn.map((
            x,
            i,
          ) => ({
            name: x.name,
            color: COLORS[i % COLORS.length],
            values: years.map((y) => {
              const k = x.result.years.indexOf(y);
              return k < 0 ? null : x.result.percentiles['50'][k];
            }),
          }))} />
        </div>
      `
      : null}
  `;
}

/** @param {{ id: string, reloadList: () => void }} p */
function Detail({ id, reloadList }) {
  const res = useApi(`/projections/${id}`, {}, ['share']);
  const x = /** @type {any} */ (res.data);
  if (res.error) return html`<${Failed} error=${res.error} />`;
  if (!x) return html`<${Loading} lines=${8} />`;
  const reload = () => {
    res.reload();
    reloadList();
  };
  const activate = () =>
    openDialog(MakeActive, { p: x }).then((done) => {
      if (done) {
        toast(`${x.name} is the active plan`);
        reload();
      }
    });
  return html`
    <div class="toolbar mt">
      <b style=${{ fontSize: '16px' }}>${x.name}</b> <span class="small dim">${GOAL[x.goal]?.[0] ||
        x.goal} · on ${x.builtOnLabel}</span> ${x.active
        ? html`<span class=${'pill ' + (TONE[x.status] || '')}>active${
          x.status && x.status !==
              'untracked'
            ? ` · ${x.status}`
            : ''
        }</span>`
        : html`<span class="pill">scenario</span>`}<span class="spacer"></span><${Action} why=${whyNot(
          x,
          'shareable',
        )}
        onClick=${() =>
          openDialog(ShareDialog, { kind: 'projection', id: x.id, name: x.name }).then(
            reload,
          )}><${Icon} name="share" /> Share</${Action}>
      ${!x.access.mine
        ? html`
          <span class="small dim"
            style=${{
              display: 'flex',
              gap: '6px',
              alignItems: 'center',
            }}>Show on my Dashboard<${Switch} on=${x.shown} label="Show on my Dashboard"
                      id="show-on-dashboard" onChange=${() =>
                        showOnDashboard(x).then(reload, (/** @type {any} */ e) =>
                          toast(e.message))} /></span>
        `
        : null}
      ${!x.active
        ? html`
          <${Action} class="btn primary" why=${whyNot(x, 'configurable')}
            onClick=${activate}>Make Active</${Action}>
        `
        : html`<${Action} why=${whyNot(x, 'configurable')} onClick=${() =>
          api.post(`/projections/${x.id}/deactivate`).then(() => {
            toast('It is a scenario again');
            reload();
          })}>Stop Following</${Action}>`}
    </div>
    ${x.tracking && x.tracking.status !== 'untracked'
      ? html`<${Tracking} x=${x} />`
      : x.active
      ? html`
        <div class="mt">
          <${StatePill} why=${`${
            x.builtOn?.kind === 'typed'
              ? 'Built on a typed amount'
              : 'None of the accounts it is built on is left'
          }: there is no balance to track it against.`}>untracked</${StatePill}></div>
      `
      : null}
    <div class="grid g-main mt">
      ${x.result.answer ? html`<${Projected} x=${x} />` : html`<${Unready} x=${x} />`}
      <div class="grid" style=${{ alignContent: 'start' }}>
        ${x.result.answer ? html`<${Answer} a=${x.result.answer} />` : null}
        <${Inputs} x=${x} reload=${reload} />
      </div>
    </div>
  `;
}

/**
 * Its fan or its bear, base and bull paths, and the assumptions in full under them (S6.9): what
 * it starts from, the returns, inflation, fees, the bitcoin model, the seed, and what it leaves
 * out. Read only, so a linked household's window shows it as its owner does (S12.10.3.4).
 * @param {{ x: any }} p
 */
export function Projected({ x }) {
  const [real, setReal] = useState('nominal');
  const r = x.result;
  const a = r.answer;
  const p = real === 'real' ? r.real : r.percentiles;
  // Its Mix over Time's points, marked on the fan and on Mix by Year (S6.4.3.4).
  const points = mixMarks(r.mixPoints || []);
  const marks = /** @type {[number, string][]} */ ([
    ...(a.kind === 'retirement'
      ? [[a.retireYear, 'retires']]
      : a.kind === 'education'
      ? [[a.firstYear, 'school starts']]
      : []),
    ...points,
  ]);
  // The cases and the bitcoin model follow the bitcoin in its mix: one not shared every
  // account it is built on sees neither, the fan in their place (S6.3.1.4).
  const cases = r.weights && Object.keys(r.scenarios || {}).length ? r.scenarios : null;
  // No mix for one not shared every account it is built on: it is what they hold (S6.1).
  const classes = r.weights
    ? inOrder(r.weights).map((k) =>
      `${r.assumptions.classes[k] ? labelOf(k) : k} ${Math.round(num(r.weights[k]) * 100)}%`
    ).join(', ')
    : 'its mix: not shared with you';
  return html`
    <div class="card">
      <h3>Projected Value · ${cases
        ? 'Bear, Base and Bull'
        : `Monte Carlo, ${r.runs.toLocaleString()} runs`}<span class="spacer"></span>
      <${Chips} label="Dollars" value=${real} onChange=${setReal}
        options=${[['nominal', 'Nominal'], ['real', "Today's dollars"]]} /></h3>
      <${FanChart} label=${`${x.name}: projected value by year`} years=${r.years} p=${p}
        paths=${real === 'nominal' ? cases : null} marks=${marks} />
      ${r.buckets
        ? html`
          <div data-help="balance-by-bucket">
            <h4 class="mt">Balance by Bucket</h4>
            <${BucketsChart} label=${`${x.name}: the median run's balance by bucket and year`}
              years=${r.years} buckets=${r.buckets} marks=${a.rmd
                ? [[a.rmd.year, 'RMDs start']]
                : []} />
          </div>
        `
        : null}
      ${r.mixByYear
        ? html`
          <div data-help="mix-by-year">
            <h4 class="mt">Mix by Year</h4>
            <${MixChart} label=${`${x.name}: its mix of asset classes by year`} years=${r.years}
              mix=${r.mixByYear} marks=${points} />
          </div>
        `
        : null}
      <div class="small dim" data-help="projected-value">
        <div>Starts from: ${shown(r.start)} (${classes})</div>
        <div>Returns (${x.access?.mine ? 'your' : `${x.ownerName}'s`} assumptions): ${inOrder(
          r.weights || r.assumptions.classes,
        ).map((k) =>
          `${labelOf(k)} ${r.assumptions.classes[k].return}% ± ${
            r.assumptions.classes[k].volatility
          }%`
        ).join(', ')}</div>
        ${r.pastYears
          ? html`<div data-help="past-years">Returns: whole past years, ${r.pastYears.from} to ${r.pastYears.to}</div>`
          : null}
        <div>Inflation: ${r.assumptions.inflation}% · Fees: ${x.inputs.fees}% a year</div>
        ${a.kind === 'retirement' && r.assumptions.incomeTaxRate != null
          ? html`<div>Taxes: income ${r.assumptions.incomeTaxRate}%, gains ${r.assumptions.gainsTaxRate}% · Drawn from ${
            drawOrder(x.inputs.drawFrom)
          }</div>`
          : null}
        ${r.weights &&
            (r.noBitcoinPrice ||
              (r.bitcoinModel !== 'assumption' && num(r.bitcoinShare ?? 0) > 0))
          ? html`<div>Bitcoin: ${
            r.noBitcoinPrice ? 'no model, no price yet' : `the ${MODEL_NAMES[r.bitcoinModel]} model`
          }</div>`
          : null}
        <div>Seed: ${r.seed}</div>
      </div>
      ${r.rmdElsewhere?.length
        ? html`<p class="small dim" data-help="counted-with-rmds">${
          r.rmdElsewhere.map((
            /** @type {any} */ o,
            /** @type {number} */ i,
          ) => `${i ? '; ' : ''}${o.account}: counted with ${o.person}'s RMDs`)
        }</p>`
        : null}
      ${r.drawnOtherwise?.length
        ? html`<p class="small dim" data-help="drawn-otherwise">${
          r.drawnOtherwise.map((/** @type {any} */ o, /** @type {number} */ i) =>
            `${i ? '; ' : ''}${CLASS_NAMES[o.assetClass]}: drawn from ${
              drawnFrom(o, x.access?.mine ? 'your' : `${x.ownerName}'s`)
            }`
          )
        }</p>`
        : null}
      ${x.basisNote
        ? html`<p class="small dim" data-help="basis-not-known">${said(x.basisNote)}</p>`
        : null}
      ${r.leftOut?.length
        ? html`<p class="small dim" data-help="left-out">Left out: ${
          r.leftOut.map((/** @type {any} */ o, /** @type {number} */ i) =>
            html`${i ? '; ' : ''}${o.name} ${shown(o.value)}`
          )
        }</p>`
        : null}
    </div>
  `;
}

/**
 * How a class it holds is drawn in a run of whole past years, where not from them (S6.4.2.5.1,
 * S6.4.2.5.2): by its bitcoin model, or from the assumptions in every year of the span, or
 * before its first year shipped and after its last.
 * @param {{ by: string, before: number | null, after: number | null }} o
 * @param {string} whose
 */
function drawnFrom(o, whose) {
  if (o.by === 'model') return 'its bitcoin model';
  const when = [o.before ? `before ${o.before}` : '', o.after ? `after ${o.after}` : '']
    .filter(Boolean).join(' and ');
  return `${whose} assumptions${when ? ` ${when}` : ''}`;
}

/**
 * Its Mix over Time's points as the charts mark them (S6.4.3.4): by the date, or whose age
 * it is (*Jane at 65*).
 * @param {{ year: number, date?: string, name?: string, age?: number }[]} points
 * @returns {[number, string][]}
 */
function mixMarks(points) {
  return points.map((p) => [p.year, p.date ? date(p.date) : `${p.name} at ${p.age}`]);
}

/** The inputs' names on the screen, for a refusal said away from its field (S12.15.4). */
const LABELS = { builtOn: 'Built on', personId: 'Person' };

/**
 * Why it can't be worked out yet, in place of its figures: a person it names without a birth
 * year, or gone (R3.11, S10.10). Each is refused at its field at Run until set; here, away from
 * it, each names its field where its words don't (S12.15.4).
 * @param {{ x: any }} p
 */
export function Unready({ x }) {
  return html`
    <div class="card">
      <h3>Projected Value</h3>
      <div class="notice warn" role="alert">
        <${Icon} name="alert" />
        <div>Not worked out:<ol
        class="asks">${x.result.unready.map((/** @type {any} */ u) =>
          html`<li>${said(awayFrom(u, LABELS))}</li>`
        )}</ol></div>
      </div>
    </div>
  `;
}

/** The goal type's answer (S6.2). @param {{ a: any }} p */
export function Answer({ a }) {
  if (a.kind === 'education') return html`<${EducationAnswer} a=${a} />`;
  if (a.kind === 'retirement') {
    return html`
      <div class="card kpi">
        <div class="label">Chance the Money Lasts to ${a.horizonAge}</div>
        <div class=${'value ' + (num(a.chance) >= 0.9 ? 'up' : '')}>${pct(a.chance)}</div>
        <div class="delta dim">median at retirement (${a.retireYear}) ${shown(
          a.atRetirement,
        )}</div>
        ${a.taxes != null
          ? html`
            <div class="delta dim"
              data-help="taxes-on-withdrawals">Taxes on withdrawals and RMDs (median, today's dollars): ${shown(
                a.taxes,
              )}</div>
          `
          : null}
        ${a.rmd
          ? html`
            <div class="delta dim"
              data-help="rmds-from">RMDs from ${a.rmd.year} (${a.rmd
                .name} at ${a.rmd.age})</div>
          `
          : null}
      </div>
    `;
  }
  return html`
    <div class="card kpi">
      <div class="label">Chance of ${shown(a.target)} by ${date(a.date)}</div>
      <div class=${'value ' + (num(a.chance) >= 0.9 ? 'up' : '')}>${pct(a.chance)}</div>
      <div class="delta dim">saving ${shown(a.monthly)} a month; ${a.neededMonthly === null
        ? 'no monthly saving reaches it by then'
        : html`${shown(a.neededMonthly)} a month would reach it with a 90% chance`}</div>
    </div>
  `;
}

/** The education goal's answer (S6.2.2): the balance when school starts against what its
 * years will cost. */
/** @param {{ a: any }} p */
export function EducationAnswer({ a }) {
  const funded = Math.round(num(a.funded));
  return html`
    <div class="card kpi">
      <div class="label">Funded for ${a.name}'s ${a.years} Years of School</div>
      <div class=${'value ' + (funded >= 100 ? 'up' : '')}>${funded}%</div>
      <div
        class="delta dim">median ${shown(a.atStart)} when school starts in ${a
          .firstYear}, against ${shown(a.needed)} needed then${a.neededMonthly === null
          ? '; no monthly saving reaches it by then'
          : a.neededMonthly
          ? html`; ${shown(a.neededMonthly)} a month would fund it fully`
          : ''}</div>
    </div>
  `;
}

/**
 * A 529's Goal tab (S1.8.4): its beneficiary's education projection, with its fan and answer.
 * The account's page loads it on the tab's first use, its cards with it (S17.3.4).
 * @param {{ a: any }} p
 */
export function EducationGoal({ a }) {
  const res = useApi(`/accounts/${a.id}/goal`, {}, ['import']);
  const v = /** @type {any} */ (res.data);
  const start = useSubmit(async () => {
    await api.post(`/accounts/${a.id}/goal`);
    toast('Education projection made');
    res.reload();
  });
  if (res.error) return html`<${Failed} error=${res.error} />`;
  if (!v) return html`<${Loading} />`;
  if (!v.beneficiary) {
    return html`<${Empty} action=${html`<a class="btn sm" href=${`/ui/accounts/${a.id}/settings`}>Settings</a>`}>No beneficiary chosen</${Empty}>`;
  }
  const x = v.projection;
  if (!x) {
    return html`<${Empty} action=${html`
      <button type="button" class="btn primary" disabled=${start.busy}
        onClick=${() => start.run().catch(() => {})}><${Icon} name="plus" /> Project ${v.beneficiary
          .name}'s
              Education</button>
    `}>No education projection yet</${Empty}>`;
  }
  const r = x.result;
  const ans = r.answer;
  return html`
    <div
      class="toolbar"><span class="small dim">Education projection <b>${x.name}</b>${x.active
        ? ' · active'
        : ' · a scenario'}</span>${x.status && x.status !== 'untracked'
        ? html`<span class="pill">${x.status}</span>`
        : null}<span class="spacer"></span><a class="small" href=${`/ui/projections/${x.id}`}>Change it in Projections</a></div>
    <div class="grid g-main">
      <div class="card">
        <h3>${ans.name}'s College Fund<span class="spacer"></span><span
        class=${'pill ' + (num(ans.funded) >= 100 ? 'ok' : 'warn')}>${Math.round(
          num(
            ans
              .funded,
          ),
        )}% funded</span></h3>
        <${FanChart} label=${`${x.name}: projected balance by year`} years=${r.years}
          p=${r.percentiles} marks=${[[ans.firstYear, 'school starts']]} />
        <p
          class="small dim"><span>Years of school: ${ans.years}, from ${ans
            .firstYear}</span> · <span>Cost per year: ${shown(ans.costToday)} today, ${ans
              .costBasis === 'typed'
            ? 'typed'
            : `the shipped ${ans.costBasis} average`}</span> · <span>Education inflation: ${r
            .assumptions.educationInflation}% a year</span></p>
      </div>
      <div class="grid" style=${{ alignContent: 'start' }}>
        <${EducationAnswer} a=${ans} />
        <div class="card facts"><h3>Its Years</h3>${ans.costs.map((
          /** @type {number} */ c,
          /** @type {number} */ i,
        ) =>
          html`<div class="list-item"><span class="grow dim">${ans.firstYear + i}</span>${
            shown(
              c,
            )
          }</div>`
        )}</div>
      </div>
    </div>
  `;
}

/**
 * The asset classes keyed in `by`, in their stated order (`CLASSES`), never the order the keys
 * arrive in (#778).
 * @param {Record<string, unknown>} by
 */
function inOrder(by) {
  return CLASSES.map(([k]) => k).filter((k) => k in by);
}

/** @param {string} k */
function labelOf(k) {
  return /** @type {Record<string, string>} */ ({
    usStocks: 'US stocks',
    intlStocks: 'international stocks',
    bonds: 'bonds',
    cash: 'cash',
    crypto: 'crypto',
    realEstate: 'real estate',
    metals: 'metals',
  })[k] || k;
}

/** The actual balance against the baseline it was made active with. @param {{ x: any }} p */
export function Tracking({ x }) {
  const t = x.tracking;
  const at = (/** @type {number} */ k) =>
    t.band.map((/** @type {any[]} */ b) => [b[0], String(b[k])]);
  return html`
    <div class="card mt"><h3>Tracking since ${date(t.since)}<span class="spacer"></span><span
      class=${'pill ' + (TONE[t.status] || '')}>${t.status}</span>${t.partial
        ? html`
          ${' '}<${StatePill}
            why="Some of the accounts it is built on are not shared with you: the status is the whole projection's, the balance only that of the accounts you can see."
          >partly shared</${StatePill}>
        `
        : null}</h3>
      ${t.points.length > 1
        ? html`<${TimeChart} label=${
          t.partial
            ? 'Actual balance of the accounts shared with you'
            : 'Actual balance against the baseline'
        } series=${[
          { name: 'Actual', color: '--accent', points: t.points.map(([d, v]) => [d, String(v)]) },
          ...(t.partial ? [] : [
            { name: 'Baseline median', color: '--fg-muted', dash: true, points: at(2) },
            { name: '10th percentile', color: '--border-strong', dash: true, points: at(1) },
            { name: '90th percentile', color: '--border-strong', dash: true, points: at(3) },
          ]),
        ]} />`
        : html`<${Empty}>Nothing to chart yet</${Empty}>`}
    </div>
  `;
}

/** The person's own record, as Show on my Dashboard changes its shown projections. */
class ShownRec extends Rec {
  /** @override */
  static prefix = 'User';
  /** @override */
  static fields = FIELDS.UserRecord;
}

/**
 * A shared active projection shown on the receiver's Dashboard, or no longer (S6.8.3): a set
 * of their own record's.
 * @param {any} x
 */
async function showOnDashboard(x) {
  const me = await api.get('/profile');
  const ids = /** @type {string[]} */ (me.shownProjectionIds);
  await saveOne(ShownRec, { id: me.id, version: me.version, shownProjectionIds: ids }, {
    shownProjectionIds: x.shown ? ids.filter((i) => i !== x.id) : [...ids, x.id],
  });
}

/** A projection (S6.6), as its drafts make it and change its inputs. */
class ProjRec extends Rec {
  /** @override */
  static prefix = 'Prjct';
  /** @override */
  static fields = FIELDS.ProjectionRecord;
  /** @override */
  static defaults = { rebaseline: false };
}

/**
 * The inputs, saved with Run. An active projection asks whether its baseline should move to
 * the new inputs (S6.7.4). One who can only read sees them read, Run off (S12.18.6).
 * @param {{ x: any, reload: () => void }} p
 */
/**
 * A projection's choice of its owner's sets (S6.3.2.3): Default, which follows whichever is the
 * default, then each by name.
 * @param {any[]} sets
 */
function setOptions(sets) {
  const first = sets.find((x) => x.isDefault)?.name ?? 'My assumptions';
  return [
    ['', `Default (${first})`],
    ...sets.filter((x) => x.id).map((x) => [x.id, x.name]),
  ];
}

function Inputs({ x, reload }) {
  const fd = useDraft((draft) => {
    draft.load(ProjRec, { ...x, rebaseline: false });
  }, [x.id, x.version]);
  // Its owner's sets, to choose from (S6.3.2.3): only its owner sees them.
  const sets = useApi(x.access.mine ? '/assumptions' : null);
  const rec = /** @type {ProjRec | undefined} */ (fd.draft?.records[0]);
  const f = rec?.get('inputs') || {};
  const built = rec?.get('builtOn') || { kind: 'typed', amount: 100000 };
  const setF = (/** @type {any} */ v) => rec?.set('inputs', v);
  const setBuilt = (/** @type {any} */ v) => {
    rec?.set('builtOn', v);
    // A Roth part is of an employer plan it is built on (S6.5.1): one no longer ticked keeps
    // none, nor does another base (a base is changed only to one it is not built on yet).
    if (f.rothPart) {
      const keep = v.kind === 'accounts'
        ? Object.fromEntries(Object.entries(f.rothPart).filter(([k]) => v.ids?.includes(k)))
        : {};
      const { rothPart: _, ...rest } = f;
      setF(Object.keys(keep).length ? { ...f, rothPart: keep } : rest);
    }
  };
  // The refusals at their inputs, as errAt reads them.
  const e = { errors: rec?.errors || [] };
  // An active projection asks first whether its baseline moves to the new inputs (S6.7.4).
  const asked = useRef(false);
  const runRef = useRef(/** @type {any} */ (null));
  const before = () => {
    if (!x.active || asked.current || !fd.draft?.changed) {
      asked.current = false;
      return;
    }
    openDialog(Rebaseline, { name: x.name }).then((answer) => {
      if (answer === undefined || !rec) return;
      rec.set('rebaseline', answer);
      asked.current = true;
      runRef.current?.run().catch(() => {});
    });
    return false;
  };
  const set = (/** @type {string} */ path, num = true) => (/** @type {string} */ v) => {
    const next = copied(f);
    const keys = path.split('.');
    let o = next;
    for (const k of keys.slice(0, -1)) o = o[k] ??= {};
    o[keys[keys.length - 1]] = num ? (v === '' ? null : Number(v)) : v;
    setF(next);
  };
  const people = f.people || [];
  // Each person's name and birth year, read from them as it was worked out (S10.10): none
  // kept in its inputs.
  const live = /** @type {any[]} */ (x.result.answer?.people || []);
  const named = people.map((/** @type {any} */ p, /** @type {number} */ i) =>
    live.find((l) => l.personId === p.personId) || { name: i ? 'Your partner' : '' }
  );
  return html`
    <${DraftForm} f=${fd} class="card" where="the projection's inputs" what="This projection"
      label="Run" before=${before} read=${!x.access.writable} hold=${x.access.writable}
      saved=${() => {
        toast('Recomputed');
        reload();
      }}
      extra=${({ save }) => {
        runRef.current = save;
        return null;
      }}><h3>Inputs</h3>
      <${BuiltOn} value=${built} onChange=${setBuilt} error=${errAt(e, 'builtOn')}
        label=${x.builtOnLabel} goal=${x.goal} e=${e} people=${named} />
      ${x.goal === 'retirement'
        ? html`
          <${RothParts} f=${f} setF=${setF} e=${e} accounts=${(x.result.rothAccounts || []).filter((
            /** @type {any} */ a,
          ) =>
            built.kind === 'accounts' ? built.ids?.includes(a.id) : built.kind === 'portfolio'
          )} />
          ${people.map((/** @type {any} */ p, /** @type {number} */ i) =>
            html`
              <div class="row">
                <${Field} label=${i ? 'Partner retirement age' : 'Retirement age'}
                  id=${i ? 'partner-retirement-age' : 'retirement-age'}
                  hint=${html`${named[i].name ? `${named[i].name}, born` : 'Born'} ${
                    named[i].birthYear ?? '—'
                  }${i ? '' : html`${' · '}<a href="/ui/profile">Profile</a>`}`}
                  error=${errAt(e, `inputs.people.${i}.retireAge`) ||
                    errAt(e, `inputs.people.${i}.birthYear`) ||
                    errAt(e, `inputs.people.${i}.personId`)}>
                  <${TypedInput} kind="count" above=${29} atMost=${90}
                    value=${String(p.retireAge ?? '')} reset=${{ value: '65', label: '65' }}
                    onInput=${(
                      /** @type {string} */ v,
                    ) => {
                      // A blank is refused at Save, never read as 0 or 65 (R3.11).
                      const next = copied(f);
                      next.people[i].retireAge = v === '' ? null : Number(v);
                      setF(next);
                    }} />
                  </${Field}>
                  </div>
            `
          )}
          <${Field} label="Runs to age" id="horizon-age" error=${errAt(e, 'inputs.horizonAge')}>
            <${TypedInput} kind="count" above=${59} atMost=${120}
              reset=${{ value: '95', label: '95' }} value=${String(f.horizonAge ?? '')}
              onInput=${set('horizonAge')} />
            </${Field}>
            <h4 style=${{ margin: '8px 0' }} data-help="contributions">Contributions per Year</h4>
            <div class="row">${TYPED_BUCKETS.map(([k, name]) =>
              html`
                <${Field} label=${name} id=${`contribution-${k}`} help="contributions"
                  error=${errAt(e, `inputs.contribution.${k}`)}>
                  <${TypedInput} kind="money" min=${0} placeholder="None"
                    value=${f.contribution?.[k] ?? ''} onInput=${set(`contribution.${k}`)} />
                  </${Field}>
              `
            )}</div>
            ${people.length === 2
              ? html`
                <div class="row">
                  <${Field} label="Whose" id="contribution-whose" help="contribution-whose"
                    error=${errAt(e, 'inputs.contribution.whose')}>
                    <${Select} value=${String(f.contribution?.whose ?? 0)}
                      onChange=${set('contribution.whose')}
                      options=${named.map((/** @type {any} */ p, /** @type {number} */ i) => [
                        String(i),
                        p.name || (i ? 'Your partner' : 'You'),
                      ])} />
                    </${Field}>
                    </div>
              `
              : null}
            <div class="row">
              <${Field} label="Grows yearly by (%)" id="contribution-growth"
                error=${errAt(e, 'inputs.contribution.growth')}>
                <${TypedInput} kind="quantity" min=${-20} atMost=${50}
                  reset=${{ value: '0', label: '0%' }} value=${f.contribution?.growth ?? ''}
                  onInput=${set('contribution.growth')} />
                </${Field}>
                </div>
                <${Until} f=${f} setF=${setF} e=${e} first="At retirement"
                  ages=${named.map((/** @type {any} */ p, /** @type {number} */ i) => [
                    `age:${i}`,
                    `At ${p.name ? `${p.name}'s` : i ? "your partner's" : 'your'} age`,
                  ])} />
                <${Field} label="Withdrawal" id="withdrawal" error=${errAt(
                  e,
                  'inputs.withdrawal.method',
                )}>
            <${Select} value=${f.withdrawal?.method || 'fourPercent'}
              onChange=${(/** @type {string} */ method) =>
                // A rule's group holds only its own figure (R3.11): a percentage starts at 4%.
                setF({
                  ...f,
                  withdrawal: method === 'percent' ? { method, percent: 4 } : { method },
                })}
              options=${[
                // Each defined in the field's guide (S6.2.1).
                ['fourPercent', 'The 4% rule'],
                ['fixed', 'A fixed amount, rising with inflation'],
                ['percent', 'A percentage of the balance'],
              ]} />
          </${Field}>
          ${f.withdrawal?.method === 'fixed'
            ? html`
              <${Field} label="Withdrawal a year, in today's dollars" id="withdrawal-amount"
                error=${errAt(e, 'inputs.withdrawal.amount')}>
                <${TypedInput} kind="money" value=${f.withdrawal?.amount ?? ''}
                  onInput=${set('withdrawal.amount')} />
                </${Field}>
            `
            : f.withdrawal?.method === 'percent'
            ? html`
              <${Field} label="Percentage of the balance" id="withdrawal-percent"
                error=${errAt(e, 'inputs.withdrawal.percent')}>
                <${TypedInput} kind="quantity" value=${f.withdrawal?.percent ?? ''}
                  onInput=${set('withdrawal.percent')} />
                </${Field}>
            `
            : null}
          <${Field} label="Draw from" id="draw-from" error=${errAt(e, 'inputs.drawFrom')}>
            <${Select} value=${(f.drawFrom || DRAW_FROM).join(',')}
              onChange=${(/** @type {string} */ v) => setF({ ...f, drawFrom: v.split(',') })}
              options=${DRAW_ORDERS.map((o) => [o.join(','), capital(drawOrder(o))])} />
          </${Field}>
          <${OtherIncome} f=${f} setF=${setF} e=${e} people=${named} />
        `
        : x.goal === 'education'
        ? html`<${EducationInputs} f=${f} set=${set} setF=${setF} e=${e} />`
        : html`
          <div class="row">
            <${Field} label="Target amount" id="target" error=${errAt(e, 'inputs.target')}>
              <${TypedInput} kind="money" value=${f.target ?? ''} onInput=${set('target')} />
              </${Field}>
              <${Field} label="Target date" id="target-date" error=${errAt(e, 'inputs.date')}>
                <${TypedInput} kind="date" value=${f.date || ''} onInput=${set('date', false)} />
                </${Field}>
                </div>
                <${Field} label="Saving per month" id="monthly" error=${errAt(e, 'inputs.monthly')}>
                  <${TypedInput} kind="money" min=${0} value=${f.monthly ?? ''} onInput=${set(
                    'monthly',
                  )} />
                  </${Field}>
                  <${SavingUntil} f=${f} setF=${setF} e=${e} />
        `}
      <${MixOverTime} f=${f} setF=${setF} e=${e} start=${x.result.weights} ages=${x.goal ===
          'retirement'
        ? named.map((/** @type {any} */ p, /** @type {number} */ i) => [
          `age:${i}`,
          `At ${p.name ? `${p.name}'s` : i ? "your partner's" : 'your'} age`,
        ])
        : x.goal === 'education'
        ? [['age', `At ${x.result.answer?.name ? `${x.result.answer.name}'s` : 'their'} age`]]
        : []} />
      <div class="row">
        <${Field} label="Fees a year (%)" id="fees" error=${errAt(e, 'inputs.fees')}>
          <${TypedInput} kind="quantity" min=${0} atMost=${5}
            reset=${{ value: '0.1', label: '0.1%' }} value=${f.fees ?? ''} onInput=${set('fees')} />
        </${Field}>
        <${Field} label="Assumption set" id="assumption-set"
          error=${errAt(e, 'inputs.assumptionSetId')}>${x.access.mine
            ? html`
              <${Select} value=${f.assumptionSetId || ''} onChange=${(/** @type {string} */ v) => {
                const next = copied(f);
                if (v) next.assumptionSetId = v;
                else delete next.assumptionSetId;
                setF(next);
              }} options=${setOptions(/** @type {any} */ (sets.data)?.sets || [])} />
            `
            : html`<${ReadValue} text=${x.assumptionSet} />`}</${Field}>
        <${Field} label="Bitcoin model" id="bitcoin-model">
          <${Select} value=${f.bitcoinModel || ''} onChange=${set('bitcoinModel', false)}
            options=${[
              ['', 'From its assumptions'],
              ['assumption', 'The crypto assumption'],
              ['powerLaw', 'Power law'],
              ['logRegression', 'Log regression'],
              ['stockToFlow', 'Stock-to-flow'],
              ['saylor', 'Saylor, Bitcoin24'],
              ['ark', 'ARK Invest 2030'],
            ]} />
        </${Field}>
      </div>
      <${Overrides} f=${f} setF=${setF} e=${e} x=${x} />
    </${DraftForm}>
  `;
}

/**
 * An education goal's inputs: who it is for, when school starts and for how long, what a year
 * costs, and the saving each month.
 * @param {{ f: any, set: (path: string, num?: boolean) => (v: string) => void,
 *   setF: (f: any) => void, e: any }} p
 */
function EducationInputs({ f, set, setF, e }) {
  const people = useList('/persons');
  const list = /** @type {any[]} */ (people.data) || [];
  const who = f.beneficiary ? `${f.beneficiary.kind}:${f.beneficiary.id}` : '';
  return html`
    <${Field} label="For" id="beneficiary" error=${errAt(e, 'inputs.beneficiary')}>
      <${Select} value=${who} onChange=${(/** @type {string} */ v) => {
        const [kind, id] = v.split(':');
        setF({ ...f, beneficiary: { kind, id } });
      }} options=${[
        ...(who && !list.some((p) => `person:${p.id}` === who) ? [[who, 'As chosen']] : []),
        ...list.map((p) => [`person:${p.id}`, p.name]),
      ]} />
      </${Field}>
      <div class="row">
        <${Field} label="Age school starts" id="start-age" error=${errAt(e, 'inputs.startAge')}>
          <${SpinInput} min=${3} max=${40} value=${f.startAge ?? 18} onInput=${set('startAge')} />
          </${Field}>
          <${Field} label="Years of school" id="school-years" error=${errAt(
            e,
            'inputs.schoolYears',
          )}>
            <${SpinInput} min=${1} max=${12} value=${f.schoolYears ?? 4} onInput=${set(
              'schoolYears',
            )} />
            </${Field}>
            </div>
            <${Field} label="Cost per year" id="cost-basis" error=${errAt(e, 'inputs.costBasis')}>
      <${Select} value=${f.costBasis || 'public'} onChange=${(/** @type {string} */ v) => {
        // A shipped average reads no typed cost (R3.11): one typed goes with its basis.
        const { cost: _, ...rest } = f;
        setF(v === 'typed' ? { ...f, costBasis: v } : { ...rest, costBasis: v });
      }} options=${COST_BASIS} />
    </${Field}>
    ${f.costBasis === 'typed'
      ? html`
        <${Field} label="Cost per year, typed" id="cost" error=${errAt(e, 'inputs.cost')}>
          <${TypedInput} kind="money" value=${f.cost ?? ''} onInput=${set('cost')} />
          </${Field}>
      `
      : null}
    <${Field} label="Saving per month" id="monthly" error=${errAt(e, 'inputs.monthly')}>
      <${TypedInput} kind="money" min=${0} value=${f.monthly ?? ''} onInput=${set('monthly')} />
    </${Field}>
    <${Until} f=${f} setF=${setF} e=${e} first="When school starts" saving
      ages=${[[
        'age',
        `At ${list.find((p) => `person:${p.id}` === who)?.name || 'their'}'s age`,
      ]]} />
  `;
}

/**
 * A savings target's saving stops by its date, or earlier at a household person's age
 * (*until Jane is 60*) or on a date (S6.1.2). One chosen before and no longer listed stays.
 * @param {{ f: any, setF: (f: any) => void, e: any }} p
 */
function SavingUntil({ f, setF, e }) {
  const persons = useList('/persons');
  const list = /** @type {any[]} */ (persons.data) || [];
  const chosen = f.until?.personId;
  const ages = /** @type {[string, string][]} */ ([
    ...(chosen && !list.some((p) => p.id === chosen) ? [[`who:${chosen}`, 'At their age']] : []),
    ...list.map((p) => [`who:${p.id}`, `At ${p.name}'s age`]),
  ]);
  return html`
    <${Until} f=${f} setF=${setF} e=${e} first="By the target date"
      ages=${ages}
      saving />
  `;
}

/**
 * When contributions stop (S6.1.2): by default at retirement (when the last of its people
 * retires), when school starts, or by the target date; or earlier, at a person's age or on a
 * date. An age or a date left blank is refused at its field (R3.11).
 * Education's and a savings target's are its saving's: *Saving until*.
 * @param {{ f: any, setF: (f: any) => void, e: any, first: string,
 *   ages: [string, string][], saving?: boolean }} p
 */
function Until({ f, setF, e, first, ages, saving }) {
  const name = saving ? 'Saving until' : 'Until';
  const id = saving ? 'saving-until' : 'until';
  const u = f.until;
  const mode = !u
    ? ''
    : 'date' in u
    ? 'date'
    : 'personId' in u
    ? `who:${u.personId}`
    : 'person' in u
    ? `age:${u.person}`
    : 'age';
  const choose = (/** @type {string} */ v) =>
    setF({
      ...f,
      until: v === ''
        ? null
        : v === 'date'
        ? { date: '' }
        : v === 'age'
        ? { age: u?.age ?? null }
        : v.startsWith('who:')
        ? { age: u?.age ?? null, personId: v.slice(4) }
        : { age: u?.age ?? null, person: Number(v.split(':')[1]) },
    });
  return html`
    <div class="row">
      <${Field} label=${name} id=${id} error=${errAt(e, 'inputs.until') ||
        errAt(e, 'inputs.until.person') || errAt(e, 'inputs.until.personId')}>
        <${Select} value=${mode} onChange=${choose}
          options=${[['', first], ...ages, ['date', 'On a date']]} />
      </${Field}>
      ${mode === 'date'
        ? html`
          <${Field} label=${`${name} date`} id=${`${id}-date`} error=${errAt(
            e,
            'inputs.until.date',
          )}>
            <${TypedInput} kind="date" value=${u.date || ''} onInput=${(/** @type {string} */ v) =>
              setF({ ...f, until: { date: v } })} />
            </${Field}>
        `
        : mode
        ? html`
          <${Field} label=${`${name} age`} id=${`${id}-age`} error=${errAt(e, 'inputs.until.age')}>
            <${SpinInput} min=${0} max=${120} value=${u.age ?? ''} onInput=${(
              /** @type {string} */ v,
            ) => setF({ ...f, until: { ...u, age: v === '' ? null : Number(v) } })} />
            </${Field}>
        `
        : null}
    </div>
  `;
}

/**
 * A retirement's other income (S6.2.1): Social Security, a pension, each a row with its name,
 * whose it is, the age it starts at, a month's amount and whether it rises with inflation;
 * added and removed. A blank age or amount is refused at its field (R3.11).
 * @param {{ f: any, setF: (f: any) => void, e: any, people: any[] }} p
 */
function OtherIncome({ f, setF, e, people }) {
  // Read, its rows are read values with no Add or Remove (S12.18.6).
  const reading = useReading(undefined);
  const rows = /** @type {any[]} */ (f.income || []);
  const put = (/** @type {number} */ i, /** @type {string} */ k, /** @type {any} */ v) => {
    const next = copied(f);
    next.income[i][k] = v;
    setF(next);
  };
  const whose = people.map((/** @type {any} */ p, /** @type {number} */ i) => [
    String(i),
    p.name || (i ? 'Your partner' : 'You'),
  ]);
  return html`
    <h4 style=${{ margin: '8px 0' }} data-help="other-income">Other Income</h4>
    ${rows.map((inc, i) =>
      html`
        <div style=${{ borderTop: '1px solid var(--border)', paddingTop: '8px' }}>
          <div class="row">
            <${Field} label="Name" id=${`income-label-${i}`} help="income-label"
              error=${errAt(e, `inputs.income.${i}.label`)}>
              <${Input} value=${inc.label || ''} onInput=${(/** @type {string} */ v) =>
                put(i, 'label', v)} />
              </${Field}>
              <${Field} label="Whose" id=${`income-person-${i}`} help="income-person"
                error=${errAt(e, `inputs.income.${i}.person`)}>
                <${Select} value=${String(inc.person ?? 0)} options=${whose}
                  onChange=${(/** @type {string} */ v) => put(i, 'person', Number(v))} />
                </${Field}>
                </div>
                <div class="row">
                  <${Field} label="From age" id=${`income-from-${i}`} help="income-from-age"
                    error=${errAt(e, `inputs.income.${i}.fromAge`)}>
                    <${SpinInput} min=${0} max=${120} value=${inc.fromAge ?? ''} onInput=${(
                      /** @type {string} */ v,
                    ) => put(i, 'fromAge', v === '' ? null : Number(v))} />
                    </${Field}>
                    <${Field} label="A month" id=${`income-monthly-${i}`} help="income-monthly"
                      error=${errAt(e, `inputs.income.${i}.monthly`)}>
                      <${TypedInput} kind="money" min=${0} value=${inc.monthly ?? ''} onInput=${(
                        /** @type {string} */ v,
                      ) => put(i, 'monthly', v === '' ? null : Number(v))} />
                      </${Field}>
                      <${Field} label="Taxed (%)" id=${`income-taxed-${i}`} help="income-taxed"
                        error=${errAt(e, `inputs.income.${i}.taxed`)}>
                        <${TypedInput} kind="quantity" min=${0} atMost=${100}
                          value=${inc.taxed ?? ''} onInput=${(/** @type {string} */ v) =>
                            put(i, 'taxed', v === '' ? null : Number(v))} />
                        </${Field}>
                        </div>
                        <div class="row" style=${{ alignItems: 'center', marginBottom: '8px' }}>
            <${Switch} on=${inc.inflates !== false} label="Rises with inflation"
              id=${`income-inflates-${i}`} help="income-inflates"
              onChange=${(/** @type {boolean} */ on) => put(i, 'inflates', on)} /><span
              class="small">Rises with inflation</span><span class="spacer"></span>
            ${reading ? null : html`
              <button type="button" class="icon-btn" title=${`Remove ${inc.label || 'this income'}`}
                aria-label=${`Remove ${inc.label || 'this income'}`}
                onClick=${() => setF({ ...f, income: rows.filter((_, k) => k !== i) })}><${Icon}
                  name="x" /></button>
            `}
          </div>
                        </div>
      `
    )}
    ${reading ? null : html`
      <button type="button" class="btn sm" data-help="other-income" aria-haspopup="menu"
        onClick=${(/** @type {MouseEvent} */ ev) =>
          openMenu(
            ev,
            INCOME_KINDS.map(([label, taxed]) => ({
              label: label || 'Other Income',
              // Its taxed share filled in by its kind, the user's to change (S6.5.2).
              onSelect: () =>
                setF({
                  ...f,
                  income: [...rows, {
                    label,
                    person: 0,
                    fromAge: null,
                    monthly: null,
                    inflates: true,
                    taxed,
                  }],
                }),
            })),
            { label: 'Add Income' },
          )}><${Icon} name="plus" /> Add Income</button>
    `}
  `;
}

// The kinds of other income an Add Income offers, each its name and the share of it taxed at
// first (S6.5.2): Social Security's 85% the most of it taxed, a pension's and any other all.
const INCOME_KINDS = /** @type {[string, number][]} */ ([
  ['Social Security', 85],
  ['Pension', 100],
  ['', 100],
]);

/**
 * A mix as whole percentages adding up to 100, each class's share rounded and the rounding's
 * remainder given to the largest, for a new point to start from (S6.4.3).
 * @param {Record<string, number | string> | null} weights fractions, as a result sends them
 * @returns {Record<string, number>}
 */
export function wholePercents(weights) {
  const shares = Object.entries(weights || {}).map((
    [k, w],
  ) => /** @type {[string, number]} */ ([k, Math.round(num(w) * 100)]));
  if (!shares.length) return {};
  const out = Object.fromEntries(shares.filter(([, v]) => v > 0));
  const biggest = shares.reduce((a, b) => (b[1] > a[1] ? b : a))[0];
  out[biggest] = (out[biggest] || 0) + 100 - shares.reduce((s, [, v]) => s + v, 0);
  return out;
}

/**
 * Its Mix over Time (S6.4.3): points, each a date or an age of one of its people (`ages`, as
 * the When select offers them; a savings target has none, so its points are dates) and a
 * percentage per asset class, a blank none; added and removed as Other Income's rows are. A
 * new point starts from the one before it, or from the mix it starts from (`start`). Each
 * row's refusals at its fields, its total under its shares (R3.11).
 * @param {{ f: any, setF: (f: any) => void, e: any, ages: [string, string][],
 *   start: Record<string, number | string> | null }} p
 */
function MixOverTime({ f, setF, e, ages, start }) {
  // Read, its rows are read values with no Add or Remove (S12.18.6).
  const reading = useReading(undefined);
  const rows = /** @type {any[]} */ (f.mixOverTime || []);
  const put = (/** @type {number} */ i, /** @type {any} */ row) => {
    const next = copied(f);
    next.mixOverTime[i] = row;
    setF(next);
  };
  const when = (/** @type {any} */ r) =>
    'date' in r ? 'date' : 'person' in r ? `age:${r.person}` : 'age';
  const choose = (/** @type {number} */ i, /** @type {string} */ v) => {
    const r = rows[i];
    put(
      i,
      v === 'date'
        ? { date: '', mix: r.mix }
        : v === 'age'
        ? { age: r.age ?? null, mix: r.mix }
        : { age: r.age ?? null, person: Number(v.split(':')[1]), mix: r.mix },
    );
  };
  const share = (/** @type {number} */ i, /** @type {string} */ k, /** @type {string} */ v) => {
    const r = rows[i];
    const mix = { ...(r.mix || {}) };
    // A blank is none (S6.4.3), and left out.
    if (v === '') delete mix[k];
    else mix[k] = Number(v);
    put(i, { ...r, mix });
  };
  const add = () =>
    setF({
      ...f,
      mixOverTime: [...rows, {
        date: '',
        mix: rows.length ? { ...rows[rows.length - 1].mix } : wholePercents(start),
      }],
    });
  return html`
    <h4 style=${{ margin: '8px 0' }} data-help="mix-over-time">Mix over Time</h4>
    ${errAt(e, 'inputs.mixOverTime')
      ? html`<div class="err" role="alert">${said(errAt(e, 'inputs.mixOverTime'))}</div>`
      : null}
    ${rows.map((r, i) => {
      const at = `inputs.mixOverTime.${i}`;
      const total = errAt(e, `${at}.mix`);
      return html`
        <div style=${{ borderTop: '1px solid var(--border)', paddingTop: '8px' }}>
          <div class="row">
            ${ages.length
              ? html`
                <${Field} label="When" id=${`mix-when-${i}`} help="mix-when"
                  error=${errAt(e, at) || errAt(e, `${at}.person`)}>
                  <${Select} value=${when(r)} onChange=${(/** @type {string} */ v) => choose(i, v)}
                    options=${[['date', 'On a date'], ...ages]} />
                  </${Field}>
              `
              : null}
            ${'date' in r || !ages.length
              ? html`
                <${Field} label="Date" id=${`mix-date-${i}`} help="mix-at"
                  error=${errAt(e, `${at}.date`) || (ages.length ? null : errAt(e, at))}>
                  <${TypedInput} kind="date" value=${r.date || ''}
                    onInput=${(/** @type {string} */ v) => put(i, { ...r, date: v })} />
                  </${Field}>
              `
              : html`
                <${Field} label="Age" id=${`mix-age-${i}`} help="mix-at"
                  error=${errAt(e, `${at}.age`)}>
                  <${SpinInput} min=${0} max=${120} value=${r.age ?? ''}
                    onInput=${(/** @type {string} */ v) =>
                      put(i, { ...r, age: v === '' ? null : Number(v) })} />
                  </${Field}>
              `}
          </div>
          <div style=${{
            display: 'grid',
            gridTemplateColumns: 'repeat(2, minmax(0, 1fr))',
            columnGap: '12px',
          }}>
            ${CLASSES.map(([k, name]) =>
              html`
                <${Field} label=${`${name} (%)`} id=${`mix-${k}-${i}`} help="mix-share"
                  error=${errAt(e, `${at}.mix.${k}`)}>
                  <${TypedInput} kind="quantity" min=${0} atMost=${100} placeholder="None"
                    value=${r.mix?.[k] ?? ''} onInput=${(/** @type {string} */ v) =>
                      share(i, k, v)} />
                  </${Field}>
              `
            )}
          </div>
          <div class="row" style=${{ alignItems: 'center', marginBottom: '8px' }}>
            ${total
              ? html`<div class="err" role="alert">${said(total)}</div>`
              : null}<span class="spacer"></span>
            ${reading ? null : html`
              <button type="button" class="icon-btn" title="Remove this point"
                aria-label="Remove this point"
                onClick=${() =>
                  setF({ ...f, mixOverTime: rows.filter((_, k) => k !== i) })}><${Icon}
                  name="x" /></button>
            `}
          </div>
        </div>
      `;
    })}
    ${reading ? null : html`
      <button type="button" class="btn sm" data-help="mix-over-time"
        onClick=${add}><${Icon} name="plus" /> Add Point</button>
    `}
  `;
}

/**
 * The Roth part of each employer plan (a 401(k), a 403(b), a 457(b)) a retirement is built on
 * (S6.5.1): the percentage of it that is tax-free, a blank none. One it is no longer built on
 * keeps none.
 * @param {{ f: any, setF: (f: any) => void, e: any, accounts: { id: string, name: string }[] }} p
 */
function RothParts({ f, setF, e, accounts }) {
  const put = (/** @type {string} */ id, /** @type {string} */ v) => {
    const next = { ...(f.rothPart || {}) };
    if (v === '') delete next[id];
    else next[id] = Number(v);
    const { rothPart: _, ...rest } = f;
    setF(Object.keys(next).length ? { ...f, rothPart: next } : rest);
  };
  return accounts.map((a) =>
    html`
      <${Field} label=${`${a.name}: Roth part (%)`} id=${`roth-part-${a.id}`} help="roth-part"
        error=${errAt(e, `inputs.rothPart.${a.id}`)}>
        <${TypedInput} kind="quantity" min=${0} atMost=${100} placeholder="None"
          value=${f.rothPart?.[a.id] ?? ''} onInput=${(/** @type {string} */ v) => put(a.id, v)} />
        </${Field}>
    `
  );
}

// The asset classes in their stated order, as Profile › Assumptions lists them (S6.3): a list
// of them follows it, never the order a result's keys arrive in.
const CLASSES = /** @type {[string, string][]} */ ([
  ['usStocks', 'US stocks'],
  ['intlStocks', 'International stocks'],
  ['bonds', 'Bonds'],
  ['cash', 'Cash'],
  ['crypto', 'Crypto'],
  ['realEstate', 'Real estate'],
  ['metals', 'Metals'],
]);

// Each class by its name, as a note under the chart begins with it (S6.4.2.5.1).
const CLASS_NAMES = Object.fromEntries(CLASSES);

// A retirement's two tax rates (S6.5.2), as its own figures and Profile › Assumptions name them.
const RATES = /** @type {[string, string, string][]} */ ([
  ['incomeTaxRate', 'Income tax rate (%)', 'income-tax-rate'],
  ['gainsTaxRate', 'Gains tax rate (%)', 'gains-tax-rate'],
]);

/**
 * Its own figures in place of its owner's assumptions (S6.3): an asset class's return or
 * volatility, inflation, or a retirement's tax rate. A blank one follows the assumptions,
 * whose figure it shows.
 * @param {{ f: any, setF: (f: any) => void, e: any, x: any }} p
 */
function Overrides({ f, setF, e, x }) {
  const o = f.overrides || {};
  // None while it can't be worked out: its blanks then show nothing.
  const given = x.result.assumptions || { classes: {}, inflation: '' };
  const own = x.inputs.overrides || {};
  const put = (/** @type {string[]} */ path, /** @type {string} */ v) => {
    const next = copied(o);
    let at = next;
    for (const k of path.slice(0, -1)) at = at[k] ??= {};
    const last = path[path.length - 1];
    if (v === '') delete at[last];
    else at[last] = Number(v);
    if (next.classes) {
      for (const k of Object.keys(next.classes)) {
        if (!Object.keys(next.classes[k]).length) delete next.classes[k];
      }
      if (!Object.keys(next.classes).length) delete next.classes;
    }
    if (next.span && !Object.keys(next.span).length) delete next.span;
    setF({ ...f, overrides: Object.keys(next).length ? next : undefined });
  };
  // Its Draw Returns, a blank following its set's (S6.3, S6.4.2.5).
  const putDraw = (/** @type {string} */ v) => {
    const next = copied(o);
    if (v) next.drawReturns = v;
    else delete next.drawReturns;
    setF({ ...f, overrides: Object.keys(next).length ? next : undefined });
  };
  // Drawing from past years, as chosen here or as its set does: its span is then read.
  const drawing = o.drawReturns ??
    (own.drawReturns === undefined ? given.drawReturns : undefined);
  const spanAt = (/** @type {string} */ k) =>
    own.span?.[k] === undefined ? String(given.span?.[k] ?? '') : '';
  // What a blank gets: the assumptions' figure, as it was last worked out with none of its
  // own there; one saved over it hides theirs, so its blank shows nothing.
  const shown = (/** @type {string} */ k, /** @type {string} */ fig) =>
    own.classes?.[k]?.[fig] === undefined ? String(given.classes[k]?.[fig] ?? '') : '';
  const cell = (/** @type {string} */ k, /** @type {string} */ fig, /** @type {string} */ name) => {
    const err = errAt(e, `inputs.overrides.classes.${k}.${fig}`);
    return html`<td class="num"><${TypedInput} kind="quantity" negative=${fig === 'return'}
      value=${o.classes?.[k]?.[fig] ?? ''} placeholder=${shown(k, fig)}
      aria-label=${`${name}: ${fig} (%)`} data-help=${`override-${fig}`}
      aria-invalid=${err ? 'true' : undefined}
      onInput=${(/** @type {string} */ v) => put(['classes', k, fig], v)} />${
      err ? html`<div class="err" role="alert">${said(err)}</div>` : null
    }</td>`;
  };
  return html`
    <details class="mt" open=${!!f.overrides}>
      <summary class="small" data-help="assumptions">Assumptions</summary>
      <div class="table-wrap">
        <table class="t">
          <caption class="sr-only">This projection's own figures</caption>
          <thead>
            <tr>
              <th>Asset Class</th>
              <th class="num">Return (%)</th>
              <th
                class="num">Volatility (%)</th>
            </tr>
          </thead>
          <tbody>${CLASSES.map(([k, name]) =>
            html`<tr><td>${name}</td>${cell(k, 'return', name)}${cell(k, 'volatility', name)}</tr>`
          )}</tbody>
        </table>
      </div>
      <${Field} label="Inflation (%)" id="override-inflation"
        error=${errAt(e, 'inputs.overrides.inflation')}>
        <${TypedInput} kind="quantity" value=${o.inflation ?? ''} placeholder=${own.inflation ===
            undefined
          ? String(given.inflation)
          : ''} onInput=${(/** @type {string} */ v) => put(['inflation'], v)} />
        </${Field}>
        <${Field} label="Draw Returns" id="override-draw-returns"
          error=${errAt(e, 'inputs.overrides.drawReturns')}>
            <${Select} value=${o.drawReturns || ''} onChange=${putDraw} options=${[
              ['', 'As its set draws them'],
              ['assumptions', 'From the assumptions'],
              ['pastYears', 'From past years'],
            ]} />
            </${Field}>
        ${drawing === 'assumptions' ? null : html`
          <div class="row">
            <${Field} label="From" id="override-span-from"
              error=${errAt(e, 'inputs.overrides.span.from') ||
                errAt(e, 'inputs.overrides.span')}>
              <${TypedInput} kind="count" value=${o.span?.from ?? ''} placeholder=${spanAt(
                'from',
              )}
                onInput=${(/** @type {string} */ v) => put(['span', 'from'], v)} />
              </${Field}>
              <${Field} label="To" id="override-span-to"
                error=${errAt(e, 'inputs.overrides.span.to')}>
                <${TypedInput} kind="count" value=${o.span?.to ?? ''} placeholder=${spanAt('to')}
                  onInput=${(/** @type {string} */ v) => put(['span', 'to'], v)} />
                </${Field}>
                </div>
        `}
        ${x.goal === 'retirement'
          ? html`
            <div class="row">${RATES.map(([k, label, id]) =>
              html`
                <${Field} label=${label} id=${id} error=${errAt(e, `inputs.overrides.${k}`)}>
                  <${TypedInput} kind="quantity" min=${0} atMost=${60} value=${o[k] ?? ''}
                    placeholder=${own[k] === undefined ? String(given[k] ?? '') : ''}
                    onInput=${(/** @type {string} */ v) => put([k], v)} />
                  </${Field}>
              `
            )}</div>
          `
          : null}
        </details>
  `;
}

/**
 * What a projection is built on: a portfolio, chosen accounts, or a typed amount; `label`, how
 * it reads as saved. A couple's typed tax-deferred money is one of `people`'s (S6.5.1).
 * @param {{ value: any, onChange: (v: any) => void, error?: string | null, label?: string,
 *   goal?: string, e?: any, people?: any[] }} p
 */
function BuiltOn({ value, onChange: given, error, label, goal, e, people = [] }) {
  // Chosen here, no accounts ticked is the chooser's own blank, refused at Save; only as it
  // came from the server does it mean none of them is shared with them.
  const [picked, setPicked] = useState(false);
  const reading = useReading(undefined);
  const onChange = (/** @type {any} */ v) => {
    setPicked(true);
    given(v);
  };
  const ports = useList('/portfolios');
  const accts = useList('/accounts');
  const accounts = /** @type {any[]} */ (accts.data) || [];
  const options = /** @type {[string, string][]} */ ([
    ...(/** @type {any[]} */ (ports.data) || []).filter((p) => !p.implicit).map((p) => [
      `portfolio:${p.id}`,
      `Portfolio: ${p.name}`,
    ]),
    ['accounts', 'Chosen accounts'],
    ['typed', 'A typed amount (what if)'],
  ]);
  // Shared none of the accounts it is built on, or not its portfolio, a writer can't choose
  // among them: shown off by name, saying why, never as the first option; a save keeps them
  // (S6.1, S10.3.4).
  const unseen = picked
    ? null
    : value.kind === 'accounts' && !value.ids?.length
    ? 'None of the accounts it is built on is shared with you: it stays built on them.'
    : value.kind === 'portfolio' && !value.id
    ? 'The portfolio it is built on is not shared with you: it stays built on it.'
    : null;
  if (unseen) {
    return html`
      <${Field} label="Built on" id="built-on" error=${error}>
        <${ReadValue} text=${label ?? ''} select data-tip=${unseen} />
        </${Field}>
    `;
  }
  const current = value.kind === 'portfolio' ? `portfolio:${value.id}` : value.kind;
  const ids = /** @type {string[]} */ (value.ids || []);
  return html`
    <${Field} label="Built on" id="built-on" error=${value.kind === 'accounts' ? null : error}>
      <${Select} value=${current} options=${options} onChange=${(/** @type {string} */ v) => {
        if (v === 'typed') onChange(typedFor(goal || '', { kind: 'typed', amount: 100000 }));
        else if (v === 'accounts') onChange({ kind: 'accounts', ids: [] });
        else onChange({ kind: 'portfolio', id: v.split(':')[1] });
      }} />
    </${Field}>
    ${value.kind === 'accounts' && reading
      ? html`
        <div class="field"><label>Accounts</label><${ReadValue} data-help="built-on-accounts"
          text=${accounts.filter((a) => ids.includes(a.id)).map((a) => a.name).join(', ')} /></div>
      `
      : value.kind === 'accounts'
      ? html`
        <fieldset class="field" style=${{ border: 0, padding: 0, margin: '0 0 14px' }}>
          <legend class="small" style=${{ color: 'var(--fg-dim)' }}>Accounts</legend>
          ${accounts.map((a) =>
            html`<label class="list-item" style=${{ cursor: 'pointer' }}><input
              type="checkbox" data-help="built-on-accounts" checked=${ids.includes(a.id)}
              onChange=${() =>
              onChange({
                ...value,
                ids: ids.includes(a.id) ? ids.filter((i) => i !== a.id) : [...ids, a.id],
              })} /><span class="grow">${a.name}</span></label>`
          )}
          ${error ? html`<div class="err" role="alert">${said(error)}</div>` : null}
        </fieldset>
      `
      : null}
    ${value.kind === 'typed' && goal === 'retirement'
      ? html`
        <div class="row">${TYPED_BUCKETS.map(([k, name]) =>
          html`
            <${Field} label=${name} id=${`typed-${k}`} error=${errAt(e, `builtOn.${k}`)}>
              <${TypedInput} kind="money" min=${0} placeholder="None" value=${value[k] ?? ''}
                onInput=${(/** @type {string} */ v) => {
                  // A blank is none (S6.5.1), and left out.
                  const { [k]: _, ...rest } = value;
                  onChange(v === '' ? rest : { ...value, [k]: Number(v) });
                }} />
              </${Field}>
            ${k === 'deferred' && people.length === 2
              ? html`
                <${Field} label="Whose" id="typed-whose" help="typed-whose"
                  error=${errAt(e, 'builtOn.whose')}>
                  <${Select} value=${String(value.whose ?? 0)}
                    onChange=${(/** @type {string} */ v) =>
                      onChange({ ...value, whose: Number(v) })}
                    options=${people.map((p, i) => [String(i), p.name || 'Your partner'])} />
                  </${Field}>
              `
              : null}
          `
        )}</div>
      `
      : value.kind === 'typed'
      ? html`
        <${Field} label="Amount" id="typed-amount">
          <${TypedInput} kind="money" value=${value.amount} onInput=${(/** @type {string} */ v) =>
            onChange({ ...value, amount: Number(v) })} />
          </${Field}>
      `
      : null}
  `;
}

// A retirement's typed amount is three, one per bucket (S6.5.1).
const TYPED_BUCKETS = [['taxable', 'Taxable'], ['deferred', 'Tax-deferred'], ['free', 'Tax-free']];

/**
 * A typed amount as a goal types it (S6.5.1): a retirement's one per bucket, any other goal's
 * one; moved between them, the whole stays, taxable.
 * @param {string} goal @param {any} v
 */
function typedFor(goal, v) {
  if (v.kind !== 'typed') return v;
  const { amount, taxable, deferred, free, ...rest } = v;
  if (goal === 'retirement') {
    return amount === undefined ? v : { ...rest, taxable: amount };
  }
  return amount !== undefined
    ? v
    : { ...rest, amount: num(taxable ?? 0) + num(deferred ?? 0) + num(free ?? 0) };
}

/** @param {{ close: (v?: any) => void, name: string }} p */
function Rebaseline({ close, name }) {
  useDialogGuide('dialog-rebaseline');
  return html`
    <${Dialog} title="Re-baseline?" close=${() => close(undefined)}
      footer=${html`
        <button type="button" class="btn" data-cancel>Cancel</button><button type="button" class="btn"
          onClick=${() => close(false)}>Keep Baseline</button><button
          type="button" class="btn primary"
          onClick=${() => close(true)}>Re-baseline</button>
      `}>
      <p style=${{ marginTop: 0 }}>${name} is active.</p>
      </${Dialog}>
  `;
}

const AND = new Intl.ListFormat('en', { style: 'long', type: 'conjunction' });

/**
 * Asks before turning off what it replaces (S6.7.1): the active plan for the same people or
 * beneficiary, or a savings target sharing an account with it, as the server reads them. Each
 * is confirmed by name as one of the step's questions (S13.8.11.5): one made active after the
 * dialog opened is asked about anew, never turned off unasked.
 * @param {{ close: (v?: any) => void, p: any }} props
 */
function MakeActive({ close, p }) {
  useDialogGuide('dialog-make-active');
  const asks = useList(`/projections/${p.id}/replaces`);
  const others = /** @type {any[] | null} */ (asks.data);
  const go = useSubmit(async () => {
    const confirmation = (others || []).map((o) => ({
      recordId: o.id,
      code: 'question.active-replaced',
      answer: 'answer.replace-it',
    }));
    try {
      await api.post(`/projections/${p.id}/activate`, { confirmation });
    } catch (e) {
      if (/** @type {any} */ (e)?.code !== 'confirmation-needed') throw e;
      asks.reload();
      throw new Error(
        msg.text('plan-active-meanwhile'),
      );
    }
    close(true);
  });
  const why = (/** @type {any} */ o) =>
    o.accounts.length
      ? `is active on ${AND.format(o.accounts)}`
      : `is the active plan for the same ${p.goal === 'education' ? 'beneficiary' : 'people'}`;
  return html`
    <${Dialog} title=${`Make “${p.name}” Active?`} close=${close}
      onSubmit=${() => go.run().catch(() => {})}
      footer=${html`
        <button type="button" class="btn" data-cancel>Cancel</button><button class="btn primary"
          disabled=${go.busy || !others}>Make Active</button>
      `}>
      ${asks.error
        ? html`<${Failed} error=${asks.error} />`
        : !others
        ? html`<${Loading} lines=${1} />`
        : others.length
        ? html`${
          others.map((o) => html`<p style=${{ marginTop: 0 }}><b>${o.name}</b> ${why(o)}.</p>`)
        }<p>Make ${p.name} active instead? ${
          others.length === 1
            ? 'Its tracking ends, and it stays as a scenario.'
            : 'Their tracking ends, and they stay as scenarios.'
        }</p>`
        : null}
      <${FormError} error=${go.error} />
      </${Dialog}>
  `;
}

/** @param {{ close: (v?: any) => void }} props */
function NewProjection({ close }) {
  const fmt = useFormats();
  useDialogGuide('dialog-new-projection');
  const me = useApi('/profile');
  const [goal, setGoal] = useState('retirement');
  const [name, setName] = useState('');
  const [built, setBuilt] = useState(/** @type {any} */ ({ kind: 'typed', taxable: 100000 }));
  // A typed amount as the goal chosen types it (S6.5.1).
  const choose = (/** @type {string} */ g) => {
    setGoal(g);
    setBuilt(typedFor(g, built));
  };
  const [who, setWho] = useState('me');
  // A couple's typed tax-deferred money is one of theirs (S6.5.1).
  const couple = who === 'couple' && /** @type {any} */ (me.data)?.partner
    ? /** @type {any} */ (me.data)
    : null;
  const people = useList('/persons');
  const [child, setChild] = useState('');
  const save = useSubmit(async () => {
    // Read before it is made, whether or not the dialog had it yet: the names and birth years
    // are the profile's, never a stand-in for one not loaded.
    const p = /** @type {any} */ (me.data || await api.get('/profile'));
    // Each is the household person they are, their birth year read from them: one not set
    // is refused at Save, never taken from another's (S6.2.1, S10.10, R3.11).
    const people = [{ personId: p.personId, retireAge: 65 }];
    if (who === 'couple' && p.partner) people.push({ personId: p.partner.personId, retireAge: 65 });
    const year = fmt.thisYear();
    const inputs = goal === 'retirement'
      ? {
        people,
        // A couple's tax-deferred contribution is one person's, the first's at first (S6.5.1).
        contribution: { taxable: 20000, growth: 3, ...(people.length === 2 ? { whose: 0 } : {}) },
        withdrawal: { method: 'fourPercent' },
        // Shown as it starts, and the user's to change (S6.5.4).
        drawFrom: DRAW_FROM,
        // Its benefits rise with the cost of living, said so: a save refuses an income that
        // doesn't say (S6.2.1, R3.11).
        income: [{
          label: 'Social Security',
          person: 0,
          fromAge: 67,
          monthly: 2500,
          inflates: true,
          taxed: 85,
        }],
        horizonAge: 95,
        fees: 0.1,
      }
      : goal === 'education'
      ? {
        beneficiary: child ? { kind: 'person', id: child } : null,
        startAge: 18,
        schoolYears: 4,
        costBasis: 'public',
        monthly: 200,
        fees: 0.1,
      }
      : { target: 50000, date: `${year + 3}-06-01`, monthly: 500, fees: 0.1 };
    // Whose is one of a couple's (S6.5.1): one person's typed amount names none.
    const { whose: _, ...alone } = built;
    const builtOn = people.length === 2 ? built : alone;
    const out = await saveNow((d) => {
      d.add(ProjRec, { name, goal, builtOn, inputs });
    });
    close(out[0].record);
  });
  return html`
    <${Dialog} title="New Projection" close=${close} onSubmit=${() => save.run().catch(() => {})}
      changed=${() => !!name || goal !== 'retirement' || built.kind !== 'typed' || !!child}
      footer=${html`
        <button type="button" class="btn" data-cancel>Discard</button><button class="btn primary"
          disabled=${save.busy}>Save</button>
      `}>
      <div class="field" data-help="goal" id="x-goal"><label>Goal type</label>
        <${Seg} label="Goal type" value=${goal} onChange=${choose}
          options=${[['retirement', 'Retirement'], ['savings', 'Savings target'], [
            'education',
            'Education',
          ]]} /></div>
      <${Field} label="Name" error=${errAt(save.error, 'name')}>
        <${Input} value=${name} onInput=${setName} required />
      </${Field}>
      <${BuiltOn} value=${built} onChange=${setBuilt} error=${errAt(save.error, 'builtOn')}
        goal=${goal} e=${save.error} people=${couple
          ? [{ name: couple.displayName }, { name: couple.partner.name }]
          : []} />
      ${goal === 'education'
        ? html`
          <${Field} label="For" id="beneficiary" error=${errAt(
            save.error,
            'inputs.beneficiary',
          )}>
            <${Select} value=${child} onChange=${setChild} options=${[
              ['', 'Choose…'],
              ...(/** @type {any[]} */ (people.data) || []).map((p) => [p.id, p.name]),
            ]} />
            </${Field}>
        `
        : null}
      ${goal === 'retirement'
        ? html`
          <${Field} label="Who" id="who" error=${errAt(save.error, 'inputs.people.0.birthYear') ||
            errAt(save.error, 'inputs.people.1.birthYear')}>
            <${Select} value=${who} onChange=${setWho} options=${[
              ['me', 'Me'],
              // A couple is you and your partner, as Profile's relationships name them.
              ...(/** @type {any} */ (me.data)?.partner
                ? [['couple', `Me and ${/** @type {any} */ (me.data).partner.name}`]]
                : []),
            ]} />
            </${Field}>
        `
        : null}
      <${FormError} error=${save.error} shown=${[
        'name',
        'builtOn',
        'builtOn.taxable',
        'builtOn.deferred',
        'builtOn.free',
        'builtOn.whose',
        'inputs.beneficiary',
        'inputs.people.0.birthYear',
        'inputs.people.1.birthYear',
      ]} />
    </${Dialog}>
  `;
}
