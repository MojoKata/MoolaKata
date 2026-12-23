// Tags (requirements S2.6.1): the user's private ones and the household's public ones, each a
// record (`Tag`) that transactions, receipts and rules refer to by id, chosen as chips
// (S12.18.12) in confirmed-add (S17.3.10.8): only a tag's exact name becomes a chip, and a name
// no tag has waits for New Tag, private while Private is on, made in the same draft and saved
// with the rest. Each tag shows in its colour, a private one with its padlock (S2.6.1.5).
import { useRef, useState } from 'preact/hooks';
import { html } from '../app/html.js';
import { useList } from '../app/hooks.js';
import { Record } from '../app/draft.js';
import { FIELDS } from '../api/fields.js';
import { Field, Switch } from '../kit/fields.js';
import { Chip, TagInput } from '../kit/tags.js';

/** A tag, public or private. */
export class TagRec extends Record {
  /** @override */
  static prefix = 'Tag';
  /** @override */
  static fields = FIELDS.TagRecord;
}

/** The theme's categorical palette (S2.6.1.5.1): its colours' names, a tag's `colour` the place. */
export const TAG_HUES = ['blue', 'green', 'purple', 'yellow', 'teal', 'pink', 'orange', 'grey'];
/** The palette as the colour picker button takes it (S17.3.10.9). */
export const TAG_COLOURS = TAG_HUES.map((name, i) => ({
  key: String(i),
  name,
  css: `var(--c${i + 1})`,
}));
export const PRIVATE_TIP = 'Private: only you see it';
/** Why a field's typed text is no tag yet (S12.18.12.1). */
export const NOT_A_TAG = 'Not a tag yet: New Tag makes it.';

/**
 * A tag's look on its chip: its colour, and a private one's padlock.
 * @param {{ colour?: number, public?: boolean }} t
 */
export const tagLook = (t) => ({
  colour: `var(--c${(t.colour ?? 0) % TAG_HUES.length + 1})`,
  padlock: t.public ? undefined : PRIVATE_TIP,
});

/**
 * The tags the user sees, by id, for drawing their chips.
 * @param {any[] | null | undefined} list @returns {Map<string, any>}
 */
export const tagsById = (list) => new Map((list || []).map((t) => [t.id, t]));

/**
 * The tags as a Tags column's filter chooses them (S12.20.17.5): by name, a private tag before a
 * public one of its name, and with its padlock, as its chip has it, so the two are told apart.
 * @param {any[] | null | undefined} list
 * @returns {import('../kit/grid/filtering.js').Choice[]}
 */
export const tagChoices = (list) =>
  [...(list || [])]
    .sort((a, b) => a.name.localeCompare(b.name) || Number(a.public) - Number(b.public))
    .map((t) => ({ value: t.id, label: t.name, padlock: tagLook(t).padlock }));

/**
 * A record's tags as chips (a list's Tags column, a rule's summary): each in its look, by its
 * id; one the list doesn't hold yet shows by its name alone.
 * @param {{ ids: readonly string[], names: readonly string[], byId: Map<string, any> }} p
 */
export function TagChips({ ids, names, byId }) {
  return names.map((name, i) => {
    const t = byId.get(ids[i]);
    return html`<${Chip} label=${name} ...${t ? tagLook(t) : {}} />${' '}`;
  });
}

/**
 * The bar at the list's foot while what is typed is no tag (S12.18.12.1): Private, on to start,
 * and New Tag, which makes a tag of each name typed that is none (a paste may leave several) in
 * the draft, saved with the record.
 * @param {{ names: string[], add: (keys: string[]) => void,
 *   make: (name: string, pub: boolean) => string }} p
 */
function NewTagBar({ names, add, make }) {
  const [priv, setPriv] = useState(true);
  return html`
    <label class="tag-private"><${Switch} on=${priv} onChange=${setPriv} label="Private" />
      Private</label>
    <span class="spacer"></span>
    <button type="button" class="btn sm" onClick=${() =>
      add(names.map((n) => make(n, !priv)))}>New Tag</button>
  `;
}

