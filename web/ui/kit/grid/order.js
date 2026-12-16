// Moving a row or a column (#680): the list with one item taken out and put in at another place.

/**
 * @template T @param {T[]} list @param {number} from @param {number} to the place it ends at
 * @returns {T[]}
 */
export function moveItem(list, from, to) {
  if (from === to || from < 0 || from >= list.length) return list;
  const out = [...list];
  const [item] = out.splice(from, 1);
  out.splice(Math.max(0, Math.min(out.length, to)), 0, item);
  return out;
}

/**
 * Where a dragged item lands: the gap nearest the pointer among the items' edges, given as
 * [start, end] spans along the axis, as the place it ends at once taken out.
 * @param {[number, number][]} spans @param {number} at the pointer @param {number} from
 */
export function dropPlace(spans, at, from) {
  let gap = spans.length;
  for (let i = 0; i < spans.length; i++) {
    if (at < (spans[i][0] + spans[i][1]) / 2) {
      gap = i;
      break;
    }
  }
  return gap > from ? gap - 1 : gap;
}
