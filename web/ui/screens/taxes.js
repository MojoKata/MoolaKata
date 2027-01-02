// Taxes (requirements S8, S12.2.10): the tax-book picker, New tax book and Share, then the
// book's Summary, Filings and Documents.
import { useMemo, useState } from 'preact/hooks';
import { html } from '../app/html.js';
import { api } from '../api/client.js';
import { useApi, useList, useSubmit } from '../app/hooks.js';
import { date } from '../kit/format.js';
import { useFormats } from '../kit/formats.js';
import { PageBody, PageHead, useTitle } from '../components/frame.js';
import { useResult } from '../components/result.js';
import { useDialogGuide, useGuide } from '../components/help.js';
import { Amt, said } from '../kit/amount.js';
import { Empty, Failed, Loading, Tabs } from '../kit/bits.js';
import { openDialog } from '../kit/dialog.js';
import { Field, ReadValue, Refusal, Seg, Select, SwitchRow, TypedInput } from '../kit/fields.js';
import { Icon } from '../kit/icon.js';
import { RowActions } from '../kit/list-actions.js';
import { toast } from '../kit/toast.js';
import { ACCEPT, uploadAll } from '../components/document.js';
import { book as bookPref } from '../store/prefs.js';
import { Panel, PANEL_TABS, SummaryFigures } from '../components/taxpanels.js';
import { Dec } from '../kit/dec.js';
import { canAdd, Record as Rec, TYPES, whyNot, whyNotAdd, whyRead } from '../app/draft.js';
import { Action, Attention, RowTool, StatePill } from '../kit/state.js';
import { FIELDS } from '../api/fields.js';
import {
  DraftDialog,
  DraftForm,
  RecField,
  saveNow,
  saveOne,
  useDraft,
} from '../components/draft-form.js';
import { confirmAction } from '../kit/confirm.js';
import { choicesOf, editTool, ListGrid } from '../components/listgrid.js';
import { rowActions } from '../kit/grid/row-actions.js';
import { later } from '../app/later.js';
import * as msg from '../kit/words.js';

// Drawn or opened only after the first paint: loaded by import() (S17.3.4).
const ShareDialog = later(() => import('../components/share.js'), 'ShareDialog');

export const TABS = /** @type {[string, string][]} */ ([
  ['summary', 'Summary'],
  ['filings', 'Filings'],
  ...PANEL_TABS.filter(([k]) => k !== 'issues'),
  ['documents', 'Documents'],
  ['issues', 'Issues'],
]);
const PROGRESS = /** @type {[string, string][]} */ ([
  ['not started', 'Not started'],
  ['in progress', 'In progress'],
  ['filed', 'Filed'],
  ['accepted', 'Accepted'],
  ['rejected', 'Rejected'],
]);
const TONE = /** @type {Record<string, string>} */ ({
  'not started': '',
  'in progress': 'info',
  filed: 'info',
  accepted: 'ok',
  rejected: 'bad',
});
const CARRIED = /** @type {[string, string][]} */ ([
  ['agi', 'Adjusted gross income'],
  ['totalTax', 'Total tax'],
  ['overpaymentApplied', 'Overpayment applied'],
  ['capitalLossShort', 'Capital-loss carryover, short term'],
  ['capitalLossLong', 'Capital-loss carryover, long term'],
  ['basis8606', 'Form 8606 basis'],
  ['charitableCarryover', 'Charitable carryover'],
]);
const CHILD_TYPES = [
  'checking',
  'savings',
  'money-market',
  'cd',
  'brokerage',
  'crypto-exchange',
  'crypto-wallet',
];

/** @param {{ tab?: string }} p */
export default function Taxes({ tab }) {
  const current = TABS.some(([k]) => k === tab) ? /** @type {string} */ (tab) : 'summary';
  useTitle('Taxes');
  useGuide('taxes-' + current);
  const list = useApi('/tax-books', {}, ['share']);
  const v = /** @type {any} */ (list.data);
  const rows = /** @type {any[]} */ (v?.books);
  if (list.error) return html`<${Failed} error=${list.error} />`;
  if (!rows) return html`<${Loading} />`;
  const create = () =>
    openDialog(NewBook, { rows }).then((b) => {
      if (b) {
        bookPref.value = b.id;
        list.reload();
      }
    });
  // Books the user is named in and hasn't accepted come apart from those they hold (S8.14.1).
  const pending = /** @type {any[]} */ (v.waiting);
  const held = rows;
  const chosen = held.find((r) => r.id === bookPref.value) || held[0];
  return html`
    ${pending.map((r) =>
      html`<div class="notice attention info mb" role="status"><${Icon} name="info" /><span
        class="grow">${msg.text('note.named-as-filer', { book: r.label })}</span><button
        class="btn sm primary" onClick=${() =>
        api.post(`/tax-books/${r.id}/accept`).then(() => {
          toast('Accepted');
          bookPref.value = r.id;
          list.reload();
        }).catch((/** @type {any} */ e) => toast(e.message || 'Not accepted'))}>Accept</button>
        <button class="btn sm" onClick=${async () => {
        const sure = await confirmAction({
          title: msg.text('title.decline-tax-book', { book: r.label }),
          detail: 'You are taken off it; its owner is told. Your own book for the year is ' +
            'yours to make.',
        });
        if (!sure) return;
        await api.post(`/tax-books/${r.id}/decline`);
        toast('Declined');
        list.reload();
      }}>Decline</button></div>`
    )}
    <div class="toolbar">
      ${held.length
        ? html`
          <${Field} label="Tax book" id="tax-book">
            <${Select} value=${chosen?.id}
              onChange=${(/** @type {string} */ v) => (bookPref.value = v)}
              options=${held.map((r) => [r.id, r.label])} />
            </${Field}>
        `
        : null}<span class="spacer"></span>
      <button class="btn" onClick=${create}><${Icon} name="plus" /> New Tax Book</button>
      ${chosen
        ? html`<${Action} why=${whyNot(chosen, 'shareable')} onClick=${() =>
          openDialog(ShareDialog, {
            kind: 'tax-book',
            id: chosen.id,
            name: msg.text('label.tax-book-named', { book: chosen.label }),
          })}><${Icon} name="share" /> Share</${Action}>`
        : null}
    </div>
    ${chosen
      ? html`<${Book} key=${chosen.id} id=${chosen.id} tab=${current} />`
      : html`<${Empty} action=${html`
        <button class="btn primary"
          onClick=${create}><${Icon} name="plus" /> New Tax Book</button>
      `}>No tax book yet</${Empty}>`}
  `;
}

/** @param {{ id: string, tab: string }} p */
function Book({ id, tab }) {
  const res = useApi(`/tax-books/${id}`, {}, ['import', 'document']);
  const b = /** @type {any} */ (res.data);
  if (res.error) return html`<${Failed} error=${res.error} />`;
  if (!b) return html`<${Loading} lines=${6} />`;
  const done = (/** @type {any} */ out) => {
    if (out) res.reload();
  };
  return html`
    <${PageHead}>
      <${Tabs} tabs=${TABS} current=${tab} base="/ui/taxes" />
      </${PageHead}>
      <${PageBody}>
    ${tab === 'summary' ? html`<${Summary} b=${b} done=${done} />` : null}
    ${tab === 'filings' ? html`<${Filings} b=${b} done=${done} />` : null}
    ${tab === 'documents' ? html`<${Documents} b=${b} done=${done} />` : null}
    ${PANEL_TABS.some(([k]) => k === tab) ? html`<${Panel} b=${b} tab=${tab} />` : null}
    </${PageBody}>
  `;
}

