// SPDX-License-Identifier: AGPL-3.0-or-later

/** Round numbers covering the values, for an axis. Always includes zero for bars. */
export function ticks(low: number, high: number, count = 4): number[] {
  if (low === high) {
    if (low === 0) return [0, 1];
    low = Math.min(0, low);
    high = Math.max(0, high);
  }
  const rough = (high - low) / count;
  const power = 10 ** Math.floor(Math.log10(rough));
  const step = [1, 2, 2.5, 5, 10].map((n) => n * power).find((n) => n >= rough) ?? 10 * power;
  const out: number[] = [];
  for (let n = Math.floor(low / step); n <= Math.ceil(high / step - 1e-9); n++) {
    out.push(+(n * step).toPrecision(12));
  }
  return out;
}

/** Which labels to print along the bottom so that they don't touch. */
export function spaced(count: number, room: number, each: number): number[] {
  const most = Math.max(1, Math.floor(room / each));
  const step = Math.max(1, Math.ceil(count / most));
  const out: number[] = [];
  for (let i = count - 1; i >= 0; i -= step) out.unshift(i); // the newest one is always named
  return out;
}

const TIME = /\d|^(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)/i;

/** Whether the labels are dates, months or years rather than names. */
export const isTime = (labels: string[]) => labels.every((label) => TIME.test(label));

/** At most 8 series: past that, the smallest are added together. */
export function foldSeries(
  series: { name: string; values: number[] }[],
  most = 8,
): { name: string; values: number[] }[] {
  if (series.length <= most) return series;
  const size = (s: { values: number[] }) => s.values.reduce((sum, v) => sum + Math.abs(v), 0);
  const kept = new Set([...series].sort((a, b) => size(b) - size(a)).slice(0, most - 1));
  const rest = series.filter((s) => !kept.has(s));
  return [
    ...series.filter((s) => kept.has(s)),
    { name: "Other", values: series[0].values.map((_, i) => rest.reduce((sum, s) => sum + (s.values[i] ?? 0), 0)) },
  ];
}
