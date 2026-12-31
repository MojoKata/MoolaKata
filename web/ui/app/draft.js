// Editing records (requirements S12.15, S17.3.9). A dialog edits a Draft of the records it read:
// each Record keeps its values (`data`) and, for each field changed, the value it had, so only
// what changed is sent, a field or the whole dialog can be put back, and an untouched dialog
// sends nothing. Save sends the whole draft in one request (S13.8.11), all or nothing.
//
// Field types come from the API's OpenAPI document (`api/fields.js`); an entity class extends
// Record with what only the browser needs (defaults, declared rules, values for display).

import { signal } from '@preact/signals-core';
import { awayFrom, fieldWords, problems, refusal } from '../kit/amount.js';
import { Dec } from '../kit/dec.js';
import * as msg from '../kit/words.js';
import { api } from '../api/client.js';
import { CREATES } from '../api/fields.js';

/**
 * A field's type, as `api/fields.js` gives it.
 * @typedef {{ type: string, nullable?: boolean, choices?: any[], prefix?: string,
 *   items?: FieldSpec, set?: boolean, schema?: string }} FieldSpec
 */

/**
 * What a type does with a value: read typed text, show a value in an input, compare two values
 * as values, and write the API's form.
 * @typedef {{ parse: (text: string, spec: FieldSpec) => { value: any } | { error: import('../kit/amount.js').Words },
 *   format: (value: any, spec: FieldSpec) => string, equal: (a: any, b: any, spec: FieldSpec) =>
 *   boolean, wire: (value: any, spec: FieldSpec) => any }} FieldType
 */

const same = (/** @type {any} */ a, /** @type {any} */ b) => a === b;
const asIs = (/** @type {any} */ v) => v;
const text = (/** @type {any} */ v) => (v == null ? '' : String(v));

/** @param {RegExp} shape @param {import('../kit/amount.js').Words} hint @param {(t: string) => any} [read] */
function shaped(shape, hint, read = asIs) {
  return /** @type {FieldType} */ ({
    parse: (t) => (shape.test(t.trim()) ? { value: read(t.trim()) } : { error: hint }),
    format: text,
    equal: same,
    wire: asIs,
  });
}

/** An exact decimal, with at most `places` places when given. @param {number | null} places */
function decimal(places) {
  return /** @type {FieldType} */ ({
    parse(t) {
      let s = t.replace(/[$,\s]/g, '').replace('\u2212', '-');
      const paren = /^\((.*)\)$/.exec(s);
      if (paren) s = '-' + paren[1];
      const m = /^[+-]?\d+(?:\.(\d*))?$/.exec(s);
      if (!m) {
        return {
          error: places === 2 ? msg.said('draft-amount-unread') : msg.said('draft-number-unread'),
        };
      }
      if (places !== null && (m[1] || '').length > places) {
        return { error: msg.text('places-too-many', { n: places }) };
      }
      return { value: Dec.parse(s) };
    },
    format: (
      v,
    ) => (v == null
      ? ''
      : places === null
      ? Dec.of(v).toString()
      : Dec.of(v).round(places).toString()),
    equal: (a, b) => Dec.of(a).eq(Dec.of(b)),
    wire: (v) => Dec.of(v),
  });
}

/** JSON with its keys in order, so two values that mean the same compare the same. */
function canonical(/** @type {any} */ v) {
  return JSON.stringify(
    v,
    (_k, x) =>
      x && typeof x === 'object' && !Array.isArray(x) && !(x instanceof Dec)
        ? Object.fromEntries(Object.entries(x).sort(([a], [b]) => (a < b ? -1 : 1)))
        : x,
  );
}

