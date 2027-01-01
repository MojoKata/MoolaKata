/// <reference lib="deno.ns" />
// Editing records (requirements S12.15, S17.3.9): what a draft sends, puts back and saves.
import {
  canAdd,
  countedIds,
  Draft,
  idMaker,
  isId,
  KeyedRecord,
  READ_ONLY,
  Record,
  typeOf,
  whyNot,
  whyNotAdd,
  whyRead,
} from '../app/draft.js';
import { awayFrom, fieldWords, plainSaid, refusal } from '../kit/amount.js';
import { Dec } from '../kit/dec.js';
import * as msg from '../kit/words.js';
import { equal, truthy } from '../kit/tests/assert.js';

const NOW = Date.UTC(2026, 9, 28, 14, 5);

class Txn extends Record {
  /** @override */
  static prefix = 'Txn';
  /** @override */
  static fields = {
    kind: { type: 'choice', choices: ['buy', 'transfer-in'] },
    amount: { type: 'money' },
    payee: { type: 'text', nullable: true },
    costBasis: { type: 'money', nullable: true },
    tags: { type: 'list', items: { type: 'text' }, set: true },
  };
  /** @override */
  static defaults = {
    kind: 'buy',
    amount: Dec.parse('0.00'),
    payee: null,
    costBasis: null,
    tags: [],
  };
  /** @override */
  static rules = {
    costBasis: { when: (/** @type {Txn} */ r) => r.get('kind') === 'transfer-in', otherwise: null },
  };
}

class Split extends Record {
  /** @override */
  static prefix = 'Split';
  /** @override */
  static fields = { transactionId: { type: 'ref', prefix: 'Txn' }, amount: { type: 'money' } };
  /** @override */
  static ownedBy = ['transactionId'];
}

const read = () => ({
  id: 'Txn_01k8nfgq4g0000000000000000',
  version: 3,
  kind: 'transfer-in',
  amount: Dec.parse('42.00'),
  payee: 'Broker',
  costBasis: Dec.parse('30.00'),
  tags: ['a', 'b'],
});

/** A draft whose saves are kept, with ids that repeat. @param {any} [answer] */
function draft(answer = { saved: [] }) {
  /** @type {any[]} */
  const sent = [];
  const d = new Draft({
    newId: countedIds(() => NOW),
    post: (body, key) => {
      sent.push({ body, key });
      if (answer instanceof Error) return Promise.reject(answer);
      return Promise.resolve(answer);
    },
  });
  return { d, sent };
}

Deno.test('values compare as values: 42 and 42.00 are the same amount', () => {
  const money = typeOf({ type: 'money' });
  truthy(money.equal(Dec.parse('42'), Dec.parse('42.00'), { type: 'money' }));
  equal(money.parse('$1,234.5', { type: 'money' }), { value: Dec.parse('1234.5') });
  truthy('error' in money.parse('1.234', { type: 'money' }), 'three places refused');
  equal(money.parse('(12.00)', { type: 'money' }), { value: Dec.parse('-12.00') });
  truthy('error' in typeOf({ type: 'int' }).parse('', { type: 'int' }), 'required');
  equal(typeOf({ type: 'int', nullable: true }).parse('', { type: 'int', nullable: true }), {
    value: null,
  });
});

Deno.test('a dialog saved untouched sends nothing', async () => {
  const { d, sent } = draft();
  const t = d.load(Txn, read());
  t.set('amount', Dec.parse('42'));
  t.input('payee', 'Broker');
  equal(d.changed, false);
  equal(d.ops(), []);
  equal(await d.save(), { status: 'saved', saved: [] });
  equal(sent.length, 0);
});

Deno.test('only what changed is sent, and set back it is unchanged again', () => {
  const { d } = draft();
  const t = d.load(Txn, read());
  t.input('amount', '50');
  equal(d.ops(), [{
    op: 'update',
    entity: 'Txn',
    id: t.id,
    version: 3,
    fields: { amount: Dec.parse('50') },
  }]);
  t.input('amount', '42.00');
  equal(t.changed, false);
  t.set('payee', 'Other');
  t.revert('payee');
  equal(t.get('payee'), 'Broker');
  equal(d.changed, false);
});

