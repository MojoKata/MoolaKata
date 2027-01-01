// The tax panels (requirements S8.1–S8.13): what a tax book's accounts did in its year, for a
// preparer or tax software: the gains summary and exports, Form 8949 with wash sales, income,
// retirement, deductions, giving, education and gifts, loans and property, and what to look
// at.
import { useState } from 'preact/hooks';
import { useLocation } from 'preact-iso';
import { html } from '../app/html.js';
import { useApi } from '../app/hooks.js';
import { api } from '../api/client.js';
import { date, quantity, symbol } from '../kit/format.js';
import { Amt, said } from '../kit/amount.js';
import { Chips, Empty, Failed, Loading } from '../kit/bits.js';
import { Icon } from '../kit/icon.js';
import { RowActions } from '../kit/list-actions.js';
import { Dec, dec, num } from '../kit/dec.js';
import { whyRead } from '../app/draft.js';
import { Attention, StatePill } from '../kit/state.js';
import { asNumber, choicesOf, ListGrid } from './listgrid.js';

export const PANEL_TABS = /** @type {[string, string][]} */ ([
  ['gains', 'Capital Gains (8949)'],
  ['income', 'Income'],
  ['retirement', 'Retirement'],
  ['deductions', 'Deductions'],
  ['giving', 'Giving'],
  ['education', 'Education and Gifts'],
  ['property', 'Loans and Property'],
  ['issues', 'Issues'],
]);

/** The panels, loaded once for the book. */
/** @param {{ id: string }} p */
export function usePanels({ id }) {
  return useApi(`/tax-books/${id}/panels`, {}, ['import', 'prices']);
}

/** @param {{ b: any, tab: string }} p */
export function Panel({ b, tab }) {
  const res = usePanels({ id: b.id });
  const p = /** @type {any} */ (res.data);
  if (res.error) return html`<${Failed} error=${res.error} />`;
  if (!p) return html`<${Loading} lines=${6} />`;
  return html`
    ${p.leftOut.length
      ? html`<p class="small dim">Left out of this book: ${p.leftOut.join(', ')}.</p>`
      : null}
    ${tab === 'gains' ? html`<${Gains} p=${p} />` : null}
    ${tab === 'income' ? html`<${Income} p=${p} />` : null}
    ${tab === 'retirement' ? html`<${Retirement} p=${p} />` : null}
    ${tab === 'deductions' ? html`<${Deductions} p=${p} />` : null}
    ${tab === 'giving' ? html`<${Giving} p=${p} />` : null}
    ${tab === 'education' ? html`<${Education} p=${p} />` : null}
    ${tab === 'property' ? html`<${Property} p=${p} />` : null}
    ${tab === 'issues' ? html`<${Issues} p=${p} b=${b} reload=${res.reload} />` : null}
  `;
}

/** The Summary's figures and exports. */
/** @param {{ b: any }} p */
export function SummaryFigures({ b }) {
  const res = usePanels({ id: b.id });
  const p = /** @type {any} */ (res.data);
  if (!p) return html`<${Loading} lines=${3} />`;
  const d = p.scheduleD;
  const base = `/ui/api/tax-books/${b.id}/exports`;
  return html`
    <div class="grid g4">
      <div class="card kpi">
        <div class="label">Net Capital Gain or Loss</div>
        <div class="value">
          <${Amt} v=${d.net} signed cents=${false} />
        </div>
        <div
          class="delta dim">short <${Amt} v=${d.shortTerm} signed cents=${false} /> · long <${Amt}
          v=${d.longTerm} signed cents=${false} />${// Last year's capital-loss carryover, applied to the net (S8.17).
          num(d.carryoverShort) || num(d.carryoverLong)
            ? html`
              ${' '}· carried <${Amt} v=${dec(d.carryoverShort).add(dec(d.carryoverLong)).neg()}
                signed cents=${false} />
            `
            : null}</div>
      </div>
      <div class="card kpi">
        <div class="label">Dividends</div>
        <div class="value">
          <${Amt}
            v=${p.income.ordinary} cents=${false} />
        </div>
        <div class="delta dim">qualified <${Amt}
          v=${p.income.qualified} cents=${false} /></div>
      </div>
      <div class="card kpi">
        <div class="label">Interest</div>
        <div class="value">
          <${Amt}
            v=${p.income.interestTotal} cents=${false} />
        </div>
        <div class="delta dim">${interestPayers(p.income.payers)}</div>
      </div>
      <div class="card kpi">
        <div class="label">Charitable Gifts</div>
        <div class="value">
          <${Amt}
            v=${p.giving.deductibleTotal} cents=${false} />
        </div>
        <div class="delta">${p.giving
            .missingAcks
          ? html`<${Icon} name="alert" /> ${p.giving.missingAcks} acknowledgment${
            p.giving
                .missingAcks === 1
              ? ''
              : 's'
          } missing`
          : html`<span class="dim">deductible</span>`}</div>
      </div>
    </div>
    <div class="card mt">
      <h3 data-help="exports">Exports</h3>
      <div class="list-item"><div class="grow">Form 8949 and Schedule D (CSV)</div><a
        class="btn sm" href=${`${base}/8949.csv`} download><${Icon} name="download" /> CSV</a></div>
      <div class="list-item"><div class="grow">TXF for tax software</div><a class="btn sm"
        href=${`${base}/moolakata.txf`} download><${Icon} name="download" /> TXF</a></div>
      ${txfLeftOut(p.txfLeftOut)}
      <div class="list-item"><div class="grow">Summary for a preparer (PDF)</div><a class="btn sm"
        href=${`${base}/summary.pdf`} download><${Icon} name="download" /> PDF</a></div>
      <p class="small dim">${p.covers}</p>
    </div>
  `;
}

