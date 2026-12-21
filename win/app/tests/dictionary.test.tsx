// @vitest-environment jsdom
// A8b (PB-255): Settings > Dictionary: the words saved through the core, a suggested "heard as" variant added or dismissed.
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { translator } from "../src/i18n";

const calls: { cmd: string; args: { op: string; body: unknown } }[] = [];
let view: { ok: boolean; dictionary: { word: string; heard: string[] }[]; suggestions: unknown[] };
vi.mock("@tauri-apps/api/core", () => ({
  invoke: async (cmd: string, args: { op: string; body: unknown }) => {
    calls.push({ cmd, args });
    return view;
  },
}));

import { DictionaryCard } from "../src/dictionary";

afterEach(() => {
  cleanup();
  calls.length = 0;
});

describe("Settings > Dictionary", () => {
  it("saves an edited row with its variants split on commas", async () => {
    view = { ok: true, dictionary: [{ word: "Lumenfield", heard: ["Lumen field"] }], suggestions: [] };
    render(<DictionaryCard t={translator("en")} />);
    const card = await screen.findByTestId("dictionary");
    const heard = within(card).getByLabelText("Heard as (optional)") as HTMLInputElement;
    expect(heard.value).toBe("Lumen field");
    fireEvent.change(heard, { target: { value: "Lumen field, Lumin field" } });
    fireEvent.blur(heard);
    await waitFor(() => expect(calls.some((c) => c.args.op === "save")).toBe(true));
    expect(calls.find((c) => c.args.op === "save")?.args.body).toEqual({ dictionary: [{ word: "Lumenfield", heard: ["Lumen field", "Lumin field"] }] });
    expect(screen.queryByTestId("heard-suggestions")).toBeNull();
  });

  it("adds or dismisses a suggestion from past calls", async () => {
    const s = { project: "Acme", word: "Plaid", heard: "plate", count: 2 };
    view = { ok: true, dictionary: [], suggestions: [s] };
    render(<DictionaryCard t={translator("en")} />);
    const box = await screen.findByTestId("heard-suggestions");
    expect(box.textContent).toContain('Plaid heard as "plate"');
    expect(screen.getByText(/No words yet/)).toBeTruthy();
    fireEvent.click(within(box).getByRole("button", { name: "Add" }));
    await waitFor(() => expect(calls.some((c) => c.args.op === "accept")).toBe(true));
    expect(calls.find((c) => c.args.op === "accept")?.args.body).toEqual(s);
    fireEvent.click(within(box).getByRole("button", { name: "Dismiss" }));
    await waitFor(() => expect(calls.some((c) => c.args.op === "dismiss")).toBe(true));
  });
});
