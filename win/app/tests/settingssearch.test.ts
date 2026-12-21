// H3: the Settings search matches every word, case and accents ignored.
import { describe, expect, it } from "vitest";
import { matches } from "../src/settingssearch";

describe("settings search", () => {
  it("needs every word of the query", () => {
    expect(matches("Live tips during a call: Compact card", "compact TIPS")).toBe(true);
    expect(matches("Live tips during a call", "tips budget")).toBe(false);
    expect(matches("Café settings", "cafe")).toBe(true);
    expect(matches("Підказки під час дзвінка", "підказки")).toBe(true);
    expect(matches("anything", "   ")).toBe(true);
  });
});
