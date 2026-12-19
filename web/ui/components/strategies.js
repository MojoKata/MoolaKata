// Strategies (requirements S3.5): legs held together, shown as one with their figures at
// expiry and capital at risk now and at open; the groupings and rolls proposed; a strategy's
// settings (its name, cash-secured, the margin for undefined risk) and undoing it. Grouping is a
// label: each leg keeps its own lots, gains and wash sales.
import { useMemo, useState } from 'preact/hooks';
import { html } from '../app/html.js';
import { api } from '../api/client.js';
import { useApi, useSubmit } from '../app/hooks.js';
import { date, quantity, symbol } from '../kit/format.js';
import { useFormats } from '../kit/formats.js';
import { Amt, said } from '../kit/amount.js';
import { Dec, dec } from '../kit/dec.js';
import { Empty, Failed, Loading } from '../kit/bits.js';
import { Dialog, openDialog } from '../kit/dialog.js';
import { errAt, Field, FormError, Select, TypedInput } from '../kit/fields.js';
import { Record as Rec, whyRead } from '../app/draft.js';
import { DraftDialog, RecField, saveNow, useDraft } from './draft-form.js';
import { FIELDS } from '../api/fields.js';
import { useDialogGuide } from './help.js';
import { Icon } from '../kit/icon.js';
import { toast } from '../kit/toast.js';
import { confirmAction } from '../kit/confirm.js';
import { Action } from '../kit/state.js';
import { Grid } from '../kit/grid/grid.js';
import { heldRows } from '../kit/grid/source.js';

/** @param {any} v @param {boolean} cents */
const money = (v, cents = false) =>
  v == null ? html`<span class="dim">unlimited</span>` : html`<${Amt} v=${v} cents=${cents} />`;

// Another company's shares a contract delivers, with no price: its figures aren't known (S3.5.4).
const notPriced = html`<span class="dim">not priced</span>`;

/** A strategy's capital at risk: none is unlimited, or not priced. @param {any} x @param {string} k */
const atRisk = (x, k) => x[k] == null && !x.priced ? notPriced : money(x[k]);

