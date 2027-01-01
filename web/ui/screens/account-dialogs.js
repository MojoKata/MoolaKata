// The dialogs an account's tabs open (requirements S12.2.2), each loaded by import() at the
// account page's first quiet moment, or at once when opened sooner (S17.3.4): the page names
// them, so they load ahead though the tabs that open them load on first use.
import { later } from '../app/later.js';

export const DocumentDialog = later(() => import('../components/document.js'), 'DocumentDialog');
export const UploadDialog = later(() => import('../components/upload-dialog.js'), 'UploadDialog');
export const ShareDialog = later(() => import('../components/share.js'), 'ShareDialog');
export const TransactionDialog = later(
  () => import('./transaction-dialog.js'),
  'TransactionDialog',
);
export const ImportDialog = later(() => import('./import.js'), 'ImportDialog');
export const TradeDialog = later(() => import('./trade-dialog.js'), 'TradeDialog');
