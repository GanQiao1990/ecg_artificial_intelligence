/* Robust ECG display scaling shared by the browser and regression tests. */
(function (root, factory) {
  const api = factory();
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  root.ECGDisplay = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  function computeDisplayScale(values, canvasHeight, gain, pxPerMm) {
    const clean = (Array.isArray(values) ? values : []).filter(Number.isFinite);
    const fallbackGain = Number(gain) > 0 ? Number(gain) : 10;
    if (clean.length < 2 || !(Number(canvasHeight) > 0)) {
      return {
        center: 0,
        effectiveGain: fallbackGain,
        displayMin: -1,
        displayMax: 1,
        clipped: false,
      };
    }

    const sorted = clean.slice().sort((a, b) => a - b);
    const n = sorted.length;
    const quantile = (q) => sorted[Math.max(0, Math.min(n - 1, Math.floor((n - 1) * q)))];
    const robustMin = quantile(0.005);
    const robustMax = quantile(0.995);
    const center = quantile(0.5);
    const robustHalf = Math.max(Math.abs(robustMax - center), Math.abs(center - robustMin), 0.025);
    const targetPx = Number(canvasHeight) * 0.82;
    const px = Number(pxPerMm) > 0 ? Number(pxPerMm) : 4;
    let effectiveGain = fallbackGain;
    if (robustHalf * effectiveGain * px > targetPx / 2) {
      effectiveGain = (targetPx / 2) / (robustHalf * px);
    }
    const halfRange = targetPx / (2 * effectiveGain * px);
    const displayMin = center - halfRange;
    const displayMax = center + halfRange;
    return {
      center,
      effectiveGain,
      displayMin,
      displayMax,
      clipped: sorted[0] < displayMin - 1e-9 || sorted[n - 1] > displayMax + 1e-9,
    };
  }

  return { computeDisplayScale };
});
