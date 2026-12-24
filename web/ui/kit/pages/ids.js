// The kit pages' ids, for talking about a component: a letter for each page and a number for
// each of its demos, G3 the data grid page's third. A demo's number is its place in its page's
// list here, not on the page: a demo added goes at the end of the list, and one removed leaves
// its place empty (null), so no id is ever given to another demo.

/** Each page's letter, by the name its address takes (#grid). */
export const LETTERS = /** @type {Record<string, string>} */ ({
  numbers: 'N',
  tags: 'L',
  dates: 'T',
  fields: 'F',
  state: 'A',
  overlays: 'D',
  notes: 'O',
  grid: 'G',
  theme: 'H',
  colour: 'C',
});

/** Each page's demos, by their own id (`data-demo`), in the order their numbers were given. */
export const DEMOS = /** @type {Record<string, (string | null)[]>} */ ({
  numbers: [
    'amount',
    'amount-filled',
    'amount-natural',
    'amount-bounded',
    'quantity',
    'percent',
    'refused',
    'off',
    'read',
    'held-dec',
    'held-number',
    'held-minor',
    'btc-in-sats',
    'btc-page-unit',
    'btc-own-unit',
    'sats-in-btc',
  ],
  tags: ['tags', 'tags-filled', 'people', 'many', 'one-line', 'tags-off', 'tags-read', 'confirmed'],
  dates: [
    'date',
    'date-east',
    'date-west',
    'date-filled',
    'date-bounded',
    'date-refused',
    'date-read',
    'time',
    'time-filled',
    'time-read',
  ],
  fields: [
    'text',
    'password',
    'secret',
    'password-clear',
    'secret-clear',
    'select-clear',
    'spin-step',
    'spin-clear',
    'spin-unit-clear',
    'home-end',
    'select',
    'select-long',
    'select-groups',
    'select-arriving',
    'select-server',
    'select-read',
    'switch',
    'switch-off',
    'seg',
    'count',
    'spin',
    'spin-read',
    'value',
    'read-value',
    'field-error',
  ],
  state: ['actions', 'pills', 'attention', 'empty', 'chips', 'tabs', 'avatars', 'loading'],
  overlays: ['dialog', 'info-bar', 'confirm', 'menu', 'menu-long', 'toast'],
  notes: ['note', 'note-empty', 'note-read', 'note-off', 'note-long'],
  grid: [
    'held',
    'paged',
    'report',
    'order',
    'grouped',
    'empty',
    'failed',
    'read',
    'edit',
    'tools',
    'flow',
    'gallery',
  ],
  theme: ['tokens', 'icons'],
  colour: ['colour-icon', 'colour-swatch', 'colour-off', 'colour-past'],
});

/** A demo's id (G3), or '' for one not listed. @param {string} page @param {string} demo */
export function tagOf(page, demo) {
  const i = (DEMOS[page] ?? []).indexOf(demo);
  return i < 0 ? '' : `${LETTERS[page]}${i + 1}`;
}

/** The page and demo an id names (G3 → grid, report), or null. @param {string} tag */
export function fromTag(tag) {
  const m = /^([A-Z])(\d+)$/.exec(tag);
  if (!m) return null;
  const page = Object.keys(LETTERS).find((k) => LETTERS[k] === m[1]);
  const demo = page ? DEMOS[page][Number(m[2]) - 1] : null;
  return page && demo ? { page, demo } : null;
}
