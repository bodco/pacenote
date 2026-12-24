// @vitest-environment jsdom
// Owed notes (review of 0e8b0833): pn://call-notes carries the call's id, and Make meeting notes on one call's page
// never reacts to the notes the start writes for another call. Example people: Mike, Emily.
import { afterEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, render, screen } from "@testing-library/react";

const answers: Record<string, unknown> = { pn_notes_owed: { ok: true, owed: true, tries: 0, last_error: null, stopped: false, waits: false } };
vi.mock("@tauri-apps/api/core", () => ({
  invoke: async (cmd: string) => {
    if (!(cmd in answers)) throw `Command ${cmd} not found`;
    return answers[cmd];
  },
}));
const handlers: Record<string, (e: { payload: unknown }) => void> = {};
vi.mock("@tauri-apps/api/event", () => ({
  listen: async (name: string, h: (e: { payload: unknown }) => void) => { handlers[name] = h; return () => { delete handlers[name]; }; },
}));

import { MakeNotes } from "../src/w15callpage";
import { translator } from "../src/i18n";
import type { Ctx } from "../src/ctx";

const t = translator("en");
const ctx = () => ({ t, lang: "en", report: vi.fn() }) as unknown as Ctx;
const A = "2026-12-24-1000-sync-with-mike.app.md";
const B = "2026-12-24-1100-review-with-emily.app.md";

afterEach(cleanup);

describe("Make meeting notes", () => {
  it("acts only on the notes of its own call", async () => {
    const made = vi.fn();
    render(<MakeNotes c={ctx()} id={A} made={made} />);
    await screen.findByTestId("make-notes");
    await act(async () => { await Promise.resolve(); });
    const fire = (p: unknown) => act(() => handlers["pn://call-notes"]?.({ payload: p }));
    await fire({ ok: false, path: null, error: "The AI refused", id: B });
    await fire({ ok: true, path: "C:\\p\\b.notes.md", error: null, id: B });
    expect(made).not.toHaveBeenCalled();
    expect(screen.queryByText("The AI refused")).toBeNull();
    await fire({ ok: false, path: null, error: "Offline", id: A });
    expect(screen.getByText("Offline")).toBeTruthy();
    await fire({ ok: true, path: "C:\\p\\a.notes.md", error: null, id: A });
    expect(made).toHaveBeenCalledTimes(1);
  });
});
