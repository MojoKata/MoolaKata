// The Gifts screen's dialogs (requirements S7.7, S7.8, S10.10): a gift plan, a person, and a
// gift; and what the screen and they share: the statuses, the people's names, and who may give
// in a plan or read it.
import { useEffect, useRef, useState } from 'preact/hooks';
import { html } from '../app/html.js';
import { api } from '../api/client.js';
import { useApi, useList, useSubmit } from '../app/hooks.js';
import { date } from '../kit/format.js';
import { useFormats } from '../kit/formats.js';
import { useDialogGuide } from '../components/help.js';
import { Dialog, openDialog } from '../kit/dialog.js';
import { Field, Input, NumberInput, Seg, Select, Switch } from '../kit/fields.js';
import { Reads } from '../components/reads.js';
import { Icon } from '../kit/icon.js';
import { toast } from '../kit/toast.js';
import { ACCEPT, GiftLineRec, uploadAll } from '../components/document.js';
import { addsUp, followed, giftCost, leftOf } from '../components/document-lines.js';
import { ListGrid, useTyped } from '../components/listgrid.js';
import { isTicked } from '../kit/grid/selection.js';
import { Amt, problems } from '../kit/amount.js';
import { birthdayText, readBirthday } from '../kit/dates.js';
import { Dec, dec } from '../kit/dec.js';
import { READ_ONLY, Record as Rec, whyNot, whyRead } from '../app/draft.js';
import { birthYearDiffers } from '../app/warnings.js';
import { FIELDS } from '../api/fields.js';
import { DraftDialog, RecField, useDraft } from '../components/draft-form.js';
import { confirmAction } from '../kit/confirm.js';
import { Action, Answers, Attention } from '../kit/state.js';
import { TagInput } from '../kit/tags.js';
import { session } from '../store/session.js';

export const STATUS = /** @type {[string, string][]} */ ([
  ['idea', 'Idea'],
  ['planned', 'Planned'],
  ['bought', 'Bought'],
  ['given', 'Given'],
  ['received', 'Received'],
]);
const TONE = /** @type {Record<string, string>} */ ({
  idea: '',
  planned: 'info',
  bought: 'ok',
  given: 'ok',
  received: '',
});

/** @param {{ status: string }} p */
export function StatusPill({ status }) {
  return html`<span class=${'pill ' + (TONE[status] || '')}>${
    STATUS.find(([k]) => k === status)?.[1]
  }</span>`;
}

/** A person by name, a deleted one as *Lisa (deleted)* (S7.8.6). */
export const named = (/** @type {{ name: string, deleted?: boolean }} */ p) =>
  p.deleted ? `${p.name} (deleted)` : p.name;

/** The user signed in. */
export const me = () => /** @type {any} */ (session.value)?.user || { id: '', displayName: '' };

/**
 * Who may give in a plan or read it (S7.7.5, S7.8.5): the household's active users and groups,
 * and the users of each linked server whose link holds, grouped by server. `name` names a user
 * or group by id, one no longer listed as *A former user*.
 */
export function useChoices() {
  const res = useApi('/gift-plans/choices');
  const v = /** @type {any} */ (res.data);
  const users = v ? v.users.map((/** @type {any} */ u) => ({ id: u.id, name: u.name })) : null;
  const groups = v ? v.groups.map((/** @type {any} */ g) => ({ id: g.id, name: g.name })) : null;
  /** @type {Map<string, { id: string, name: string }[]>} */
  const servers = new Map();
  for (const u of v?.linked || []) {
    const list = servers.get(u.server) || [];
    list.push({ id: u.id, name: u.name });
    servers.set(u.server, list);
  }
  const links = v ? [...servers].map(([server, list]) => ({ server, users: list })) : null;
  const byId = new Map([
    ...(users || []).map((u) => [u.id, u.name]),
    ...(groups || []).map((/** @type {any} */ g) => [g.id, g.name]),
    ...(links || []).flatMap((l) => l.users.map((u) => [u.id, `${u.name} · ${l.server}`])),
  ]);
  return {
    users,
    groups,
    links,
    error: res.error,
    name: (/** @type {string} */ id) => byId.get(id) || 'A former user',
  };
}

/**
 * A giver group named with the receivers it leaves out (S7.8.5): *Family (not Mom, who
 * receives)*.
 * @param {any} plan @param {string} groupId @param {string} name
 */
export function groupLabel(plan, groupId, name) {
  const out = (plan?.groupsLeaveOut || []).find((/** @type {any} */ g) => g.groupId === groupId);
  return out ? `${name} (not ${out.names.join(' or ')}, who receives)` : name;
}

/** A plan's givers by name: its users, then its groups. @param {any} plan @param {ReturnType<typeof useChoices>} who */
export const giverNames = (plan, who) => [
  ...plan.givers.map((/** @type {string} */ u) => who.name(u)),
  ...plan.giverGroups.map((/** @type {string} */ g) => groupLabel(plan, g, who.name(g))),
];

// ---------- the person (S10.10) ----------

