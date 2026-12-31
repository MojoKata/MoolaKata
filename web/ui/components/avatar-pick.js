// An avatar picked from a file, a user's (S12.2.16) or the household's (S16.1): made small in
// the browser, a 128-pixel square cut from the middle as WebP, well inside the size the server
// takes for either.

import * as msg from '../kit/words.js';
/** What a file that isn't an image the browser reads is refused with. */
export const NOT_AN_IMAGE = msg.text('avatar-not-image');

/**
 * The file as a 128-pixel square WebP data URL; rejected when it isn't an image.
 * @param {File} file
 * @returns {Promise<string>}
 */
export function squareAvatar(file) {
  return new Promise((ok, fail) => {
    const url = URL.createObjectURL(file);
    const img = new Image();
    img.onload = () => {
      URL.revokeObjectURL(url);
      const c = document.createElement('canvas');
      c.width = c.height = 128;
      const side = Math.min(img.width, img.height);
      c.getContext('2d')?.drawImage(
        img,
        (img.width - side) / 2,
        (img.height - side) / 2,
        side,
        side,
        0,
        0,
        128,
        128,
      );
      ok(c.toDataURL('image/webp', 0.85));
    };
    img.onerror = () => {
      URL.revokeObjectURL(url);
      fail(new Error(NOT_AN_IMAGE));
    };
    img.src = url;
  });
}