/** An account a tax book adds or leaves out (S8.14.2). */
class BookAccountRec extends Rec {
  /** @override */
  static prefix = 'TxBkA';
  /** @override */
  static fields = FIELDS.BookAccountRecord;
}

/** @param {{ b: any, done: (out: any) => void }} p */
function Summary({ b, done }) {
  // An account added or left out is a record of its own (S8.14.2); Count it again takes it
  // back to what the filers' accounts say.
  const count = useSubmit(async (/** @type {any} */ a, /** @type {boolean | null} */ on) => {
    const row = a.rowId
      ? { id: a.rowId, version: a.rowVersion, bookId: b.id, accountId: a.id }
      : null;
    const out = on === null && row
      ? await saveNow((d) => d.remove(d.load(BookAccountRec, row)))
      : await saveOne(BookAccountRec, row, { bookId: b.id, accountId: a.id, counted: !!on });
    done(out[0]?.record || true);
  });
  const [adding, setAdding] = useState('');
  const missing = b.expected.filter((/** @type {any} */ e) => !e.document).length;
  return html`
    <${SummaryFigures} b=${b} />
    <div class="grid g4 mt">
      <div class="card kpi">
        <div class="label">Filers</div>
        <div style=${{ fontSize: '16px', fontWeight: 600, marginTop: '6px' }}>${b.filers.map((
          /** @type {any} */ f,
        ) => f.name).join(' & ')}</div>
        <div class="delta dim">${b.filers.some((
            /** @type {any} */ f,
          ) => !f.accepted
          )
          ? 'waiting for a filer to accept'
          : b.filers.length > 1
          ? 'filing jointly'
          : 'one filer'}</div>
      </div>
      <div class="card kpi">
        <div class="label">Accounts Counted</div>
        <div class="value">${b
          .accounts.length}</div>
        <div class="delta dim">${b.leftOut.length
          ? msg.text('label.left-out-count', { n: b.leftOut.length })
          : 'all the filers’ own'}</div>
      </div>
      <div class="card kpi">
        <div class="label">Filings</div>
        <div class="value">${b.filings
          .length}</div>
        <div class="delta dim">${b.filings.filter((/** @type {any} */ f) => f.overdue).length
          ? html`<span class="down">past due</span>`
          : msg.text('label.federal-due', { on: b.federalDue })}</div>
      </div>
      <div class="card kpi">
        <div class="label">Documents</div>
        <div class="value">${b.expected
          .length - missing} of ${b.expected.length}</div>
        <div class="delta dim">${missing
          ? msg.text('label.still-to-come', { n: missing })
          : 'all received'}</div>
      </div>
    </div>
    <div class="grid g2 mt">
      <div class="card"><h3 data-help="accounts-counted">Accounts Counted</h3>${b.accounts.map((
        /** @type {any} */ a,
      ) =>
        html`
          <div
            class="list-item">
            <div class="grow">${a.name}<div class="small dim">${a
              .ownerName}</div></div>
            <${RowActions} actions=${[
              {
                glyph: 'minus',
                tip: 'Leave Out',
                why: whyNot(b, 'configurable'),
                onClick: () => count.run(a, false).catch(() => {}),
              },
            ]} />
          </div>
        `
      )}
        ${b.leftOut.length
          ? html`
            <h4 style=${{ margin: '12px 0 6px' }}>Left Out</h4>${b.leftOut.map((
              /** @type {any} */ a,
            ) =>
              html`<div class="list-item"><span class="grow dim">${a.name}</span><${RowActions}
                actions=${[
                {
                  glyph: 'plus',
                  tip: 'Count It',
                  why: whyNot(b, 'configurable'),
                  onClick: () => count.run(a, null).catch(() => {}),
                },
              ]} /></div>`
            )}
          `
          : null}
        ${!canAdd('TxBkA', b) && b.addable.length
          ? html`
            <div class="mt">
              <${Action} class="btn sm" why=${whyNotAdd('TxBkA', b)}>Add
                        Account</${Action}></div>
          `
          : b.addable.length
          ? html`
            <div class="row mt">
              <${Field} label="Add an account" id="add-account"><${Select}
                        value=${adding} onChange=${setAdding} options=${[
                          ['', 'Choose…'],
                          ...b.addable.map((
                            /** @type {any} */ a,
                          ) => [a.id, `${a.name} · ${a.ownerName}`]),
                        ]} /></${Field}><button class="btn sm" style=${{
                          alignSelf: 'end',
                        }} disabled=${!adding}
                        onClick=${() =>
                          count.run(b.addable.find((/** @type {any} */ x) => x.id === adding), true)
                            .then(() => setAdding('')).catch(
                              () => {},
                            )}>Add</button></div>
          `
          : null}
      </div>
      <div
        class="card"><h3 data-help="from-last-year">From Last Year</h3>${b.lastYear.map((
          /** @type {any} */ l,
        ) =>
          html`<h4 style=${{ margin: '8px 0 4px' }}>${l.filing}<span class="small dim"
            style=${{ fontWeight: 400 }}> · ${l.filers}${l.joint ? ', joint' : ''}</span></h4>${
            // The filing's own result, the refund or the amount owed (S8.17).
            l.resultKind
              ? html`<div class="list-item"><span class="grow dim">${
                {
                  refund: 'Refund',
                  owed: 'Amount owed',
                  none: 'Nothing due',
                }[/** @type {'refund'} */ (l.resultKind)]
              }</span>${
                l.resultKind === 'none' ? null : html`<${Amt} v=${l.resultAmount} />`
              }</div>`
              : null}${
            CARRIED.filter(([k]) => l.figures[k] != null).flatMap(([k, label]) =>
              // Form 8606 is each filer's own: a joint return's basis, one for each (S8.17).
              (k === 'basis8606'
                ? Object.entries(l.figures[k]).map((
                  [u, v],
                ) => [`${label}, ${l.names[u] || '?'}`, v])
                : [[label, l.figures[k]]]).map(([name, v]) =>
                  html`<div class="list-item"><span class="grow dim">${name}</span><${Amt}
                  v=${v} /></div>`
                )
            )
          }`
        )}${b.lastYear.some((/** @type {any} */ l) => l.joint)
          ? html`<${CarryoverShare} b=${b} done=${done} />`
          : null}${b.lastYear.length
          ? null
          : html`<${Empty}>Nothing carried forward</${Empty}>`}<${BookMagi} b=${b} done=${done} /></div>
    </div>
    <${Dependents} b=${b} done=${done} />
  `;
}

