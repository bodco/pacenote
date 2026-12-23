// @vitest-environment jsdom
// C10: a change made on the phone shows in the open window (pn://calls-pulled), and the Tracker asks for it.
import { afterEach, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

const calls: { cmd: string; args: Record<string, unknown> }[] = [];
const subs = new Set<(e: { payload: unknown }) => void>();
let answers: Record<string, unknown> = {};
vi.mock("@tauri-apps/api/core", () => ({
  invoke: async (cmd: string, args?: Record<string, unknown>) => { calls.push({ cmd, args: args ?? {} }); return answers[cmd]; },
}));
vi.mock("@tauri-apps/api/event", () => ({
  listen: async (name: string, cb: (e: { payload: unknown }) => void) => {
    if (name === "pn://calls-pulled") subs.add(cb);
    return () => { subs.delete(cb); };
  },
}));

import { OnYouCard } from "../src/onyou";
import { usePulled } from "../src/pulled";
import { TrackerScreen } from "../src/tracker";
import { translator } from "../src/i18n";
import type { Ctx } from "../src/ctx";

const t = translator("en");
const pulled = (ids: string[]) => act(async () => { subs.forEach((f) => f({ payload: ids })); });
afterEach(() => { cleanup(); calls.length = 0; answers = {}; });

const item = (text: string) => ({ id: "c-1", text, owner: "me", due: "", call: "a.app.md", created: "2026-12-21", status: "open", proposal: false });

it("On you reads its tasks again after a change on the phone", async () => {
  answers.pn_register = { ok: true, mine: [item("Send the plan")], theirs: [], done: [] };
  render(<OnYouCard t={t} report={vi.fn()} />);
  await screen.findByText(/Send the plan/);
  answers.pn_register = { ok: true, mine: [item("Send the new plan")], theirs: [], done: [] };
  await pulled(["a.app.md"]);
  expect(await screen.findByText(/Send the new plan/)).toBeTruthy();
});

it("a call page listens for its own call only, and stops when it closes", async () => {
  const take = vi.fn();
  const Page = () => { usePulled(take, "a.app.md"); return null; };
  const { unmount } = render(<Page />);
  await pulled(["b.app.md"]);
  expect(take).not.toHaveBeenCalled();
  await pulled(["b.app.md", "a.app.md"]);
  expect(take).toHaveBeenCalledTimes(1);
  unmount();
  await waitFor(() => expect(subs.size).toBe(0));
});

it("the Tracker asks for changes when it opens, and Refresh asks at once", async () => {
  answers.pn_tracker = { ok: true, items: [], projects: [], aliases: [], notionOn: false };
  render(<TrackerScreen c={{ t, lang: "en", report: vi.fn() } as unknown as Ctx} back={() => {}} open={() => {}} />);
  await waitFor(() => expect(calls).toContainEqual({ cmd: "pn_pull", args: { manual: false } }));
  fireEvent.click(screen.getByText("Refresh"));
  expect(calls).toContainEqual({ cmd: "pn_pull", args: { manual: true } });
});
