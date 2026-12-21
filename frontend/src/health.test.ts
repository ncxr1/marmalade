// SPDX-License-Identifier: AGPL-3.0-or-later
import { describe, expect, it } from "vitest";

import { statusFromHealth } from "./health";

describe("statusFromHealth", () => {
  it("is connected when the backend says ok", () => {
    expect(statusFromHealth({ status: "ok" })).toBe("connected");
  });

  it("is unreachable for anything else", () => {
    expect(statusFromHealth({ status: "down" })).toBe("unreachable");
    expect(statusFromHealth(null)).toBe("unreachable");
    expect(statusFromHealth("ok")).toBe("unreachable");
  });
});
