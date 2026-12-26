// SPDX-License-Identifier: AGPL-3.0-or-later
import type { ReactNode } from "react";

import { TableBox } from "./TableBox";

// A small markdown renderer for chat replies: headings, bold, italics, inline code,
// code blocks, quotes, tables, links, and bullet or numbered lists. It builds React elements, never HTML
// strings, and links only open web pages.

const INLINE = /(\*\*[^*\n]+\*\*|`[^`\n]+`|\[[^\]\n]+\]\(https?:\/\/(?:[^\s()]|\([^\s()]*\))+\)|\*[^*\s][^*\n]*\*)/g;
const LINK = /^\[([^\]]+)\]\((https?:\/\/\S+)\)$/;

export function renderInline(text: string): ReactNode[] {
  return text.split(INLINE).map((part, index) => {
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
      return <strong key={index}>{renderInline(part.slice(2, -2))}</strong>;
    }
    if (part.startsWith("`") && part.endsWith("`") && part.length > 2) {
      return <code key={index}>{part.slice(1, -1)}</code>;
    }
    const link = LINK.exec(part);
    if (link) {
      return (
        <a key={index} href={link[2]} target="_blank" rel="noreferrer">
          {link[1]}
        </a>
      );
    }
    if (part.startsWith("*") && part.endsWith("*") && part.length > 2) {
      return <em key={index}>{part.slice(1, -1)}</em>;
    }
    return part;
  });
}

interface Item {
  text: string;
  inside: Block[]; // what is indented under it
}

type Block =
  | { kind: "heading"; level: number; text: string }
  | { kind: "code"; text: string }
  | { kind: "table"; head: string[]; rows: string[][]; right: boolean[] }
  | { kind: "rule" }
  | { kind: "quote"; text: string }
  | { kind: "list"; ordered: boolean; start?: number; items: Item[] }
  | { kind: "paragraph"; text: string };

const HEADING = /^(#{1,4})\s+(.*)$/;
const BULLET = /^\s*[-*•]\s+(.*)$/;
const NUMBER = /^\s*\d+[.)]\s+(.*)$/;
const QUOTE = /^\s*>\s?(.*)$/;
const RULE = /^\s*(-{3,}|\*{3,}|_{3,})\s*$/;
const DIVIDER = /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/;

const cells = (line: string) =>
  line
    .trim()
    .replace(/^\||\|$/g, "")
    .split("|")
    .map((part) => part.trim());

const indent = (line: string) => line.length - line.trimStart().length;

/** The lines that belong to a list item because they are indented under it. */
function under(lines: string[], from: number, own: number): string[] {
  let end = from;
  for (let i = from; i < lines.length; i++) {
    if (lines[i].trim() === "") continue;
    if (indent(lines[i]) < own + 2 && !lines[i].startsWith("\t".repeat(own + 1))) break;
    end = i + 1;
  }
  const found = lines.slice(from, end);
  const least = Math.min(...found.filter((line) => line.trim()).map(indent));
  return found.map((line) => line.slice(least));
}

const startsTable = (lines: string[], index: number) =>
  lines[index].includes("|") && (lines[index + 1] ?? "").includes("-") && DIVIDER.test(lines[index + 1] ?? "");

export function parseBlocks(source: string): Block[] {
  const blocks: Block[] = [];
  const lines = source.replace(/\r\n/g, "\n").split("\n");
  let index = 0;
  while (index < lines.length) {
    const line = lines[index];
    if (line.trim() === "") {
      index++;
      continue;
    }
    if (line.trimStart().startsWith("```")) {
      const code: string[] = [];
      index++;
      while (index < lines.length && !lines[index].trimStart().startsWith("```")) {
        code.push(lines[index]);
        index++;
      }
      index++; // the closing fence, if it has arrived yet
      blocks.push({ kind: "code", text: code.join("\n") });
      continue;
    }
    if (startsTable(lines, index)) {
      const head = cells(line);
      const right = cells(lines[index + 1]).map((mark) => mark.endsWith(":"));
      const rows: string[][] = [];
      index += 2;
      while (index < lines.length && lines[index].includes("|")) {
        rows.push(head.map((_, i) => cells(lines[index])[i] ?? ""));
        index++;
      }
      blocks.push({ kind: "table", head, rows, right });
      continue;
    }
    if (RULE.test(line)) {
      blocks.push({ kind: "rule" });
      index++;
      continue;
    }
    if (QUOTE.test(line)) {
      const quote: string[] = [];
      for (; index < lines.length; index++) {
        const match = QUOTE.exec(lines[index]);
        if (!match) break;
        quote.push(match[1]);
      }
      blocks.push({ kind: "quote", text: quote.join("\n") });
      continue;
    }
    const heading = HEADING.exec(line);
    if (heading) {
      blocks.push({ kind: "heading", level: heading[1].length, text: heading[2] });
      index++;
      continue;
    }
    const first = BULLET.exec(line) ?? NUMBER.exec(line);
    if (first) {
      const ordered = NUMBER.test(line);
      const pattern = ordered ? NUMBER : BULLET;
      const start = ordered ? parseInt(line.trim(), 10) : 1;
      const items: Item[] = [];
      while (index < lines.length) {
        const match = pattern.exec(lines[index]);
        if (!match) break;
        const inner = under(lines, index + 1, indent(lines[index]));
        items.push({ text: match[1], inside: parseBlocks(inner.join("\n")) });
        index += 1 + inner.length;
        // Blank lines between items do not end the list when another item follows.
        while (index < lines.length && lines[index].trim() === "" && pattern.test(lines[index + 1] ?? "")) {
          index++;
        }
      }
      blocks.push({ kind: "list", ordered, start: start === 1 ? undefined : start, items });
      continue;
    }
    const paragraph: string[] = [line];
    index++;
    while (
      index < lines.length &&
      lines[index].trim() !== "" &&
      !HEADING.test(lines[index]) &&
      !QUOTE.test(lines[index]) &&
      !BULLET.test(lines[index]) &&
      !NUMBER.test(lines[index]) &&
      !startsTable(lines, index) &&
      !lines[index].trimStart().startsWith("```")
    ) {
      paragraph.push(lines[index]);
      index++;
    }
    blocks.push({ kind: "paragraph", text: paragraph.join("\n") });
  }
  return blocks;
}

