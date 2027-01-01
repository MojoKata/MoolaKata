// Profile › Access tokens (requirements S10.9.1): tokens an AI assistant uses to read, never
// change, what you can see through the MCP endpoint. Each is shown once, when it is made.
import { html } from '../app/html.js';
import { useList, useSubmit } from '../app/hooks.js';
import { ago } from '../kit/format.js';
import { useFormats } from '../kit/formats.js';
import { confirmAction } from '../kit/confirm.js';
import { Dialog, openDialog } from '../kit/dialog.js';
import { useDialogGuide } from './help.js';
import { Field, Select } from '../kit/fields.js';
import { Failed, Loading } from '../kit/bits.js';
import { Record } from '../app/draft.js';
import { FIELDS } from '../api/fields.js';
import { DraftDialog, RecField, saveNow, useDraft } from './draft-form.js';
import { Icon } from '../kit/icon.js';
import { RowActions } from '../kit/list-actions.js';
import { Attention, Empty } from '../kit/state.js';
import { toast } from '../kit/toast.js';
import * as msg from '../kit/words.js';

const endpoint = () => `${location.origin}/mcp`;

export function AccessTokens() {
  const fmt = useFormats();
  const res = useList('/profile/tokens');
  const rows = /** @type {any[]} */ (res.data);
  const revoke = useSubmit(async (/** @type {any} */ t) => {
    await saveNow((d) => d.remove(d.load(TokenRec, t)));
    toast(`${t.name}: revoked`);
    res.reload();
  });
  const make = () =>
    openDialog(NewToken, {}).then((made) => {
      if (!made) return;
      res.reload();
      openDialog(TokenShown, { made });
    });
  return html`
    <div class="card" id="access-tokens">
      <h3 data-help="access-tokens">Access Tokens<span class="spacer"></span><button class="btn sm"
        onClick=${make}><${Icon} name="plus" /> New Token</button></h3>
      ${res.error
        ? html`<${Failed} error=${res.error} />`
        : !rows
        ? html`<${Loading} lines=${2} />`
        : !rows.length
        ? html`<${Empty}>No access tokens yet</${Empty}>`
        : rows.map((t) =>
          html`
            <div
              class="list-item">
              <div
                class="grow"><span class="row-name">${t
                  .name}</span><div class="row-more">${t
                    .scope === 'all'
                  ? 'everything I can see'
                  : t.items.map((/** @type {any} */ i) => i.name).join(', ')} · ${t.expired
                  ? html`<span class="pill warn">expired</span>`
                  : msg.text('label.token-expires', { on: fmt.day(t.expiresAt) })} · ${msg.text(
                    'label.token-last-used',
                    {
                      used: t.lastUsedAt ? 'yes' : 'no',
                      ago: t.lastUsedAt ? ago(t.lastUsedAt) : '',
                    },
                  )}</div></div>
              <${RowActions} actions=${[
                {
                  glyph: 'x',
                  tip: 'Revoke',
                  label: `Revoke ${t.name}`,
                  tone: 'deny',
                  asks: true,
                  why: revoke.busy ? 'Working…' : null,
                  onClick: async () => {
                    if (!(await confirmAction({ title: 'Revoke This Token?' }))) return;
                    revoke.run(t).catch(() => {});
                  },
                },
              ]} />
            </div>
          `
        )}
      <p class="small dim mt">MCP: <code>${endpoint()}</code></p>
    </div>
  `;
}

/** An access token (S10.9.1): made once, its secret in the save's answer alone. */
class TokenRec extends Record {
  /** @override */
  static prefix = 'Token';
  /** @override */
  static fields = FIELDS.TokenRecord;
}

/** @param {{ close: (v?: any) => void }} p */
function NewToken({ close }) {
  useDialogGuide('dialog-new-token');
  const accounts = useList('/accounts');
  const portfolios = useList('/portfolios');
  const f = useDraft((draft) => {
    draft.add(TokenRec, { name: '', scope: 'all', days: 90, items: [] });
  }, []);
  const rec = /** @type {TokenRec | undefined} */ (f.draft?.records[0]);
  const items = [
    ...(/** @type {any[]} */ (accounts.data) || []).map((a) => ({
      kind: 'account',
      id: a.id,
      name: a.name,
    })),
    // All my accounts is Everything I can see, never an item of its own (S10.9.1).
    ...(/** @type {any[]} */ (portfolios.data) || []).filter((p) => !p.implicit).map((p) => ({
      kind: 'portfolio',
      id: p.id,
      name: `${p.name} (portfolio)`,
    })),
  ];
  const chosen = /** @type {any[]} */ (rec?.get('items') || []);
  const has = (/** @type {any} */ i) => chosen.some((x) => x.kind === i.kind && x.id === i.id);
  const pick = (/** @type {any} */ i, /** @type {boolean} */ on) =>
    rec?.set(
      'items',
      on
        ? [...chosen, { kind: i.kind, id: i.id }]
        : chosen.filter((x) => !(x.kind === i.kind && x.id === i.id)),
    );
  return html`
    <${DraftDialog} f=${f} title="New Access Token" close=${close} what="This token"
      saved=${(/** @type {any} */ o) => {
        const { secret, ...token } = o.saved[0].record;
        close({ token, secret });
      }}>
      ${rec
        ? html`
          <${RecField} rec=${rec} name="name" label="Token name" />
          <${Field} label="Can read" error=${rec.error('scope') || rec.error('items')}>
            <${Select} value=${rec.get('scope')} onChange=${(/** @type {string} */ v) => {
              rec.set('scope', v);
              // A token for everything has no chosen items: none are sent with it (R3.11).
              if (v === 'all') rec.set('items', []);
            }} options=${[
              ['all', 'Everything I can see'],
              ['chosen', 'Chosen items…'],
            ]} />
          </${Field}>
          ${rec.get('scope') === 'chosen'
            ? html`<div class="field" data-help="chosen-items" style=${{
              maxHeight: '220px',
              overflow: 'auto',
            }}>${
              items.map((i) =>
                html`<label class="list-item" style=${{ cursor: 'pointer' }}><input
                  type="checkbox" checked=${has(i)} onChange=${(/** @type {any} */ ev) =>
                  pick(i, ev.currentTarget.checked)} /><span class="grow">${i.name}</span></label>`
              )
            }</div>`
            : null}
          <${RecField} rec=${rec} name="days" label="Expires" options=${[
            ['30', 'In 30 days'],
            ['90', 'In 90 days'],
            ['365', 'In a year'],
          ]} />
        `
        : null}
    </${DraftDialog}>
  `;
}

/** @param {{ close: (v?: any) => void, made: any }} p */
function TokenShown({ close, made }) {
  useDialogGuide('dialog-token-shown');
  return html`
    <${Dialog} title="Your New Access Token" close=${close} onSubmit=${() => close(true)}
      note="It is shown once and cannot be shown again."
      footer=${html`
        <button type="button" class="btn" onClick=${() =>
          navigator.clipboard?.writeText(made.secret).then(() => toast('Copied'))}>Copy</button>
        <button class="btn primary">Done</button>
      `}>
      <div style=${{ marginBottom: '12px' }}>
        <${Attention} icon=${html`<${Icon} name="alert" />`}
        >Copy it now</${Attention}></div>
      <div class="field"
        data-help="token"><label>Token</label><code class="mono" style=${{
          display: 'block',
          padding: '10px 12px',
          background: 'var(--bg-3)',
          borderRadius: '8px',
        }}>${made.secret}</code></div>
      <p class="small dim">MCP endpoint: <code>${endpoint()}</code></p>
      </${Dialog}>
  `;
}