/**
 * The sales TXF can't carry, counted by why (S8.2): "TXF leaves out 4 sales (3 digital
 * assets, 1 collectible): enter them from the CSV."
 * @param {{ digital: number, collectible: number, personalUse: number, noLot: number, noBasis: number }} n
 */
function txfLeftOut(n) {
  const kinds = /** @type {[number, string, string][]} */ ([
    [n.digital, 'digital asset', 'digital assets'],
    [n.collectible, 'collectible', 'collectibles'],
    [n.personalUse, 'personal-use loss', 'personal-use losses'],
    [n.noLot, 'sale without a lot', 'sales without a lot'],
    [n.noBasis, 'sale without its basis', 'sales without their basis'],
  ]).filter(([c]) => c);
  const all = kinds.reduce((t, [c]) => t + c, 0);
  if (!all) return null;
  const why = kinds.map(([c, one, many]) => `${c} ${c === 1 ? one : many}`).join(', ');
  return html`
    <div>
      <${Attention} icon=${html`<${Icon} name="alert" />`}>TXF leaves out ${all}${' '}
      sale${all === 1 ? '' : 's'} (${why})</${Attention}>
    </div>
  `;
}

/** Why a sale's loss is no deduction: situational words, its tooltip (R3.12). */
const PERSONAL_LOSS = 'A loss on property you used yourself is not deductible.';

/** Why a possible wash sale is the preparer's to decide, by its rule (S3.8.5). */
const REVIEW_WHY = /** @type {Record<string, string>} */ ({
  'option-loss': 'An option on the same underlying opened within 30 days.',
  'through-option': 'Shares of it bought through an option within 30 days.',
  option: 'An option on it bought or written within 30 days.',
  'stock-bought': 'Its stock bought within 30 days: whether stock replaces an option is unsettled.',
  'short-sale': 'A short sale closed at a loss, with another short sale of it within 30 days.',
  'short-cover':
    'Shares bought to close a short sale within 30 days: whether they replace it is unsettled.',
});

/**
 * A row's key where its record has no id of its own: its place in the list as the server sent
 * it, which holds while the list is shown.
 * @param {any[]} list
 */
function byPlace(list) {
  const at = new Map(list.map((r, i) => [r, String(i)]));
  return (/** @type {any} */ r) => at.get(r) ?? '';
}

/**
 * Form 8949's rows (S8.1), on the grid (S12.20, #932): each sale's box, what was sold, when
 * bought and sold, its proceeds, basis, code, adjustment and gain or loss.
 * @param {any[]} all the year's rows, whichever term is shown
 */
