// @vitest-environment jsdom
// PB-404: Settings is a menu of groups on the left and one page on the right (the Mac's names and order); everything about
// AI is one page; links and the search open the right page and mark the setting. Example people: Mike, Emily.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

let answers: Record<string, unknown> = {};
const invoke = vi.fn(async (cmd: string, args?: unknown) => {
  if (!(cmd in answers)) throw `Command ${cmd} not found`;
  const a = answers[cmd];
  if (typeof a === "function") return (a as (x: unknown) => unknown)(args);
  return a;
});
vi.mock("@tauri-apps/api/core", () => ({ invoke: (c: string, a?: unknown) => invoke(c, a) }));
const handlers: Record<string, Set<(e: { payload: unknown }) => void>> = {};
vi.mock("@tauri-apps/api/event", () => ({
  listen: async (name: string, h: (e: { payload: unknown }) => void) => {
    (handlers[name] ??= new Set()).add(h);
    return () => { handlers[name]?.delete(h); };
  },
}));
const emit = (name: string, payload: unknown) => act(() => { handlers[name]?.forEach((h) => h({ payload })); });
vi.mock("@tauri-apps/api/app", () => ({ getVersion: async () => "0.1.0" }));

import { App } from "../src/App";
import { ENTRIES } from "../src/settingspanes";

/** Entries whose card is drawn only when its command answers; this mock answers none of them. */
const ABSENT_WITHOUT_COMMANDS: string[] = [
  "account.apps", "account.card", "ai.local", "general.cards", "general.folder", "general.keys", "general.privacy", "help.help",
  "integrations.drive", "integrations.google", "integrations.hubspot", "integrations.notion", "integrations.outlook",
  "projects.memory", "projects.playbook", "recording.record", "storage.where", "team.analysis", "transcription.dictionary",
  "transcription.load",
];

const overview = {
  line: { line: "dev", productName: "Pacenote Dev", identifier: "x", api: "" },
  dataDir: "C:\\data", core: { python: "p", root: "r", source: "s" }, coreError: null, setup: { ready: true, todo: [] },
};
const settings = {
  tipFrequency: "normal", agreementCheck: true, hedgeEnabled: true, answerAny: true, speakersEnabled: true, stealthDefault: true,
  floatingCallControls: true, tipsWindowMode: "window", threadWeb: true, nameAliases: [],
  budget: { callSoftUSD: 1, callHardUSD: 3, monthlyHardUSD: 50 },
  callAgent: { enabled: false, tools: true, model: "claude-sonnet-5-5", maxUSDPerCall: 1, proactive: false, proactiveUSDPerCall: 0.2 },
  localAI: { enabled: false }, consentSay: false, usageLog: true, shareUsage: true, qualityEveryCall: false,
  appearance: "system", appearanceStyle: "daybook", hotkeys: { help: "", pause: "", mute: "" }, startAtLogin: false,
};
const aiStatus = {
  ok: true, connected: ["api"], health: { level: "ok", items: [] },
  settings: { prep: "api", tips: "api", after: "api", autoSwitch: false, localFallback: false, geminiFallback: false, chain: [],
    openaiPrep: "a", openaiTips: "a", openaiAfter: "a", geminiPrep: "a", geminiTips: "a", geminiAfter: "a" },
  ways: [{ route: "api", connected: true, kind: "key", down: false, reason: null }],
};

beforeEach(() => {
  localStorage.clear();
  localStorage.setItem("pn.firstrun.done", "1");
  answers = {
    pn_overview: overview, pn_key_status: false, pn_call_state: null, pn_calls_list: [],
    pn_speech_model: { model: "Systran/faster-whisper-small", source: "default", wanted: null },
    pn_settings_get: { settings, startAtLogin: false }, pn_ai: aiStatus, pn_meeting_prefs: { stopOnEnd: true, suggest: true },
  };
});
afterEach(cleanup);

const openSettings = async () => {
  render(<App />);
  fireEvent.click(await screen.findByText("Settings", { selector: "nav button" }));
  return screen.findByRole("navigation", { name: "Settings pages" });
};
const page = (id: string) => document.querySelector<HTMLElement>(`.settings-page[data-pane="${id}"]`)!;
const open = () => Array.from(document.querySelectorAll<HTMLElement>(".settings-page")).filter((p) => !p.hidden).map((p) => p.dataset.pane);

