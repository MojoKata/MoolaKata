// A 529 plan's parts of its account page (requirements S1.8): the plan's fields (shared by New
// account and Settings), its facts on the Overview, and the Contributions, Withdrawals and Goal
// tabs.
import { useState } from 'preact/hooks';
import { html } from '../app/html.js';
import { api } from '../api/client.js';
import { useApi, useList, useSubmit } from '../app/hooks.js';
import { date, money } from '../kit/format.js';
import { useFormats } from '../kit/formats.js';
import { Amt } from '../kit/amount.js';
import { Empty, Failed, Loading } from '../kit/bits.js';
import { Field, Select } from '../kit/fields.js';
import { Icon } from '../kit/icon.js';
import { RowActions } from '../kit/list-actions.js';
import { toast } from '../kit/toast.js';
import { ACCEPT, DocumentLinkRec, uploadAll } from './document-files.js';
import { FanChart } from '../charts/chart.js';
import { num } from '../kit/dec.js';
import { canAdd, READ_ONLY, Record, whyNotAdd } from '../app/draft.js';
import { FIELDS } from '../api/fields.js';
import { DraftDialog, DraftForm, RecField, saveNow, useDraft } from './draft-form.js';
import { openDialog } from '../kit/dialog.js';
import { useDialogGuide } from './help.js';
import { Action, StatePill } from '../kit/state.js';
import { asNumber, ListGrid, useTyped } from './listgrid.js';
import { later } from '../app/later.js';

// Drawn or opened only after the first paint: loaded by import() (S17.3.4).
const EducationAnswer = later(() => import('../screens/projections.js'), 'EducationAnswer');

/** A 529's plan (S1.8.1), in its account's draft. */
export class EduPlanRec extends Record {
  /** @override */
  static prefix = 'EdPln';
  /** @override */
  static fields = FIELDS.EducationPlanRecord;
  /** @override */
  static defaults = {
    planState: null,
    planName: null,
    beneficiaryId: null,
    openedOn: null,
    stateDeduction: null,
  };
}

/** A person added from the plan's Beneficiary (S10.10.3), in Add a person's own draft. */
class Beneficiary extends Record {
  /** @override */
  static prefix = 'Persn';
  /** @override */
  static fields = FIELDS.PersonRecord;
  /** @override */
  static defaults = {
    sex: null,
    birthMonth: null,
    birthDay: null,
    birthYear: null,
    diedOn: null,
    private: false,
    differentPerson: false,
  };
}

/**
 * A person added from a list that chooses one (S12.15.7): over the dialog or the Settings form
 * that asked, saved with its own Save. Closes with what was saved.
 * @param {{ close: (v?: any) => void }} p
 */
function PersonDialog({ close }) {
  useDialogGuide('dialog-new-person');
  const f = useDraft((draft) => {
    draft.add(Beneficiary, { name: '' });
  });
  const rec = /** @type {Beneficiary | undefined} */ (f.draft?.records[0]);
  return html`
    <${DraftDialog} f=${f} title="Add Person" close=${close} what="This person"
      done="Person added">
      ${rec
        ? html`
          <${RecField} rec=${rec} name="name" label="Their name" />
          <div class="row">
            <${RecField} rec=${rec} name="sex" label="Sex" options=${[
              ['', 'Choose…'],
              ['female', 'Female'],
              ['male', 'Male'],
            ]} />
            <${RecField} rec=${rec} name="birthYear" label="Year of birth" />
          </div>
        `
        : null}
    </${DraftDialog}>
  `;
}

/**
 * The plan's fields, bound to its record; "Add a person…" opens Add a person over the form,
 * and chooses the one it adds.
 * @param {{ rec: EduPlanRec }} p
 */