const gainColumns = (all) => [
  {
    id: 'box',
    header: 'Box',
    width: 70,
    sortable: true,
    value: (/** @type {any} */ r) => r.box,
    filter: {
      kind: 'choice',
      value: (/** @type {any} */ r) => r.box,
      choices: () => choicesOf(all, (r) => r.box),
    },
    cell: (/** @type {any} */ r) => r.box,
  },
  {
    id: 'description',
    header: 'Description',
    width: 220,
    grow: true,
    sortable: true,
    value: (/** @type {any} */ r) => r.description,
    filter: { kind: 'text', value: (/** @type {any} */ r) => `${r.description} ${r.account}` },
    cell: (/** @type {any} */ r) =>
      html`${symbol(r.description)}<div class="small dim">${r.account}${
        r.collectible ? ' · collectible' : ''
      }</div>`,
  },
  {
    id: 'acquired',
    header: 'Acquired',
    width: 120,
    sortable: true,
    value: (/** @type {any} */ r) => r.acquired ?? null,
    filter: { kind: 'date', value: (/** @type {any} */ r) => r.acquired ?? null },
    cell: (/** @type {any} */ r) =>
      html`<span class="small">${
        r.inherited
          ? html`INHERITED<div class="dim">${date(r.acquired)}</div>`
          : r.acquired
          ? date(r.acquired)
          : r.lotMissing
          ? html`<span class="pill warn">missing</span>`
          : 'Various'
      }</span>`,
  },
  {
    id: 'sold',
    header: 'Sold',
    width: 120,
    sortable: true,
    value: (/** @type {any} */ r) => r.sold,
    filter: { kind: 'date', value: (/** @type {any} */ r) => r.sold },
    cell: (/** @type {any} */ r) => html`<span class="small">${date(r.sold)}</span>`,
  },
  {
    id: 'proceeds',
    header: 'Proceeds',
    width: 120,
    num: true,
    sortable: true,
    value: (/** @type {any} */ r) => asNumber(r.proceeds),
    filter: { kind: 'amount', value: (/** @type {any} */ r) => r.proceeds },
    cell: (/** @type {any} */ r) => html`<${Amt} v=${r.proceeds} />`,
  },
  {
    id: 'basis',
    header: 'Basis',
    width: 120,
    num: true,
    sortable: true,
    value: (/** @type {any} */ r) => asNumber(r.basis),
    filter: { kind: 'amount', value: (/** @type {any} */ r) => r.basis },
    cell: (/** @type {any} */ r) =>
      r.basis ? html`<${Amt} v=${r.basis} />` : html`<span class="pill warn">missing</span>`,
  },
  {
    id: 'code',
    header: 'Code',
    width: 70,
    sortable: true,
    value: (/** @type {any} */ r) => r.code || '',
    filter: {
      kind: 'choice',
      value: (/** @type {any} */ r) => r.code || null,
      choices: () => choicesOf(all, (r) => r.code),
    },
    cell: (/** @type {any} */ r) => r.code || '',
  },
  {
    id: 'adjustment',
    header: 'Adjustment',
    width: 120,
    num: true,
    sortable: true,
    value: (/** @type {any} */ r) => asNumber(r.adjustment),
    filter: { kind: 'amount', value: (/** @type {any} */ r) => r.adjustment },
    cell: (/** @type {any} */ r) =>
      num(r.adjustment) ? html`<${Amt} v=${r.adjustment} />` : html`<span class="dim">—</span>`,
  },
  {
    id: 'gain',
    header: 'Gain or Loss',
    width: 130,
    num: true,
    sortable: true,
    value: (/** @type {any} */ r) => asNumber(r.gain),
    filter: { kind: 'amount', value: (/** @type {any} */ r) => r.gain },
    cell: (/** @type {any} */ r) => r.gain ? html`<${Amt} v=${r.gain} signed />` : '—',
  },
];

/** @param {{ p: any }} p */
function Gains({ p }) {
  const [term, setTerm] = useState('all');
  const rows = p.rows.filter((/** @type {any} */ r) =>
    term === 'all' || (term === 'long') === r.longTerm
  );
  const d = p.scheduleD;
  return html`
    <div class="grid g-main">
      <div class="card"
        style=${{ padding: '4px 8px' }}>
        <div class="toolbar"
          style=${{
            padding: '8px 8px 0',
          }}><h3 style=${{ margin: 0 }}>Form 8949</h3><span class="spacer"></span><${Chips}
        label="Term" value=${term} onChange=${setTerm} options=${[
          ['all', 'All'],
          ['short', 'Short term'],
          ['long', 'Long term'],
        ]} /></div>
        <${ListGrid} label="Form 8949 rows" name="tax-8949" rows=${rows} columns=${gainColumns(
          p.rows,
        )}
          rowKey=${byPlace(p.rows)} empty=${`No sales in ${p.year}`} />
      </div>
      <div class="grid" style=${{ alignContent: 'start' }}>
        <div class="card facts"><h3>Schedule D</h3>${d.boxes.map((/** @type {any} */ x) =>
          html`<div class="list-item"><span class="grow dim">Box ${x.box}</span><${Amt} v=${x.gain}
            signed /></div>`
        )}
          <div class="list-item"><span class="grow dim">Short term</span><${Amt} v=${d.shortTerm}
            signed /></div>
          <div class="list-item"><span class="grow dim">Long term</span><${Amt} v=${d.longTerm}
            signed /></div>
          ${num(d.collectibles)
            ? html`<div class="list-item"><span class="grow dim">Of it, collectibles</span><${Amt}
              v=${d.collectibles} signed /></div>`
            : null}
          ${num(d.carryoverShort) || num(d.carryoverLong)
            ? html`<div class="list-item"><span class="grow dim">Loss carried from last year</span><${Amt}
              v=${dec(d.carryoverShort).add(dec(d.carryoverLong))} /></div>`
            : null}
        </div>
        <div class="card"><h3 data-help="wash-sales">Wash Sales</h3>${p.washes.length
          ? p.washes.map((/** @type {any} */ w) => {
            // A short sale's review names its cover and the other short sale (S3.8.5.1).
            // The details are the first case's match (S3.8.5's order).
            const short = w.rules[0] === 'short-sale';
            const sale = `${symbol(w.symbol)} ${short ? 'bought back' : 'sold'} ${date(w.sold)}`;
            const near = `${short ? 'sold short' : 'replaced'} ${
              date(w.replacedOn)
            } in ${w.replacementAccount} (${quantity(w.replacementQty)} shares)`;
            const basis = w.adjustedBasis ? html`, basis now <${Amt} v=${w.adjustedBasis} />` : '';
            const outcome = w.review
              ? html`<span style=${{ display: 'inline-flex', gap: '4px' }}>${
                w.rules.map((/** @type {string} */ r) =>
                  html`<${StatePill} tone="warn" why=${REVIEW_WHY[r]}>review</${StatePill}>`
                )
              }</span>`
              : html`
                <span
                  class="small"><span class="pill warn">W</span> <${Amt} v=${w
                    .disallowed} /> of <${Amt} v=${w.loss} /></span>
              `;
            return html`
              <div class="list-item">
                <div class="grow">${sale}<div class="small dim">${w
                  .account} · ${near}${basis}</div></div>
                ${outcome}
              </div>
            `;
          })
          : html`<${Empty}>None found</${Empty}>`}
        </div>
      </div>
    </div>
  `;
}

