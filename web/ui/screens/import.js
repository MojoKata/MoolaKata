// Importing a file into an account (requirements S1.3.2–S1.3.3): OFX, QFX or CSV, or a
// statement (a PDF or a photo of one) read on the server and checked before it is saved. A CSV
// from an institution seen for the first time asks for its columns, then remembers them.
import { useEffect, useRef, useState } from 'preact/hooks';
import { html } from '../app/html.js';
import { Amt } from '../kit/amount.js';
import { Dec } from '../kit/dec.js';
import { canAdd } from '../app/draft.js';
import { api } from '../api/client.js';
import { finished } from '../api/jobs.js';
import { changes } from '../app/stream.js';
import { cents, date, fromCents, money, symbol } from '../kit/format.js';
import { Dialog, openDialog } from '../kit/dialog.js';
import { TransactionDialog } from './transaction-dialog.js';
import { useDialogGuide } from '../components/help.js';
import { errAt, Field, FormError, Input, Select, Switch, TypedInput } from '../kit/fields.js';
import { Icon } from '../kit/icon.js';
import { toast } from '../kit/toast.js';
import { StatePill } from '../kit/state.js';
import { asNumber, ListGrid, useTyped } from '../components/listgrid.js';
import { isTicked } from '../kit/grid/selection.js';

const LATE = 'The import is taking too long; it carries on, and its result shows later.';

// The columns a mapping names; the last five, a trade history's, only for an account that holds
// instruments (S1.3.2).
const COLUMNS = /** @type {[string, string, boolean?][]} */ ([
  ['date', 'Date column'],
  ['payee', 'Description column'],
  ['amount', 'Amount column'],
  ['debit', 'Debit column'],
  ['credit', 'Credit column'],
  ['balance', 'Running balance column'],
  ['memo', 'Memo column'],
  ['id', 'Transaction id column'],
  ['action', 'Action column', true],
  ['symbol', 'Symbol column', true],
  ['quantity', 'Quantity column', true],
  ['price', 'Price column', true],
  ['fees', 'Fees column', true],
]);

