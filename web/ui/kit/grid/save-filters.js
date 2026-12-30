// Filters › Save… (requirements S12.20.17.7): the name the filters in force are kept by. A module
// of its own, loaded when it is asked for, so a grid's first paint needs no dialog or field
// (S17.3.4).
import { useState } from 'preact/hooks';
import { html } from '../html.js';
import { Dialog } from '../dialog.js';
import { Field, Input } from '../fields.js';

/** @param {{ close: (v?: string) => void }} p */
export function SaveDialog({ close }) {
  const [name, setName] = useState('');
  return html`
    <${Dialog} title="Save Filters" close=${close} changed=${() => name !== ''}
      onSubmit=${() => name.trim() && close(name.trim())}
      footer=${html`
        <button type="button" class="btn" data-cancel>Discard</button>
        <button type="submit" class="btn primary">Save</button>
      `}>
      <${Field} label="Name" id="filters-name">
        <${Input} value=${name} onInput=${setName} placeholder="ex: Large expenses" />
        </${Field}>
        </${Dialog}>
  `;
}