/** How many payers paid interest, in words. @param {any[]} payers */
function interestPayers(payers) {
  const n = payers.filter((x) => !dec(x.interest).isZero()).length;
  return `${n} payer${n === 1 ? '' : 's'}`;
}

/** A payer's figure by box, a dash for none, so a 1099's boxes read across (S8.5). */
const boxColumn = (/** @type {string} */ id, /** @type {string} */ header) => ({
  id,
  header,
  width: 125,
  num: true,
  sortable: true,
  value: (/** @type {any} */ x) => asNumber(x[id]),
  filter: { kind: 'amount', value: (/** @type {any} */ x) => x[id] },
  cell: (/** @type {any} */ x) =>
    dec(x[id]).isZero() ? html`<span class="dim">—</span>` : html`<${Amt} v=${x[id]} />`,
});

/** Each payer, an account, with its form and its figures by box (S8.5, #946). */
const PAYER_COLUMNS = [
  {
    id: 'payer',
    header: 'Payer',
    width: 200,
    grow: true,
    sortable: true,
    value: (/** @type {any} */ x) => x.label,
    filter: { kind: 'text', value: (/** @type {any} */ x) => x.label },
    cell: (/** @type {any} */ x) => (x.foot ? html`<b>${x.foot}</b>` : x.label),
  },
  {
    id: 'form',
    header: 'Form',
    width: 120,
    sortable: true,
    value: (/** @type {any} */ x) => x.form,
    filter: { kind: 'text', value: (/** @type {any} */ x) => x.form },
    cell: (/** @type {any} */ x) => (x.foot ? '' : html`<span class="dim">${x.form}</span>`),
  },
  boxColumn('interest', 'Interest'),
  boxColumn('ordinary', 'Ordinary Div.'),
  boxColumn('qualified', 'Qualified Div.'),
  boxColumn('capitalGain', 'Cap. Gain Dist.'),
  boxColumn('returnOfCapital', 'Return of Capital'),
];
const BOXES = ['interest', 'ordinary', 'qualified', 'capitalGain', 'returnOfCapital'];

/** @param {{ p: any }} p */
function Income({ p }) {
  const i = p.income;
  return html`
    <div class="card" style=${{ padding: '4px 8px' }}>
      <${ListGrid} label="Income by payer" name="tax-income-payers" rows=${i.payers}
        columns=${PAYER_COLUMNS} rowKey=${(/** @type {any} */ x) => x.label}
        foot=${(/** @type {any[]} */ shown) =>
          shown.length > 1
            ? [{
              foot: 'Total, all shown',
              ...Object.fromEntries(
                BOXES.map((k) => [k, String(Dec.sum(shown.map((x) => dec(x[k]))))]),
              ),
            }]
            : []}
        empty=${`No interest or dividends in ${p.year}`} />
    </div>
    <div class="grid g2 mt">
      <div class="card"><h3 data-help="foreign-tax">Foreign Tax Paid (7)</h3>${i.foreignTax.length
        ? i.foreignTax.map((/** @type {any} */ x) =>
          html`<div class="list-item"><span class="grow">${x.label}</span><${Amt} v=${x.amount} /></div>`
        )
        : html`<${Empty}>None in ${p.year}</${Empty}>`}</div>
      <div class="card"><h3 data-help="crypto-income">Crypto Income</h3>${i.cryptoIncome.length
        ? i.cryptoIncome.map((/** @type {any} */ x) =>
          html`<div class="list-item"><span class="grow">${x.label}</span><${Amt} v=${x.amount} /></div>`
        )
        : html`<${Empty}>No staking or rewards in ${p.year}</${Empty}>`}</div>
    </div>
  `;
}

