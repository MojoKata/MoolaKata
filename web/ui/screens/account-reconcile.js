// An account's Reconcile tab (requirements S1.11, S12.2.2): what its imports cover, the
// balances the institution reported against the ledger's, a mismatch's suspects, a brokerage
// statement's checks, and the dialogs that type a balance, accept an adjustment and tick off a
// statement. Loaded when the tab is first opened (S17.3.4), its dialogs with it.
import { useState } from 'preact/hooks';
import { useLocation } from 'preact-iso';
import { html } from '../app/html.js';
import { api } from '../api/client.js';
import { FIELDS } from '../api/fields.js';
import { useApi, useSubmit } from '../app/hooks.js';
import { Record as Rec, whyNotAdd, whyRead } from '../app/draft.js';
import { date, symbol } from '../kit/format.js';
import { useFormats } from '../kit/formats.js';
import { useDialogGuide } from '../components/help.js';
import { Amt } from '../kit/amount.js';
import { Empty, Failed, Loading } from '../kit/bits.js';
import { Icon } from '../kit/icon.js';
import { RowActions } from '../kit/list-actions.js';
import { Dialog, openDialog } from '../kit/dialog.js';
import { errAt, Field, FormError, Switch, TypedInput } from '../kit/fields.js';
import { asNumber, ListGrid } from '../components/listgrid.js';
import { toast } from '../kit/toast.js';
import { Dec, dec } from '../kit/dec.js';
import { Action, Attention, StatePill } from '../kit/state.js';
import { DraftDialog, RecField, saveNow, useDraft } from '../components/draft-form.js';
import { Txn } from '../components/txn-record.js';
import { AnchorRec } from '../components/loan.js';
import { ImportDialog, TransactionDialog } from './account-dialogs.js';
import * as msg from '../kit/words.js';

/** Where a reported balance came from (S1.11.2), in words. */
const CHECK_FROM = /** @type {Record<string, string>} */ ({
  ofx: 'OFX file',
  'running-balance': 'CSV balance column',
  statement: 'Statement',
  typed: 'Typed',
});
const checkFrom = (/** @type {any} */ k) => CHECK_FROM[k.source] || k.source;
const checkKey = (/** @type {any} */ k) => `${k.date}|${k.source}|${k.ref ?? ''}|${k.reported}`;

/**
 * The balances the institution reported against MoolaKata's (S1.11.2, S1.11.3), on the grid (S12.20,
 * #932): each one's day, where it came from, both balances, and whether they match.
 */
const CHECK_COLUMNS = [
  {
    id: 'date',
    header: 'Date',
    width: 130,
    sortable: true,
    value: (/** @type {any} */ k) => k.date,
    filter: { kind: 'date', value: (/** @type {any} */ k) => k.date },
    cell: (/** @type {any} */ k) => date(k.date),
  },
  {
    id: 'from',
    header: 'From',
    width: 180,
    grow: true,
    sortable: true,
    value: checkFrom,
    filter: {
      kind: 'choice',
      value: checkFrom,
      choices: () => Object.values(CHECK_FROM).map((x) => ({ value: x, label: x })),
    },
    cell: (/** @type {any} */ k) => html`<span class="small dim">${checkFrom(k)}</span>`,
  },
  {
    id: 'reported',
    header: 'Institution',
    width: 140,
    num: true,
    sortable: true,
    value: (/** @type {any} */ k) => asNumber(k.reported),
    filter: { kind: 'amount', value: (/** @type {any} */ k) => k.reported },
    cell: (/** @type {any} */ k) => html`<${Amt} v=${k.reported} />`,
  },
  {
    id: 'computed',
    header: 'Ledger',
    width: 140,
    num: true,
    sortable: true,
    value: (/** @type {any} */ k) => asNumber(k.computed),
    filter: { kind: 'amount', value: (/** @type {any} */ k) => k.computed },
    cell: (/** @type {any} */ k) => html`<${Amt} v=${k.computed} />`,
  },
  {
    id: 'check',
    header: 'Check',
    width: 180,
    sortable: true,
    value: (/** @type {any} */ k) => asNumber(k.difference),
    filter: {
      kind: 'choice',
      value: (/** @type {any} */ k) => (k.ok ? 'matches' : 'difference'),
      choices: () => [
        { value: 'matches', label: 'Matches' },
        { value: 'difference', label: 'Difference' },
      ],
    },
    cell: (/** @type {any} */ k) =>
      k.ok
        ? html`<span class="pill ok"><${Icon} name="check" /> matches</span>`
        : html`<span class="pill warn"><${Amt} v=${k.difference} signed /> difference</span>`,
  },
];