export function Strategies() {
  const res = useApi('/positions/strategies', {}, ['import', 'prices']);
  const v = /** @type {any} */ (res.data);
  const act = useSubmit(async (/** @type {() => Promise<any>} */ f) => {
    await f();
    res.reload();
  });
  if (res.error) return html`<${Failed} error=${res.error} />`;
  if (!v) return html`<${Loading} lines=${4} />`;
  // Grouped as proposed, or the proposal turned down: a strategy made, dismissed or not.
  const group = (/** @type {any} */ p, /** @type {boolean} */ dismissed) =>
    act.run(() =>
      saveNow((d) =>
        d.add(StrategyRec, {
          accountId: p.accountId,
          legs: p.legs.map((/** @type {any} */ l) => ({
            instrumentId: l.instrumentId,
            quantity: l.quantity || null,
          })),
          dismissed,
        })
      ).then(() => toast(dismissed ? 'Left as they are' : `Grouped as a ${p.shape.toLowerCase()}`))
    ).catch((e) => toast(e.message));
  const roll = (/** @type {any} */ p, /** @type {boolean} */ keep) => {
    const st = v.strategies.find((/** @type {any} */ x) => x.id === p.strategyId);
    if (!st) return;
    act.run(() =>
      api.post(
        `/strategies/${st.id}/roll`,
        keep ? { roll: [{ instrumentId: p.legs[0].instrumentId }] } : {
          declineRoll: [p.legs[0].instrumentId],
        },
      ).then(() => toast(keep ? 'Rolled into the strategy' : 'Left on its own'))
    ).catch((e) => toast(e.message));
  };
  const open = v.strategies.filter((/** @type {any} */ x) => !x.closedOn);
  const closed = v.strategies.filter((/** @type {any} */ x) => x.closedOn);
  const total = (/** @type {string} */ k) =>
    Dec.sum(
      open.filter((/** @type {any} */ x) => x[k] != null).map((/** @type {any} */ x) => dec(x[k])),
    );
  // One strategy's unlimited risk makes the total unlimited, never left out of it (S3.5.5).
  const risk = (/** @type {string} */ k) =>
    open.some((/** @type {any} */ x) => x[k] == null) ? money(null) : money(String(total(k)));
  return html`
    ${v.proposals.map((/** @type {any} */ p) =>
      html`
        <div class="notice mb" role="status">
          <${Icon} name="info" />
          <div>${p.kind === 'roll'
            ? html`
              ${symbol(p.legs[0].symbol)} opened ${date(p.openedOn)} in ${p
                .accountName}, the day a leg
                        of <b>${p.shape}</b> on ${p
                          .underlying} closed: a roll? <button type="button" class="btn sm
                        primary" disabled=${act.busy} onClick=${() =>
                          roll(p, true)}>Keep It in the Strategy</button> <button
                type="button" class="btn sm"
                disabled=${act.busy} onClick=${() => roll(p, false)}>Not a Roll</button>
            `
            : html`
              ${p.legs.length} legs on ${p.underlying} ${p.kind === 'covered-call'
                ? 'in'
                : `opened ${date(p.openedOn)} in`} ${p.accountName} look like a <b>${p.shape
                .toLowerCase()}</b>: ${p.legs.map((/** @type {any} */ l) =>
                  symbol(l.quantity ? `${quantity(l.quantity)} ${l.symbol}` : l.symbol)
                ).join(', ')}. <button
                type="button" class="btn sm primary" disabled=${act.busy}
                onClick=${() =>
                  group(p, false)}>Group Them</button> <button type="button" class="btn sm"
                disabled=${act.busy} onClick=${() => group(p, true)}>Not a Strategy</button>
            `}</div>
        </div>
      `
    )}
    <${StrategyGrid} rows=${[...open, ...closed]} reload=${res.reload}
      foot=${open.length
        ? [{
          foot: 'Open strategies',
          pl: String(total('pl')),
          now: risk('capitalAtRiskNow'),
          atOpen: risk('capitalAtRiskAtOpen'),
        }]
        : []} />
    <div class="toolbar mt"><span class="spacer"></span><button type="button"
      class="btn sm" onClick=${() =>
        openDialog(AdjustDialog, {}).then((x) => x && res.reload())}>An Underlying Was
      Adjusted…</button></div>
  `;
}

/** A leg's side, as its Side column's filter checks it (S12.20.17.5). @param {any} l */
const legSide = (l) => {
  const n = dec(l.quantity);
  return n.isZero() ? 'closed' : n.isNegative() ? 'short' : 'long';
};
const LEG_SIDES = [
  { value: 'long', label: 'Long' },
  { value: 'short', label: 'Short' },
  { value: 'closed', label: 'Closed' },
];

/** A strategy's legs, read (S3.5): the row's body. */
const LEG_COLUMNS = [
  {
    id: 'leg',
    header: 'Leg',
    filter: { kind: 'text', value: (/** @type {any} */ l) => l.symbol },
    width: 240,
    grow: true,
    cell: (/** @type {any} */ l) => symbol(l.symbol),
  },
  {
    id: 'side',
    header: 'Side',
    filter: { kind: 'choice', value: legSide, choices: () => LEG_SIDES },
    width: 160,
    cell: (/** @type {any} */ l) => {
      const n = dec(l.quantity);
      if (n.isZero()) {
        return html`<span class="small dim">closed${
          l.closedOn ? ` ${date(l.closedOn)}` : ''
        }</span>`;
      }
      return html`<span class=${'pill ' + (n.isNegative() ? 'warn' : '')}>${
        n.isNegative() ? 'Short' : 'Long'
      }</span>`;
    },
  },
  {
    id: 'quantity',
    header: 'Quantity',
    filter: { kind: 'number', value: (/** @type {any} */ l) => dec(l.quantity).abs() },
    width: 120,
    num: true,
    cell: (/** @type {any} */ l) => {
      const n = dec(l.quantity);
      return n.isZero() ? html`<span class="dim">—</span>` : quantity(n.abs());
    },
  },
];