Deno.test('a set is sent as what to add and take away', () => {
  const { d } = draft();
  const t = d.load(Txn, read());
  t.set('tags', ['b', 'c']);
  equal(t.changes(), { tags: { add: ['c'], remove: ['a'] } });
  t.set('tags', ['b', 'a']);
  equal(t.changed, false, 'the same set in another order');
});

Deno.test('an edit a rule makes is put back with the edit that caused it', () => {
  const { d } = draft();
  const t = d.load(Txn, read());
  t.set('kind', 'buy');
  equal(t.get('costBasis'), null, 'the rule cleared it');
  equal(t.applies('costBasis'), false);
  equal(Object.keys(t.changes()).sort(), ['costBasis', 'kind']);
  t.revert('kind');
  equal(t.get('costBasis'), Dec.parse('30.00'));
  equal(t.changed, false);
});

Deno.test('a field that does not read keeps why, unrefused until Save, and the last value that did', () => {
  const { d } = draft();
  const t = d.load(Txn, read());
  equal(t.input('amount', '12.3.4'), false);
  equal(t.error('amount'), null, 'not refused while it is typed');
  truthy(t.unreadWhy('amount'));
  equal(t.get('amount'), Dec.parse('42.00'));
  t.refuseUnread();
  equal(t.error('amount'), t.unreadWhy('amount'), 'refused at Save, at the field');
  t.input('amount', '12.3');
  equal(t.error('amount'), null, 'a change clears the refusal');
  t.input('amount', '12.30');
  equal(t.unreadWhy('amount'), null);
});

Deno.test('new records take ids made here, and refer to each other before any is saved', () => {
  const { d } = draft();
  const t = d.add(Txn, { amount: Dec.parse('10.00') });
  const s = d.add(Split, { transactionId: t.id, amount: Dec.parse('4.00') });
  truthy(isId(t.id, 'Txn') && isId(s.id, 'Split'));
  const ops = d.ops();
  equal(ops.map((o) => o.op), ['create', 'create']);
  equal(ops[1].fields, { transactionId: t.id, amount: Dec.parse('4.00') });
  equal(ops[0].fields.kind, 'buy', 'defaults are sent with a new record');
});

Deno.test('deleting a record deletes what it owns, and bringing it back brings them back', () => {
  const { d } = draft();
  const t = d.load(Txn, read());
  const s = d.load(Split, {
    id: 'Split_01k8nfgq4g0000000000000001',
    version: 1,
    transactionId: t.id,
    amount: Dec.parse('1.00'),
  });
  d.remove(t);
  truthy(s.removed);
  equal(d.ops().map((o) => [o.op, o.id]), [['delete', t.id]], 'its parts go with it there too');
  d.unremove(t);
  equal(s.removed, false);
  equal(d.ops(), []);
});

Deno.test('a checkpoint puts back what a dialog opened from a dialog changed', () => {
  const { d } = draft();
  const t = d.load(Txn, read());
  t.set('payee', 'Kept');
  const m = d.mark();
  t.set('amount', Dec.parse('1.00'));
  d.add(Split, { transactionId: t.id, amount: Dec.parse('1.00') });
  truthy(d.changedSince(m));
  d.rollback(m);
  equal(d.changedSince(m), false);
  equal(t.get('payee'), 'Kept');
  equal(t.get('amount'), Dec.parse('42.00'));
  equal(d.records.length, 1);
});

const TXN = 'Txn_01k8nfgq4g0000000000000000';
/** A 409 asking the questions given, each by its record and code (S13.8.11.5). @param {string[]} codes */
function asking(...codes) {
  return Object.assign(new Error('Save not made: it needs your confirmation'), {
    status: 409,
    code: 'confirmation-needed',
    body: {
      confirm: codes.map((code) => ({
        recordId: TXN,
        code,
        text: '…? …',
        answers: [{ code: 'answer.change-it', text: 'Change It' }],
      })),
    },
    errors: [],
  });
}
/** @param {string} code */
const answered = (code) => ({ recordId: TXN, code, answer: 'answer.change-it' });

