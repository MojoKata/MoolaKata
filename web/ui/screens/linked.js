// A linked household's window (requirements S12.10): what another household shares with you,
// never mixed with this household's. The same frame, read only: its avatar and name, a color
// you choose for it, a header strip with its sync and lock, and only the kinds it shares with
// you. While its copy is locked, only its name and the request for its access key show.
import { useEffect, useMemo, useState } from 'preact/hooks';
import { useLocation } from 'preact-iso';
import { html } from '../app/html.js';
import { KINDS } from '../components/document-kinds.js';
import { api } from '../api/client.js';
import { useApi, useList, useSubmit } from '../app/hooks.js';
import { ago, andWords, date, initials, quantity, symbol } from '../kit/format.js';
import { session } from '../store/session.js';
import { version } from '../app/config.js';
import { collapsed, helpOpen, privacy } from '../store/prefs.js';
import { HelpCorner, HelpPane, useGuide } from '../components/help.js';
import { Icon } from '../kit/icon.js';
import { Avatar, Empty, Failed, Loading, Tabs } from '../kit/bits.js';
import { Amt, said } from '../kit/amount.js';
import { ColorButton } from '../kit/color.js';
import { colorOf, onColor } from '../kit/palette.js';
import { errAt, Field, Select } from '../kit/fields.js';
import { toast } from '../kit/toast.js';
import { TimeChart } from '../charts/chart.js';
import { Panel, PANEL_TABS } from '../components/taxpanels.js';
import { Dec, dec, num } from '../kit/dec.js';
import { Record as Rec } from '../app/draft.js';
import { FIELDS } from '../api/fields.js';
import { saveOne } from '../components/draft-form.js';
import { Attention, StatePill } from '../kit/state.js';
import { Answer, Projected, Tracking, Unready } from './projections.js';
import { accountCell, NOT_SHARED, unsharedRows } from './portfolio.js';
import { monthOptions, recurringPayee, ShownMonth } from './budgets.js';
import { useFormats } from '../kit/formats.js';
import { AVATAR_COLOR, PageBody, PageHead } from '../components/frame.js';
import { Grid } from '../kit/grid/grid.js';
import { asNumber, choicesOf, ListGrid } from '../components/listgrid.js';
import { heldRows } from '../kit/grid/source.js';
import * as msg from '../kit/words.js';

/** Which kinds make which screens, in the navigation's order (S12.10.3.4). */
const SCREENS = /** @type {[string, string, string, string[]][]} */ ([
  ['', 'Dashboard', 'dashboard', ['account', 'portfolio', 'budget', 'tax-book', 'projection']],
  ['accounts', 'Accounts', 'bank', ['account']],
  ['positions', 'Positions', 'candles', ['account']],
  ['portfolios', 'Portfolios', 'pie', ['portfolio']],
  ['transactions', 'Transactions', 'tx', ['account']],
  ['projections', 'Projections', 'trend', ['projection']],
  ['budgets', 'Budgets', 'target', ['budget']],
  ['gifts', 'Gifts', 'gift', ['gift-plan', 'person']],
  ['giving', 'Giving', 'heart', ['giving-plan']],
  ['taxes', 'Taxes', 'tax', ['tax-book']],
  ['documents', 'Documents', 'document', ['documents', 'document']],
]);

/** An item named by its kind where it has no name of its own. */
const KIND_OF = /** @type {Record<string, string>} */ ({ document: 'A document' });

export default function LinkedWindow() {
  const { path } = useLocation();
  const [, , , id, sub = '', subId = '', tab = ''] = path.split('/');
  const res = useApi(`/linked/${id}`);
  const st = /** @type {any} */ (res.data);
  if (res.error) {
    return html`
      <div class="content">
        <${Failed} error=${res.error} />
      </div>
    `;
  }
  if (!st) {
    return html`
      <div class="content">
        <${Loading} lines=${4} />
      </div>
    `;
  }
  return html`
    <${Frame} id=${id} st=${st} reload=${res.reload} sub=${sub} subId=${subId}
      tab=${tab} />
  `;
}

/**
 * @param {{ id: string, st: any, reload: () => void, sub: string, subId: string, tab: string }} p
 */
