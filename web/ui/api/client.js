// The browser's side of /ui/api (requirements S13.8): JSON in and out, problem+json errors with
// each refusal at its field, If-Match versions, and Idempotency-Key on creates.

import { parseJson } from '../kit/dec.js';

/** A refusal from the server, with the field each part of it belongs to. */
export class ApiError extends Error {
  /**
   * @param {number} status
   * @param {any} body
   */
  constructor(status, body) {
    super(body?.detail || body?.title || `HTTP ${status}`);
    this.status = status;
    this.code = body?.code || 'error';
    /** @type {{ field: string | null, code: string, message: string }[]} */
    this.errors = body?.errors || [];
    this.current = body?.current;
    this.errorId = body?.errorId;
    /** The problem as sent, with anything else it carries (a clash's person). */
    this.body = body;
  }
}

/**
 * A linked household's window (requirements S12.10) reads only what that household shared with
 * you: each GET of a screen's API path is answered from its copy, as its source worked it out.
 * @type {string | null}
 */
let linked = null;
/** @param {string | null} linkId */
export function readLinked(linkId) {
  linked = linkId;
}
// This server's own, in the window too: its frame's session, badges and new-alert toast
// (S12.11.4) are the household's here, never the copy's.
const OWN = /^\/(linked|session|events|prices\/status|profile|badges|alerts)/;

/** Called when a request finds no session: the frame goes to sign-in. */
let onSignedOut = (/** @type {string} */ _code) => {};
/** @param {(code: string) => void} fn */
export function whenSignedOut(fn) {
  onSignedOut = fn;
}

/**
 * Asked when a request would move a filed year's realized gains (S2.8, a 409
 * `confirmation-needed` from a route outside the save, its question
 * `question.filed-gains-changed`): true makes it, the request sent again answering it.
 * @type {(problem: any) => Promise<boolean>}
 */
let onClosedYear = (/** @type {any} */ _problem) => Promise.resolve(false);
/** @param {(problem: any) => Promise<boolean>} fn */
export function whenClosedYear(fn) {
  onClosedYear = fn;
}
/** The header a request confirms a question by (`commit_checks.HEADER` on the server). */
export const CONFIRM_HEADER = 'X-MoolaKata-Confirm';
/** The question a route outside the save asks, answered by that header (S2.8.2). */
export const FILED_GAINS = 'question.filed-gains-changed';

/** The requests sent and not yet answered. */
const sent = new Set();
/** The holds in place: a request asked for waits until none is. */
const holds = new Set();

/**
 * A hold for a session swap (a password change, S13.7.1; `api/tabs.js`): every request asked
 * for from now waits until `resume`, so none goes with the ended session; `drained` settles
 * once those already sent are answered.
 */
export function hold() {
  /** @type {() => void} */
  let open = () => {};
  const gate = new Promise((r) => (open = () => r(undefined)));
  holds.add(gate);
  return {
    drained: Promise.allSettled([...sent]).then(() => {}),
    resume: () => {
      holds.delete(gate);
      open();
    },
  };
}

/**
 * `opts.swap`: the request a hold is for, sent through it. `opts.blob`: its answer as a Blob.
 * @param {string} method
 * @param {string} path
 * @param {{ body?: any, version?: number, params?: Record<string, any>, idempotent?: boolean | string,
 *   form?: FormData | Blob, confirmed?: boolean, swap?: boolean, blob?: boolean }} [opts]
 */
export async function call(method, path, opts = {}) {
  while (!opts.swap && holds.size) await Promise.all(holds);
  const p = send(method, path, opts);
  sent.add(p);
  return p.finally(() => sent.delete(p));
}

/**
 * @param {string} method
 * @param {string} path
 * `ownQuestions`: the caller asks the questions a refusal lists and answers them in its body (the
 * save, S13.8.11.5), so none is asked here.
 * @param {{ body?: any, version?: number, params?: Record<string, any>, idempotent?: boolean | string,
 *   form?: FormData | Blob, confirmed?: boolean, blob?: boolean, ownQuestions?: boolean }} opts
 */
async function send(method, path, opts) {
  // A placeholder base: only the path and query are sent, so this works without an origin.
  const url = new URL('/ui/api' + path, 'https://moolakata.invalid');
  for (const [k, v] of Object.entries(opts.params || {})) {
    if (Array.isArray(v)) v.forEach((x) => url.searchParams.append(k, String(x)));
    else if (v !== undefined && v !== null && v !== '') url.searchParams.set(k, String(v));
  }
  /** @type {Record<string, string>} */
  const headers = { Accept: 'application/json' };
  let body;
  if (opts.form) body = opts.form;
  else if (opts.body !== undefined) {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(opts.body);
  }
  if (linked && method === 'GET' && !OWN.test(path)) {
    const inner = url.pathname.slice('/ui/api'.length) + url.search;
    url.pathname = `/ui/api/linked/${linked}/doc`;
    url.search = '?' + new URLSearchParams({ path: inner });
  }
  if (opts.version !== undefined) headers['If-Match'] = `"${opts.version}"`;
  if (opts.confirmed) headers[CONFIRM_HEADER] = FILED_GAINS;
  if (opts.idempotent) {
    // A key of the caller's (a draft's retry keeps its own, S13.8.8), or a new one.
    headers['Idempotency-Key'] = typeof opts.idempotent === 'string'
      ? opts.idempotent
      : crypto.randomUUID();
  }
  const r = await fetch(url.pathname + url.search, {
    method,
    headers,
    body,
    credentials: 'same-origin',
  });
  if (r.status === 204 || r.status === 201 && r.headers.get('content-length') === '0') {
    return null;
  }
  if (opts.blob && r.ok) return r.blob();
  const text = await r.text();
  const data = text ? parseJson(text) : null;
  if (!r.ok) {
    const err = new ApiError(r.status, data);
    if (r.status === 401 && !path.startsWith('/session')) onSignedOut(err.code);
    // A filed year moved: asked once, and sent again confirmed if the person says so.
    if (
      r.status === 409 && err.code === 'confirmation-needed' && !opts.confirmed &&
      !opts.ownQuestions &&
      (data?.confirm || []).some((/** @type {any} */ q) => q.code === FILED_GAINS)
    ) {
      // Sent again as part of this request: a hold's drain waits for both.
      if (await onClosedYear(data)) return send(method, path, { ...opts, confirmed: true });
    }
    throw err;
  }
  return data;
}

export const api = {
  /** @param {string} path @param {Record<string, any>} [params] */
  get: (path, params) => call('GET', path, { params }),
  /** @param {string} path a file's, its answer a Blob */
  blob: (path) => call('GET', path, { blob: true }),
  /** @param {string} path @param {any} [body] @param {{ idempotent?: boolean | string, version?: number, params?: Record<string, any>, swap?: boolean, ownQuestions?: boolean }} [o] */
  post: (path, body, o = {}) => call('POST', path, { body, ...o }),
  /** @param {string} path @param {any} body @param {number} [version] @param {Record<string, any>} [params] */
  put: (path, body, version, params) => call('PUT', path, { body, version, params }),
  /** @param {string} path @param {any} body @param {number} [version] @param {Record<string, any>} [params] */
  patch: (path, body, version, params) => call('PATCH', path, { body, version, params }),
  /** @param {string} path @param {number} [version] @param {Record<string, any>} [params] @param {any} [body] */
  del: (path, version, params, body) => call('DELETE', path, { version, params, body }),
  /** @param {string} path @param {File} file */
  upload: (path, file) => {
    const form = new FormData();
    form.append('file', file);
    return call('POST', path, { form });
  },
};