/** @param {{ a: any, all: any[], reload: () => void }} p */
export function Reconcile({ a, all, reload }) {
  const res = useApi(`/accounts/${a.id}/reconcile`, {}, ['import']);
  const v = /** @type {any} */ (res.data);
  if (res.error) return html`<${Failed} error=${res.error} />`;
  if (!v) return html`<${Loading} />`;
  const again = () => {
    res.reload();
    reload();
  };
  const last = v.checks[v.checks.length - 1];
  const bad = last && !last.ok ? last : null;
  const span = v.periods.length ? [v.periods[0].start, v.periods[v.periods.length - 1].end] : null;
  const days = (/** @type {string} */ x, /** @type {string} */ y) =>
    (Date.parse(y) - Date.parse(x)) / 864e5 + 1;
  const segs = [];
  if (span) {
    for (let i = 0; i < v.periods.length; i++) {
      const p = v.periods[i];
      segs.push({ ok: true, from: p.start, to: p.end });
      const g = v.gaps[i];
      if (g) segs.push({ ok: false, from: g[0], to: g[1] });
    }
  }
  return html`
    <div
      class="card"><h3>Coverage<span class="spacer"></span><span class="small dim" style=${{
        fontWeight: 400,
      }}>${span
        ? `what imports cover, ${date(span[0])} to ${date(span[1])}`
        : 'no imports yet'}</span></h3>
      ${segs.length
        ? html`<div class="coverage" role="img" aria-label=${
          msg.text('label.coverage', { from: span?.[0], to: span?.[1], gaps: v.gaps.length })
        }>${
          segs.map((s) =>
            html`
              <div class=${s.ok ? 'seg-ok' : 'seg-gap'} style=${{
                flex: String(days(s.from, s.to)),
              }}
                data-tip=${msg.text('label.coverage-segment', {
                  covered: s.ok ? 'yes' : 'no',
                  from: s.from,
                  to: s.to,
                })}></div>
            `
          )
        }</div>`
        : null}
      ${v.gaps.map((/** @type {string[]} */ g) =>
        html`
          <div class="list-item mt">
            <${Icon} name="alert" />
            <div
              class="grow small"><span class="row-name">Gap</span>: ${msg.text(
                'note.nothing-imported-between',
                { from: g[0], to: g[1] },
              )}</div>
            <${RowActions} actions=${[
              {
                glyph: 'upload',
                tip: 'Import File',
                asks: true,
                why: whyNotAdd('Txn', a),
                onClick: () =>
                  openDialog(ImportDialog, { accounts: all, accountId: a.id }).then(again),
              },
            ]} />
          </div>
        `
      )}
      ${v.overlaps.map((/** @type {string[]} */ o) =>
        html`
          <div class="list-item">
            <${Icon} name="info" />
            <div
              class="grow small"><span class="row-name">Overlap</span>: ${msg.text(
                'note.imports-overlap',
                { from: o[0], to: o[1] },
              )}</div>
          </div>
        `
      )}
      ${segs.length && !v.gaps.length && !v.overlaps.length
        ? html`<${Empty}>No gaps or overlaps</${Empty}>`
        : null}
    </div>
    ${v.needsAnchor
      ? html`
        <div class="mt">
          <${Attention} icon=${html`<${Icon} name="info" />`} actions=${html`
            <${Action} class="btn sm" why=${whyNotAdd('Txn', a)} onClick=${() =>
              openDialog(ImportDialog, { accounts: all, accountId: a.id }).then(
                again,
              )}>Import</${Action}>
            <${Action} class="btn sm" why=${whyNotAdd('Anchr', a)} onClick=${() =>
              openDialog(TypeBalance, { a }).then((x) => x && again())}>Type Today's
              Balance</${Action}>
          `}>Statement overdue</${Attention}></div>
      `
      : null}
    <div class="card mt">
      <h3>Balance Checks<span class="spacer"></span>
      <${Action} class="btn sm" why=${whyNotAdd('Anchr', a)} onClick=${() =>
        openDialog(TypeBalance, { a }).then((x) => x && again())}>Type Today's Balance</${Action}>
      <${Action} class="btn sm" why=${whyNotAdd('Anchr', a)} onClick=${() =>
        openDialog(TickOff, { a }).then((x) => x && again())}>Tick Off against Statement</${Action}>
    </h3>
      <${ListGrid} label="Balances the institution reported, and the ledger's" name="balance-checks"
        rows=${v.checks.slice(-12).reverse()} rowKey=${checkKey} columns=${CHECK_COLUMNS}
        sort=${[{ id: 'date', desc: true }]} empty="No balance from the institution yet" />
      ${v.openingStandIn
        ? html`
          <div class="mt">
            <${StatePill}
              why="The opening balance, worked out from the earliest balance the institution reported, stands in for history before the first import."
            >stand-in</${StatePill}></div>
        `
        : null}
    </div>
    ${bad ? html`<${Mismatch} a=${a} check=${bad} all=${all} again=${again} />` : null}
    <${StatementChecks} v=${v} />
    ${v.reconciliations.length
      ? html`<div class="card mt"><h3>Statements Ticked Off</h3>${
        v.reconciliations.map((/** @type {any} */ r) =>
          html`
            <div
              class="list-item"><div class="grow">${date(
                r.statementDate,
              )}<div class="small dim">statement <${Amt} v=${r.statementBalance} /></div></div>
                    ${r.finishedAt
                      ? html`<span class="pill ok">reconciled</span>`
                      : html`<span class="pill warn"><${Amt} v=${r.difference} signed /> to go</span>`}</div>
          `
        )
      }</div>`
      : null}
  `;
}

