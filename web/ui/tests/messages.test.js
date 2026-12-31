/// <reference lib="deno.ns" />
// The browser's message formatter (requirements S17.3.11): agents' messages.js, copied byte for
// byte, makes every case of agents/messages/cases.json, as the server's copy does
// (web/server/tests/test_messages.py, which also holds the copies to the pin and renders the
// whole table with both).
import '../kit/messages.js';
import DATA from '../../../agents/messages/cases.json' with { type: 'json' };
import { equal, truthy } from '../kit/tests/assert.js';

/** @type {any} */
const lib = /** @type {any} */ (globalThis).messages;

// The cases' types, as agents' own runners define them (cases.json's "about").
/** @type {{ [name: string]: (v: any, style?: string) => any }} */
const TYPES = {
  money: (
    v,
    style,
  ) => (style === undefined ? `$${v}` : style === 'code' ? `${v} USD` : `${v} (${style})`),
  date: (v) => `${v.slice(5, 7)}/${v.slice(8, 10)}/${v.slice(0, 4)}`,
  bad: () => 5,
};

/** @param {any} row */
function numbered(row) {
  const c = {
    template: 'style' in row ? `{n, number, ${row.style}}` : '{n, number}',
    values: { n: row.number },
  };
  if (row.error) return { ...c, error: true };
  return { ...c, text: row.text, parts: [{ value: 'n', text: row.text, type: 'number' }] };
}

/** @param {any} v */
const special = (v) =>
  v !== null && typeof v === 'object' && !Array.isArray(v) && Object.keys(v).join() === 'special'
    ? Number(v.special)
    : v;

/** @type {any[]} */
const CASES = [...DATA.cases, ...DATA.numbers.map(numbered)];

Deno.test("the copy makes each of agents' cases, or refuses it", () => {
  for (const c of CASES) {
    const given = {
      tags: c.tags,
      types: Object.fromEntries((c.types || []).map((/** @type {string} */ n) => [n, TYPES[n]])),
    };
    const values = Object.fromEntries(
      Object.entries(c.values).map(([k, v]) => [k, special(v)]),
    );
    const label = JSON.stringify(c.template);
    if (c.error) {
      let refused = false;
      try {
        lib.messages({ case: c.template }, given).formatParts('case', values);
      } catch (e) {
        refused = e instanceof lib.MessageError;
      }
      truthy(refused, `${label}: expected a MessageError`);
      continue;
    }
    const m = lib.messages({ case: c.template }, given);
    equal(m.format('case', values), c.text, label);
    equal(m.formatParts('case', values), c.parts, label);
  }
  truthy(CASES.length > 100, 'every case ran');
});