/** How old a dependent is on Dec 31, and what that makes them for the credits. */
const ageLine = (/** @type {any} */ d, /** @type {number} */ year) => {
  if (d.age == null) return 'Age unknown: no birth date';
  const marks = [d.under13 && 'under 13', d.under17 && 'under 17'].filter(Boolean);
  return `Age ${d.age} on Dec 31, ${year}${marks.length ? ': ' + marks.join(' and ') : ''}`;
};

/** What a dependent's line shows: read from it, the dialog leaves them out (S12.18.6.5). */
const DEPENDENT_ROW = ['personId', 'claimedAs', 'months', 'student'];
/** What a filing's pill past its due date means (S12.19.3). */
const OVERDUE_WHY = 'Past its due date: not filed, and no extension is still running.';
/** What a filing's card shows. */
const FILING_ROW = [
  'jurisdiction',
  'place',
  'form',
  'progress',
  'dueDate',
  'extendedDue',
  'filedOn',
  'sentBy',
  'resultKind',
  'resultAmount',
];
/** What a tax document's row shows. */
const DOCUMENT_ROW = ['direction', 'form', 'issuer', 'documentId'];

/** A dependent claimed on another tax book of the year, said so beside them. @param {any} d */
function elsewhere(d) {
  if (!d.claimedElsewhere) return null;
  const why = 'Claimed on another tax book for this year.';
  return html`${' '}<${StatePill} tone="warn" why=${why}>claimed elsewhere</${StatePill}>`;
}

const AND = new Intl.ListFormat('en', { style: 'long', type: 'conjunction' });

/** @param {{ b: any, done: (out: any) => void }} p */
function Dependents({ b, done }) {
  const open = (/** @type {any} */ d) =>
    openDialog(DependentDialog, { b, d, fromRow: !!d }).then(done);
  return html`
    <div
      class="card mt">
      <h3 data-help="dependents">Dependents<span class="spacer"></span><${Action}
        class="btn sm" why=${whyRead(b)} onClick=${() => open(null)}><${Icon} name="plus" /> Add
        Dependent</${Action}></h3>
      ${b.dependents.length
        ? b.dependents.map((/** @type {any} */ d) =>
          html`
            <div
              class="list-item"><div class="grow"><span class="row-name">${d
                .name}</span><div class="row-more">${[
                d.relation && d.relation[0].toUpperCase() + d.relation.slice(1),
                d.claimedAs,
                `${d.months} month${d.months === 1 ? '' : 's'}`,
                d.student && 'student',
              ].filter(Boolean).join(' · ')}${d.agesOut.length
                ? html`<br />${d.agesOut.join('; ')}`
                : null}</div></div><span class="small">${ageLine(d, b.year)}</span>${elsewhere(
                  d,
                )}${b.access.writable || (d.accountIds || []).length
                ? html`<${RowTool} name=${d.name} read=${!b.access
                  .writable} onClick=${() => open(d)} />`
                : null}</div>
          `
        )
        : html`<${Empty}>No dependents</${Empty}>`}
      ${b.dependentsLeftOut.length
        ? html`
          <div class="small dim mt">Left out from last year: ${AND.format(
            b.dependentsLeftOut,
          )}, past a qualifying child's age</div>
        `
        : null}
      ${b.form8615.map((/** @type {any} */ f) =>
        html`
          <div class="mt">
            <${Attention} icon=${html`<${Icon} name="alert" />`}>${f.name}:${' '}
            <${Amt} v=${f.unearned} /> unearned, above <${Amt} v=${f.threshold} /> · Form 8615 may
            apply</${Attention}></div>
        `
      )}
      ${b.claimedElsewhere.map((/** @type {string} */ n) =>
        html`
          <div class="mt">
            <${Attention} tone="info" icon=${html`<${Icon} name="info" />`}>${msg.text(
              'note.claimed-on-another-book',
              { name: n, year: b.year },
            )}</${Attention}></div>
        `
      )}
    </div>
  `;
}

/** A dependent of a book (S8.14.5), with the accounts in their name it counts. */
class DependentRec extends Rec {
  /** @override */
  static prefix = 'TxDep';
  /** @override */
  static fields = FIELDS.DependentRecord;
  /** @override */
  static defaults = { claimedAs: 'qualifying child', months: 12, student: false, accountIds: [] };
}

/** @param {{ close: (v?: any) => void, b: any, d: any, fromRow?: boolean }} p */
function DependentDialog({ close, b, d, fromRow }) {
  /** Read from its row, what the row shows is left out (S12.18.6.5). @param {string} n */
  const onRow = (n) => !b.access.writable && !!fromRow && DEPENDENT_ROW.includes(n);
  useDialogGuide('dialog-dependent');
  const cands = useList(`/tax-books/${b.id}/dependent-candidates`);
  const list = /** @type {any[] | null} */ (cands.data);
  const f = useDraft((draft) => {
    if (d) draft.load(DependentRec, { ...d, bookId: b.id });
    else draft.add(DependentRec, { bookId: b.id, personId: '' });
  }, [d?.id]);
  const rec = /** @type {DependentRec | undefined} */ (f.draft?.records[0]);
  // How they are claimed follows the family tree's suggestion until it is chosen.
  const [picked, setPicked] = useState(!!d);
  const taken = new Set(b.dependents.map((/** @type {any} */ x) => x.personId));
  const choices = (list || []).filter((c) => !taken.has(c.personId) || c.personId === d?.personId);
  /** @param {string} who @param {boolean} student */
  const suggest = (who, student) => {
    const c = choices.find((x) => x.personId === who);
    if (!rec || picked || !c) return;
    rec.set('claimedAs', (student ? c.suggestIfStudent : c.suggest) || 'qualifying child', who);
  };
  const ids = /** @type {string[]} */ (rec?.get('accountIds') || []);
  // Accounts a child's money is kept in: banking, brokerage and crypto, not retirement or loans.
  const theirs = b.accounts.filter((/** @type {any} */ a) =>
    CHILD_TYPES.includes(a.type) || ids.includes(a.id)
  );
  const toggle = (/** @type {string} */ id) => (/** @type {boolean} */ on) =>
    rec?.set('accountIds', on ? [...ids, id] : ids.filter((x) => x !== id));
  return html`
    <${DraftDialog} f=${f} close=${close} what="This dependent" row=${fromRow ? DEPENDENT_ROW : []}
      title=${d ? d.name : 'Add Dependent'}
      done=${() =>
        rec?.removed
          ? 'Dependent removed'
          : d
          ? 'Dependent saved'
          : 'Dependent added'} disabled=${!rec?.get('personId')} read=${whyRead(b) || false}
      extra=${({ save }) =>
        d
          ? html`
            <${Action} class="btn danger" why=${whyRead(b)} disabled=${save.busy}
              onClick=${async () => {
                if (!rec || !f.draft) return;
                const sure = await confirmAction({
                  title: 'Remove This Dependent?',
                });
                if (!sure) return;
                f.draft.remove(rec);
                const r = await save.run().catch(() => null);
                if (r?.status !== 'saved') f.draft.unremove(rec);
              }}>Remove</${Action}><span class="spacer"></span>
          `
          : null}>
      ${rec
        ? html`
          ${onRow('personId') ? null : html`
            <div class="row">
              <${Field} label="Person" id="person" error=${rec.error('personId')}>
                <${Select} value=${rec.get('personId') || ''} onChange=${(
                  /** @type {string} */ x,
                ) => {
                  rec.input('personId', x);
                  suggest(x, rec.get('student'));
                }} options=${[
                  ['', list ? 'Choose…' : 'Loading…'],
                  ...choices.map((c) => [
                    c.personId,
                    c.name + (c.relation ? ` · ${c.relation}` : ''),
                  ]),
                ]} />
                </${Field}>
                <${Field} label="Claimed as" id="claimed-as" error=${rec.error('claimedAs')}>
                  <${Select} value=${rec.get('claimedAs')} onChange=${(/** @type {string} */ x) => {
                    setPicked(true);
                    rec.input('claimedAs', x);
                  }} options=${[
                    ['qualifying child', 'Qualifying child'],
                    ['qualifying relative', 'Qualifying relative'],
                  ]} />
                  </${Field}>
                  </div>
          `}
          <div class="row">
            <${RecField} rec=${rec} name="months" label="Months lived with you" id="months"
              spin=${true} min=${0} max=${12} />
            ${onRow('student') ? null : html`
              <${SwitchRow} label="Full-time student" on=${rec.get('student')} onChange=${(
                /** @type {boolean} */ on,
              ) => {
                rec.set('student', on);
                suggest(rec.get('personId'), on);
              }} />
            `}
          </div>
          ${theirs.length
            ? html`<div class="field" data-help="accounts-in-their-name" id="x-accounts"><label
                >Accounts in their name</label>${
              theirs.map((/** @type {any} */ a) =>
                html`
                  <${SwitchRow} label=${a.name} hint=${a.ownerName}
                    on=${ids.includes(a.id)} onChange=${toggle(a.id)} />
                `
              )
            }</div>`
            : null}
        `
        : null}
    </${DraftDialog}>
  `;
}