Deno.test('questions are answered by record and code, and a retry keeps its key', async () => {
  const { d, sent } = draft(asking('question.filed-gains-changed'));
  d.load(Txn, read()).set('payee', 'New');
  const o = await d.save();
  equal(o.status, 'asks');
  equal(o.status === 'asks' && o.asks.map((/** @type {any} */ a) => a.code), [
    'question.filed-gains-changed',
  ]);
  equal((await d.save()).status, 'asks');
  equal(sent[0].key, sent[1].key, 'the same ops keep their key');
  equal(sent[0].body.confirmation, [], 'nothing answered yet');
  d.answer([answered('question.filed-gains-changed')]);
  d.post = (body, key) => (sent.push({ body, key }), Promise.resolve({ saved: [{ id: 'x' }] }));
  equal((await d.save()).status, 'saved');
  equal(sent[2].body.confirmation, [answered('question.filed-gains-changed')]);
  truthy(sent[2].key !== sent[1].key, 'other ops, another key');
});

Deno.test('a second round sends the first answers with its own', async () => {
  const { d, sent } = draft(asking('question.reconciled-changed'));
  d.load(Txn, read()).set('payee', 'New');
  await d.save();
  d.answer([answered('question.reconciled-changed')]);
  d.post = (
    body,
    key,
  ) => (sent.push({ body, key }), Promise.reject(asking('question.picks-dropped')));
  const o = await d.save();
  equal(o.status === 'asks' && o.asks.map((/** @type {any} */ a) => a.code), [
    'question.picks-dropped',
  ], 'only the new question');
  d.answer([answered('question.picks-dropped')]);
  equal(d.answers(), [answered('question.reconciled-changed'), answered('question.picks-dropped')]);
});

Deno.test('the answers are dropped when the draft changes', async () => {
  const { d, sent } = draft(asking('question.reconciled-changed'));
  const t = d.load(Txn, read());
  t.set('payee', 'New');
  await d.save();
  d.answer([answered('question.reconciled-changed')]);
  t.set('payee', 'Newer');
  equal(d.answers(), [], 'asked of other changes');
  await d.save();
  equal(sent.at(-1)?.body.confirmation, []);
  // Saved since with other changes, they are gone: set back, they are answered again.
  t.set('payee', 'New');
  equal(d.answers(), []);
});

Deno.test('a refusal lands on its record and field; a stale version saves nothing', async () => {
  const refused = Object.assign(new Error('Nothing was saved.'), {
    status: 422,
    code: 'save-refused',
    errors: [
      { id: 'Txn_01k8nfgq4g0000000000000000', field: 'amount', message: 'Too much.' },
      { field: null, message: 'Something else.' },
    ],
  });
  const { d } = draft(refused);
  const t = d.load(Txn, read());
  t.set('amount', Dec.parse('9.00'));
  equal((await d.save()).status, 'refused');
  equal(t.error('amount'), 'Too much.');
  equal(d.formError, 'Something else.');
  d.post = () => Promise.reject(Object.assign(new Error('stale'), { status: 412 }));
  equal(await d.save(), { status: 'stale' });
});

Deno.test("a save's refusals replace the last one's (S12.15.4)", async () => {
  const no = (/** @type {any} */ field, /** @type {string} */ message) =>
    Object.assign(new Error('Nothing was saved.'), {
      status: 422,
      errors: [{ id: 'Txn_01k8nfgq4g0000000000000000', field, message }],
    });
  const { d } = draft(no(null, 'Shared with you to read only.'));
  const t = d.load(Txn, read());
  t.set('amount', Dec.parse('9.00'));
  await d.save();
  equal(t.refusals, [{ field: null, message: 'Shared with you to read only.' }]);
  d.post = () => Promise.reject(no('payee', 'Name the payee.'));
  await d.save();
  equal(t.refusals, [{ field: 'payee', message: 'Name the payee.' }], 'the last one alone');
  equal(t.error('payee'), 'Name the payee.', 'drawn at its field');
  d.post = () => Promise.resolve({ saved: [] });
  await d.save();
  equal(t.refusals, [{ field: 'payee', message: 'Name the payee.' }], 'at its field until changed');
});

