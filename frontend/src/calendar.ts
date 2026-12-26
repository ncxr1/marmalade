// SPDX-License-Identifier: AGPL-3.0-or-later
import { isoDay } from "./format";

const parts = (iso: string) => iso.split("-").map(Number);

/** The day that many days or months away. A month too short for the day gives its last one. */
export function shift(iso: string, by: { days?: number; months?: number }): string {
  const [year, month, day] = parts(iso);
  const first = new Date(year, month - 1 + (by.months ?? 0), 1);
  const length = new Date(first.getFullYear(), first.getMonth() + 1, 0).getDate();
  return isoDay(new Date(first.getFullYear(), first.getMonth(), Math.min(day, length) + (by.days ?? 0)));
}

/** The six weeks, Sunday first, that show the month of this day. */
export function weeksOf(iso: string): string[] {
  const [year, month] = parts(iso);
  const before = new Date(year, month - 1, 1).getDay();
  return Array.from({ length: 42 }, (_, n) => isoDay(new Date(year, month - 1, 1 - before + n)));
}
