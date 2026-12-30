// Gifts' small parts (requirements S7.7, S7.8, S10.10): a gift's status, a person named, who may
// give, a birthday typed, and the plan a gift starts in. A module of its own, without the gift,
// plan and person dialogs, so a screen that names them loads no dialog (S17.3.4).
import { html } from '../app/html.js';
import { useApi } from '../app/hooks.js';
import { problems } from '../kit/amount.js';
import { birthdayText, readBirthday } from '../kit/dates.js';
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
 * @param {import('../app/draft.js').Record} rec
 */
export function birthdayError(rec) {
  const all = ['birthday', 'birthMonth', 'birthDay', 'birthYear'].map((f) => rec.error(f));
  const said = /** @type {import('../kit/amount.js').Words[]} */ (all.filter(Boolean));
  return said.length ? problems(said) : null;
}

/** @param {string} prefix */
export const asFields = (/** @type {any} */ v, /** @type {string} */ prefix) =>
  Object.fromEntries(
    Object.entries(v).map(([k, x]) => [prefix + k[0].toUpperCase() + k.slice(1), x]),
  );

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