Deno.test('each refused save is counted, so a dialog in tabs brings one forward (S1.10.6)', async () => {
  const refused = Object.assign(new Error('Nothing was saved.'), {
    status: 422,
    errors: [{ id: 'Txn_01k8nfgq4g0000000000000000', field: 'amount', message: 'Too much.' }],
  });
  const { d } = draft(refused);
  const t = d.load(Txn, read());
  equal(d.refusedSaves, 0);
  t.set('amount', Dec.parse('9.00'));
  await d.save();
  await d.save();
  equal(d.refusedSaves, 2, 'refused by the server, each time');
  t.input('amount', '1.2.3');
  await d.save();
  equal(d.refusedSaves, 3, 'or before it is sent');
  t.input('amount', '9.00');
  d.post = () => Promise.reject(Object.assign(new Error('stale'), { status: 412 }));
  await d.save();
  d.post = () => Promise.resolve({ saved: [] });
  await d.save();
  equal(d.refusedSaves, 3, 'a stale or saved one is no refusal');
});

Deno.test('ids sort by when they were made, and repeat when counted', () => {
  let now = NOW;
  const make = idMaker({ now: () => now });
  const a = make('Txn'), b = make('Txn');
  now += 5;
  const c = make('Txn');
  truthy(a < b && b < c, 'in the order made');
  truthy(isId(a, 'Txn') && !isId(a, 'Split') && !isId('Txn_0', 'Txn'));
  const one = countedIds(() => NOW), two = countedIds(() => NOW);
  equal(one('Txn'), two('Txn'));
  truthy(one('Txn') !== two('Split'));
});

Deno.test('what is typed stays in its field while it is edited', () => {
  const { d } = draft();
  const t = d.load(Txn, read());
  equal(t.shown('amount'), '42.00');
  t.input('amount', '12.');
  equal(t.shown('amount'), '12.', 'kept as typed, even before it reads');
  t.input('amount', '12.5');
  equal([t.shown('amount'), t.get('amount')], ['12.5', Dec.parse('12.5')]);
  t.revert('amount');
  equal(t.shown('amount'), '42.00');
  t.input('amount', '9');
  t.set('amount', Dec.parse('7.00'));
  equal(t.shown('amount'), '7.00', 'a value set by code shows as that value');
});

Deno.test('typed text set into several fields keeps why it does not read until Save', () => {
  const { d } = draft();
  const t = d.load(Txn, read());
  const both = (/** @type {string} */ x) =>
    /^\d+$/.test(x) ? { value: { memo: x } } : { error: 'Digits, please.' };
  equal(t.inputAs('memo-key', 'abc', both), false);
  equal([t.error('memo-key'), t.unreadWhy('memo-key')], [null, 'Digits, please.']);
  t.refuseUnread();
  equal(t.error('memo-key'), 'Digits, please.');
  equal(t.inputAs('memo-key', '12', both), true);
  equal([t.error('memo-key'), t.unreadWhy('memo-key'), t.get('memo')], [null, null, '12']);
});

Deno.test('text that does not read yet is a change, and is never sent', async () => {
  const { d, sent } = draft();
  const t = d.load(Txn, read());
  t.input('amount', '12.3.4');
  equal(d.changed, true, 'asked about before it is discarded');
  equal(d.ops(), []);
  equal((await d.save()).status, 'refused');
  equal(d.formError, msg.text('draft-fields-invalid'), 'said in the bar');
  truthy(t.error('amount'), 'and refused at the field');
  equal(sent.length, 0);
  t.revert('amount');
  equal(d.changed, false);
});

Deno.test('a fingerprint tells the same changes from others', () => {
  const { d } = draft();
  const t = d.load(Txn, read());
  const none = d.fingerprint();
  t.set('payee', 'Bank');
  const one = d.fingerprint();
  truthy(one !== none);
  t.set('payee', 'Broker');
  equal(d.fingerprint(), none, 'set back, the same as untouched');
  t.input('amount', '42.0');
  equal(d.fingerprint(), none, '42.0 and 42.00 are the same amount');
});

