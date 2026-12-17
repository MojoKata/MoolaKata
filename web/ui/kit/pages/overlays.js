// The ui-kit's page for what opens over the page: a dialog (and one over it), the question
// before a delete, a menu, a toast, a tooltip; and the pager.
import { signal } from '@preact/signals';
import { useState } from 'preact/hooks';
import { html } from '../html.js';
import { Dialog, openDialog } from '../dialog.js';
import { confirmAction } from '../confirm.js';
import { openMenu } from '../menu.js';
import { toast } from '../toast.js';
import { Field, Input } from '../fields.js';
import { Pager } from '../pager.js';
import { InfoBar } from '../info-bar.js';
import { Demo, Page, show } from './parts.js';

const size = signal(100);

/**
 * A dialog with a field; changes ask before they are lost. Each opened over another is
 * narrower and taller than the one beneath it, and can open one more over itself.
 * @param {any} p
 */
function Edit({ close, depth = 0 }) {
  const [v, setV] = useState('');
  return html`
    <${Dialog} title=${depth ? `Over it (${depth})` : 'Edit a note'} close=${close}
      changed=${() => v !== ''} onSubmit=${() => close(v)}
      size=${{ width: `${520 - depth * 90}px`, minHeight: `${240 + depth * 90}px` }}
      footer=${html`
        <button type="button" class="btn" data-cancel>Cancel</button>
        <button type="button" class="btn" onClick=${() =>
          openDialog(Edit, { depth: depth + 1 })}>Open one over it</button>
        <button type="submit" class="btn primary">Save</button>
      `}>
      <${Field} label="Note" id="note">
        <${Input} value=${v} onInput=${setV} />
        </${Field}>
        </${Dialog}>
  `;
}

/** What the info bar's dialog can say: one line, two, and past three. */
const SAYS = /** @type {[string, string][]} */ ([
  ['One line', 'Shared with you to read only.'],
  [
    'Two lines',
    'This item changed since you opened this, so nothing was saved. Reload shows the ' +
    'latest; what you changed here is lost.',
  ],
  [
    'Past three lines',
    'You can read this account but not change it: Jane Doe shared it with you to read only. ' +
    'Ask her to share it to write. The category Groceries is no longer one you can use: its ' +
    'owner made it private. Another category, or none, saves. The payee is longer than the ' +
    '200 characters a payee keeps. The memo is longer than the 2,000 characters a memo keeps.',
  ],
]);

/**
 * A dialog with an info bar under its title (S12.15.4): its buttons set what the bar says; ✕
 * closes the bar.
 * @param {any} p
 */
function Barred({ close }) {
  const [said, setSaid] = useState(/** @type {string | null} */ (SAYS[0][1]));
  return html`
    <${Dialog} title="Edit an item" close=${close} bar=${said
      ? html`<${InfoBar} kind="error" close=${() => setSaid(null)}>${said}</${InfoBar}>`
      : null} footer=${html`<button type="button" class="btn" data-cancel>Close</button>`}>
      <div class="toolbar">${SAYS.map(([label, words]) =>
        html`<button type="button" class="btn sm" onClick=${() => setSaid(words)}>${label}</button>`
      )}</div>
      <${Field} label="Name" id="bar-name">
        <${Input} value="Gold eagle" onInput=${() => {}} />
        </${Field}>
        </${Dialog}>
  `;
}

export default function OverlaysPage() {
  const [line, setLine] = useState('nothing yet');
  const [page, setPage] = useState(1);
  const [stale, setStale] = useState(false);
  const said = (/** @type {any} */ x) => setLine(show(x));
  return html`
    <${Page} title="Dialogs, menus and the rest" about=${html`A dialog traps the focus and gives
      it back when it closes; one opened from another opens over it, the one beneath waiting.
      A dialog holding changes asks before Escape, ✕ or Cancel lose them. The question before
      a delete has No focused. A dialog is marked data-ready once it hears keys: a key sent
      sooner is lost, so what drives it waits for the mark. A menu opens under its button and
      gives the focus back. A toast says what happened; a tooltip shows on the pointer and on
      the focus.`}
      keys=${[
        [
          'Escape',
          'Closes the dialog on top, or asks first while it holds changes; closes a menu.',
        ],
        ['Tab', 'Goes round the dialog on top (and what the page keeps beside it).'],
        ['Enter', 'In the question: No, the default.'],
      ]}
      props=${[
        [
          'openDialog(component, props)',
          'Promise',
          'Opens a dialog; resolves with what it closes with.',
        ],
        [
          'Dialog: title, close, footer, changed, save',
          '',
          'changed: whether it holds changes; save: saves from the question.',
        ],
        [
          'InfoBar: kind, close',
          '',
          "A dialog's bar under its title (Dialog's bar): an error, reddish; ✕ closes it, Copy from two lines.",
        ],
        [
          'confirmAction({ title, detail, yes })',
          'Promise<boolean>',
          'The question; true only for Yes.',
        ],
        ['openMenu(event, items)', '', 'A menu under the button the event came from.'],
        ['toast(text)', '', 'A line that goes by itself.'],
        [
          'placeDialogs({ beside, width, masked, changes })',
          '',
          'What the app keeps beside dialogs, masks under them, and holds changes in.',
        ],
        [
          'Pager: shown, page, total, onPage, size, stale, onReload',
          '',
          'size: the page size, in a signal the pager changes.',
        ],
      ]}>
      <${Demo} id="dialog" title="A dialog" report=${line}>
        <button type="button" class="btn" onClick=${async () =>
          said(await openDialog(Edit, {}))}>Open a dialog</button>
        </${Demo}>
        <${Demo} id="info-bar" title="A dialog's info bar">
          <button type="button" class="btn" onClick=${() => openDialog(Barred, {})}>Open a
            dialog with a bar</button>
          </${Demo}>
          <${Demo} id="confirm" title="The question before a delete" report=${line}>
            <button type="button" class="btn danger" onClick=${async () =>
              said(
                await confirmAction({
                  title: 'Delete this rule?',
                  detail: 'Transactions it filed keep their category.',
                }),
              )}>Delete…</button>
            </${Demo}>
            <${Demo} id="menu" title="A menu" report=${line}>
              <button type="button" class="btn" onClick=${(/** @type {MouseEvent} */ e) =>
                openMenu(e, [
                  { label: 'Rename', onSelect: () => said('Rename') },
                  { label: 'Export CSV', onSelect: () => said('Export CSV') },
                  { label: 'Delete', onSelect: () => said('Delete') },
                ])}>More ▾</button>
              </${Demo}>
              <${Demo} id="toast" title="A toast and a tooltip">
                <div class="toolbar">
                  <button type="button" class="btn" onClick=${() => toast('Saved')}>Save</button>
                  <span class="pill" tabindex="0"
                    data-tip="Every row matches the statement.">reconciled</span>
                </div>
                </${Demo}>
                <${Demo} id="pager" title="The pager" report=${String(page)}>
                  <${Pager} label="kit" shown=${size.value} page=${page} total=${2340}
                    onPage=${setPage}
                    size=${size} stale=${stale} onReload=${() => {
                      setStale(false);
                      setPage(1);
                    }} />
                  <button type="button" class="btn sm" onClick=${() => setStale(true)}>A Row
                    Arrives</button>
                  </${Demo}>
                  </${Page}>
  `;
}
