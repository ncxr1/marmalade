// SPDX-License-Identifier: AGPL-3.0-or-later
export interface SSEEvent {
  event: string;
  data: unknown;
}

/** Split a chunk of server-sent events into complete events, and the unfinished rest. */
export function parseSSE(buffer: string): { events: SSEEvent[]; rest: string } {
  const blocks = buffer.replace(/\r\n/g, "\n").split("\n\n");
  const rest = blocks.pop() ?? "";
  const events: SSEEvent[] = [];
  for (const block of blocks) {
    let event = "message";
    const dataLines: string[] = [];
    for (const line of block.split("\n")) {
      if (line.startsWith("event:")) event = line.slice(6).trim();
      else if (line.startsWith("data:")) dataLines.push(line.slice(5).trim());
    }
    if (dataLines.length > 0) events.push({ event, data: JSON.parse(dataLines.join("\n")) });
  }
  return { events, rest };
}
