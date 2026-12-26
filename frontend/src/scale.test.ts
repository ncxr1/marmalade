// SPDX-License-Identifier: AGPL-3.0-or-later
import { describe, expect, it } from "vitest";

import { foldSeries, isTime, spaced, ticks } from "./scale";

describe("ticks", () => {
  it("covers the values with round numbers", () => {
    expect(ticks(0, 7250)).toEqual([0, 2000, 4000, 6000, 8000]);
    expect(ticks(-8, 14)).toEqual([-10, 0, 10, 20]);
  });

  it("still gives an axis when every value is the same", () => {
    expect(ticks(0, 0)).toEqual([0, 1]);
    expect(ticks(5, 5)[0]).toBe(0);
  });
});

describe("spaced", () => {
  it("names the newest point and leaves room between labels", () => {
    expect(spaced(12, 600, 40)).toHaveLength(12);
    expect(spaced(13, 200, 50)).toEqual([0, 4, 8, 12]);
  });
});

describe("isTime", () => {
  it("tells dates from names", () => {
    expect(isTime(["2026-01", "2026-02"]) && isTime(["Jan", "Feb"]) && isTime(["Q1 2025", "Q2 2025"])).toBe(true);
    expect(isTime(["Housing", "Dining"]) || isTime(["VTI", "401k"])).toBe(false);
  });
});

describe("foldSeries", () => {
  it("adds the smallest together past eight", () => {
    const many = Array.from({ length: 10 }, (_, i) => ({ name: `s${i}`, values: [i, i] }));
    const folded = foldSeries(many);
    expect(folded).toHaveLength(8);
    expect(folded.at(-1)).toEqual({ name: "Other", values: [0 + 1 + 2, 0 + 1 + 2] });
  });
});