export function PlanFields({ rec }) {
  const people = useList('/persons');
  const list = /** @type {any[]} */ (people.data) || [];
  // A beneficiary the caller can't see is named by the plan, and no more (R3.14).
  const chosen = rec.get('beneficiaryId');
  const unseen = !!chosen && !!people.data && !list.some((p) => p.id === chosen);
  const plan = useApi(unseen ? `/accounts/${rec.get('accountId')}/plan529` : null);
  const named = /** @type {any} */ (plan.data)?.beneficiary;
  // While Add a person is open, the list shows the choice that opened it.
  const [making, setMaking] = useState(false);
  const pick = async (/** @type {string} */ v) => {
    if (v !== 'new') return rec.input('beneficiaryId', v);
    setMaking(true);
    const saved = await openDialog(PersonDialog, {});
    setMaking(false);
    const made = saved?.find?.((/** @type {any} */ x) => x.entity === 'Persn')?.record;
    if (!made) return;
    people.reload();
    rec.input('beneficiaryId', made.id);
  };
  return html`
    <div class="row">
      <${RecField} rec=${rec} name="planState" label="Plan state" id="plan-state" />
      <${RecField} rec=${rec} name="planName" label="Plan name" id="plan-name" />
    </div>
    <${Field} label="Beneficiary" error=${rec.error('beneficiaryId')}>
      <${Select} value=${making ? 'new' : rec.get('beneficiaryId') || ''} onChange=${pick}
        options=${[
          ['', 'Choose…'],
          ...list.map((p) => [p.id, p.name]),
          ...(unseen && named?.id === chosen ? [[chosen, named.name]] : []),
          ['new', 'Add a person…'],
        ]} />
      </${Field}>
      <div class="row">
        <${RecField} rec=${rec} name="openedOn" label="Opened" id="opened-on" type="date" />
        <${RecField} rec=${rec} name="stateDeduction" label="State tax deduction a year"
          id="state-deduction" />
      </div>
  `;
}

/**
 * The plan's record for a 529's draft: as stored, or a new one made only once it is edited.
 * @param {import('../app/draft.js').Draft} draft @param {string} accountId
 */
export async function loadPlan(draft, accountId) {
  const v = await api.get(`/accounts/${accountId}/plan529`);
  if (v.id) return draft.load(EduPlanRec, { ...v, accountId });
  return draft.add(EduPlanRec, { accountId }, { optional: true });
}

/**
 * The Settings card with the plan, in the account's Settings draft.
 * @param {{ rec: EduPlanRec }} p
 */
export function PlanCard({ rec }) {
  return html`
    <div class="card">
      <h3>The Plan</h3>
      <${PlanFields} rec=${rec} />
    </div>
  `;
}

/** The plan's facts on the Overview. */
/** @param {{ a: any }} p */
export function PlanFacts({ a }) {
  const res = useApi(`/accounts/${a.id}/plan529`, {}, ['import']);
  const v = /** @type {any} */ (res.data);
  if (!v) {
    return html`
      <div class="card">
        <${Loading} lines=${4} />
      </div>
    `;
  }
  const b = v.beneficiary;
  const r = v.rollover;
  return html`
    <div class="card facts">
      <h3>The Plan</h3>
      <div class="list-item"><span class="grow dim">Beneficiary</span>${b
        ? html`${b.name}${
          b.birthYear ? html`<span class="small dim"> · born ${b.birthYear}</span>` : null
        }`
        : html`<span class="dim">not chosen</span>`}</div>
      <div class="list-item"><span class="grow dim">Plan</span>${[v.planName, v.planState]
        .filter(Boolean).join(' · ') || '—'}</div>
      <div class="list-item"><span class="grow dim">Opened</span>${v.openedOn
        ? html`${date(v.openedOn)}${
          r.possibleFrom
            ? html`<span class="small dim"> · Roth rollover from ${date(r.possibleFrom)}</span>`
            : null
        }`
        : '—'}</div>
      <div class="list-item"><span class="grow dim">Contributed this year</span><${Amt}
        v=${v.contributedThisYear} cents=${false} /></div>
      <div class="list-item"><span class="grow dim">Owner</span>${a.ownerName}</div>
    </div>
  `;
}

/** A year, sorted and filtered as a number. */
const YEAR = {
  id: 'year',
  header: 'Year',
  width: 90,
  sortable: true,
  value: (/** @type {any} */ y) => Number(y.year),
  filter: { kind: 'number', value: (/** @type {any} */ y) => Number(y.year) },
  cell: (/** @type {any} */ y) => String(y.year),
};

/**
 * An amount column: sorted and filtered by its figure; none drawn as "—" where `dash`.
 * @param {string} id @param {string} header @param {(y: any) => any} of
 * @param {{ cents?: boolean, dash?: boolean, warn?: boolean }} [o] `warn`: a figure drawn as a warning
 */
