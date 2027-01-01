// The questions a save asks first (requirements S12.15.4, S13.8.11.5): a series of small
// boxes over the page or the dialog that saves, one question each, *<what will change>? <what
// it means>*. The first of several has Cancel and Next at its right; one between has Back at its
// left and Cancel and Next at its right; the last has Confirm in place of Next, with Back at its
// left after an earlier one; a single question has Cancel and Confirm. A question that offers
// several answers lists them, one to choose; one that offers a single answer is answered by
// going on. Cancel answers nothing and closes the series.
import { signal } from '@preact/signals';
import { useEffect, useRef, useState } from 'preact/hooks';
import { html } from './html.js';
import { said } from './amount.js';
import { hostHere } from './setup.js';

/**
 * A question as the server asks it: its record, code, words in pieces and answers.
 * @typedef {{ recordId: string, code: string, text: string, values?: any, parts?: any[],
 *   answers: { code: string, text: string }[] }} Question
 * @typedef {{ recordId: string, code: string, answer: string }} Answer
 */

/** @type {import('@preact/signals').Signal<{ qs: Question[],
 *   resolve: (v: Answer[] | null) => void, back: HTMLElement | null } | null>} */
const asked = signal(null);

/**
 * Ask a save's questions, one box each: the answers, or null for Cancel.
 * @param {Question[]} qs @returns {Promise<Answer[] | null>}
 */
export function askQuestions(qs) {
  return new Promise((resolve) => {
    asked.value?.resolve(null);
    asked.value = {
      qs,
      resolve,
      back: /** @type {HTMLElement | null} */ (document.activeElement),
    };
  });
}

/** @param {Answer[] | null} answers */
function finish(answers) {
  const q = asked.value;
  if (!q) return;
  asked.value = null;
  q.resolve(answers);
  setTimeout(() => q.back?.focus?.(), 0);
}

/**
 * A question's words split at its question mark: what will change, then what it means.
 * @param {Question} q @returns {[any[], any[]]}
 */
export function split(q) {
  const pieces = q.parts?.length ? q.parts : [q.text];
  const at = pieces.findIndex((p) => typeof p === 'string' && p.includes('? '));
  if (at < 0) return [pieces, []];
  const p = /** @type {string} */ (pieces[at]);
  const cut = p.indexOf('? ') + 1;
  const tail = p.slice(cut + 1);
  return [[...pieces.slice(0, at), p.slice(0, cut)], [
    ...(tail ? [tail] : []),
    ...pieces.slice(at + 1),
  ]];
}

/**
 * Words in pieces as the screen draws them.
 * @param {Question} q @param {any[]} pieces
 */
function drawn(q, pieces) {
  return said({ text: '', values: q.values || {}, parts: pieces });
}

/**
 * The buttons of the box at `at` of `n`: Back at the left after an earlier one; Cancel, and
 * Next or Confirm, at the right.
 * @param {number} at @param {number} n
 */
export function buttonsOf(at, n) {
  return { back: at > 0, go: at === n - 1 ? 'Confirm' : 'Next' };
}

hostHere('questions', QuestionsHost);

export function QuestionsHost() {
  const q = asked.value;
  const [at, setAt] = useState(0);
  const [chosen, setChosen] = useState(/** @type {{ [key: string]: string }} */ ({}));
  const cancel = useRef(/** @type {HTMLButtonElement | null} */ (null));
  useEffect(() => {
    setAt(0);
    setChosen({});
  }, [q]);
  useEffect(() => {
    if (!q) return;
    cancel.current?.focus();
    // Ahead of a dialog's own keys, so Escape cancels here and leaves the dialog open.
    const onKey = (/** @type {KeyboardEvent} */ e) => {
      if (e.key !== 'Escape') return;
      e.preventDefault();
      e.stopImmediatePropagation();
      finish(null);
    };
    document.addEventListener('keydown', onKey, true);
    return () => document.removeEventListener('keydown', onKey, true);
  }, [q, at]);
  if (!q) return null;
  const n = q.qs.length;
  const one = q.qs[Math.min(at, n - 1)];
  const key = `${one.recordId} ${one.code}`;
  const answer = one.answers.length === 1 ? one.answers[0].code : chosen[key];
  const { back, go } = buttonsOf(at, n);
  const [change, means] = split(one);
  // Only while the question is answered: its button is off until then.
  const next = () => {
    const now = { ...chosen, [key]: /** @type {string} */ (answer) };
    setChosen(now);
    if (at < n - 1) return setAt(at + 1);
    finish(q.qs.map((x) => ({
      recordId: x.recordId,
      code: x.code,
      answer: x.answers.length === 1 ? x.answers[0].code : now[`${x.recordId} ${x.code}`],
    })));
  };
  return html`
    <div class="confirm-scrim" onClick=${(/** @type {any} */ e) =>
      e.target === e.currentTarget && finish(null)}>
      <div class="dialog-ask-box question" role="alertdialog" aria-modal="true"
        aria-labelledby="question-title" aria-describedby=${means.length
          ? 'question-detail'
          : undefined}
        data-code=${one.code}>
        ${n > 1 ? html`<div class="small dim">${at + 1} of ${n}</div>` : null}
        <h3 id="question-title">${drawn(one, change)}</h3>
        ${means.length
          ? html`<p class="small dim" id="question-detail">${drawn(one, means)}</p>`
          : null}
        ${one.answers.length > 1
          ? html`<div role="radiogroup" aria-labelledby="question-title" class="answers">
            ${
            one.answers.map((a) =>
              html`
                <label class="answer"><input type="radio" name="question-answer" value=${a.code}
                  data-code=${a.code} checked=${chosen[key] === a.code}
                  onChange=${() => setChosen({ ...chosen, [key]: a.code })} />${a.text}</label>
              `
            )
          }
          </div>`
          : null}
        <div class="dialog-ask-buttons">
          ${back
            ? html`
              <button type="button" class="btn" onClick=${() => setAt(at - 1)}>Back</button>
              <span class="spacer"></span>
            `
            : null}
          <button type="button" class="btn" ref=${cancel} onClick=${() =>
            finish(null)}>Cancel</button>
          <button type="button" class="btn primary" disabled=${!answer} onClick=${next}>${go}</button>
        </div>
      </div>
    </div>
  `;
}
