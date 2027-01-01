// The browser app's entry point: the session decides between the locked screen (or a new
// server's welcome), the first admin's setup, sign-in, and the frame with its screens.
import { options, render } from 'preact';
import { useEffect } from 'preact/hooks';
import { lazy, LocationProvider, Route, Router, useLocation } from 'preact-iso';
import { html } from './html.js';
import { Dec } from '../kit/dec.js';
import { api, readLinked, whenClosedYear, whenSignedOut } from '../api/client.js';
import { applyTheme, helpOpen, theme } from '../store/prefs.js';
import { ended, loadSession, lostChanges, session } from '../store/session.js';
import { connect, disconnect } from './stream.js';
import { PUBLIC_PATHS, PublicScreens, Screens, SetupScreen } from './router.js';
import { Frame } from '../components/frame.js';
import { checkOnSubmit, hostsHere, linkRecords, placeDialogs, unsaved } from '../kit/setup.js';
import { Toasts } from '../kit/toast.js';
import { installTooltips, TooltipHost } from '../kit/tooltip.js';
import { Formats } from '../kit/formats.js';
import { homeEndInText } from '../kit/keys.js';
import { formChanges, installGuard } from './guard.js';
import { endTour } from '../store/tour.js';
import { paneWidth } from '../components/help.js';
import { pageOf } from './pages.js';
import {
  holdPreloads,
  hostsFailed,
  loadHosts,
  loadLater,
  NotLoaded,
  screenModule,
} from './later.js';

// What the ui-kit is told of the app (S17.3.10.1): a record's page, for a list's read link; and
// where dialogs sit: beside the guide, which stays in reach, over the rest of the frame, and
// what else may hold changes not saved (a screen's form). Said here, before the kit's fields and
// dialogs load, after the first paint (S17.3.4).
linkRecords(pageOf);
placeDialogs({
  beside: () => document.querySelector('.app > .help'),
  width: () => paneWidth.value,
  masked: () => /** @type {HTMLElement[]} */ ([...document.querySelectorAll('.app > :not(.help)')]),
  changes: formChanges,
});

// An exact number placed straight in a page shows its digits as they are (S12.12): Preact
// renders text and elements, so a Dec child becomes its text.
const before = options.vnode;
options.vnode = (vnode) => {
  const props = /** @type {any} */ (vnode.props);
  const kids = props?.children;
  if (kids instanceof Dec) props.children = String(kids);
  else if (Array.isArray(kids) && kids.some((k) => k instanceof Dec)) {
    props.children = kids.map((k) => (k instanceof Dec ? String(k) : k));
  }
  before?.(vnode);
};

// A linked household's window (S12.10) is a page of its own: everything it reads comes from
// that household's copy.
const LINKED = location.pathname.match(/^\/ui\/linked\/([^/]+)/);
if (LINKED) {
  readLinked(LINKED[1]);
  holdPreloads();
}
const LinkedWindow = lazy(screenModule(() => import('../screens/linked.js')));
// The locked server's one screen (S15.4.3), until an admin enters the recovery phrase; on a
// new server, the welcome that makes the key (S15.4.4).
const LockedScreen = lazy(screenModule(() => import('../screens/locked.js')));

// The kit's dialogs, menus, pickers and the question asked before a destructive action
// (S12.16), loaded after the first paint, at a quiet moment, with the kit's fields: a screen
// draws without them (S17.3.4). Each host is drawn once its module is here, whoever loaded it:
// one used before the quiet moment (or in a linked window, which loads nothing ahead) loads at
// its use and draws then.
const HOSTS = ['dialog', 'confirm', 'questions', 'menu', 'picker'];
function LaterHosts() {
  useEffect(() => loadLater([() => import('../kit/fields.js')]), []);
  const here = hostsHere.value;
  // Their modules did not load, which the browser keeps for the page's life: no dialog, menu
  // or picker opens until a reload, said where the toasts are.
  if (hostsFailed.value) {
    return html`
      <div class="toasts" role="status">
        <${NotLoaded} key="hosts" />
      </div>
    `;
  }
  return HOSTS.map((name) => {
    const Host = here[name];
    return Host ? html`<${Host} key=${name} />` : null;
  });
}

function signOutLocally(/** @type {string} */ why) {
  lostChanges.value = unsaved.inDialogs();
  endTour(); // a tour lasts while the session does (S12.17.2)
  disconnect();
  session.value = null;
  ended.value = why || 'signed-out';
}

function App() {
  const { path } = useLocation();
  const s = session.value;

  useEffect(() => {
    if (s) connect(signOutLocally);
  }, [s?.user?.id]);

  if (ended.value === 'locked') {
    return html`
      <${Router}>
        <${Route} default component=${LockedScreen} />
        </${Router}>
    `;
  }
  // The welcome's last step: the server is open and has no users yet (S10.1.2).
  if (ended.value === 'needs-admin') return html`<${SetupScreen} />`;
  if (PUBLIC_PATHS.some((p) => path.startsWith(p))) return html`<${PublicScreens} />`;
  if (!s) return ended.value ? html`<${PublicScreens} />` : null;
  if (LINKED) {
    return html`
      <${Router}>
        <${Route} default component=${LinkedWindow} />
        </${Router}>
    `;
  }
  return html`
    <${Frame} onSignOut=${async () => {
      try {
        await api.del('/session');
      } finally {
        signOutLocally('signed-out');
      }
    }}>
      <${Screens} />
      </${Frame}>
  `;
}

function Root() {
  // The kit's controls draw by the person's time zone and bitcoin unit (S17.3.10.2).
  const user = session.value?.user;
  const formats = {
    timezone: user?.zone || undefined,
    bitcoinUnit: user?.bitcoinUnit || undefined,
  };
  return html`
    <${Formats.Provider} value=${formats}>
      <${LocationProvider}>
        <${App} />
        <${LaterHosts} />
        <${TooltipHost} />
        <${Toasts} />
        </${LocationProvider}>
        </${Formats.Provider}>
  `;
}

applyTheme();
matchMedia('(prefers-color-scheme: light)').addEventListener('change', () => {
  if (theme.value === 'system') applyTheme();
});
document.addEventListener('keydown', (e) => {
  if (e.key === 'F1') {
    e.preventDefault();
    helpOpen.value = !helpOpen.value;
  }
});
installTooltips();
// Before any form's own submit, so a typed input marked stops it (S12.18.3).
checkOnSubmit();
// Home and End to the line's ends in anything typed into, a Mac too (S12.18.13).
homeEndInText();
// Before the router, so a screen's form hears Back first (S12.15.6).
installGuard();
whenSignedOut((code) => signOutLocally(code === 'account-disabled' ? 'disabled' : 'expired'));
// A route that would move a filed year's gains asks first (S2.8.2), as the save does.
whenClosedYear((problem) =>
  loadHosts()
    .then(({ questions }) => questions.askQuestions(problem.confirm))
    .then((given) => !!given)
);

const root = document.getElementById('app');
loadSession().then(() => {
  if (root) render(html`<${Root} />`, root);
  // This tab answers another's password change (S13.7.1), joined after the first paint.
  const later = globalThis.requestIdleCallback || ((/** @type {() => void} */ f) => setTimeout(f));
  later(() => import('../api/tabs.js').then((m) => m.install()));
});
