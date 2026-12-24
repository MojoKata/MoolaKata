// The palette (requirements S12.8.1): twelve colours by key, c1 to c12, each theme setting every
// key's colour and the colour of text on it (theme/tokens.css: --c3, --c3-text). What takes a
// colour (a chart's series, a tag, the household's avatar, a linked household's window) keeps
// its key, never the colour, so a theme can change a key's shade and nothing kept changes. A key
// is an index: one past this palette, from a newer release over a link, is folded onto one it
// has, never refused.

/** Each key's name for a screen reader (*teal*), in the palette's order: c1 first. */
const NAMES = [
  'red',
  'orange',
  'yellow',
  'olive',
  'green',
  'teal',
  'cyan',
  'blue',
  'periwinkle',
  'violet',
  'purple',
  'magenta',
];

/**
 * A colour of the palette: its key, its name, and how it and the text on it are drawn.
 * @typedef {{ key: string, name: string, css: string, text: string }} Colour
 */

/** @type {readonly Colour[]} */
export const PALETTE = NAMES.map((name, i) => ({
  key: `c${i + 1}`,
  name,
  css: `var(--c${i + 1})`,
  text: `var(--c${i + 1}-text)`,
}));

/** The nth colour in turn, from 0, modulo the palette's size (S2.6.1.5.1). @param {number} n */
export const inTurn = (n) => PALETTE[n % PALETTE.length].key;

/**
 * A key as this palette holds it: `c<k>` is the ((k − 1) mod N) + 1th colour, so a key past the
 * palette has one of its colours. Anything else is no key: undefined.
 * @param {unknown} key @returns {string | undefined}
 */
export function paletteKey(key) {
  const m = /^c([1-9][0-9]*)$/.exec(typeof key === 'string' ? key : '');
  // Exact however long the number: a peer's key is never refused.
  return m ? inTurn(Number((BigInt(m[1]) - 1n) % BigInt(PALETTE.length))) : undefined;
}

/**
 * The colour of a key, folded onto the palette; one that is no key, `fallback`'s.
 * @param {unknown} key @param {string} [fallback] @returns {Colour}
 */
export function colourOf(key, fallback = 'c1') {
  const k = paletteKey(key) || fallback;
  return /** @type {Colour} */ (PALETTE.find((c) => c.key === k));
}

/**
 * A key's colour behind the text that reads on it, as a style.
 * @param {unknown} key @param {string} [fallback]
 */
export function onColour(key, fallback) {
  const c = colourOf(key, fallback);
  return { background: c.css, color: c.text };
}
