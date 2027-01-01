// Settings › Storage (requirements S16.17, S14.10): the database's and the files' sizes, the
// files expired against the rest, what expires each coming year by category, how long
// statements are kept, each category's period, and Prune. Sizes and counts only, never what
// the files hold.
import { useState } from 'preact/hooks';
import { html } from '../app/html.js';
import { api } from '../api/client.js';
import { useApi, useList, useSubmit } from '../app/hooks.js';
import { withReauth } from './reauth.js';
import { Failed, Loading } from '../kit/bits.js';
import { Dialog, openDialog } from '../kit/dialog.js';
import { errAt, Field, FormError, Input, SpinInput, TypedInput } from '../kit/fields.js';
import { useDialogGuide } from './help.js';
import { toast } from '../kit/toast.js';
import { Record } from '../app/draft.js';
import { keptUnderSeven } from '../app/warnings.js';
import { DraftDialog, DraftForm, RecField, useDraft } from './draft-form.js';
import { useSettingsDraft } from './settings-draft.js';
import { FIELDS } from '../api/fields.js';
import { Attention, Empty } from '../kit/state.js';
import { ListGrid } from './listgrid.js';
import { rowActions } from '../kit/grid/row-actions.js';
import * as msg from '../kit/words.js';

const COLORS = ['var(--c8)', 'var(--c5)', 'var(--c10)', 'var(--c3)', 'var(--c6)', 'var(--c12)'];

/** @param {number} n */
export const size = (n) =>
  n >= 1073741824
    ? (n / 1073741824).toFixed(1) + ' GB'
    : n >= 1048576
    ? (n / 1048576).toFixed(n < 10485760 ? 1 : 0) + ' MB'
    : Math.ceil(n / 1024) + ' KB';

/** @param {number} n */
const count = (n) => n.toLocaleString('en-US');

/**
 * A ring of parts, with its legend.
 * @param {{ parts: { name: string, value: number, color: string, note: string }[] }} p
 */
function Ring({ parts }) {
  const total = parts.reduce((a, x) => a + x.value, 0) || 1;
  const r = 60, c = 2 * Math.PI * r;
  let at = 0;
  return html`
    <div class="row" style=${{ alignItems: 'center', gap: '24px' }}>
      <svg width="160" height="160" viewBox="0 0 160 160" role="img"
        aria-label=${parts.map((x) => `${x.name}: ${x.note}`).join('; ')}>
        <circle cx="80" cy="80" r=${r} fill="none" stroke="var(--border)" stroke-width="22" />
        ${parts.map((x) => {
          const len = (x.value / total) * c;
          const el = html`
            <circle cx="80" cy="80" r=${r} fill="none" stroke=${x.color}
              stroke-width="22" stroke-dasharray=${`${len} ${c - len}`}
              stroke-dashoffset=${-at} transform="rotate(-90 80 80)" />
          `;
          at += len;
          return el;
        })}
      </svg>
      <div class="legend" style=${{ display: 'grid', gap: '6px' }}>${parts.map((x) =>
        html`<span><i style=${{ background: x.color }}></i>${x.name} · ${x.note}</span>`
      )}</div>
    </div>
  `;
}

/**
 * Stacked bars, one per year, by category.
 * @param {{ years: any[] }} p
 */
function YearBars({ years }) {
  const names = [...new Set(years.flatMap((y) => y.categories.map((c) => c.category)))];
  const color = (/** @type {string} */ n) => COLORS[names.indexOf(n) % COLORS.length];
  const top = Math.max(1, ...years.map((y) => y.categories.reduce((a, c) => a + c.bytes, 0)));
  return html`
    <div style=${{ display: 'flex', alignItems: 'flex-end', gap: '10px', height: '160px' }}
      role="img" aria-label="What expires each year">
      ${years.map((y) =>
        html`
          <div style=${{ flex: 1, display: 'flex', flexDirection: 'column', alignItems: 'center' }}>
            <div style=${{
              display: 'flex',
              flexDirection: 'column-reverse',
              width: '100%',
              maxWidth: '36px',
              height: '130px',
            }}>${y.categories.map((c) =>
              html`
                <div title=${`${c.category}: ${count(c.files)} files, ${size(c.bytes)}`}
                  style=${{
                    height: `${(c.bytes / top) * 100}%`,
                    background: color(c.category),
                  }}></div>
              `
            )}</div>
            <div class="small dim">${y.year}</div>
          </div>
        `
      )}
    </div>
    <div class="legend">${names.map((n) =>
      html`<span><i style=${{ background: color(n) }}></i>${n}</span>`
    )}</div>
  `;
}

