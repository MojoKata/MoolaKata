// A self-custody wallet's keys and addresses (requirements S1.6.1, S1.6.3): extended public keys
// (xpub, ypub, zpub), descriptors or addresses, never a private key or seed phrase. Text that
// looks like one is cleared from the form at once, before anything is sent; the server checks
// again.
import { useState } from 'preact/hooks';
import { html } from '../app/html.js';
import { api } from '../api/client.js';
import { useApi, useSubmit } from '../app/hooks.js';
import { ago } from '../kit/format.js';
import { Field, FormError, ReadValue, useReading } from '../kit/fields.js';
import { RecField } from './draft-form.js';
import { Failed, Loading } from '../kit/bits.js';
import { toast } from '../kit/toast.js';
import { Action } from '../kit/state.js';

const SCRIPT = /** @type {Record<string, string>} */ ({
  p2pkh: 'legacy (1…)',
  'p2sh-p2wpkh': 'nested segwit (3…)',
  p2sh: 'script (3…)',
  p2wpkh: 'native segwit (bc1q…)',
  p2wsh: 'segwit script (bc1q…)',
  p2tr: 'taproot (bc1p…)',
});

/**
 * What a saved key is (S1.6.1.4): an extended public key or a descriptor with the addresses it
 * derives (a multisig with how many of its keys sign), or an address.
 * @param {{ kind: string, script: string, addresses: number, threshold: number | null,
 *   keyCount: number | null }} k
 */
function keyLabel(k) {
  // Every script the server reads has its words here (WalletKey.script).
  const script = SCRIPT[k.script];
  if (k.kind === 'address') return `Address · ${script}`;
  const what = k.kind === 'xpub'
    ? 'Extended public key'
    : Number(k.keyCount) > 1
    ? `Descriptor · ${k.threshold} of ${k.keyCount}`
    : 'Descriptor';
  return `${what} · ${script} · ${k.addresses} addresses`;
}

/**
 * What secret the text looks like, if any: the same shapes the server refuses.
 * @param {string} text
 */
export function looksSecret(text) {
  // Twelve words in a row, any one of them perhaps mistyped, however separated or numbered
  // (1. or 1)): each twelve in a row is judged whole, so the first may be the mistyped one.
  /** @type {boolean[]} */
  const last = [];
  for (const tok of text.toLowerCase().split(/[\s,;]+/)) {
    if (!tok || /^\d+[.):]?$/.test(tok)) continue;
    last.push(/^(?:\d+[.):]?)?[a-z]{3,8}\.?$/.test(tok));
    if (last.length > 12) last.shift();
    if (last.length === 12 && last.filter(Boolean).length >= 11) return 'seed phrase';
  }
  // A key alone or inside a descriptor: wpkh(…), [origin]xprv…/0/*.
  for (const tok of text.split(/[^0-9A-Za-z]+/)) {
    if (/^[0-9a-fA-F]{64}$/.test(tok)) return 'private key (64 hex digits)';
    if (/^[xyztuv]prv/.test(tok)) return 'extended private key';
    if (/^[5KLc9][1-9A-HJ-NP-Za-km-z]{50,51}$/.test(tok)) return 'private key (WIF)';
  }
  return null;
}

/** @param {string} what */
const refusal = (what) =>
  `That looks like a ${what}. MoolaKata never accepts one, and nothing was saved: enter an extended public key (xpub, ypub or zpub), a public descriptor or addresses instead.`;

/**
 * The keys box and gap limit, fields of the account's draft in the New account form and the
 * wallet's Settings. A secret is cleared from the box at once, never put in the draft. Read,
 * the keys as text (S12.18.6).
 * @param {{ rec: import('../app/draft.js').Record, readonly?: boolean }} p
 */
