// SPDX-License-Identifier: AGPL-3.0-or-later
import { describe, expect, it } from "vitest";

import { closeBold, parseBlocks, renderInline } from "./markdown";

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

  it("reads tables, quotes and rules", () => {
    const blocks = parseBlocks("| Kind | Cost |\n|---|---:|\n| Rent | $5 |\n\n> Careful\n> now\n\n---");
    expect(blocks).toEqual([
      { kind: "table", head: ["Kind", "Cost"], right: [false, true], rows: [["Rent", "$5"]] },
      { kind: "quote", text: "Careful\nnow" },
      { kind: "rule" },
    ]);
  });
});

describe("closeBold", () => {
  it("never shows the stars of bold text that is still arriving", () => {
    expect(closeBold("It is **very imp")).toBe("It is **very imp**");
    expect(closeBold("It is **")).toBe("It is ");
    expect(closeBold("It is **done** now")).toBe("It is **done** now");
  });
});

describe("renderInline", () => {
  const links = (text: string) => renderInline(text).filter((part) => typeof part === "object").map((part) => (part as { props: { href?: string } }).props.href);

  it("keeps an address with brackets in it whole", () => {
    expect(links("See [Beta](https://en.wikipedia.org/wiki/Beta_(finance)) and [more](https://example.com).")).toEqual([
      "https://en.wikipedia.org/wiki/Beta_(finance)",
      "https://example.com",
    ]);
  });

  it("only links to web pages", () => {
    expect(links("[no](javascript:alert(1)) [no](file:///etc/passwd)")).toEqual([]);
  });
});
