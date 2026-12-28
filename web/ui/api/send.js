// A file sent as a request's whole body, written by the server as it arrives: a release's
// bundle (requirements S11.10.2.2, S13.7.6). Apart from the client, so no screen but the one
// that sends one loads it (S17.3.4).
import { call } from './client.js';

/** @param {string} path @param {Blob} file */
export const send = (path, file) =>
  call('POST', path, { form: new Blob([file], { type: 'application/octet-stream' }) });