/** Closes bold text that is still being written, so that its stars never show. */
export function closeBold(text: string): string {
  const start = text.lastIndexOf("\n") + 1;
  const line = text.slice(start);
  if (line.split("**").length % 2 === 1) return text;
  return /\*\*\s*$/.test(line) ? text.replace(/\*\*\s*$/, "") : `${text.trimEnd()}**`;
}

export function Markdown({ text, live = false }: { text: string; live?: boolean }) {
  return (
    <div className="markdown">
      <Blocks blocks={parseBlocks(live ? closeBold(text) : text)} />
    </div>
  );
}

function Blocks({ blocks }: { blocks: Block[] }) {
  return (
    <>
      {blocks.map((block, index) => {
        switch (block.kind) {
          case "heading": {
            const Tag = `h${Math.min(block.level + 1, 5)}` as "h2";
            return <Tag key={index}>{renderInline(block.text)}</Tag>;
          }
          case "code":
            return (
              <pre key={index}>
                <code>{block.text}</code>
              </pre>
            );
          case "rule":
            return <hr key={index} />;
          case "quote":
            return <blockquote key={index}>{renderInline(block.text)}</blockquote>;
          case "table": {
            const lead = block.right.findIndex((right, i) => right && i > 0);
            return (
              <TableBox key={index}>
                <table>
                  <thead>
                    <tr>
                      {block.head.map((cell, i) => (
                        <th key={i} className={block.right[i] ? "number" : undefined}>
                          {renderInline(cell)}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {block.rows.map((row, r) => (
                      <tr key={r}>
                        {row.map((cell, i) => (
                          <td
                            key={i}
                            data-label={block.head[i]?.replace(/[*`]/g, "")}
                            className={block.right[i] ? `number${i === lead ? " lead" : ""}` : undefined}
                          >
                            {renderInline(cell)}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </TableBox>
            );
          }
          case "list": {
            const Tag = (block.ordered ? "ol" : "ul") as "ol";
            return (
              <Tag key={index} start={block.start}>
                {block.items.map((item, i) => (
                  <li key={i}>
                    {renderInline(item.text)}
                    <Blocks blocks={item.inside} />
                  </li>
                ))}
              </Tag>
            );
          }
          case "paragraph":
            return <p key={index}>{renderInline(block.text)}</p>;
        }
      })}
    </>
  );
}