/** @param {{ a: any, check: any, all: any[], again: () => void }} p */
function Mismatch({ a, check, all, again }) {
  const { route } = useLocation();
  const s = check.suspects;
  // The first row where the file's running balance parts is named and opened (S1.11.3).
  const parting = useApi(s.firstParting ? `/transactions/${s.firstParting}` : null);
  const row = /** @type {any} */ (parting.data);
  const both = useSubmit(async (/** @type {string} */ id) => {
    await api.post(`/transactions/${id}/both-real`);
    toast('Kept both: remembered');
    again();
  });
  return html`
    <div
      class="card mt"><h3>${msg.text('title.mismatch-on', {
        on: check.date,
      })}<span class="spacer"></span><span class="pill warn"><${Amt} v=${check
        .difference} signed /></span></h3>
        <p class="small dim" style=${{ marginTop: '-6px' }}>${msg.text('note.mismatch-window', {
          matched: check.windowFrom ? 'yes' : 'no',
          from: check.windowFrom ?? '',
          on: check.date,
        })}</p>
        ${s.duplicates.map((/** @type {string[]} */ ids) =>
          html`
            <div class="list-item">
              <${Icon} name="receipt" />
              <div
                class="grow"><span class="row-name">Possible duplicate</span>: ${msg.text(
                  'note.possible-duplicate',
                  { n: ids.length },
                )}</div>
              <${RowActions} actions=${[
                {
                  glyph: 'check',
                  tip: 'Both Are Real',
                  why: whyRead(a) || (both.busy ? 'Working…' : null),
                  onClick: () => both.run(ids[0]).catch((e) => toast(e.message)),
                },
                {
                  glyph: 'arrow-right',
                  tip: 'Remove One',
                  onClick: () => route(`/ui/accounts/${a.id}/transactions`),
                },
              ]} />
            </div>
          `
        )}
        ${s.changed.length
          ? html`
            <div class="list-item">
              <${Icon} name="info" />
              <div
                class="grow"><span class="row-name">Changed amounts</span>: ${msg.text(
                  'note.changed-between-imports',
                  { n: s.changed.length },
                )}</div>
            </div>
          `
          : null}
        ${s.gaps.map((/** @type {string[]} */ g) =>
          html`
            <div
              class="list-item">
              <${Icon} name="alert" />
              <div
                class="grow"><span class="row-name">Gap</span>: ${msg.text(
                  'note.span-has-no-imports',
                  { from: g[0], to: g[1] },
                )}</div>
              <${RowActions} actions=${[
                {
                  glyph: 'upload',
                  tip: 'Import File',
                  asks: true,
                  why: whyNotAdd('Txn', a),
                  onClick: () =>
                    openDialog(ImportDialog, { accounts: all, accountId: a.id }).then(again),
                },
              ]} />
            </div>
          `
        )}
        ${row
          ? html`
            <div class="list-item">
              <${Icon} name="info" />
              <div
                class="grow small">${msg.shown('note.running-balance-parts', {
                  on: row.date,
                  named: row.payee || row.payeeRaw ? 'yes' : 'no',
                  payee: row.payee || row.payeeRaw || '',
                  amount: row.amount,
                })}</div>
              <${RowActions} actions=${[
                {
                  glyph: 'pencil',
                  tip: 'Open',
                  asks: true,
                  onClick: () =>
                    openDialog(TransactionDialog, { txn: row, accounts: all }).then((x) =>
                      x && again()
                    ),
                },
              ]} />
            </div>
          `
          : null}
        <div class="toolbar mt"><span class="spacer"></span><${Action} class="btn sm"
          why=${whyNotAdd('Txn', a)} onClick=${() =>
            openDialog(Adjust, { a, check }).then((x) =>
              x && again()
            )}>Accept as Adjustment…</${Action}></div>
      </div>
  `;
}