Deno.test('a new record a form starts with is unchanged until edited, and still made', () => {
  const { d } = draft();
  const t = d.add(Txn, { payee: 'Shop' });
  t.input('amount', '−12.50');
  d.settle();
  equal(d.changed, false, 'an Add dialog left untouched closes without asking');
  equal(d.ops().map((o) => o.op), ['create'], 'saved, it is made');
  t.set('payee', 'Market');
  equal(d.changed, true);
  d.revertAll();
  equal(t.get('payee'), 'Shop', 'put back to where the form started, not taken away');
  equal(d.records.length, 1);
  equal(String(t.get('amount')), '-12.50', 'the minus sign reads as a minus');
});

Deno.test('a list of words is typed with commas between', () => {
  const { d } = draft();
  const t = d.load(Txn, read());
  t.input('tags', 'b, a, ');
  equal(d.changed, false, 'the same set, typed in another order');
  t.input('tags', 'a, c');
  equal(t.changes().tags, { add: ['c'], remove: ['b'] });
});

Deno.test('a new record is sent after the new records it refers to', () => {
  const { d } = draft();
  const s = d.add(Split, { amount: Dec.parse('1.00') });
  const t = d.add(Txn, { payee: 'Shop' });
  s.set('transactionId', t.id);
  equal(d.ops().map((o) => o.id), [t.id, s.id]);
});

Deno.test('a record keeps the access it was read with beside its fields, never among them', () => {
  const access = {
    mine: false,
    writable: true,
    deletable: true,
    shareable: false,
    configurable: false,
  };
  const r = new Record('Txn_1', { payee: 'Shop', access }, { state: 'read' });
  equal(r.access, access);
  equal(r.get('access'), undefined);
  r.set('payee', 'Store');
  equal(Object.keys(r.changes()), ['payee']);
  equal(Object.keys(r.snapshot().data), ['payee']);
  equal(Object.isFrozen(r.access), true);
  equal(new Record('Txn_2', { payee: 'New' }, { state: 'new' }).access, null);
});

Deno.test('Add is offered as the server will judge it: the parent holds what its rule asks', () => {
  const held = (/** @type {object} */ o) => ({
    access: {
      mine: false,
      writable: false,
      deletable: false,
      shareable: false,
      configurable: false,
      ...o,
    },
  });
  const Txn = { prefix: 'Txn' }, BookAccount = { prefix: 'TxBkA' }, Link = { prefix: 'DcLnk' };
  equal(canAdd(Txn, held({ writable: true })), true);
  equal(canAdd(Txn, held({})), false);
  equal(canAdd(Txn, null), false);
  equal(canAdd(BookAccount, held({ writable: true })), false); // what a book counts: configurable
  equal(canAdd(BookAccount, held({ writable: true, configurable: true })), true);
  equal(canAdd({ prefix: 'AcShr' }, held({ writable: true, shareable: true })), true);
  equal(canAdd({ prefix: 'Acct' }, null), true);
  equal(canAdd({ prefix: 'Setng' }, null), false);
  equal(canAdd({ prefix: 'Setng' }, null, { admin: true }), true);
  const both = { documentId: held({ writable: true }), itemId: held({ writable: true }) };
  equal(canAdd(Link, both), true);
  equal(canAdd(Link, { ...both, itemId: held({}) }), false);
  let thrown = false;
  try {
    canAdd({ prefix: 'Rltn' }, null);
  } catch {
    thrown = true;
  }
  equal(thrown, true);
});

Deno.test('an action off says why: read only, a permission lacking, or none to give', () => {
  const read = { access: { writable: false, shareable: false, deletable: false } };
  const mine = { access: { writable: true, shareable: true, deletable: true, configurable: true } };
  equal([whyRead(mine), whyRead(read), whyRead(null)], [null, READ_ONLY, READ_ONLY]);
  equal(whyNot(read, 'shareable'), 'Only its owner shares it');
  equal(whyNot(read, 'deletable'), 'Only its owner deletes it');
  equal(whyNot(read, 'configurable'), 'Only its owner changes its settings');
  equal(whyNot(read, 'writable'), READ_ONLY);
  equal(whyNot(mine, 'shareable'), null);
  equal(whyNot(read, 'something-else'), READ_ONLY, 'a permission with no words of its own');
});

