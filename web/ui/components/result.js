// A long list read as one result in a data grid (requirements S12.20.1.1, S13.8.5): its rows
// fetched a block at a time through the cursor its first block gave, each block checked against
// its neighbours, and asked whether it is out of date when the live stream says what it lists
// changed (S12.6). Another query is another result.
import { useEffect, useMemo } from 'preact/hooks';
import { api } from '../api/client.js';
import { changes } from '../app/stream.js';
import { PagedRows } from '../kit/grid/source.js';

/**
 * @param {string} path the list's route, `…/newer` beside it its out-of-date check
 * @param {{ [k: string]: any }} query its filters and order: another query, another result
 * @param {string[]} kinds the live stream's events that may mean it changed
 */
export function useResult(path, query, kinds) {
  const key = JSON.stringify(query);
  const source = useMemo(
    () =>
      new PagedRows({
        fetch: (offset, limit, cursorToken) =>
          api.get(path, { ...query, offset, limit, cursorToken: cursorToken ?? undefined }),
        key: (/** @type {any} */ r) => r.id,
      }),
    [path, key],
  );
  useEffect(() => {
    if (!source.token) return;
    const { sort: _sort, ...filters } = query;
    api.get(`${path}/newer`, { ...filters, cursorToken: source.token }).then(
      (r) => r.outOfDate && source.markStale(),
      () => {},
    );
  }, kinds.map((k) => changes.value[k] || 0));
  return { source, key, reload: () => source.reset() };
}
