// Settings › Linked Servers (requirements S11.1, S11.7): invite a server or enter its code,
// approve a request after comparing fingerprints, pause, resume, pull now or end a link, and
// each linked server's users.
import { useEffect, useRef, useState } from 'preact/hooks';
import { html } from '../app/html.js';
import { api } from '../api/client.js';
import { send } from '../api/send.js';
import { finished } from '../api/jobs.js';
import { useApi, useSubmit } from '../app/hooks.js';
import { plainSaid, said } from '../kit/amount.js';
import { ago } from '../kit/format.js';
import { useFormats } from '../kit/formats.js';
import { formatDuration, parseDuration } from '../kit/duration.js';
import * as msg from '../kit/words.js';
import { withReauth } from './reauth.js';
import { confirmAction } from '../kit/confirm.js';
import { Dialog, openDialog } from '../kit/dialog.js';
import { useDialogGuide } from './help.js';
import {
  Acknowledge,
  errAt,
  Field,
  FormError,
  Input,
  KEPT_FIRST,
  Refusal,
  SwitchRow,
  TypedInput,
} from '../kit/fields.js';
import { Failed, Loading } from '../kit/bits.js';
import { Icon } from '../kit/icon.js';
import { openMenu } from '../app/later.js';
import { toast } from '../kit/toast.js';
import { rowActions } from '../kit/grid/row-actions.js';
import { DraftForm } from './draft-form.js';
import { saveSetting, useSettingsDraft } from './settings-draft.js';
import { Action, Attention, Empty, StatePill } from '../kit/state.js';
import { choicesOf, ListGrid } from './listgrid.js';

const KIND = /** @type {Record<string, string>} */ ({
  account: 'An account',
  portfolio: 'A portfolio',
  budget: 'A budget',
  'gift-plan': 'A gift plan',
  person: 'A person',
  'giving-plan': 'A giving plan',
  'tax-book': 'A tax book',
  projection: 'A projection',
  document: 'A document',
});
/** What of its documents an item sends with it, by its share's ticks (S11.5.1). */
const withFiles = (/** @type {any} */ x) =>
  x.kind === 'document'
    ? ''
    : x.includeReceipts && x.includeDocuments
    ? ', with its documents'
    : x.includeReceipts
    ? ', with its receipts'
    : x.includeDocuments
    ? ', with its documents but no receipts'
    : '';
/** A certificate key's fingerprint in groups of four, for two admins to read out. */
const grouped = (/** @type {string} */ fp) => (fp.match(/.{1,4}/g) || []).join(' ');

// A link's state: its pill's word and tone, and what a word needing it means.
const STATE = /** @type {Record<string, [string, string, string?]>} */ ({
  invited: ['invitation', ''],
  requested: [
    'request',
    'info',
    'The other server asks to link with this one. Compare the fingerprint with them before approving.',
  ],
  pending: ['waiting', '', 'Waiting for the other server to approve the link.'],
  active: ['active', 'ok'],
  paused: ['paused', 'warn'],
  ended: ['ended', ''],
});

/** A link's state as a pill: broken, unreachable (no answer), refusing (it answered, but
 * what it sent was refused), refused by it (it refused what this server sent), paused or its
 * state (S11.7).
 * @param {any} l @param {import('../kit/formats.js').Fmt} fmt */
function linkState(l, fmt) {
  const [word, tone, said] = STATE[l.state];
  const why = l.brokenAt
    ? null
    : l.failingSince
    ? msg.text('state.link-unreachable-since', { on: fmt.day(l.failingSince) })
    : l.refusal
    ? msg.text('state.link-answer-refused', { why: plainSaid(l.refusal) })
    : l.peerRefusal
    ? msg.text('state.link-peer-refused', { why: l.peerRefusal })
    : l.state === 'paused' && l.pausedUntil
    ? msg.text('state.link-paused-until', { at: fmt.moment(l.pausedUntil) })
    : said;
  const shown = l.brokenAt
    ? 'broken'
    : l.failingSince
    ? 'unreachable'
    : l.refusal
    ? 'refusing'
    : l.peerRefusal
    ? msg.text('state.link-refused-by', {
      named: l.peerName ? 'yes' : 'no',
      peer: l.peerName ?? '',
    })
    : word;
  const refused = !l.failingSince && (l.refusal || l.peerRefusal);
  const hue = l.brokenAt || refused ? 'bad' : l.failingSince ? 'warn' : tone;
  return why
    ? html`<${StatePill} tone=${hue} why=${why}>${shown}</${StatePill}>`
    : html`<span class=${'pill ' + hue}>${shown}</span>`;
}

/** A link's name: its server's, its household's, or an invitation's. @param {any} l */
const linkName = (l) => l.peerName || l.householdName || 'Invitation';

/**
 * The linked servers (S11.1, S11.7), on the grid (S12.20, #932): each server, its link's state
 * and last exchange, and its actions.
 * @param {any[]} rows @param {import('../kit/formats.js').Fmt} fmt @param {any} act
 * @param {(l: any) => void} pause @param {(l: any, id: string) => void} pick
 */
const linkColumns = (rows, fmt, act, pause, pick) => [
  {
    id: 'server',
    header: 'Server',
    width: 340,
    grow: true,
    sortable: true,
    value: linkName,
    filter: { kind: 'text', value: linkName },
    cell: (/** @type {any} */ l) =>
      html`
        <div class="acct-row">
          <div class=${'tile ' + (l.state === 'active' ? 't-linked' : 't-other')}>
            <${Icon} name="server" />
          </div>
          <div><b>${linkName(l)}</b>${l.householdName && l.peerName
            ? html`<div class="small">${l.householdName}</div>`
            : null}<div class="small dim">${l.address || ''}${l.fingerprint
            ? html`${' '}· <code>${l.fingerprint}</code>`
            : ''}${l.peerVersion
            ? html`${' '}· version ${l.peerVersion}${
              l.release ? html`${' '}<${ReleaseMark} l=${l} fmt=${fmt} pick=${pick} />` : ''
            }`
            : ''}${l.peerProtocol ? ` · protocol ${l.peerProtocol}` : ''}${l.certificate
            ? html`${' '}· certificate <code>${l.certificate}</code>`
            : ''}</div></div>
        </div>
      `,
  },
  {
    id: 'state',
    header: 'State',
    width: 220,
    sortable: true,
    value: (/** @type {any} */ l) => l.state,
    filter: {
      kind: 'choice',
      value: (/** @type {any} */ l) => l.state,
      choices: () => choicesOf(rows, (l) => l.state),
    },
    cell: (/** @type {any} */ l) =>
      html`<div>${linkState(l, fmt)}${
        l.syncRecordsTotal != null ? html`<${SyncProgress} l=${l} />` : null
      }${l.lastError ? html`<div class="small dim">${said(l.lastError)}</div>` : null}${
        l
            .certificateOffered
          ? html`<div class="small" data-help="certificate-changed">Its certificate changed to <code
          >${grouped(l.certificateOffered)}</code>. Compare it with their admin before accepting
          it.</div>`
          : null
      }</div>`,
  },
  {
    id: 'lastExchange',
    header: 'Last Exchange',
    width: 200,
    sortable: true,
    value: (/** @type {any} */ l) => l.lastOkAt ?? null,
    cell: (/** @type {any} */ l) =>
      html`<span class="small dim">${
        l.state === 'invited'
          ? msg.text('label.link-code-valid-until', { on: fmt.day(l.codeExpiresAt) })
          : ago(l.lastOkAt)
      }</span>`,
  },
  rowActions(4, (/** @type {any} */ l) => linkActions(l, act, pause)),
];

