/// <reference lib="deno.ns" />
// The allocation donut (requirements S5.2.4): a slice's tooltip names its class, its value and
// its share; a class it doesn't name goes as Other.
import { equal } from '../kit/tests/assert.js';
import { AllocationChart } from '../charts/chart.js';

const t = (/** @type {string} */ _name) => '';

Deno.test("a slice's tooltip names its class, value and share", () => {
  const p = /** @type {any} */ (AllocationChart({
    label: 'Allocation',
    slices: [
      { assetClass: 'usStocks', value: '6000', weight: '60' },
      { assetClass: 'gold-coins', value: '4000', weight: '40' },
    ],
  })).props;
  equal(p.legend, [['US stocks 60%', '--c8'], ['Other 40%', '--c2']]);
  const o = p.option(t);
  const [us, other] = o.series[0].data;
  const tip = o.tooltip.formatter;
  // ECharts hands the formatter the slice's name and its data.
  equal(tip({ name: us.name, data: us }), 'US stocks: $6,000.00 · 60%');
  equal(tip({ name: other.name, data: other }), 'Other: $4,000.00 · 40%');
});

Deno.test('real estate is drawn in the neutral, not a palette key', () => {
  const p = /** @type {any} */ (AllocationChart({
    label: 'Allocation',
    slices: [{ assetClass: 'realEstate', value: '1000', weight: '100' }],
  })).props;
  equal(p.legend, [['Real estate 100%', '--fg-muted']]);
});
