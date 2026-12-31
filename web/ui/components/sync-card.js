// An account's sync using the connector (requirements S18.6.2), on its Settings tab: a module of
// its own, imported by the tab's, so it loads with the tab on its first use and draws with it
// rather than after it (S17.3.4), and Profile › Connections, whose dialog makes a new
// Connection, loads only on first use.
import { useState } from 'preact/hooks';
import { html } from '../app/html.js';
import { useApi, useList } from '../app/hooks.js';
import { openDialog } from '../kit/dialog.js';
import { Field, Input, Select, SwitchRow } from '../kit/fields.js';
import { later } from '../app/later.js';

// Opened only once chosen: loaded by import() on first use (S17.3.4).
const ConnectionDialog = later(() => import('./connections.js'), 'ConnectionDialog');

/** A Connection's institution accounts, as its card and the sync's choices name them.
 * @param {any} c */
export function accountsOf(c) {
  return c.institutionAccounts.map((/** @type {any} */ x) =>
    `${x.name}${x.last4 ? ` ••${x.last4}` : ''}`
  );
}

/**
 * Sync using the connector (S18.6.2), on an account's Settings tab, for its owner: which
 * Connection keeps it current and which of its institution accounts this is, fields of the
 * account's draft.
 * @param {{ rec: import('../app/draft.js').Record }} p
 */
export function SyncCard({ rec }) {
  const info = useApi('/connector');
  const res = useList('/profile/connections', {}, ['task']);
  const rows = /** @type {any[]} */ (res.data) || [];
  const [on, setOn] = useState(rec.get('connectionId') != null);
  const cid = rec.get('connectionId') || '';
  const which = rec.shown('syncAccount');
  const paired = /** @type {any} */ (info.data)?.paired;
  if (!info.data) return null;
  if (!paired) return null;
  const chosen = rows.find((c) => c.id === cid);
  const options = [
    ['', 'Choose…'],
    ...rows.map((c) => [c.id, c.label]),
    ['new', 'New connection…'],
  ];
  const pick = (/** @type {string} */ v) => {
    if (v === 'new') {
      openDialog(ConnectionDialog, {}).then((/** @type {any} */ made) => {
        if (made) {
          res.reload();
          rec.set('connectionId', made.id);
        }
      });
      return;
    }
    rec.input('connectionId', v);
    rec.set('syncAccount', null);
  };
  const turn = (/** @type {boolean} */ v) => {
    setOn(v);
    if (!v) {
      rec.set('connectionId', null);
      rec.set('syncAccount', null);
    }
  };
  const found = chosen ? accountsOf(chosen) : [];
  return html`
    <div style=${{ marginTop: '12px' }}>
      <${SwitchRow} label="Sync using the connector" on=${on} onChange=${turn}
        hint=${chosen ? `${chosen.label}${which ? ` · ${which}` : ''}` : null} />
      ${on
        ? html`
          <div class="row">
            <${Field} label="Connection" id="connection" error=${rec.error('connectionId')}>
              <${Select} value=${cid} onChange=${pick} options=${options} />
              </${Field}>
              <${Field} label="Institution account" id="institution-account"
                error=${rec.error('syncAccount')}>
              ${found.length
                ? html`
                  <${Select} value=${which} onChange=${(/** @type {string} */ v) =>
                    rec.input('syncAccount', v)}
                    options=${[['', 'Choose…'], ...found.map((x) => [x, x])]} />
                `
                : html`
                  <${Input} value=${which} onInput=${(/** @type {string} */ v) =>
                    rec.input('syncAccount', v)} placeholder="ex: Individual ••4417" />
                `}
            </${Field}>
          </div>
        `
        : null}
    </div>
  `;
}
