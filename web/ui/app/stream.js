// The live stream (requirements S12.6): one EventSource per page. It carries what changed, never
// data; a screen whose data changed reloads it through its usual routes.
import { signal } from '@preact/signals';
import { version } from './config.js';
import { api } from '../api/client.js';
import { toast } from '../kit/toast.js';
import { parseJson } from '../kit/dec.js';

/** A counter per kind of change; screens subscribe by reading it. */
export const changes = signal(/** @type {Record<string, number>} */ ({}));
/** The navigation's counts, from the server. */
export const badges = signal(/** @type {Record<string, number>} */ ({}));
/**
 * The records the stream said were deleted while this page was open, by id: a list showing one
 * drops it at once, before it asks for anything of it (S12.6).
 */
export const deleted = signal(/** @type {Set<string>} */ (new Set()));
/** True once the server says it runs another version than this page (S12.1.4). */
export const updated = signal(false);

/** @type {EventSource | null} */
let source = null;
/** @type {(state: string) => void} */
let onEnded = () => {};

/** @param {string} kind */
function bump(kind) {
  changes.value = { ...changes.value, [kind]: (changes.value[kind] || 0) + 1 };
}

/** @param {string} id a record the stream said was deleted */
export function gone(id) {
  if (!deleted.value.has(id)) deleted.value = new Set([...deleted.value, id]);
}

/** The navigation's counts again, after something that changes them. */
export function refreshBadges() {
  api.get('/badges').then((b) => (badges.value = b), () => {});
}

/** @param {(state: string) => void} ended */
export function connect(ended) {
  onEnded = ended;
  if (source) return;
  source = new EventSource('/ui/api/events');
  source.addEventListener('hello', (e) => {
    const data = parseJson(/** @type {MessageEvent} */ (e).data);
    if (data.version && data.version !== version) updated.value = true;
    badges.value = data.badges || {};
  });
  for (
    const kind of [
      'prices',
      'quotes',
      'import',
      'transactions',
      'share',
      'job',
      'activity',
      'task',
      'signup',
      'alert',
      'document',
      'category',
      'saved',
    ]
  ) {
    source.addEventListener(kind, () => bump(kind));
  }
  source.addEventListener('document', (e) => {
    const data = parseJson(/** @type {MessageEvent} */ (e).data || '{}');
    if (data?.deleted && data.id) gone(data.id);
  });
  // A new alert shows at once, with its count on the badge (S12.11.4). The event names no
  // alert (S12.6): the newest is read through the API.
  source.addEventListener('alert', () => {
    api.get('/alerts').then((/** @type {any} */ r) => {
      const a = r?.open?.[0];
      toast(a ? `New alert: ${a.title.text ?? a.title}` : 'A new alert');
    }).catch(() => toast('A new alert'));
  });
  for (const kind of ['alert', 'badges', 'signup']) {
    source.addEventListener(kind, refreshBadges);
  }
  source.addEventListener('session', (e) => {
    const data = parseJson(/** @type {MessageEvent} */ (e).data);
    disconnect();
    onEnded(data.state);
  });
  source.onerror = () => {
    // The browser reconnects by itself; a closed session shows on the next request.
  };
}

export function disconnect() {
  source?.close();
  source = null;
}

/**
 * A request that ends this browser's session and sets a new one (a password change, S13.7.1):
 * the stream closes before it, since its session ends, and opens again after it on the new one.
 * @template T
 * @param {() => Promise<T>} send the change, through `api/tabs.js`, which holds the others
 */
export async function renewing(send) {
  const open = !!source;
  disconnect();
  try {
    return await send();
  } finally {
    if (open) connect(onEnded);
  }
}