/** @param {{ close: (v?: any) => void, a: any }} p */
function TypeBalance({ close, a }) {
  const fmt = useFormats();
  useDialogGuide('dialog-type-balance');
  const f = useDraft((draft) => {
    draft.add(AnchorRec, { accountId: a.id, date: fmt.today() });
  }, [a.id]);
  const rec = /** @type {AnchorRec | undefined} */ (f.draft?.records[0]);
  return html`
    <${DraftDialog} f=${f} title="Type Today's Balance" close=${close} what="This balance"
      done="Balance recorded and checked">
      ${rec
        ? html`
          <div class="row">
            <${RecField} rec=${rec} name="balance" label="Balance" />
            <${RecField} rec=${rec} name="date" label="As of" id="as-of" type="date" />
          </div>
        `
        : null}
    </${DraftDialog}>
  `;
}

/** @param {{ close: (v?: any) => void, a: any, check: any }} p */
function Adjust({ close, a, check }) {
  useDialogGuide('dialog-adjustment');
  // The difference, as a transaction marked an adjustment (S1.11.4): the note says why.
  const f = useDraft((draft) => {
    draft.add(Txn, {
      accountId: a.id,
      date: check.date,
      kind: 'adjustment',
      payee: 'Balance adjustment',
      memo: '',
    }).set('amount', Dec.of(check.difference));
  }, [a.id, check.date]);
  const rec = /** @type {Txn | undefined} */ (f.draft?.records[0]);
  return html`
    <${DraftDialog} f=${f} title="Accept as a Balance Adjustment" close=${close}
      what="This adjustment"
      done="Recorded as a balance adjustment">
      <p class="small dim"
        style=${{ marginTop: 0 }}>A transaction of <${Amt} v=${check
          .difference} signed /> on ${date(check.date)}.</p>
      ${rec
        ? html`
          <${RecField} rec=${rec} name="memo" label="Why" id="note" />
        `
        : null}
    </${DraftDialog}>
  `;
}

