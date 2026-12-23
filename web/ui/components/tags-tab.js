// Transactions › Tags (requirements S12.2.3.3): the user's private tags and the household's
// public ones, by name, each as its chip with its kind, its colour and how many transactions and
// receipts it is on, and what may be done with it: Make Public on a private tag, Rename and
// Delete on one the user may change (S2.6.1.3), and its colour picker button (S2.6.1.5.2).
import { html } from '../app/html.js';
import { useList, useSubmit } from '../app/hooks.js';
import { api } from '../api/client.js';
import { DraftDialog, RecField, saveNow, saveOne, useDraft } from './draft-form.js';
import { useDialogGuide, useGuide } from './help.js';
import { ListGrid } from './listgrid.js';
import { TAG_COLOURS, tagLook, TagRec } from './tags.js';
import { Failed, Loading } from '../kit/bits.js';
import { ColourButton } from '../kit/colour.js';
import { confirmAction } from '../kit/confirm.js';
import { openDialog } from '../kit/dialog.js';
import { Action, Empty } from '../kit/state.js';
import { Chip } from '../kit/tags.js';
import { toast } from '../kit/toast.js';

/** How many, with its noun. @param {number} n @param {string} one */
const count = (n, one) => `${n} ${one}${n === 1 ? '' : 's'}`;

/**
 * Why the user may not change a tag, or null when they may (S2.6.1.3): another's public tag is
 * its maker's and an admin's.
 * @param {any} t @param {string} verb
 */
export function notYours(t, verb) {
  return t.access.writable ? null : `Only ${t.ownerName.split(' ')[0]} or an admin ${verb}`;
}

/** Rename: the tag's name, saved with Save. @param {{ close: (v?: any) => void, t: any }} p */
function RenameDialog({ close, t }) {
  useDialogGuide('transactions-tags');
  const f = useDraft((draft) => void draft.load(TagRec, t), [t.id]);
  const rec = /** @type {TagRec | undefined} */ (f.draft?.records[0]);
  return html`
    <${DraftDialog} f=${f} title=${`Rename “${t.name}”`} close=${close} what="This tag"
      done="Renamed">
      ${rec ? html`<${RecField} rec=${rec} name="name" label="Name" />` : null}
      </${DraftDialog}>
  `;
}

/** The Tags tab. */
export function TagsTab() {
  useGuide('transactions-tags');
  const list = useList('/tags');
  const rows = /** @type {any[] | null} */ (list.data);
  const act = useSubmit(async (/** @type {() => Promise<any>} */ f) => {
    try {
      await f();
    } catch (e) {
      toast(/** @type {any} */ (e).message);
    }
    list.reload();
  });
  const makePublic = async (/** @type {any} */ t) => {
    const twin = (rows || []).find((x) => x.public && x.name === t.name);
    const sure = await confirmAction({
      title: `Make “${t.name}” Public?`,
      detail: twin
        ? `A public ${t.name} is there already: your ${count(t.transactions, 'transaction')} and ${
          count(t.receipts, 'receipt')
        } take that one, and its colour, and your private tag goes. It can’t be undone.`
        : 'A public tag is the household’s: everyone who can see a transaction or receipt sees it, and anyone who can change it sets it. It can’t be made private again.',
    });
    if (sure) {
      act.run(() =>
        api.post(`/tags/${t.id}/public`, undefined, { version: t.version }).then(() =>
          toast(`“${t.name}” is public`)
        )
      );
    }
  };
  const remove = async (/** @type {any} */ t) => {
    const sure = await confirmAction({
      title: `Delete “${t.name}”?`,
      detail: `It comes off ${count(t.transactions, 'transaction')} and ${
        count(t.receipts, 'receipt')
      }${t.public ? ', everyone’s' : ''}, and can’t be put back.`,
    });
    if (sure) act.run(() => saveNow((d) => d.remove(d.load(TagRec, t))));
  };
  const colour = (/** @type {any} */ t, /** @type {string} */ key) =>
    act.run(() => saveOne(TagRec, t, { colour: Number(key) }));
  const columns = [
    {
      id: 'tag',
      header: 'Tag',
      width: 160,
      grow: true,
      sortable: true,
      value: (/** @type {any} */ t) => t.name,
      filter: { kind: 'text', value: (/** @type {any} */ t) => t.name },
      cell: (/** @type {any} */ t) => html`<${Chip} label=${t.name} ...${tagLook(t)} />`,
    },
    {
      id: 'kind',
      header: 'Kind',
      width: 90,
      sortable: true,
      value: (/** @type {any} */ t) => (t.public ? 'public' : 'private'),
      cell: (/** @type {any} */ t) =>
        html`<span class=${t.public ? 'pill info' : 'pill'}>${
          t.public ? 'public' : 'private'
        }</span>`,
    },
    {
      id: 'colour',
      header: 'Colour',
      width: 80,
      cell: (/** @type {any} */ t) =>
        html`
          <${ColourButton} look="swatch" value=${String(t.colour)} colours=${TAG_COLOURS}
            label=${`Colour for “${t.name}”`} data-help="colour"
            disabled=${!t.access.writable} why=${notYours(t, 'changes its colour')}
            onChange=${(/** @type {string} */ k) => colour(t, k)} />
        `,
    },
    {
      id: 'transactions',
      header: 'Transactions',
      width: 110,
      num: true,
      sortable: true,
      value: (/** @type {any} */ t) => t.transactions,
      cell: (/** @type {any} */ t) => t.transactions,
    },
    {
      id: 'receipts',
      header: 'Receipts',
      width: 90,
      num: true,
      sortable: true,
      value: (/** @type {any} */ t) => t.receipts,
      cell: (/** @type {any} */ t) => t.receipts,
    },
    {
      id: 'acts',
      header: '',
      label: 'Actions',
      width: 300,
      cell: (/** @type {any} */ t) =>
        html`<span class="tag-acts">${
          t.public ? null : html`
            <button type="button" class="btn sm" disabled=${act.busy}
              onClick=${() => makePublic(t)}>Make Public…</button>${' '}
          `
        }<${Action} class="btn sm" why=${notYours(t, 'renames it')}
          onClick=${() =>
          openDialog(RenameDialog, { t }).then((x) =>
            x && list.reload()
          )}>Rename…</${Action}>${' '}<${Action}
          class="btn sm danger" why=${notYours(t, 'deletes it')}
          onClick=${() => remove(t)}>Delete…</${Action}></span>`,
    },
  ];
  return list.error
    ? html`<${Failed} error=${list.error} />`
    : !rows
    ? html`<${Loading} lines=${4} />`
    : rows.length
    ? html`
      <div class="card tags-card">
        <${ListGrid} label="Tags" name="tags" rows=${rows}
          rowKey=${(/** @type {any} */ t) => t.id} columns=${columns} />
      </div>
    `
    : html`<${Empty}>No tags yet</${Empty}>`;
}
