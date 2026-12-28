// @vitest-environment jsdom
// PB-453 (H22): "A preparation from the phone exists" with Open on Up next and the call page, with the shell faked.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

const calls: { cmd: string; args: unknown }[] = [];
let answers: Record<string, unknown> = {};
const heard: Record<string, () => void> = {};
vi.mock("@tauri-apps/api/core", () => ({
  invoke: async (cmd: string, args?: unknown) => {
    calls.push({ cmd, args });
    if (!(cmd in answers)) throw `Command ${cmd} not found`;
    return answers[cmd];
  },
}));
vi.mock("@tauri-apps/api/event", () => ({
  listen: async (name: string, f: () => void) => { heard[name] = f; return () => { delete heard[name]; }; },
}));

import { DayBoard, type Actions } from "../src/dayhome";
import { CallPhonePrep } from "../src/phoneprep";
import { translator } from "../src/i18n";
import type { Ctx } from "../src/ctx";
import type { UpEvent } from "../src/calendar";

const t = translator("en");
const KEY = "a".repeat(64);
const OPEN = `https://api.example.test/m/#/event/${KEY}`;
const row = (key: string, title: string): UpEvent => ({
  key, id: key, uid: `uid-${key}`, account: "mike@example.com", title, start: "2026-12-23T09:00:00Z", end: "2026-12-23T10:00:00Z",
  link: null, place: "up_next", people: [],
});
const ctx = () => ({ t, lang: "en", now: Date.parse("2026-12-23T08:00:00Z"), recent: [], langs: ["en"], setLangs: vi.fn(), startCall: vi.fn(), report: vi.fn() }) as unknown as Ctx;
const acts = { canStart: true, openNotes: vi.fn(), prepare: vi.fn(), newCall: vi.fn(), planCall: vi.fn(), transcribe: vi.fn(), goSettings: vi.fn() } as Actions;
// PB-403: the core opens the day on k1 (day_plan.day_op)
const DAY = { ok: true, day: "2026-12-23", strip: [], hours: [9, 17], dots: {}, opening: "k1", rows: [
  { id: "k1", kind: "event", start: "2026-12-23T09:00:00Z", end: "2026-12-23T10:00:00Z", lane: [0, 1], project: null, slot: null, over: false, standing: ["alone"] }] };

beforeEach(() => { calls.length = 0; answers = {}; });
afterEach(cleanup);

describe("a preparation the server made from the phone", () => {
  it("shows on the next call it belongs to, and Open goes to the phone app's page only", async () => {
    answers = {
      pn_upnext: { enabled: true, accounts: [], events: [row("k1", "Pricing with Emily"), row("k2", "Weekly sync")], empty: null },
      pn_phone_prep_notices: { k1: OPEN },
      pn_phone_prep_open: null,
      pn_day_plan: DAY,
    };
    render(<DayBoard c={ctx()} a={acts} />);
    const line = await screen.findByTestId("phoneprep-line");
    expect(line.textContent).toContain("A preparation from the phone exists.");
    expect(screen.getAllByTestId("phoneprep-line")).toHaveLength(1);
    expect(line.closest("[data-testid=next-call]")?.textContent).toContain("Pricing with Emily");
    const asked = calls.find((x) => x.cmd === "pn_phone_prep_notices")?.args as { items: { id: string; uid: string }[] };
    expect(asked.items.map((i) => [i.id, i.uid])).toEqual([["k1", "uid-k1"], ["k2", "uid-k2"]]);
    fireEvent.click(screen.getByRole("button", { name: "Open" }));
    await waitFor(() => expect(calls.find((x) => x.cmd === "pn_phone_prep_open")?.args).toEqual({ url: OPEN }));
    // never imported: Open asks for nothing else (no sheet, no preparation); pn_power is Up next's page timer reading
    // battery mode (pagetimer.ts), not part of the notice; PB-403: pn_day_plan lays out the day and pn_sheet find reads
    // whether this PC prepared the call (the state on the card), neither imports anything
    expect(calls.map((x) => x.cmd).filter((c) => !["pn_upnext", "pn_phone_prep_notices", "pn_phone_prep_open", "plugin:event|listen", "pn_power", "pn_day_plan", "pn_sheet"].includes(c))).toEqual([]);
  });

  it("shows nothing while the shell has no notices or this build has none", async () => {
    answers = { pn_upnext: { enabled: true, accounts: [], events: [row("k1", "Pricing")], empty: null }, pn_day_plan: DAY };
    render(<DayBoard c={ctx()} a={acts} />);
    await screen.findByRole("heading", { name: "Pricing" });
    await waitFor(() => expect(calls.some((x) => x.cmd === "pn_phone_prep_notices")).toBe(true));
    expect(screen.queryByTestId("phoneprep-line")).toBeNull();
  });

  it("asks again when the shell says the list changed, and the line goes when this PC prepared later", async () => {
    answers = { pn_phone_prep_notices: { page: OPEN } };
    render(<CallPhonePrep t={t} serverId="6f9619ff-8b86-d011-b42d-00c04fc964ff" title="Retro" start="2026-12-20T09:00:00Z" report={vi.fn()} />);
    expect(await screen.findByTestId("phoneprep-line")).toBeTruthy();
    expect((calls[0]?.args as { items: unknown[] }).items).toEqual([{ id: "page", call_id: "6f9619ff-8b86-d011-b42d-00c04fc964ff", title: "Retro", start: "2026-12-20T09:00:00Z" }]);
    answers.pn_phone_prep_notices = {};
    await waitFor(() => expect(heard["pn://phone-preps"]).toBeTruthy());
    act(() => heard["pn://phone-preps"]!());
    await waitFor(() => expect(screen.queryByTestId("phoneprep-line")).toBeNull());
  });
});