/** @param {{ b: any, done: (out: any) => void }} p */
function Filings({ b, done }) {
  const open = (/** @type {any} */ f) =>
    openDialog(FilingDialog, { b, f, fromRow: !!f }).then(done);
  return html`
    <div class="toolbar"><span class="spacer"></span><${Action} class="btn sm"
        why=${whyNotAdd('Filng', b)} onClick=${() => open(null)}><${Icon} name="plus" /> Add
        Filing</${Action}></div>
    ${b.filings.length
      ? b.filings.map((/** @type {any} */ f) =>
        html`
          <div
            class="card mt"><h3>${f.label}<span class=${'pill ' + (TONE[f.progress] ||
              '')}>${PROGRESS.find(([k]) => k === f.progress)?.[1]}</span>${f.overdue
              ? html`<${StatePill} tone="warn" why=${OVERDUE_WHY}>overdue</${StatePill}>`
              : null}<span class="spacer"></span><${RowTool} name=${f.label}
              read=${!b.access.writable} onClick=${() => open(f)} /></h3>
                    <div class="grid g4">
                      <div><div class="small dim">Due</div>${f.extendedDue
                        ? html`${date(f.extendedDue)} <span class="small dim">extended</span>`
                        : f.dueDate
                        ? date(f.dueDate)
                        : '—'}</div>
                      <div><div class="small dim">Filed</div>${f.filedOn
                        ? date(f.filedOn)
                        : '—'}${f.sentBy
                        ? html`${' '}<span class="small dim">· ${f.sentBy}</span>`
                        : null}</div>
                      <div><div class="small dim">Result</div>${f.resultKind === 'refund'
                        ? html`Refund <${Amt} v=${f.resultAmount} />`
                        : f.resultKind === 'owed'
                        ? html`Owed <${Amt} v=${f.resultAmount} />`
                        : f.resultKind === 'none'
                        ? 'Nothing due'
                        : '—'}${f.resultPaid
                        ? html`<div class="small dim">${f.resultPaid}</div>`
                        : null}</div>
                      <div><div class="small dim">Documents</div>${f.documents.length || '—'}</div>
                    </div>
                    ${f.payments.length
                      ? html`<div class="small dim mt">Estimated payments: ${
                        f.payments.map((/** @type {any} */ p, /** @type {number} */ i) =>
                          html`
                            ${i ? ' · ' : ''}Q${p.quarter} <${Amt} v=${p.amount}
                              cents=${false} />
                          `
                        )
                      }</div>`
                      : null}
                  </div>
        `
      )
      : html`<${Empty}>No filings yet</${Empty}>`}
  `;
}

/** Whether a document's row opens it: to change it, or to read what it holds beyond the row. */
const opensDoc = (/** @type {any} */ b, /** @type {any} */ d) =>
  b.access.writable || d.notes || d.accountId || d.filingId;

/**
 * The documents a book expects and those received (S8.16.1), on the grid (S12.20, #932): each
 * with who issues it, why it is expected, and whether it came; a missing one attached from its
 * row. A row is `{ key, form, issuer, why, doc, expected }`: `doc` the one received, if any.
 * @param {any} b @param {(start: any) => void} add @param {(doc: any) => void} open
 */
const documentColumns = (b, add, open) => [
  {
    id: 'document',
    header: 'Document',
    width: 180,
    sortable: true,
    value: (/** @type {any} */ x) => x.form,
    filter: { kind: 'text', value: (/** @type {any} */ x) => x.form },
    cell: (/** @type {any} */ x) => x.form,
  },
  {
    id: 'from',
    header: 'From',
    width: 200,
    sortable: true,
    value: (/** @type {any} */ x) => x.issuer || '',
    filter: { kind: 'text', value: (/** @type {any} */ x) => x.issuer || null },
    cell: (/** @type {any} */ x) => html`<span class="dim">${x.issuer || '—'}</span>`,
  },
  {
    id: 'why',
    header: 'Why Expected',
    width: 240,
    grow: true,
    cell: (/** @type {any} */ x) =>
      html`<span class="small dim">${x.expected ? said(x.why) : 'added'}</span>`,
  },
  {
    id: 'status',
    header: 'Status',
    width: 240,
    sortable: true,
    value: (/** @type {any} */ x) => x.doc ? 1 : 0,
    filter: {
      kind: 'choice',
      value: (/** @type {any} */ x) => x.doc ? 'received' : 'missing',
      choices:
        () => [{ value: 'received', label: 'Received' }, { value: 'missing', label: 'Missing' }],
    },
    cell: (/** @type {any} */ x) =>
      x.doc
        ? html`<span class="pill ok"><${Icon} name="check" /> received</span>${
          x.doc.fileName
            ? html`${' '}<span class="small dim"><${Icon} name="clip" /> ${x.doc.fileName}</span>`
            : null
        }`
        : html`<span class="pill warn">missing</span>`,
  },
  // Attach is a missing document's, shown off once it is received; Edit's place is kept on a
  // row with none to open, so Attach lines up down the column (S12.20.19).
  rowActions(2, (/** @type {any} */ x) => [
    {
      glyph: 'upload',
      tip: 'Attach',
      asks: true,
      help: 'received',
      disabled: !!x.doc || !!whyRead(b),
      why: x.doc ? 'It is received' : whyRead(b) ?? undefined,
      onClick: () => add({ form: x.form, issuer: x.issuer, accountId: x.expected?.accountId }),
    },
    x.doc && opensDoc(b, x.doc) ? editTool(x.form, !b.access.writable, () => open(x.doc)) : null,
  ]),
];