/**
 * Retirement contributions per account against the year's limits (S8.6), on the grid (S12.20,
 * #932): each account's owner, what went in (and across their accounts of its kind), its limit
 * and whether it is over.
 * @param {any[]} all
 */
const contributionColumns = (all) => [
  {
    id: 'account',
    header: 'Account',
    width: 220,
    grow: true,
    sortable: true,
    value: (/** @type {any} */ c) => c.account,
    filter: { kind: 'text', value: (/** @type {any} */ c) => `${c.account} ${c.kind}` },
    cell: (/** @type {any} */ c) => html`${c.account}<div class="small dim">${c.kind}</div>`,
  },
  {
    id: 'owner',
    header: 'Owner',
    width: 150,
    sortable: true,
    value: (/** @type {any} */ c) => c.owner,
    filter: {
      kind: 'choice',
      value: (/** @type {any} */ c) => c.owner,
      choices: () => choicesOf(all, (c) => c.owner),
    },
    cell: (/** @type {any} */ c) => c.owner,
  },
  {
    id: 'contributed',
    header: 'Contributed',
    width: 160,
    num: true,
    sortable: true,
    value: (/** @type {any} */ c) => asNumber(c.contributed),
    filter: { kind: 'amount', value: (/** @type {any} */ c) => c.contributed },
    cell: (/** @type {any} */ c) =>
      html`<${Amt} v=${c.contributed} />${
        c.across
          ? html`<div class="small dim"><${Amt} v=${c.personTotal} /> across their ${c.across}</div>`
          : null
      }`,
  },
  {
    id: 'limit',
    header: 'Limit',
    width: 200,
    num: true,
    sortable: true,
    value: (/** @type {any} */ c) => asNumber(c.limit),
    filter: { kind: 'amount', value: (/** @type {any} */ c) => c.limit },
    cell: (/** @type {any} */ c) =>
      html`${c.limit ? html`<${Amt} v=${c.limit} cents=${false} />` : '—'}${
        c.note ? html`<div class="small dim">${said(c.note)}</div>` : null
      }`,
  },
  {
    id: 'over',
    header: '',
    width: 70,
    cell: (/** @type {any} */ c) =>
      c.over
        ? html`<${StatePill} tone="warn" why="Over the limit.">over</${StatePill}>`
        : c.rothOver
        ? html`<${StatePill} tone="warn" why="Over what the MAGI typed allows in Roth IRAs.">over</${StatePill}>`
        : null,
  },
];

/**
 * The tax-tagged categories' totals (S8.7), on the grid (S12.20, #932): each with its count of
 * transactions and how many have a document.
 */
const DEDUCTION_COLUMNS = [
  {
    id: 'category',
    header: 'Category',
    width: 240,
    grow: true,
    sortable: true,
    value: (/** @type {any} */ d) => d.label,
    filter: { kind: 'text', value: (/** @type {any} */ d) => d.label },
    cell: (/** @type {any} */ d) => d.label,
  },
  {
    id: 'total',
    header: 'Total',
    width: 130,
    num: true,
    sortable: true,
    value: (/** @type {any} */ d) => asNumber(d.total),
    filter: { kind: 'amount', value: (/** @type {any} */ d) => d.total },
    cell: (/** @type {any} */ d) => html`<${Amt} v=${d.total} />`,
  },
  {
    id: 'count',
    header: 'Transactions',
    width: 120,
    num: true,
    sortable: true,
    value: (/** @type {any} */ d) => d.count,
    filter: { kind: 'number', value: (/** @type {any} */ d) => d.count },
    cell: (/** @type {any} */ d) => String(d.count),
  },
  {
    id: 'documents',
    header: 'Documents',
    width: 130,
    sortable: true,
    // Those missing the most documents sort last, as the user works through them.
    value: (/** @type {any} */ d) => d.withDocuments - d.count,
    cell: (/** @type {any} */ d) =>
      html`<span class=${'pill ' + (d.withDocuments === d.count ? 'ok' : 'warn')}><${Icon}
        name="clip" /> ${d.withDocuments} of ${d.count}</span>`,
  },
];

/** A donation's acknowledgment: received, missing where one is needed, or none. @param {any} d */
const acked = (d) => d.acknowledged ? 'Received' : d.needsAck ? 'Missing' : null;

/**
 * The year's donations, deducted or not (S8.9), on the grid (S12.20, #932): each with its
 * organization, type, amount and whether its acknowledgment came.
 */