/** A statement ticked off against (S1.11.6): made by Start, finished by Mark reconciled. */
class ReconRec extends Rec {
  /** @override */
  static prefix = 'Recon';
  /** @override */
  static fields = FIELDS.ReconciliationRecord;
  /** @override */
  static defaults = { finished: false };
}

/** @param {{ close: (v?: any) => void, a: any }} p */
function TickOff({ close, a }) {
  useDialogGuide('dialog-tick-off');
  const [day, setDay] = useState('');
  const [balance, setBalance] = useState('');
  const [rec, setRec] = useState(/** @type {any} */ (null));
  const txns = useApi(rec ? '/transactions' : null, { account: a.id, to: day, limit: 500 });
  const start = useSubmit(async () => {
    const [made] = await saveNow((d) => {
      const r = d.add(ReconRec, { accountId: a.id });
      r.input('statementDate', day);
      r.input('statementBalance', balance);
    });
    setRec(made.record);
  });
  const tick = async (/** @type {any} */ t) => {
    // Each tick saves at once (S1.11.6), through the save every change of a transaction takes.
    await saveNow((d) => d.load(Txn, t).set('cleared', !t.cleared));
    txns.reload();
    const all = await api.get(`/accounts/${a.id}/reconcile`);
    setRec(all.reconciliations.find((/** @type {any} */ r) => r.id === rec.id));
  };
  const finish = useSubmit(async () => {
    await saveNow((d) => d.load(ReconRec, { ...rec, accountId: a.id }).set('finished', true));
    toast('The period is reconciled');
    close(true);
  });
  const rows =
    /** @type {any} */ (txns.data)?.items?.filter((/** @type {any} */ t) => !t.reconciled) || [];
  return html`
    <${Dialog} title="Tick Off against Statement" wide close=${close}
      onSubmit=${() => (rec ? finish.run().catch(() => {}) : start.run().catch(() => {}))}
      footer=${html`
        <button type="button" class="btn" data-cancel>Cancel</button><button class="btn primary"
          disabled=${start.busy || finish.busy || (rec && !dec(rec.difference).isZero())}>${rec
            ? 'Mark Reconciled'
            : 'Start'}</button>
      `}>
      <div class="row">
        <${Field} label="Statement closing date" id="statement-date">
          <${TypedInput} kind="date" value=${day} onInput=${setDay}
            required disabled=${!!rec} />
          </${Field}>
          <${Field} label="Statement closing balance" id="statement-balance"
            error=${errAt(start.error, 'statementBalance')}><${TypedInput} kind="money"
            value=${balance} onInput=${setBalance} required disabled=${!!rec} /></${Field}></div>
        ${rec
          ? html`
            <div style=${{ maxHeight: '320px', overflow: 'auto' }}>
              <${ListGrid} label="Transactions to tick" name="reconcile-ticks" rows=${rows}
                columns=${tickColumns(tick)} rowKey=${(/** @type {any} */ t) => t.id}
                sort=${[{ id: 'date', desc: false }]} empty="Nothing left to tick" />
            </div>
            <div class="kv mt">
              <div>
                <div class="k">Cleared balance</div>
                <div class="v">
                  <${Amt} v=${rec.cleared} />
                </div>
              </div>
              <div>
                <div class="k">Statement</div>
                <div class="v">
                  <${Amt} v=${rec.statementBalance} />
                </div>
              </div>
              <div>
                <div class="k">Difference</div>
                <div class="v">
                  <${Amt} v=${rec.difference} signed />
                </div>
              </div>
            </div>
          `
          : null}
        <${FormError} error=${start.error || finish.error} shown=${['statementBalance']} />
      </${Dialog}>
  `;
}