describe("the menu of groups", () => {
  it("has the Mac's groups and order, no Team for someone who leads no team, and opens on General", async () => {
    const menu = await openSettings();
    const groups = Array.from(menu.querySelectorAll(".settings-group")).map((g) => Array.from(g.querySelectorAll("button")).map((b) => b.textContent));
    expect(groups).toEqual([
      ["Account", "General"],
      ["Projects", "Storage", "Call recording", "Transcription"],
      ["Integrations", "AI"],
      ["Components", "Usage", "Help", "About"],
    ]);
    expect(open()).toEqual(["general"]);
    expect(within(menu).getByRole("button", { name: "General" }).getAttribute("aria-current")).toBe("page");
    expect(screen.getByTestId("pane-title").textContent).toBe("General");
  });

  it("shows one page at a time and keeps the menu choice when Settings is left and opened again", async () => {
    const menu = await openSettings();
    fireEvent.click(within(menu).getByRole("button", { name: "About" }));
    expect(open()).toEqual(["about"]);
    expect(screen.getByTestId("pane-title").textContent).toBe("About");
    expect(page("about").querySelector("#h-upd")).toBeTruthy();
    expect(page("about").querySelector("#h-about")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Day" }));
    fireEvent.click(await screen.findByText("Settings", { selector: "nav button" }));
    await screen.findByRole("navigation", { name: "Settings pages" });
    expect(open()).toEqual(["about"]);
  });

  it("puts each moved control on the page of the Mac's group", async () => {
    await openSettings();
    const where: [string, string][] = [
      ["general", "#h-lang"], ["general", "#h-general"], ["general", "#h-tips"],
      ["transcription", "#h-model"], ["transcription", "#h-names"], ["ai", "#h-key"], ["ai", "#h-ai"],
      ["components", "#h-engine"], ["usage", "#h-usage"], ["about", "#h-upd"], ["about", "#h-about"],
    ];
    await waitFor(() => expect(page("general").querySelector("#h-tips")).toBeTruthy());
    for (const [pane, sel] of where) expect(page(pane).querySelector(sel), `${pane} ${sel}`).toBeTruthy();
  });
});

describe("the list of settings over the real page", () => {
  it("draws every card on the page of its entry (under Advanced when it is advanced) and every heading has an entry", async () => {
    await openSettings();
    await waitFor(() => expect(page("general").querySelector("#h-tips")).toBeTruthy());
    await waitFor(() => expect(page("ai").querySelector("#h-ai-advanced")).toBeTruthy());
    const found: string[] = [];
    const absent: string[] = [];
    for (const e of ENTRIES) {
      const el = document.querySelector<HTMLElement>(e.find);
      if (!el) { absent.push(e.id); continue; }
      found.push(e.id);
      expect(el.closest<HTMLElement>(".settings-page")?.dataset.pane, e.id).toBe(e.pane);
      expect(!!el.closest("details.advanced"), e.id).toBe(!!e.advanced);
      expect(document.querySelectorAll(e.find), e.id).toHaveLength(1);
    }
    // the cards of a command this mock does not answer draw nothing (a build without it shows nothing either)
    expect(absent.sort()).toEqual(ABSENT_WITHOUT_COMMANDS);
    expect(found.length + absent.length).toBe(ENTRIES.length);
    for (const h of Array.from(document.querySelectorAll(".settings-main h2[id], .settings-main details h2[id]"))) {
      expect(ENTRIES.some((e) => e.find === `#${h.id}`), `heading ${h.id} has no entry`).toBe(true);
    }
  });
});

describe("the AI page", () => {
  it("has what is connected on top and the jobs, order, models, agent and limits under Advanced", async () => {
    const menu = await openSettings();
    fireEvent.click(within(menu).getByRole("button", { name: "AI" }));
    const ai = page("ai");
    expect(await within(ai).findByTestId("ai-way-api")).toBeTruthy();
    const adv = ai.querySelector<HTMLDetailsElement>("details.advanced")!;
    expect(adv.open).toBe(false);
    for (const inside of ["[data-testid=ai-job-prep]", "#h-agent", "#h-spend"]) expect(adv.querySelector(inside), inside).toBeTruthy();
    expect(adv.textContent).toContain("Advanced");
    for (const outside of ["[data-testid=ai-way-api]", "#h-ai", "#h-key"]) {
      expect(ai.querySelector(outside), outside).toBeTruthy();
      expect(adv.querySelector(outside), outside).toBeNull();
    }
    expect(ai.querySelectorAll("details.advanced")).toHaveLength(1);
  });
});

describe("the search and the links", () => {
  it("opens the page of a found setting, opens its Advanced and marks it", async () => {
    const menu = await openSettings();
    fireEvent.click(within(menu).getByRole("button", { name: "AI" }));
    await within(page("ai")).findByTestId("ai-way-api");
    fireEvent.click(within(menu).getByRole("button", { name: "General" }));
    fireEvent.change(screen.getByRole("searchbox", { name: "Search" }), { target: { value: "spending" } });
    fireEvent.click(await within(await screen.findByTestId("settings-results")).findByRole("button", { name: /spending/i }));
    const adv = page("ai").querySelector<HTMLDetailsElement>("details.advanced")!;
    await waitFor(() => expect(adv.open).toBe(true));
    expect(open()).toEqual(["ai"]);
    const spend = page("ai").querySelector("#h-spend")!.closest("section")!;
    await waitFor(() => expect(spend.classList.contains("setting-mark")).toBe(true));
  });

  it("a link names a page or a setting: Connect AI opens AI, a goto event opens Storage or marks a limit", async () => {
    answers.pn_ai_way = { key: false, claudeCode: false, route: "none" };
    render(<App />);
    fireEvent.click(within(await screen.findByTestId("ready-transcript")).getByRole("button", { name: "Connect AI" }));
    await screen.findByRole("navigation", { name: "Settings pages" });
    expect(open()).toEqual(["ai"]);
    emit("pn://goto", "home");
    await screen.findByRole("heading", { name: "Start a call" });
    emit("pn://goto", "settings:storage");
    await screen.findByRole("navigation", { name: "Settings pages" });
    expect(open()).toEqual(["storage"]);
    emit("pn://goto", "settings:ai.spend");
    await waitFor(() => expect(page("ai").querySelector<HTMLDetailsElement>("details.advanced")!.open).toBe(true));
    expect(open()).toEqual(["ai"]);
    await waitFor(() => expect(page("ai").querySelector("#h-spend")!.closest("section")!.classList.contains("setting-mark")).toBe(true));
  });

  it("the recording picker's link opens Call recording", async () => {
    render(<App />);
    await screen.findByRole("heading", { name: "Start a call" });
    emit("pn://open", { to: "recording" });
    await screen.findByRole("navigation", { name: "Settings pages" });
    expect(open()).toEqual(["recording"]);
  });

  it("a goto event for the account opens the Account page", async () => {
    render(<App />);
    await screen.findByRole("heading", { name: "Start a call" });
    emit("pn://goto", "settings:account");
    await screen.findByRole("navigation", { name: "Settings pages" });
    expect(open()).toEqual(["account"]);
  });
});
