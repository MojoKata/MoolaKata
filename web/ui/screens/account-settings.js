// An account's Settings tab (requirements S12.2.2): a module of its own, which the account's
// page loads on the tab's first use, so the tab draws whole, its sync card with it (S17.3.4).
import { useLocation } from 'preact-iso';
import { html } from '../app/html.js';
import { api } from '../api/client.js';
import { useSubmit } from '../app/hooks.js';
import { toast } from '../kit/toast.js';
import { confirmAction } from '../kit/confirm.js';
import { SwitchRow } from '../kit/fields.js';
import { Icon } from '../kit/icon.js';
import { Attention } from '../kit/state.js';
import { BY_TYPE } from '../account-types/index.js';
import { AcctRec, KeptBy, LOT_METHODS } from './new-account.js';
import { DraftForm, RecField, saveOne, useDraft } from '../components/draft-form.js';
import { Record as Rec } from '../app/draft.js';
import { FIELDS } from '../api/fields.js';
import { LoanRec, newTerms, TermsCard } from '../components/loan.js';
import { WalletCard } from '../components/wallet.js';
import { EduPlanRec, loadPlan, PlanCard } from '../components/edu.js';
import { SyncCard } from '../components/sync-card.js';
import * as msg from '../kit/words.js';

/** Whether a receiver counts an account shared with them in their own totals (S10.7). */
class CountedRec extends Rec {
  /** @override */
  static prefix = 'CntAc';
  /** @override */
  static fields = FIELDS.CountedRecord;
}

/**
 * The account's Settings (S12.2.2): its own fields, and a loan's terms, in one form (S12.15),
 * with a wallet's keys or a 529's plan beside it.
 * @param {{ a: any, reload: () => void }} p
 */