const amount = (id, header, of, o = {}) => ({
  id,
  header,
  width: 150,
  num: true,
  sortable: true,
  value: (/** @type {any} */ y) => asNumber(of(y)),
  filter: { kind: 'amount', value: of },
  cell: (/** @type {any} */ y) =>
    o.dash && !num(of(y))
      ? html`<span class="dim">—</span>`
      : o.warn
      ? html`<span class="pill warn"><${Amt} v=${of(y)} /></span>`
      : html`<${Amt} v=${of(y)} cents=${o.cents ?? true} />`,
});

/**
 * Each contributor's gifts by year against the annual gift exclusion (S1.8.2), on the grid
 * (S12.20, #932): what counts that year, a five-year election's fifth among them, and the
 * exclusion; one over it is marked for Form 709.
 */
const EXCLUSION_COLUMNS = [
  YEAR,
  {
    id: 'contributor',
    header: 'Contributor',
    width: 240,
    grow: true,
    sortable: true,
    value: (/** @type {any} */ y) => y.name,
    filter: { kind: 'text', value: (/** @type {any} */ y) => y.name },
    cell: (/** @type {any} */ y) =>
      html`${y.name}${
        y.fromElection
          ? html`<div class="small dim">a fifth of the ${y.fromElection} five-year election</div>`
          : null
      }`,
  },
  amount('counts', 'Counts', (y) => y.counted, { cents: false }),
  amount('exclusion', 'Exclusion', (y) => y.exclusion, { cents: false }),
  {
    id: 'over',
    header: 'Over',
    width: 90,
    filter: { kind: 'bool', value: (/** @type {any} */ y) => !!y.over },
    cell: (/** @type {any} */ y) =>
      y.over
        ? html`<${StatePill} tone="warn" why="Over the exclusion, so it is reported on Form 709.">over</${StatePill}>`
        : null,
  },
];

/**
 * A 529's distributions each year against its qualified expenses (S1.8.3), on the grid (S12.20,
 * #932): what was rolled over, and what the expenses don't cover marked.
 */
const WITHDRAWAL_COLUMNS = [
  YEAR,
  amount('distributions', 'Distributions', (y) => y.distributions),
  amount('expenses', 'Qualified Expenses', (y) => y.expenses),
  amount('rolled', 'Rolled Over', (y) => y.rolledOver, { dash: true }),
  amount('uncovered', 'Not Covered', (y) => y.notCovered, { dash: true, warn: true }),
];

/** @param {{ a: any }} p */
export function Contributions({ a }) {
  const res = useApi(`/accounts/${a.id}/contributions`, {}, ['import']);
  const people = useList('/persons');
  const typed = useTyped();
  const plan = useApi(`/accounts/${a.id}/plan529`, {}, ['import']);
  const v = /** @type {any} */ (res.data);
  const pl = /** @type {any} */ (plan.data);
  if (res.error || plan.error) return html`<${Failed} error=${res.error || plan.error} />`;
  if (!v || !pl) return html`<${Loading} />`;
  const again = () => {
    res.reload();
    plan.reload();
  };
  const r = pl.rollover;
  // A contribution is a deposit made into the account: a transaction of it.
  const contributes = canAdd('Txn', a);
  return html`
    ${contributes ? html`<${AddContribution} a=${a} done=${again} />` : html`
      <div class="toolbar">
        <${Action} class="btn sm" why=${whyNotAdd('Txn', a)}><${Icon}
              name="plus" /> Add Contribution</${Action}></div>
    `}
    <div class="card mt" style=${{ padding: '4px 8px' }}>
      <h3 style=${{ padding: '8px 8px 0' }}>Against the Annual Gift Exclusion</h3>
      <${ListGrid} label="Contributions by contributor and year" name="edu-exclusion"
        rows=${v.years} rowKey=${(/** @type {any} */ y) => `${y.year}|${y.name}`}
        columns=${EXCLUSION_COLUMNS} sort=${[{ id: 'year', desc: false }]}
        empty="No contributions yet" />
    </div>
    <div class="card mt" style=${{ padding: '4px 8px' }}>
      <h3 style=${{ padding: '8px 8px 0' }}>Contributions</h3>
      <${ListGrid} label="Contributions" name="edu-contributions" rows=${v.rows}
        rowKey=${(/** @type {any} */ c) => c.id ?? c.transactionId} readonly=${false}
        columns=${contribColumns(a, /** @type {any[]} */ (people.data) || [], typed, again)}
        sort=${[{ id: 'date', desc: false }]} empty="No contributions yet" />
    </div>
    <div class="grid g2 mt">
      <div class="card facts">
        <h3>State Tax Deduction</h3>
        <div class="list-item"><span class="grow dim">Expected a year</span>${pl.stateDeduction
          ? html`<${Amt} v=${pl.stateDeduction} cents=${false} />`
          : '—'}</div>
      </div>
      <div class="card facts">
        <h3>Rollover to a Roth IRA</h3>
        <div class="list-item"><span class="grow dim">Possible from</span>${r.possibleFrom
          ? date(r.possibleFrom)
          : 'once the opening date is set'}</div>
        <div class="list-item"><span class="grow dim">Lifetime limit</span><span><${Amt}
          v=${r.limit} cents=${false} /><span class="small dim"> · used <${Amt} v=${r.used}
            cents=${false} /></span></span></div>
        <div class="list-item"><span class="grow dim">Could still roll over</span><${Amt}
          v=${r.available} cents=${false} /></div>
      </div>
    </div>
  `;
}

