// A document's kinds (requirements S9.9), in the order they are offered, by what they are
// called: kept apart so a screen that only names them (the linked window's Documents) loads
// nothing else of the documents' code.

export const KINDS = /** @type {[string, string][]} */ ([
  ['receipt', 'Receipt'],
  ['statement', 'Statement'],
  ['contract', 'Contract'],
  ['correspondence', 'Correspondence'],
  ['appraisal', 'Appraisal'],
  ['certificate', 'Certificate'],
  ['photo', 'Photo'],
  ['tax-form', 'Tax form'],
  ['other', 'Other'],
]);

/** A kind as a document names it. @param {string} k */
export const kindName = (k) => KINDS.find(([x]) => x === k)?.[1] || 'Other';