function Frame({ id, st, reload, sub, subId, tab }) {
  const fmt = useFormats();
  const h = st.household;
  const me = session.value.user;
  // While no worker can run its source's release, nothing of the copy is read (S12.10.6).
  const shut = h.locked || !!st.releaseMissing;
  // An open copy is drawn by its source's own release, whose page this server serves while
  // the copy is open (S11.10.1): a page of another release (this server's own, drawing the
  // request for the access key, or the release its source ran before) asks for the page
  // again, once; asked again and given the same, it says so.
  const foreign = !shut && !!st.release && st.release !== version;
  const tried = `mk-linked-drawn:${id}`;
  const gaveUp = foreign && sessionStorage.getItem(tried) === st.release;
  useEffect(() => {
    if (!foreign) sessionStorage.removeItem(tried);
    else if (!gaveUp) {
      sessionStorage.setItem(tried, st.release);
      location.reload();
    }
  }, [foreign, st.release]);
  const items = useList(shut || foreign ? '' : `/linked/${id}/items`);
  const rows = /** @type {any[]} */ (items.data) || [];
  const files = useList(shut || foreign ? '' : `/linked/${id}/files`);
  useEffect(() => {
    document.title = `${h.name || h.serverName} · MoolaKata`;
    document.body.classList.toggle('privacy', privacy.value);
  }, [h.name, privacy.value]);
  useEffect(() => {
    // A copy that locks while the window is open returns to the request for its words.
    if (items.error?.status === 423) reload();
  }, [items.error]);
  const kinds = new Set(rows.map((r) => r.kind));
  if (/** @type {any[]} */ (files.data)?.length) kinds.add('documents');
  const nav = SCREENS.filter(([, , , k]) => k.some((x) => kinds.has(x)));
  const base = `/ui/linked/${id}`;
  const lock = useSubmit(async () => {
    await api.post(`/linked/${id}/lock`);
    toast('Locked');
    reload();
  });
  const current = sub === 'account'
    ? 'accounts'
    : sub === 'portfolio'
    ? 'portfolios'
    : sub === 'budget'
    ? 'budgets'
    : sub === 'tax-book'
    ? 'taxes'
    : sub;
  const title = st.releaseMissing
    ? 'Cannot Show Yet'
    : h.locked
    ? 'Locked'
    : { account: 'Account', portfolio: 'Portfolio', budget: 'Budget', 'tax-book': 'Tax book' }[
      sub
    ] || SCREENS.find(([k]) => k === current)?.[1] || 'Dashboard';
  return html`<div class=${
    'app peer' + (collapsed.value ? ' collapsed' : '') +
    (helpOpen.value ? ' help-open' : '')
  } style=${{ '--peer': colorOf(h.color).css }}>
    <aside class="side" aria-label=${h.name}>
      <div class="brand"><${HouseAvatar} h=${h} />
        <div class="brand-text"><div class="brand-name">${h.name || h.serverName}</div>
          <div class="brand-ver">${h.serverName} · read only</div></div></div>
      <button type="button" class="collapse-btn" aria-label=${
    collapsed.value ? 'Open the sidebar' : 'Collapse the sidebar'
  } onClick=${() => (collapsed.value = !collapsed.value)}><${Icon} name="chev" /></button>
      <nav>${
    shut ? null : nav.map(([k, label, icon]) =>
      html`
        <a class=${'nav-item' + (current === k ? ' active' : '')} href=${`${base}/${k}`}
          aria-current=${current === k ? 'page' : undefined}><${Icon} name=${icon} /><span
                    class="nav-label">${label}</span></a>
      `
    )
  }</nav>
      <div class="user-tile">
        <${Avatar} name=${me.displayName} image=${me.avatar} id=${me.id} />
        <div class="user-text"><b>${me.displayName}</b><span>viewing ${h.serverName}</span></div>
        <${ColorButton} value=${h.color}
          label=${msg.text('label.color-for', { name: h.name })} onChange=${(
    /** @type {string} */ k,
  ) => chooseColor(id, h, k).then(reload)} />
      </div>
    </aside>
    <main id="main">
      ${helpOpen.value ? null : html`<${HelpCorner} />`}
      <div class="topbar"><h1><span class="crumb">${h.name} ›</span><span>${title}</span></h1>
        <button type="button" class="icon-btn" aria-pressed=${privacy.value ? 'true' : 'false'}
          aria-label=${
    privacy.value ? 'Show amounts' : 'Hide amounts (privacy mode)'
  } onClick=${() => (privacy.value = !privacy.value)}><${Icon} name=${
    privacy.value ? 'eye-off' : 'eye'
  } /></button></div>
      <div class="content">${
    st.releaseMissing
      ? html`<${CantShow} st=${st} />`
      : h.locked
      ? html`<${Locked} id=${id} st=${st} reload=${reload} />`
      : html`
        <div class="peer-strip" data-help="strip"><${Icon} name="link" /><b>${h
          .serverName}</b> <span
          >read only</span>${st.releaseMark === 'uploaded'
            ? html`<span class="dim">version ${st.release} (uploaded)</span>`
            : null}${st.devBuild
            ? html`<span><${StatePill} tone="warn" why=${
              msg.text('state.dev-build', {
                published: st.devBuild.published ? 'yes' : 'no',
                version: st.release,
                by: st.devBuild.by,
                on: fmt.day(st.devBuild.at),
              })
            }
              >dev</${StatePill}></span>`
            : null}<span class="dim">synced ${ago(h.syncedAt)}</span> <span class="dim"
          >${msg.text('label.linked-unlocked', {
            by: st.unlockedBy,
            locks: st.locksAfterSeconds || 0,
          })}</span><span class="spacer"></span><button type="button" class="btn sm"
            disabled=${lock.busy} onClick=${() => lock.run().catch(() => {})}><${Icon}
              name="lock" /> Lock Now</button></div>
        ${st.releaseNotice
          ? html`<${Attention} tone="warn" icon=${html`<${Icon} name="info" />`}>${st.releaseNotice}</${Attention}>`
          : null}
        ${gaveUp
          ? html`<${Failed} error=${{
            message: msg.text('linked-window-failed', { release: st.release }),
          }} />`
          : foreign
          ? html`<${Loading} lines=${6} />`
          : items.error
          ? html`<${Failed} error=${items.error} />`
          : !items.data
          ? html`<${Loading} lines=${6} />`
          : html`<${Screen} id=${id} rows=${rows} sub=${sub} subId=${subId} tab=${tab} />`}
      `
  }</div>
    </main>
    ${helpOpen.value ? html`<${HelpPane} />` : null}
  </div>`;
}

/**
 * The window's color as it is drawn, for a chart (S12.10.3.2): its palette key's, teal's while
 * no window is drawn.
 */
function peerColor() {
  const el = document.querySelector('.app.peer');
  return (el && getComputedStyle(el).getPropertyValue('--peer').trim()) || '--c6';
}

/** @param {{ h: any, size?: number }} p */
function HouseAvatar({ h, size }) {
  const av = h.avatar || {};
  const style = size
    ? { width: `${size}px`, height: `${size}px`, fontSize: `${size / 2.6}px` }
    : {};
  if (av.kind === 'image') {
    return html`<span class="brand-av" style=${style}><img src=${av.image} alt="" /></span>`;
  }
  return html`<span class="brand-av" style=${{ ...style, ...onColor(av.color, AVATAR_COLOR) }}>${
    av
      .initials || initials(h.name || '?')
  }</span>`;
}

/**
 * A linked copy's sync line (S11.9.5.5): when it last synced and the changes waiting, a locked
 * copy saying so; at the inbox's cap, what applying them needs instead (S12.10.6).
 * @param {any} st @param {boolean} locked
 */
function syncLine(st, locked) {
  const synced = `synced ${ago(st.pulledAt || st.household.syncedAt)}`;
  if (st.inboxFull) return `${synced} · ${st.inboxFull}`;
  const waiting = st.waiting ? ` · ${st.waiting} change${st.waiting === 1 ? '' : 's'} waiting` : '';
  return `${synced}${waiting}${locked ? ' · locked' : ''}`;
}

/**
 * Can't show yet (S12.10.6, S11.10.4): no worker runs its source's release here, so the window
 * shows only the household, its sync line and what's missing.
 * @param {{ st: any }} p
 */
function CantShow({ st }) {
  useGuide('linked-cant-show');
  const h = st.household;
  return html`
    <div class="card locked-card" data-help="cant-show">
      <${HouseAvatar} h=${h} size=${56} />
      <h3>${h.name}</h3>
      <p class="small dim">${syncLine(st, false)}</p>
      <p>${st.releaseMissing}</p>
    </div>
  `;
}