/** A contribution's tag (S1.8.2): who made a deposit, and the five-year election. */
class ContribRec extends Record {
  /** @override */
  static prefix = 'Cntrb';
  /** @override */
  static fields = FIELDS.ContributionRecord;
  /** @override */
  static defaults = { transactionId: null, fromAccountId: null, fiveYear: false };
}

/** @param {{ a: any, done: () => void }} p */
function AddContribution({ a, done }) {
  const fmt = useFormats();
  const people = useList('/persons');
  const accounts = useList('/accounts');
  const banks = (/** @type {any[]} */ (accounts.data) || []).filter((x) =>
    x.group === 'banking' && !x.closedOn && canAdd('Txn', x)
  );
  const f = useDraft((draft) => {
    draft.add(ContribRec, { accountId: a.id, date: fmt.today(), contributor: 'owner' });
  }, [a.id]);
  const rec = /** @type {ContribRec | undefined} */ (f.draft?.records[0]);
  return html`
    <${DraftForm} f=${f} class="card" where="the contribution" what="This contribution"
      label="Record" saved=${() => {
        toast('Contribution recorded');
        f.reload();
        done();
      }}>
      <h3>Add Contribution</h3>
      ${rec
        ? html`
          <div class="row">
            <${RecField} rec=${rec} name="date" label="Date" type="date" />
            <${RecField} rec=${rec} name="amount" label="Amount" />
            <${RecField} rec=${rec} name="contributor" label="From" id="contributor"
              options=${[
                ['owner', 'You'],
                ...(/** @type {any[]} */ (people.data) || []).map((
                  p,
                ) => [`person:${p.id}`, p.name]),
              ]} />
            <${RecField} rec=${rec} name="fromAccountId" label="Paid from" id="from-account"
              options=${[['', 'Not recorded here'], ...banks.map((b) => [b.id, b.name])]} />
          </div>
          <${RecField} rec=${rec} name="fiveYear" label="Five-year election" />
        `
        : null}
    </${DraftForm}>
  `;
}

/**
 * A 529's contributions on the grid (S1.8, S12.20): each one's date, whom it was from and its
 * amount. From shows its name at rest; changed in the cell (S12.20.13), its picker chooses the
 * owner or a person, saved as the cell is kept. The one it names stays named, whether or not the
 * caller sees them (R3.14).
 * @param {any} a @param {any[]} people @param {ReturnType<typeof useTyped>} typed
 * @param {() => void} done
 */
