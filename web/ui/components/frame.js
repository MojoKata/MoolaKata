// The frame (requirements S12.1, S12.2): drawn once around every signed-in screen from one list
// of navigation entries; no screen draws or changes it.
import { effect, signal } from '@preact/signals';
import { useEffect } from 'preact/hooks';
import { useLocation } from 'preact-iso';
import { html } from '../app/html.js';
import { amountsHidden } from '../kit/amount.js';
import { dev, mockup, version } from '../app/config.js';
import { ago, initials } from '../kit/format.js';
import { badges, changes, updated } from '../app/stream.js';
import { api } from '../api/client.js';
import { session } from '../store/session.js';
import { applyTheme, collapsed, helpOpen, privacy, theme } from '../store/prefs.js';
import { Icon } from '../kit/icon.js';
import { Avatar } from '../kit/bits.js';
import { loadHosts } from '../app/later.js';
import { onColor } from '../kit/palette.js';
import { HelpCorner, HelpPane } from './help.js';
import { tour } from '../store/tour.js';

/** The tour's pane (S12.17), loaded once a tour starts: it brings the category forms, which
 * the first screen does without (S17.3.4). @type {import('@preact/signals').Signal<any>} */
const tourPane = signal(null);
effect(() => {
  if (tour.value && !tourPane.value) {
    import('./tour.js').then((m) => (tourPane.value = m.TourPane));
  }
});

/** A page's tall head folded while what is below it is scrolled (S12.1.5). */
const folded = signal(false);

/**
 * A page's head: all from under its title down to and including its tabs, which stays in place
 * while what is below it scrolls (S12.1.5).
 * @param {{ children: any }} p
 */
export function PageHead({ children }) {
  return html`<div class="page-head">${children}</div>`;
}

/**
 * What is below a page's head: it scrolls, each grid in it as tall as its rows; on a list page
 * (`list`) everything down to its grid stays too and the grid, in a `.fill` box, takes the rest
 * of the window (S12.20.16).
 * @param {{ list?: boolean, children: any }} p
 */
export function PageBody({ list = false, children }) {
  return html`<div class=${list ? 'page-body list' : 'page-body'}>${children}</div>`;
}

/** More than the room a folded head gives back (a row of figures, about 80px). */
const FOLD_GAIN = 120;

/** Fold the head once what is below it is scrolled a little; unfold at the top. @param {Event} e */
function foldOn(e) {
  const el = /** @type {Element} */ (e.target);
  if (!(el instanceof Element)) return;
  if (!el.matches('.page-body:not(.list), .page-body.list .fill .grid-scroll')) return;
  const top = el.scrollTop;
  // Only where what scrolls would still overflow once folded: else folding would make it fit,
  // drop it back to the top and unfold it again.
  if (top > 24 && el.scrollHeight - el.clientHeight > FOLD_GAIN) folded.value = true;
  else if (top === 0) folded.value = false;
}

/** The screen's title and crumbs, set by each screen with useTitle(). */
export const title = signal(
  /** @type {{ text: string, crumbs?: [string, string][] }} */ ({
    text: '',
  }),
);

/**
 * @param {string} text
 * @param {[string, string][]} [crumbs]  (label, href) before the title
 */
export function useTitle(text, crumbs) {
  useEffect(() => {
    title.value = { text, crumbs };
    document.title = text ? `${text} · MoolaKata` : 'MoolaKata';
  }, [text, JSON.stringify(crumbs || [])]);
}

/** The navigation, in its order (S12.2); only the screens this release has: the household's
 * money first, then at the foot what keeps it running (FOOT_NAV, and ADMIN_NAV for admins). */
export const NAV = [
  { href: '/ui/', label: 'Dashboard', icon: 'dashboard', match: /^\/ui\/?$/ },
  { href: '/ui/accounts', label: 'Accounts', icon: 'bank', match: /^\/ui\/accounts/ },
  { href: '/ui/transactions', label: 'Transactions', icon: 'tx', match: /^\/ui\/transactions/ },
  { href: '/ui/portfolios', label: 'Portfolios', icon: 'pie', match: /^\/ui\/portfolios/ },
  { href: '/ui/positions', label: 'Positions', icon: 'candles', match: /^\/ui\/positions/ },
  { href: '/ui/budgets', label: 'Budgets', icon: 'target', match: /^\/ui\/budgets/ },
  { href: '/ui/projections', label: 'Projections', icon: 'trend', match: /^\/ui\/projections/ },
  { href: '/ui/gifts', label: 'Gifts', icon: 'gift', match: /^\/ui\/gifts/ },
  { href: '/ui/giving', label: 'Giving', icon: 'heart', match: /^\/ui\/giving/ },
  { href: '/ui/taxes', label: 'Taxes', icon: 'tax', match: /^\/ui\/taxes/ },
  { href: '/ui/documents', label: 'Documents', icon: 'document', match: /^\/ui\/documents/ },
  { href: '/ui/watchlist', label: 'Watchlist', icon: 'star', match: /^\/ui\/watchlist/ },
];
export const FOOT_NAV = [
  { href: '/ui/activity', label: 'Activity', icon: 'pulse', match: /^\/ui\/activity/ },
  { href: '/ui/alerts', label: 'Alerts', icon: 'bell', match: /^\/ui\/alerts/ },
];
export const ADMIN_NAV = [
  { href: '/ui/users', label: 'Users and Groups', icon: 'users', match: /^\/ui\/users/ },
  { href: '/ui/settings', label: 'Settings', icon: 'sliders', match: /^\/ui\/settings/ },
];