/** A figure at expiry, when it is known (S3.5.4). @param {any} x @param {any} known */
const atExpiry = (x, known) =>
  !x.expiryKnown ? html`<span class="dim">—</span>` : x.priced ? known() : notPriced;

/**
 * The strategies, open then closed (a closed one dim), each opening to its legs; the open ones'
 * P/L and capital at risk at the foot (S3.5.5).
 * @param {{ rows: any[], reload: () => void, foot: any[] }} p
 */
function StrategyGrid({ rows, reload, foot }) {
  const source = useMemo(() => heldRows(rows), [rows]);
  const name = (/** @type {any} */ x) => `${x.name} · ${x.underlying}`;
  const columns = [
    {
      id: 'strategy',
      header: 'Strategy',
      filter: { kind: 'text', value: (/** @type {any} */ x) => `${x.name} ${x.underlying}` },
      width: 280,
      grow: true,
      cell: (/** @type {any} */ x) =>
        x.foot ? html`<b>${x.foot}</b>` : html`
          <div><b>${x.name}</b> · ${x.underlying}${x.name !==
              x.shape
            ? html`${' '}<span class="small dim">(${x.shape})</span>`
            : null}</div>
          <div class="small dim">${x.accountName} · opened ${date(x.openedOn)}${x
              .closedOn
            ? ` · closed ${date(x.closedOn)}`
            : ''}</div>
        `,
    },
    {
      id: 'credit',
      header: 'Credit',
      filter: { kind: 'amount', value: (/** @type {any} */ x) => x.credit },
      width: 110,
      num: true,
      cell: (/** @type {any} */ x) =>
        x.foot ? '' : html`<${Amt} v=${x.credit} signed cents=${false} />`,
    },
    {
      id: 'pl',
      header: 'P/L',
      filter: { kind: 'amount', value: (/** @type {any} */ x) => x.pl },
      width: 110,
      num: true,
      cell: (/** @type {any} */ x) =>
        x.pl == null ? '—' : html`<${Amt} v=${x.pl} signed cents=${false} />`,
    },
    {
      id: 'maxProfit',
      header: 'Max Profit',
      filter: {
        kind: 'amount',
        value: (/** @type {any} */ x) => (x.expiryKnown && x.priced ? x.maxProfit : null),
      },
      width: 120,
      num: true,
      cell: (/** @type {any} */ x) => (x.foot ? '' : atExpiry(x, () => money(x.maxProfit))),
    },
    {
      id: 'maxLoss',
      header: 'Max Loss',
      filter: {
        kind: 'amount',
        value: (/** @type {any} */ x) => (x.expiryKnown && x.priced ? x.maxLoss : null),
      },
      width: 120,
      num: true,
      cell: (/** @type {any} */ x) => (x.foot ? '' : atExpiry(x, () => money(x.maxLoss))),
    },
    {
      id: 'breakeven',
      header: 'Breakeven',
      width: 150,
      cell: (/** @type {any} */ x) =>
        x.foot
          ? ''
          : html`<span class="small">${
            !x.expiryKnown
              ? 'P/L only: it rests on volatility'
              : x.priced
              ? x.breakevens.map((/** @type {any} */ b) => String(b)).join(' · ') || '—'
              : notPriced
          }</span>`,
    },
    {
      id: 'now',
      header: 'At Risk Now',
      filter: {
        kind: 'amount',
        value: (/** @type {any} */ x) => (x.closedOn ? null : x.capitalAtRiskNow),
      },
      width: 130,
      num: true,
      help: 'at-risk-now',
      cell: (/** @type {any} */ x) =>
        x.foot ? x.now : x.closedOn ? '—' : atRisk(x, 'capitalAtRiskNow'),
    },
    {
      id: 'atOpen',
      header: 'At Open',
      filter: { kind: 'amount', value: (/** @type {any} */ x) => x.capitalAtRiskAtOpen },
      width: 130,
      num: true,
      help: 'at-open',
      cell: (/** @type {any} */ x) =>
        x.foot
          ? x.atOpen
          : html`${atRisk(x, 'capitalAtRiskAtOpen')}${
            x.returnPct != null ? html`<div class="small">${x.returnPct}%</div>` : null
          }`,
    },
    {
      id: 'edit',
      header: '',
      width: 48,
      cell: () => '',
      tools: (/** @type {any} */ x) => {
        if (x.foot) return [];
        const said = `${x.access.writable ? 'Edit' : 'View'} ${name(x)}`;
        return [{
          glyph: x.access.writable ? 'pencil' : 'eye',
          cls: 'row-tool',
          tip: said,
          label: said,
          onClick: () => openDialog(StrategyDialog, { x }).then((ok) => ok && reload()),
        }];
      },
    },
  ];
  return html`
    <div class="fill">
      <${Grid} label="Strategies" columns=${columns} source=${source}
        rowKey=${(/** @type {any} */ x) => x.id} readonly=${true} foot=${foot}
        rowClass=${(/** @type {any} */ x) => (x.closedOn ? 'dim' : undefined)}
        body=${(/** @type {any} */ x) =>
          html`
            <${Grid} label=${`Legs of ${name(x)}`} name="strategy-legs" columns=${LEG_COLUMNS}
              source=${heldRows(x.legs)} rowKey=${(/** @type {any} */ l) => l.instrumentId}
              height="auto" readonly=${true} />
          `}
        name="strategies" start=${{ layout: { pinned: { start: ['strategy'], end: ['edit'] } } }}
        empty="No strategies yet" />
    </div>
  `;
}

