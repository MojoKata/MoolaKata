# S17.4. Charts

4. **Charts: Apache ECharts** (R1.14), the one library that draws every chart in S5–S7 (line
   and area with range zoom, donut, treemap, Sankey, candlesticks, stacked bars, the Monte Carlo
   fan, markers) with no chart code of our own. Its constraints come from S17.3. It is vendored
   whole, its full ES module build, with no bundler (a hand-picked build needs one), at the
   version the vendor manifest pins (S17.3.1), and the import map points at it. It loads by a
   native `import()` only when a chart first draws, through the small wrapper in
   `web/ui/charts/` (its theme built from `tokens.css` in both themes, its series drawn in the
   palette's colours by key (S12.8.1), a table view a screen reader can read, number
   formatting), so sign-in and the first screen's size budget (S17.3.4) are unaffected. It draws with its SVG renderer, which suits theming and print, and works
   under `script-src 'self'` and `style-src 'self'`: no `eval` and no injected `<style>`, its
   inline styles set only through the DOM, which `style-src` allows. The libraries turned down
   are in [rejected ideas](rejected-ideas.md).

   The mockup draws its charts with small hand-written SVG functions, so it stays one small
   file.
