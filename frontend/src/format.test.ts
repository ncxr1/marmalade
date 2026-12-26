// SPDX-License-Identifier: AGPL-3.0-or-later
import { describe, expect, it } from "vitest";

import { sortRows } from "./DataTable";
import { ago, amountFrom, axis, cell, change, fact, fileSize, isoDay, label, money, percent, siteOf, toCsv, tokens } from "./format";

describe("amounts", () => {
  it("writes money with its sign and never a negative zero", () => {
    expect(money(1234.5)).toBe("$1,234.50");
    expect(money(-12, "USD", 0)).toBe("-$12");
    expect(money(-0.001)).toBe("$0.00");
    expect(change(5)).toBe("+$5.00");
    expect(money(3, "not a currency")).toBe("3.00 not a currency");
  });

  it("writes rates as percentages", () => {
    expect(percent(0.1234)).toBe("12.3%");
    expect(percent(0.05, 0, true)).toBe("+5%");
    expect(percent(-0.0001, 1, true)).toBe("0.0%");
  });

  it("shortens large axis values", () => {
    expect(axis(25000, "money", 30000)).toBe("$25K");
    expect(axis(-500, "money", 2000)).toBe("-$500");
    expect(axis(10, "percent", 20)).toBe("10%");
  });

  it("leaves empty cells empty", () => {
    expect(cell(null, "money")).toBe("");
    expect(cell(0, "money")).toBe("$0.00");
  });
});

describe("typed amounts and days", () => {
  it("reads an amount however it is written", () => {
    expect(["$1,234.50", " 85 ", "-20", ".5"].map(amountFrom)).toEqual([1234.5, 85, -20, 0.5]);
    expect(["", "abc", "1.2.3", "$"].map(amountFrom)).toEqual([null, null, null, null]);
  });
  it("writes a day as it is on this calendar", () => {
    expect(isoDay(new Date(2027, 0, 5, 23, 30))).toBe("2027-01-05");
  });
});

describe("labels and times", () => {
  it("writes out months and dates and leaves the rest", () => {
    expect(label("2026-03")).toBe("Mar 2026");
    expect(label("2026-03-01")).toBe("Mar 1, 2026");
    expect(label("Dining")).toBe("Dining");
  });

  it("says how long ago something was", () => {
    const now = Date.parse("2026-12-24T12:00:00Z");
    expect(ago("2026-12-24T11:59:50Z", now)).toBe("just now");
    expect(ago("2026-12-24T09:00:00Z", now)).toBe("3 h ago");
    expect(ago("2026-12-23T10:00:00Z", now)).toBe("yesterday");
  });

  it("writes context sizes the way models do", () => {
    expect(tokens(16384)).toBe("16K");
    expect(tokens(1048576)).toBe("1M");
  });
});

describe("tables", () => {
  it("quotes CSV and keeps text from running as a formula", () => {
    expect(toCsv(["Name", "Amount"], [['Joe\'s, "The" Diner', -5], ["=1+1", null]])).toBe(
      'Name,Amount\r\n"Joe\'s, ""The"" Diner",-5\r\n\'=1+1,',
    );
  });

  it("sorts numbers as numbers and puts blanks last both ways", () => {
    const rows = [["a", 10], ["b", null], ["c", 9]];
    expect(sortRows(rows, 1, false).map((r) => r[0])).toEqual(["c", "a", "b"]);
    expect(sortRows(rows, 1, true).map((r) => r[0])).toEqual(["a", "c", "b"]);
  });
});

describe("facts about a holding", () => {
  it("writes each kind of figure the way people read it", () => {
    expect(fact(312400000000, "money")).toBe("$312.4B");
    expect(fact(24.518, "number")).toBe("24.52");
    expect(fact(2.9, "percent")).toBe("2.90%");
    expect(fact(0.0123, "price")).toBe("$0.0123");
    expect(fact(68.5, "price", "CAD")).toBe("CA$68.50");
    expect(fact("2027-02-11", "date")).toBe("Feb 11, 2027");
    expect(fact("Vanguard", "text")).toBe("Vanguard");
  });
});

it("names the site a link goes to", () => {
  expect(siteOf("https://www.bankofcanada.ca/rates/")).toBe("bankofcanada.ca");
  expect(siteOf("not a link")).toBe("not a link");
});

it("writes how large a file is", () => {
  expect([512, 48_200, 3_460_000].map(fileSize)).toEqual(["512 bytes", "48 KB", "3.5 MB"]);
});