// Why a link's action waits, by its state (S11.7): on the other server, or on this one's
// approval.
const WAITS = /** @type {Record<string, string>} */ ({
  invited: 'Waiting for the other server to use the code',
  requested: 'Approve the request first',
  pending: 'Waiting for the other server to approve the link',
  paused: 'The link is paused: Resume Now first',
});

/**
 * A link's row actions (S11.7, S12.20.19), each in its place on every row, shown off with why
 * while its link's state keeps it: Approve a request, or Accept Certificate on a certificate
 * changed; Pull Now; Pause… or Resume Now; and End Link, which is Reject on a request and
 * Withdraw on an invitation.
 * @param {any} l @param {any} act @param {(l: any) => void} pause
 */
function linkActions(l, act, pause) {
  const run = (/** @type {string} */ what) => act.run(l.id, what).catch(() => {});
  const busy = act.busy ? 'Working…' : null;
  const asked = l.state === 'requested';
  // Approve and Reject are a thumb up and down, as a sign-up request's are (S11.7, S10.1.4.2);
  // Accept Certificate, in the same place, keeps its check.
  const accept = asked
    ? { glyph: 'thumbs-up', tip: 'Approve', why: busy, onClick: () => run('approve') }
    : l.certificateOffered
    ? {
      glyph: 'check',
      tip: 'Accept Certificate',
      why: busy,
      help: 'certificate-changed',
      onClick: () => run('accept-certificate'),
    }
    : { glyph: 'thumbs-up', tip: 'Approve', why: WAITS[l.state] ?? 'The link is approved' };
  const pulls = ['active', 'pending'].includes(l.state);
  const paused = l.state === 'paused';
  const ends = asked ? { glyph: 'thumbs-down', tip: 'Reject', onClick: () => run('end') } : {
    glyph: l.state === 'invited' ? 'x' : 'unlink',
    tip: l.state === 'invited' ? 'Withdraw' : 'End Link',
    asks: true,
    onClick: async () => {
      const invited = l.state === 'invited';
      const title = invited ? 'Withdraw this invitation?' : 'End this link?';
      if (await confirmAction({ title })) run('end');
    },
  };
  return [
    {
      cls: accept.onClick ? 'row-tool tone-accent' : 'row-tool',
      ...accept,
      disabled: !accept.onClick || !!busy,
      why: accept.why ?? undefined,
    },
    {
      glyph: 'download',
      tip: 'Pull Now',
      disabled: !pulls || !!busy,
      why: (pulls ? busy : WAITS[l.state]) ?? undefined,
      onClick: () => run('pull'),
    },
    paused ? { glyph: 'play', tip: 'Resume Now', onClick: () => run('resume') } : {
      glyph: 'pause',
      tip: 'Pause',
      asks: true,
      disabled: l.state !== 'active',
      why: WAITS[l.state],
      onClick: () => pause(l),
    },
    { cls: 'row-tool tone-deny', ...ends },
  ];
}

// The server's words for an inbox at its cap whose worker couldn't apply it (S11.9.5.5).
const COULDNT_APPLY = 'inbox full: its worker could not apply it';
// The step a locked copy's full inbox waits on first, as the server says it (S11.9.5.5).
const UNLOCK = 'waiting for an unlock';
/**
 * The time left before an unlocked copy locks, as its countdown says it (S11.7.3): counted down
 * to whole minutes, whole seconds below a minute, then said exactly (*locks in 42 minutes*).
 * @param {number} s
 */
const countdown = (s) => (s >= 60 ? s - (s % 60) : s);
// Why a copy's worker folder past the size admins are alerted at is said (S11.7.3).
const WORKER_LARGE = "Its worker's own folder has passed 2 GB. Reset Copy starts it over.";

/**
 * Why the inbox at its cap takes no more data (S11.9.5.4): each step applying it still waits
 * on, an unlock and what its release needs (S11.10.4, S12.10.6), each gone once done; or,
 * unlocked with its release ready, its worker, which could not apply it (S11.9.5.3,
 * S11.9.5.5).
 * @param {any} l
 */
function inboxFullWhy(l) {
  const full = l.linkedCopy.inboxFull;
  const steps = full.replace(/^inbox full: /, '').split(', and ');
  const locked = steps[0] === UNLOCK;
  const missing = steps.filter((x) => x !== UNLOCK).join(', and ');
  // Its release's step as the server says it, one problem and its action (S11.10.4).
  const release = missing ? `${missing[0].toUpperCase()}${missing.slice(1)}.` : '';
  const until = full === COULDNT_APPLY
    ? 'No more data is pulled until its changes are applied: its worker could not apply them, ' +
      'and each exchange tries again.'
    : locked && missing
    ? `Waiting for an unlock. ${release} No more data is pulled until its changes are applied.`
    : locked
    ? 'Waiting for an unlock: no more data is pulled until someone unlocks the copy.'
    : `${release} No more data is pulled until its changes are applied.`;
  return `${until} What is shared and removed still arrives, and the next pull after the ` +
    'changes are applied carries on from here.';
}

/**
 * What follows a copy's release where it is named (S11.7.3): *(uploaded)* when an upload draws
 * it, who uploaded it, or chose it, and when in its tooltip; *(missing)* when nothing here draws
 * it and it cannot be fetched, a dropdown of the uploads that copy may use and Releases…; nothing
 * for a download or this server's own release.
 * @param {{ l: any, fmt: import('../kit/formats.js').Fmt, pick: (l: any, id: string) => void }} p
 */