export function StorageSection() {
  const res = useApi('/settings/storage');
  const s = useApi('/settings');
  const v = /** @type {any} */ (res.data);
  const fd = useSettingsDraft(s.data, ['keepStatementsYears']);
  const rec = fd.rec;
  if (res.error || s.error) return html`<${Failed} error=${res.error || s.error} />`;
  if (!v || !rec) return html`<${Loading} />`;
  const years = rec.get('keepStatementsYears');
  const prune = () => openDialog(PruneDialog, { v }).then((x) => x && res.reload());
  return html`
    <div class="grid" style=${{ alignContent: 'start' }}>
      <${DraftForm} f=${fd} class="card" where="Settings › Storage" what="These settings"
        saved=${() => {
          toast('Saved');
          s.reload();
          res.reload();
        }}>
        <h3>Storage<span class="spacer"></span>${v.expired.files + v.deleted.files
          ? html`<button type="button" class="btn" onClick=${prune}>Prune ${
            count(
              v.expired.files + v.deleted.files,
            )
          } Files (${size(v.expired.bytes + v.deleted.bytes)})</button>`
          : null}</h3>
        <div class="list-item"><span class="grow">Database</span><b>${size(
          v.databaseBytes,
        )}</b></div>
        <div
          class="list-item"><span class="grow">Documents and statements</span><b>${size(
            v.documentsBytes,
          )}</b></div>
        <${Field} label="Keep statements for" id="keep-statements-years"
          error=${rec.error('keepStatementsYears')}>
          <${SpinInput} value=${years ?? ''} min=${1} max=${100} onInput=${(
            /** @type {string} */ x,
          ) => rec.set('keepStatementsYears', x.trim() ? Number(x) : null)}
            placeholder="for ever" />
          </${Field}>
          </${DraftForm}>
          <div
            class="card"><h3 data-help="files">Document and Statement Files</h3><${Ring} parts=${[
              {
                name: 'Expired, can be pruned',
                value: v.expired.bytes,
                color: 'var(--c3)',
                note: `${count(v.expired.files)} · ${size(v.expired.bytes)}`,
              },
              {
                name: 'Expires later',
                value: v.later.bytes,
                color: 'var(--c2)',
                note: `${count(v.later.files)} · ${size(v.later.bytes)}`,
              },
              {
                name: 'Kept for ever',
                value: v.forever.bytes,
                color: 'var(--c8)',
                note: `${count(v.forever.files)} · ${size(v.forever.bytes)}`,
              },
              {
                name: 'Deleted documents, can be pruned',
                value: v.deleted.bytes,
                color: 'var(--c6)',
                note: `${count(v.deleted.files)} · ${size(v.deleted.bytes)}`,
              },
            ]} />${v.orphans.files
              ? html`
                <div
                  class="list-item"><span class="grow">${msg.text('label.orphan-files', {
                    files: v.orphans.files,
                  })}</span>${size(
                    v.orphans.bytes,
                  )} <button type="button" class="btn sm" onClick=${() =>
                    withReauth(() => api.post('/settings/storage/orphans/remove')).then((out) => {
                      toast(
                        msg.text('result.orphans-removed', {
                          files: out.files,
                          bytes: size(out.bytes),
                        }),
                      );
                      res.reload();
                    }, (e) => toast(e.message))}>Remove</button></div>
              `
              : null}${v.pruned
              ? html`<p class="small dim">${
                msg.text('label.files-pruned-before', { files: v.pruned })
              }</p>`
              : null}</div>
          <div
            class="card"><h3 data-help="what-expires-each-year">What Expires Each Year</h3>${v
                .byYear.length
              ? html`<${YearBars} years=${v.byYear} />`
              : html`<${Empty}>Nothing expires</${Empty}>`}</div>
          <${CategoryPeriods} reload=${res.reload} />
          </div>
  `;
}