/** @type {{ [name: string]: FieldType }} */
export const TYPES = {
  text: { parse: (t) => ({ value: t }), format: text, equal: same, wire: asIs },
  timestamp: { parse: (t) => ({ value: t }), format: text, equal: same, wire: asIs },
  money: decimal(2),
  quantity: decimal(null),
  percent: decimal(null),
  int: shaped(/^[+-]?\d+$/, msg.text('whole-unread'), Number),
  bool: {
    parse: (
      t,
    ) => (t === 'true' || t === 'false'
      ? { value: t === 'true' }
      : { error: msg.said('draft-bool-unread') }),
    format: (v) => (v ? 'true' : 'false'),
    equal: same,
    wire: asIs,
  },
  date: shaped(/^\d{4}-\d{2}-\d{2}$/, msg.said('draft-date-unread')),
  month: shaped(/^\d{4}-\d{2}$/, msg.said('draft-month-unread')),
  choice: {
    parse: (t, spec) =>
      (spec.choices || []).includes(t) ? { value: t } : { error: msg.said('draft-not-listed') },
    format: text,
    equal: same,
    wire: asIs,
  },
  ref: {
    parse: (t, spec) =>
      isId(t.trim(), spec.prefix || '')
        ? { value: t.trim() }
        : { error: msg.said('draft-not-an-id') },
    format: text,
    equal: same,
    wire: asIs,
  },
  list: {
    // A list of words is typed with commas between; any other list is chosen, not typed.
    parse: (t, spec) =>
      spec.items?.type === 'text'
        ? { value: t.split(',').map((x) => x.trim()).filter(Boolean) }
        : { error: msg.said('draft-not-typed') },
    format: (v) => (v || []).join(', '),
    equal(a, b, spec) {
      const item = typeOf(spec.items || { type: 'json' });
      const one = (/** @type {any} */ x, /** @type {any} */ y) =>
        item.equal(x, y, spec.items || { type: 'json' });
      if (a.length !== b.length) return false;
      if (spec.set) {
        return a.every((/** @type {any} */ x) => b.some((/** @type {any} */ y) => one(x, y)));
      }
      return a.every((/** @type {any} */ x, /** @type {number} */ i) => one(x, b[i]));
    },
    wire: (v, spec) =>
      v.map((/** @type {any} */ x) =>
        typeOf(spec.items || { type: 'json' }).wire(x, spec.items || { type: 'json' })
      ),
  },
  json: {
    parse: (t) => {
      try {
        return { value: JSON.parse(t) };
      } catch {
        return { error: msg.said('draft-invalid') };
      }
    },
    format: (v) => (v == null ? '' : JSON.stringify(v)),
    equal: (a, b) => canonical(a) === canonical(b),
    wire: asIs,
  },
};

/** A field's type, with empty values handled for every type. @param {FieldSpec} spec */
export function typeOf(spec) {
  const t = TYPES[spec.type] || TYPES.json;
  return /** @type {FieldType} */ ({
    parse(input, s) {
      if (String(input ?? '').trim() === '' && (spec.type !== 'text' || s.nullable)) {
        return s.nullable ? { value: null } : { error: msg.said('draft-required') };
      }
      return t.parse(String(input), s);
    },
    format: (v, s) => (v == null ? '' : t.format(v, s)),
    equal: (a, b, s) => (a == null || b == null ? a == null && b == null : t.equal(a, b, s)),
    wire: (v, s) => (v == null ? null : t.wire(v, s)),
  });
}

// ---------- ids (schema.md §2) ----------

const ALPHABET = '0123456789abcdefghjkmnpqrstvwxyz';

/** A UUIDv7's 128 bits as the 26 characters ids use. @param {bigint} n */
function encode(n) {
  let out = '';
  for (let i = 0; i < 26; i++) {
    out = ALPHABET[Number(n & 31n)] + out;
    n >>= 5n;
  }
  return out;
}

/** Whether a value is an id of a table, in its one spelling. @param {string} value @param {string} prefix */
export function isId(value, prefix) {
  return new RegExp(`^${prefix}_[0-7][${ALPHABET}]{25}$`).test(String(value));
}

/** @param {bigint} ms @param {bigint} a @param {bigint} b */
function uuid7(ms, a, b) {
  return (ms << 80n) | (7n << 76n) | ((a & 0xfffn) << 64n) | (2n << 62n) | (b & ((1n << 62n) - 1n));
}

/** @param {Uint8Array} bytes */
function bigOf(bytes) {
  return bytes.reduce((n, x) => (n << 8n) | BigInt(x), 0n);
}

/**
 * Ids as the server makes them, from this computer's clock: a UUIDv7 with a counter that keeps
 * ids made in the same millisecond in order.
 * @param {{ now?: () => number, random?: (n: number) => Uint8Array }} [o]
 * @returns {(prefix: string) => string}
 */
export function idMaker(o = {}) {
  const now = o.now || (() => Date.now());
  const random = o.random || ((n) => crypto.getRandomValues(new Uint8Array(n)));
  let last = 0n, counter = 0n;
  return (prefix) => {
    let ms = BigInt(now());
    if (ms <= last) {
      ms = last;
      counter += 1n;
      if (counter > 0xfffn) [ms, counter] = [last + 1n, 0n];
    } else counter = bigOf(random(2)) & 0x3ffn;
    last = ms;
    return `${prefix}_${encode(uuid7(ms, counter, bigOf(random(8))))}`;
  };
}

/** FNV-1a, 64 bits: a repeatable stand-in for chance. @param {string} s */
function fnv(s) {
  let h = 0xcbf29ce484222325n;
  for (const c of new TextEncoder().encode(s)) {
    h = ((h ^ BigInt(c)) * 0x100000001b3n) & ((1n << 64n) - 1n);
  }
  return h;
}

/**
 * Ids that repeat from run to run (tests, the generated mockup's build): a count per prefix,
 * kept apart from the server's own count, at the time `now` gives.
 * @param {() => number} now
 * @returns {(prefix: string) => string}
 */
