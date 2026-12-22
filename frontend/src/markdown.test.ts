// SPDX-License-Identifier: AGPL-3.0-or-later
import { describe, expect, it } from "vitest";

import { parseBlocks } from "./markdown";

describe("parseBlocks", () => {
  it("reads headings, paragraphs and numbered lists", () => {
    const blocks = parseBlocks("### Ingredients:\n\n1. **Flour**: 2 cups\n2. **Sugar**: 1 cup\n\nBake it.");
    expect(blocks.map((b) => b.kind)).toEqual(["heading", "list", "paragraph"]);
    expect(blocks[1]).toEqual({
      kind: "list",
      ordered: true,
      items: ["**Flour**: 2 cups", "**Sugar**: 1 cup"],
    });
  });

  it("keeps a list together across blank lines", () => {
    const blocks = parseBlocks("- one\n\n- two");
    expect(blocks).toEqual([{ kind: "list", ordered: false, items: ["one", "two"] }]);
  });

  it("handles a code block that has not closed yet while streaming", () => {
    expect(parseBlocks("```\nprint(1)")).toEqual([{ kind: "code", text: "print(1)" }]);
  });
});