function ReleaseMark({ l, fmt, pick }) {
  const r = l.release;
  if (r.mark === 'uploaded') {
    const why = r.pickedBy
      ? msg.text('label.release-chosen-by', { by: r.pickedBy, on: fmt.day(r.pickedAt) })
      : msg.text('label.release-uploaded-by', { by: r.uploadedBy, on: fmt.day(r.uploadedAt) });
    return html`<span class="dim" data-help="release-mark" data-tip=${why}>(uploaded)</span>`;
  }
  if (r.mark !== 'missing') return '';
  const items = () => [
    ...(r.choices.length
      ? r.choices.map((/** @type {any} */ x) => ({
        label: `${x.release} · build ${x.build}${x.attested ? ' · attested' : ''}`,
        why: msg.text('label.release-uploaded-by', { by: x.by, on: fmt.day(x.at) }),
        onSelect: () => pick(l, x.id),
      }))
      : [{ label: 'No uploads of this release yet', disabled: true }]),
    { divider: true },
    { label: 'Releases…', onSelect: toReleases },
  ];
  return html`
    <button type="button" class="link-btn" data-help="release-mark" aria-haspopup="menu"
      data-tip=${r.noArch || 'Nothing here draws it: choose an upload, or open Releases'}
      onClick=${(/** @type {MouseEvent} */ e) => {
        // Its click is its own, as a grid tool's is: the cell taking the focus would close it.
        e.stopPropagation();
        openMenu(e, items, { label: msg.text('label.releases-for', { peer: l.peerName }) });
      }}>(missing)</button>
  `;
}

/** The Releases card, brought into view and its Upload Release… given the focus (S11.7.5). */
function toReleases() {
  const card = document.getElementById('releases');
  card?.scrollIntoView({ block: 'start' });
  /** @type {HTMLElement | null | undefined} */ (card?.querySelector('[data-upload]'))?.focus();
}

/**
 * The source's release, which draws its copy here (S11.7.3, S11.10): its version and mark,
 * *ready*, or *can't show yet* with why in its tooltip, a **dev** pill for a copy an unattested
 * build an admin uploaded draws (S11.10.2.3), and the notice asking the source to update a
 * release more than 12 months old (S11.10.5).
 * @param {any} l @param {import('../kit/formats.js').Fmt} fmt
 * @param {(l: any, id: string) => void} pick
 */
function releaseLine(l, fmt, pick) {
  const c = l.linkedCopy;
  if (!c.release) return '';
  const ready = c.releaseState === 'ready';
  const why = ready
    ? msg.text('state.copy-release-runs', { peer: l.peerName })
    : msg.text('state.copy-release-missing', { missing: c.releaseMissing, peer: l.peerName });
  const mark = l.release ? html`<${ReleaseMark} l=${l} fmt=${fmt} pick=${pick} />` : null;
  const dev = c.devBuild
    ? html`<span data-help="dev-build"><${StatePill} tone="warn"
      why=${devBuildWhy(c.devBuild, c.release, fmt)}>dev</${StatePill}></span>`
    : null;
  const notice = c.releaseNotice
    ? html`<div data-help="old-release">${c.releaseNotice}</div>`
    : null;
  return html`
    <div class="small" style="margin-top:4px"
      data-help="its-release">Version ${c
        .release}${mark ? ' ' : ''}${mark} <${StatePill} tone=${ready
        ? 'ok'
        : 'warn'} why=${why}>${ready ? 'ready' : 'cannot show yet'}</${StatePill}>${dev
        ? ' '
        : ''}${dev}${notice}</div>
  `;
}

/**
 * The dev pill's tooltip (S11.10.2.3): what the unattested build is, a `-dev` build or one of
 * a published version number, and who uploaded it and when.
 * @param {{ by: string, at: string, published?: boolean }} d @param {string} version
 * @param {import('../kit/formats.js').Fmt} fmt
 */
export function devBuildWhy(d, version, fmt) {
  return msg.text('state.dev-build', {
    published: d.published ? 'yes' : 'no',
    version,
    by: d.by,
    on: fmt.day(d.at),
  });
}

/**
 * The linked copies (S11.7, S11.9), on the grid (S12.20, #932): each copy's size, the changes
 * waiting, its access key and lock, and its row actions, Create Access Key, Lock Now and Reset
 * Copy, each shown off with why while it cannot be done.
 * @param {import('../kit/formats.js').Fmt} fmt @param {any} act @param {() => void} reload
 * @param {(l: any, id: string) => void} pick
 */
const copyColumns = (fmt, act, reload, pick) => [
  {
    id: 'link',
    header: 'Link',
    width: 220,
    grow: true,
    sortable: true,
    value: (/** @type {any} */ l) => l.peerName,
    filter: { kind: 'text', value: (/** @type {any} */ l) => l.peerName },
    cell: (/** @type {any} */ l) =>
      html`<div><b>${l.peerName}</b><div class="small dim">${l.linkedCopy.items} item${
        l
            .linkedCopy.items === 1
          ? ''
          : 's'
      } shared</div>${releaseLine(l, fmt, pick)}</div>`,
  },
  {
    id: 'copy',
    header: 'Copy',
    width: 160,
    sortable: true,
    value: (/** @type {any} */ l) => l.linkedCopy.sizeBytes,
    cell: (/** @type {any} */ l) => {
      const c = l.linkedCopy;
      const files = c.documents ? ` · ${c.documents} file${c.documents === 1 ? '' : 's'}` : '';
      const worker = `its worker: ${size(c.workerBytes || 0)}`;
      const large = c.workerLarge
        ? html`
          <div>
            <${StatePill} tone="warn" why=${WORKER_LARGE}>large</${StatePill}></div>
        `
        : '';
      return html`<span class="small">${size(c.sizeBytes)}${files}<div
          class="dim" data-help="worker-folder">${worker}</div>${large}</span>`;
    },
  },
  {
    id: 'waiting',
    header: 'Waiting',
    width: 130,
    sortable: true,
    value: (/** @type {any} */ l) => l.linkedCopy.waiting || 0,
    filter: { kind: 'number', value: (/** @type {any} */ l) => l.linkedCopy.waiting || 0 },
    cell: (/** @type {any} */ l) => {
      const c = l.linkedCopy;
      return html`<span class="small">${
        c.waiting
          ? `${c.waiting} change${c.waiting === 1 ? '' : 's'}`
          : html`<span class="dim">none</span>`
      }${
        c.inboxFull
          ? html`
            <div data-help="inbox-full">
              <${StatePill} tone="warn"
                why=${inboxFullWhy(l)}>inbox full</${StatePill}></div>
          `
          : ''
      }</span>`;
    },
  },
  {
    id: 'key',
    header: 'Access Key',
    width: 160,
    filter: { kind: 'bool', value: (/** @type {any} */ l) => !!l.linkedCopy.keyMadeAt },
    cell: (/** @type {any} */ l) => {
      const c = l.linkedCopy;
      return html`<div class="small">${
        c.keyMadeAt
          ? html`${fmt.day(c.keyMadeAt)}<div class="dim">by ${c.keyMadeBy}</div>`
          : html`<span class="pill warn">not made</span>`
      }</div>`;
    },
  },
  {
    id: 'state',
    header: 'State',
    width: 220,
    filter: {
      kind: 'choice',
      value: (/** @type {any} */ l) => (l.linkedCopy.unlocked ? 'unlocked' : 'locked'),
      choices:
        () => [{ value: 'unlocked', label: 'unlocked' }, { value: 'locked', label: 'locked' }],
    },
    cell: (/** @type {any} */ l) => {
      const c = l.linkedCopy;
      return html`<div class="small">${
        c.unlocked
          ? html`
            <span class="pill info">unlocked</span><div class="dim">${msg.text(
              'label.link-locks-in',
              { by: c.unlockedBy, locks: countdown(c.locksInSeconds || 0) },
            )}</div>
          `
          : html`<span class="pill"><${Icon} name="lock" /> locked</span>`
      }</div>`;
    },
  },
  rowActions(3, (/** @type {any} */ l) => {
    const c = l.linkedCopy;
    return [
      {
        glyph: 'key',
        tip: 'Create Access Key',
        asks: true,
        disabled: !!c.keyMadeAt,
        why: 'Its access key is made: Reset Copy makes a new one',
        onClick: () =>
          openDialog(CopyKey, { link: l }).then((made) => {
            if (made) toast(msg.text('result.access-key-made', { peer: l.peerName }));
            reload();
          }),
      },
      {
        glyph: 'lock',
        tip: 'Lock Now',
        disabled: !c.unlocked || act.busy,
        why: c.unlocked ? 'Locking…' : 'The copy is locked',
        onClick: () => act.run(l, 'lock').catch(() => {}),
      },
      {
        glyph: 'reset',
        tip: 'Reset Copy',
        asks: true,
        cls: 'row-tool tone-deny',
        disabled: !c.keyMadeAt || act.busy,
        why: c.keyMadeAt ? 'Resetting…' : 'The copy has no access key yet',
        onClick: async () => {
          if (!(await confirmAction({ title: 'Reset This Copy?' }))) return;
          act.run(l, 'reset-copy').catch(() => {});
        },
      },
    ];
  }),
];

