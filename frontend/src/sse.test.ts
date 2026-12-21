// SPDX-License-Identifier: AGPL-3.0-or-later
import { describe, expect, it } from "vitest";

import { parseSSE } from "./sse";

describe("parseSSE", () => {
  it("reads complete events", () => {
    const text = 'event: delta\ndata: {"content":"Hi"}\n\nevent: done\ndata: {"message_id":3}\n\n';
    expect(parseSSE(text)).toEqual({
      events: [
        { event: "delta", data: { content: "Hi" } },
        { event: "done", data: { message_id: 3 } },
      ],
      rest: "",
    });
  });

  it("keeps an unfinished event for the next chunk", () => {
    const first = parseSSE('event: delta\ndata: {"content":"Hi"}\n\nevent: delta\ndata: {"con');
    expect(first.events).toHaveLength(1);

    const second = parseSSE(first.rest + 'tent":"!"}\n\n');
    expect(second).toEqual({ events: [{ event: "delta", data: { content: "!" } }], rest: "" });
  });

  it("handles Windows line endings", () => {
    expect(parseSSE('event: done\r\ndata: {}\r\n\r\n').events).toEqual([{ event: "done", data: {} }]);
  });
});
