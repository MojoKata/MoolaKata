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

/**
 * A copy of what is dragged, following the pointer along one axis above the page until it is
 * dropped, placed so the line showing where it lands and its neighbours stay in sight: a
 * column's header below the headers (its top at 90% of the header's height), a row below the
 * pointer and 20px to the right of where the row is.
 * @param {HTMLElement} el @param {{ clientX: number, clientY: number }} start @param {'x' | 'y'} axis
 */
export function dragGhost(el, start, axis) {
  const box = el.getBoundingClientRect();
  const ghost = /** @type {HTMLElement} */ (el.cloneNode(true));
  for (const n of [ghost, ...ghost.querySelectorAll('*')]) {
    for (const a of ['id', 'data-at', 'tabindex', 'role', 'data-col-id']) n.removeAttribute(a);
  }
  ghost.setAttribute('aria-hidden', 'true');
  ghost.classList.add('grid-ghost');
  // Laid out as drawn: the grid's template is not where it is hung.
  const drawn = getComputedStyle(el);
  ghost.style.display = drawn.display;
  ghost.style.gridTemplateColumns = drawn.gridTemplateColumns;
  ghost.style.alignItems = drawn.alignItems;
  ghost.style.width = `${box.width}px`;
  ghost.style.height = `${box.height}px`;
  const below = 12;
  ghost.style.left = `${axis === 'y' ? box.left + 20 : box.left}px`;
  ghost.style.top = `${axis === 'y' ? start.clientY + below : box.top + box.height * 0.9}px`;
  document.body.appendChild(ghost);
  document.body.classList.add('grid-dragging');
  const dx = start.clientX - box.left;
  return {
    /** @param {{ clientX: number, clientY: number }} m */
    move(m) {
      if (axis === 'y') ghost.style.top = `${m.clientY + below}px`;
      else ghost.style.left = `${m.clientX - dx}px`;
    },
    drop() {
      ghost.remove();
      document.body.classList.remove('grid-dragging');
    },
  };
}
