// A data grid's tools laid out (S12.20.15): which go at a place's start, beside its content and
// at its end, in what order, and which the keys stop at. Draws nothing.

/**
 * A tool. `glyph` names the kit's icon (or `text` draws a character); `tip` is its tooltip and,
 * for one that may be pressed, its name. `at`: where in its place, `'end'` unless said. `order`
 * sorts the tools of one place, smaller first, 0 unless said (the column menu's ⋮ is 100).
 * `shown: 'hover'` shows it only while its row (a header: its cell) is pointed at or holds the
 * keyboard. `cls`: classes of its own (the kit's `tone-…`, or the app's). `disabled` shows it
 * off, `why` its tooltip then. `help` names the guide's section the help pane opens at while it
 * holds the focus (S12.7). `asks`: a row action that opens a dialog or asks first, its name
 * ending in "…" (S12.20.19).
 * @typedef {{ glyph?: string, text?: string, tip?: string, label?: string,
 *   at?: 'start' | 'end' | 'content', order?: number, shown?: 'always' | 'hover', cls?: string,
 *   passive?: boolean, disabled?: boolean, why?: string, help?: string, asks?: boolean,
 *   onClick?: (e: Event) => void }} Tool
 */

/**
 * A place's tools laid out: at its start, beside its content and at its end, each sorted by
 * `order` (equals as given); and the ones the keys stop at before the place itself and after
 * it, in the order they meet them. In a column of figures, set to the right, the content's
 * tools come before the figures, on their open side.
 * @param {readonly Tool[]} tools @param {boolean} num
 */
export function arrange(tools, num) {
  const at = (/** @type {string} */ where) =>
    tools
      .map((t, i) => ({ t, i }))
      .filter(({ t }) => (t.at ?? 'end') === where)
      .sort((a, b) => (a.t.order ?? 0) - (b.t.order ?? 0) || a.i - b.i)
      .map(({ t }) => t);
  const start = at('start'), content = at('content'), end = at('end');
  const stops = (/** @type {Tool[]} */ l) => l.filter((t) => !t.passive);
  return {
    start,
    content,
    end,
    before: [...stops(start), ...(num ? stops(content) : [])],
    after: [...(num ? [] : stops(content)), ...stops(end)],
  };
}

/** @typedef {ReturnType<typeof arrange>} Arranged */

/**
 * A tool's place among the stops: -n…-1 before the place itself, 1…n after it; 0 for none.
 * @param {Arranged} a @param {Tool} t
 */
export function partOf(a, t) {
  const b = a.before.indexOf(t);
  if (b >= 0) return b - a.before.length;
  const f = a.after.indexOf(t);
  return f >= 0 ? f + 1 : 0;
}
