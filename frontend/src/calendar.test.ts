// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, test } from "vitest";

import { shift, weeksOf } from "./calendar";

test("moving by days and months", () => {
  expect(shift("2026-12-31", { days: 1 })).toBe("2027-01-01");
  expect(shift("2027-01-31", { months: 1 })).toBe("2027-02-28");
  expect(shift("2027-01-15", { months: -1 })).toBe("2026-12-15");
});

test("a month is shown as six whole weeks from a Sunday", () => {
  const days = weeksOf("2027-01-20");
  expect(days).toHaveLength(42);
  expect([days[0], days[5], days[35], days[41]]).toEqual(["2026-12-27", "2027-01-01", "2027-01-31", "2027-02-06"]);
});