/** "150 XYZ + 20 ABC" as the deliverable's parts. @param {string} text */
const parts = (text) =>
  text.split(/[+,]/).map((p) => p.trim()).filter(Boolean).map((p) => {
    const m = p.match(/^([\d.,]+)\s+([A-Za-z.]+)$/);
    return m
      ? { shares: m[1].replace(/,/g, ''), symbol: m[2].toUpperCase() }
      : { shares: '', symbol: p };
  });

/**
 * The OCC adjusted an underlying's options (S3.10.2): each open contract's new root, strike and
 * deliverable, from its information memo. The lots carry over: nothing is sold.
 * @param {{ close: (v?: any) => void }} p
 */
function AdjustDialog({ close }) {
  const fmt = useFormats();
  useDialogGuide('dialog-option-adjust');
  const res = useApi('/options/adjustable');
  const groups = /** @type {any[] | null} */ ((/** @type {any} */ (res.data))?.items ?? null);
  const [under, setUnder] = useState('');
  const [rows, setRows] = useState(/** @type {Record<string, any>} */ ({}));
  const [day, setDay] = useState(fmt.today());
  const g = groups?.find((x) => x.underlyingId === under) || groups?.[0];
  const row = (/** @type {any} */ c) =>
    rows[c.instrumentId] || {
      root: `${g.underlying}1`,
      strike: String(c.strike),
      deliverable: `100 ${g.underlying}`,
      cash: '0',
    };
  const set = (/** @type {string} */ id, /** @type {string} */ k) => (/** @type {string} */ v) =>
    setRows({
      ...rows,
      [id]: { ...row(g.contracts.find((/** @type {any} */ c) => c.instrumentId === id)), [k]: v },
    });
  const save = useSubmit(async () => {
    const out = await api.post('/options/adjust', {
      date: day,
      contracts: g.contracts.map((/** @type {any} */ c) => {
        const r = row(c);
        return {
          instrumentId: c.instrumentId,
          root: r.root,
          strike: r.strike,
          deliverable: parts(r.deliverable),
          cash: r.cash || '0',
        };
      }),
    });
    toast(`${out.contracts} contract${out.contracts === 1 ? '' : 's'} adjusted`);
    close(out);
  });
  if (!groups) return null;
  return html`
    <${Dialog} title=${g
      ? `Options on ${g.underlying} after a corporate action`
      : 'Adjusted Options'}
      wide close=${close} onSubmit=${() => g && save.run().catch(() => {})}
      note=${g
        ? html`
          <a href=${`https://infomemo.theocc.com/infomemo/search?symbol=${
            encodeURIComponent(g.underlying)
          }`}
            target="_blank" rel="noopener">Find the OCC's Memo for ${g.underlying}</a>
        `
        : null}
      footer=${g
        ? html`<button class="btn primary" disabled=${save.busy}>${`Adjust ${g.contracts.length} Contract${
          g.contracts.length === 1 ? '' : 's'
        }`}</button>`
        : null}>
      ${!g ? html`<${Empty}>No open options</${Empty}>` : html`
        <div class="row">
          <${Field} label="Underlying" id="adjust-underlying">
            <${Select} value=${g.underlyingId} onChange=${setUnder}
              options=${groups.map((x) => [x.underlyingId, x.underlying])} />
            </${Field}>
            <${Field} label="Effective" id="adjust-date" error=${errAt(save.error, 'date')}>
              <${TypedInput} kind="date" value=${day} onInput=${setDay} />
              </${Field}>
              </div>
              <div class="table-wrap">
                <table class="t">
                  <thead>
                    <tr>
                      <th>Contract</th>
                      <th
                        data-help="new-root">New Root</th>
                      <th class="num">Strike</th>
                      <th
                        data-help="deliverable">Deliverable</th>
                      <th class="num">Cash</th>
                    </tr>
                  </thead>
                  <tbody>${g
                    .contracts.map((/** @type {any} */ c, /** @type {number} */ i) => {
                      const r = row(c);
                      return html`
                        <tr>
                          <td><b>${symbol(c.symbol)}</b><div class="small dim">${c.held.join(
                            '; ',
                          )}</div></td>
                          <td><input class="in" style=${{ maxWidth: '90px' }}
                                        aria-label="New root" value=${r.root} onInput=${(
                                          /** @type {any} */ e,
                                        ) =>
                                          set(c.instrumentId, 'root')(
                                            e.currentTarget.value,
                                          )} />${errAt(
                                            save.error,
                                            `contracts.${i}.root`,
                                          )
                                          ? html`<div class="err">${
                                            said(errAt(save.error, `contracts.${i}.root`))
                                          }</div>`
                                          : null}</td>
                          <td class="num"><input class="in num" style=${{ maxWidth: '90px' }}
                                        aria-label="Strike" value=${r.strike} onInput=${(
                                          /** @type {any} */ e,
                                        ) =>
                                          set(c.instrumentId, 'strike')(
                                            e.currentTarget.value,
                                          )} /></td>
                          <td><input class="in"
                                        style=${{
                                          maxWidth: '180px',
                                        }} aria-label="Deliverable" value=${r.deliverable}
                                        placeholder="ex: 150 XYZ + 20 ABC" onInput=${(
                                          /** @type {any} */ e,
                                        ) =>
                                          set(c.instrumentId, 'deliverable')(
                                            e.currentTarget.value,
                                          )} /></td>
                          <td class="num"
                          ><input class="in num" style=${{ maxWidth: '90px' }} aria-label="Cash"
                                        value=${r.cash} onInput=${(/** @type {any} */ e) =>
                                          set(c.instrumentId, 'cash')(
                                            e.currentTarget.value,
                                          )} /></td>
                        </tr>
                      `;
                    })}</tbody>
                </table>
              </div>
              <${FormError} error=${save.error} shown=${['date']} />
      `}
    </${Dialog}>
  `;
}