/**
 * The documents filed with a return (S8.16.2), on the grid (S12.20): each one's form, the filing
 * it went with, whom it is from, its notes and its file; its ✎ (👁 to one who reads the book)
 * where there is more to it than its row.
 * @param {any} b @param {(doc: any) => void} open
 */
const filedColumns = (b, open) => [
  {
    id: 'document',
    header: 'Document',
    width: 180,
    value: (/** @type {any} */ d) => d.form,
    filter: { kind: 'text', value: (/** @type {any} */ d) => d.form },
    cell: (/** @type {any} */ d) => d.form,
  },
  {
    id: 'filing',
    header: 'Filing',
    width: 200,
    value: (/** @type {any} */ d) => d.filing,
    filter: {
      kind: 'choice',
      value: (/** @type {any} */ d) => d.filing,
      choices: () => choicesOf(b.filings, (/** @type {any} */ f) => f.label),
    },
    cell: (/** @type {any} */ d) => html`<span class="dim">${d.filing}</span>`,
  },
  {
    id: 'from',
    header: 'From',
    width: 180,
    value: (/** @type {any} */ d) => d.issuer || '',
    filter: { kind: 'text', value: (/** @type {any} */ d) => d.issuer || null },
    cell: (/** @type {any} */ d) => html`<span class="dim">${d.issuer || '—'}</span>`,
  },
  {
    id: 'notes',
    header: 'Notes',
    grow: true,
    filter: { kind: 'text', value: (/** @type {any} */ d) => d.notes || null },
    cell: (/** @type {any} */ d) => html`<span class="small dim">${d.notes || ''}</span>`,
  },
  {
    id: 'file',
    header: 'File',
    width: 200,
    value: (/** @type {any} */ d) => d.fileName || '',
    cell: (/** @type {any} */ d) =>
      d.fileName ? html`<span class="small dim"><${Icon} name="clip" /> ${d.fileName}</span>` : '',
  },
  rowActions(
    1,
    (/** @type {any} */ d) =>
      b.access.writable || d.notes || d.accountId
        ? [editTool(d.form, !b.access.writable, () => open(d))]
        : [],
  ),
];

/** @param {{ b: any, done: (out: any) => void }} p */
function Documents({ b, done }) {
  const add = (/** @type {any} */ start) => openDialog(TaxDocumentDialog, { b, start }).then(done);
  // A document kept opens to change or remove it.
  const open = (/** @type {any} */ doc) =>
    openDialog(TaxDocumentDialog, { b, doc, fromRow: true }).then(done);
  const filed = b.filings.flatMap((/** @type {any} */ f) =>
    f.documents.map((/** @type {any} */ d) => ({ ...d, filing: f.label }))
  );
  return html`
    <div
      class="toolbar"><h3 style=${{ margin: 0 }}>Received</h3><span class="spacer"></span><${Action}
        class="btn sm" why=${whyRead(b)} onClick=${() => add(null)}><${Icon} name="plus" /> Add
        Document</${Action}></div>
    <div class="card" style=${{ padding: '4px 8px' }}>
      <${ListGrid} label="Documents received and expected" name="tax-documents"
        rows=${[
          ...b.expected.map((/** @type {any} */ e, /** @type {number} */ i) => ({
            key: e.document?.id ?? `expected:${i}`,
            form: e.form,
            issuer: e.issuer,
            why: e.why,
            doc: e.document,
            expected: e,
          })),
          ...b.received.map((/** @type {any} */ d) => ({
            key: d.id,
            form: d.form,
            issuer: d.issuer,
            why: null,
            doc: d,
            expected: null,
          })),
        ]} columns=${documentColumns(b, add, open)} rowKey=${(/** @type {any} */ x) => x.key} />
    </div>
    <div
      class="toolbar mt"><h3 style=${{
        margin: 0,
      }}>Filed</h3><span class="spacer"></span><${Action} class="btn sm"
        why=${whyNotAdd('TxDoc', b) || (b.filings.length ? null : 'Add a filing first')}
        onClick=${() =>
          add({
            direction: 'filed',
            filingId: b.filings[0].id,
          })}><${Icon} name="plus" /> Add Filed Document</${Action}></div>
    <div class="card" style=${{ padding: '4px 8px' }}>
      <${ListGrid} label="Documents filed" name="tax-documents-filed" rows=${filed}
        columns=${filedColumns(b, open)} rowKey=${(/** @type {any} */ d) => d.id}
        empty="No filed documents yet" />
    </div>
  `;
}

/**
 * A filer's share of last year's joint return's capital-loss carryover, filing separately now
 * (S8.17, S8.18): theirs to split; the Summary counts it once typed.
 * @param {{ b: any, done: () => void }} p
 */
function CarryoverShare({ b, done }) {
  const f = useDraft((draft) => {
    draft.load(BookRec, {
      id: b.id,
      version: b.version,
      year: b.year,
      filers: b.filers.map((/** @type {any} */ x) => x.id),
      fromLastYear: b.fromLastYear,
      bitcoinFees: b.bitcoinFees,
      carryoverShareShort: b.carryoverShareShort,
      carryoverShareLong: b.carryoverShareLong,
      magi: b.magi,
    });
    return Promise.resolve();
  }, [b.id, b.version]);
  const rec = /** @type {BookRec | undefined} */ (f.draft?.records[0]);
  return html`
    <h4 style=${{ margin: '12px 0 4px' }} data-help="carryover-share">Your Share of the Joint
      Carryover</h4>
    <${DraftForm} f=${f} what="Your share" saved=${() => {
      toast('Saved');
      done();
    }}>
      ${rec
        ? html`
          <div class="row">
            <${RecField} rec=${rec} name="carryoverShareShort" label="Short-term share"
              id="share-short" />
            <${RecField} rec=${rec} name="carryoverShareLong" label="Long-term share"
              id="share-long" />
          </div>
        `
        : null}
    </${DraftForm}>
  `;
}

/**
 * This year's return's modified AGI, typed from it (S8.6): the Retirement panel reads each Roth
 * IRA contribution against the year's phase-out by it. None until typed.
 * @param {{ b: any, done: () => void }} p
 */
function BookMagi({ b, done }) {
  const f = useDraft((draft) => {
    draft.load(BookRec, {
      id: b.id,
      version: b.version,
      year: b.year,
      filers: b.filers.map((/** @type {any} */ x) => x.id),
      fromLastYear: b.fromLastYear,
      bitcoinFees: b.bitcoinFees,
      carryoverShareShort: b.carryoverShareShort,
      carryoverShareLong: b.carryoverShareLong,
      magi: b.magi,
    });
    return Promise.resolve();
  }, [b.id, b.version]);
  const rec = /** @type {BookRec | undefined} */ (f.draft?.records[0]);
  return html`
    <h4 style=${{ margin: '12px 0 4px' }} data-help="magi">This Year's MAGI</h4>
    <${DraftForm} f=${f} what="The MAGI" read=${whyRead(b)} saved=${() => {
      toast('Saved');
      done();
    }}>
      ${rec ? html`<${RecField} rec=${rec} name="magi" label="Modified AGI" id="magi" />` : null}
    </${DraftForm}>
  `;
}