export function Settings({ a, reload }) {
  const { route } = useLocation();
  // Its settings are its `configurable` holder's (S10.3); one it is shared with has their own
  // view of it.
  const owner = a.access.configurable;
  const loan = BY_TYPE[a.type]?.loan;
  const physical = BY_TYPE[a.type]?.physical;
  const wallet = BY_TYPE[a.type]?.wallet;
  const education = BY_TYPE[a.type]?.education;
  const f = useDraft(async (draft) => {
    draft.load(AcctRec, await api.get(`/accounts/${a.id}`));
    if (education) await loadPlan(draft, a.id);
    if (!loan) return;
    // The loan's terms, saved with the account's settings; made once typed in (S1.9).
    const terms = (await api.get(`/accounts/${a.id}/loan`)).terms;
    if (terms) draft.load(LoanRec, { ...terms, accountId: a.id });
    else draft.add(LoanRec, await newTerms(a.type, a.id), { optional: true });
  }, [a.id]);
  // A receiver's Count in my totals: a record of their own (S10.7).
  const counted = useSubmit(async (/** @type {boolean} */ v) => {
    const row = a.countedId
      ? { id: a.countedId, version: a.countedVersion, accountId: a.id, counted: a.counted }
      : null;
    await saveOne(CountedRec, row, { accountId: a.id, counted: v });
    toast(v ? 'Counted in your totals' : 'Left out of your totals');
    reload();
  });
  if (!owner) {
    if (a.access.mine) return null;
    return html`
      <div class="card content-narrow">
        <h3>Your View of It</h3>
        <${SwitchRow} label="Count in my totals" on=${a.counted} onChange=${(
          /** @type {boolean} */ v,
        ) => counted.run(v)} />
      </div>
    `;
  }
  const rec = /** @type {AcctRec | undefined} */ (f.draft?.records[0]);
  const terms = /** @type {LoanRec | undefined} */ (
    f.draft?.records.find((r) => r instanceof LoanRec)
  );
  const plan = /** @type {EduPlanRec | undefined} */ (
    f.draft?.records.find((r) => r instanceof EduPlanRec)
  );
  /** How it is kept current, for the types kept from files or statements. */
  const keeping = (/** @type {AcctRec} */ r) =>
    html`
      <${KeptBy} rec=${r} label="Method" />
      <${SyncCard} rec=${r} />
      <${StatementsExpected} a=${a} rec=${r} />
    `;
  return html`
    <${DraftForm} f=${f} where="the account's settings" what="This account"
      saved=${() => {
        // Deleted, Delete Account… says so and leaves for Accounts: nothing to read again.
        if (rec?.removed) return;
        toast('Saved');
        f.reload();
        reload();
      }}
      extra=${({ save }) =>
        html`
          <button type="button" class="btn danger" disabled=${save.busy}
            onClick=${async () => {
              if (!rec || !f.draft) return;
              if (
                !(await confirmAction({
                  title: `Delete ${a.name}?`,
                  detail:
                    'Its transactions leave every past figure too: budgets, returns and taxes. To keep its history, close it instead.',
                }))
              ) return;
              f.draft.remove(rec);
              const r = await save.run().catch(() => null);
              if (r?.status === 'saved') {
                toast(`${a.name} deleted`);
                route('/ui/accounts');
              } else if (r?.status !== 'asks') f.draft.unremove(rec);
            }}>Delete Account…</button>
        `}>
      ${rec
        ? html`
          <div class="grid g2">
            <div class="card">
              <h3>Account</h3>
              <${RecField} rec=${rec} name="name" label="Name" />
              <div class="row">
                <${RecField} rec=${rec} name="institution" label="Institution" />
                <${RecField} rec=${rec} name="mask" label="Last 4" id="mask" />
              </div>
              ${a.investing
                ? html`
                  <${RecField} rec=${rec} name="lotMethod" label="Lot method"
                    options=${LOT_METHODS} />
                `
                : null}
              ${loan || physical || wallet ? null : html`
                <div class="row">
                  <${RecField} rec=${rec} name="openingBalance" label="Opening balance" />
                  <${RecField} rec=${rec} name="openingDate" label="Opening balance date"
                    id="opening-date" type="date" />
                </div>
              `}
              <${RecField} rec=${rec} name="closedOn" label="Closed on" type="date"
                placeholder="still open" />
              <${RecField} rec=${rec} name="countInNetWorth" label="Count in net worth" />
            </div>
            ${loan && terms
              ? html`
                <div class="grid" style=${{ alignContent: 'start' }}>
                  <${TermsCard} a=${a} rec=${terms} />
                  <div class="card">
                    <h3>Statements</h3>
                    <${StatementsExpected} a=${a} rec=${rec} />
                  </div>
                </div>
              `
              : wallet
              ? html`<${WalletCard} a=${a} rec=${rec} />`
              : physical
              ? null
              : education && plan && f.draft
              ? html`
                <div class="grid" style=${{ alignContent: 'start' }}>
                  <${PlanCard} rec=${plan} />
                  <div class="card">
                    <h3>Keeping It Current</h3>
                    ${keeping(rec)}
                  </div>
                </div>
              `
              : html`
                <div class="card">
                  <h3>Keeping It Current</h3>
                  ${keeping(rec)}
                  ${['savings', 'money-market'].includes(a.type)
                    ? html`
                      <${RecField} rec=${rec} name="withdrawalsAMonth"
                        label="Withdrawals allowed a month" id="withdrawals-a-month"
                        placeholder="no limit" />
                    `
                    : null}
                  ${a.type === 'hsa'
                    ? html`
                      <${RecField} rec=${rec} name="hsaCoverage" label="Coverage" id="hsa-coverage"
                        options=${[['', 'Not set'], ['self', 'Self-only'], ['family', 'Family']]} />
                    `
                    : null}
                </div>
              `}
          </div>
        `
        : null}
    </${DraftForm}>
  `;
}

const INTERVALS = /** @type {[string, string][]} */ ([
  ['monthly', 'Monthly'],
  ['quarterly', 'Quarterly'],
  ['yearly', 'Yearly'],
  ['none', 'None'],
]);

/**
 * How often the institution issues statements (S1.11.7): an overdue one raises an alert. Set
 * here or following the account's type; one learned from what arrives is proposed, to use or
 * set aside with the form's Save.
 * @param {{ a: any, rec: AcctRec }} p
 */
function StatementsExpected({ a, rec }) {
  const label = (/** @type {string} */ k) => INTERVALS.find(([x]) => x === k)?.[1] || k;
  const p = a.statementIntervalProposal;
  return html`
    <${RecField} rec=${rec} name="statementInterval" label="Statements expected"
      id="statements-expected"
      options=${[
        ['', `As the type: ${label(a.statementIntervalDefault).toLowerCase()}`],
        ...INTERVALS,
      ]} />
    ${p && rec.get('statementInterval') !== p && rec.get('statementIntervalDismissed') !== p
      ? html`
        <${Attention} tone="info" icon=${html`<${Icon} name="info" />`}
          actions=${html`
            <button type="button" class="btn sm" onClick=${() =>
              rec.set('statementInterval', p)}>Use ${label(p).toLowerCase()}</button>
            <button type="button" class="btn sm" onClick=${() =>
              rec.set('statementIntervalDismissed', p)}>Dismiss</button>
          `}>${msg.text('note.statements-seem-to-arrive', {
            every: label(p).toLowerCase(),
          })}</${Attention}>
      `
      : null}
  `;
}