export function countedIds(now) {
  /** @type {Map<string, number>} */
  const counts = new Map();
  return (prefix) => {
    const n = (counts.get(prefix) || 0) + 1;
    counts.set(prefix, n);
    return `${prefix}_${encode(uuid7(BigInt(now()), BigInt(n), fnv(`browser:${prefix}${n}`)))}`;
  };
}

// ---------- Record ----------

/**
 * A rule an entity class declares for a field (S17.3.9.3): it applies only `when`, and is
 * `otherwise` when it doesn't; or it is set to `value` when `setWhen`. Whether one must have a
 * value is the server's to say, at Save.
 * @typedef {{ when?: (r: any) => boolean, otherwise?: any, setWhen?: (r: any) => boolean,
 *   value?: any }} Rule
 */

let serial = 0;

/** One record a dialog edits (S17.3.9.1). Entity classes extend it. */
export class Record {
  /** The table's prefix (`schema.md` §3). */
  static prefix = '';
  /** The fields, from `api/fields.js`. @type {{ [name: string]: FieldSpec }} */
  static fields = {};
  /** Values a new record starts with. @type {{ [name: string]: any }} */
  static defaults = {};
  /** The screen's names of fields its form doesn't label beside them, where a refusal at one
   * is said away from it (`awayFrom`): by field name. @type {{ [name: string]: string }} */
  static labels = {};
  /** @type {{ [name: string]: Rule }} */
  static rules = {};
  /** Reference fields whose record owns this one: deleted with it (`schema.md` §4). */
  static ownedBy = /** @type {string[]} */ ([]);
  /**
   * For a kind whose records are taken out by a change rather than deleted (a plan line set to
   * nothing from a month on): the fields a removed record sends as an update.
   * @type {((r: any) => { [name: string]: any }) | null}
   */
  static removal = null;

  /** @type {{ [name: string]: any }} */
  #data;
  /** For each field changed: the value it had, and the field whose change caused it. */
  #modified = /** @type {Map<string, { was: any, cause: string | null }>} */ (new Map());
  #tick = signal(0);
  /** @type {Map<string | null, import('../kit/amount.js').Words>} */
  #errors = new Map();
  /** The fields whose refusal something drawn has asked for (`error`, `errors`). */
  #asked = /** @type {Set<string | null>} */ (new Set());
  /** What was typed in a field, kept as typed while it is being edited. @type {Map<string, string>} */
  #typed = new Map();

  /**
   * @param {string} id
   * @param {{ [name: string]: any }} data
   * @param {{ state?: 'new' | 'read', version?: number }} [o]
   */
  constructor(id, data, o = {}) {
    this.id = id;
    this.state = o.state || 'read';
    this.version = o.version ?? data.version ?? 0;
    this.removed = false;
    /** A new record the form starts with (an Add dialog's): unchanged until edited. */
    this.settled = false;
    /** A new record made only if it is edited: a loan's terms not yet set, on its Settings. */
    this.optional = false;
    /** The record whose removal removed this one. @type {string | null} */
    this.removedBy = null;
    this.key = ++serial;
    // What the reader may do with it, and whether it is theirs, as the server said: kept
    // beside its fields, never among them, so it is never edited nor sent back (S12.15). A new
    // record has none: it is the reader's to fill in until it is saved.
    const { access = null, ...fields } = data;
    /** @type {Readonly<{ mine: boolean, writable: boolean, deletable: boolean, shareable: boolean, configurable: boolean }> | null} */
    this.access = access ? Object.freeze({ ...access }) : null;
    this.#data = fields;
  }

  /** @returns {typeof Record} */
  get cls() {
    return /** @type {any} */ (this.constructor);
  }

  /** @param {string} name */
  spec(name) {
    return this.cls.fields[name] || { type: 'json', nullable: true };
  }

  /**
   * The screen's names of the record's fields, for a refusal said away from its field
   * (`awayFrom`, S12.15.4): the entity class's `labels`.
   * @returns {{ [field: string]: string | undefined }}
   */
  labels() {
    return this.cls.labels;
  }

  /** @param {string} name */
  get(name) {
    this.#tick.value;
    return this.#data[name];
  }

  /** Whether a field applies, by its declared rule. @param {string} name */
  applies(name) {
    const rule = this.cls.rules[name];
    return !rule?.when || rule.when(this);
  }