/** The request for the access key (S11.9.3, S12.10.4). */
/** @param {{ id: string, st: any, reload: () => void }} p */
function Locked({ id, st, reload }) {
  useGuide('linked-locked');
  const h = st.household;
  const [words, setWords] = useState('');
  const go = useSubmit(async () => {
    await api.post(`/linked/${id}/unlock`, { words });
    setWords('');
    reload();
  });
  return html`<form class="card locked-card" onSubmit=${(/** @type {Event} */ e) => {
    e.preventDefault();
    go.run().catch(() => {});
  }}>
    <${HouseAvatar} h=${h} size=${56} />
    <h3>${h.name}</h3>
    <p class="small dim">${syncLine(st, true)}</p>
    ${
    st.hasKey
      ? html`
        <${Field} label="Access key" id="access-key" error=${errAt(go.error, 'words') ||
          (go.error ? go.error.message : null)}>
          <textarea class="in mono" rows="3" value=${words} onInput=${(/** @type {any} */ e) =>
            setWords(e.currentTarget.value)} autocomplete="off"
            spellcheck="false"></textarea>
          </${Field}>
          <button class="btn primary" disabled=${go.busy || !words.trim()}><${Icon}
            name="lock" /> Open</button>
      `
      : html`<${Attention}>An admin here has not created this copy's access key yet</${Attention}>`
  }
  </form>`;
}

/** The color a person chose for a linked household's window. */
class ColorRec extends Rec {
  /** @override */
  static prefix = 'LkCol';
  /** @override */
  static fields = FIELDS.ColorRecord;
}

/**
 * The color a person chose for a linked household's window, saved at once: a record of the
 * chooser's (S12.10.3.2). A refusal is said in a toast.
 * @param {string} id @param {any} h @param {string} color
 */
function chooseColor(id, h, color) {
  const row = h.colorId
    ? { id: h.colorId, version: h.colorVersion, linkId: id, color: h.color }
    : null;
  return saveOne(ColorRec, row, { linkId: id, color }).catch((e) => toast(e.message));
}

/**
 * The screens, read only, from what arrived.
 * @param {{ id: string, rows: any[], sub: string, subId: string, tab: string }} p
 */
function Screen({ id, rows, sub, subId, tab }) {
  const base = `/ui/linked/${id}`;
  const of = (/** @type {string} */ k) => rows.filter((r) => r.kind === k);
  if (sub === 'account' && subId) return html`<${Account} base=${base} aid=${subId} tab=${tab} />`;
  if (sub === 'portfolio' && subId) return html`<${Portfolio} pid=${subId} />`;
  if (sub === 'budget' && subId) {
    return html`<${Budget} base=${base} bid=${subId} tab=${tab || 'month'} />`;
  }
  if (sub === 'positions') return html`<${Positions} rows=${of('account')} />`;
  if (sub === 'tax-book' && subId) {
    return html`<${TaxBook} id=${id} base=${base} bid=${subId} tab=${tab || 'gains'} />`;
  }
  if (sub === 'accounts') return html`<${Accounts} base=${base} rows=${of('account')} />`;
  if (sub === 'transactions') return html`<${AllTransactions} rows=${of('account')} />`;
  if (sub === 'portfolios') {
    return html`
      <${List} guide="linked-portfolios" rows=${of('portfolio')}
        href=${(/** @type {any} */ r) => `${base}/portfolio/${r.id}`} value=${(
          /** @type {any} */ r,
        ) => r.row?.value} />
    `;
  }
  if (sub === 'budgets') {
    return html`
      <${List} guide="linked-budgets" rows=${of('budget')}
        href=${(/** @type {any} */ r) => `${base}/budget/${r.id}`} />
    `;
  }
  if (sub === 'taxes') {
    return html`
      <${List} guide="linked-taxes" rows=${of('tax-book')}
        href=${(/** @type {any} */ r) => `${base}/tax-book/${r.id}`} label=${(
          /** @type {any} */ r,
        ) => r.row?.label || r.name} />
    `;
  }
  if (sub === 'projection' && subId) return html`<${Projection} pid=${subId} />`;
  if (sub === 'projections') {
    return html`<${Projections} base=${base} rows=${of('projection')} />`;
  }
  if (sub === 'giving') return html`<${Giving} rows=${of('giving-plan')} />`;
  if (sub === 'gifts') return html`<${Gifts} rows=${of('gift-plan')} people=${of('person')} />`;
  if (sub === 'documents') return html`<${Documents} id=${id} />`;
  return html`<${Dashboard} base=${base} rows=${rows} />`;
}

/** @param {{ base: string, rows: any[] }} p */
function Dashboard({ base, rows }) {
  useGuide('linked-dashboard');
  if (!rows.length) return html`<${Empty}>Nothing is shared with you yet</${Empty}>`;
  const accounts = rows.filter((r) => r.kind === 'account');
  // A newer MoolaKata on the other side may share kinds this one can't show yet (version skew).
  const unknown = rows.filter((r) => !KIND[r.kind]);
  rows = rows.filter((r) => KIND[r.kind]);
  const total = Dec.sum(accounts.map((r) => dec(r.row?.balance)));
  return html`
    ${accounts.length
      ? html`
        <div class="grid g4">
          <div class="card kpi">
            <div class="label">Accounts Shared with
                  You</div>
            <div class="value">
              <${Amt} v=${String(total)} cents=${false} />
            </div>
            <div
              class="delta dim">${accounts.length} account${accounts.length === 1 ? '' : 's'}, as of
                  their last sync</div>
          </div>
        </div>
      `
      : null}
    ${unknown.length
      ? html`
        <p
          class="notice mt">${msg.text('note.items-from-newer-release', { n: unknown.length })}</p>
      `
      : null}
    <div class="card mt"><h3>Shared with You</h3>${rows.map((r) =>
      html`
        <div
          class="list-item"><div class="grow"><a href=${`${base}/${
            r.kind === 'account'
              ? 'account'
              : r.kind === 'portfolio'
              ? 'portfolio'
              : r.kind === 'budget'
              ? 'budget'
              : r.kind === 'tax-book'
              ? 'tax-book'
              : r.kind === 'projection'
              ? 'projections'
              : r.kind === 'gift-plan' || r.kind === 'person'
              ? 'gifts'
              : 'giving'
          }${
            ['account', 'portfolio', 'budget', 'tax-book'].includes(r.kind) ? '/' + r.id : ''
          }`}>${r
            .row?.label || r.name}</a><div class="small dim">${KIND[r.kind] || r.kind} · ${r
            .ownerName}</div></div>${r.row?.balance != null
            ? html`<${Amt} v=${r.row.balance} />`
            : r.row?.value != null
            ? html`<${Amt} v=${r.row.value} />`
            : null}</div>
      `
    )}</div>
  `;
}

const KIND = /** @type {Record<string, string>} */ ({
  account: 'Account',
  portfolio: 'Portfolio',
  budget: 'Budget',
  'gift-plan': 'Gift plan',
  person: 'Person',
  'giving-plan': 'Giving plan',
  'tax-book': 'Tax book',
  projection: 'Projection',
});

// The lists a linked household shares, each on the grid (S12.20, #932), read only (S12.10).

/**
 * An amount column, sorted and filtered by its figure; none drawn as "—".
 * @param {string} id @param {string} header @param {(r: any) => any} of
 * @param {{ signed?: boolean, foot?: boolean }} [o] `foot`: drawn in a total's row too
 */
const amountColumn = (id, header, of, o = {}) => ({
  id,
  header,
  width: 140,
  num: true,
  sortable: true,
  value: (/** @type {any} */ r) => asNumber(of(r)),
  filter: { kind: 'amount', value: (/** @type {any} */ r) => of(r) ?? null },
  cell: (/** @type {any} */ r) =>
    r.foot && !o.foot ? '' : of(r) == null ? '—' : html`<${Amt} v=${of(r)} signed=${!!o.signed} />`,
});

/** A holding's symbol, its name under it; a total's words. */
const HOLDING = {
  id: 'holding',
  header: 'Holding',
  width: 260,
  grow: true,
  sortable: true,
  value: (/** @type {any} */ x) => x.symbol,
  filter: { kind: 'text', value: (/** @type {any} */ x) => `${x.symbol} ${x.name || ''}` },
  cell: (/** @type {any} */ x) =>
    x.foot ? x.foot : html`<b>${symbol(x.symbol)}</b><div class="small dim">${x.name || ''}</div>`,
};

/**
 * The accounts shared (S12.10.3): each one's name, institution and type, whose it is, its
 * balance and its last 30 days' change.
 * @param {string} base @param {any[]} rows
 */
const accountColumns = (base, rows) => [
  {
    id: 'account',
    header: 'Account',
    width: 300,
    grow: true,
    sortable: true,
    value: (/** @type {any} */ r) => r.name,
    filter: { kind: 'text', value: (/** @type {any} */ r) => r.name },
    cell: (/** @type {any} */ r) =>
      html`<a href=${`${base}/account/${r.id}`}><b>${r.name}</b></a><div class="small dim">${
        [r.row?.institution, r.row?.typeLabel].filter(Boolean).join(' · ')
      }</div>`,
  },
  {
    id: 'owner',
    header: 'Owner',
    width: 160,
    sortable: true,
    value: (/** @type {any} */ r) => r.ownerName,
    filter: {
      kind: 'choice',
      value: (/** @type {any} */ r) => r.ownerName,
      choices: () => choicesOf(rows, (r) => r.ownerName),
    },
    cell: (/** @type {any} */ r) => html`<span class="small dim">${r.ownerName}</span>`,
  },
  amountColumn('balance', 'Balance', (r) => r.row?.balance),
  amountColumn('change', '30 Days', (r) => r.row?.change, { signed: true }),
];

/** An account's holdings (S12.10.3), the cash beside them at the foot. */
const HOLDING_COLUMNS = [
  HOLDING,
  {
    id: 'quantity',
    header: 'Quantity',
    width: 130,
    num: true,
    sortable: true,
    value: (/** @type {any} */ x) => asNumber(x.quantity),
    filter: { kind: 'number', value: (/** @type {any} */ x) => x.quantity ?? null },
    cell: (/** @type {any} */ x) => (x.foot ? '' : quantity(x.quantity)),
  },
  amountColumn('value', 'Value', (x) => (num(x.value) || x.foot ? x.value : null), { foot: true }),
  amountColumn('gain', 'Gain', (x) => (num(x.gain) ? x.gain : null), { signed: true }),
];

/** A portfolio's holdings (S12.10.3): each one's value and weight. */
const PORTFOLIO_COLUMNS = [
  HOLDING,
  amountColumn('value', 'Value', (x) => (num(x.value) ? x.value : null)),
  {
    id: 'weight',
    header: 'Weight',
    width: 110,
    num: true,
    sortable: true,
    value: (/** @type {any} */ x) => asNumber(x.weight),
    filter: { kind: 'number', value: (/** @type {any} */ x) => x.weight ?? null },
    cell: (/** @type {any} */ x) => (num(x.weight) ? `${x.weight}%` : '—'),
  },
];

/** A budget's month (S7.4): each line's plan, what was spent, and what is left. */
const MONTH_COLUMNS = [
  {
    id: 'category',
    header: 'Category',
    width: 260,
    grow: true,
    sortable: true,
    value: (/** @type {any} */ r) => r.label,
    filter: { kind: 'text', value: (/** @type {any} */ r) => r.label },
    cell: (/** @type {any} */ r) => r.label,
  },
  amountColumn('planned', 'Planned', (r) => r.planned),
  amountColumn('spent', 'Spent', (r) => r.actual),
  amountColumn('left', 'Left', (r) => r.remaining, { signed: true }),
];

/**
 * What left or entered a budget to sort (S7.3.2), as a reader at its source sees it: a
 * transfer of an account shared with you by its day and payee; of any other account, one
 * amount each way under its name (S7.1.1).
 */
const MOVED_COLUMNS = [
  {
    id: 'date',
    header: 'Date',
    width: 130,
    sortable: true,
    value: (/** @type {any} */ r) => r.date ?? '',
    filter: { kind: 'date', value: (/** @type {any} */ r) => r.date ?? null },
    cell: (/** @type {any} */ r) => (r.date ? date(r.date) : '—'),
  },
  {
    id: 'transfer',
    header: 'Transfer',
    width: 300,
    grow: true,
    sortable: true,
    value: (/** @type {any} */ r) => r.accountName,
    filter: {
      kind: 'text',
      value: (/** @type {any} */ r) =>
        `${r.accountName} ${r.otherAccountName ?? ''} ${r.payee ?? ''}`,
    },
    cell: (/** @type {any} */ r) =>
      html`${
        r.transactionId
          ? dec(r.amount).isNegative()
            ? `${r.accountName} → ${r.otherAccountName}`
            : `${r.otherAccountName} → ${r.accountName}`
          : r.accountName
      }<div class="small dim">${
        r.transactionId
          ? r.payee || 'a transfer'
          : dec(r.amount).isNegative()
          ? 'left the budget'
          : 'entered the budget'
      }</div>`,
  },
  amountColumn('amount', 'Amount', (r) => r.amount, { signed: true }),
];

/** The month's moves (S7.11): from one category to another, and who made each. */
const MOVES_COLUMNS = [
  {
    id: 'move',
    header: 'Move',
    width: 300,
    grow: true,
    sortable: true,
    value: (/** @type {any} */ r) => r.fromLabel,
    filter: {
      kind: 'text',
      value: (/** @type {any} */ r) => `${r.fromLabel} ${r.toLabel} ${r.note ?? ''}`,
    },
    cell: (/** @type {any} */ r) =>
      html`${r.fromLabel} → ${r.toLabel}${
        r.note ? html`<div class="small dim">${r.note}</div>` : null
      }`,
  },
  {
    id: 'by',
    header: 'By',
    width: 160,
    sortable: true,
    value: (/** @type {any} */ r) => r.byName,
    filter: { kind: 'text', value: (/** @type {any} */ r) => r.byName },
    cell: (/** @type {any} */ r) => r.byName,
  },
  amountColumn('amount', 'Amount', (r) => r.amount),
];

/** A budget's months (S7.4): what was planned and spent in each. */
const TREND_COLUMNS = [
  {
    id: 'month',
    header: 'Month',
    width: 160,
    grow: true,
    sortable: true,
    value: (/** @type {any} */ r) => r.month,
    filter: { kind: 'date', value: (/** @type {any} */ r) => r.month },
    cell: (/** @type {any} */ r) => date(r.month),
  },
  amountColumn('planned', 'Planned', (r) => r.planned),
  amountColumn('spent', 'Spent', (r) => r.actual),
];

/**
 * What recurs in a budget's accounts (S7.5): each payee and its account, how often, when next,
 * and its usual amount; an account not shared with the viewer as a row of its money in a month
 * and one of its money out (S7.5.3).
 * @param {any[]} rows
 */
const recurringColumns = (rows) => [
  {
    id: 'payee',
    header: 'Payee',
    width: 260,
    grow: true,
    sortable: true,
    value: (/** @type {any} */ r) => r.payee ?? r.accountName,
    filter: {
      kind: 'text',
      value: (/** @type {any} */ r) => `${r.payee ?? ''} ${r.accountName || ''}`,
    },
    cell: (/** @type {any} */ r) => recurringPayee(r),
  },
  {
    id: 'every',
    header: 'Every',
    width: 130,
    sortable: true,
    value: (/** @type {any} */ r) => r.every,
    filter: {
      kind: 'choice',
      value: (/** @type {any} */ r) => r.every,
      choices: () => choicesOf(rows, (r) => r.every),
    },
    cell: (/** @type {any} */ r) => r.every,
  },
  {
    id: 'next',
    header: 'Next',
    width: 140,
    sortable: true,
    value: (/** @type {any} */ r) => r.next,
    filter: { kind: 'date', value: (/** @type {any} */ r) => r.next ?? null },
    cell: (/** @type {any} */ r) => date(r.next),
  },
  amountColumn('usual', 'Usual', (r) => r.usual),
];

/** A year's donations (S7.9.3): each one's day, the organization, and the amount. */
const DONATION_COLUMNS = [
  {
    id: 'date',
    header: 'Date',
    width: 130,
    sortable: true,
    value: (/** @type {any} */ d) => d.date,
    filter: { kind: 'date', value: (/** @type {any} */ d) => d.date },
    cell: (/** @type {any} */ d) => html`<span class="dim">${date(d.date)}</span>`,
  },
  {
    id: 'organization',
    header: 'Organization',
    width: 260,
    grow: true,
    sortable: true,
    value: (/** @type {any} */ d) => d.organizationName || d.name || '',
    filter: { kind: 'text', value: (/** @type {any} */ d) => d.organizationName || d.name || null },
    cell: (/** @type {any} */ d) => d.organizationName || d.name || '',
  },
  amountColumn('amount', 'Amount', (d) => d.amount),
];

/** @param {{ base: string, rows: any[] }} p */
function Accounts({ base, rows }) {
  useGuide('linked-accounts');
  return html`
    <${ListGrid} label="Accounts" name="linked-accounts" rows=${rows}
      rowKey=${(/** @type {any} */ r) => r.id} columns=${accountColumns(base, rows)}
      empty="No accounts are shared with you" />
  `;
}

/** @param {{ base: string, aid: string, tab: string }} p */
function Account({ base, aid, tab }) {
  useGuide('linked-account');
  const d = useApi(`/accounts/${aid}`);
  const s = useApi(`/accounts/${aid}/series`, { range: 'All' });
  const a = /** @type {any} */ (d.data);
  if (d.error) return html`<${Failed} error=${d.error} />`;
  if (!a) return html`<${Loading} lines=${5} />`;
  const tabs = /** @type {[string, string][]} */ ([
    ['overview', 'Overview'],
    ...(a.investing ? [['holdings', 'Holdings']] : []),
    ['transactions', 'Transactions'],
  ]);
  const current = tabs.some(([k]) => k === tab) ? tab : 'overview';
  const series = /** @type {any} */ (s.data);
  return html`
    <${PageHead}>
      <div class="toolbar"><div><div class="name" style=${{ fontSize: '16px' }}><b>${a
        .name}</b></div>
      <div class="small dim">${[a.institution, a.typeLabel, a.ownerName].filter(Boolean).join(
        ' · ',
      )}</div></div><span class="spacer"></span><div style=${{
        fontSize: '22px',
        fontWeight: 650,
      }}><${Amt} v=${a.balance} /></div></div>
      <${Tabs} tabs=${tabs} current=${current} base=${`${base}/account/${aid}`} />
      </${PageHead}>
      <${PageBody}>
    ${current === 'overview'
      ? html`<div class="card"><h3>Balance</h3>${
        series
          ? html`<${TimeChart} label=${msg.text('label.over-time', { name: a.name })} series=${[{
            name: a.name,
            color: peerColor(),
            area: true,
            points: series.points.map((/** @type {any} */ p) => [p.date, p.value]),
          }]} />`
          : s.error
          ? html`<${Empty}>Its history has not arrived</${Empty}>`
          : html`<${Loading} lines=${4} />`
      }</div>`
      : current === 'holdings'
      ? html`<${Holdings} aid=${aid} />`
      : html`<${Txns} aid=${aid} />`}
    </${PageBody}>
  `;
}

/** @param {{ aid: string }} p */
function Holdings({ aid }) {
  const res = useApi(`/accounts/${aid}/holdings`);
  const h = /** @type {any} */ (res.data);
  if (res.error) return html`<${Failed} error=${res.error} />`;
  if (!h) return html`<${Loading} lines=${4} />`;
  return html`
    <${ListGrid} label="Holdings" name="linked-holdings" rows=${h.holdings}
      rowKey=${(/** @type {any} */ x) => x.instrumentId} columns=${HOLDING_COLUMNS}
      foot=${[{ foot: 'Cash', value: h.cash }]} empty="Nothing held" />
  `;
}

/** @param {{ aid: string }} p */
function Txns({ aid }) {
  const res = useApi('/transactions', { account: aid });
  const v = /** @type {any} */ (res.data);
  if (res.error) return html`<${Failed} error=${res.error} />`;
  if (!v) return html`<${Loading} lines=${6} />`;
  return html`<${TxList} items=${v.items} />`;
}

/** The words a linked transaction's text filter matches: its payee, or its kind. @param {any} t */
const payeeOf = (t) => t.payee || t.kind;

/** A linked account's transactions: the whole history its source sent, on the grid (#932). */
const TX_COLUMNS = [
  {
    id: 'date',
    header: 'Date',
    width: 120,
    sortable: true,
    value: (/** @type {any} */ t) => t.date,
    filter: { kind: 'date', value: (/** @type {any} */ t) => t.date },
    cell: (/** @type {any} */ t) => html`<span class="small dim">${date(t.date)}</span>`,
  },
  {
    id: 'payee',
    header: 'Payee',
    width: 260,
    grow: true,
    sortable: true,
    value: payeeOf,
    filter: { kind: 'text', value: payeeOf },
    cell: (/** @type {any} */ t) =>
      html`<div>${payeeOf(t)}</div>${t.memo ? html`<div class="small dim">${t.memo}</div>` : null}`,
  },
  {
    id: 'category',
    header: 'Category',
    width: 200,
    sortable: true,
    value: (/** @type {any} */ t) => t.categoryLabel || '',
    filter: { kind: 'text', value: (/** @type {any} */ t) => t.categoryLabel || null },
    cell: (/** @type {any} */ t) => html`<span class="small dim">${t.categoryLabel || ''}</span>`,
  },
  {
    id: 'amount',
    header: 'Amount',
    width: 130,
    num: true,
    sortable: true,
    value: (/** @type {any} */ t) => dec(t.amount).toNumber(),
    filter: { kind: 'amount', value: (/** @type {any} */ t) => t.amount },
    cell: (/** @type {any} */ t) => html`<${Amt} v=${t.amount} signed />`,
  },
];

/** @param {{ items: any[] }} p */
function TxList({ items }) {
  const source = useMemo(() => heldRows(items), [items]);
  if (!items.length) return html`<${Empty}>No transactions</${Empty}>`;
  return html`
    <${Grid} label="Transactions" columns=${TX_COLUMNS} source=${source} height="flow"
      rowKey=${(/** @type {any} */ t) => t.id} name="linked-transactions" readonly=${true}
      start=${{ sort: [{ id: 'date', desc: true }] }} empty="No transactions match" />
  `;
}

/** @param {{ rows: any[] }} p */
function AllTransactions({ rows }) {
  useGuide('linked-transactions');
  const [which, setWhich] = useState(rows[0]?.id || '');
  return html`
    <div class="toolbar">
      <${Select} aria-label="Account" value=${which}
        onChange=${setWhich} options=${rows.map((r) => [r.id, r.name])} />
    </div>${which ? html`<${Txns} aid=${which} />` : null}
  `;
}

/**
 * @param {{ guide: string, rows: any[], href: (r: any) => string, value?: (r: any) => any,
 *   label?: (r: any) => string }} p
 */
function List({ guide, rows, href, value, label }) {
  useGuide(guide);
  if (!rows.length) return html`<${Empty}>Nothing of this kind is shared with you</${Empty}>`;
  return html`<div class="card">${
    rows.map((r) =>
      html`
        <div
          class="list-item"><div class="grow"><a class="row-name" href=${href(r)}>${label
            ? label(r)
            : r.name}</a><div class="row-more">${r
            .ownerName}</div></div>${value && value(r) != null
            ? html`<${Amt} v=${value(r)} />`
            : null}</div>
      `
    )
  }</div>`;
}

/** @param {{ pid: string }} p */
function Portfolio({ pid }) {
  useGuide('linked-portfolios');
  const p = useApi(`/portfolios/${pid}`);
  const h = useApi(`/portfolios/${pid}/holdings`);
  const r = useList(`/portfolios/${pid}/returns`);
  const series = useApi(`/portfolios/${pid}/series`, { range: 'All' });
  const pf = /** @type {any} */ (p.data);
  const hold = /** @type {any} */ (h.data);
  const ret = /** @type {any[]} */ (r.data);
  if (p.error) return html`<${Failed} error=${p.error} />`;
  if (!pf) return html`<${Loading} lines=${5} />`;
  const pts = /** @type {any} */ (series.data)?.points;
  return html`
    <div class="toolbar"><b style=${{ fontSize: '16px' }}>${pf
      .name}</b><span class="spacer"></span><span
        style=${{ fontSize: '22px', fontWeight: 650 }}><${Amt} v=${pf.value} /></span></div>
    ${pts?.length
      ? html`
        <div class="card mb">
          <h3>Value</h3>
          <${TimeChart} label=${msg.text('label.over-time', { name: pf.name })}
            series=${[{
              name: pf.name,
              color: '--c6',
              area: true,
              points: pts.map((/** @type {any} */ p) => [p.date, p.value]),
            }]} />
        </div>
      `
      : null}
    ${ret?.length
      ? html`
        <div class="card">
          <h3>Returns by Period</h3>
          <${ListGrid} label="Returns" name="linked-returns"
            rows=${[...ret.slice(0, -1), ...unsharedRows(pf), ...ret.slice(-1)]}
            rowKey=${(/** @type {any} */ x) => x.id} columns=${returnColumns(ret)} />
        </div>
      `
      : null}
    ${hold
      ? html`
        <div class="mt">
          <${ListGrid} label="Holdings" name="linked-portfolio-holdings" rows=${hold.holdings}
            rowKey=${(/** @type {any} */ x) => x.instrumentId} columns=${PORTFOLIO_COLUMNS}
            empty="Nothing held" />
        </div>
      `
      : null}
  `;
}

/**
 * A linked portfolio's returns by period, on the grid (S12.20): its periods as it sends them.
 * @param {any[]} ret
 */
const returnColumns = (ret) => [
  {
    id: 'name',
    header: 'Account',
    grow: true,
    value: (/** @type {any} */ x) => x.name,
    cell: (/** @type {any} */ x) => accountCell(x),
  },
  ...Object.keys(ret[0].periods).map((k) => ({
    id: k,
    header: k,
    width: 100,
    num: true,
    value: (/** @type {any} */ x) => asNumber(x.periods[k]),
    filter: { kind: 'number', value: (/** @type {any} */ x) => asNumber(x.periods[k]) },
    cell: (/** @type {any} */ x) =>
      x.periods[k] == null
        ? html`<span title=${x.unshared ? NOT_SHARED : undefined}>—</span>`
        : `${x.periods[k]}%`,
  })),
];

/** The month a linked budget's screens show, as its source's month list keeps it (S11.3). */
const linkedMonth = new ShownMonth();

/** @param {{ base: string, bid: string, tab: string }} p */
function Budget({ base, bid, tab }) {
  useGuide('linked-budgets');
  const fmt = useFormats();
  // The month list a reader at the source has, `?month=` opening one further back, so every
  // month the copy holds is reached as there (S11.3, S12.2.6).
  const { query } = useLocation();
  const month = linkedMonth.read(query.month, fmt.today());
  const tabs = /** @type {[string, string][]} */ ([
    ['month', 'This Month'],
    ['trends', 'Trends'],
    ['cash-flow', 'Cash Flow'],
    ['recurring', 'Recurring'],
  ]);
  return html`
    <${PageHead}>
      <div class="toolbar">
        <${Select} style=${{ maxWidth: '180px' }} aria-label="Month" id="f-month" value=${month}
          onChange=${(/** @type {string} */ v) => (linkedMonth.month.value = v)}
          options=${monthOptions(fmt.today(), month)} />
      </div>
      <${Tabs} tabs=${tabs} current=${tab} base=${`${base}/budget/${bid}`} />
      </${PageHead}>
      <${PageBody}>
    ${tab === 'trends'
      ? html`<${BudgetTrends} bid=${bid} month=${month} />`
      : tab === 'cash-flow'
      ? html`<${BudgetFlow} bid=${bid} month=${month} />`
      : tab === 'recurring'
      ? html`<${BudgetRecurring} bid=${bid} />`
      : html`<${BudgetMonth} bid=${bid} month=${month} />`}
    </${PageBody}>
  `;
}

/** @param {{ bid: string, month: string }} p */
function BudgetMonth({ bid, month }) {
  const res = useApi(`/budgets/${bid}/month`, { month });
  const m = /** @type {any} */ (res.data);
  if (res.error) return html`<${Failed} error=${res.error} />`;
  if (!m) return html`<${Loading} lines=${6} />`;
  return html`
    <div class="card" style=${{ padding: '4px 8px' }}>
      <h3 style=${{ padding: '8px 8px 0' }}>${msg.text('title.month-of', {
        month: date(m.month),
      })}</h3>
      <${ListGrid} label="This month" name="linked-budget-month" rows=${m.rows}
        rowKey=${(/** @type {any} */ r) =>
          `${r.kind}|${r.categoryId ?? r.projectionId ?? r.label}`} columns=${MONTH_COLUMNS}
        empty="Nothing planned this month" />
    </div>
    ${m.moved.length
      ? html`
        <div class="card mt" style=${{ padding: '4px 8px' }}>
          <h3 style=${{ padding: '8px 8px 0' }}>Left or Entered the Budget</h3>
          <${ListGrid} label="Left or entered the budget" name="linked-budget-moved"
            rows=${m.moved.map((/** @type {any} */ r, /** @type {number} */ i) => ({
              ...r,
              key: r.transactionId ?? String(i),
            }))} rowKey=${(/** @type {any} */ r) => r.key} columns=${MOVED_COLUMNS}
            empty="Nothing to sort" />
        </div>
      `
      : null}
    ${m.moves.length
      ? html`
        <div class="card mt" style=${{ padding: '4px 8px' }}>
          <h3 style=${{ padding: '8px 8px 0' }}>Moves</h3>
          <${ListGrid} label="Moves" name="linked-budget-moves" rows=${m.moves}
            rowKey=${(/** @type {any} */ r) => r.id} columns=${MOVES_COLUMNS}
            empty="No moves this month" />
        </div>
      `
      : null}
  `;
}

/** @param {{ bid: string, month: string }} p */
function BudgetTrends({ bid, month }) {
  const res = useList(`/budgets/${bid}/trends`, { month });
  const rows = /** @type {any[] | null} */ (res.data);
  if (res.error) return html`<${Failed} error=${res.error} />`;
  if (!rows) return html`<${Loading} lines=${4} />`;
  return html`
    <${ListGrid} label="Planned and spent by month" name="linked-budget-trends" rows=${rows}
      rowKey=${(/** @type {any} */ r) => r.month} columns=${TREND_COLUMNS}
      empty="No months yet" />
  `;
}

/** @param {{ bid: string, month: string }} p */
function BudgetFlow({ bid, month }) {
  const res = useApi(`/budgets/${bid}/cash-flow`, { month });
  const f = /** @type {any} */ (res.data);
  if (res.error) return html`<${Failed} error=${res.error} />`;
  if (!f) return html`<${Loading} lines=${4} />`;
  const side = (/** @type {string} */ title, /** @type {any[]} */ rows) =>
    html`<div class="card"><h3>${title}</h3>${
      rows.map((r) =>
        html`<div class="list-item"><span class="grow">${r.name}</span><${Amt} v=${r.amount} /></div>`
      )
    }</div>`;
  return html`<div class="grid g2">${side(`Income · ${date(f.month)}`, f.sources)}${
    side('Spending', f.uses)
  }</div>`;
}

/** @param {{ bid: string }} p */
function BudgetRecurring({ bid }) {
  const res = useList(`/budgets/${bid}/recurring`);
  const rows = /** @type {any[] | null} */ (res.data);
  if (res.error) return html`<${Failed} error=${res.error} />`;
  if (!rows) return html`<${Loading} lines=${4} />`;
  return html`
    <${ListGrid} label="Recurring" name="linked-budget-recurring" rows=${rows}
      rowKey=${(/** @type {any} */ r) =>
        `${r.accountId}|${r.payee}|${r.every}|${String(r.usual).startsWith('-') ? 'out' : 'in'}`}
      columns=${recurringColumns(rows)} empty="Nothing recurring found" />
  `;
}

/**
 * What the shared accounts hold, each as its holdings arrived.
 * @param {{ rows: any[] }} p
 */
function Positions({ rows }) {
  useGuide('linked-positions');
  const investing = rows.filter((r) => r.row?.investing);
  if (!investing.length) return html`<${Empty}>No investing account is shared with you</${Empty}>`;
  return html`${
    investing.map((r) =>
      html`
        <h3 style=${{ margin: '12px 0 6px' }}>${r.name}</h3>
        <${Holdings} aid=${r.id} />
      `
    )
  }`;
}

/** @param {{ id: string, base: string, bid: string, tab: string }} p */
function TaxBook({ id, base, bid, tab }) {
  useGuide('linked-taxes');
  const tabs = /** @type {[string, string][]} */ ([...PANEL_TABS, ['documents', 'Documents']]);
  return html`
    <${PageHead}>
      <${Tabs} tabs=${tabs} current=${tab} base=${`${base}/tax-book/${bid}`} />
      </${PageHead}>
      <${PageBody}>
    ${tab === 'documents'
      ? html`<${TaxDocuments} id=${id} bid=${bid} />`
      : html`<${Panel} b=${{ id: bid }} tab=${tab} />`}
    </${PageBody}>
  `;
}

/**
 * A linked tax book's documents (S11.5.1): each with its file to open when the book
 * was shared with Include receipts and the file has arrived.
 * @param {{ id: string, bid: string }} p
 */
function TaxDocuments({ id, bid }) {
  const book = useApi(`/tax-books/${bid}`);
  const files = useList(`/linked/${id}/files`);
  const b = /** @type {any} */ (book.data);
  if (book.error || files.error) {
    return html`<${Failed} error=${book.error || files.error} />`;
  }
  if (!b || !files.data) return html`<${Loading} lines=${3} />`;
  const sent = new Map((/** @type {any[]} */ (files.data)).map((f) => [f.id, f]));
  if (!b.documents.length) return html`<${Empty}>No documents in this book</${Empty}>`;
  /** @param {any} d */
  const file = (d) =>
    !d.documentId ? null : !sent.has(d.documentId)
      ? html`
        <span class="small dim"
          title="Its file comes with Include documents, or Include receipts for a receipt">stays home</span>
      `
      : sent.get(d.documentId).arrived === false
      ? html`<span class="small dim" title="Asked for again at the next exchange">not arrived</span>`
      : html`
        <a class="btn sm" href=${`/ui/api/linked/${id}/files/${d.documentId}`}
          target="_blank" rel="noopener">Open</a>
      `;
  return html`<div class="card">${
    b.documents.map((/** @type {any} */ d) =>
      html`
        <div
          class="list-item"><${Icon} name="receipt" /><span class="grow">${d.form}${d.issuer
            ? ` · ${d.issuer}`
            : ''}<div class="small dim">${d.fileName || 'no file'}</div></span>${file(d)}</div>
      `
    )
  }</div>`;
}

/** @param {{ base: string, rows: any[] }} p */
function Projections({ base, rows }) {
  useGuide('linked-projections');
  if (!rows.length) return html`<${Empty}>Nothing of this kind is shared with you</${Empty}>`;
  return html`<div class="card">${
    rows.map((r) =>
      html`
        <div class="list-item"><div class="grow"><a class="row-name"
          href=${`${base}/projection/${r.id}`}>${r.name}</a><div class="row-more">${r.row
              ?.headline
            ? said(r.row.headline)
            : ''}</div></div><span class="small dim">${r.row?.status || ''}</span></div>
      `
    )
  }</div>`;
}

/**
 * A projection shared with you, as its owner sees it but read only, with its charts
 * (S12.10.3.4): its tracking, its fan and the assumptions under it, and its answer.
 * @param {{ pid: string }} p
 */
function Projection({ pid }) {
  useGuide('linked-projections');
  const res = useApi(`/projections/${pid}`);
  const x = /** @type {any} */ (res.data);
  if (res.error) return html`<${Failed} error=${res.error} />`;
  if (!x) return html`<${Loading} lines=${8} />`;
  return html`
    <div class="toolbar"><b style=${{ fontSize: '16px' }}>${x.name}</b><span
      class="small dim">on ${x.builtOnLabel} · ${x.ownerName}</span>${x.active
        ? html`<span class="pill">active${x.status ? ` · ${x.status}` : ''}</span>`
        : html`<span class="pill">scenario</span>`}</div>
    ${x.tracking && x.tracking.status !== 'untracked' ? html`<${Tracking} x=${x} />` : null}
    <div class="grid g-main mt">
      ${x.result.answer ? html`<${Projected} x=${x} />` : html`<${Unready} x=${x} />`}
      <div class="grid" style=${{ alignContent: 'start' }}>
        ${x.result.answer ? html`<${Answer} a=${x.result.answer} />` : null}
      </div>
    </div>
  `;
}

/** @param {{ rows: any[] }} p */
function Giving({ rows }) {
  useGuide('linked-giving');
  // Each plan's documents are kept under its year, which its row names (S11.3.1.4); one
  // whose row hasn't arrived yet shows nothing.
  return html`${
    rows.map((r) => r.row ? html`<${GivingYear} year=${String(r.row.year)} />` : null)
  }`;
}

/** @param {{ year: string }} p */
function GivingYear({ year }) {
  const res = useApi('/giving', { year });
  const g = /** @type {any} */ (res.data);
  if (res.error) return html`<${Failed} error=${res.error} />`;
  if (!g) return html`<${Loading} lines=${3} />`;
  return html`
    <div class="grid g4 mt">
      <div class="card kpi">
        <div class="label">${msg.text('label.given-in', { year: g.year })}</div>
        <div class="value">
          <${Amt} v=${g.given} cents=${false} />
        </div>
        <div
          class="delta dim">target <${Amt} v=${g.target} cents=${false} /></div>
      </div>
      <div
        class="card kpi">
        <div class="label">Pledged</div>
        <div class="value">
          <${Amt} v=${g.pledged}
            cents=${false} />
        </div>
      </div>
    </div>
    <${Donations} year=${year} />
  `;
}

/** @param {{ year: string }} p */
function Donations({ year }) {
  const res = useList('/giving/donations', { year });
  const rows = /** @type {any[] | null} */ (res.data);
  if (res.error || !rows?.length) return null;
  return html`
    <div class="card mt" style=${{ padding: '4px 8px' }}>
      <h3 style=${{ padding: '8px 8px 0' }}>${msg.text('title.donations-in', { year })}</h3>
      <${ListGrid} label="Donations" name="linked-donations" rows=${rows}
        rowKey=${(/** @type {any} */ d) => d.id} columns=${DONATION_COLUMNS} />
    </div>
  `;
}

/** @param {{ rows: any[], people: any[] }} p */
function Gifts({ rows, people }) {
  useGuide('linked-gifts');
  return html`${
    people.length
      ? html`<div class="card"><h3 data-help="people">People Shared with You</h3>${
        people.map((p) => html`<${SharedPerson} person=${p} />`)
      }</div>`
      : null
  }${rows.map((r) => html`<${PlanGifts} plan=${r} />`)}`;
}

/** A person shared on their own (S10.3): their name, birth date and relationships. */
/** @param {{ person: any }} p */
function SharedPerson({ person }) {
  const res = useList(`/persons/${person.id}/relations`);
  const rel = /** @type {any[]} */ (res.data);
  const row = person.row || {};
  const born = row.birthDate ? `born ${date(row.birthDate)}` : '';
  return html`
    <div class="list-item">
      <div class="grow">${person.name}<div class="small dim">${[
        born,
        ...(rel || []).map((x) => `${x.word} of ${x.name}`),
      ].filter(Boolean).join(' · ') ||
        msg.text('label.shared-by', { by: person.ownerName })}</div></div>
    </div>
  `;
}

/** A gift plan that names you a linked reader (S7.8.5): its gifts, from its server. */
/** @param {{ plan: any }} p */
function PlanGifts({ plan }) {
  const res = useList('/gifts', { plan: plan.id });
  const g = /** @type {any[]} */ (res.data);
  return html`<div class="card mt"><h3>${plan.name}</h3>${
    res.error
      ? html`<${Failed} error=${res.error} />`
      : !g
      ? html`<${Loading} lines=${2} />`
      : g.length
      ? g.map((x) =>
        html`
          <div
            class="list-item"><div class="grow">${x.description}<div class="small dim">${x
              .people.map((/** @type {any} */ p) => p.name).join(', ')} · ${x.occasionYear ||
              'no year'} · ${x.status}</div></div>${x.cost
              ? html`<${Amt} v=${x.cost} />`
              : null}</div>
        `
      )
      : html`<p class="small dim">No gifts.</p>`
  }</div>`;
}

/**
 * The documents that crossed with what is shared with the person (S12.10, S11.5.1): read only,
 * by kind, each opening its file and naming what it is kept with in the copy, else *not shared
 * with you*; no inbox, no upload and no reading, as the copy runs no OCR.
 * @param {{ id: string }} p
 */
function Documents({ id }) {
  useGuide('linked-documents');
  const res = useList(`/linked/${id}/files`);
  const items = useList(`/linked/${id}/items`);
  const v = /** @type {any[]} */ (res.data);
  if (res.error) return html`<${Failed} error=${res.error} />`;
  if (!v) return html`<${Loading} lines=${4} />`;
  if (!v.length) return html`<${Empty}>No documents came with what is shared with you</${Empty}>`;
  const named = new Map(
    (/** @type {any[]} */ (items.data) || []).map((x) => [x.id, x.name || KIND_OF[x.kind]]),
  );
  /** What it is kept with in the copy. @param {any} f */
  const keptWith = (f) => {
    const on = named.get(f.itemId);
    if (!on) return 'not shared with you';
    // A person's document names whom it is about, those this server knows (S11.5.1.2).
    if (f.itemId === f.id) {
      const about = (f.about || []).map((/** @type {any} */ a) => a.name);
      return about.length ? `about ${andWords(about)}` : 'filed';
    }
    if (f.meta.transactionId) return msg.text('label.kept-with-item', { kind: 'transaction', on });
    if (f.meta.giftId) return msg.text('label.kept-with-item', { kind: 'gift', on });
    if (f.meta.donationId) return msg.text('label.kept-with-item', { kind: 'donation', on });
    return on;
  };
  const line = (/** @type {any} */ f) =>
    html`<span class="grow">${f.meta.payee || 'A document'}<div class="small dim">${
      [
        f.meta.date ? date(f.meta.date) : '',
        keptWith(f),
      ].filter(Boolean).join(' · ')
    }</div></span>${f.meta.amount ? html`<${Amt} v=${f.meta.amount} />` : null}`;
  const kinds = KINDS.filter(([k]) => v.some((f) => (f.meta.kind || 'receipt') === k));
  return kinds.map(([k, label]) =>
    html`<div class="card mt"><h3>${label}</h3>${
      v.filter((f) => (f.meta.kind || 'receipt') === k).map((f) =>
        // A document still on its way (S11.4): listed with what came with it, opened once it has.
        f.arrived === false
          ? html`
            <div class="list-item"><${Icon} name="clip" />${line(f)}<span
              class="pill warn" title="Asked for again at the next exchange">not arrived</span></div>
          `
          : html`
            <a class="list-item" href=${`/ui/api/linked/${id}/files/${f.id}`} target="_blank"
              rel="noopener" style=${{ color: 'inherit' }}>${f.thumbnail
                ? html`<img src=${f.thumbnail} alt="" style=${{
                  width: '40px',
                  height: '40px',
                  objectFit: 'cover',
                  borderRadius: '6px',
                }} />`
                : html`<${Icon} name="clip" />`}${line(f)}</a>
          `
      )
    }</div>`
  );
}
