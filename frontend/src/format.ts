// SPDX-License-Identifier: AGPL-3.0-or-later
import type { Cell, FactUnit, Unit } from "./api";

export const HIDDEN = "••••";

export function money(value: number, currency = "USD", digits = 2): string {
  const rounded = Math.abs(value) < 0.5 / 10 ** digits ? 0 : value;
  const options = { minimumFractionDigits: digits, maximumFractionDigits: digits };
  try {
    return new Intl.NumberFormat("en-US", { style: "currency", currency, ...options }).format(rounded);
  } catch {
    return `${rounded.toLocaleString("en-US", options)} ${currency}`; // not a real currency code
  }
}

/** Money with its sign always written, for changes. */
export const change = (value: number, currency = "USD", digits = 2) =>
  `${value > 0 ? "+" : ""}${money(value, currency, digits)}`;

/** 0.1234 as 12.3% */
export function percent(rate: number, digits = 1, signed = false): string {
  const text = (rate * 100).toFixed(digits);
  const zero = Number(text) === 0;
  return `${signed && !zero && rate > 0 ? "+" : ""}${zero ? (0).toFixed(digits) : text}%`;
}

/** An amount as someone types it, "$1,234.50" included. Null if it isn't one. */
export function amountFrom(text: string): number | null {
  const plain = text.replace(/[$,\s]/g, "");
  return /^-?(\d+\.?\d*|\.\d+)$/.test(plain) ? Number(plain) : null;
}

/** The day on this computer's own calendar, as 2026-12-31. */
export const isoDay = (when: Date) =>
  `${when.getFullYear()}-${String(when.getMonth() + 1).padStart(2, "0")}-${String(when.getDate()).padStart(2, "0")}`;

const compact = new Intl.NumberFormat("en-US", {
  notation: "compact",
  maximumFractionDigits: 1,
});

const big = new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 2 });

/** A short number for an axis: $1.2K, 40%. `most` is the largest on that axis. */
export function axis(value: number, unit: Unit, most: number, currency = "USD"): string {
  if (unit === "percent") return `${+value.toFixed(2)}%`;
  const short = most >= 10000 ? compact.format(value) : value.toLocaleString("en-US");
  if (unit !== "money") return short;
  const symbol = money(0, currency, 0).replace(/[\d\s]/g, "");
  return value < 0 ? `-${symbol}${short.slice(1)}` : `${symbol}${short}`;
}

export function cell(value: Cell, unit: Unit, currency = "USD"): string {
  if (value === null || value === "") return "";
  if (typeof value === "string") return value;
  if (unit === "money") return money(value, currency);
  if (unit === "percent") return `${value.toFixed(1)}%`;
  if (unit === "big") {
    return Math.abs(value) >= 10000 ? compact.format(value) : value.toLocaleString("en-US", { maximumFractionDigits: 2 });
  }
  return value.toLocaleString("en-US", { maximumFractionDigits: 4 });
}

const day = (iso: string) => new Date(iso.length === 7 ? `${iso}-01T12:00` : `${iso.slice(0, 10)}T12:00`);

export const shortDate = (iso: string) =>
  day(iso).toLocaleDateString("en-US", { month: "short", day: "numeric" });
export const longDate = (iso: string) =>
  day(iso).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
export const monthName = (iso: string, style: "short" | "long" = "short") =>
  day(iso).toLocaleDateString("en-US", { month: style, year: "numeric" });

/** A label from a query: dates and months are written out, anything else stays. */
export function label(text: string): string {
  if (/^\d{4}-\d{2}$/.test(text)) return monthName(text);
  if (/^\d{4}-\d{2}-\d{2}$/.test(text)) return longDate(text);
  return text;
}

export const sentence = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

export const daysSince = (iso: string, now = Date.now()) => Math.floor((now - day(iso).getTime()) / 86_400_000);

export function ago(iso: string, now = Date.now()): string {
  const minutes = Math.round((now - new Date(iso).getTime()) / 60000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  const days = Math.round(hours / 24);
  return days === 1 ? "yesterday" : `${days} days ago`;
}

export function fileSize(bytes: number): string {
  if (bytes < 1000) return `${bytes} bytes`;
  if (bytes < 1_000_000) return `${Math.round(bytes / 1000)} KB`;
  return `${(bytes / 1_000_000).toFixed(1)} MB`;
}
export const gigabytes = (mebibytes: number) => `${(mebibytes / 1024).toFixed(1)} GB`;
export const tokens = (count: number) =>
  count >= 1024 * 1024
    ? `${Math.round(count / 1024 / 1024)}M`
    : count >= 1024
      ? `${Math.round(count / 1024)}K`
      : String(count);

export function toCsv(columns: string[], rows: Cell[][]): string {
  const quote = (value: Cell) => {
    let text = String(value ?? "");
    // A spreadsheet would run a text that starts like a formula.
    if (typeof value === "string" && /^[=+\-@\t]/.test(text)) text = `'${text}`;
    return /[",\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
  };
  return [columns, ...rows].map((row) => row.map(quote).join(",")).join("\r\n");
}

export function download(name: string, text: string) {
  const url = URL.createObjectURL(new Blob([text], { type: "text/csv" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = `${name.replace(/[^\w -]+/g, "").trim() || "table"}.csv`;
  link.click();
  URL.revokeObjectURL(url);
}

export const MISSING = "–";

/** Who a web address belongs to: "https://www.bankofcanada.ca/rates" is bankofcanada.ca. */
export function siteOf(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}

/** A fact about a holding, such as its size or its yearly fee. */
export function fact(value: number | string, unit: FactUnit, currency = "USD"): string {
  if (typeof value === "string") return unit === "date" ? longDate(value) : value;
  if (unit === "percent") return `${value.toFixed(2)}%`;
  if (unit === "price") return money(value, currency, Math.abs(value) < 1 ? 4 : 2);
  const short = Math.abs(value) >= 1e6 ? big.format(value) : value.toLocaleString("en-US", { maximumFractionDigits: 2 });
  return unit === "money" ? `${money(0, currency, 0).replace(/[\d\s]/g, "")}${short}` : short;
}
