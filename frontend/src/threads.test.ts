// SPDX-License-Identifier: AGPL-3.0-or-later
import { describe, expect, it } from "vitest";

import type { ReplyEvent } from "./api";
import { parseRoute, routeHash } from "./route";
import { bucket } from "./Sidebar";
import { applyEvent } from "./threads";
import type { Reply } from "./threads";

const EMPTY: Reply = { content: "", reasoning: "", steps: [], figures: null, status: "" };
const play = (events: ReplyEvent[]) => events.reduce(applyEvent, EMPTY);
const delta = (content: string, reasoning = ""): ReplyEvent => ({ event: "delta", data: { content, reasoning } });

describe("applyEvent", () => {
  it("adds text up and clears the status once words arrive", () => {
    const loading = play([{ event: "status", data: { text: "Loading the model…" } }]);
    expect(loading.status).toBe("Loading the model…");
    const reply = applyEvent(applyEvent(loading, delta("Hel")), delta("lo"));
    expect([reply.content, reply.status]).toEqual(["Hello", ""]);
  });

  it("replaces a running step with its result", () => {
    const step = { id: "1", name: "query_data", label: "Looking up your data" };
    const reply = play([
      { event: "step", data: step },
      { event: "step", data: { ...step, ok: true, result: "1 row" } },
    ] as ReplyEvent[]);
    expect(reply.steps).toHaveLength(1);
    expect(reply.steps[0].ok).toBe(true);
  });

  it("moves what was said before a lookup to the thoughts", () => {
    const reply = play([delta("Let me check."), { event: "aside", data: { content: "Let me check." } }]);
    expect(reply.content).toBe("");
    expect(reply.reasoning).toContain("Let me check.");
  });
});

describe("addresses", () => {
  it("reads and writes every page", () => {
    for (const hash of ["#/", "#/chat/abc", "#/money", "#/portfolio"]) expect(routeHash(parseRoute(hash))).toBe(hash);
    expect(parseRoute("")).toEqual({ page: "chat", id: null });
    expect(parseRoute("#/nonsense")).toEqual({ page: "chat", id: null });
  });
});

describe("bucket", () => {
  it("groups chats by the calendar day", () => {
    const now = new Date(2026, 11, 24, 0, 30);
    expect(bucket(new Date(2026, 11, 24, 0, 5).toISOString(), now)).toBe("Today");
    expect(bucket(new Date(2026, 11, 23, 23, 50).toISOString(), now)).toBe("Yesterday");
    expect(bucket(new Date(2026, 9, 1).toISOString(), now)).toBe("Older");
  });
});
