// Transactions › Tags (requirements S12.2.3.3): the user's private tags and the household's
// public ones, by name, each as its chip with its kind, its color and how many transactions and
// documents it is on, and what may be done with it: Make Public on a private tag, Rename and
// Delete on one the user may change (S2.6.1.3), and its color picker button (S2.6.1.5.2).
import { html } from '../app/html.js';
import { useList, useSubmit } from '../app/hooks.js';
import { api } from '../api/client.js';
import { DraftDialog, RecField, saveNow, saveOne, useDraft } from './draft-form.js';
import { useDialogGuide, useGuide } from './help.js';
import { ListGrid } from './listgrid.js';
import { tagLook, TagRec } from './tags.js';
import { Failed, Loading } from '../kit/bits.js';
import { ColorButton } from '../kit/color.js';
import { confirmAction } from '../kit/confirm.js';
import { openDialog } from '../kit/dialog.js';
import { Empty } from '../kit/state.js';
import { rowActions } from '../kit/grid/row-actions.js';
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
          count(t.documents, 'document')
        } take that one, and its color, and your private tag goes. It cannot be undone.`
        : 'A public tag is the household’s: everyone who can see a transaction or document sees it, and anyone who can change it sets it. It cannot be made private again.',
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
        count(t.documents, 'document')
      }${t.public ? ', everyone’s' : ''}, and cannot be put back.`,
    });
    if (sure) act.run(() => saveNow((d) => d.remove(d.load(TagRec, t))));
  };
  const color = (/** @type {any} */ t, /** @type {string} */ key) =>
    act.run(() => saveOne(TagRec, t, { color: key }));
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
      id: 'color',
      header: 'Color',
      width: 80,
      cell: (/** @type {any} */ t) =>
        html`
          <${ColorButton} look="swatch" value=${t.color}
            label=${`Color for “${t.name}”`} data-help="color"
            disabled=${!t.access.writable} why=${notYours(t, 'changes its color')}
            onChange=${(/** @type {string} */ k) => color(t, k)} />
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
      id: 'documents',
      header: 'Documents',
      width: 90,
      num: true,
      sortable: true,
      value: (/** @type {any} */ t) => t.documents,
      cell: (/** @type {any} */ t) => t.documents,
    },
    // Make Public is a private tag's, shown off on a public one (S12.2.3.3); Rename and Delete
    // off, with why, on another's public tag (S2.6.1.3).
    rowActions(3, (/** @type {any} */ t) => [
      {
        glyph: 'globe',
        tip: 'Make Public',
        asks: true,
        help: 'make-public',
        disabled: t.public || act.busy,
        why: t.public ? 'It is public already' : 'Working…',
        onClick: () => makePublic(t),
      },
      {
        glyph: 'pencil',
        tip: 'Rename',
        asks: true,
        help: 'rename-delete',
        disabled: !!notYours(t, 'renames it'),
        why: notYours(t, 'renames it') ?? undefined,
        onClick: () => openDialog(RenameDialog, { t }).then((x) => x && list.reload()),
      },
      {
        glyph: 'trash',
        tip: 'Delete',
        asks: true,
        help: 'rename-delete',
        cls: 'row-tool tone-deny',
        disabled: !!notYours(t, 'deletes it'),
        why: notYours(t, 'deletes it') ?? undefined,
        onClick: () => remove(t),
      },
    ]),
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
