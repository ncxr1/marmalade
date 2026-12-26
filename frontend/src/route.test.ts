// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, test } from "vitest";

import { parseRoute, routeHash } from "./route";

test("every page keeps its address", () => {
  for (const route of [
    { page: "chat", id: null },
    { page: "chat", id: "a1" },
    { page: "project", id: "b2" },
    { page: "money" },
    { page: "portfolio" },
  ] as const) {
    expect(parseRoute(routeHash(route))).toEqual(route);
  }
});

test("an address that isn't one opens a new chat", () => {
  expect(parseRoute("#/project")).toEqual({ page: "chat", id: null });
  expect(parseRoute("#/nothing/here")).toEqual({ page: "chat", id: null });
});
