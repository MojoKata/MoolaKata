// A receipt's lines (requirements S9.8.9) worked into what they fill: whether they add up, the
// parts a transaction is split into by them (S9.8.9.4), and a gift's cost from some of them
// (S7.8.9). Pure, so each rule is tested on its own.
import { Dec } from '../kit/dec.js';

/**
 * @typedef {{ id: string, amount: Dec | string, quantity?: Dec | string }} LineIn
 */

const ZERO = Dec.parse('0');
const NO_CENTS = Dec.parse('0.00');

/**
 * Whether the lines and the tax add up to the document's amount (S9.8.9.3): null without lines,
 * as a document with none has no flag; false without an amount to add up to.
 * @param {LineIn[]} lines @param {Dec | string | null | undefined} tax
 * @param {Dec | string | null | undefined} total
 * @returns {boolean | null}
 */
export function addsUp(lines, tax, total) {
  if (!lines.length) return null;
  if (total == null || total === '') return false;
  return linesSum(lines).add(Dec.of(tax || '0')).eq(Dec.of(total));
}

/** The lines' amounts added up. @param {LineIn[]} lines */
export function linesSum(lines) {
  return Dec.sum(lines.map((l) => Dec.of(l.amount)));
}

/**
 * Per line, the line it goes with: itself, or for a discount (a negative line) the nearest line
 * above that isn't one, which it follows (S9.8.9.4.1, S7.8.9.1). A discount with no line above
 * it goes with itself.
 * @param {LineIn[]} lines @returns {number[]}
 */
export function followed(lines) {
  /** @type {number[]} */
  const out = [];
  let last = -1;
  lines.forEach((l, i) => {
    const discount = Dec.of(l.amount).isNegative();
    if (!discount) last = i;
    out.push(discount && last >= 0 ? last : i);
  });
  return out;
}

/**
 * The parts of a transaction split by its receipt's lines (S9.8.9.4.2): the lines sharing a
 * category are one part, in the order of their first line, a discount in its line's; the tax
 * spread in proportion to the parts' amounts, each rounded to the cent, the cent left over going
 * to the largest part (the first of equals); each part with the transaction's sign.
 * @param {LineIn[]} lines
 * @param {(string | null)[]} categories each line's category, as chosen
 * @param {Dec | string | null | undefined} tax
 * @param {Dec | string} amount the transaction's
 * @returns {{ categoryId: string | null, amount: Dec, lineIds: string[] }[]}
 */
export function splitParts(lines, categories, tax, amount) {
  const by = followed(lines);
  /** @type {Map<string | null, { categoryId: string | null, lines: Dec, lineIds: string[] }>} */
  const parts = new Map();
  lines.forEach((l, i) => {
    const cat = categories[by[i]] ?? null;
    if (!parts.has(cat)) parts.set(cat, { categoryId: cat, lines: ZERO, lineIds: [] });
    const p = /** @type {{ categoryId: string | null, lines: Dec, lineIds: string[] }} */ (
      parts.get(cat)
    );
    p.lines = p.lines.add(Dec.of(l.amount));
    p.lineIds.push(l.id);
  });
  const list = [...parts.values()];
  const shares = spread(list.map((p) => p.lines), Dec.of(tax || '0'));
  const sign = Dec.of(amount).isNegative();
  return list.map((p, i) => {
    const whole = p.lines.add(shares[i]);
    return { categoryId: p.categoryId, amount: sign ? whole.neg() : whole, lineIds: p.lineIds };
  });
}

/**
 * `tax` spread over `amounts` in proportion, each share rounded to the cent, the cent left over
 * by rounding on the largest amount (the first of equals), so the shares add up to `tax`
 * exactly. Amounts that add up to none give it all to the largest.
 * @param {Dec[]} amounts @param {Dec} tax @returns {Dec[]}
 */
export function spread(amounts, tax) {
  if (!amounts.length) return [];
  const total = Dec.sum(amounts);
  const shares = amounts.map((a) => (total.isZero() ? NO_CENTS : tax.mul(a).div(total, 2)));
  let largest = 0;
  amounts.forEach((a, i) => {
    if (a.gt(amounts[largest])) largest = i;
  });
  shares[largest] = shares[largest].add(tax.sub(Dec.sum(shares)));
  return shares;
}

/**
 * A gift's cost from the lines it is (S7.8.9.2): each line ticked, the quantity's share of it
 * (its amount times the quantity over the line's), a discount following its line in the same
 * share, and their share of the receipt's tax in proportion to the lines' amounts. Each figure
 * is rounded to the cent; the cost is the two added.
 * @param {LineIn[]} lines every line of the document
 * @param {Map<string, Dec | string>} picked how many of each line ticked, by its id
 * @param {Dec | string | null | undefined} tax
 * @returns {{ lines: Dec, tax: Dec, cost: Dec }}
 */
export function giftCost(lines, picked, tax) {
  const by = followed(lines);
  let chosen = ZERO;
  lines.forEach((l, i) => {
    const owner = lines[by[i]];
    const q = picked.get(owner.id);
    if (q == null) return;
    const of = Dec.of(owner.quantity ?? '1');
    chosen = chosen.add(Dec.of(l.amount).mul(Dec.of(q)).div(of, 10));
  });
  const all = linesSum(lines);
  const share = all.isZero() ? NO_CENTS : Dec.of(tax || '0').mul(chosen).div(all, 2);
  const part = chosen.round(2);
  return { lines: part, tax: share, cost: part.add(share) };
}

/**
 * How many of a line are left for a gift (S7.8.9.1): the line's quantity, less what gifts use
 * of it (`given`, as read), plus what this gift used of it when read (`mine`), which it may
 * keep. A discount is never left on its own.
 * @param {{ quantity: Dec | string, given: Dec | string }} line
 * @param {Dec | string | null | undefined} mine
 */
export function leftOf(line, mine) {
  return Dec.of(line.quantity).sub(Dec.of(line.given)).add(Dec.of(mine || '0'));
}