  /**
   * Set a field. A value equal to the one it had makes the field unchanged again. The declared
   * rules then run, their edits tied to this field.
   * @param {string} name @param {any} value @param {string | null} [cause]
   */
  set(name, value, cause = null) {
    const spec = this.spec(name), t = typeOf(spec);
    if (t.equal(this.#data[name], value, spec)) return;
    if (cause !== null || !this.#inputting) this.#typed.delete(name);
    const m = this.#modified.get(name);
    if (!m) this.#modified.set(name, { was: this.#data[name], cause });
    this.#data[name] = value;
    const back = this.#modified.get(name);
    if (back && t.equal(back.was, value, spec)) this.#modified.delete(name);
    this.#errors.delete(name);
    if (cause === null) {
      this.#rules(name);
      this.onSet(name, value);
    }
    this.#tick.value++;
  }

  /**
   * Set a field from what was typed; a value that doesn't read is the field's error. `read` is
   * what the type reads, where the input shows more than the value (a percent's "%").
   * @param {string} name @param {string} input @param {string} [read]
   */
  input(name, input, read = input) {
    const spec = this.spec(name), r = typeOf(spec).parse(read, spec);
    this.#typed.set(name, input);
    // A change clears the field's refusal; text that doesn't read is refused at Save, and
    // marked by its input when the field is left (S12.18.3), never while it is typed.
    this.#errors.delete(name);
    if ('error' in r) {
      this.#unread.set(name, r.error);
      this.#tick.value++;
      return false;
    }
    this.#unread.delete(name);
    this.#inputting = true;
    try {
      this.set(name, r.value);
    } finally {
      this.#inputting = false;
    }
    this.#errors.delete(name);
    this.#tick.value++;
    return true;
  }

  /**
   * Set several fields from one typed text (a birthday's month, day and year): `read` gives
   * their values, or why the text doesn't read; the text stays as typed under `key`.
   * @param {string} key @param {string} input
   * @param {(t: string) => { value: { [name: string]: any } } | { error: import('../kit/amount.js').Words }} read
   */
  inputAs(key, input, read) {
    const r = read(input);
    this.#typed.set(key, input);
    this.#errors.delete(key);
    if ('error' in r) {
      this.#unread.set(key, r.error);
      this.#tick.value++;
      return false;
    }
    this.#unread.delete(key);
    this.#errors.delete(key);
    this.#inputting = true;
    try {
      for (const [name, v] of Object.entries(r.value)) this.set(name, v);
    } finally {
      this.#inputting = false;
    }
    this.#tick.value++;
    return true;
  }

  /** What was typed under a key, as typed, while it is being edited. @param {string} key */
  typed(key) {
    this.#tick.value;
    return this.#typed.get(key);
  }

  #inputting = false;
  /** Fields whose typed text doesn't read yet, with why: a change too, not to be lost unasked. */
  #unread = new Map();

  /** Why a field's typed text doesn't read, while it doesn't. @param {string} key */
  unreadWhy(key) {
    this.#tick.value;
    return this.#unread.get(key) ?? null;
  }

  /** Refuse each field whose typed text doesn't read, at the field, as Save does. */
  refuseUnread() {
    for (const [key, why] of this.#unread) this.#errors.set(key, why);
    this.#tick.value++;
  }

  /** What a field shows in its input: what was typed there, else its value. @param {string} name */
  shown(name) {
    this.#tick.value;
    const typed = this.#typed.get(name);
    if (typed !== undefined) return typed;
    const spec = this.spec(name);
    return typeOf(spec).format(this.#data[name], spec);
  }

  /**
   * A hook an entity class may override, run after a person's edit: for what a declared rule
   * can't say (S17.3.9.3). Its own edits pass the field as their cause.
   * @param {string} _name @param {any} _value
   */
  onSet(_name, _value) {}

  /** The declared rules after an edit of `cause`. @param {string} cause */
  #rules(cause) {
    for (let pass = 0; pass < 8; pass++) {
      let moved = false;
      for (const [name, rule] of Object.entries(this.cls.rules)) {
        const spec = this.spec(name), t = typeOf(spec);
        /** @type {[boolean, any] | null} */
        let want = null;
        if (rule.when && !rule.when(this)) want = [true, rule.otherwise ?? null];
        else if (rule.setWhen?.(this)) want = [true, rule.value];
        if (want && !t.equal(this.#data[name], want[1], spec)) {
          this.set(name, want[1], cause);
          moved = true;
        }
      }
      if (!moved) return;
    }
  }

  /** Put a field back, with the edits its change caused. @param {string} name */
  revert(name) {
    for (const [other, m] of [...this.#modified]) if (m.cause === name) this.revert(other);
    const m = this.#modified.get(name);
    if (m) this.#data[name] = m.was;
    this.#modified.delete(name);
    this.#errors.delete(name);
    this.#typed.delete(name);
    this.#unread.delete(name);
    this.#tick.value++;
  }

  /** Put every field back. */
  revertAll() {
    for (const [name, m] of this.#modified) this.#data[name] = m.was;
    this.#modified.clear();
    this.#errors.clear();
    this.#typed.clear();
    this.#unread.clear();
    this.#tick.value++;
  }

  /** Take the record as it stands as where the form starts: a new one counts as unchanged. */
  settle() {
    this.settled = true;
    this.#modified.clear();
    this.#tick.value++;
  }

  /** Whether a field holds typed text that doesn't read yet. */
  get unread() {
    this.#tick.value;
    return this.#unread.size > 0;
  }

  /** @param {string} name */
  isChanged(name) {
    this.#tick.value;
    return this.#modified.has(name);
  }

  /** Whether the record holds changes: what the save would send, or text typed that doesn't
   * read yet. */
  get changed() {
    this.#tick.value;
    if (this.state === 'new' && !this.settled) return !this.removed;
    return this.removed || this.#modified.size > 0 || this.#unread.size > 0;
  }

  /** The fields to send: every field for a new record, only those changed otherwise, a set's as what to add and take away. */
  changes() {
    /** @type {{ [name: string]: any }} */
    const out = {};
    const names = this.state === 'new' ? Object.keys(this.#data) : [...this.#modified.keys()];
    for (const name of names) {
      if (name === 'id' || name === 'version') continue;
      const spec = this.spec(name), t = typeOf(spec), v = this.#data[name];
      if (this.state !== 'new' && spec.type === 'list' && spec.set) {
        const was = this.#modified.get(name)?.was || [], now = v || [];
        const item = spec.items || { type: 'json' }, it = typeOf(item);
        const has = (/** @type {any[]} */ xs, /** @type {any} */ x) =>
          xs.some((y) => it.equal(x, y, item));
        out[name] = {
          add: now.filter((/** @type {any} */ x) => !has(was, x)).map((/** @type {any} */ x) =>
            it.wire(x, item)
          ),
          remove: was.filter((/** @type {any} */ x) => !has(now, x)).map((/** @type {any} */ x) =>
            it.wire(x, item)
          ),
        };
      } else out[name] = t.wire(v, spec);
    }
    return out;
  }

  /**
   * The refusal at a field (`null` for the record as a whole), its amounts kept (S12.3).
   * @param {string | null} name
   * @returns {import('../kit/amount.js').Words | null}
   */
  error(name) {
    this.#tick.value;
    this.#asked.add(name);
    return this.#errors.get(name) || null;
  }

  /** Every refusal on the record, each with its field (`null` for the record as a whole);
   * what reads them all shows them. */
  get errors() {
    this.#tick.value;
    for (const k of this.#errors.keys()) this.#asked.add(k);
    return [...this.#errors].map(([field, message]) => ({ field, message }));
  }

  /** Every refusal on the record, read without drawing any (which tab holds one): `unshown`
   * still names those nothing drew. */
  get refusals() {
    this.#tick.value;
    return [...this.#errors].map(([field, message]) => ({ field, message }));
  }

  /** The refusals nothing drawn asked for: at a field its dialog doesn't have, or at the
   * record as a whole where the dialog doesn't draw that itself. A dialog says them in its bar
   * under the title (S12.15.4). */
  unshown() {
    this.#tick.value;
    return [...this.#errors]
      .filter(([field]) => !this.#asked.has(field))
      .map(([field, message]) => ({ field, message }));
  }

  /** Let go of the last save's refusals nothing drew: the next save's answer replaces what
   * the bar said (S12.15.4). One at a field stays there until the field changes. */
  unrefuse() {
    for (const k of [...this.#errors.keys()]) if (!this.#asked.has(k)) this.#errors.delete(k);
    this.#tick.value++;
  }

  /** @param {string | null} name @param {import('../kit/amount.js').Words} message */
  refuse(name, message) {
    this.#errors.set(name, message);
    this.#tick.value++;
  }

  /** Everything needed to come back to this point (a checkpoint, S12.15.7). */
  snapshot() {
    return {
      data: { ...this.#data },
      modified: new Map(this.#modified),
      removed: this.removed,
      removedBy: this.removedBy,
    };
  }

  /** @param {ReturnType<Record['snapshot']>} s */
  restore(s) {
    this.#data = { ...s.data };
    this.#modified = new Map(s.modified);
    this.removed = s.removed;
    this.removedBy = s.removedBy;
    this.#errors.clear();
    this.#typed.clear();
    this.#unread.clear();
    this.#tick.value++;
  }

  bump() {
    this.#tick.value++;
  }
}

// ---------- Draft ----------

/**
 * What a save came to: saved, a list of questions to confirm, refused (each reason on its
 * record and field), or stale (nothing saved: reload, S12.15.5).
 * @typedef {{ status: 'saved', saved: any[] } | { status: 'asks', asks: any[] } |
 *   { status: 'refused', message: string } | { status: 'stale' }} Outcome
 */

/**
 * Who may make a record of a kind, as the server declares it (`api/fields.js`'s CREATES): the
 * permission a parent's `access` must hold, all of several, or who.
 * @typedef {{ via?: string, needs?: string, byKind?: string, allOf?: CreateRule[], who?: string }} CreateRule
 */

/**
 * A record of a key and its value (a setting, a corrected figure): the server's refusals name
 * its key, the real field, never the bare `value` (S12.15.4).
 */
export class KeyedRecord extends Record {
  /**
   * A refusal that names the key is its value's: a new value clears it, as at any other
   * record's field (S12.15).
   * @override @param {string | null} name @param {string} message
   */
  refuse(name, message) {
    super.refuse(name !== null && name === this.get('key') ? 'value' : name, message);
  }

  /**
   * Its value said away from it is named by its key, the screen's label for it where the class
   * names one, else the key's words (S12.15.4).
   * @override
   */
  labels() {
    const key = String(this.get('key') ?? '');
    const own = this.cls.labels;
    return { ...own, value: own[key] ?? fieldWords(key).join(' ') };
  }
}

/**
 * Whether the reader may make a record of a kind (docs/schema.md §7.9), as the save will judge
 * it: the record it is made under holds the permission its rule asks, in its `access`;
 * *anyone* and *own* always; *admin* for an admin. Every Add control asks this. A kind made as
 * its own code says has no rule to ask here: the screen offering it says from what it read.
 * @param {string | { prefix: string }} kind a record class, or its prefix
 * @param {any} parent the record its rule's key names; for a rule of several, those records
 *   by key (`{ documentId: document, itemId: transaction }`)
 * @param {{ admin?: boolean }} [who]
 * @returns {boolean}
 */
export function canAdd(kind, parent, who = {}) {
  const prefix = typeof kind === 'string' ? kind : kind.prefix;
  const rule = CREATES[/** @type {keyof typeof CREATES} */ (prefix)];
  if (!rule) throw new Error(`${prefix}: no rule for making one`);
  return allows(prefix, rule, parent, who, false);
}

/** Why an action is off for one who can only read the record (S12.19.1). */
export const READ_ONLY = 'Shared with you to read';

/** What each permission a record may lack keeps from the reader, as an action's reason. */
const LACKS = /** @type {{ [needs: string]: string }} */ ({
  writable: READ_ONLY,
  shareable: 'Only its owner shares it',
  configurable: 'Only its owner changes its settings',
  deletable: 'Only its owner deletes it',
});

/**
 * Why the reader may not act on a record as `perm` (writable, shareable, deletable,
 * configurable) allows, or null when they may (S12.19.1).
 * @param {any} record @param {string} perm
 */
export function whyNot(record, perm) {
  return record?.access?.[perm] ? null : LACKS[perm] || READ_ONLY;
}

/**
 * Why the reader may not change a record, or null when they may (S12.19.1): its `access`.
 * @param {any} record
 */
export function whyRead(record) {
  return record?.access?.writable ? null : READ_ONLY;
}

/**
 * Why the reader may not make a record of a kind, or null when they may: `canAdd`'s answer as
 * the reason an Add shown off gives (S12.19.1).
 * @param {string | { prefix: string }} kind @param {any} parent @param {{ admin?: boolean }} [who]
 * @returns {string | null}
 */
export function whyNotAdd(kind, parent, who = {}) {
  if (canAdd(kind, parent, who)) return null;
  const prefix = typeof kind === 'string' ? kind : kind.prefix;
  const rule = CREATES[/** @type {keyof typeof CREATES} */ (prefix)];
  const rules = rule.allOf || [rule];
  for (const r of rules) {
    if (r.who === 'admin') return 'Only admins can';
    if (r.via) {
      const p = rule.allOf ? parent?.[r.via] : parent;
      const needs = /** @type {string} */ (r.needs);
      if (!p?.access?.[needs]) return LACKS[needs] || READ_ONLY;
    }
  }
  return 'Not made here';
}

/**
 * @param {string} prefix @param {CreateRule} rule @param {any} parent
 * @param {{ admin?: boolean }} who @param {boolean} keyed
 * @returns {boolean}
 */
function allows(prefix, rule, parent, who, keyed) {
  if (rule.allOf) return rule.allOf.every((r) => allows(prefix, r, parent, who, true));
  if (rule.via) {
    const p = keyed ? parent?.[rule.via] : parent;
    return !!p?.access?.[/** @type {string} */ (rule.needs)];
  }
  if (rule.who === 'anyone' || rule.who === 'own') return true;
  if (rule.who === 'admin') return !!who.admin;
  if (rule.who === 'never') return false;
  throw new Error(`${prefix} is made as its own code says: ask what the screen read`);
}

/**
 * The records one dialog edits (S17.3.9.5), saved together in one request.
 */
export class Draft {
  /** @type {Map<string, Record>} */
  #records = new Map();
  #tick = signal(0);
  /** The questions the last save asked (S12.15.4). @type {any[]} */
  asks = [];
  /** The answers given to the questions asked so far, each `{recordId, code, answer}`,
   * sent with every save until the draft changes (S13.8.11.5). @type {any[]} */
  #answers = [];
  /** What the draft held when they were given. */
  #answeredAt = '';
  /** A refusal that belongs to no record. @type {import('../kit/amount.js').Words | null} */
  formError = null;
  /** Whether the last save was refused for want of the password again (S13.7.2). */
  reauth = false;
  /** The saves refused so far: a dialog in tabs brings the first refused one forward after
   * each (S1.10.6). */
  refusedSaves = 0;
  #lastBody = '';
  #key = '';

  /**
   * @param {{ post?: (body: any, key: string) => Promise<any>, newId?: (prefix: string) => string }} [o]
   */
  constructor(o = {}) {
    this.post = o.post || ((body, key) => api.post('/save', body, { idempotent: key }));
    this.newId = o.newId || idMaker();
  }

  /**
   * A record as the route that saves it read it.
   * @template {Record} T @param {new (...a: any[]) => T} Cls @param {{ [name: string]: any }} data
   * @returns {T}
   */
  load(Cls, data) {
    const r = new Cls(data.id, data, { state: 'read', version: data.version });
    this.#records.set(r.id, r);
    this.#tick.value++;
    return r;
  }

  /**
   * A new record, its id made here so other records of the draft can refer to it; an
   * `optional` one is made only if it is edited.
   * @template {Record} T @param {new (...a: any[]) => T} Cls @param {{ [name: string]: any }} [data]
   * @param {{ optional?: boolean }} [o]
   * @returns {T}
   */
  add(Cls, data = {}, o = {}) {
    const C = /** @type {typeof Record} */ (/** @type {any} */ (Cls));
    const r = new Cls(this.newId(C.prefix), { ...C.defaults, ...data }, { state: 'new' });
    r.optional = !!o.optional;
    this.#records.set(r.id, r);
    this.#tick.value++;
    return r;
  }

  /** @param {string} id */
  get(id) {
    return this.#records.get(id) || null;
  }

  /** Every record, in the order they were read or made. */
  get records() {
    this.#tick.value;
    return [...this.#records.values()];
  }

  /** The records that refer to `id` through a field marked as owned by it. @param {string} id */
  #owned(id) {
    return this.records.filter((r) => r.cls.ownedBy.some((f) => r.get(f) === id));
  }

  /** Delete a record, and what it owns with it. @param {Record} r @param {string | null} [by] */
  remove(r, by = null) {
    if (r.removed) return;
    r.removed = true;
    r.removedBy = by;
    r.bump();
    for (const o of this.#owned(r.id)) this.remove(o, r.id);
    this.#tick.value++;
  }

  /** Bring a deleted record back, with what went with it. @param {Record} r */
  unremove(r) {
    r.removed = false;
    r.removedBy = null;
    r.bump();
    for (const o of this.records) if (o.removedBy === r.id) this.unremove(o);
    this.#tick.value++;
  }

  /** Whether the save would send anything (S12.15.6). */
  get changed() {
    return this.records.some((r) => r.changed);
  }

  /** Where the form starts: every record as it stands, new ones the form starts with too. */
  settle() {
    for (const r of this.records) r.settle();
  }

  /** Put every record back as it was read or the form started; new ones made since go. */
  revertAll() {
    for (const r of this.records) {
      if (r.state === 'new' && !r.settled) this.#records.delete(r.id);
      else {
        r.revertAll();
        if (r.removed) this.unremove(r);
      }
    }
    this.#tick.value++;
  }

  /** A checkpoint, for a dialog opened from a dialog (S12.15.7). */
  mark() {
    return new Map(this.records.map((r) => [r.id, { r, s: r.snapshot() }]));
  }

  /** Back to a checkpoint: what changed since is put back, records made since go. @param {ReturnType<Draft['mark']>} m */
  rollback(m) {
    for (const r of this.records) {
      const at = m.get(r.id);
      if (!at) this.#records.delete(r.id);
      else r.restore(at.s);
    }
    this.#tick.value++;
  }

  /** Whether anything changed since a checkpoint. @param {ReturnType<Draft['mark']>} m */
  changedSince(m) {
    const now = this.mark();
    if (now.size !== m.size) return true;
    for (const [id, { s }] of now) {
      const at = m.get(id);
      if (!at || at.s.removed !== s.removed || canonical(at.s.data) !== canonical(s.data)) {
        return true;
      }
    }
    return false;
  }

  /**
   * The records in the order they are sent: a new record after the new records it refers to,
   * since the save makes them in that order and checks each reference as it is made.
   */
  #ordered() {
    const all = this.records;
    const byId = new Map(all.map((r) => [r.id, r]));
    /** @type {Record[]} */
    const out = [];
    const seen = new Set();
    /** @param {Record} r */
    const visit = (r) => {
      if (seen.has(r.id)) return;
      seen.add(r.id);
      if (r.state === 'new') {
        for (const [name, spec] of Object.entries(r.cls.fields)) {
          // A reference, or a list of them (a transaction's tags).
          const refs = spec.type === 'ref'
            ? [r.get(name)]
            : spec.type === 'list' && spec.items?.type === 'ref'
            ? r.get(name) || []
            : [];
          for (const id of refs) {
            const to = byId.get(id);
            if (to && to.state === 'new') visit(to);
          }
        }
      }
      out.push(r);
    };
    for (const r of all) visit(r);
    return out;
  }

  /** The ops the save sends (S13.8.11.1): creates, updates and deletes. */
  ops() {
    /** @type {any[]} */
    const ops = [];
    for (const r of this.#ordered()) {
      const entity = r.cls.prefix;
      if (r.state === 'new') {
        if (r.removed || (r.optional && !r.changed)) continue;
        ops.push({ op: 'create', entity, id: r.id, fields: r.changes() });
      } else if (r.removed) {
        // What went with its owner goes with the owner's delete on the server too (S13.8.11.3).
        if (r.removedBy) continue;
        const removal = r.cls.removal?.(r);
        ops.push(
          removal
            ? { op: 'update', entity, id: r.id, version: r.version, fields: removal }
            : { op: 'delete', entity, id: r.id, version: r.version },
        );
      } else {
        const fields = r.changes();
        if (Object.keys(fields).length) {
          ops.push({ op: 'update', entity, id: r.id, version: r.version, fields });
        }
      }
    }
    return ops;
  }

  /** What the save would send, as one string: two that match send the same changes. */
  fingerprint() {
    return canonical(this.ops());
  }

  /**
   * Answers to the questions the last save asked, kept with the earlier ones while the draft
   * holds what they were given for: a change drops them all, as a question answered was about
   * the changes it was asked of (S12.15.4).
   * @param {{ recordId: string, code: string, answer: string }[]} given
   */
  answer(given) {
    if (this.#answeredAt !== this.fingerprint()) this.#answers = [];
    const key = (/** @type {any} */ a) => `${a.recordId} ${a.code}`;
    const now = new Set(given.map(key));
    this.#answers = [...this.#answers.filter((a) => !now.has(key(a))), ...given];
    this.#answeredAt = this.fingerprint();
  }

  /** The answers a save sends: none once the draft changed since they were given. */
  answers() {
    return this.#answeredAt === this.fingerprint() ? [...this.#answers] : [];
  }

  /**
   * Save the draft, with the answers given to its questions so far (`answer`).
   * @returns {Promise<Outcome>}
   */
  async save() {
    // Nothing is sent while a field holds text that doesn't read: its reason is at the field.
    if (this.records.some((r) => !r.removed && r.unread)) {
      for (const r of this.records) if (!r.removed && r.unread) r.refuseUnread();
      this.formError = msg.text('draft-marked');
      this.refusedSaves++;
      this.#tick.value++;
      return { status: 'refused', message: this.formError };
    }
    const ops = this.ops();
    if (!ops.length) return { status: 'saved', saved: [] };
    const confirmation = this.answers();
    // Sent for other changes than they answered, they are dropped: asked again, as new.
    if (!confirmation.length) this.#answers = [];
    const body = { ops, confirmation };
    // A retry of the same ops keeps its key, so a lost answer can't save twice (S13.8.8).
    const text = canonical(body);
    if (text !== this.#lastBody || !this.#key) {
      [this.#lastBody, this.#key] = [text, crypto.randomUUID()];
    }
    this.formError = null;
    this.reauth = false;
    for (const r of this.records) r.unrefuse();
    try {
      const answer = await this.post(body, this.#key);
      this.asks = [];
      this.#answers = [];
      return { status: 'saved', saved: answer?.saved || [] };
    } catch (e) {
      const err = /** @type {any} */ (e);
      if (err?.status === 412) return { status: 'stale' };
      if (err?.status === 409 && err.code === 'confirmation-needed') {
        // Only what is not answered yet: each question asked once (S13.8.11.5).
        this.asks = err.body?.confirm || [];
        this.#tick.value++;
        return { status: 'asks', asks: this.asks };
      }
      if (!err?.status) throw e;
      this.reauth = err.code === 'reauth-required' ||
        (err.errors || []).some((/** @type {any} */ x) => x.code === 'reauth-required');
      // Every problem found is said, each where it belongs: several at one field are listed
      // there together, as several of no record's are in the bar (R3.11, S12.15.4).
      /** @type {Map<Record | null, Map<string | null, import('../kit/amount.js').Words[]>>} */
      const at = new Map();
      for (const x of err.errors || []) {
        const r = (x.id ? this.get(x.id) : null) || null;
        if (!at.has(r)) at.set(r, new Map());
        const fields = /** @type {Map<string | null, any[]>} */ (at.get(r));
        // One of no record is said in the bar, away from any field it names.
        const key = r ? x.field : null;
        const words = r ? refusal(x) : awayFrom({ field: x.field, message: refusal(x) });
        fields.set(key, [...(fields.get(key) || []), words]);
      }
      for (const [r, fields] of at) {
        for (const [field, list] of fields) {
          if (r) r.refuse(field, problems(list));
          else this.formError = problems(list);
        }
      }
      if (!(err.errors || []).length) this.formError = err.message;
      this.refusedSaves++;
      this.#tick.value++;
      return { status: 'refused', message: err.message };
    }
  }
}