/**
 * The tags field for a record's `tagIds` (S12.18.12): the record's tags as chips, the tags the
 * user sees listed as they type, the most used first; a name no tag has stays in the box,
 * refused at Save until New Tag makes it. A tag this draft made and no longer names goes with
 * it. On a record the user only reads (`readOnly`, why), nothing is added: only their own
 * private chips come off, the rest locked (S2.6.1); with none of theirs on it, it reads.
 * @param {{ rec: import('../app/draft.js').Record, draft: import('../app/draft.js').Draft,
 *   label?: string, id?: string, hint?: string, placeholder?: string, disabled?: boolean,
 *   name?: string, autoGrow?: boolean, readOnly?: string | null }} p
 */
export function TagsField(
  {
    rec,
    draft,
    label = 'Tags',
    id,
    hint,
    placeholder,
    disabled,
    name = 'tagIds',
    autoGrow,
    readOnly,
  },
) {
  const list = useList('/tags');
  const saved = /** @type {any[]} */ (list.data) || [];
  // The tags this draft makes, beside the ones saved.
  const made = /** @type {TagRec[]} */ (draft.records.filter((r) => r instanceof TagRec));
  // A private tag before a public one of its name: an exact name is the user's own first.
  const listed = [...saved].sort((a, b) =>
    a.name === b.name ? Number(a.public) - Number(b.public) : 0
  );
  const items = [
    ...listed.map((t) => ({ key: t.id, label: t.name, uses: t.uses, ...tagLook(t) })),
    // Each made with the name typed; its colour the next in turn, as the server gives it.
    ...made.map((r, i) => ({
      key: r.id,
      label: String(r.get('name')),
      uses: 0,
      ...tagLook({ colour: saved.length + i, public: !!r.get('public') }),
    })),
  ];
  const ids = /** @type {string[]} */ (rec.get(name) || []);
  const set = (/** @type {string[]} */ keys) => {
    for (const r of made) if (!keys.includes(r.id)) draft.remove(r);
    rec.set(name, keys);
  };
  // What the box holds that is no tag's name is refused at Save (S12.18.12.1); a tag's whole
  // name becomes a chip when the field is left.
  const heard = (/** @type {string} */ text) => {
    const t = text.trim().toLowerCase();
    const none = t && !items.some((i) => i.label === t);
    rec.inputAs(name, text, () => (none ? { error: NOT_A_TAG } : { value: {} }));
  };
  const make = (/** @type {string} */ n, /** @type {boolean} */ pub) =>
    draft.add(TagRec, { name: n.toLowerCase(), public: pub }).id;
  const error = rec.error(name);
  // Read only: a chip is locked unless it is one of the user's private tags (the private tags
  // listed are always theirs).
  const own = new Set(saved.filter((t) => !t.public).map((t) => t.id));
  const locked = readOnly
    ? Object.fromEntries(ids.filter((k) => !own.has(k)).map((k) => [k, readOnly]))
    : {};
  // Read only, the box is live once it holds one of the user's own private tags, all they may
  // change on it (S2.6.1), and stays so as they come off; else it reads as any field does, and
  // a dialog that reads leaves it out when it holds none (S12.18.6).
  const mine = useRef(false);
  if (readOnly && ids.some((k) => own.has(k))) mine.current = true;
  return html`
    <${Field} label=${label} id=${id} error=${error} hint=${hint}>
      <${TagInput} value=${ids} items=${items} onChange=${set} confirmed=${true}
        slot=${NewTagBar} slotProps=${{ make }} addWhy=${readOnly || null} locked=${locked}
        readonly=${readOnly ? !mine.current : undefined}
        onText=${heard} bad=${!!error} placeholder=${placeholder} disabled=${disabled}
        autoGrow=${autoGrow} />
      </${Field}>
  `;
}