/** A person, as their dialog edits them (S10.10.1). */
class PersonRec extends Rec {
  /** @override */
  static prefix = 'Persn';
  /** @override */
  static fields = FIELDS.PersonRecord;
  /** @override */
  static defaults = {
    name: '',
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
 * A birthday typed as one field, "Oct 20, 2018" or "Oct 20" without the year, shown back the
 * same way (S10.10.1); each problem of one typed is said (R3.11).
 */
export const DAY = {
  /** @param {string} s */
  read(s) {
    const r = readBirthday(s);
    return 'problems' in r ? { error: problems(r.problems) } : r;
  },
  show: birthdayText,
};

/**
 * Every refusal of a birthday, the one field its month, day and year are typed in: what was
 * typed, then the server's at each part, each said (R3.11, S12.15.4).
 * @param {Rec} rec
 */
export function birthdayError(rec) {
  const all = ['birthday', 'birthMonth', 'birthDay', 'birthYear'].map((f) => rec.error(f));
  const said = /** @type {import('../kit/amount.js').Words[]} */ (all.filter(Boolean));
  return said.length ? problems(said) : null;
}

/** A custom occasion's month and day as typed, "06-05" (S7.7.1). */
const MONTH_DAY = {
  /** @param {string} s */
  read(s) {
    if (!s.trim()) return { value: { month: null, day: null } };
    const m = s.trim().match(/^(\d{1,2})-(\d{1,2})$/);
    if (!m) return { error: 'Must be the month, then the day, such as 06-05.' };
    return { value: { month: Number(m[1]), day: Number(m[2]) } };
  },
  /** @param {number | null} m @param {number | null} d */
  show: (m, d) => (m ? `${String(m).padStart(2, '0')}-${String(d).padStart(2, '0')}` : ''),
};

/** @param {string} prefix */
export const asFields = (/** @type {any} */ v, /** @type {string} */ prefix) =>
  Object.fromEntries(
    Object.entries(v).map(([k, x]) => [prefix + k[0].toUpperCase() + k.slice(1), x]),
  );

/**
 * A person's own fields and relationships (S10.10): `person` as `/persons` reads them, or none
 * for a new one. Closes with what was saved, or `{ use: id }` for the person already here by
 * the name typed (S10.10.3), whom the caller shows or chooses instead, or `'deleted'`.
 * @param {{ close: (v?: any) => void, person: any }} p
 */
export function PersonDialog({ close, person: p }) {
  useDialogGuide('dialog-person');
  const f = useDraft(async (draft) => {
    if (!p) {
      draft.add(PersonRec);
      return;
    }
    const who = await api.get(`/persons/${p.id}`);
    draft.load(PersonRec, {
      id: who.id,
      version: who.version,
      access: who.access,
      ...Object.fromEntries(Object.keys(PersonRec.defaults).map((k) => [k, who[k] ?? null])),
      private: who.private,
      differentPerson: false,
    });
  }, [p?.id]);
  const who = /** @type {PersonRec | undefined} */ (f.draft?.records[0]);
  const canWrite = !p || p.access.writable;
  // One person, once (S10.10.3): a name already here shows that person instead.
  const [clash, setClash] = useState(/** @type {any} */ (null));
  useEffect(() => {
    if (!who || who.state !== 'new' || !who.error('name')) return;
    api.get('/persons/clash', { name: who.get('name'), birthYear: who.get('birthYear') ?? '' })
      .then(setClash, () => {});
  }, [who?.error('name')]);
  const join = useSubmit(async (/** @type {any} */ r) => {
    await api.post(`/persons/${p.id}/join`, { userId: r.id });
    toast(`${r.name} on ${r.server} is ${p.name} here`);
    close(true);
  });
  const ask = useSubmit(async () => {
    await api.post(`/persons/${clash.id}/ask-to-share`);
    toast(`Asked ${clash.createdBy} to share ${clash.name}`);
    close();
  });
  const rels = useApi(p ? `/persons/${p.id}/relations` : null, {});
  const relations = /** @type {any[]} */ ((/** @type {any} */ (rels.data))?.items || []);
  const birthday = who
    ? who.typed('birthday') ??
      DAY.show(who.get('birthYear'), who.get('birthMonth'), who.get('birthDay'))
    : '';
  return html`
    <${DraftDialog} f=${f} close=${close} what="This person" title=${p ? p.name : 'New Person'}
      saveWhy=${canWrite ? null : READ_ONLY}
      saved=${(/** @type {any} */ o) => {
        toast(who?.removed ? `${p?.name} deleted` : p ? 'Saved' : `${who?.get('name')} added`);
        close(who?.removed ? 'deleted' : o.saved);
      }}
      extra=${({ save }) =>
        p && !p.userId
          ? html`
            <${Action} class="btn danger" why=${whyNot(p, 'deletable')} disabled=${save.busy}
              onClick=${async () => {
                if (!who || !f.draft) return;
                if (!(await confirmAction({ title: `Delete ${p.name} for Everyone?` }))) return;
                f.draft.remove(who);
                const out = await save.run().catch(() => null);
                if (out?.status !== 'asks' && out?.status !== 'saved') f.draft.unremove(who);
              }}>Delete Person</${Action}><span class="spacer"></span>
          `
          : null}>
      ${(p?.sameAs || []).map((/** @type {any} */ r) =>
        html`
          <div key=${r.id} style=${{ marginBottom: '12px' }}>
            <${Attention} tone="info"
              icon=${html`<${Icon} name="link" />`} actions=${html`
                <button type="button" class="btn sm"
                  disabled=${join.busy} onClick=${() =>
                    join.run(r).catch(() => {})}>Join Them</button>
              `}>${r.name} on ${r.server} may be${' '}
                    ${p.name}</${Attention}></div>
        `
      )}
      ${who
        ? html`
          <${Reads} why=${canWrite ? false : READ_ONLY}>
            <div class="row">
              <${RecField} rec=${who} name="name" label="Name" onEdit=${() => setClash(null)} />
              <${RecField} rec=${who} name="sex" label="Sex" options=${[
                ['', 'Choose…'],
                ['female', 'Female'],
                ['male', 'Male'],
              ]} />
              <${Field} label="Birthday" error=${birthdayError(who)}
                hint=${birthYearDiffers(clash, false, who.get('differentPerson'))
                  ? 'A birth year that differs from theirs.'
                  : null}>
                <${Input} value=${birthday} placeholder="ex: Oct 20, 2018" onInput=${(
                  /** @type {string} */ v,
                ) =>
                  who.inputAs('birthday', v, (t) => {
                    const r = DAY.read(t);
                    return 'error' in r ? r : { value: asFields(r.value, 'birth') };
                  })} />
                </${Field}>
              </div>
              <div class="row">
                <${RecField} rec=${who} name="diedOn" label="Died on" id="died-on" type="date"
                  placeholder="living" />
                ${!p || p.canMakePrivate
                  ? html`<${RecField} rec=${who} name="private" label="Private" />`
                  : null}
              </div>
              ${p?.relation
                ? html`<div class="small"><b>${
                  p.relation[0].toUpperCase() + p.relation.slice(1)
                }</b> to you</div>`
                : null}
              ${relations.length
                ? html`
                  <div class="small dim" data-help="their-relationships"
                    style=${{
                      marginTop: '6px',
                    }}>${p.name.split(' ')[0]}'s family and friends: ${relations.map((
                      /** @type {any} */ r,
                    ) => `${r.name} (${r.label || r.word})`).join(', ')}</div>
                `
                : null}
              </${Reads}>
              ${clash
                ? html`
                  <div class="notice" role="status">
                    <${Icon} name="info" />
                    <div><b>${clash.name} is already here</b>${clash.visible
                      ? ''
                      : `, kept private by ${clash.createdBy}`}. Is this the same person? <${Answers}
                      yes=${clash.visible ? `Yes, use ${clash.name}` : 'Yes, ask to share'}
                      no="No, a different person" busy=${ask.busy} onYes=${() =>
                        clash.visible ? close({ use: clash.id }) : ask.run().catch(() => {})}
                      onNo=${() => who.set('differentPerson', true)} /></div>
                  </div>
                `
                : null}
        `
        : null}
    </${DraftDialog}>
  `;
}

/**
 * The person a person's dialog saved or chose (S10.10.3), by id, or null.
 * @param {any} out what it closed with
 */
export const personOf = (out) => {
  if (out?.use) return out.use;
  const made = Array.isArray(out) ? out.find((x) => x.entity === 'Persn') : null;
  return made?.record?.id || made?.id || null;
};

/**
 * New Person… over the plan's dialog (S12.15.7): a person the plan's draft makes, filled in
 * here. **Done** keeps them in that draft, unsaved, and they are saved with the plan, or not;
 * **Discard** puts back what this changed. A name already here shows that person instead, to
 * use them (S10.10.3). Closes with `{ id }` of the person kept, `{ use }` of the one already
 * here, or nothing.
 * @param {{ close: (v?: any) => void, draft: import('../app/draft.js').Draft }} p
 */
function NewPersonDialog({ close, draft }) {
  useDialogGuide('dialog-person');
  const [at] = useState(() => draft.mark());
  const [who] = useState(() => draft.add(PersonRec));
  const [clash, setClash] = useState(/** @type {any} */ (null));
  const cancel = (/** @type {any} */ v) => {
    draft.rollback(at);
    close(v);
  };
  const done = async () => {
    // One person, once: a name already here shows them, unless answered No: a different
    // person (S10.10.3).
    if (!who.get('differentPerson') && who.get('name')?.trim()) {
      const other = await api.get('/persons/clash', {
        name: who.get('name'),
        birthYear: who.get('birthYear') ?? '',
      }).catch(() => null);
      if (other) {
        setClash(other);
        return false;
      }
    }
    close({ id: who.id });
    return true;
  };
  const ask = useSubmit(async () => {
    await api.post(`/persons/${clash.id}/ask-to-share`);
    toast(`Asked ${clash.createdBy} to share ${clash.name}`);
    cancel(null);
  });
  const birthday = who.typed('birthday') ??
    DAY.show(who.get('birthYear'), who.get('birthMonth'), who.get('birthDay'));
  return html`
    <${Dialog} title="New Person" close=${() => cancel(null)}
      changed=${() => draft.changedSince(at)} save=${done}
      onSubmit=${() => done()} footer=${html`
        <button type="button" class="btn" data-cancel>Discard</button>
        <button class="btn primary">Done</button>
      `}>
      <div class="row">
        <${RecField} rec=${who} name="name" label="Name" onEdit=${() => setClash(null)} />
        <${RecField} rec=${who} name="sex" label="Sex" options=${[
          ['', 'Choose…'],
          ['female', 'Female'],
          ['male', 'Male'],
        ]} />
        <${Field} label="Birthday" error=${birthdayError(who)}
          hint=${birthYearDiffers(clash, false, who.get('differentPerson'))
            ? 'A birth year that differs from theirs.'
            : null}>
          <${Input} value=${birthday} placeholder="ex: Oct 20, 2018" onInput=${(
            /** @type {string} */ v,
          ) =>
            who.inputAs('birthday', v, (t) => {
              const r = DAY.read(t);
              return 'error' in r ? r : { value: asFields(r.value, 'birth') };
            })} />
          </${Field}>
        </div>
        ${clash
          ? html`
            <div class="notice" role="status">
              <${Icon} name="info" />
              <div><b>${clash.name} is already here</b>${clash.visible
                ? ''
                : `, kept private by ${clash.createdBy}`}. Is this the same person? <${Answers}
                yes=${clash.visible ? `Yes, use ${clash.name}` : 'Yes, ask to share'}
                no="No, a different person" busy=${ask.busy} onYes=${() =>
                  clash.visible ? cancel({ use: clash.id }) : ask.run().catch(() => {})}
                onNo=${() => who.set('differentPerson', true)} /></div>
            </div>
          `
          : null}
      </${Dialog}>
  `;
}

// ---------- a gift plan (S7.7) ----------

/** A gift plan (S7.7.1): its occasion, the date of a custom one, its sets and its reminder. */
class PlanRec extends Rec {
  /** @override */
  static prefix = 'GfPln';
  /** @override */
  static fields = FIELDS.PlanRecord;
  /** @override */
  static defaults = {
    occasion: 'birthday',
    holiday: null,
    name: null,
    month: null,
    day: null,
    year: null,
    leadDays: 14,
    notes: null,
    includeReceipts: false,
    includeDocuments: false,
    receivers: [],
    givers: [],
    giverGroups: [],
    readers: [],
  };
  /** @override */
  static rules = {
    // What its occasion doesn't have, it doesn't hold (S7.7.1).
    holiday: { when: (/** @type {PlanRec} */ r) => r.get('occasion') === 'holiday' },
    name: { when: (/** @type {PlanRec} */ r) => r.get('occasion') === 'custom' },
    month: { when: (/** @type {PlanRec} */ r) => r.get('occasion') === 'custom' },
    day: { when: (/** @type {PlanRec} */ r) => r.get('occasion') === 'custom' },
    year: { when: (/** @type {PlanRec} */ r) => r.get('occasion') === 'custom' },
  };
}

/** A plan's budget from a year on, or one receiver's within it (S7.7.4). */
class BudgetRec extends Rec {
  /** @override */
  static prefix = 'GfBdg';
  /** @override */
  static fields = FIELDS.GiftBudgetRecord;
  /** @override */
  static defaults = { personId: null, amount: null };
  /** @override */
  static ownedBy = ['planId'];
}

/**
 * The active budget's own *Gifts* line, which a new plan may take out of it from this month,
 * so the plans set it (S7.7.4): taken out by its removal, an update, as the budget's own plan
 * dialog takes a line out.
 */
class GiftsLine extends Rec {
  /** @override */
  static prefix = 'BdgLn';
  /** @override */
  static fields = FIELDS.LineIn;
  /** @override */
  static removal = (/** @type {GiftsLine} */ r) => ({
    out: true,
    target: null,
    heldInId: null,
    fromMonth: r.asOf,
  });
  /** The first day of this month. */
  asOf = '';
}

const OCCASIONS = /** @type {[string, string][]} */ ([
  ['birthday', 'Birthday'],
  ['wedding', 'Wedding anniversary'],
  ['holiday', 'Holiday'],
  ['custom', 'Custom'],
]);
/** Why the last giver's chip can't be taken off (S7.7.5). */
const LAST_GIVER = 'The last giver cannot leave: add another giver first.';

/** A plan as `/gift-plans` reads it, as its record holds it. @param {any} x */
const planFields = (x) => ({
  id: x.id,
  version: x.version,
  access: x.access,
  ...Object.fromEntries(Object.keys(PlanRec.defaults).map((k) => [k, x[k] ?? null])),
});

/**
 * The active budget's own Gifts line in force this month, if the reader has one (S7.7.4): the
 * budget, the line, and why it can't be taken out by them, if it can't.
 * @param {string} month YYYY-MM
 */
async function ownGiftsLine(month) {
  const [budgets, cats] = await Promise.all([api.get('/budgets'), api.get('/categories')]);
  const active = budgets.items.find((/** @type {any} */ b) => b.active);
  const gifts = cats.items.find((/** @type {any} */ c) => c.builtIn === 'gifts');
  if (!active || !gifts) return null;
  const plan = await api.get(`/budgets/${active.id}/plan`, { month });
  const line = plan.lines.find((/** @type {any} */ l) => l.categoryId === gifts.id);
  return line ? { budget: active, line } : null;
}

/**
 * A gift plan (S7.7), new or as `/gift-plans` reads it, with its budgets for this year
 * (S7.7.4); a new one starts with the reader as its giver and offers to take the active
 * budget's own Gifts line out. Closes with what was saved, or `'deleted'`.
 * @param {{ close: (v?: any) => void, plan?: any }} p
 */
export function PlanDialog({ close, plan: row }) {
  useDialogGuide('dialog-gift-plan');
  const fmt = useFormats();
  const year = fmt.thisYear();
  const month = `${year}-${String(new Date().getMonth() + 1).padStart(2, '0')}`;
  const who = useChoices();
  const persons = useList('/persons');
  const hols = useList('/holidays');
  const [line, setLine] = useState(/** @type {any} */ (null));
  const f = useDraft(async (draft) => {
    if (row) {
      const x = await api.get(`/gift-plans/${row.id}`);
      draft.load(PlanRec, planFields(x));
      const mine = (/** @type {string | null} */ pid) =>
        x.budgets.find((/** @type {any} */ b) => b.personId === pid && b.year === year);
      // This year's budget is changed where it has its own row, else set from this year.
      const loadOrAdd = (/** @type {string | null} */ pid, /** @type {any} */ amount) => {
        const b = mine(pid);
        if (b) draft.load(BudgetRec, b);
        else {draft.add(BudgetRec, { planId: x.id, personId: pid, year, amount }, {
            optional: true,
          });}
      };
      loadOrAdd(null, x.budget);
      for (const r of x.receiverBudgets) loadOrAdd(r.personId, r.amount);
      return;
    }
    const plan = draft.add(PlanRec, { givers: [me().id] });
    draft.add(BudgetRec, { planId: plan.id, year }, { optional: true });
    const own = await ownGiftsLine(month).catch(() => null);
    if (own) {
      const l = draft.load(GiftsLine, own.line);
      l.asOf = `${month}-01`;
      setLine({ ...own, rec: l });
    }
  }, [row?.id]);
  const draft = f.draft;
  const plan = /** @type {PlanRec | undefined} */ (
    draft?.records.find((r) => r instanceof PlanRec)
  );
  const budgets = /** @type {BudgetRec[]} */ (
    (draft?.records || []).filter((r) => r instanceof BudgetRec)
  );
  const budgetOf = (/** @type {string | null} */ pid) =>
    budgets.find((b) => b.get('personId') === pid);
  const canWrite = !row || row.access.writable;
  const people = /** @type {any[]} */ (persons.data) || [];
  const receivers = /** @type {string[]} */ (plan?.get('receivers') || []);
  // Those the plan names whom the reader can't list are named by the plan (R3.14).
  // Those New Person… added to this draft, saved with the plan (S12.15.7).
  const added = /** @type {PersonRec[]} */ (
    (draft?.records || []).filter((r) => r instanceof PersonRec)
  );
  const personItems = [
    ...people.map((x) => ({ key: x.id, label: x.name })),
    ...(row?.people || []).filter((/** @type {any} */ x) => !people.some((y) => y.id === x.id))
      .map((/** @type {any} */ x) => ({ key: x.id, label: named(x) })),
    ...added.map((r) => ({ key: r.id, label: r.get('name') })),
  ];
  const nameOf = (/** @type {string} */ id) => personItems.find((i) => i.key === id)?.label || id;
  /** The receivers chosen: each one added gets a budget of their own to fill in (S7.7.4). */
  const setReceivers = (/** @type {string[]} */ keys) => {
    if (!plan || !draft) return;
    plan.set('receivers', keys);
    for (const pid of keys) {
      const b = budgetOf(pid);
      // Made only once its amount is typed.
      if (!b) {
        draft.add(BudgetRec, { planId: plan.id, personId: pid, year }, { optional: true }).settle();
      } else if (b.removed) draft.unremove(b);
    }
    for (const b of budgets) {
      const pid = b.get('personId');
      if (pid && !keys.includes(pid) && b.state === 'new' && !b.removed) draft.remove(b);
    }
    // A person New Person… added is made only while they receive in it.
    for (const r of added) {
      if (keys.includes(r.id) && r.removed) draft.unremove(r);
      else if (!keys.includes(r.id) && !r.removed) draft.remove(r);
    }
  };
  const addPerson = async () => {
    if (!draft) return;
    const out = await openDialog(NewPersonDialog, { draft });
    const id = out?.use || out?.id;
    if (id && !receivers.includes(id)) setReceivers([...receivers, id]);
  };
  const giverValue = [
    ...(plan?.get('givers') || []).map((/** @type {string} */ u) => 'u:' + u),
    ...(plan?.get('giverGroups') || []).map((/** @type {string} */ g) => 'g:' + g),
  ];
  const giverItems = [
    ...(who.users || []).map((u) => ({ key: 'u:' + u.id, label: u.name })),
    ...(who.groups || []).map((/** @type {any} */ g) => ({
      key: 'g:' + g.id,
      label: groupLabel(row, g.id, g.name),
    })),
    // One the plan names that isn't listed now: kept by name (R3.14).
    ...giverValue.filter((k) =>
      !(who.users || []).some((u) => 'u:' + u.id === k) &&
      !(who.groups || []).some((/** @type {any} */ g) => 'g:' + g.id === k)
    ).map((k) => ({ key: k, label: who.name(k.slice(2)) })),
  ];
  const setGivers = (/** @type {string[]} */ keys) => {
    plan?.set('givers', keys.filter((k) => k.startsWith('u:')).map((k) => k.slice(2)));
    plan?.set('giverGroups', keys.filter((k) => k.startsWith('g:')).map((k) => k.slice(2)));
  };
  const readerItems = [
    ...(who.links || []).flatMap((/** @type {any} */ l) =>
      l.users.map((/** @type {any} */ u) => ({ key: u.id, label: `${u.name} · ${l.server}` }))
    ),
    ...(plan?.get('readers') || []).filter((/** @type {string} */ id) =>
      !(who.links || []).some((/** @type {any} */ l) =>
        l.users.some((/** @type {any} */ u) => u.id === id)
      )
    ).map((/** @type {string} */ id) => ({ key: id, label: who.name(id) })),
  ];
  const custom = plan?.get('occasion') === 'custom';
  const whole = budgetOf(null);
  const lineRec = line?.rec;
  return html`
    <${DraftDialog} f=${f} wide close=${close} what="This gift plan"
      title=${row ? row.title : 'New Gift Plan'}
      saved=${(/** @type {any} */ o) => {
        toast(plan?.removed ? 'Gift plan deleted' : row ? 'Saved' : 'Gift plan made');
        close(plan?.removed ? 'deleted' : o.saved);
      }}
      saveWhy=${canWrite ? null : READ_ONLY}
      extra=${({ save }) =>
        row
          ? html`
            <${Action} class="btn danger" why=${whyRead(row)} disabled=${save.busy}
              onClick=${async () => {
                if (!plan || !draft) return;
                if (!(await confirmAction({ title: `Delete ${row.title}?` }))) return;
                draft.remove(plan);
                // Its gifts go with it: the save asks first (S7.7.5).
                const out = await save.run().catch(() => null);
                if (out?.status !== 'asks' && out?.status !== 'saved') draft.unremove(plan);
              }}>Delete Plan</${Action}><span class="spacer"></span>
          `
          : null}>
      ${plan
        ? html`
          <${Reads} why=${canWrite ? false : READ_ONLY}>
            ${lineRec
              ? html`
                <div class="notice" style=${{ marginBottom: '12px' }}>
                  <${Icon} name="info" />
                  <div class="grow">${line.budget.name} has its own Gifts line: take it
                    out, so your gift plans set it.<div class="list-item" style=${{
                      border: 0,
                      padding: '6px 0 0',
                    }}><span class="grow">Take it out</span><${Switch} on=${lineRec.removed}
                      label="Take it out" why=${whyRead(line.budget)} onChange=${(
                        /** @type {boolean} */ v,
                      ) => (v ? draft?.remove(lineRec) : draft?.unremove(lineRec))} /></div></div>
                </div>
              `
              : null}
            <div class="row">
              <${RecField} rec=${plan} name="occasion" label="Occasion" options=${OCCASIONS} />
              <${RecField} rec=${plan} name="holiday" label="Holiday" options=${[
                ['', 'Choose…'],
                ...(/** @type {any[]} */ (hols.data) || []).map((h) => [h.key, h.label]),
              ]} />
            </div>
            ${custom
              ? html`
                <div class="row">
                  <${RecField} rec=${plan} name="name" label="Occasion name" id="occasion-name"
                    placeholder="ex: Graduation" />
                  <${Field} label="Date" error=${plan.error('date') || plan.error('month') ||
                    plan.error('day')}>
                    <${Input} value=${plan.typed('date') ??
                      MONTH_DAY.show(plan.get('month'), plan.get('day'))} placeholder="ex: 06-05"
                      onInput=${(/** @type {string} */ v) =>
                        plan.inputAs('date', v, MONTH_DAY.read)} />
                    </${Field}>
                    <${RecField} rec=${plan} name="year" label="Year it began" id="year-it-began"
                      format=${String}
                      placeholder="not known" />
                    </div>
              `
              : null}
            <${Field} label="Receivers" error=${plan.error('receivers')}>
              <${TagInput} value=${receivers} items=${personItems} onChange=${setReceivers}
                noun=${['person', 'people']} placeholder="ex: Lisa Doe" />
              </${Field}>
              <div class="toolbar" style=${{ marginTop: '-6px' }}><${Action} class="btn sm"
                why=${canWrite ? null : READ_ONLY} onClick=${addPerson}><${Icon} name="plus" /> New
                Person…</${Action}></div>
              <${Field} label="Givers" error=${plan.error('givers') ||
                plan.error('giverGroups')}>
                <${TagInput} value=${giverValue} items=${giverItems} onChange=${setGivers}
                  noun=${['giver', 'givers']} placeholder="ex: Household"
                  locked=${giverValue.length === 1 ? { [giverValue[0]]: LAST_GIVER } : {}} />
                </${Field}>
                <div class="row">
                  ${whole
                    ? html`
                      <${RecField} rec=${whole} name="amount" label="Budget" id="budget"
                        placeholder="none" />
                    `
                    : null}
                  <${RecField} rec=${plan} name="leadDays" label="Remind us" id="remind-us"
                    unit="days" />
                </div>
                ${receivers.length > 1
                  ? html`
                    <div class="field" data-help="budget-per-receiver"><label>Budget per
                        receiver</label>
                      <table class="t">
                        <tbody>${receivers.map((pid) => {
                          const b = budgetOf(pid);
                          return b
                            ? html`
                              <tr key=${pid}>
                                <td>${nameOf(pid)}</td>
                                <td class="num" style=${{ width: '180px' }}>
                                  <${RecField} rec=${b} name="amount" bare
                                    label=${`${nameOf(pid)}’s budget`} help="budget-per-receiver"
                                    placeholder="none" />
                                </td>
                              </tr>
                            `
                            : null;
                        })}</tbody>
                      </table>
                    </div>
                  `
                  : null}
                <${RecField} rec=${plan} name="notes" label="Notes" rows=${2} />
                <h4 style=${{ margin: '14px 0 6px' }}>Linked Readers</h4>
                <${Field} label="Linked readers" error=${plan.error('readers')}>
                  <${TagInput} value=${plan.get('readers') || []} items=${readerItems}
                    onChange=${(/** @type {string[]} */ k) => plan.set('readers', k)}
                    noun=${['reader', 'readers']} placeholder="ex: Candace Doe" />
                  </${Field}>
                  <${RecField} rec=${plan} name="includeReceipts" label="Include receipts" />
                  <${RecField} rec=${plan} name="includeDocuments" label="Include documents" />
                </${Reads}>
        `
        : null}
    </${DraftDialog}>
  `;
}

// ---------- a gift (S7.8) ----------

/** A gift (S7.8), as its dialog's draft edits it, its documents kept with it. */
class GiftRec extends Rec {
  /** @override */
  static prefix = 'Gift';
  /** @override */
  static fields = FIELDS.GiftRecord;
  /** @override */
  static defaults = {
    planId: null,
    people: [],
    occasion: null,
    occasionName: null,
    occasionYear: null,
    description: '',
    status: 'idea',
    cost: null,
    transactionId: null,
    store: null,
    link: null,
    notes: null,
    cash: false,
    thankYou: false,
    receivers: [],
    documentIds: [],
  };
  /** @override */
  static rules = {
    // Within a plan, its occasion is the plan's (S7.8.1).
    occasion: { when: (/** @type {GiftRec} */ r) => !r.get('planId') },
    occasionName: {
      when: (/** @type {GiftRec} */ r) => !r.get('planId') && r.get('occasion') === 'custom',
    },
    // A thank-you and receivers are a received gift's (S7.8.3).
    thankYou: {
      when: (/** @type {GiftRec} */ r) => r.get('status') === 'received',
      otherwise: false,
    },
    receivers: {
      when: (/** @type {GiftRec} */ r) => r.get('status') === 'received',
      otherwise: [],
    },
  };
  /** Who records it, always one of a received gift's receivers (S7.8.3). */
  recorder = '';

  /**
   * An idea has no year: choosing one plans it, and an idea again has none (S7.8.2); received,
   * its recorder is among its receivers.
   * @override @param {string} name @param {any} value
   */
  onSet(name, value) {
    if (name === 'occasionYear' && value != null && this.get('status') === 'idea') {
      this.set('status', 'planned', name);
    }
    if (name === 'status' && value === 'idea' && this.get('occasionYear') != null) {
      this.set('occasionYear', null, name);
    }
    if (name === 'status' && value === 'received' && !(this.get('receivers') || []).length) {
      this.set('receivers', [this.recorder], name);
    }
  }
}

/** What a gift's row shows. */
const GIFT_ROW = ['description', 'status', 'cost', 'people', 'occasion'];

/**
 * A gift (S7.8): within a plan the reader gives in, or direct; `start` a new one's plan,
 * people, year and status.
 * @param {{ close: (v?: any) => void, gift?: any, start?: any, fromRow?: boolean }} p
 */
export function GiftDialog({ close, gift, start, fromRow }) {
  useDialogGuide('dialog-gift');
  const self = me();
  const plans = useList('/gift-plans');
  const persons = useList('/persons');
  const hols = useList('/holidays');
  const buys = useList('/gifts/purchases');
  const who = useChoices();
  // How many of each line the gift used as saved, which it may keep (S7.8.9.1).
  const saved = useRef(/** @type {Map<string, any>} */ (new Map()));
  const f = useDraft(async (draft) => {
    if (gift) {
      const r = draft.load(GiftRec, {
        id: gift.id,
        version: gift.version,
        access: gift.access,
        ...Object.fromEntries(
          Object.keys(GiftRec.defaults).map((k) => [k, gift[k] ?? GiftRec.defaults[k]]),
        ),
        people: gift.people.map((/** @type {any} */ x) => x.id),
        transactionId: gift.paid?.transactionId ?? null,
        documentIds: gift.documents.map((/** @type {any} */ d) => d.id),
      });
      r.recorder = gift.madeBy;
      // The lines its cost is made of, saved and taken away with it (S7.8.9.3).
      const got = await api.get(`/gifts/${gift.id}/lines`);
      saved.current = new Map();
      for (const l of got.items) {
        const { id, version, giftId, lineId, quantity } = l;
        draft.load(GiftLineRec, { id, version, giftId, lineId, quantity });
        saved.current.set(lineId, quantity);
      }
      return;
    }
    const r = draft.add(GiftRec, {
      planId: start?.planId || null,
      people: start?.people || [],
      occasionYear: start?.occasionYear || null,
      status: start?.status || 'idea',
    });
    r.recorder = self.id;
  }, [gift?.id]);
  const rec = /** @type {GiftRec | undefined} */ (f.draft?.records[0]);
  const all = /** @type {any[]} */ (plans.data) || [];
  const planId = rec?.get('planId') || '';
  const plan = all.find((x) => x.id === planId);
  // The plans the reader gives in, and the one it is in now whatever it is (R3.14).
  const planOptions = /** @type {[string, string][]} */ ([
    ['', 'None: a direct gift'],
    ...all.filter((x) => x.access.writable && !x.past).map((x) => [x.id, x.title]),
    ...(gift?.planId && !all.some((x) => x.id === gift.planId && x.access.writable && !x.past)
      ? [[gift.planId, gift.planTitle || 'Its plan']]
      : []),
  ]);
  // Only its maker takes it out of its plan (S7.8.1).
  const locked = gift?.planId && gift.madeBy !== self.id
    ? `Only ${gift.madeByName}, who made it, takes it out of its plan.`
    : null;
  // A received gift's receiver who didn't record it turns on its thank-you, no more (S7.8.3).
  const thanksOnly = !!gift && !gift.access.writable && gift.status === 'received' &&
    gift.receivers.includes(self.id);
  const canWrite = !gift || gift.access.writable;
  const readWhy = thanksOnly ? `Only ${gift.madeByName}, who recorded it, changes it.` : READ_ONLY;
  const people = /** @type {any[]} */ (persons.data) || [];
  const chosen = /** @type {string[]} */ (rec?.get('people') || []);
  // Within a plan, its receivers; a direct gift, anyone the reader lists; and those the gift
  // already names, by its names for them (R3.14).
  const pool = plan
    ? plan.people.filter((/** @type {any} */ x) => plan.receivers.includes(x.id))
    : people;
  const choices = [
    ...pool.map((/** @type {any} */ x) => ({ key: x.id, label: x.name })),
    ...(gift?.people || []).filter((/** @type {any} */ x) =>
      !pool.some((/** @type {any} */ y) => y.id === x.id)
    ).map((/** @type {any} */ x) => ({ key: x.id, label: named(x) })),
  ];
  /** A plan chosen: its people only its receivers, one when it has only one (S7.8.1). */
  const choosePlan = (/** @type {string} */ v) => {
    if (!rec) return;
    rec.set('planId', v || null);
    const into = all.find((x) => x.id === v);
    if (!into) return;
    const kept = chosen.filter((x) => into.receivers.includes(x));
    rec.set(
      'people',
      kept.length || into.receivers.length !== 1 ? kept : [...into.receivers],
      'planId',
    );
    if (rec.get('status') === 'received') rec.set('status', 'idea', 'planId');
  };
  // Put into a plan, its givers will see it (S7.8.1).
  const into = plan && !locked && planId !== (gift?.planId || '')
    ? `The plan’s givers (${giverNames(plan, who).join(', ')}) will see it.`
    : null;
  const users = (who.users || []).map((u) => ({ key: u.id, label: u.name }));
  const recorder = rec?.recorder || self.id;
  const [busy, setBusy] = useState(false);
  const ids = /** @type {string[]} */ (rec?.get('documentIds') || []);
  const send = async (/** @type {FileList} */ files) => {
    setBusy(true);
    try {
      const made = await uploadAll(files);
      rec?.set('documentIds', [...ids, ...made.map((r) => r.id)]);
    } finally {
      setBusy(false);
    }
  };
  const received = rec?.get('status') === 'received';
  const fromLines = useLinesOffer(ids, saved.current);
  // Read from its row, what the row shows is left out (S12.18.6.5).
  const onRow = !!fromRow && !canWrite && !thanksOnly;
  const occasionOptions = /** @type {[string, string][]} */ ([
    ['', 'None'],
    ['birthday', 'Birthday'],
    ['wedding', 'Wedding anniversary'],
    ...(/** @type {any[]} */ (hols.data) || []).map((h) => [`holiday:${h.key}`, h.label]),
    ['custom', 'A named occasion…'],
  ]);
  if (rec?.get('occasion') && !occasionOptions.some(([k]) => k === rec.get('occasion'))) {
    occasionOptions.push([rec.get('occasion'), gift?.occasionLabel || 'An occasion']);
  }
  const planField = locked && canWrite
    ? html`
      <${Select} aria-disabled="true" data-tip=${locked} aria-description=${locked}
        value=${planId} onChange=${() => {}} options=${planOptions} />
    `
    : html`<${Select} value=${planId} onChange=${choosePlan} options=${planOptions} />`;
  return html`
    <${DraftDialog} f=${f} close=${close} what="This gift"
      saveWhy=${canWrite || thanksOnly ? null : READ_ONLY}
      title=${gift ? gift.description : 'New Gift'}
      done=${rec?.removed ? 'Gift deleted' : 'Gift saved'}
      extra=${({ save }) =>
        gift
          ? html`
            <${Action} class="btn danger" why=${canWrite ? null : readWhy}
              disabled=${save.busy} onClick=${async () => {
                if (!rec || !f.draft) return;
                if (!(await confirmAction({ title: 'Delete This Gift?' }))) return;
                f.draft.remove(rec);
                const r = await save.run().catch(() => null);
                if (r?.status !== 'saved') f.draft.unremove(rec);
              }}>Delete</${Action}><span class="spacer"></span>
          `
          : null}>
      ${rec
        ? html`
          <${Reads} why=${canWrite ? false : readWhy} row=${fromRow ? GIFT_ROW : []}>
            <${Field} label="Plan" error=${rec.error('planId')} hint=${into}>${planField}</${Field}>
            <div class="row">
              ${onRow ? null : html`
                <${Field} label=${received ? 'From' : 'For'} id="people"
                  error=${rec.error('people')}>
                  <${TagInput} value=${chosen} items=${choices}
                    onChange=${(/** @type {string[]} */ keys) => rec.set('people', keys)}
                    noun=${['person', 'people']} />
                  </${Field}>
              `}
              ${planId || onRow ? null : html`
                <${RecField} rec=${rec} name="occasion" label="Occasion"
                  options=${occasionOptions} />
              `}
            </div>
            <${RecField} rec=${rec} name="occasionName" label="Occasion name" id="occasion-name"
              placeholder="ex: Graduation" />
            <div class="row">
              <${RecField} rec=${rec} name="description" label="Description" />
              <${RecField} rec=${rec} name="occasionYear" label="Year" id="year" format=${String}
                placeholder="none: an idea" />
            </div>
            ${onRow ? null : html`
              <div class="field" data-help="status" id="x-status"><label>Status</label>
                <${Seg} label="Status" value=${rec.get('status')} onChange=${(
                  /** @type {string} */ v,
                ) => rec.set('status', v)} options=${STATUS}
                  off=${planId ? { received: 'Only a direct gift is received.' } : {}} /></div>
            `}
            ${received
              ? html`
                <${Field} label="Receivers" error=${rec.error('receivers')}>
                  <${TagInput} value=${rec.get('receivers') || []} items=${users}
                    onChange=${(/** @type {string[]} */ k) => rec.set('receivers', k)}
                    noun=${['user', 'users']}
                    locked=${{ [recorder]: 'Whoever records it is always one of them.' }} />
                  </${Field}>
              `
              : html`
                <div class="row">
                  <${RecField} rec=${rec} name="cost" label="Cost" />
                  <${Field} label="Paid with" id="paid-with" error=${rec.error('transactionId')}>
                    <${Select} value=${rec.get('transactionId') || ''} onChange=${(
                      /** @type {string} */ x,
                    ) => {
                      const t = (/** @type {any[]} */ (buys.data) || []).find((b) =>
                        b.transactionId === x
                      );
                      rec.set('transactionId', x || null);
                      if (rec.get('cost') == null && t) {
                        rec.set('cost', dec(t.amount).neg(), 'transactionId');
                      }
                      // Linking its purchase offers that purchase's year (S7.8.4); an idea has none.
                      if (t && rec.get('occasionYear') == null && rec.get('status') !== 'idea') {
                        rec.set('occasionYear', Number(t.date.slice(0, 4)), 'transactionId');
                      }
                    }} options=${[
                      ['', 'Typed, or not bought yet'],
                      ...(gift?.paid &&
                          !(/** @type {any[]} */ (buys.data) || []).some((b) =>
                            b.transactionId === gift.paid.transactionId
                          )
                        ? [[
                          gift.paid.transactionId,
                          `${gift.paid.payee || 'Purchase'} · ${date(gift.paid.date)}`,
                        ]]
                        : []),
                      ...(/** @type {any[]} */ (buys.data) || []).map((b) => [
                        b.transactionId,
                        `${b.payee || 'Purchase'} · ${date(b.date)} · ${b.accountName} ${b.amount}`,
                      ]),
                    ]} />
                    </${Field}>
                    </div>
                    <div class="toolbar" style=${{ margin: '-6px 0 10px' }}>
                      <${Action} class="btn sm" data-help="cost-from-lines"
                        why=${canWrite ? fromLines.why : readWhy} onClick=${() =>
                          fromLines.receipt && f.draft &&
                          openDialog(CostFromLinesDialog, {
                            draft: f.draft,
                            gift: rec,
                            receipt: fromLines.receipt,
                            saved: saved.current,
                          })}>Cost from Lines…</${Action}></div>
                    <${RecField} rec=${rec} name="cash" label="Given in money" />
                    <div class="row">
                      <${RecField} rec=${rec} name="store" label="Where bought" id="store" />
                      <${RecField} rec=${rec} name="link" label="Link" kind="url"
                        placeholder="ex: https://example.com/item" />
                    </div>
              `}
          </${Reads}>
          ${received
            ? html`
              <${RecField} rec=${rec} name="thankYou" label="Thank-you sent"
                readonly=${!canWrite && !thanksOnly} />
            `
            : null}
          <${Reads} why=${canWrite ? false : readWhy}>
            <${RecField} rec=${rec} name="notes" label="Notes" rows=${2} />
          </${Reads}>
          ${gift && !canWrite
            ? html`
              <div class="toolbar">
                <${Action} class="btn sm" why=${readWhy}><${Icon}
                  name="clip" /> Attach Document</${Action}></div>
            `
            : gift
            ? html`
              <div class="toolbar"><label class="btn sm" for="f-gift-files"><${Icon}
                name="clip" /> ${busy
                  ? 'Uploading…'
                  : `Attach Document${ids.length ? ` (${ids.length})` : ''}`}</label><input
                  id="f-gift-files" class="sr-only" type="file" multiple accept=${ACCEPT}
                  data-help="documents" onChange=${(/** @type {any} */ ev) => {
                    send(ev.currentTarget.files);
                    ev.currentTarget.value = '';
                  }} /></div>
            `
            : null}
        `
        : null}
    </${DraftDialog}>
  `;
}

/**
 * The receipt a gift's cost may be filled from (S7.8.9): of those kept with it, the first whose
 * lines add up and leave some line for it; else why none does, Cost from Lines… shown off with
 * it. `saved` is how many of each line the gift used as saved.
 * @param {string[]} ids @param {Map<string, any>} saved
 * @returns {{ receipt: any | null, why: string | null }}
 */
function useLinesOffer(ids, saved) {
  const [got, setGot] = useState(/** @type {any[] | null} */ (null));
  const key = ids.join();
  useEffect(() => {
    let live = true;
    Promise.all(ids.map(async (id) => {
      const [r, l] = await Promise.all([
        api.get(`/documents/${id}`),
        api.get(`/documents/${id}/lines`),
      ]);
      return { id, amount: r.amount, tax: r.tax, lines: l.items };
    })).then((x) => live && setGot(x), () => live && setGot([]));
    return () => {
      live = false;
    };
  }, [key]);
  const withLines = (got || []).filter((r) => r.lines.length);
  if (!withLines.length) return { receipt: null, why: 'No receipt with lines is attached' };
  const adding = withLines.filter((r) => addsUp(r.lines, r.tax, r.amount));
  if (!adding.length) {
    return { receipt: null, why: "The receipt's lines do not add up to its total" };
  }
  const left = adding.find((r) =>
    r.lines.some((/** @type {any} */ l) =>
      !Dec.of(l.amount).isNegative() && leftOf(l, saved.get(l.id)).gt(Dec.parse('0'))
    )
  );
  return left
    ? { receipt: left, why: null }
    : { receipt: null, why: "Every line is another gift's" };
}

/**
 * Cost from Lines… over the gift's dialog (S7.8.9, S12.15.7): the receipt's lines that are
 * left, each ticked as the gift and, on a line of several, how many of it; a discount goes with
 * the line above it, in the same share. **Done** puts the cost in the gift's draft and makes the
 * gift's lines there match what is ticked, saved with the gift, or not; **Discard** leaves the
 * draft as it was.
 * @param {{ close: (v?: any) => void, draft: import('../app/draft.js').Draft, gift: GiftRec,
 *   receipt: { id: string, tax: any, lines: any[] }, saved: Map<string, any> }} p
 */
function CostFromLinesDialog({ close, draft, gift, receipt, saved }) {
  useDialogGuide('dialog-cost-from-lines');
  const lines = receipt.lines;
  const by = followed(lines);
  const ZERO = Dec.parse('0');
  const left = (/** @type {any} */ l) => leftOf(l, saved.get(l.id));
  const own =
    () => /** @type {GiftLineRec[]} */ (draft.records.filter((/** @type {any} */ x) =>
      x instanceof GiftLineRec && x.get('giftId') === gift.id &&
      lines.some((/** @type {any} */ l) => l.id === x.get('lineId'))
    ));
  const [start] = useState(() =>
    new Map(
      own().filter((x) => !x.removed).map((x) => [x.get('lineId'), String(x.get('quantity'))]),
    )
  );
  const [picked, setPicked] = useState(() => new Map(start));
  const typed = useTyped();
  // A line is offered while some of it is left for this gift; a discount with its line.
  const shown = lines.filter((/** @type {any} */ _l, /** @type {number} */ i) => {
    const owner = lines[by[i]];
    return !Dec.of(owner.amount).isNegative() && left(owner).gt(ZERO);
  });
  const discount = (/** @type {any} */ l) => Dec.of(l.amount).isNegative();
  /** @param {any} l */
  const problem = (l) => {
    const q = picked.get(l.id);
    if (q == null) return null;
    // A blank is missing, its one problem; a value given is checked (R3.11).
    if (q === '') return 'This field is required.';
    if (!Dec.of(q).gt(ZERO)) return 'Must be more than none.';
    return Dec.of(q).gt(left(l)) ? `At most ${left(l)}: the rest is another gift's.` : null;
  };
  const cost = giftCost(lines, new Map([...picked].map(([k, v]) => [k, v || '0'])), receipt.tax);
  const changed = () =>
    picked.size !== start.size || [...picked].some(([k, v]) => start.get(k) !== v);
  const done = () => {
    if (shown.some((/** @type {any} */ l) => problem(l))) return false;
    if (picked.size) gift.set('cost', cost.cost);
    for (const x of own()) {
      const q = picked.get(x.get('lineId'));
      if (q == null) {
        if (!x.removed) draft.remove(x);
        continue;
      }
      if (x.removed) draft.unremove(x);
      x.set('quantity', q);
    }
    for (const [lineId, quantity] of picked) {
      if (!own().some((x) => x.get('lineId') === lineId)) {
        draft.add(GiftLineRec, { giftId: gift.id, lineId, quantity });
      }
    }
    close(true);
    return true;
  };
  return html`
    <${Dialog} title="Cost from Lines" wide close=${() => close(null)} changed=${changed}
      save=${() => Promise.resolve(done())} onSubmit=${() => done()} footer=${html`
        <button type="button" class="btn" data-cancel>Discard</button>
        <button class="btn primary">Done</button>
      `}>
      <div data-help="tick" id="x-tick">
        <${ListGrid} label="Lines left" name="gift-lines" rows=${shown} readonly=${false}
          rowKey=${(/** @type {any} */ l) => l.id}
          selection=${{ all: false, ids: new Set(picked.keys()) }}
          canTick=${(/** @type {any} */ l) => !discount(l)}
          onSelect=${(/** @type {any} */ sel) => {
            const next = new Map();
            for (const l of shown) {
              if (discount(l) || !isTicked(sel, l.id)) continue;
              next.set(l.id, picked.get(l.id) ?? String(left(l)));
            }
            setPicked(next);
          }}
          columns=${[
            {
              id: 'description',
              header: 'Description',
              grow: true,
              min: 160,
              cell: (/** @type {any} */ l) => (discount(l) ? `↳ ${l.description}` : l.description),
            },
            {
              id: 'left',
              header: 'Left',
              width: 70,
              num: true,
              help: 'qty',
              cell: (/** @type {any} */ l) => (discount(l) ? '' : String(left(l))),
            },
            {
              id: 'qty',
              header: 'Qty',
              width: 90,
              num: true,
              help: 'qty',
              cell: (/** @type {any} */ l) => picked.get(l.id) ?? '',
              edit: {
                can: (/** @type {any} */ l) =>
                  !discount(l) && picked.has(l.id) && Dec.of(l.quantity).gt(Dec.parse('1')),
                draw: (/** @type {any} */ l) =>
                  html`
                    <${NumberInput} aria-label=${`How many of ${l.description}`}
                      value=${typed.has(l.id) ? typed.get(l.id) : picked.get(l.id)}
                      onChange=${(/** @type {string | null} */ v) => typed.set(l.id, v ?? '')} />
                  `,
                keep: (/** @type {any} */ l) => {
                  if (!typed.has(l.id)) return;
                  const v = typed.take(l.id);
                  setPicked((was) => new Map(was).set(l.id, v));
                },
                drop: (/** @type {any} */ l) => typed.take(l.id),
                error: (/** @type {any} */ l) => problem(l),
              },
            },
            {
              id: 'amount',
              header: 'Amount',
              width: 100,
              num: true,
              cell: (/** @type {any} */ l) => html`<${Amt} v=${String(l.amount)} />`,
            },
          ]} />
      </div>
      <div data-help="cost" id="x-cost" role="status">
        <div class="list-item small"><span class="grow">Lines</span><${Amt} v=${String(
          cost.lines,
        )} /></div>
        <div
          class="list-item small"><span class="grow">Share of the tax</span><${Amt} v=${String(
            cost.tax,
          )} /></div>
        <div class="list-item"><b class="grow">Cost</b><b><${Amt} v=${String(
          cost.cost,
        )} /></b></div>
      </div>
      </${Dialog}>
  `;
}

/**
 * The plan a gift dialog opened from a plan starts in: within it, for its one receiver, or the
 * one Add was pressed for; planned for `year` when given (an occasion coming up), else an idea.
 * @param {any} plan @param {{ people?: string[], year?: number }} [o]
 */
export const within = (plan, o = {}) => ({
  planId: plan.id,
  people: o.people || (plan.receivers.length === 1 ? [...plan.receivers] : []),
  occasionYear: o.year || null,
  status: o.year ? 'planned' : 'idea',
});

/** @param {any} row */
export const openPlan = (row) => openDialog(PlanDialog, { plan: row });