/** Each category's *Keep documents for* (S14.10.1.1). @param {{ reload: () => void }} p */
function CategoryPeriods({ reload }) {
  const cats = useList('/categories');
  const list = /** @type {any[] | null} */ (cats.data);
  if (!list) return null;
  const open = (/** @type {any} */ c) =>
    openDialog(CategoryDialog, { c, cats: list }).then((x) => {
      if (x) {
        cats.reload();
        reload();
      }
    });
  const parent = (/** @type {any} */ c) => list.find((x) => x.id === c.parentId);
  const rows = list.filter((c) => c.kind !== 'transfer');
  /** Its own period, or its parent's when it has none (S14.10.1.1). @param {any} c */
  const kept = (c) => {
    const own = c.keepDocumentsYears;
    return { own, from: own == null && c.parentId ? parent(c)?.keepDocumentsYears ?? null : null };
  };
  return html`
    <div class="card">
      <h3 data-help="keep-documents-for">Keep Documents For</h3>
      <${ListGrid} label="Keep documents for" name="keep-documents" rows=${rows}
        rowKey=${(/** @type {any} */ c) => c.id} empty="No categories"
        columns=${periodColumns(kept, open)} />
    </div>
  `;
}

/**
 * Each category's *Keep documents for* (S14.10.1.1), on the grid (S12.20, #932): its own years,
 * its parent's, or for ever.
 * @param {(c: any) => { own: number | null, from: number | null }} kept
 * @param {(c: any) => void} open
 */
const periodColumns = (kept, open) => [
  {
    id: 'category',
    header: 'Category',
    width: 300,
    grow: true,
    sortable: true,
    value: (/** @type {any} */ c) => c.path,
    filter: { kind: 'text', value: (/** @type {any} */ c) => c.path },
    cell: (/** @type {any} */ c) => c.path,
  },
  {
    id: 'years',
    header: 'Keep Documents For',
    width: 200,
    num: true,
    sortable: true,
    value: (/** @type {any} */ c) => kept(c).own ?? kept(c).from,
    filter: { kind: 'number', value: (/** @type {any} */ c) => kept(c).own ?? kept(c).from },
    cell: (/** @type {any} */ c) => {
      const { own, from } = kept(c);
      return own != null
        ? `${own} years`
        : from != null
        ? html`<span class="dim">${from} years, its parent's</span>`
        : html`<span class="dim">for ever</span>`;
    },
  },
  rowActions(1, (/** @type {any} */ c) => [{
    glyph: 'pencil',
    cls: 'row-tool',
    tip: `Edit ${c.path}`,
    label: `Edit ${c.path}`,
    asks: true,
    onClick: () => open(c),
  }]),
];

/** A category (S2.5), as its dialog's draft edits how long its documents are kept. */
class CategoryRec extends Record {
  /** @override */
  static prefix = 'Cat';
  /** @override */
  static fields = FIELDS.CategoryRecord;
}

/** @param {{ close: (v?: any) => void, c: any, cats: any[] }} p */
function CategoryDialog({ close, c, cats }) {
  useDialogGuide('dialog-category');
  const f = useDraft((draft) => {
    draft.load(CategoryRec, c);
  }, [c.id]);
  const rec = /** @type {CategoryRec | undefined} */ (f.draft?.records[0]);
  const years = rec?.get('keepDocumentsYears');
  // A blank takes the parent's period, when the parent has one (S14.10.1.1).
  const from = c.parentId ? cats.find((x) => x.id === c.parentId)?.keepDocumentsYears : null;
  return html`
    <${DraftDialog} f=${f} title=${c.path} close=${close} what="This category" done="Saved">
      ${rec
        ? html`
          <${RecField} rec=${rec} name="keepDocumentsYears" label="Keep documents for"
            id="keep-documents-years" placeholder=${from != null
              ? `its parent's (${from} years)`
              : 'for ever'} spin=${true} min=${1}
            hint=${keptUnderSeven(years)
              ? 'Under 7 years: shorter than some IRS audit windows.'
              : null} />
        `
        : null}
    </${DraftDialog}>
  `;
}

