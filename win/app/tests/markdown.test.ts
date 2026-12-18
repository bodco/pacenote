import { describe, expect, it } from "vitest";
import { parseInline, parseMarkdown } from "../src/markdown";

describe("notes markdown", () => {
  it("reads headings, lists, tasks and paragraphs", () => {
    const b = parseMarkdown("# Summary\nMike and Emily agreed\non the plan.\n\n## Next steps\n- Send the plan\n- [x] Book room\n1. One\n2. Two\n");
    expect(b.map((x) => x.k)).toEqual(["h", "p", "h", "ul", "ol"]);
    const ul = b[3];
    expect(ul && ul.k === "ul" && ul.items.map((i) => i.checked)).toEqual([null, true]);
    const p = b[1];
    expect(p && p.k === "p" && p.inline[0]).toEqual({ k: "text", text: "Mike and Emily agreed on the plan." });
  });

  it("reads bold, italic, code and keeps a link as data, never as an element", () => {
    expect(parseInline("a **b** *c* `d` [e](https://example.com)")).toEqual([
      { k: "text", text: "a " }, { k: "b", text: "b" }, { k: "text", text: " " }, { k: "i", text: "c" }, { k: "text", text: " " },
      { k: "code", text: "d" }, { k: "text", text: " " }, { k: "link", text: "e", href: "https://example.com" },
    ]);
  });
});