/**
 * The transactions to tick off against a statement, on the grid (S1.11.6, S12.20): Cleared is
 * the row's switch, saved as it turns (S12.20.13).
 * @param {(t: any) => void} tick
 */
const tickColumns = (tick) => [
  {
    id: 'cleared',
    header: 'Cleared',
    width: 90,
    filter: { kind: 'bool', value: (/** @type {any} */ t) => !!t.cleared },
    value: (/** @type {any} */ t) => (t.cleared ? 1 : 0),
    cell: (/** @type {any} */ t) =>
      html`
        <${Switch} on=${!!t.cleared} label=${msg.text('label.cleared-for', {
          payee: t.payee || '',
        })}
          id=${'cleared-' + t.id} onChange=${() => tick(t)} />
      `,
  },
  {
    id: 'date',
    header: 'Date',
    width: 120,
    value: (/** @type {any} */ t) => t.date,
    filter: { kind: 'date', value: (/** @type {any} */ t) => t.date },
    cell: (/** @type {any} */ t) => html`<span class="dim">${date(t.date)}</span>`,
  },
  {
    id: 'payee',
    header: 'Payee',
    grow: true,
    value: (/** @type {any} */ t) => t.payee ?? '',
    filter: { kind: 'text', value: (/** @type {any} */ t) => t.payee ?? '' },
    cell: (/** @type {any} */ t) => t.payee,
  },
  {
    id: 'amount',
    header: 'Amount',
    width: 130,
    num: true,
    value: (/** @type {any} */ t) => asNumber(t.amount),
    filter: { kind: 'amount', value: (/** @type {any} */ t) => asNumber(t.amount) },
    cell: (/** @type {any} */ t) => html`<${Amt} v=${t.amount} signed />`,
  },
];

/**
 * A brokerage statement's checks (S1.3.3.8): its ending values against what the account was
 * worth those days, and its latest positions against what is held.
 * @param {{ v: any }} p
 */
function StatementChecks({ v }) {
  if (!v.valueChecks.length && !v.holdingChecks.length) return null;
  return html`
    <div class="grid g2 mt">
      ${v.valueChecks.length
        ? html`
          <div
            class="card"><h3 data-help="value-checks">Statement Values</h3>${v.valueChecks
              .slice(-6)
              .reverse()
              .map((/** @type {any} */ c) =>
                html`<div class="list-item"><div class="grow">${date(c.date)}<div class="small dim"
              >statement <${Amt} v=${c.reported} /> · ledger <${Amt} v=${c.computed} /></div
              ></div>${
                  c.ok
                    ? html`<span class="pill ok">matches</span>`
                    : html`<span class="pill warn"><${Amt} v=${c.difference} signed /></span>`
                }</div>`
              )}</div>
        `
        : null}
      ${v.holdingChecks.length
        ? html`<div class="card"><h3 data-help="holdings-check">${
          msg.text('title.holdings-on', { on: v.holdingChecksAsOf })
        }</h3>${
          v.holdingChecks.map((/** @type {any} */ h) =>
            html`<div class="list-item"><div class="grow">${
              symbol(h.symbol) || h.label
            }<div class="small dim"
            >statement ${h.statement ?? '—'} · ledger ${h.held ?? 'not held'}${
              h
                  .statementBasis != null
                ? html`${' '}· basis on the statement <${Amt} v=${h.statementBasis} />`
                : null
            }</div></div>${
              h.difference == null
                ? html`<span class="pill">not matched</span>`
                : h.ok
                ? html`<span class="pill ok">matches</span>`
                : html`<span class="pill warn">${String(h.difference).replace('-', '')} ${
                  dec(h.difference).sign() > 0 ? 'short' : 'over'
                }</span>`
            }</div>`
          )
        }</div>`
        : null}
    </div>
  `;
}