/**
 * Prune the expired files, by category, and those only deleted documents name (S14.10.5).
 * @param {{ close: (v?: any) => void, v: any }} p
 */
function PruneDialog({ close, v }) {
  useDialogGuide('dialog-prune');
  const [ticked, setTicked] = useState(v.expiredBy.map((/** @type {any} */ x) => x.category));
  const [deleted, setDeleted] = useState(v.deleted.files > 0);
  const [typed, setTyped] = useState('');
  const [needPassword, setNeed] = useState(false);
  const [password, setPassword] = useState('');
  const chosen = v.expiredBy.filter((/** @type {any} */ x) => ticked.includes(x.category));
  const parts = deleted ? [...chosen, v.deleted] : chosen;
  const files = parts.reduce((/** @type {number} */ a, /** @type {any} */ x) => a + x.files, 0);
  const bytes = parts.reduce((/** @type {number} */ a, /** @type {any} */ x) => a + x.bytes, 0);
  const run = useSubmit(async () => {
    if (needPassword) await api.post('/session/reauth', { password });
    try {
      const out = await api.post('/settings/storage/prune', {
        categories: ticked,
        deleted,
        count: Number(typed.replace(/[,\s]/g, '')),
      });
      toast(msg.text('result.files-pruned', { files: out.files, bytes: size(out.bytes) }));
      close(out);
    } catch (e) {
      if (/** @type {any} */ (e).code === 'reauth-required') {
        setNeed(true);
        return;
      }
      throw e;
    }
  });
  const toggle = (/** @type {string} */ k) =>
    setTicked(ticked.includes(k) ? ticked.filter((x) => x !== k) : [...ticked, k]);
  return html`
    <${Dialog} title=${`Prune ${count(files)} Files`} close=${close}
      onSubmit=${() => run.run().catch(() => {})}
      footer=${html`
        <button type="button" class="btn" data-cancel>Cancel</button><button class="btn danger"
          disabled=${run.busy ||
            !files}>Prune</button>
      `}>
      ${v.expiredBy.map((/** @type {any} */ x) =>
        html`<label class="list-item" style=${{ cursor: 'pointer' }}><input type="checkbox"
          checked=${ticked.includes(x.category)} onChange=${() => toggle(x.category)} /> <span
          class="grow">${x.category}</span>${count(x.files)} files · ${size(x.bytes)}</label>`
      )}${v.deleted.files
        ? html`<label class="list-item" style=${{ cursor: 'pointer' }}><input type="checkbox"
          checked=${deleted} onChange=${() => setDeleted(!deleted)} /> <span
          class="grow">Deleted documents</span>${count(v.deleted.files)} files · ${
          size(v.deleted.bytes)
        }</label>`
        : null}
      <div class="list-item"><span class="grow row-name">Space freed</span><b>${size(
        bytes,
      )}</b></div>
      <div class="mt"><${Attention}>No backup is made first.</${Attention}></div>
      <${Field} label=${msg.text('label.type-to-confirm', { files })} id="prune-count"
        error=${errAt(run.error, 'count')}>
        <${TypedInput} kind="count" value=${typed} onInput=${setTyped} required />
      </${Field}>
      ${needPassword
        ? html`
          <${Field} label="Your password" id="reauth-password">
            <${Input} type="password" value=${password} onInput=${setPassword}
              autocomplete="current-password" required />
            </${Field}>
        `
        : null}
      <${FormError} error=${run.error} shown=${['count']} />
    </${Dialog}>
  `;
}
