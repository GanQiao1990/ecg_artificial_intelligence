const assert = require('node:assert/strict');
const { computeDisplayScale } = require('../static/ecg_display.js');

const clean = [];
for (let i = 0; i < 6000; i++) {
  const phase = (i % 417) / 417;
  clean.push(1.2 * Math.exp(-Math.pow((phase - 0.32) / 0.014, 2) * 12));
}

const cleanScale = computeDisplayScale(clean, 170, 10, 4);
assert.equal(cleanScale.effectiveGain, 10);
assert.equal(cleanScale.clipped, false);

const withSpike = clean.slice();
for (let i = 2500; i < 2510; i++) withSpike[i] += 5.0;
const spikeScale = computeDisplayScale(withSpike, 170, 10, 4);
assert.equal(spikeScale.effectiveGain, cleanScale.effectiveGain);
assert.equal(spikeScale.clipped, true);
assert.ok(Math.abs(spikeScale.center - cleanScale.center) < 0.05);

const trulyWide = Array.from({ length: 6000 }, (_, i) => ((i % 100) < 10 ? 5.0 : 0.0));
const wideScale = computeDisplayScale(trulyWide, 170, 10, 4);
assert.ok(wideScale.effectiveGain < 10);
assert.equal(wideScale.clipped, false);

assert.equal(computeDisplayScale([], 170, 10, 4).clipped, false);
assert.equal(computeDisplayScale([1, Number.NaN, 2], 170, 10, 4).clipped, false);
console.log('ecg display scaling: 4 checks passed');