const DONATION_COLUMNS = [
  {
    id: 'date',
    header: 'Date',
    width: 120,
    sortable: true,
    value: (/** @type {any} */ d) => d.date,
    filter: { kind: 'date', value: (/** @type {any} */ d) => d.date },
    cell: (/** @type {any} */ d) => html`<span class="small dim">${date(d.date)}</span>`,
  },
  {
    id: 'organization',
    header: 'Organization',
    width: 220,
    grow: true,
    sortable: true,
    value: (/** @type {any} */ d) => d.name,
    filter: { kind: 'text', value: (/** @type {any} */ d) => d.name },
    cell: (/** @type {any} */ d) => d.name,
  },
  {
    id: 'type',
    header: 'Type',
    width: 180,
    sortable: true,
    value: (/** @type {any} */ d) => d.kindLabel,
    filter: { kind: 'text', value: (/** @type {any} */ d) => d.kindLabel },
    cell: (/** @type {any} */ d) => html`<span class="small">${d.kindLabel}</span>`,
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
    id: 'ack',
    header: 'Acknowledgment',
    width: 150,
    sortable: true,
    value: (/** @type {any} */ d) => acked(d) ?? '',
    filter: {
      kind: 'choice',
      value: acked,
      choices:
        () => [{ value: 'Received', label: 'Received' }, { value: 'Missing', label: 'Missing' }],
    },
    cell: (/** @type {any} */ d) =>
      d.acknowledged
        ? html`<span class="small"><${Icon} name="clip" /> received</span>`
        : d.needsAck
        ? html`<span class="pill warn">missing</span>`
        : html`<span class="dim">—</span>`,
  },
];

/** @param {{ p: any }} p */
function Retirement({ p }) {
  const r = p.retirement;
  return html`
    <div class="card" style=${{ padding: '4px 8px' }}>
      <h3 style=${{ padding: '8px 8px 0' }}>
      Contributions against the Limits</h3>
      <${ListGrid} label="Contributions" name="tax-contributions" rows=${r.contributions}
        columns=${contributionColumns(r.contributions)} rowKey=${byPlace(r.contributions)}
        empty="No retirement accounts in this book" />
    </div>
    <div class="grid g2 mt">
      <div class="card"><h3>Distributions</h3>${r.distributions.length
        ? r.distributions.map((/** @type {any} */ x) =>
          html`<div class="list-item"><span class="grow">${x.label}</span><${Amt} v=${x.amount} /></div>`
        )
        : html`<${Empty}>None in ${p.year}</${Empty}>`}
        ${r.bases.map((/** @type {any} */ b) =>
          html`
            <p class="small dim"
              data-help="basis-8606">${b.owner}'s Form 8606 basis: ${b.carried != null
                ? html`<${Amt} v=${b.carried} /> carried from last year`
                : "last year's not typed"}${!Dec.of(b.nondeductible).isZero()
                ? html`, <${Amt} v=${b.nondeductible} /> not deductible this year`
                : ''}${b.undecided
                ? `; ${b.undecided} ${
                  b.undecided === 1 ? 'contribution' : 'contributions'
                } still to mark deductible or not`
                : ''}.</p>
          `
        )}</div>
      <div class="card"><h3 data-help="rmds">Required Minimum Distributions</h3>${r.rmdWaived
        ? html`<${Empty}>${said(r.rmdWaived)}</${Empty}>`
        : r.rmds.length
        ? r.rmds.map((/** @type {any} */ x) =>
          html`
            <div class="list-item">
              <div
                class="grow">${x.account}<div class="small dim">${x
                  .owner}, ${x.age}: <${Amt} v=${x
                  .balance} cents=${false} /> at the end of last year ÷ ${x.factor}</div></div>
              <${Amt} v=${x.due} />
            </div>
          `
        )
        : html`<${Empty}>None due</${Empty}>`}</div>
    </div>
    <div class="grid g2 mt">
      <div class="card"><h3 data-help="conversions">Roth Conversions</h3>${r.conversions.length
        ? r.conversions.map((/** @type {any} */ m) =>
          html`<div class="list-item"><span class="grow">${m.fromAccount} → ${m.toAccount}<div
            class="small dim">${date(m.date)}${
            m.taxable != null
              ? html`${' '}· taxed <${Amt} v=${m.taxable} /> by Form 8606`
              : m.waiting
              ? ` · its taxed part waits: ${m.waiting}`
              : ''
          }</div></span><${Amt} v=${m.amount} /></div>`
        )
        : html`<${Empty}>None in ${p.year}</${Empty}>`}</div>
      <div class="card"><h3 data-help="rollovers">Rollovers</h3>${r.rollovers.length
        ? r.rollovers.map((/** @type {any} */ m) =>
          html`<div class="list-item"><span class="grow">${m.fromAccount} → ${m.toAccount}<div
            class="small dim">${date(m.date)}</div></span><${Amt} v=${m.amount} /></div>`
        )
        : html`<${Empty}>None in ${p.year}</${Empty}>`}</div>
    </div>
  `;
}