/** A tax book (S8.14), as New tax book's draft makes it. */
class BookRec extends Rec {
  /** @override */
  static prefix = 'TaxBk';
  /** @override */
  static fields = FIELDS.BookRecord;
}

/** @param {{ close: (v?: any) => void, rows: any[] }} p */
function NewBook({ close, rows }) {
  const fmt = useFormats();
  useDialogGuide('dialog-tax-book');
  const me = useApi('/profile');
  const p = /** @type {any} */ (me.data);
  const year = fmt.thisYear();
  const f = useDraft(async (draft) => {
    const who = await api.get('/profile');
    draft.add(BookRec, {
      year: year - 1,
      filers: [who.id],
      fromLastYear: true,
      bitcoinFees: 'sale',
    });
  }, []);
  const rec = /** @type {BookRec | undefined} */ (f.draft?.records[0]);
  const spouse = p?.spouse || null;
  const joint = !!spouse && (rec?.get('filers') || []).includes(spouse.id);
  const has = rows.some((r) => r.year === (rec?.get('year') ?? 0) - 1);
  return html`
    <${DraftDialog} f=${f} title="New Tax Book" close=${close} what="This tax book"
      saved=${(/** @type {any} */ o) => {
        const out = o.saved[0].record;
        toast(
          out.dependentsLeftOut.length
            ? `Tax book made. Left out, past a qualifying child's age: ${
              out.dependentsLeftOut.join(', ')
            }`
            : 'Tax book made',
        );
        close(out);
      }}>
      ${rec && p
        ? html`
          <${RecField} rec=${rec} name="year" label="Year"
            options=${[year, year - 1, year - 2].map((y) => [String(y), String(y)])} />
          <${SwitchRow} label="Filing jointly" hint=${spouse ? `With ${spouse.displayName}` : null}
            why=${spouse ? null : 'Add your spouse among your relationships in Profile first'}
            on=${joint} onChange=${(/** @type {boolean} */ on) =>
              rec.set('filers', on ? [p.id, spouse.id] : [p.id])} />
          <${RecField} rec=${rec} name="fromLastYear" label="Start from last year"
            why=${has ? null : 'No book for the year before'} />
          <${RecField} rec=${rec} name="bitcoinFees" label="Bitcoin network fees"
            id="bitcoin-fees" options=${[
              ['sale', 'A sale, in Form 8949'],
              ['not-taxed', 'Not taxed, as my preparer reads them'],
            ]} />
        `
        : null}
    </${DraftDialog}>
  `;
}

/** A filing (S8.15), as its dialog's draft edits it. */
class FilingRec extends Rec {
  /** @override */
  static prefix = 'Filng';
  /** @override */
  static fields = FIELDS.FilingRecord;
  /** @override */
  static defaults = {
    jurisdiction: 'federal',
    place: null,
    form: 'Form 1040',
    amendsId: null,
    filingStatus: null,
    preparedBy: null,
    sentBy: 'e-file',
    progress: 'not started',
    dueDate: null,
    extensionFiledOn: null,
    extendedDue: null,
    filedOn: null,
    confirmation: null,
    resultKind: null,
    resultAmount: null,
    resultTransactionId: null,
    carried: {},
  };
  /** @override */
  static rules = {
    // A federal return has no place of its own; only a refund or an amount owed has an
    // amount and the transaction it was paid or received in (S8.15). The save refuses what
    // the choice leaves behind (R3.11).
    place: { when: (/** @type {FilingRec} */ r) => r.get('jurisdiction') !== 'federal' },
    resultAmount: { when: hasResult },
    resultTransactionId: { when: hasResult },
  };
}

/** Whether a filing's result is a refund or an amount owed, which have an amount (S8.15). */
function hasResult(/** @type {FilingRec} */ r) {
  return ['refund', 'owed'].includes(r.get('resultKind'));
}

/** An estimated payment of a filing, matched to its transaction. */
class PaymentRec extends Rec {
  /** @override */
  static prefix = 'EstPy';
  /** @override */
  static fields = FIELDS.PaymentRecord;
  /** @override */
  static defaults = { dueDate: null, amount: null, paidOn: null, transactionId: null };
  /** @override */
  static ownedBy = ['filingId'];
}

/** A carried figure typed: an amount in cents, or nothing. @param {string} t */
const carriedAmount = (t) => {
  if (!t.trim()) return { value: null };
  const r = TYPES.money.parse(t, { type: 'money' });
  return 'error' in r ? r : { value: Dec.of(r.value).round(2) };
};

/**
 * A filer's Form 8606 basis, carried: each files their own, so a joint return carries one for
 * each filer (S8.17), kept by their user id.
 * @param {{ rec: any, who: { id: string, name: string }, label: string }} p
 */
function BasisField({ rec, who, label }) {
  const key = 'carried-basis8606-' + who.id;
  const bases = rec.get('carried')?.basis8606 || {};
  return html`
    <${Field} label=${label} help="carried-forward" id=${key}
      error=${rec.error(key) || rec.error('carried.basis8606')}>
      <${TypedInput} kind="money" value=${rec.typed(key) ??
        (bases[who.id] == null ? '' : String(bases[who.id]))}
        onInput=${(/** @type {string} */ x) =>
          rec.inputAs(key, x, (/** @type {string} */ t) => {
            const r = carriedAmount(t);
            if ('error' in r) return r;
            const carried = rec.get('carried') || {};
            const next = { ...(carried.basis8606 || {}), [who.id]: r.value };
            if (r.value == null) delete next[who.id];
            const basis8606 = Object.keys(next).length ? next : null;
            return { value: { carried: { ...carried, basis8606 } } };
          })} />
      </${Field}>
  `;
}

