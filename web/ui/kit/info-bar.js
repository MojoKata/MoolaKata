// The info bar (requirements S12.15.4): a message under a dialog's title or a form's heading,
// above its fields, announced to screen readers. Its text scrolls past 3 lines; ✕ at its top right closes
// it; Copy, below the ✕, copies the text, shown once the text takes two lines (room for it
// beside the ✕). `kind` names what it says: an error, drawn reddish; a warning and a question
// are its later uses.
import { useLayoutEffect, useRef, useState } from 'preact/hooks';
import { html } from './html.js';
import { Icon } from './icon.js';
import { toast } from './toast.js';

/**
 * The lines an element's text takes, by its line height.
 * @param {HTMLElement} el
 */
export function linesOf(el) {
  const line = parseFloat(getComputedStyle(el).lineHeight);
  return line > 0 ? Math.round(el.scrollHeight / line) : 1;
}

/**
 * @param {{ kind?: 'error', close: () => void, children: any }} p
 */
export function InfoBar({ kind = 'error', close, children }) {
  const text = useRef(/** @type {HTMLDivElement | null} */ (null));
  const [lines, setLines] = useState(1);
  // Measured after each draw and whenever its width changes (the dialog's, the window's).
  useLayoutEffect(() => {
    const el = /** @type {HTMLDivElement} */ (text.current);
    const measure = () => setLines(linesOf(el));
    measure();
    const seen = new ResizeObserver(measure);
    seen.observe(el);
    return () => seen.disconnect();
  });
  const copy = () => {
    const words = text.current?.innerText || '';
    navigator.clipboard?.writeText(words).then(() => toast('Copied'), () => {});
  };
  return html`
    <div class=${'info-bar ' + kind} role="alert">
      <${Icon} name="error" />
      <div class="info-text" ref=${text}>${children}</div>
      <div class="info-tools">
        <button type="button" class="icon-btn info-x" aria-label="Close the message"
          onClick=${close}><${Icon} name="x" /></button>
        ${lines >= 2
          ? html`
            <button type="button" class="icon-btn info-copy" aria-label="Copy the message"
              data-tip="Copy the message" onClick=${copy}><${Icon} name="copy" /></button>
          `
          : null}
      </div>
    </div>
  `;
}