/** @param {{ p: any }} p */
function Deductions({ p }) {
  const total = Dec.sum(p.estimated.map((/** @type {any} */ q) => dec(q.amount)));
  return html`
    <div class="grid g-main">
      <div class="card" style=${{ padding: '4px 8px' }}>
        <h3 style=${{ padding: '8px 8px 0' }}>
        Tax-Tagged Categories</h3>
        <${ListGrid} label="Deductions" name="tax-deductions" rows=${p.deductions}
          columns=${DEDUCTION_COLUMNS} rowKey=${(/** @type {any} */ d) => d.tag}
          sort=${[{ id: 'total', desc: true }]}
          empty="No transactions in tax-tagged categories" />
      </div>
      <div class="card"><h3 data-help="estimated-payments">Estimated Payments</h3>${p.estimated
          .length
        ? p.estimated.map((/** @type {any} */ q) =>
          html`<div class="list-item"><span class="grow">${q.jurisdiction} · Q${q.quarter}</span><${Amt}
            v=${q.amount} /></div>`
        )
        : html`<${Empty}>None recorded in the filings</${Empty}>`}
        ${p.lastYearTax
          ? html`<p class="small dim">Last year's total tax: <${Amt} v=${p.lastYearTax}
            cents=${false} />; paid in ${p.year} so far: <${Amt} v=${
            String(total)
          } cents=${false} />.</p>`
          : null}</div>
    </div>
    <div
      class="card mt"><h3 data-help="dependents-ages">Dependents' Ages on Dec 31</h3>${p
          .dependents.length
        ? p.dependents.map((/** @type {any} */ d) =>
          html`
            <div
              class="list-item"><div class="grow">${d.name}${d.relation
                ? html`<span class="dim"> · ${d.relation}</span>`
                : null}${d.agesOut.length
                ? html`<div class="small dim">${d.agesOut.join('; ')}</div>`
                : null}</div><span class="small">${d.age == null
                ? 'age unknown'
                : `${d.age}${d.under13 ? ' · under 13' : ''}${
                  d.under17 ? ' · under 17' : ''
                }`}</span></div>
          `
        )
        : html`<${Empty}>No dependents in this book</${Empty}>`}</div>
  `;
}

/** @param {{ p: any }} p */
function Giving({ p }) {
  const g = p.giving;
  return html`
    ${g.notes.map((/** @type {any} */ n) =>
      html`
        <div class="notice mb">
          <${Icon} name="info" />
          <div>${said(n)}</div>
        </div>
      `
    )}
    <div class="card" style=${{ padding: '4px 8px' }}>
      <h3 style=${{ padding: '8px 8px 0' }}>
      Deductible<span class="spacer"></span><${Amt} v=${g.deductibleTotal} /></h3>
      <${ListGrid} label="Donations" name="tax-donations" rows=${g.deductible}
        columns=${DONATION_COLUMNS} rowKey=${byPlace(g.deductible)} empty="None" />
    </div>
    ${g.apart.length
      ? html`
        <div class="card mt"
          style=${{ padding: '4px 8px' }}>
          <h3 style=${{
            padding: '8px 8px 0',
          }}>Not Deducted</h3>
          <${ListGrid} label="Donations not deducted" name="tax-donations-apart" rows=${g.apart}
            columns=${DONATION_COLUMNS} rowKey=${byPlace(g.apart)} />
        </div>
      `
      : null}
  `;
}

/** @param {{ p: any }} p */
function Education({ p }) {
  return html`
    <div class="grid g2">
      <div class="card"><h3>529 Plans</h3>${p.education.length
        ? p.education.map((/** @type {any} */ e) =>
          html`<h4 style=${{ margin: '8px 0 4px' }}>${e.account} · ${e.beneficiary}</h4>
            ${
            e.contributions.map((/** @type {any} */ c) =>
              html`<div class="list-item"><span class="grow dim">From ${c.label}</span><${Amt}
                v=${c.amount} /></div>`
            )
          }
            ${
            e.stateDeduction
              ? html`<div class="list-item"><span class="grow dim">State deduction expected</span><${Amt}
                v=${e.stateDeduction} cents=${false} /></div>`
              : null
          }
            <div class="list-item"><span class="grow dim">Distributions (1099-Q)</span><${Amt}
              v=${e.distributions} /></div>
            <div class="list-item"><span class="grow dim">Qualified expenses</span><${Amt}
              v=${e.expenses} /></div>
            ${
            num(e.rolledOver)
              ? html`<div class="list-item"><span class="grow dim">Rolled
                over</span><${Amt} v=${e.rolledOver} /></div>`
              : null
          }
            ${
            num(e.notCovered)
              ? html`<div class="list-item"><span class="grow dim">Not covered</span><span
                class="pill warn"><${Amt} v=${e.notCovered} /></span></div>`
              : null
          }`
        )
        : html`<${Empty}>No 529 plans in this book</${Empty}>`}
        ${p.students.length
          ? html`<h4 style=${{ margin: '12px 0 4px' }}>Dependent Students</h4>${
            p.students.map((
              /** @type {any} */ x,
            ) =>
              html`<div class="list-item"><div class="grow">${x.name}<div class="small dim">529
              withdrawals for them: <${Amt} v=${x.withdrawals529} /></div></div><span class=${
                'pill ' +
                (x.received1098T ? 'ok' : 'warn')
              }>1098-T ${x.received1098T ? 'received' : 'missing'}</span></div>`
            )
          }`
          : null}</div>
      <div class="card"><h3 data-help="form-709">Gifts (Form 709)</h3>${p.giftTax.length
        ? p.giftTax.map((/** @type {any} */ x) =>
          html`
            <div class="list-item">
              <div class="grow">${x.giver} to ${x.person}<div
                        class="small dim">above the <${Amt} v=${x
                          .exclusion} cents=${false} /> exclusion</div></div>
              <${Amt}
                v=${x.given} />
            </div>
          `
        )
        : html`<${Empty}>No one received more than the annual exclusion</${Empty}>`}
        ${p.elections.map((/** @type {any} */ x) =>
          html`<p class="small dim">${said(x)}</p>`
        )}</div>
    </div>
  `;
}