const THEMES = /** @type {const} */ ({
  dark: { next: 'light', icon: 'moon', label: 'Theme: dark' },
  light: { next: 'system', icon: 'bulb', label: 'Theme: light' },
  system: { next: 'dark', icon: 'palette', label: "Theme: the system's" },
});

/** The avatar's color while none is set, as the server's default: green (S16.1.1). */
export const AVATAR_COLOR = 'c5';

/**
 * A household's avatar: its image, or its initials on its color, a key of the palette, in the
 * text color that reads on it (S12.8.1, S16.1.1).
 * @param {{ house: any }} p
 */
export function HouseholdAvatar({ house }) {
  const av = house.avatar || {};
  if (av.kind === 'image') {
    return html`<span class="brand-av"><img src=${av.image} alt="" /></span>`;
  }
  return html`<span class="brand-av" style=${onColor(av.color, AVATAR_COLOR)}>${
    av.initials ||
    initials(house.name)
  }</span>`;
}

function PriceStatus() {
  const s = useApiLite('/prices/status', ['prices']);
  if (!s) return null;
  // A new server enables no source (S4.2.3, R3.5): said so, with the way to one for admins.
  if (!s.sources) {
    return html`<div class="price-status" data-tip="An admin adds one in Settings › Prices">
      <span class="dot stale" aria-hidden="true"></span>${
      session.value?.user.admin
        ? html`<a class="txt" href="/ui/settings/prices">No price source</a>`
        : html`<span class="txt">No Price Source</span>`
    }</div>`;
  }
  const when = s.lastRefresh ? ago(s.lastRefresh) : 'no prices yet';
  return html`<div class="price-status" data-tip=${
    s.stale
      ? 'Some prices are older than they should be'
      : 'Daily closes: prices are delayed, never live'
  }>
    <span class=${'dot' + (s.stale ? ' stale' : '')} aria-hidden="true"></span><span
      class="txt">Prices ${when}</span><span class="sr-only">${s.stale ? ' (stale)' : ''}</span>
  </div>`;
}

/**
 * A small loader for the frame's own figures.
 * @param {string} path
 * @param {string[]} kinds
 */
function useApiLite(path, kinds) {
  const sig = useApiLite.cache[path] ??= signal(null);
  const seen = kinds.map((k) => changes.value[k] || 0).join(',');
  useEffect(() => {
    api.get(path).then((v) => (sig.value = v), () => {});
  }, [seen]);
  return sig.value;
}
/** @type {Record<string, any>} */
useApiLite.cache = {};

