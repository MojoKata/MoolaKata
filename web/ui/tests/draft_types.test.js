/// <reference lib="deno.ns" />
// What each type of field reads from what is typed (requirements S12.18): a yes or no, a
// choice, a reference, a list, any JSON; and a draft's records taken away, put back and
// checked against a checkpoint (S12.15, S12.15.7).
import { countedIds, Draft, Record, typeOf, TYPES } from '../app/draft.js';
import { equal, truthy } from '../kit/tests/assert.js';
import * as msg from '../kit/words.js';

const NOW = Date.UTC(2026, 9, 28, 14, 5);

class Line extends Record {
  /** @override */
  static prefix = 'Line';
  /** @override */
  static fields = {
    name: { type: 'text' },
    parentId: { type: 'ref', prefix: 'Line', nullable: true },
  };
  /** @override */
  static ownedBy = ['parentId'];
}

const draft = () => new Draft({ newId: countedIds(() => NOW), post: () => Promise.resolve({}) });

Deno.test('a yes or no reads true or false, and nothing else', () => {
  const t = typeOf({ type: 'bool' });
  const spec = { type: 'bool' };
  equal(t.parse('true', spec), { value: true });
  equal(t.parse('false', spec), { value: false });
  equal(t.parse('maybe', spec), { error: msg.said('draft-bool-unread') });
  equal([t.format(true, spec), t.format(false, spec)], ['true', 'false']);
});

Deno.test('a choice is one of its list; a reference an id of its kind', () => {
  const choice = { type: 'choice', choices: ['a', 'b'] };
  equal(typeOf(choice).parse('b', choice), { value: 'b' });
  equal(typeOf(choice).parse('c', choice), { error: msg.said('draft-not-listed') });
  const open = { type: 'choice' };
  equal(typeOf(open).parse('a', open), { error: msg.said('draft-not-listed') });
  const ref = { type: 'ref', prefix: 'Acct' };
  equal(typeOf(ref).parse('Bdgt_01m8ma166yeaaaaaaaaaaaaaaa', ref), {
    error: msg.said('draft-not-an-id'),
  });
  const any = { type: 'ref' };
  equal(typeOf(any).parse('nonsense', any), { error: msg.said('draft-not-an-id') });
});

Deno.test('a whole number is digits only', () => {
  const int = { type: 'int' };
  equal(typeOf(int).parse('12', int), { value: 12 });
  equal(typeOf(int).parse('1.5', int), { error: msg.text('whole-unread') });
});

Deno.test('a list of words is typed with commas; any other list is chosen', () => {
  const words = { type: 'list', items: { type: 'text' } };
  equal(typeOf(words).parse(' a, b ,, c', words), { value: ['a', 'b', 'c'] });
  const ids = { type: 'list', items: { type: 'ref' } };
  equal(typeOf(ids).parse('x', ids), { error: msg.said('draft-not-typed') });
  // A list whose items aren't declared compares and sends them as JSON.
  const bare = { type: 'list' };
  truthy(typeOf(bare).equal([{ a: 1 }], [{ a: 1 }], bare));
  truthy(!typeOf(bare).equal([{ a: 1 }], [{ a: 2 }], bare));
  equal(typeOf(bare).wire([{ a: 1 }], bare), [{ a: 1 }]);
  equal(TYPES.list.format(null, bare), '');
});

Deno.test('JSON reads as JSON, and anything else is refused', () => {
  const json = { type: 'json' };
  equal(typeOf(json).parse('{"a": [1]}', json), { value: { a: [1] } });
  equal(typeOf(json).parse('{a', json), { error: msg.said('draft-invalid') });
});

Deno.test('a record taken away twice is taken away once, its own with it', () => {
  const d = draft();
  const top = d.add(Line, { name: 'top' });
  const kid = d.add(Line, { name: 'kid', parentId: top.id });
  d.remove(top);
  d.remove(top);
  equal([top.removed, kid.removed, kid.removedBy], [true, true, top.id]);
  d.unremove(top);
  equal([top.removed, kid.removed], [false, false]);
});

Deno.test('Revert All drops what was made since, and brings back what was taken away', () => {
  const d = draft();
  const kept = d.load(Line, { id: 'Line_01m8ma166yeaaaaaaaaaaaaaaa', version: 1, name: 'kept' });
  d.settle();
  d.remove(kept);
  const made = d.add(Line, { name: 'new' });
  d.revertAll();
  equal(d.records.map((r) => r.id), [kept.id]);
  equal(kept.removed, false);
  truthy(!d.records.includes(made));
});

Deno.test('changed since a checkpoint: a record taken away, or one changed, is a change', () => {
  const d = draft();
  const one = d.load(Line, { id: 'Line_01m8ma166yeaaaaaaaaaaaaaab', version: 1, name: 'one' });
  const m = d.mark();
  equal(d.changedSince(m), false);
  d.remove(one);
  equal(d.changedSince(m), true);
  d.unremove(one);
  one.set('name', 'two');
  equal(d.changedSince(m), true);
});