/** @param {{ p: any }} p */
function Property({ p }) {
  const sold = p.rows.filter((/** @type {any} */ r) => r.kind === 'item');
  return html`
    <div class="grid g2">
      <div class="card"><h3>Loans (1098, 1098-E)</h3>${p.loans.length
        ? p.loans.map((/** @type {any} */ l) =>
          html`
            <h4 style=${{ margin: '8px 0 4px' }}>${l.account} · ${l.form}${l.securedBy
              ? html`<span class="small dim"> · ${l.securedBy}</span>`
              : null}</h4>
                        <div
              class="list-item"><span class="grow dim">Interest</span><${Amt} v=${l
                .interest} /></div>
                        ${num(l.points)
                          ? html`<div class="list-item"><span class="grow dim">${
                            l.pointsPurpose === 'refinance'
                              ? 'Points (refinance): this year’s share'
                              : 'Points'
                          }</span><${Amt} v=${l.points} /></div>`
                          : null}
                        ${num(l.pmi)
                          ? html`<div class="list-item"><span class="grow dim">PMI</span><${Amt} v=${l.pmi} /></div>`
                          : null}
                        ${num(l.propertyTax)
                          ? html`<div class="list-item"><span class="grow dim">Property tax through escrow</span><${Amt}
                v=${l.propertyTax} /></div>`
                          : null}
          `
        )
        : html`<${Empty}>No loans in this book</${Empty}>`}</div>
      <div class="card"><h3>Physical Assets Sold</h3>${sold.length
        ? sold.map((/** @type {any} */ r) =>
          html`
            <div class="list-item">
              <div class="grow">${r.description}<div class="small dim">${date(
                r.sold,
              )}${r.collectible ? ' · collectible' : ''}${r.code === 'L'
                ? html`
                  ${' '}· <span tabindex="0" data-tip=${PERSONAL_LOSS}
                    aria-description=${PERSONAL_LOSS}>not deductible</span>
                `
                : ''}</div></div>
              <${Amt} v=${r.gain || '0'} signed />
            </div>
          `
        )
        : html`<${Empty}>Nothing sold in ${p.year}</${Empty}>`}
        ${p.residences.map((/** @type {any} */ h) =>
          html`
            <div class="mt">
              <${Attention} tone="info"
                icon=${html`<${Icon} name="home" />`}>${h
                  .name} sold ${date(h.sold)} after ${h
                  .yearsOwned} years (of the five before it, lived in: ${h
                  .livedIn.map((/** @type {any} */ x) => `${x.name} ${x.years} years`).join(
                    ', ',
                  )}): a gain of <${Amt} v=${h.gain} /></${Attention}></div>
          `
        )}</div>
    </div>
  `;
}

/**
 * An edit made anyway since the federal return was filed offers an amended return, or No
 * amendment needed (S8.15), to those who may write.
 * @param {{ p: any, b: any, reload: () => void }} props
 */
function Issues({ p, b, reload }) {
  const { route } = useLocation();
  const waive = () => api.post(`/tax-books/${b.id}/no-amendment`).then(reload);
  return html`
    <div class="card">${p.issues.length
      ? p.issues.map((/** @type {any} */ i) =>
        html`
          <div
            class="list-item"><${Icon} name="alert" /><span class="grow">${said(i.text)}</span>${i
                .kind === 'changed-after-filing'
              ? html`
                <${RowActions} actions=${[
                  {
                    glyph: 'plus',
                    tip: 'Add Amended Return',
                    onClick: () => route('/ui/taxes/filings'),
                  },
                  {
                    glyph: 'check',
                    tip: 'No Amendment Needed',
                    why: whyRead(b),
                    onClick: waive,
                  },
                ]} />
              `
              : i.link
              ? html`<a class="small" href=${i.link}>Look</a>`
              : null}</div>
        `
      )
      : html`<${Empty}>Nothing to look at</${Empty}>`}</div>
  `;
}
