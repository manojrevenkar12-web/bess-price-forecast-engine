export const eur = (x: number | null | undefined) =>
  x == null ? "n/a" : `${Math.round(x) < 0 ? "−" : ""}€${Math.abs(Math.round(x)).toLocaleString("en-GB")}`;

/** Readable axis ticks between lo and hi (about n of them). */
export function niceTicks(lo: number, hi: number, n = 5): number[] {
  const span = hi - lo || 1;
  const raw = span / n;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => span / s <= n) ?? raw;
  const out: number[] = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(Math.round(v * 100) / 100);
  return out;
}

/** Spread label positions so no two are closer than ``gap`` (keeps their order). */
export function spread(ys: number[], gap: number): number[] {
  const order = ys.map((y, i) => [y, i] as const).sort((a, b) => a[0] - b[0]);
  const out = new Array<number>(ys.length);
  let last = -Infinity;
  for (const [y, i] of order) {
    const v = Math.max(y, last + gap);
    out[i] = v;
    last = v;
  }
  return out;
}
export const pct = (x: number | null | undefined, digits = 0) => (x == null ? "n/a" : `${(100 * x).toFixed(digits)}%`);
export const num = (x: number | null | undefined, digits = 1) => (x == null ? "n/a" : x.toFixed(digits));
export const perYear = (daily: number | null | undefined) => (daily == null ? null : daily * 365);