/** @param {{ close: (v?: any) => void, b: any, f: any, fromRow?: boolean }} p */
function FilingDialog({ close, b, f: filing, fromRow }) {
  /** Read from its card, what the card shows is left out (S12.18.6.5). @param {string} n */
  const onRow = (n) => !b.access.writable && !!fromRow && FILING_ROW.includes(n);
  useDialogGuide('dialog-filing');
  const meta = useApi('/tax-forms');
  // Every transaction, read a block at a time as the picker scrolls (S12.18.16.5).
  const txnList = useResult('/transactions', { sort: '-date' }, ['transactions']);
  const f = useDraft(async (draft) => {
    if (!filing) {
      draft.add(FilingRec, {
        bookId: b.id,
        filingStatus: b.filers.length > 1 ? 'Married filing jointly' : null,
      });
      return;
    }
    const book = await api.get(`/tax-books/${b.id}`);
    const x = book.filings.find((/** @type {any} */ y) => y.id === filing.id);
    draft.load(FilingRec, { ...x, bookId: b.id });
    for (const p of x.payments) draft.load(PaymentRec, { ...p, filingId: x.id });
  }, [filing?.id]);
  const draft = f.draft;
  const rec = /** @type {FilingRec | undefined} */ (
    draft?.records.find((r) => r instanceof FilingRec)
  );
  const payments = /** @type {PaymentRec[]} */ (
    (draft?.records || []).filter((r) => r instanceof PaymentRec && !r.removed)
  );
  const can = b.access.writable;
  const statuses = /** @type {any} */ (meta.data)?.statuses || [];
  // A transaction to match the result or a payment to (S8.15.4, S8.15.5), from every one: its
  // payee first, as type down finds it (S12.18.16.3), its amount blurred in privacy mode.
  const named = (/** @type {any} */ t) =>
    `${t.payee || t.kind} · ${t.accountName || ''} · ${date(t.date)}`;
  const txnServer = useMemo(() => ({
    source: txnList.source,
    optionOf: (/** @type {any} */ t) => ({
      value: t.id,
      label: `${named(t)} ${t.amount}`,
      draw: html`${named(t)} <span class="pick-amount"><${Amt} v=${t.amount} /></span>`,
    }),
    find: (/** @type {string} */ prefix, /** @type {number} */ after) =>
      api.get('/transactions/find', {
        sort: '-date',
        prefix,
        after,
        cursorToken: txnList.source.token ?? undefined,
      }).then((/** @type {any} */ r) => r.at),
    words: (/** @type {string} */ id) =>
      api.get(`/transactions/${id}`).then((/** @type {any} */ t) => named(t)),
  }), [txnList.source]);
  const txnOptions = (/** @type {string} */ none) => [['', none]];
  const where = rec?.get('jurisdiction');
  const carried = rec?.get('carried') || {};
  return html`
    <${DraftDialog} f=${f} wide close=${close} what="This filing" row=${fromRow ? FILING_ROW : []}
      title=${filing ? `${filing.label} · ${b.year}` : 'Add Filing'}
      done=${() => rec?.removed ? 'Filing deleted' : 'Filing saved'} saveWhy=${whyRead(b)}
      read=${!can}
      extra=${({ save }) =>
        filing
          ? html`
            <${Action} class="btn danger" why=${whyRead(b)} disabled=${save.busy}
              onClick=${async () => {
                if (!rec || !draft) return;
                if (!(await confirmAction({ title: 'Delete This Filing?' }))) return;
                draft.remove(rec);
                const r = await save.run().catch(() => null);
                if (r?.status !== 'asks' && r?.status !== 'saved') draft.unremove(rec);
              }}>Delete</${Action}><span class="spacer"></span>
          `
          : null}>
      ${rec
        ? html`
          <div class="row">
            <${RecField} rec=${rec} name="jurisdiction" label="Jurisdiction" options=${[
              ['federal', 'Federal'],
              ['state', 'A state'],
              ['local', 'A locality'],
            ]} />
            <${RecField} rec=${rec} name="place" id="place"
              label=${where === 'state' ? 'State' : 'Locality'} />
            <${RecField} rec=${rec} name="form" label="Form" />
            <${RecField} rec=${rec} name="amendsId" label="Amends" id="amends" options=${[
              ['', 'Nothing: an original return'],
              ...b.filings.filter((/** @type {any} */ x) => x.id !== filing?.id).map((
                /** @type {any} */ x,
              ) => [x.id, x.label]),
            ]} />
          </div>
          <div class="row">
            <${RecField} rec=${rec} name="filingStatus" label="Filing status"
              id="filing-status" options=${[
                ['', 'Not chosen yet'],
                ...statuses.map((/** @type {string} */ x) => [x, x]),
              ]} />
            <${RecField} rec=${rec} name="preparedBy" label="Prepared by" id="prepared-by" />
            <${RecField} rec=${rec} name="sentBy" label="Sent by" id="sent-by" options=${[
              ['e-file', 'E-file'],
              ['paper', 'Paper'],
            ]} />
          </div>
          ${onRow('progress')
            ? null
            : html`<div class="field" data-help="progress" id="x-progress"><label>Progress</label>
            <${Seg} label="Progress" value=${rec.get('progress')} onChange=${(
              /** @type {string} */ v,
            ) => rec.set('progress', v)} options=${PROGRESS} />
            ${
              rec.error('progress') ? html`<${Refusal} error=${rec.error('progress')} />` : null
            }</div>`}
          <div class="row">
            <${RecField} rec=${rec} name="dueDate" label="Due date" id="due-date" type="date"
              reset=${where === 'federal' && !rec.get('amendsId') && b.federalDue
                ? { value: b.federalDue, label: date(b.federalDue) }
                : undefined} />
            <${RecField} rec=${rec} name="extensionFiledOn" label="Extension filed"
              id="extension-filed-on" type="date" />
            <${RecField} rec=${rec} name="extendedDue" label="Extended to" id="extended-due"
              type="date" reset=${where === 'federal' && b.federalExtendedDue
                ? { value: b.federalExtendedDue, label: date(b.federalExtendedDue) }
                : undefined} />
            <${RecField} rec=${rec} name="filedOn" label="Date filed" id="filed-on"
              type="date" />
          </div>
          <${RecField} rec=${rec} name="confirmation" label="Confirmation number"
            id="confirmation" />
          <div class="row">
            <${RecField} rec=${rec} name="resultKind" label="Result" id="result-kind"
              options=${[
                ['', 'Not known yet'],
                ['refund', 'Refund'],
                ['owed', 'Amount owed'],
                ['none', 'Nothing due'],
              ]} />
            ${rec.applies('resultAmount')
              ? html`
                <${RecField} rec=${rec} name="resultAmount" label="Amount" id="result-amount" />
                <${RecField} rec=${rec} name="resultTransactionId" label="Paid or received in"
                  id="result-transaction" options=${txnOptions('Not yet')} server=${txnServer} />
              `
              : null}
          </div>
          <div class="toolbar"><b class="small" data-help="estimated-payments">Estimated
              payments</b><span class="spacer"></span><${Action} class="btn sm"
              why=${whyRead(b)} onClick=${() =>
                draft?.add(PaymentRec, {
                  filingId: rec.id,
                  quarter: Math.min(4, payments.length + 1),
                })}><${Icon} name="plus" /> Add Payment</${Action}></div>
          ${payments.map((p, i) =>
            html`
              <div class="row" key=${p.key}>
                <${Field} label="Quarter" help="estimated-payments" id=${'quarter-' + i}>
                  <${RecField} rec=${p} name="quarter" bare label="Quarter"
                    options=${['1', '2', '3', '4']} />
                  </${Field}>
                  <${Field} label="Due" help="estimated-payments" id=${'pay-due-' + i}>
                    <${RecField} rec=${p} name="dueDate" bare label="Due" type="date" />
                    </${Field}>
                    <${Field} label="Amount" help="estimated-payments" id=${'pay-amount-' + i}
                      error=${p.error('amount')}>
                      <${RecField} rec=${p} name="amount" bare label="Amount" />
                      </${Field}>
                      <${Field} label="Paid on" help="estimated-payments" id=${'pay-on-' + i}>
                        <${RecField} rec=${p} name="paidOn" bare label="Paid on" type="date" />
                        </${Field}>
                        <${Field} label="Paid in" help="estimated-payments" id=${'pay-txn-' + i}>
                          <${RecField} rec=${p} name="transactionId" bare label="Paid in"
                            options=${txnOptions('Not matched yet')} server=${txnServer} />
                          </${Field}>
                          <${Action} class="icon-btn" aria-label="Remove the payment"
                            why=${whyRead(b)} onClick=${() => draft?.remove(p)}>
                            <${Icon}
                              name="x" />
                            </${Action}>
                            </div>
            `
          )}
          <h4 style=${{ margin: '10px 0 2px' }} data-help="carried-forward">Carried Forward to
            Next Year</h4>
          <div class="row" style=${{ flexWrap: 'wrap' }}>${CARRIED.map(([k, label]) =>
            k === 'basis8606'
              ? b.filers.map((/** @type {any} */ who) =>
                html`<${BasisField} rec=${rec} who=${who} label=${
                  b.filers.length > 1 ? `${label}, ${who.name}` : label
                } />`
              )
              : html`
                <${Field} label=${label} help="carried-forward" id=${'carried-' + k}
                  error=${rec.error('carried-' + k)}>
                  <${TypedInput} kind="money" value=${rec.typed('carried-' + k) ??
                    (carried[k] == null ? '' : String(carried[k]))}
                    onInput=${(/** @type {string} */ x) =>
                      rec.inputAs('carried-' + k, x, (t) => {
                        const r = carriedAmount(t);
                        return 'error' in r
                          ? r
                          : { value: { carried: { ...rec.get('carried'), [k]: r.value } } };
                      })} />
                  </${Field}>
              `
          )}</div>
        `
        : null}
    </${DraftDialog}>
  `;
}

