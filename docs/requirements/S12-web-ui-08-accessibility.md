# S12.8. Accessibility

8. **Accessibility**: everything works by keyboard, every control is labelled, contrast
   meets WCAG AA, and `prefers-reduced-motion` turns transitions off. Dark theme first, with
   light and system. **Desktop browsers only**: phone layouts are not built or tested, since
   phones will get a separate PWA with a narrower, focused set of features ([F#571](https://github.com/MojoKata/MoolaKata/issues/571)). English only,
   no i18n layer. Charts have a **table view** toggle (a screen reader reads the numbers) and
   honour `prefers-reduced-motion`.
   1. **The palette**: twelve colours, each by its key, `c1` to `c12` in order (red, orange,
      yellow, olive, green, teal, cyan, blue, periwinkle, violet, purple and magenta). Every
      colour a person picks or a series is drawn in comes from it: a chart's series (S17.4), a
      tag (S2.6.1.5), the household's avatar (S16.1.1) and a linked household's window
      (S12.10.3.2). One series stands apart: real estate in an allocation (S5.2.4) is drawn in
      the theme's muted neutral, the grey of secondary text.
      1. **Each theme sets every key**: its colour, and the colour of text on it, which reads
         at 4.5:1 or better. Every theme has the same keys. Dark and light set each key alike:
         c6 and c7 are brighter than the rest and take dark text, the others white.
      2. **A colour is kept as its key**, never as the colour itself, so a theme can change a
         key's shade without anything kept changing. A colour chosen here that is not one of the
         palette's keys is refused at its field.
      3. **A key is an index**: `c1` is the first colour and `cN` the Nth. A key past this
         server's palette, sent by a linked server on a newer release, is taken as the
         ((k − 1) mod N) + 1th colour, the same arithmetic as a new tag's colour in turn
         (S2.6.1.5.1), so it is never refused and always has a colour and a text colour here.
      4. **A colour from a linked server never stops the link.** One sent as its value by an
         older release (`#rrggbb`) is taken as the key nearest its hue; a grey, or anything
         that is neither a key nor such a colour, as green (`c5`).
