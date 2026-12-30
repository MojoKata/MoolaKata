// The tabs of one browser share its session cookie, so a password change in one ends the session
// every one of them sends with (requirements S13.7.1). Over a BroadcastChannel the changing tab
// says so before it sends the change; every other tab holds the requests it is asked for and
// lets those in flight finish, then answers; the change goes once all have, or once ANSWER_MS
// passes, so a closed or frozen tab cannot hold it; then it says it changed, and each goes on
// with the cookie the browser now holds. Loaded after the first paint (S17.3.4): a change waits
// for it.
import { hold } from './client.js';

/** The channel's name, the same in every tab of the browser. */
export const NAME = 'mk-session';
/** How long a change waits for the other tabs' answers. */
export const ANSWER_MS = 5000;
/** How long a tab holds for a change that never says it ended (its tab gone mid-change). */
export const HOLD_MS = 30000;

/**
 * A tab on `channel`, holding through `c` (this page's API client, `hold`).
 * @param {{ hold: typeof hold }} c
 * @param {BroadcastChannel | null} channel null where the browser has none: the tab alone
 * @param {{ answerMs?: number, holdMs?: number }} [waits] ANSWER_MS and HOLD_MS, by default
 */
export function join(c, channel, { answerMs = ANSWER_MS, holdMs = HOLD_MS } = {}) {
  const me = crypto.randomUUID();
  /** The other tabs that said they are here. */
  const tabs = new Set();
  /** The changes another tab makes, each one's release and the tab making it. */
  const held = new Map();
  /** The changes this tab makes, each one's answer as a tab gives it. */
  const waiting = new Map();
  /** @param {any} m */
  const say = (m) => channel?.postMessage({ ...m, from: me });
  /** @param {string} id */
  const release = (id) => {
    held.get(id)?.resume();
    held.delete(id);
  };

  /** @param {MessageEvent} e */
  const heard = ({ data: m }) => {
    if (!m || m.from === me) return;
    if (m.kind === 'hello') say({ kind: 'here' });
    if (m.kind === 'hello' || m.kind === 'here') tabs.add(m.from);
    if (m.kind === 'bye') {
      tabs.delete(m.from);
      for (const answer of waiting.values()) answer(m.from);
      for (const [id, h] of held) if (h.from === m.from) release(id);
    }
    if (m.kind === 'changing') {
      tabs.add(m.from);
      const h = c.hold();
      const timer = setTimeout(() => release(m.id), holdMs);
      held.set(m.id, {
        from: m.from,
        resume: () => {
          clearTimeout(timer);
          h.resume();
        },
      });
      h.drained.then(() => say({ kind: 'ready', id: m.id }));
    }
    if (m.kind === 'ready') waiting.get(m.id)?.(m.from);
    if (m.kind === 'changed') release(m.id);
  };
  channel?.addEventListener('message', heard);
  say({ kind: 'hello' });

  /**
   * `send`, the request that swaps the session (made with `swap`), once this tab's requests in
   * flight and every other tab's are answered; every tab's others are held until it is.
   * @template T
   * @param {() => Promise<T>} send
   * @returns {Promise<T>}
   */
  async function changing(send) {
    const id = crypto.randomUUID();
    const h = c.hold();
    const left = new Set(tabs);
    const others = new Promise((done) => {
      const finish = () => {
        clearTimeout(timer);
        waiting.delete(id);
        done(undefined);
      };
      const timer = setTimeout(finish, left.size ? answerMs : 0);
      waiting.set(id, (/** @type {string} */ from) => {
        left.delete(from);
        if (!left.size) finish();
      });
    });
    say({ kind: 'changing', id });
    try {
      await Promise.all([h.drained, others]);
      return await send();
    } finally {
      say({ kind: 'changed', id });
      h.resume();
    }
  }

  return {
    changing,
    /** The page is going: a change waits for it no longer, and its own holds are let go. */
    leave: () => say({ kind: 'bye' }),
    /** The page is back (from the back-forward cache). */
    back: () => say({ kind: 'hello' }),
    close: () => {
      channel?.removeEventListener('message', heard);
      for (const id of [...held.keys()]) release(id);
    },
  };
}

/** @type {ReturnType<typeof join> | null} */
let tab = null;

/** This page's tab, joined once, at its first call. */
export function install() {
  if (tab) return tab;
  const t = tab = join(
    { hold },
    typeof BroadcastChannel === 'function' ? new BroadcastChannel(NAME) : null,
  );
  addEventListener('pagehide', () => t.leave());
  addEventListener('pageshow', (e) => /** @type {PageTransitionEvent} */ (e).persisted && t.back());
  return t;
}
