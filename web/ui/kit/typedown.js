// Type down (requirements S12.1.3): each character typed adds to a prefix, and the highlight
// moves down from where it is to the first row whose words start with it. Pure, so a picker, a
// menu and their tests share the same rules.

/** Text as type down compares it: case and accents ignored, as a text filter's (S13.8.5.4). @param {string} t */
export const fold = (t) => String(t ?? '').normalize('NFD').replace(/\p{M}/gu, '').toLowerCase();

/**
 * Whether a key adds to the prefix: a letter, a digit, punctuation or a space, typed alone.
 * @param {{ key: string, ctrlKey?: boolean, metaKey?: boolean, altKey?: boolean }} e
 */
export const searchable = (e) =>
  !e.ctrlKey && !e.metaKey && !e.altKey && /^[\p{L}\p{N}\p{P}\p{S} ]$/u.test(e.key);

/**
 * Where a prefix leads, from row `from` down (that row included): the first whose words start
 * with it (`at`), none (`at: null`), or a row not read yet where the rows held run out (`ask`:
 * the server is asked from there, S12.20.18.3).
 * @param {string} prefix @param {number} from @param {number} count
 * @param {(i: number) => string | undefined} wordsAt a row's words; undefined where not read yet
 * @returns {{ at: number | null } | { ask: number }}
 */
export function seek(prefix, from, count, wordsAt) {
  const p = fold(prefix);
  for (let i = Math.max(0, from); i < count; i++) {
    const w = wordsAt(i);
    if (w === undefined) return { ask: i };
    if (fold(w).startsWith(p)) return { at: i };
  }
  return { at: null };
}

/** How many of a row's characters the prefix marks: none where it doesn't lead it. @param {string} words @param {string} prefix */
export const marked = (words, prefix) =>
  prefix && fold(words).startsWith(fold(prefix)) ? prefix.length : 0;