Deno.test("a refusal at a field nothing drew is the form's to show (S12.15.4)", () => {
  const { d } = draft();
  const t = d.add(Txn, { payee: 'Shop' });
  equal(t.error('payee'), null, 'drawn: its field asks for its refusal');
  t.refuse('payee', 'Name the payee.');
  t.refuse('costBasis', 'Only the owner sets it.');
  t.refuse(null, 'The record as a whole.');
  equal(t.unshown(), [
    { field: 'costBasis', message: 'Only the owner sets it.' },
    { field: null, message: 'The record as a whole.' },
  ], "one at no field is the form's too, until something draws it");
  equal(t.error('costBasis'), 'Only the owner sets it.');
  equal(
    t.unshown(),
    [{ field: null, message: 'The record as a whole.' }],
    'once drawn, its field shows it',
  );
  equal(t.error(null), 'The record as a whole.');
  equal(t.unshown(), [], 'drawn by the component itself');
  const u = d.add(Txn, { payee: 'Other' });
  u.refuse('amount', 'Not a number.');
  u.refuse(null, 'Shared with you to read only.');
  equal(u.refusals, [
    { field: 'amount', message: 'Not a number.' },
    { field: null, message: 'Shared with you to read only.' },
  ], 'read without drawing them');
  equal(u.unshown().length, 2, 'reading them so draws none of them');
  equal(u.errors.length, 2);
  equal(u.unshown(), [], 'what draws them all shows them');
});

/**
 * A refusal as the server sends one, made from the browser's own table: its words, pieces and
 * values (S17.3.11).
 * @param {string} code @param {{ [name: string]: any }} [values] @param {string | null} [field]
 */
const refusalOf = (code, values = {}, field = null) => ({
  field,
  code,
  message: msg.text(code, values),
  parts: msg.parts(code, values),
  values,
});

/** The pieces' subject, as a message away from its field says it. @param {any} w */
const subjectOf = (w) => (typeof w === 'string' ? null : w.parts?.[0]?.parts?.[0] ?? null);

Deno.test('a refusal away from its field says its field as its subject (S12.15.4)', () => {
  const at = (/** @type {string} */ field, labels = {}) =>
    subjectOf(awayFrom(refusalOf('whole-unread', {}, field), labels));
  equal(at('description'), 'Description', "the field's words, its first letter a capital");
  equal(at('toDate'), 'To date', 'the field words, where the screen names it no other way');
  equal(at('builtOn', { builtOn: 'Built on' }), 'Built on', 'the label the screen uses');
  equal(at('inputs.people.0.personId', { personId: 'Person' }), 'Person', 'by its last part');
  const away = /** @type {any} */ (awayFrom(refusalOf('whole-unread', {}, 'groupIds')));
  equal(away.parts.slice(1), msg.parts('whole-unread').slice(1), 'the rest as it is');
  equal(plainSaid(away).startsWith('Group'), true, 'its text made from its pieces');
  const least = {
    text: 'At least $500.00.',
    parts: ['At least ', { value: 'a', text: '$500.00', type: 'money' }, '.'],
    values: { a: 500 },
  };
  const amount = /** @type {any} */ (awayFrom({ field: 'amount', message: least }));
  equal(amount, least, 'words with no subject as they are');
  equal(
    awayFrom({ field: 'username', message: 'Only an admin changes a username.' }),
    'Only an admin changes a username.',
    'a refusal of an action, with no subject, as it is',
  );
  equal(
    awayFrom({ field: null, message: refusal(refusalOf('whole-unread')) }),
    refusal(refusalOf('whole-unread')),
    'one of no field as it is',
  );
  equal(
    ['inputs.people.0.personId', 'tagIds', 'pay-day', 'snake_case', 'lumps.2.date'].map(fieldWords),
    [['inputs', 'people', 'person'], ['tag'], ['pay', 'day'], ['snake', 'case'], ['lumps', 'date']],
  );
});