/** @param {{ children: any, onSignOut: () => void }} p */
export function Frame({ children, onSignOut }) {
  const { path, route } = useLocation();
  const s = session.value;
  const me = s.user;
  const foot = me.admin ? [...FOOT_NAV, ...ADMIN_NAV] : FOOT_NAV;
  const nav = [...NAV, ...foot];
  const t = title.value;
  const themeNow = THEMES[theme.value] || THEMES.dark;
  // The households that share something with you (S12.10.1): none, and the avatar opens nothing.
  const linked =
    /** @type {any[] | null} */ (useApiLite('/linked', ['share', 'links'])?.items ?? null);

  useEffect(() => {
    document.body.classList.toggle('privacy', privacy.value);
    amountsHidden.value = privacy.value;
  }, [privacy.value]);

  const onProfile = /^\/ui\/profile\b/.test(path);
  // Another page starts unfolded.
  useEffect(() => {
    folded.value = false;
  }, [path]);

  /** One entry of the navigation, with its count. @param {(typeof NAV)[number]} n */
  const navItem = (n) => {
    const active = n.match.test(path);
    const count = badges.value[n.label.toLowerCase()];
    return html`
      <a class=${'nav-item' + (active ? ' active' : '')} href=${n.href}
        aria-current=${active ? 'page' : undefined} data-tip=${collapsed.value
          ? n.label
          : undefined}>
        <${Icon} name=${n.icon} /><span class="nav-label">${n.label}</span>${' '}
        ${count ? html`<span class="nav-badge">${count}</span>` : null}</a>
    `;
  };
  return html`<div class=${
    'app' + (collapsed.value ? ' collapsed' : '') +
    (helpOpen.value ? ' help-open' : '') + (tour.value ? ' touring' : '')
  }>
    <aside class="side" aria-label="Navigation">
      <div class="brand">
        ${
    linked?.length
      ? html`
        <button type="button" class="linklike" aria-haspopup="menu" aria-label="Linked households"
          data-tip="Linked households" onClick=${(/** @type {MouseEvent} */ e) => {
            // The kit's menus load after the first paint (S17.3.4), and the message table with
            // them, so the frame's first paint carries neither: a press before then waits.
            const at = /** @type {any} */ ({ currentTarget: e.currentTarget });
            import('../kit/words.js').then((msg) =>
              loadHosts().then(({ menu }) =>
                menu.openMenu(
                  at,
                  linked.map((/** @type {any} */ h) => ({
                    label: h.name,
                    href: `/ui/linked/${h.linkId}/`,
                    target: `mk-linked-${h.linkId}`,
                    content: html`<${HouseholdAvatar} house=${h} /><span><b>${h.name}</b><div
            class="small dim">${
                      msg.text('label.linked-household-items', {
                        n: h.items,
                        ago: ago(h.syncedAt),
                        locked: h.locked ? 'yes' : 'no',
                      })
                    }</div></span>`,
                  })),
                )
              )
            );
          }}><${HouseholdAvatar} house=${s.household} /></button>
      `
      : html`<${HouseholdAvatar} house=${s.household} />`
  }
        <div class="brand-text"><div class="brand-name">${s.household.name} ${
    mockup
      ? html`<button type="button" class="pill-mock" aria-haspopup="menu" onClick=${(
        /** @type {MouseEvent} */ e,
      ) => {
        const at = /** @type {HTMLElement} */ (e.currentTarget);
        import('../mockup/menu.js').then((m) => m.openMockMenu(at, nav, route));
      }}>MOCK</button>`
      : dev
      ? html`<span class="pill-dev" data-tip="Dev mode: the rules are the same as production">DEV</span>`
      : null
  }</div>
          <div class="brand-ver">${version}</div></div>
      </div>
      ${
    updated.value
      ? html`<button type="button" class="pill-update" onClick=${() =>
        location.reload()}>New Version: Reload</button>`
      : null
  }
      <button type="button" class="collapse-btn" aria-label=${
    collapsed.value ? 'Open the sidebar' : 'Collapse the sidebar'
  } aria-expanded=${collapsed.value ? 'false' : 'true'}
        onClick=${() => (collapsed.value = !collapsed.value)}><${Icon} name="chev" /></button>
      <nav>${NAV.map(navItem)}<div class="nav-gap"></div>${foot.map(navItem)}</nav>
      <div class="user-tile">
        <a class=${'nav-item user-link' + (onProfile ? ' active' : '')} href="/ui/profile"
          aria-current=${onProfile ? 'page' : undefined} data-tip=${
    collapsed.value ? 'Profile' : undefined
  }><${Avatar} name=${me.displayName} image=${me.avatar} id=${me.id} /><span
            class="user-text"><b>${me.displayName}</b><span>${me.username}</span></span></a>
        <button type="button" class="icon-btn" aria-label=${themeNow.label} data-tip=${themeNow.label}
          onClick=${() => {
    theme.value = /** @type {any} */ (themeNow.next);
    applyTheme();
  }}><${Icon} name=${themeNow.icon} /></button>
      </div>
    </aside>
    <main id="main" class=${folded.value ? 'folded' : undefined} onScrollCapture=${foldOn}>
      ${helpOpen.value ? null : html`<${HelpCorner} />`}
      <div class="topbar">
        <h1>${
    (t.crumbs || []).map(([l, href]) =>
      html`<a class="crumb" href=${href}>${l}</a><span class="crumb" aria-hidden="true">›</span>`
    )
  }<span>${t.text}</span></h1>
        ${
    onProfile
      ? html`<button type="button" class="btn" onClick=${onSignOut}>Sign Out</button>`
      : html`<${PriceStatus} />`
  }
        <button type="button" class="icon-btn" aria-pressed=${privacy.value ? 'true' : 'false'}
          aria-label=${privacy.value ? 'Show amounts' : 'Hide amounts (privacy mode)'}
          data-tip=${privacy.value ? 'Show amounts' : 'Hide amounts'}
          onClick=${() => (privacy.value = !privacy.value)}><${Icon} name=${
    privacy.value ? 'eye-off' : 'eye'
  } /></button>
      </div>
      <div class="content">${children}</div>
    </main>
    ${tourPane.value ? html`<${tourPane.value} />` : null}
    ${helpOpen.value ? html`<${HelpPane} />` : null}
  </div>`;
}