/** A strategy (S3.5), as its dialog's draft edits it: deleted, it is ungrouped. */
class StrategyRec extends Rec {
  /** @override */
  static prefix = 'Strat';
  /** @override */
  static fields = FIELDS.StrategyRecord;
  /** @override */
  static defaults = {
    dismissed: false,
    name: null,
    cashSecured: false,
    marginRequirement: null,
  };
}

/** A strategy's name, cash-secured tick and margin, or undo it. @param {{ close: (v?: any) => void, x: any }} p */
function StrategyDialog({ close, x }) {
  useDialogGuide('dialog-strategy');
  // Its name as given: none when it goes by its shape.
  const f = useDraft((draft) => {
    draft.load(StrategyRec, { ...x, name: x.name === x.shape ? null : x.name });
  }, [x.id]);
  const rec = /** @type {StrategyRec | undefined} */ (f.draft?.records[0]);
  const shortPut = x.legs.some((/** @type {any} */ l) =>
    l.kind === 'put' && dec(l.quantity).isNegative()
  );
  return html`
    <${DraftDialog} f=${f} title=${`${x.name} · ${x.underlying}`} close=${close}
      what="This strategy" read=${!x.access.writable} row=${['name']}
      done=${(/** @type {any} */ d) =>
        d?.records[0]?.removed ? 'Ungrouped: the legs stand on their own' : 'Saved'}
      extra=${({ save }) =>
        html`
          <${Action} class="btn danger" why=${whyRead(x)} disabled=${save.busy || !rec}
            onClick=${async () => {
              // Off until its record is read, so it and its draft are there once pressed.
              const draft = /** @type {import('../app/draft.js').Draft} */ (f.draft);
              const it = /** @type {StrategyRec} */ (rec);
              const sure = await confirmAction({
                title: 'Ungroup This Strategy?',
                detail: 'Its legs stay, each on its own.',
              });
              if (!sure) return;
              draft.remove(it);
              const r = await save.run().catch(() => null);
              if (r?.status !== 'asks' && r?.status !== 'saved') draft.unremove(it);
            }}>Ungroup</${Action}><span class="spacer"></span>
        `}>
      ${rec
        ? html`
          <${RecField} rec=${rec} name="name" label="Name" id="strategy-name"
            placeholder=${`its shape, ${x.shape.toLowerCase()}`} />
          ${shortPut
            ? html`
              <${RecField} rec=${rec} name="cashSecured" label="Cash-secured" />
            `
            : null}
          <${RecField} rec=${rec} name="marginRequirement" label="Margin requirement"
            id="margin-requirement" placeholder="unlimited" />
        `
        : null}
    </${DraftDialog}>
  `;
}

/**
 * Group the legs selected on the Open tab.
 * @param {{ rows: any[], done: () => void }} p
 */
export function GroupButton({ rows, done }) {
  const act = useSubmit(async () => {
    await saveNow((d) =>
      d.add(StrategyRec, {
        accountId: rows[0].accountId,
        legs: rows.map((r) => ({
          instrumentId: r.instrumentId,
          quantity: r.instrumentClass === 'option' ? null : r.quantity,
        })),
      })
    );
    toast('Grouped as a strategy');
    done();
  });
  const one = new Set(rows.map((r) => r.accountId)).size === 1;
  return html`
    <button type="button" class="btn" disabled=${act.busy || !rows.length || !one}
      title=${!rows.length ? 'Tick the legs to group' : one ? undefined : 'Legs in one account'}
      onClick=${() =>
        act.run().catch((e) => toast(e.message))}><${Icon} name="plus" /> ${rows.length
        ? `Group ${rows.length} Leg${rows.length === 1 ? '' : 's'}`
        : 'Group Legs'}</button>
  `;
}