const contribColumns = (a, people, typed, done) => {
  const keyOf = (/** @type {any} */ c) => `from:${c.id ?? c.transactionId}`;
  const save = async (/** @type {any} */ c, /** @type {string} */ who) => {
    await saveNow((d) => {
      if (c.id) {
        d.load(ContribRec, { ...c, accountId: a.id, date: null, amount: null }).set(
          'contributor',
          who,
        );
      } else {
        d.add(ContribRec, {
          accountId: a.id,
          transactionId: c.transactionId,
          contributor: who,
          fiveYear: c.fiveYear,
        });
      }
    });
    toast('Saved');
    done();
  };
  const optionsOf = (/** @type {any} */ c) => {
    const options = [['owner', a.ownerName], ...people.map((p) => [`person:${p.id}`, p.name])];
    if (!options.some(([k]) => k === c.contributor)) options.push([c.contributor, c.name]);
    return options;
  };
  return [
    {
      id: 'date',
      header: 'Date',
      width: 130,
      value: (/** @type {any} */ c) => c.date,
      filter: { kind: 'date', value: (/** @type {any} */ c) => c.date },
      cell: (/** @type {any} */ c) => date(c.date),
    },
    {
      id: 'from',
      header: 'From',
      grow: true,
      help: 'from',
      value: (/** @type {any} */ c) => c.name ?? '',
      filter: { kind: 'text', value: (/** @type {any} */ c) => c.name ?? '' },
      cell: (/** @type {any} */ c) =>
        html`<div class="retag">${c.name || '—'}${
          c.relationship ? html`<span class="small dim">${c.relationship}</span>` : null
        }${c.fiveYear ? html`<span class="pill info">five-year election</span>` : null}</div>`,
      edit: {
        can: () => !!a.access.writable,
        draw: (/** @type {any} */ c) =>
          html`
            <${Select} keepsEnter=${true} data-help="from"
              aria-label=${`Who the ${date(c.date)} contribution was from`}
              value=${typed.has(keyOf(c)) ? typed.get(keyOf(c)) : c.contributor}
              options=${optionsOf(c)} onChange=${(/** @type {string} */ v) =>
                typed.set(keyOf(c), v)} />
          `,
        keep: (/** @type {any} */ c) => {
          if (!typed.has(keyOf(c))) return;
          const who = typed.take(keyOf(c));
          if (who !== c.contributor) save(c, who).catch((e) => toast(e.message));
        },
        drop: (/** @type {any} */ c) => typed.take(keyOf(c)),
      },
    },
    {
      id: 'amount',
      header: 'Amount',
      width: 140,
      num: true,
      value: (/** @type {any} */ c) => asNumber(c.amount),
      filter: { kind: 'amount', value: (/** @type {any} */ c) => asNumber(c.amount) },
      cell: (/** @type {any} */ c) => html`<${Amt} v=${c.amount} />`,
    },
  ];
};

/** @param {{ a: any }} p */
export function Withdrawals({ a }) {
  const res = useApi(`/accounts/${a.id}/withdrawals`, {}, ['import']);
  const v = /** @type {any} */ (res.data);
  if (res.error) return html`<${Failed} error=${res.error} />`;
  if (!v) return html`<${Loading} />`;
  return html`
    <div class="card" style=${{ padding: '4px 8px' }}>
      <h3 style=${{ padding: '8px 8px 0' }}>Each Year</h3>
      <${ListGrid} label="Distributions against qualified expenses" name="edu-withdrawals"
        rows=${v.years} rowKey=${(/** @type {any} */ y) => String(y.year)}
        columns=${WITHDRAWAL_COLUMNS} sort=${[{ id: 'year', desc: false }]}
        empty="No withdrawals yet" />
    </div>
    ${canAdd('QExpn', a)
      ? html`<${AddExpense} a=${a} kinds=${v.kinds} done=${res.reload} />`
      : html`
        <div class="toolbar mt">
          <${Action} class="btn sm" why=${whyNotAdd('QExpn', a)}><${Icon}
                name="plus" /> Add Qualified Expense</${Action}></div>
      `}
    ${v.expenses.length
      ? html`<div class="card mt"><h3>Qualified Expenses</h3>${
        v.expenses.map((
          /** @type {any} */ x,
        ) => html`<${Expense} x=${x} canWrite=${a.access.writable} done=${res.reload} />`)
      }</div>`
      : null}
  `;
}

/** A qualified expense (S1.8.3) in its 529. */
class ExpenseRec extends Record {
  /** @override */
  static prefix = 'QExpn';
  /** @override */
  static fields = FIELDS.ExpenseRecord;
  /** @override */
  static defaults = { year: null, description: null };
}