export function WalletFields({ rec, readonly }) {
  const [refused, setRefused] = useState(/** @type {string | null} */ (null));
  const reading = useReading(readonly);
  const onText = (/** @type {any} */ ev) => {
    const v = ev.currentTarget.value;
    const what = looksSecret(v);
    if (what) {
      ev.currentTarget.value = '';
      rec.input('walletKeys', '');
      setRefused(refusal(what));
    } else {
      setRefused(null);
      rec.input('walletKeys', v);
    }
  };
  return html`
    <${Field} label="Extended public keys or addresses" id="wallet-keys" error=${refused ||
      rec.error('walletKeys')}>
      ${reading ? html`<${ReadValue} text=${rec.shown('walletKeys') || '—'} rows=${3} />` : html`
        <textarea class="in mono" rows="3" value=${rec.shown('walletKeys')}
          onInput=${onText}
          placeholder="ex: zpub6r…, wpkh([…]xpub…/<0;1>/*)#…, or bc1q… one a line"
          spellcheck="false" autocomplete="off"></textarea>
      `}
      </${Field}>
      <${RecField} rec=${rec} name="gapLimit" label="Gap limit" readonly=${reading} spin=${true}
        min=${1} max=${1000} />
  `;
}

/**
 * The wallet's keys and the addresses it watches, on its Settings tab: the keys box is a field
 * of the Settings form's draft, saved with its Save. Only those who configure the account see
 * its Settings (S10.3), and each of them may change it.
 * @param {{ a: any, rec: import('../app/draft.js').Record }} p
 */
export function WalletCard({ a, rec }) {
  const res = useApi(`/accounts/${a.id}/wallet`);
  const v = /** @type {any} */ (res.data);
  const check = useSubmit(async () => {
    const r = await api.post(`/accounts/${a.id}/wallet/sync`);
    // A closed wallet records nothing dated after it closed (S1.2): the check says so.
    const late = r.afterClosing ? ` · ${r.afterClosing} dated after it closed left out` : '';
    toast(
      (r.recorded
        ? `${r.recorded} transaction${r.recorded === 1 ? '' : 's'} recorded`
        : 'Checked: nothing new') + late,
    );
    res.reload();
  });
  if (res.error) return html`<${Failed} error=${res.error} />`;
  if (!v) {
    return html`
      <div class="card">
        <${Loading} lines=${4} />
      </div>
    `;
  }
  return html`
    <div class="card">
      <h3>Keys and Addresses</h3>
      <${WalletFields} rec=${rec} />
      <p class="small dim" data-help="watched">${v.watched} addresses watched, ${v.used} used${v
          .checkedAt
        ? `, last checked ${ago(v.checkedAt)}`
        : ': not checked yet'}</p>
      ${v.keys.map((/** @type {any} */ k) =>
        html`
          <div class="list-item">
            <div
              class="grow"><span class="mono small">${k.value.length > 40
                ? k.value.slice(0, 12) + '…' + k.value.slice(-8)
                : k.value}</span><div class="small dim">${keyLabel(k)}</div></div>
          </div>
        `
      )}
      ${v.addresses.length
        ? html`
          <details class="mt">
            <summary class="small">Addresses</summary>
            <div class="table-wrap">
              <table class="t">
                <caption class="sr-only">Addresses watched</caption>
                <thead>
                  <tr>
                    <th>Address</th>
                    <th>Chain</th>
                    <th class="num">Transactions</th>
                    <th></th>
                  </tr>
                </thead>
                <tbody>${v.addresses.map((/** @type {any} */ r) =>
                  html`
                    <tr>
                      <td class="mono small">${r.address}</td>
                      <td class="small dim">${r.chain ===
                          0
                        ? `receive ${r.index}`
                        : r.chain === 1
                        ? `change ${r.index}`
                        : 'typed'}</td>
                      <td class="num">${r.txCount}</td>
                      <td>${r.used ? html`<span class="pill">used</span>` : null}</td>
                    </tr>
                  `
                )}</tbody>
              </table>
            </div>
          </details>
        `
        : null}
      <${FormError} error=${check.error} />
      <div class="toolbar mt"><${Action} disabled=${check.busy} why=${v.keys.length
        ? null
        : 'Give it a key or an address first'} onClick=${() =>
        check.run().catch(() => {})}>Check Now</${Action}></div>
    </div>
  `;
}
