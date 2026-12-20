// Type down's state in a list or a menu (requirements S12.1.3), and the mark on what it found:
// small, as every page's first screen has a picker or a menu; the rules are typedown.js's.
import { useReducer, useRef } from 'preact/hooks';
import { html } from './html.js';
import { marked, searchable, seek } from './typedown.js';

/** The rows a list without a header shows at most before it scrolls (S12.20.18.2). */
export const MAX_ROWS = 10;

/**
 * Type down's state and its keys: a prefix kept while characters are typed, the highlight moved
 * to the first row from it down whose words start with it, and how much of that row it marks.
 * @param {{ count: number, wordsAt: (i: number) => string | undefined, active: number,
 *   setActive: (i: number) => void,
 *   find?: (prefix: string, after: number) => Promise<number | null> }} o
 */
export function useTypeDown(o) {
  const state = useRef({ prefix: '', hit: false, asked: 0 });
  const [, redraw] = useReducer((n) => n + 1, 0);
  const live = useRef(o);
  live.current = o;
  /** @param {string} prefix @param {boolean} hit */
  const settle = (prefix, hit) => {
    state.current = { ...state.current, prefix, hit };
    redraw(0);
  };
  return {
    /** How many of row `i`'s characters the prefix marks. @param {number} i */
    mark: (/** @type {number} */ i) => {
      const s = state.current, w = live.current.wordsAt(i);
      return s.hit && i === live.current.active && w !== undefined ? marked(w, s.prefix) : 0;
    },
    /** Starts the prefix afresh: an arrow, a click, the list closing. */
    reset: () => settle('', false),
    /**
     * A key typed: true where it was type down's.
     * @param {{ key: string, ctrlKey?: boolean, metaKey?: boolean, altKey?: boolean }} e
     */
    key(e) {
      if (!searchable(e)) {
        if (!['Shift', 'Control', 'Alt', 'Meta'].includes(e.key)) settle('', false);
        return false;
      }
      const { count, wordsAt, active, setActive, find } = live.current;
      const prefix = state.current.prefix + e.key;
      const found = seek(prefix, Math.max(0, active), count, wordsAt);
      if ('at' in found) {
        if (found.at !== null) setActive(found.at);
        settle(prefix, found.at !== null);
        return true;
      }
      // Past the rows held: the server finds the next match from there, and only the latest
      // answer counts.
      settle(prefix, false);
      if (!find) return true;
      const asked = ++state.current.asked;
      find(prefix, found.ask - 1).then((at) => {
        if (asked !== state.current.asked || state.current.prefix !== prefix) return;
        if (at !== null) live.current.setActive(at);
        settle(prefix, at !== null);
      }, () => settle(prefix, false));
      return true;
    },
  };
}

/**
 * Words with the first `n` characters marked, as type down marks its match.
 * @param {string} words @param {number} n
 */
export const withMark = (words, n) =>
  n ? html`<mark class="typed">${words.slice(0, n)}</mark>${words.slice(n)}` : words;