/** @param {{ close: (v?: any) => void, accounts: any[], accountId?: string }} p */
export function ImportDialog({ close, accounts, accountId }) {
  useDialogGuide('dialog-import');
  const writable = accounts.filter((a) => canAdd('Txn', a));
  const [target, setTarget] = useState(accountId || writable[0]?.id || '');
  const [file, setFile] = useState(/** @type {File | null} */ (null));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(/** @type {any} */ (null));
  const [result, setResult] = useState(/** @type {any} */ (null));
  const [mapping, setMapping] = useState(/** @type {any} */ (null));
  const [review, setReview] = useState(/** @type {any} */ (null));
  // A statement kept as it is, without its lines (S1.3.3.6): asked for, or offered when its
  // lines can't be read.
  const [keeping, setKeeping] = useState(false);
  const [kept, setKept] = useState(/** @type {any} */ (null));
  // The upload the server holds for this dialog, let go as soon as the dialog closes
  // (S13.7.6) rather than when it expires.
  const held = useRef(/** @type {string | null} */ (null));
  held.current = mapping?.uploadId || review?.uploadId || kept?.uploadId || error?.uploadId ||
    null;
  useEffect(() => () => {
    if (held.current) api.del(`/imports/${held.current}`).catch(() => {});
  }, []);

  const start = async () => {
    if (!file) return;
    setBusy(true);
    setError(null);
    try {
      const path = keeping ? `/accounts/${target}/statements/keep` : `/accounts/${target}/imports`;
      const job = await finished((await api.upload(path, file)).id, LATE);
      if (job.state === 'failed') setError({ ...job.error });
      else if (job.result.keep) setKept(job.result);
      else if (job.result.needsMapping) setMapping(job.result);
      else if (job.result.parts) setReview({ ...job.result, at: 0 });
      else if (job.result.kind === 'brokerage') {
        setReview({
          ...job.result,
          activity: job.result.activity.map((/** @type {any} */ r) => ({
            ...r,
            include: !r.notRead && !r.ignored,
          })),
        });
      } else if (job.result.needsReview) {
        setReview({
          ...job.result,
          rows: job.result.rows.map((/** @type {any} */ r) => ({
            ...r,
            include: r.present || !r.ignored,
          })),
          accept: false,
        });
      } else setResult(job.result);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };
  const applyMapping = async () => {
    setBusy(true);
    setError(null);
    try {
      const job = await finished(
        (await api.post(`/imports/${mapping.uploadId}/mapping`, {
          mapping: mapping.mapping,
          save: true,
        })).id,
        LATE,
      );
      if (job.state === 'failed') setError({ message: job.error.message });
      else {
        setMapping(null);
        setResult(job.result);
      }
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };
  useEffect(() => {
    if (result) changes.value = { ...changes.value, import: (changes.value.import || 0) + 1 };
  }, [result]);

  if (result) {
    return html`<${Dialog} title="Imported" close=${close} footer=${html`
      <button type="button"
        class="btn primary" onClick=${() => {
          toast(`${result.added} new transactions`);
          close(result);
        }}>Done</button>
    `}>
      <div class="kv">
        <div><div class="k">New</div><div class="v">${result.added}</div></div>
        <div><div class="k">Already here</div><div class="v">${result.matched}</div></div>
        <div><div class="k">Changed since last time</div><div class="v">${result.changed}</div></div>
        <div><div class="k">Transfers matched</div><div class="v">${result.transfers}</div></div>
      </div>
      <p class="small dim">Covers ${date(result.coveredFrom)} to ${date(result.coveredTo)}.</p>
      ${result.warnings.map((/** @type {string} */ w) => html`<div class="notice warn">${w}</div>`)}
    </${Dialog}>`;
  }

  if (kept) return html`<${KeepReview} kept=${kept} close=${close} />`;

  if (review?.kind === 'brokerage') {
    return html`
      <${BrokerageReview} review=${review} setReview=${setReview} close=${close}
        accounts=${accounts} done=${(/** @type {any} */ r) => {
          setReview(null);
          setResult(r);
        }} />
    `;
  }

  if (review?.parts) {
    return html`<${PartsReview} review=${review} setReview=${setReview} close=${close} />`;
  }

  if (review) {
    return html`
      <${StatementReview} review=${review} setReview=${setReview} close=${close}
        done=${(/** @type {any} */ r) => {
          setReview(null);
          setResult(r);
        }} />
    `;
  }

  if (mapping) {
    const headers = [['', '(none)'], ...mapping.headers.map((/** @type {string} */ h) => [h, h])];
    const m = mapping.mapping;
    const set = (/** @type {string} */ k) => (/** @type {string} */ v) =>
      setMapping({ ...mapping, mapping: { ...m, [k]: v || null } });
    return html`
      <${Dialog} title="Which Columns Are Which?" wide close=${close}
        onSubmit=${applyMapping} note="Saved for the next file from this institution."
        footer=${html`
          <button type="button" class="btn" data-cancel>Cancel</button><button class="btn primary"
            disabled=${busy}>Import</button>
        `}>
        <div class="split-form">
              ${COLUMNS.filter(([, , trade]) => !trade || mapping.trades).map((
                [k, label],
              ) =>
                html`
                  <${Field} label=${label} id=${'map-' + k}
                    error=${errAt(error, 'mapping.' + k)}>
                    <${Select} value=${m[k] || ''} onChange=${set(k)}
                      options=${headers} />
                    </${Field}>
                `
              )}
              <${Field} label="Date format" id="map-date-format"
                error=${errAt(error, 'mapping.dateFormat')}><${Input} value=${m.dateFormat || ''}
                onInput=${set('dateFormat')} placeholder="%m/%d/%Y" /></${Field}>
              <${Field} label="Spending is positive" id="map-negate"><${Select}
                value=${m.negateAmounts ? 'yes' : 'no'} onChange=${(/** @type {string} */ v) =>
                  setMapping({ ...mapping, mapping: { ...m, negateAmounts: v === 'yes' } })}
                options=${[['no', 'No'], ['yes', 'Yes: flip the signs']]} /></${Field}>
            </div>
            ${mapping.trailer
              ? html`
                <p
                  class="small dim">${mapping.trailer} line${mapping.trailer === 1
                    ? ''
                    : 's'} below the rows ${mapping.trailer === 1
                    ? 'was'
                    : 'were'} left out: notes, not rows.</p>
              `
              : null}
            <${ListGrid} label="The file's first rows" name="import-sample" height="auto"
              rows=${mapping.sample.slice(0, 5).map((
                /** @type {string[]} */ r,
                /** @type {number} */ i,
              ) => ({ i, r }))}
              rowKey=${(/** @type {any} */ x) => String(x.i)}
              columns=${mapping.headers.map((/** @type {string} */ h, /** @type {number} */ i) => ({
                // By place: a file's headers may repeat or be blank (S1.3.2).
                id: `c${i}`,
                header: h || `Column ${i + 1}`,
                width: 140,
                cell: (/** @type {any} */ x) => html`<span class="small">${x.r[i] ?? ''}</span>`,
              }))} />
            <${FormError} error=${error} shown=${COLUMNS.map(([k]) => 'mapping.' + k).concat([
              'mapping.dateFormat',
            ])} />
          </${Dialog}>
    `;
  }

  // A statement whose lines can't be read, refused or empty or a photo, is offered to be kept
  // as it is (S1.3.3.6), the message saying why.
  const empty = ['statement-empty', 'statement-refused', 'brokerage-photo'].includes(error?.code)
    ? error
    : null;
  return html`
    <${Dialog} title=${keeping ? 'Keep a Statement' : 'Import Transactions'} close=${close}
      onSubmit=${start}
      note=${keeping
        ? 'Kept on the account as it is, named by its period. Its lines aren’t read.'
        : "OFX, QFX or CSV, or a statement (PDF or photo). Re-importing adds only what's new."}
      footer=${html`
        <button type="button" class="btn" data-cancel>Cancel</button><button class="btn primary"
          disabled=${busy || !file || !target}>${busy
            ? 'Reading…'
            : keeping
            ? 'Next'
            : 'Import'}</button>
      `}>
      <${Field} label="Into account" id="into-account">
        <${Select} value=${target} onChange=${setTarget}
          options=${writable.map((a) => [a.id, a.name])} />
        </${Field}>
        <${Field} label="File"><input class="in" type="file"
          accept=".ofx,.qfx,.csv,.txt,.pdf,.jpg,.jpeg,.png,.webp,.heic" onChange=${(
            /** @type {any} */ e,
          ) => setFile(e.currentTarget.files?.[0] || null)} /></${Field}>
        ${file
          ? html`<p class="small dim"><${Icon} name="upload" /> ${file.name} · ${
            Math.ceil(
              file.size / 1024,
            )
          } KB</p>`
          : null}
        ${empty
          ? html`
            <div class="notice warn" role="alert">
              <${Icon} name="alert" />
              <div>${empty
                .message} <button type="button" class="btn sm" onClick=${() =>
                setKept({
                  uploadId: empty.uploadId,
                  fileName: empty.fileName,
                  periodStart: empty.periodStart,
                  periodEnd: empty.periodEnd,
                  read: true,
                  accountId: target,
                })}>Keep It without Reading</button></div>
            </div>
          `
          : html`<${FormError} error=${error} />`}
        ${keeping ? null : html`
          <p
            class="small"><a href="#" data-help="keep-without-reading" onClick=${(
              /** @type {Event} */ e,
            ) => {
              e.preventDefault();
              setKeeping(true);
            }}>Keep a statement without reading it</a></p>
        `}
      </${Dialog}>
  `;
}

/**
 * A statement kept on its account as it is (S1.3.3.6): its period, read where it could be,
 * checked, and the file kept as a receipt named by it.
 * @param {{ kept: any, close: (v?: any) => void }} p
 */
function KeepReview({ kept, close }) {
  useDialogGuide('dialog-statement-keep');
  const [f, setF] = useState({
    periodStart: kept.periodStart || '',
    periodEnd: kept.periodEnd || '',
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(/** @type {any} */ (null));
  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      const job = await api.post(`/imports/${kept.uploadId}/keep`, f);
      changes.value = { ...changes.value, import: (changes.value.import || 0) + 1 };
      toast('Statement kept on the account');
      close(job.result);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };
  return html`
    <${Dialog} title="Keep the Statement" close=${close} onSubmit=${save}
      footer=${html`
        <button type="button" class="btn" data-cancel>Cancel</button><button class="btn primary"
          disabled=${busy}>Keep</button>
      `}>
      <p class="small dim" style=${{ marginTop: 0 }}>${kept.fileName}${kept.institution
        ? ` · ${kept.institution}`
        : ''}</p>
      <div class="row">
        <${Field} label="Period from" id="period-start" error=${errAt(error, 'periodStart')}
          hint=${kept.periodStart ? 'Read from the statement.' : ''}>
          <${TypedInput} kind="date" value=${f.periodStart} onInput=${(/** @type {string} */ v) =>
            setF({ ...f, periodStart: v })} required />
          </${Field}>
          <${Field} label="Period to" id="period-end" error=${errAt(error, 'periodEnd')}>
            <${TypedInput} kind="date" value=${f.periodEnd} onInput=${(/** @type {string} */ v) =>
              setF({ ...f, periodEnd: v })} required />
            </${Field}>
            </div>
            <${FormError} error=${error} shown=${['periodStart', 'periodEnd', 'accountId']} />
            </${Dialog}>
  `;
}

/**
 * A statement of several accounts (S1.3.3.5): each part checked in turn, against its own
 * balances, and saved to the account it shows or one chosen, or left out. Nothing is saved
 * until every part is decided.
 * @param {{ review: any, setReview: (v: any) => void, close: (v?: any) => void }} p
 */
function PartsReview({ review, setReview, close }) {
  const part = review.parts[review.at];
  const [current, setCurrent] = useState(() => partReview(review, part));
  useEffect(() => setCurrent(partReview(review, part)), [review.at]);
  const next = (/** @type {any} */ result) => {
    if (result.remaining) setReview({ ...review, at: result.remaining[0] });
    else {
      changes.value = { ...changes.value, import: (changes.value.import || 0) + 1 };
      const n = result.parts.length;
      toast(n ? `Statement saved to ${n} account${n === 1 ? '' : 's'}` : 'Every part left out');
      close(result);
    }
  };
  return html`
    <${StatementReview} key=${review.at} review=${current} setReview=${setCurrent}
      close=${close} done=${next} part=${{ ...part, total: review.parts.length }} />
  `;
}

/** @param {any} review @param {any} part */
function partReview(review, part) {
  return {
    ...review,
    ...part,
    accountId: part.accountId || '',
    rows: part.rows.map((/** @type {any} */ r) => ({ ...r, include: r.present || !r.ignored })),
    accept: false,
  };
}

/** A line's first three words, what "Remember…" proposes to ignore (S1.3.3.4). */
const firstWords = (/** @type {string} */ d) =>
  d.trim().split(/\s+/).slice(0, 3).join(' ').toLowerCase();

/** What the person asked about the lines to ignore: the starts to remember and to forget. */
function ignoring(/** @type {any[]} */ rows) {
  return {
    remember: [...new Set(rows.filter((r) => r.remember).map((r) => r.remember))],
    forget: [...new Set(rows.filter((r) => r.stop).map((r) => r.ignored))],
  };
}

/**
 * A statement line's state at the end of its row (S1.3.3.3, S1.3.3.4): already in the account;
 * caught by a line to ignore, with Stop ignoring; or left out by the person, with Remember…,
 * whose question opens beneath the row (`Asking`).
 * @param {{ r: any, set: (v: any) => void, fresh: any }} p
 */
function LineState({ r, set, fresh }) {
  if (r.present) {
    return html`
      <${StatePill}
        why="It is in the account already: it counts towards the closing balance and isn't added again."
      >duplicate</${StatePill}>
    `;
  }
  if (r.ignored && !r.stop) {
    return html`<span class="small dim">Ignored (starts with “${r.ignored}”) · <a href="#"
      onClick=${(/** @type {Event} */ e) => {
      e.preventDefault();
      set({ stop: true, include: true });
    }}>Stop ignoring</a></span>`;
  }
  if (r.include) return fresh;
  if (r.remember) {
    return html`<span class="pill">Ignored next time <button type="button" class="linklike"
      aria-label="Don't ignore it next time" onClick=${() =>
      set({ remember: null })}>✕</button></span>`;
  }
  return r.asking == null
    ? html`<a href="#" class="small dim" onClick=${(/** @type {Event} */ e) => {
      e.preventDefault();
      set({ asking: firstWords(r.description) });
    }}>Remember…</a>`
    : null;
}

/**
 * A loan's line dated before the loan starts (S1.9.3), while it would be imported: saving
 * leaves it out and keeps it with the import, which its tooltip says.
 * @param {any} review @param {any} r
 */
function beforeLoan(review, r) {
  if (!review.loanStart || !r.include || r.present || r.date >= review.loanStart) return null;
  const why = `The loan starts ${
    date(review.loanStart)
  }: this line is left out and kept with the import until the start is moved or it is left out.`;
  return html`
    <div class="small">
      <${StatePill} tone="warn" why=${why}>Before start</${StatePill}></div>
  `;
}

/**
 * A line left out, asked whether to ignore lines like it from now on (S1.3.3.4): the row's body
 * on the review's grid, open while the question is.
 * @param {{ r: any, set: (v: any) => void }} p
 */
function Asking({ r, set }) {
  const ok = () => r.asking.trim() && set({ remember: r.asking.trim(), asking: null });
  return html`
    <div class="ask-inline" role="group" aria-label="Remember this line">
      <label for=${'ask-' + r.line}>Ignore future lines starting with:</label>
      <input class="in" id=${'ask-' + r.line} value=${r.asking} data-help="remember"
        onInput=${(/** @type {any} */ e) => set({ asking: e.currentTarget.value })}
        onKeyDown=${(/** @type {KeyboardEvent} */ e) => {
          if (e.key === 'Enter') {
            e.preventDefault();
            ok();
          } else if (e.key === 'Escape') {
            e.preventDefault();
            e.stopPropagation();
            set({ asking: null });
          }
        }} />
      <button type="button" class="btn sm" onClick=${() => set({ asking: null })}>Cancel</button>
      <button type="button" class="btn sm primary" onClick=${ok}>OK</button>
    </div>
  `;
}

/** Whether a line's question is open: left out, and asked. @param {any} r */
const asking = (r) => r.asking != null && !r.include && !r.present;

/**
 * A review's lines on the grid (S1.3.3, S12.20): one included is ticked, the grid's own tick
 * box (S12.18.17), one already in the account never; one left out is dimmed, and asks beneath it
 * while its question is open. Picks the lines' `include` from the grid's ticks, and their
 * questions from the rows it opens.
 * @param {any[]} lines @param {(i: number, v: any) => void} change
 * @param {(r: any) => boolean} [canTick]
 */
function reviewGrid(lines, change, canTick = (r) => !r.present) {
  const rows = lines.map((r, i) => ({ ...r, line: i }));
  const keyOf = (/** @type {any} */ r) => String(r.line);
  return {
    rows,
    rowKey: keyOf,
    canTick,
    rowClass: (/** @type {any} */ r) => (r.include && !r.notRead ? undefined : 'dim'),
    selection: { all: false, ids: new Set(rows.filter((r) => r.include).map(keyOf)) },
    onSelect: (/** @type {import('../kit/grid/selection.js').Selection} */ sel) => {
      for (const r of rows) {
        const on = canTick(r) && isTicked(sel, keyOf(r));
        if (on !== !!r.include && canTick(r)) change(r.line, { include: on, asking: null });
      }
    },
    opened: new Set(rows.filter(asking).map(keyOf)),
    onOpened: (/** @type {Set<string>} */ o) => {
      for (const r of rows) if (asking(r) && !o.has(keyOf(r))) change(r.line, { asking: null });
    },
    hasBody: asking,
    body: (/** @type {any} */ r) =>
      html`<${Asking} r=${r} set=${(/** @type {any} */ v) => change(r.line, v)} />`,
  };
}

/**
 * A statement read on the server, to check before anything is saved: its period and balances,
 * and each transaction, which can be corrected or left out. It is saved only when the
 * transactions add up from the opening to the closing balance, or the difference is accepted.
 * @param {{ review: any, setReview: (v: any) => void, close: (v?: any) => void,
 *   done: (r: any) => void, part?: any }} p
 */
function StatementReview({ review, setReview, close, done, part = null }) {
  useDialogGuide(part ? 'dialog-statement-split' : 'dialog-statement');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(/** @type {any} */ (null));
  const kept = review.rows.filter((/** @type {any} */ r) => r.include);
  const sum = kept.reduce(
    (/** @type {bigint} */ a, /** @type {any} */ r) => a + (cents(r.amount) ?? 0n),
    0n,
  );
  const diff = (cents(review.closing) ?? 0n) - (cents(review.opening) ?? 0n) - sum;
  const set = (/** @type {string} */ k) => (/** @type {string} */ v) =>
    setReview({ ...review, [k]: v });
  const change = (/** @type {number} */ i, /** @type {any} */ v) =>
    setReview({
      ...review,
      rows: review.rows.map((/** @type {any} */ r, /** @type {number} */ j) =>
        i === j ? { ...r, ...v } : r
      ),
    });
  const typed = useTyped();
  /**
   * A line's description or amount, changed in its cell (S12.20.13): what is typed waits there,
   * Enter or leaving keeps it, Escape drops it.
   * @param {string} k @param {string} label @param {boolean} [num]
   */
  const typedEdit = (k, label, num = false) => ({
    draw: (/** @type {any} */ r) =>
      html`
        <input class=${num ? 'in num' : 'in'} aria-label=${label} data-help=${k}
          value=${typed.has(`${r.line}:${k}`) ? typed.get(`${r.line}:${k}`) : r[k]}
          onInput=${(/** @type {any} */ e) => typed.set(`${r.line}:${k}`, e.currentTarget.value)} />
      `,
    keep: (/** @type {any} */ r) => {
      if (typed.has(`${r.line}:${k}`)) change(r.line, { [k]: typed.take(`${r.line}:${k}`) });
    },
    drop: (/** @type {any} */ r) => typed.take(`${r.line}:${k}`),
  });
  const save = async (/** @type {boolean} */ leftOut = false) => {
    setBusy(true);
    setError(null);
    try {
      const job = await api.post(`/imports/${review.uploadId}/statement`, {
        ...(part ? { part: part.index, accountId: review.accountId || null, leftOut } : {}),
        periodStart: review.periodStart,
        periodEnd: review.periodEnd,
        opening: review.opening,
        closing: review.closing,
        acceptDifference: review.accept,
        ...ignoring(review.rows),
        // Each row names the line it was read as, so a corrected description is told from
        // what was read (S1.3.3.4).
        rows: review.rows.map((/** @type {any} */ r, /** @type {number} */ i) => ({
          date: r.date,
          description: r.description,
          amount: r.amount,
          include: r.include,
          line: i,
        })),
      });
      done(job.result);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };
  const fresh = kept.filter((/** @type {any} */ r) => !r.present).length;
  const label = part
    ? `Save part ${part.index + 1}${part.index + 1 < part.total ? ' · next part' : ''}`
    : `Import ${fresh} new`;
  return html`
    <${Dialog} title=${part
      ? `Part ${part.index + 1} of ${part.total}: account ending ${part.last4}`
      : 'Check the Statement'} wide close=${close} onSubmit=${() => save(false)}
      note=${review.learned
        ? `Read with what was learned of ${review.institution || 'this institution'}'s statements.`
        : 'What you correct here is remembered for the next statement from this institution.'}
      footer=${html`
        ${part
          ? html`
            <button type="button" class="btn" disabled=${busy}
              onClick=${() => save(true)}>Leave This Part Out</button><span class="spacer"></span>
          `
          : null}<button type="button" class="btn" data-cancel>Cancel</button><button class="btn primary"
          disabled=${busy || (diff !== 0n && !review.accept) || (part && !review.accountId)}>${busy
            ? 'Saving…'
            : label}</button>
      `}>
      <p class="small dim" style=${{ marginTop: 0 }}>${review.fileName} · ${review.method === 'text'
        ? 'read from its text layer'
        : 'read with OCR'}${review.institution ? ` · ${review.institution}` : ''}</p>
      ${part
        ? html`
          <${Field} label="Account" id="part-account" error=${errAt(error, 'accountId')}
            hint=${part.accountId
              ? `Its header shows ${part.header}.`
              : `No account here ends in ${part.last4}.`}>
            <${Select} value=${review.accountId} onChange=${set('accountId')} options=${[
              ['', 'Choose…'],
              ...part.candidates.map((/** @type {any} */ a) => [
                a.id,
                a.name + (a.mask ? ` ··${a.mask}` : ''),
              ]),
            ]} />
            </${Field}>
        `
        : null}
      <div class="row">
        <${Field} label="Period from" id="period-start" error=${errAt(error, 'periodStart')}>
          <${TypedInput} kind="date" value=${review.periodStart || ''} onInput=${set(
            'periodStart',
          )} required />
          </${Field}>
          <${Field} label="Period to" id="period-end" error=${errAt(error, 'periodEnd')}>
            <${TypedInput} kind="date" value=${review.periodEnd || ''} onInput=${set(
              'periodEnd',
            )} required />
            </${Field}>
            <${Field} label="Opening balance" id="opening">
              <${TypedInput} kind="money" value=${review.opening || ''} onInput=${set(
                'opening',
              )} required />
              </${Field}>
              <${Field} label="Closing balance" id="closing">
          <${TypedInput} kind="money" value=${review.closing || ''} onInput=${set(
            'closing',
          )} required />
        </${Field}>
      </div>
      <div class="kv">
        <div><div class="k">${kept.length} transactions</div><div class="v amt">${money(
          fromCents(sum),
        )}</div></div>
        <div><div class="k">Adds up</div><div class="v" style=${{
          color: diff === 0n ? 'var(--ok)' : 'var(--deny)',
        }}>${diff === 0n
          ? html`<${Icon} name="check" /> yes`
          : html`<${Amt} v=${fromCents(diff)} /> short`}</div></div>
      </div>
      <div class="mt">
        <${ListGrid} label="The statement's lines" name="import-lines" readonly=${false}
          ...${reviewGrid(review.rows, change)} columns=${[
            {
              id: 'date',
              header: 'Date',
              width: 130,
              value: (/** @type {any} */ r) => r.date,
              cell: (/** @type {any} */ r) =>
                html`<span class="dim">${date(r.date)}</span>${beforeLoan(review, r)}`,
            },
            {
              id: 'description',
              header: 'Description',
              grow: true,
              help: 'description',
              value: (/** @type {any} */ r) => r.description,
              filter: { kind: 'text', value: (/** @type {any} */ r) => r.description },
              cell: (/** @type {any} */ r) =>
                html`${r.description}${
                  r.confidence < 80
                    ? html`
                      ${' '}<${StatePill} tone="info"
                        why="The reader wasn't sure of its sign: check it.">sign guessed</${StatePill}>
                    `
                    : null
                }`,
              edit: typedEdit('description', 'Description'),
            },
            {
              id: 'amount',
              header: 'Amount',
              width: 140,
              num: true,
              help: 'amount',
              value: (/** @type {any} */ r) => asNumber(r.amount),
              cell: (/** @type {any} */ r) => r.amount,
              edit: typedEdit('amount', 'Amount', true),
            },
            {
              id: 'state',
              header: 'State',
              width: 260,
              cell: (/** @type {any} */ r) =>
                html`
                  <${LineState} r=${r} set=${(/** @type {any} */ v) => change(r.line, v)}
                    fresh=${html`<span class="pill info">new</span>`} />
                `,
            },
          ]} />
      </div>
      ${diff !== 0n
        ? html`<div class="list-item"><span class="grow">Import anyway: the Reconcile tab will
            show the ${html`<${Amt} v=${fromCents(diff)} />`} it is short</span><${Switch}
            on=${review.accept} label="Import anyway" id="accept-difference" onChange=${(
          /** @type {boolean} */ on,
        ) => setReview({ ...review, accept: on })} /></div>`
        : null}
      <${FormError} error=${error} shown=${['periodStart', 'periodEnd', 'accountId']} />
    </${Dialog}>
  `;
}

/**
 * A brokerage statement's positions against what MoolaKata holds (S1.3.3.8), on the grid
 * (S12.20): each holding's quantity on the statement and here, its market value, and whether
 * they match.
 */
const POSITION_COLUMNS = [
  {
    id: 'holding',
    header: 'Holding',
    grow: true,
    value: (/** @type {any} */ p) => symbol(p.symbol) || p.label,
    filter: { kind: 'text', value: (/** @type {any} */ p) => symbol(p.symbol) || p.label },
    cell: (/** @type {any} */ p) =>
      html`<b>${symbol(p.symbol) || p.label}</b>${
        p.symbol ? html`${' '}<span class="small dim">${p.label}</span>` : null
      }`,
  },
  {
    id: 'statement',
    header: 'Statement',
    width: 120,
    num: true,
    value: (/** @type {any} */ p) => asNumber(p.quantity),
    cell: (/** @type {any} */ p) => p.quantity ?? '—',
  },
  {
    id: 'held',
    header: 'MoolaKata',
    width: 120,
    num: true,
    value: (/** @type {any} */ p) => asNumber(p.held),
    cell: (/** @type {any} */ p) => p.held ?? html`<span class="dim">not held</span>`,
  },
  {
    id: 'value',
    header: 'Market Value',
    width: 140,
    num: true,
    value: (/** @type {any} */ p) => asNumber(p.marketValue),
    cell: (/** @type {any} */ p) => (p.marketValue ? html`<${Amt} v=${p.marketValue} />` : '—'),
  },
  {
    id: 'check',
    header: 'Check',
    width: 140,
    filter: {
      kind: 'choice',
      value: (/** @type {any} */ p) => checkOf(p),
      choices: () =>
        ['checked', 'not matched', 'matches', 'short', 'over'].map((v) => ({ value: v, label: v })),
    },
    cell: (/** @type {any} */ p) =>
      p.difference == null
        ? html`<span class="pill">${checkOf(p)}</span>`
        : Dec.of(p.difference).isZero()
        ? html`<span class="pill"><${Icon} name="check" /> matches</span>`
        : html`<span class="pill warn">${Dec.of(p.difference).abs()} ${checkOf(p)}</span>`,
  },
];

/** A position's check against what is held, in words. @param {any} p */
const checkOf = (p) =>
  p.difference == null
    ? (p.instrumentId || p.cash ? 'checked' : 'not matched')
    : Dec.of(p.difference).isZero()
    ? 'matches'
    : Dec.of(p.difference).sign() > 0
    ? 'short'
    : 'over';

/**
 * A brokerage or plan statement (S1.3.3.8): its summary, whose ending value becomes a value
 * anchor; its positions checked against what is held; and its cash lines, checked against the
 * summary and kept as transactions. Trades aren't read: each opens the trade dialog filled in.
 * @param {{ review: any, setReview: (v: any) => void, close: (v?: any) => void,
 *   done: (r: any) => void, accounts: any[] }} p
 */
function BrokerageReview({ review, setReview, close, done, accounts }) {
  useDialogGuide('dialog-brokerage-statement');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(/** @type {any} */ (null));
  const sm = review.summary;
  const change = (/** @type {number} */ i, /** @type {any} */ v) =>
    setReview({
      ...review,
      activity: review.activity.map((/** @type {any} */ r, /** @type {number} */ j) =>
        i === j ? { ...r, ...v } : r
      ),
    });
  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      const job = await api.post(`/imports/${review.uploadId}/brokerage`, {
        periodStart: review.periodStart,
        periodEnd: review.periodEnd,
        endingValue: sm.ending,
        positions: review.positions.map((/** @type {any} */ p) => ({
          label: p.label,
          symbol: p.symbol,
          instrumentId: p.instrumentId,
          quantity: p.quantity,
          price: p.price,
          marketValue: p.marketValue,
          costBasis: p.costBasis,
          cash: p.cash,
        })),
        rows: review.activity.map((/** @type {any} */ r) => ({
          date: r.date,
          description: r.description,
          amount: r.amount,
          kind: r.kind,
          symbol: r.symbol,
          include: r.include && !r.notRead,
        })),
        ...ignoring(review.activity),
      });
      done(job.result);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };
  const trade = (/** @type {any} */ r) => {
    const sold = /\b(sold|sell)\b/i.test(r.description);
    // A statement's reinvested shares are a plain buy: its own dividend line carries the
    // income, which a Reinvested dividend would record again (S2.5.1).
    openDialog(TransactionDialog, {
      accounts,
      accountId: review.accountId,
      start: {
        date: r.date,
        kind: sold ? 'sell' : 'buy',
        symbol: r.symbol || '',
        quantity: r.quantity || '',
        price: r.price || '',
        amount: r.amount,
        payee: r.description,
      },
    });
  };
  const figure = (/** @type {string} */ label, /** @type {string | null} */ v) =>
    v == null ? null : html`
      <div>
        <div class="k">${label}</div>
        <div class="v amt">${money(v)}</div>
      </div>
    `;
  const read = /** @type {Record<string, string | null>} */ (review.totals);
  const offBy = ['deposits', 'withdrawals', 'income'].filter((k) =>
    sm[k] != null && read[k] != null && cents(sm[k]) !== cents(read[k])
  );
  return html`
    <${Dialog} title="Check the Statement" wide close=${close} onSubmit=${save}
      note=${`What you ask to ignore is remembered for the next statement from ${
        review.institution || 'this institution'
      }.`}
      footer=${html`
        <button type="button" class="btn" data-cancel>Discard</button><button class="btn primary"
          disabled=${busy}>${busy ? 'Saving…' : 'Save'}</button>
      `}>
      <p class="small dim" style=${{ marginTop: 0 }}>${review
        .fileName} · read from its text layer${review.institution
        ? ` · ${review.institution}`
        : ''} · ${date(review.periodStart)} to ${date(review.periodEnd)}</p>
      <h4 style=${{ margin: '8px 0' }} data-help="summary">Summary</h4>
      <div class="kv">${figure('Starting value', sm.starting)}${figure(
        'Deposits',
        sm.deposits,
      )}${figure('Withdrawals', sm.withdrawals)}${figure('Income', sm.income)}${figure(
        'Change in value',
        sm.change,
      )}${figure('Ending value', sm.ending)}</div>
      <p class="small dim">${review.snapshot
        ? `This account is kept by snapshots: its positions become its holdings on ${
          date(review.periodEnd)
        }.`
        : `The ending value becomes a balance anchor on ${date(review.periodEnd)}.`}</p>
      <h4 style=${{ margin: '12px 0 8px' }} data-help="positions">Positions on ${date(
        review.periodEnd,
      )}</h4>
      <${ListGrid} label="Positions on the statement" name="import-positions" height="auto"
        rows=${review.positions} columns=${POSITION_COLUMNS}
        rowKey=${(/** @type {any} */ p) => p.symbol || p.label} />
      ${review.positions.filter((/** @type {any} */ p) => p.hint).map((/** @type {any} */ p) =>
        html`
          <div class="list-item small"><${Icon} name="alert" /> ${symbol(p.symbol) ||
            p.label}: ${p.hint}.</div>
        `
      )}
      <h4 style=${{ margin: '12px 0 8px' }} data-help="cash-activity">Cash Activity</h4>
      <${ListGrid} label="Cash activity" name="import-activity"
        ...${reviewGrid(review.activity, change, (r) => !r.present && !r.notRead)} columns=${[
          {
            id: 'date',
            header: 'Date',
            width: 130,
            value: (/** @type {any} */ r) => r.date,
            cell: (/** @type {any} */ r) => html`<span class="dim">${date(r.date)}</span>`,
          },
          {
            id: 'description',
            header: 'Description',
            grow: true,
            value: (/** @type {any} */ r) => r.description,
            filter: { kind: 'text', value: (/** @type {any} */ r) => r.description },
            cell: (/** @type {any} */ r) => r.description,
          },
          {
            id: 'amount',
            header: 'Amount',
            width: 140,
            num: true,
            value: (/** @type {any} */ r) => asNumber(r.amount),
            cell: (/** @type {any} */ r) => html`<${Amt} v=${r.amount} />`,
          },
          {
            id: 'state',
            header: 'State',
            width: 300,
            cell: (/** @type {any} */ r) =>
              r.notRead
                ? html`<span class="pill warn">not read</span> ${
                  r.kind === 'trade'
                    ? html`<a href="#" onClick=${(/** @type {Event} */ e) => {
                      e.preventDefault();
                      trade(r);
                    }}>enter it as a trade</a>`
                    : html`<span class="small dim">${
                      r.kind.replace('-', ' ')
                    }: enter it by hand</span>`
                }`
                : html`
                  <${LineState} r=${{ ...r, line: 'b' + r.line }} set=${(/** @type {any} */ v) =>
                    change(r.line, v)} fresh=${html`<span class="pill info">${r.kind}</span>`} />
                `,
          },
        ]} />
      ${offBy.length
        ? html`
          <div class="notice warn mt">
            <${Icon} name="alert" />
            <div>The lines read don't add up to the summary's ${offBy.join(' and ')}.</div>
          </div>
        `
        : null}
      <${FormError} error=${error} />
    </${Dialog}>
  `;
}