export function LinksSection() {
  const fmt = useFormats();
  const res = useApi('/settings/links', {}, ['task']);
  const s = useApi('/settings');
  const v = /** @type {any} */ (res.data);
  const values = /** @type {any} */ (s.data)?.values;
  const fd = useSettingsDraft(s.data, ['linkAddress']);
  const rec = fd.rec;
  const act = useSubmit(async (/** @type {string} */ id, /** @type {string} */ what) => {
    const out = await withReauth(() => api.post(`/settings/links/${id}/${what}`));
    toast(
      what === 'pull'
        ? out.refusal && !out.failingSince
          ? msg.text('result.pull-answer-refused', {
            named: out.peerName ? 'yes' : 'no',
            peer: out.peerName ?? '',
            why: plainSaid(out.refusal),
          })
          : out.peerRefusal && !out.failingSince
          ? msg.text('result.pull-peer-refused', {
            named: out.peerName ? 'yes' : 'no',
            peer: out.peerName ?? '',
            why: out.peerRefusal,
          })
          : out.lastError
          ? msg.text('result.pull-not-reached', { why: plainSaid(out.lastError) })
          : 'Exchanged now'
        : what === 'accept-certificate'
        ? 'Its new certificate is accepted'
        : what === 'resume'
        ? 'Link resumed'
        : `Link ${out.state === 'ended' ? 'ended' : out.state}`,
    );
    res.reload();
  });
  const pause = (/** @type {any} */ l) =>
    openDialog(PauseDialog, { link: l }).then((x) => x && res.reload());
  // A copy's release chosen from its (missing) dropdown (S11.7.3, S11.10.2).
  const picking = useSubmit(async (/** @type {any} */ l, /** @type {string} */ id) => {
    await api.post(`/settings/links/${l.id}/release-pick`, { releaseId: id });
    toast(msg.text('result.release-chosen', { peer: l.peerName }));
    res.reload();
  });
  const pick = (/** @type {any} */ l, /** @type {string} */ id) =>
    picking.run(l, id).catch(() => {});
  // Lock Now and Reset Copy, the password asked for again when the server wants it (S13.7.2).
  // A reset shows the new words at once, in Create Access Key's dialog (S11.9.8), which
  // makes the key as it opens: closed before they show, Create Access Key makes one.
  const copyAct = useSubmit(async (/** @type {any} */ l, /** @type {string} */ what) => {
    const out = await withReauth(() => api.post(`/settings/links/${l.id}/${what}`));
    if (what === 'lock') {
      toast('Locked');
      res.reload();
      return;
    }
    const job = await finished(out.id, 'The reset is taking too long; it carries on.');
    res.reload();
    if (job.state === 'failed') {
      throw new Error(job.error?.message || 'The reset did not finish: try it again.');
    }
    const saved = await openDialog(CopyKey, { link: l });
    if (saved) {
      toast(msg.text('result.copy-reset', { peer: l.peerName }));
    }
    res.reload();
  });
  // What is typed in Release linked keys after, until it is saved (S16.9).
  const [releaseShown, setRelease] = useState(/** @type {string | null} */ (null));
  // What a save sent, until the settings read again say so: Enter and then leaving the field
  // commit the same value twice, and the second must not save it again with the old version.
  const releasing = useRef(/** @type {number | null} */ (null));
  const release = useSubmit(async (/** @type {number} */ minutes) => {
    releasing.current = minutes;
    try {
      await saveSetting(s.data, 'linkReleaseMinutes', minutes);
    } catch (e) {
      releasing.current = null;
      throw e;
    }
    toast('Saved');
    s.reload();
  });
  // Once the settings read again hold what was saved, they say it themselves.
  if (releasing.current !== null && values?.linkReleaseMinutes === releasing.current) {
    releasing.current = null;
  }
  /** The duration typed, committed: saved when it reads and differs. @param {string} v @param {boolean} ok */
  const commitRelease = (v, ok) => {
    const d = parseDuration(v);
    const now = releasing.current ?? values.linkReleaseMinutes;
    if (ok && 'minutes' in d && d.minutes !== now) {
      release.run(d.minutes).then(() => setRelease(null)).catch(() => {});
    }
  };
  if (res.error || s.error) return html`<${Failed} error=${res.error || s.error} />`;
  if (!v || !values || !rec) return html`<${Loading} />`;
  const live = v.links.filter((/** @type {any} */ l) => l.state !== 'ended');
  const ended = v.links.filter((/** @type {any} */ l) => l.state === 'ended');
  const people = live.filter((/** @type {any} */ l) => l.users.length);
  return html`
    <div class="card">
      <h3 style=${{ flexWrap: 'wrap' }}>Linked Servers<span class="spacer"></span><button
        class="btn" onClick=${() =>
          openDialog(JoinLink, {}).then((x) => x && res.reload())}>Enter Link Code</button>
        <button class="btn primary" onClick=${() =>
          openDialog(InviteLink, {}).then(() => res.reload())}><${Icon} name="plus" /> Invite
          Server</button></h3>
      <div class="notice" style=${{ marginBottom: '12px' }}>
        <${Icon} name="info" />
        <div>This server's key fingerprint: <code>${v.fingerprint}</code>${v.certificate
          ? html`. Its own certificate's key: <code>${grouped(v.certificate)}</code>`
          : ''}</div>
      </div>
      <${DraftForm} f=${fd} class="draft-form mb" where="Settings › Linked Servers"
        what="This server's link address" saved=${() => {
          toast('Saved');
          res.reload();
          s.reload();
        }}>
        <${Field} label="This server's link address" id="link-address"
          error=${rec.error('linkAddress')}>
          <${Input} value=${rec.get('linkAddress') || ''} onInput=${(/** @type {string} */ x) =>
            rec.set('linkAddress', x || null)} placeholder=${values.publicUrl
            ? `the public URL (${values.publicUrl})`
            : 'the public URL, which is not set'} />
        </${Field}>
      </${DraftForm}>
      ${live.length
        ? html`
          <${ListGrid} label="Linked servers" name="linked-servers" rows=${live}
            rowKey=${(/** @type {any} */ l) => l.id} empty="No links yet"
            columns=${linkColumns(live, fmt, act, pause, pick)} />
        `
        : html`<${Empty}>No links yet</${Empty}>`}
      ${ended.length
        ? html`<p class="small dim">Ended: ${
          ended.map((/** @type {any} */ l) =>
            `${l.peerName || 'an invitation'} (${fmt.day(l.endedAt)})`
          ).join(', ')
        }.</p>`
        : null}
      <${FormError} error=${act.error || picking.error} />
    </div>
    ${copies(
      live,
      values,
      res.reload,
      copyAct,
      release,
      // What was saved shows until the settings read again say so (S16.9).
      [
        releaseShown ?? (releasing.current === null ? null : formatDuration(releasing.current)),
        setRelease,
        commitRelease,
      ],
      fmt,
      pick,
    )}
    <${Releases} fmt=${fmt} links=${v.links} settings=${s} reload=${res.reload} />
    ${live.filter((/** @type {any} */ l) => l.outgoing.length).map((/** @type {any} */ l) =>
      html`<div class="card mt"><h3 data-help="outgoing">${
        msg.text('title.shared-from-here-with', { peer: l.peerName })
      }</h3>
        ${
        l.outgoing.map((/** @type {any} */ x) =>
          html`<div class="list-item"><div class="grow"><span class="row-name">${
            KIND[x.kind] || 'An item'
          }</span> <span
            class="row-more">of ${x.ownerName} since ${fmt.day(x.sharedAt)}${
            withFiles(x)
          }</span></div><span class="small">to ${x.names.join(', ')}</span></div>`
        )
      }</div>`
    )}
    ${live.filter((/** @type {any} */ l) => l.incoming.length).map((/** @type {any} */ l) =>
      html`<div class="card mt"><h3 data-help="incoming">${
        msg.text('title.shared-from', { peer: l.peerName })
      }</h3>
        ${
        l.incoming.map((/** @type {any} */ x) =>
          html`<div class="list-item"><div class="grow"><span class="row-name">${
            KIND[x.kind] || 'An item'
          }</span> <span
            class="row-more">${
            msg.text('label.shared-by-on', { by: x.ownerName, on: fmt.day(x.sharedAt) })
          }${withFiles(x)}</span></div><span class="small">${
            msg.text('label.shared-with-names', {
              anyone: x.names.length ? 'yes' : 'no',
              names: msg.entries(x.names),
            })
          }</span></div>`
        )
      }</div>`
    )}
    <div class="card mt">
      <h3 data-help="linked-users">Users on Linked Servers</h3>
      ${people.length
        ? people.map((/** @type {any} */ l) =>
          html`<div class="small dim" style=${{ margin: '10px 0 2px' }}><${Icon}
            name="server" /> <b>${l.peerName}</b></div>${
            l.users.map((/** @type {any} */ u) =>
              html`
                <div
                  class="list-item">
                  <div class="grow">${u.displayName}<div class="small dim">${u
                    .username}${u.email ? ` · ${u.email}` : ''}</div></div>
                  <${StatePill}
                    why="A user on a linked server: people here can share with them, read only."
                  >remote</${StatePill}></div>
              `
            )
          }`
        )
        : html`<${Empty}>No users on linked servers yet</${Empty}>`}
    </div>
  `;
}

/** @param {{ close: (v?: any) => void }} p */
function InviteLink({ close }) {
  useDialogGuide('dialog-link-invite');
  const [made, setMade] = useState(/** @type {any} */ (null));
  const make = useSubmit(async () => {
    setMade(await api.post('/settings/links/invitations'));
  });
  useEffect(() => {
    make.run().catch(() => {});
  }, []);
  return html`
    <${Dialog} title="Invite Server to Link" close=${close} onSubmit=${() => close(true)}
      footer=${html`
        <button type="button" class="btn" disabled=${!made} onClick=${() =>
          navigator.clipboard?.writeText(made.code).then(() => toast('Copied'))}>Copy</button>
        <button class="btn primary">Done</button>
      `}>
      ${make.error ? html`<${FormError} error=${make.error} />` : made
        ? html`
          <div class="field"
            data-help="link-code"><code class="mono" style=${{
              display: 'block',
              padding: '10px 12px',
              background: 'var(--bg-3)',
              borderRadius: '8px',
            }}>${made.code}</code></div>
        `
        : html`<${Loading} lines=${2} />`}
    </${Dialog}>
  `;
}

/** @param {{ close: (v?: any) => void }} p */
function JoinLink({ close }) {
  useDialogGuide('dialog-link-join');
  const [code, setCode] = useState('');
  const save = useSubmit(async () => {
    const out = await api.post('/settings/links/join', { code });
    toast(
      msg.text('result.link-asked', {
        named: out.peerName ? 'yes' : 'no',
        peer: out.peerName ?? '',
      }),
    );
    close(out);
  });
  return html`
    <${Dialog} title="Enter Link Code" close=${close} onSubmit=${() => save.run().catch(() => {})}
      footer=${html`
        <button type="button" class="btn" data-cancel>Cancel</button><button
          class="btn primary" disabled=${save.busy || !code}>Connect</button>
      `}>
      <${Field} label="Link code" error=${errAt(save.error, 'code')}>
        <textarea class="in mono" rows="3" value=${code} onInput=${(/** @type {any} */ e) =>
          setCode(e.currentTarget.value)}
          placeholder="ex: mkl1.…"
          spellcheck="false"></textarea>
        </${Field}>
        <${FormError} error=${save.error} shown=${['code']} />
        </${Dialog}>
  `;
}

/** @param {number} n */
const size = (n) =>
  n >= 1073741824
    ? `${(n / 1073741824).toFixed(1)} GB`
    : n >= 1048576
    ? `${(n / 1048576).toFixed(n >= 10485760 ? 0 : 1)} MB`
    : `${Math.ceil(n / 1024)} KB`;

/** "Jul 1, 2024", a day as the change names it. @param {string} iso */
const dayOf = (iso) =>
  new Date(iso + 'T12:00:00Z').toLocaleString('en-US', {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    timeZone: 'UTC',
  });

/** @param {number} part @param {number} whole */
const pct = (part, whole) => whole > 0 ? Math.max(0, Math.min(100, (part / whole) * 100)) : 0;

/**
 * One thin bar of a pull's progress (S11.7.1).
 * @param {{ label: string, value: number }} props
 */
function ProgressBar({ label, value }) {
  return html`
    <div class="bar thin" style="margin-top:3px" role="progressbar"
      aria-label=${msg.text('label.sync-progress', { label })} title=${label} aria-valuenow=${Math
        .round(value)}
      aria-valuemin="0" aria-valuemax="100"><i style=${{ width: `${value}%` }}></i></div>
  `;
}

/**
 * A pull under way (S11.7.1): a line saying how far it has come, and three thin bars under it:
 * by date, from its oldest record to today, filled to the newest day reached; by records, of
 * the exact count of the whole; and by file bytes, only while files are due.
 * @param {{ l: any }} props
 */
function SyncProgress({ l }) {
  const files = l.syncFileBytesTotal ? l.syncFileBytesTotal : 0;
  const reached = l.syncThrough
    ? msg.text('label.sync-up-to', { on: dayOf(l.syncThrough) })
    : 'Up to …';
  const records = msg.text('label.sync-records', {
    done: l.syncRecords ?? 0,
    total: l.syncRecordsTotal,
  });
  const bytes = files
    ? msg.text('label.sync-file-bytes', { done: size(l.syncFileBytes ?? 0), total: size(files) })
    : null;
  const span = (/** @type {string} */ iso) => new Date(iso + 'T12:00:00Z').getTime();
  const now = Date.now();
  const byDate = l.syncFrom && l.syncThrough
    ? pct(span(l.syncThrough) - span(l.syncFrom), now - span(l.syncFrom))
    : 0;
  return html`<div class="small" data-help="progress">
    <div class="dim" style="margin:4px 0 1px">${
    [reached, records, bytes].filter(Boolean).map((x, i) =>
      html`${i ? ' · ' : ''}<span style="white-space:nowrap">${x}</span>`
    )
  }</div>
    <${ProgressBar} label=${`by date: ${reached.toLowerCase()}`} value=${byDate} />
    <${ProgressBar} label=${`by records: ${records}`}
      value=${pct(l.syncRecords ?? 0, l.syncRecordsTotal)} />
    ${
    files
      ? html`
        <${ProgressBar} label=${`by file bytes: ${bytes}`}
          value=${pct(l.syncFileBytes ?? 0, files)} />
      `
      : null
  }
  </div>`;
}

/**
 * The Linked copies card (S11.7, S11.9): each copy's access key, size and lock, Create the
 * access key, Lock now and Reset copy (`act`, given the link), and how long an unused copy
 * stays unlocked.
 * @param {any[]} live @param {any} values @param {() => void} reload @param {any} act
 * @param {any} release @param {[string | null, (v: string | null) => void,
 *   (v: string, ok: boolean) => void]} typed what is typed in the release's field until it
 * is saved, and its commit @param {import('../kit/formats.js').Fmt} fmt
 * @param {(l: any, id: string) => void} pick
 */
function copies(live, values, reload, act, release, typed, fmt, pick) {
  const [releaseShown, setRelease, commit] = typed;
  const rows = live.filter((l) => l.linkedCopy);
  return html`
    <div class="card mt">
      <h3 data-help="linked-copies">Linked Copies</h3>
      ${rows.length
        ? html`
          <${ListGrid} label="Linked copies" name="linked-copies" rows=${rows}
            rowKey=${(/** @type {any} */ l) => l.id} empty="No linked copies yet"
            columns=${copyColumns(fmt, act, reload, pick)} />
        `
        : html`<${Empty}>No linked copies yet</${Empty}>`}
      <${Field} label="Release linked keys after" id="link-release">
        <${TypedInput} kind="duration" min="5m" max="1d" reset=${{ value: '1h', label: '1h' }}
          placeholder="ex: 1h" value=${releaseShown ?? formatDuration(values.linkReleaseMinutes)}
          onInput=${setRelease} onCommit=${commit} />
      </${Field}>
      <${FormError} error=${act.error || release.error} />
    </div>
  `;
}

/**
 * Releases (S11.7.5, S11.10.2): the repository of releases the copies are drawn by, one row
 * per entry, its values at rest; Remove shown off, with why, while a copy is drawn by it;
 * Upload Release…, into the repository; and the switch for downloads (S11.10.2.1), saved at
 * once.
 * @param {{ fmt: import('../kit/formats.js').Fmt, links: any[], settings: any,
 *   reload: () => void }} p
 */
function Releases({ fmt, links, settings, reload }) {
  const res = useApi('/settings/releases', {}, ['task']);
  const remove = useSubmit(async (/** @type {any} */ r) => {
    await api.del(`/settings/releases/${r.id}`, r.version);
    toast(msg.text('result.release-removed', { release: r.release }));
    res.reload();
  });
  const downloads = useSubmit(async (/** @type {boolean} */ on) => {
    await saveSetting(settings.data, 'linkDownloads', on);
    toast(on ? 'Downloads on' : 'Downloads off');
    settings.reload();
    reload();
  });
  const upload = () =>
    openDialog(UploadRelease, {}).then((/** @type {any} */ x) => {
      if (!x) return;
      res.reload();
      reload();
    });
  // A copy's download or choice changes what it draws: read again once the links say so,
  // not at the first draw, which has just read it.
  const seen = links.map((/** @type {any} */ l) =>
    `${l.linkedCopy?.release}:${l.linkedCopy?.releaseState}:${l.release?.mark}`
  ).join(' ');
  const shown = useRef(seen);
  useEffect(() => {
    if (shown.current === seen) return;
    shown.current = seen;
    res.reload();
  }, [seen]);
  if (res.error) return html`<${Failed} error=${res.error} />`;
  const rows = /** @type {any} */ (res.data)?.items;
  if (!rows) return html`<${Loading} />`;
  const on = settings.data?.values?.linkDownloads ?? true;
  return html`
    <div class="card mt" id="releases">
      <h3 data-help="releases">Releases<span class="spacer"></span><button class="btn"
        data-upload onClick=${upload}><${Icon} name="upload" /> Upload Release…</button></h3>
      ${rows.length
        ? html`
          <${ListGrid} label="Releases" name="releases" rows=${rows}
            rowKey=${(/** @type {any} */ r) => r.id} empty="No releases here yet"
            columns=${releaseColumns(fmt, remove)} />
        `
        : html`<${Empty}>No releases here yet</${Empty}>`}
      <${SwitchRow}
        label="Download the releases linked servers need" on=${on}
        disabled=${downloads.busy} onChange=${(/** @type {boolean} */ x) =>
          downloads.run(x).catch(() => {})} />
      <${FormError} error=${remove.error || downloads.error} />
    </div>
  `;
}

// Why Remove is off on a release a copy is drawn by (S11.7.5).
const IN_USE = 'Cannot be removed while in use by linked servers';

/**
 * The Releases grid's columns (S11.7.5): Version, with its build's short id, Attested, From,
 * When, Links, and Remove, its row action.
 * @param {import('../kit/formats.js').Fmt} fmt @param {any} remove
 */
const releaseColumns = (fmt, remove) => [
  {
    id: 'version',
    header: 'Version',
    width: 130,
    grow: true,
    sortable: true,
    value: (/** @type {any} */ r) => r.release,
    filter: { kind: 'text', value: (/** @type {any} */ r) => r.release },
    cell: (/** @type {any} */ r) =>
      html`<div><b>${r.release}</b><div class="small dim" data-help="build-id">build <code>${
        r.build.slice(0, 8)
      }</code></div></div>`,
  },
  {
    id: 'attested',
    header: 'Attested',
    width: 96,
    filter: { kind: 'bool', value: (/** @type {any} */ r) => r.attested },
    cell: (/** @type {any} */ r) =>
      r.attested
        ? html`<${StatePill} tone="ok" why=${
          msg.text('state.release-attested', { on: fmt.day(r.publishedAt) })
        }>attested</${StatePill}>`
        : html`<${StatePill} tone="warn" why=${'Uploaded without attestation: nothing checks its code.'}>dev</${StatePill}>`,
  },
  {
    id: 'from',
    header: 'From',
    width: 100,
    sortable: true,
    value: (/** @type {any} */ r) => (r.source === 'upload' ? r.by : 'GitHub'),
    filter: {
      kind: 'text',
      value: (/** @type {any} */ r) => (r.source === 'upload' ? r.by : 'GitHub'),
    },
    cell: (/** @type {any} */ r) =>
      html`<span class="small">${r.source === 'upload' ? r.by : 'GitHub'}</span>`,
  },
  {
    id: 'at',
    header: 'When',
    width: 84,
    sortable: true,
    value: (/** @type {any} */ r) => r.at,
    cell: (/** @type {any} */ r) => html`<span class="small">${fmt.day(r.at)}</span>`,
  },
  {
    id: 'links',
    header: 'Links',
    width: 64,
    num: true,
    sortable: true,
    value: (/** @type {any} */ r) => r.links.length,
    cell: (/** @type {any} */ r) =>
      r.links.length
        ? html`<span class="small" data-tip=${
          msg.text('label.release-draws-copies', { links: msg.entries(r.links) })
        }>${r.links.length}</span>`
        : html`<span class="small dim">0</span>`,
  },
  rowActions(1, (/** @type {any} */ r) => [{
    glyph: 'trash',
    tip: msg.text('label.remove-release', { release: r.release }),
    asks: true,
    cls: 'row-tool tone-deny',
    disabled: !!r.links.length || remove.busy,
    why: r.links.length ? IN_USE : 'Removing…',
    onClick: async () => {
      if (!(await confirmAction({ title: 'Remove This Release?' }))) return;
      remove.run(r).catch(() => {});
    },
  }]),
];

/** Create the access key (S11.9.2.1): the 12 words, shown once. */
/** @param {{ close: (v?: any) => void, link: any }} p */
function CopyKey({ close, link }) {
  useDialogGuide('dialog-copy-key');
  const [words, setWords] = useState(/** @type {string[] | null} */ (null));
  const [saved, setSaved] = useState(false);
  const make = useSubmit(async () => {
    setWords(
      (await withReauth(() => api.post(`/settings/links/${link.id}/copy-key`))).words,
    );
  });
  useEffect(() => {
    make.run().catch(() => {});
  }, []);
  // The words saved, the pull of everything into the copy begins (S11.9.2.1, S11.9.8).
  const done = useSubmit(async () => {
    await api.post(`/settings/links/${link.id}/copy-key/saved`);
    close(true);
  });
  return html`
    <${Dialog} title=${msg.text('title.access-key-for', { peer: link.peerName })} close=${close}
      onSubmit=${() => saved && done.run().catch(() => {})} note="They are shown once."
      footer=${html`
        <button type="button" class="btn" disabled=${!words} onClick=${() =>
          // Off until the words are there.
          navigator.clipboard?.writeText(/** @type {string[]} */ (words).join(' ')).then(() =>
            toast('Copied')
          )}>Copy</button>
        <${Action} type="submit" class="btn primary" disabled=${done.busy}
          why=${saved ? null : KEPT_FIRST}>Done</${Action}>
      `}>
      ${make.error
        ? html`<${FormError} error=${make.error} />`
        : words
        ? html`<div class="words" data-help="words">${
          words.map((w, i) => html`<div class="word"><span>${i + 1}</span><b>${w}</b></div>`)
        }</div>`
        : html`<${Loading} lines=${3} />`}
      <${Acknowledge} label="I have saved the 12 words" id="words-saved" on=${saved}
        onChange=${setSaved} />
      <${FormError} error=${done.error} />
    </${Dialog}>
  `;
}

/**
 * Pause a link for a duration (S11.7.2, S12.13): it stops pulling and answering, and resumes on
 * its own after it; Resume now ends it early.
 * @param {{ close: (v?: any) => void, link: any }} p
 */
function PauseDialog({ close, link }) {
  const fmt = useFormats();
  useDialogGuide('dialog-link-pause');
  // Empty until a duration is typed or ↺ fills in the default (S11.7.2, R3.11).
  const [span, setSpan] = useState('');
  const go = useSubmit(async () => {
    const out = await api.post(`/settings/links/${link.id}/pause`, { for: span });
    toast(msg.text('result.link-paused', { at: fmt.moment(out.pausedUntil) }));
    close(out);
  });
  const parsed = parseDuration(span);
  const minutes = 'minutes' in parsed ? parsed.minutes : 0;
  return html`
    <${Dialog} title=${msg.text('title.pause-link', {
      named: link.peerName ? 'yes' : 'no',
      peer: link.peerName ?? '',
    })} close=${close}
      onSubmit=${() => go.run().catch(() => {})}
      footer=${html`
        <button type="button" class="btn" data-cancel>Cancel</button><button
          class="btn primary" disabled=${go.busy}>Pause</button>
      `}>
      <${Field} label="Pause for" id="pause-for" error=${errAt(go.error, 'for')}
        hint=${minutes
          ? msg.text('label.link-resumes', {
            at: fmt.moment(new Date(Date.now() + minutes * 60000).toISOString()),
          })
          : null}>
        <${TypedInput} kind="duration" value=${span} onInput=${setSpan}
          reset=${{ value: '1d', label: '1 day' }} max="52w" placeholder="ex: 1d 4h" />
        </${Field}>
        <${FormError} error=${go.error} shown=${['for']} />
        </${Dialog}>
  `;
}

/**
 * The manifest a bundle carries first (S17.10.2), read in the browser for the unattested
 * build's confirmation to name: its release and architecture; null when the file starts otherwise.
 * The server reads it again, and refuses at the file what it does not take.
 * @param {File} file
 */
export async function manifestOf(file) {
  try {
    const head = new Uint8Array(await file.slice(0, 512).arrayBuffer());
    const text = (/** @type {number} */ from, /** @type {number} */ to) =>
      new TextDecoder().decode(head.slice(from, to)).replace(/\0[\s\S]*$/, '').trim();
    const size = parseInt(text(124, 136), 8);
    if (text(0, 100) !== 'manifest.json' || !(size > 0 && size < 1 << 20)) return null;
    const m = JSON.parse(await file.slice(512, 512 + size).text());
    return typeof m.version === 'string' && typeof m.arch === 'string' ? m : null;
  } catch {
    return null;
  }
}

/**
 * Upload Release… (S11.7.5, S11.10.2.2): a release's Bundle and its Attestation, checked exactly
 * as a download is; or, ticked, a build without attestation, of any version, whose confirmation
 * comes at Upload and then the password again (S11.10.2.3); stored in the repository of
 * releases, where it draws every copy whose source runs its build. A refusal shows at the file
 * it is about.
 * @param {{ close: (v?: any) => void }} p
 */
function UploadRelease({ close }) {
  useDialogGuide('dialog-upload-release');
  const [bundle, setBundle] = useState(/** @type {File | null} */ (null));
  const [proof, setProof] = useState(/** @type {File | null} */ (null));
  const [dev, setDev] = useState(false);
  const go = useSubmit(async () => {
    if (dev) {
      const manifest = bundle && (await manifestOf(bundle));
      if (!(await openDialog(UnattestedConfirm, { manifest }))) return;
    }
    const attestation = !dev && proof ? await proof.text() : null;
    const started = await withReauth(() =>
      api.post('/settings/releases/uploads', { unattested: dev, attestation })
    );
    const out = await send(
      `/settings/releases/uploads/${started.id}/bundle`,
      /** @type {File} */ (bundle),
    );
    toast(
      msg.text('result.release-uploaded', {
        attested: dev ? 'no' : 'yes',
        release: out.release,
        drawing: out.links.length ? 'yes' : 'no',
        links: msg.entries(out.links),
      }),
    );
    close(out);
  });
  const file = (/** @type {(f: File | null) => void} */ set) => (/** @type {any} */ e) =>
    set(e.currentTarget.files?.[0] || null);
  const devError = errAt(go.error, 'unattested');
  return html`
    <${Dialog} title="Upload Release" close=${close} onSubmit=${() => go.run().catch(() => {})}
      footer=${html`
        <button type="button" class="btn" data-cancel>Cancel</button><${Action} type="submit"
          class="btn primary" disabled=${go.busy}
          why=${bundle && (dev || proof) ? null : CHOOSE_FILES}>${go.busy
            ? 'Uploading…'
            : 'Upload'}</${Action}>
      `}>
      <${Field} label="Bundle" id="release-bundle" error=${errAt(go.error, 'bundle')}>
        <input class="in" type="file" accept=".tar" onChange=${file(setBundle)} />
        </${Field}>
        ${dev ? null : html`
          <${Field} label="Attestation" id="release-attestation"
            error=${errAt(go.error, 'attestation')}>
            <input class="in" type="file" accept=".json" onChange=${file(setProof)} />
            </${Field}>
        `}
        <${Acknowledge} label="Without attestation" id="dev-build" on=${dev}
          onChange=${setDev} />
        ${devError ? html`<${Refusal} error=${devError} />` : null}
        <${FormError} error=${go.error} shown=${['bundle', 'attestation', 'unattested']} />
        </${Dialog}>
  `;
}

/** Why Upload is off before its files are chosen (S12.15.8.4). */
const CHOOSE_FILES = 'Choose the bundle, and its attestation unless it goes without one';

/**
 * The confirmation of a build without attestation (S11.10.2.3): nothing checks its code, and
 * it runs as the worker of every copy whose source runs it, with that copy's data; its
 * manifest's release and architecture, when it reads.
 * @param {{ close: (v?: any) => void, manifest: any }} p
 */
function UnattestedConfirm({ close, manifest }) {
  useDialogGuide('dialog-dev-build');
  return html`
    <${Dialog} title="Upload without Attestation?" close=${close} onSubmit=${() => close(true)}
      footer=${html`
        <button type="button" class="btn" data-cancel>Cancel</button><button
          class="btn danger">Upload Build</button>
      `}>
      <${Attention} tone="bad" icon=${html`<${Icon} name="alert" />`}>This build is not
        attested: nothing checks its code. It runs as the worker of every linked copy whose
        source runs this build, with that copy's data.</${Attention}>
      ${manifest
        ? html`
          <div
            class="list-item"><span class="grow dim">Its manifest</span>version ${manifest
              .version} · ${manifest.arch}</div>
        `
        : null}
    </${Dialog}>
  `;
}