/** A tax document (S8.16), received or filed, with its file. */
class TaxDocumentRec extends Rec {
  /** @override */
  static prefix = 'TxDoc';
  /** @override */
  static fields = FIELDS.TaxDocumentRecord;
  /** @override */
  static defaults = {
    direction: 'received',
    issuer: null,
    accountId: null,
    filingId: null,
    documentId: null,
    notes: null,
  };
  /** @override */
  static rules = {
    // A filed document belongs to a filing; every document may name its account (S8.16).
    filingId: { when: (/** @type {TaxDocumentRec} */ r) => r.get('direction') === 'filed' },
  };
}

/**
 * A tax document kept, or one to keep: `doc` opens a kept one to change its form, issuer,
 * account, notes or file, or to remove it; `start` fills a new one.
 * @param {{ close: (v?: any) => void, b: any, start?: any, doc?: any, fromRow?: boolean }} p
 */
function TaxDocumentDialog({ close, b, start, doc, fromRow }) {
  /** Read from its row, what the row shows is left out (S12.18.6.5). @param {string} n */
  const onRow = (n) => !b.access.writable && !!fromRow && DOCUMENT_ROW.includes(n);
  useDialogGuide('dialog-tax-document');
  const meta = useApi('/tax-forms');
  const forms = /** @type {any} */ (meta.data) || { received: [], filed: [] };
  const f = useDraft((draft) => {
    if (doc) {
      draft.load(TaxDocumentRec, { ...doc, bookId: b.id });
      return;
    }
    const filed = start?.direction === 'filed';
    draft.add(TaxDocumentRec, {
      bookId: b.id,
      direction: start?.direction || 'received',
      form: start?.form || (filed ? 'Return as filed' : 'W-2'),
      issuer: start?.issuer || null,
      accountId: start?.accountId || null,
      filingId: start?.filingId || null,
    });
  }, [doc?.id]);
  const rec = /** @type {TaxDocumentRec | undefined} */ (f.draft?.records[0]);
  const [file, setFile] = useState(
    /** @type {any} */ (doc?.fileName ? { name: doc.fileName } : null),
  );
  const filed = rec?.get('direction') === 'filed';
  return html`
    <${DraftDialog} f=${f} close=${close} what="This document" row=${fromRow ? DOCUMENT_ROW : []}
      title=${doc ? doc.form : filed ? 'Add Filed Document' : 'Add Tax Document'}
      done=${() => rec?.removed ? 'Document removed' : doc ? 'Document saved' : 'Document kept'}
      read=${whyRead(b) || false}
      extra=${({ save }) =>
        doc
          ? html`
            <${Action} class="btn danger" why=${whyRead(b)} disabled=${save.busy}
              onClick=${async () => {
                if (!rec || !f.draft) return;
                const sure = await confirmAction({
                  title: 'Remove This Document?',
                });
                if (!sure) return;
                f.draft.remove(rec);
                const r = await save.run().catch(() => null);
                if (r?.status !== 'saved') f.draft.unremove(rec);
              }}>Remove</${Action}><span class="spacer"></span>
          `
          : null}>
      ${rec
        ? html`
          ${onRow('direction')
            ? null
            : html`<div class="field" data-help="direction" id="x-direction"><label>Kind</label>
            <${Seg} label="Kind" value=${rec.get('direction')} onChange=${(
              /** @type {string} */ x,
            ) => {
              rec.set('direction', x);
              rec.set('form', x === 'filed' ? 'Return as filed' : 'W-2', 'direction');
            }} options=${[['received', 'Received'], ['filed', 'Filed']]} /></div>`}
          <div class="row">
            <${RecField} rec=${rec} name="form" label="Document" id="form"
              options=${filed ? forms.filed : forms.received} />
            <${RecField} rec=${rec} name="issuer" label="Issued by" id="issuer" />
          </div>
          <${RecField} rec=${rec} name="filingId" label="Filing" id="filing" options=${[
            ['', 'Choose…'],
            ...b.filings.map((/** @type {any} */ x) => [x.id, x.label]),
          ]} />
          <${RecField} rec=${rec} name="accountId" label="Account" id="account" options=${[
            ['', 'None'],
            ...b.accounts.map((/** @type {any} */ a) => [a.id, a.name]),
          ]} />
          <${Field} label="File" id="file" error=${rec.error('documentId')}
            hint=${file ? file.name : null}>
            ${b.access.writable
              ? html`<input class="in" type="file" accept=${ACCEPT} onChange=${async (
                /** @type {any} */ ev,
              ) => {
                const picked = ev.currentTarget.files[0];
                if (!picked) return;
                // Uploaded at once, as a document of its own (S12.15.7); kept with it on Save.
                const made = (await uploadAll([picked], { kind: 'tax-form' }))[0];
                if (made) {
                  setFile({ name: made.fileName || picked.name });
                  rec.set('documentId', made.id);
                }
              }} />`
              : onRow('documentId')
              ? null
              : html`<${ReadValue} text=${doc?.fileName || '—'} />`}</${Field}>
          <${RecField} rec=${rec} name="notes" label="Notes" rows=${2} />
        `
        : null}
    </${DraftDialog}>
  `;
}