Deno.test('several problems at a field are said together, one an item (S12.15.4)', async () => {
  const id = 'Txn_01k8nfgq4g0000000000000000';
  const tooLong = refusalOf('places-too-many', { n: 2 }, 'payee');
  const spaces = refusalOf('chars-no-spaces', {}, 'payee');
  const refused = Object.assign(new Error('Save not made: some changes are not accepted'), {
    status: 422,
    code: 'save-refused',
    errors: [
      { id, ...tooLong },
      { id, ...spaces },
      { id, field: 'amount', message: 'Must be more than zero.' },
      { field: null, message: 'Not now.' },
      refusalOf('draft-date-unread', {}, 'when'),
    ],
  });
  const { d } = draft(refused);
  const t = d.load(Txn, read());
  t.set('amount', Dec.parse('9.00'));
  equal((await d.save()).status, 'refused');
  const payee = /** @type {any} */ (t.error('payee'));
  equal(payee.list, [refusal(tooLong), refusal(spaces)], 'both, as found');
  equal(plainSaid(payee), `${tooLong.message}; ${spaces.message}`, 'read one after the other');
  equal(t.error('amount'), 'Must be more than zero.', 'one alone as it is');
  const bar = /** @type {any} */ (d.formError).list;
  equal(bar[0], 'Not now.', 'those of no record in the bar');
  equal(subjectOf(bar[1]), 'When', 'each with its field as its subject');
  const away = /** @type {any} */ (awayFrom({ field: 'payee', message: payee }));
  equal(away.list.map(subjectOf), ['Payee', 'Payee'], 'a list away from its field: each item');
});

Deno.test('an Add off says why canAdd refuses it', () => {
  const read = { access: { writable: false, configurable: false, shareable: false } };
  const mine = { access: { writable: true, configurable: true, shareable: true } };
  equal([whyNotAdd('Anchr', mine), whyNotAdd('Anchr', read)], [null, READ_ONLY]);
  equal(whyNotAdd('TxBkA', read), 'Only its owner changes its settings');
  equal(whyNotAdd('AcShr', read), 'Only its owner shares it');
  equal(canAdd('Anchr', mine), true);
  equal([whyNotAdd('Setng', {}), whyNotAdd('Setng', {}, { admin: true })], [
    'Only admins can',
    null,
  ]);
  equal(whyNotAdd('Rmbrs', { spendingId: mine, paybackId: read }), READ_ONLY, 'each it needs');
  equal(whyNotAdd('Rmbrs', { spendingId: mine, paybackId: mine }), null);
});

Deno.test('a setting refused at its key is its value, named by its screen label away from it (S12.15.4)', () => {
  class SettingRec extends KeyedRecord {
    /** @override */
    static prefix = 'Setng';
    /** @override */
    static fields = { key: { type: 'text' }, value: { type: 'text', nullable: true } };
    /** @override */
    static labels = { bitcoinSource: 'Explorer or node' };
  }
  const { d } = draft();
  const at = (/** @type {string} */ key, /** @type {string} */ id) =>
    d.load(SettingRec, { id, version: 1, key, value: 'x' });
  const r = at('bitcoinSource', 'Setng_01k8nfgq4g0000000000000000');
  r.refuse('bitcoinSource', 'Only with dev mode’s stubs (--stubs).');
  equal(r.error('value'), 'Only with dev mode’s stubs (--stubs).', 'shown at its value');
  equal(r.labels().value, 'Explorer or node', 'the label its screen shows, never [value]');
  equal(
    subjectOf(awayFrom(refusalOf('whole-unread', {}, 'value'), r.labels())),
    'Explorer or node',
    'its label, as the subject',
  );
  const other = at('smtpPort', 'Setng_01k8nfgq4g0000000000000001');
  equal(other.labels().value, 'smtp port', 'a key with no label of its own: its words');
});