/** @param {{ a: any, kinds: [string, string][], done: () => void }} p */
function AddExpense({ a, kinds, done }) {
  const fmt = useFormats();
  const f = useDraft((draft) => {
    draft.add(ExpenseRec, { accountId: a.id, date: fmt.today(), kind: 'tuition' });
  }, [a.id]);
  const rec = /** @type {ExpenseRec | undefined} */ (f.draft?.records[0]);
  // A blank year counts in the year paid, as the date stands (S1.8.3, R3.11).
  const paid = /^\d{4}(?=-)/.exec(String(rec?.get('date') ?? ''))?.[0];
  return html`
    <${DraftForm} f=${f} class="card mt" where="the expense" what="This expense" label="Add"
      saved=${() => {
        toast('Expense added');
        f.reload();
        done();
      }}>
      <h3>Add Qualified Expense</h3>
      ${rec
        ? html`
          <div class="row">
            <${RecField} rec=${rec} name="date" label="Paid on" id="paid-on" type="date" />
            <${RecField} rec=${rec} name="year" label="Year" format=${String}
              placeholder=${paid ? `${paid}, the year paid` : 'The year paid'} />
            <${RecField} rec=${rec} name="kind" label="Kind" options=${kinds} />
            <${RecField} rec=${rec} name="amount" label="Amount" />
          </div>
          <${RecField} rec=${rec} name="description" label="Description" />
        `
        : null}
    </${DraftForm}>
  `;
}

/** @param {{ x: any, canWrite: boolean, done: () => void }} p */
function Expense({ x, canWrite, done }) {
  const [busy, setBusy] = useState(false);
  const send = async (/** @type {FileList} */ files) => {
    setBusy(true);
    try {
      const made = await uploadAll(files);
      // Kept with the expense as its documents, each a link saved at once (S1.8.3, S9.3).
      await saveNow((d) => {
        for (const r of made) {
          if (x.documents.some((/** @type {any} */ y) => y.id === r.id)) continue;
          d.add(DocumentLinkRec, { documentId: r.id, kind: 'expense', itemId: x.id });
        }
      });
    } catch (e) {
      toast(/** @type {any} */ (e).message);
    } finally {
      setBusy(false);
    }
    done();
  };
  const remove = useSubmit(async () => {
    await saveNow((d) => d.remove(d.load(ExpenseRec, x)));
    toast('Expense removed');
    done();
  });
  const fid = `f-expense-files-${x.id}`;
  // A year given for it, when not the year paid (S1.8.3).
  const other = x.year != null && x.year !== Number(x.date.slice(0, 4));
  return html`
    <div class="list-item"><div class="grow">${x.description || x.kindLabel}<div
      class="small dim">${x.kindLabel} · ${date(x.date)}${other
        ? ` · counts in ${x.year}`
        : ''}${x.documents.length
        ? html`${' '}· <${Icon} name="clip" /> ${x.documents.length} document${
          x.documents.length === 1 ? '' : 's'
        }`
        : ''}</div></div><${Amt} v=${x.amount} />${canWrite
        ? html`
          <input id=${fid} class="sr-only" type="file" multiple accept=${ACCEPT}
            data-help="documents" onChange=${(/** @type {any} */ e) => {
              send(e.currentTarget.files);
              e.currentTarget.value = '';
            }} />
        `
        : null}<${RowActions} actions=${[
        // Its file picker opens from the row action, the input itself out of sight.
        {
          glyph: 'clip',
          tip: 'Add Document',
          label: 'Add a document to ' + (x.description || x.kindLabel),
          help: 'documents',
          why: canWrite ? (busy ? 'Uploading…' : null) : READ_ONLY,
          onClick: () => document.getElementById(fid)?.click(),
        },
        {
          glyph: 'x',
          tip: 'Remove',
          label: 'Remove ' + (x.description || x.kindLabel),
          tone: 'deny',
          why: canWrite ? (remove.busy ? 'Working…' : null) : READ_ONLY,
          onClick: () => remove.run().catch(() => {}),
        },
      ]} /></div>
  `;
}

/** @param {{ a: any }} p */
export function Goal({ a }) {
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
            .firstYear}</span> · <span>Cost per year: ${money0(ans.costToday)} today, ${ans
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
            money0(
              c,
            )
          }</div>`
        )}</div>
      </div>
    </div>
  `;
}

/** @param {number} v */
function money0(v) {
  // Drawn as an amount, blurred in privacy mode (S12.3).
  return html`<span class="amt">${money(String(Math.round(num(v))), { cents: false })}</span>`;
}
