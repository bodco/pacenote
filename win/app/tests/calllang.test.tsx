// @vitest-environment jsdom
// The languages of a call: the whole Whisper list, several at once, before the start and wherever a language is chosen
// (PB-266 on Windows).
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

const calls: { cmd: string; args: unknown }[] = [];
let answers: Record<string, unknown> = {};
const invoke = vi.fn(async (cmd: string, args?: unknown) => {
  calls.push({ cmd, args });
  if (!(cmd in answers)) throw `Command ${cmd} not found`;
  const a = answers[cmd];
  return typeof a === "function" ? (a as (x: unknown) => unknown)(args) : a;
});
vi.mock("@tauri-apps/api/core", () => ({ invoke: (c: string, a?: unknown) => invoke(c, a) }));
vi.mock("@tauri-apps/api/event", () => ({ listen: async () => () => {} }));
vi.mock("@tauri-apps/api/app", () => ({ getVersion: async () => "0.1.0" }));

import { App } from "../src/App";
import { setProjects } from "../src/sheet";
import { translator } from "../src/i18n";
import { CODES, NAMES, callLangArgs, codesOf, found, langLabel, langName, makeMain, startLangs, toggle } from "../src/calllang";

const repo = join(__dirname, "..", "..", "..");
const project = (over: Record<string, unknown> = {}) => ({ slug: "acme", name: "Acme", root: "C:\\Users\\Mike\\work\\Acme", missing: false, language: "en", callLanguages: "", clientLanguage: "", about: "", ...over });
const list = (...p: unknown[]) => ({ projects: p, current: "acme" });
let kept: string | null;

beforeEach(() => {
  calls.length = 0;
  kept = null;
  localStorage.clear();
  localStorage.setItem("pn.firstrun.done", "1");
  setProjects(null);
  answers = {
    pn_overview: { line: { line: "dev", productName: "Pacenote Dev", identifier: "x", api: "" }, dataDir: "C:\\data", core: { python: "p", root: "r", source: "s" }, coreError: null, setup: { ready: true, todo: [] } },
    pn_key_status: true, pn_call_state: null, pn_calls_list: [], pn_speech_model: { model: "m", source: "default", wanted: null },
    pn_projects: list(project()),
    pn_call_langs: (a: unknown) => { const l = (a as { langs: string[] | null }).langs; if (l) kept = l.join("+"); return kept; },
    pn_call_start: null,
  };
});
afterEach(cleanup);
// PB-403: the call form opens from Home by one button, Transcribe a recording from New in the side menu
const openForm = async () => fireEvent.click(await screen.findByTestId("start-form"));
const openNew = async (item: string) => {
  fireEvent.click(await screen.findByRole("button", { name: "New call" }));
  fireEvent.click(await screen.findByRole("menuitem", { name: item }));
};

const start = async () => {
  fireEvent.change(screen.getByLabelText("Call title"), { target: { value: "Weekly sync with Mike" } });
  const b = screen.getByRole("button", { name: "Start call" }) as HTMLButtonElement;
  await waitFor(() => expect(b.disabled).toBe(false));
  fireEvent.click(b);
  await waitFor(() => expect(calls.some((c) => c.cmd === "pn_call_start")).toBe(true));
  return (calls.find((c) => c.cmd === "pn_call_start")!.args as { args: Record<string, unknown> }).args;
};

describe("the rules", () => {
  it("the list is the Mac's, and the core transcribes a file in every one of them", () => {
    // PB-381: the Mac's list lives in LiveTipsCore (Languages.all is CallLanguage.all)
    const swift = readFileSync(join(repo, "app", "Sources", "LiveTipsCore", "CallLanguage.swift"), "utf8");
    const mac = [...swift.slice(swift.indexOf("public static let all"), swift.indexOf("public static let names")).matchAll(/\("(\w+)", "([^"]+)"\)/g)].map((m) => [m[1], m[2]]);
    expect(Object.entries(NAMES)).toEqual(mac);
    const py = readFileSync(join(repo, "spikes", "m0", "livetips_m0", "transcribe_file.py"), "utf8");
    expect(/KNOWN = set\("""([^"]+)"""/.exec(py)![1]!.split(/\s+/).sort()).toEqual([...CODES].sort());
  });

  it("codes, ticks and the main language", () => {
    expect(codesOf("en-US, UK+yue en x")).toEqual(["en", "uk", "yue"]);
    expect(codesOf("mix")).toEqual(["uk", "en"]);
    expect(codesOf(null)).toEqual([]);
    const five = ["uk", "en", "de", "fr", "es"];
    expect(toggle(five, "it")).toEqual(five);
    expect(toggle(["uk"], "uk")).toEqual(["uk"]);
    expect(toggle(["uk"], "uk", true)).toEqual([]);
    expect(makeMain(five, "de")).toEqual(["de", "uk", "en", "fr", "es"]);
    expect(callLangArgs(["pl", "en"])).toEqual({ meLang: "pl", otherLangs: ["en"] });
    expect(callLangArgs([])).toEqual({ meLang: "uk", otherLangs: ["en"] });
  });

  it("the last pick wins, then the project's languages with the client's, then Ukrainian and English", () => {
    expect(startLangs("pl", { callLanguages: "uk", clientLanguage: "en" })).toEqual(["pl"]);
    expect(startLangs(null, { callLanguages: "uk", clientLanguage: "en" })).toEqual(["uk", "en"]);
    expect(startLangs(null, { callLanguages: "", clientLanguage: "" })).toEqual(["uk", "en"]);
    expect(startLangs(undefined)).toEqual(["uk", "en"]);
  });

  it("names follow the window's language, and a search takes either name or the code", () => {
    expect(langName("pl", "uk").toLowerCase()).toContain("польськ");
    expect(langName("pl", "en")).toBe("Polish");
    expect(langLabel(["uk", "en"], translator("en"), "en")).toBe("Ukrainian + English");
    expect(langLabel(["uk", "en", "de"], translator("en"), "en")).toBe("Ukrainian + 2 more");
    expect(found("", "en").slice(0, 2)).toEqual(["en", "uk"]);
    expect(found("", "en")).toHaveLength(CODES.length);
    expect(found("polish", "uk")).toEqual(["pl"]);
    expect(found("польс", "uk")).toEqual(["pl"]);
    expect(found("yue", "en")).toEqual(["yue"]);
  });
});

describe("Start call", () => {
  it("shows the languages next to Start; nothing chosen is Ukrainian and English, not the window's language", async () => {
    render(<App />);
    await openForm();
    expect((await screen.findByTestId("call-lang")).textContent).toContain("Ukrainian + English");
    expect(await start()).toMatchObject({ meLang: "uk", otherLangs: ["en"], uiLang: "en" });
  });

  it("finds and adds a language, makes it main, remembers the pick for the project and starts with it", async () => {
    render(<App />);
    await openForm();
    const b = await screen.findByTestId("call-lang");
    fireEvent.click(b);
    const panel = within(screen.getByTestId("call-lang-panel"));
    expect(panel.getAllByRole("checkbox")).toHaveLength(CODES.length);
    const search = panel.getByRole("searchbox", { name: "Find a language" });
    fireEvent.change(search, { target: { value: "poli" } });
    expect(panel.getAllByRole("checkbox")).toHaveLength(1);
    fireEvent.keyDown(search, { key: "Enter" });
    fireEvent.click(panel.getByRole("button", { name: "Make Polish the main language" }));
    expect(b.textContent).toContain("Polish + 2 more");
    expect(kept).toBe("pl+uk+en");
    fireEvent.keyDown(search, { key: "Escape" });
    expect(screen.queryByTestId("call-lang-panel")).toBeNull();
    expect(calls.some((c) => c.cmd === "pn_call_start")).toBe(false);
    expect(await start()).toMatchObject({ meLang: "pl", otherLangs: ["uk", "en"] });
  });

  it("allows five languages, and never none", async () => {
    kept = "uk+en+de+fr";
    render(<App />);
    await openForm();
    const b = await screen.findByTestId("call-lang");
    await waitFor(() => expect(b.textContent).toContain("Ukrainian + 3 more"));
    fireEvent.click(b);
    const panel = within(screen.getByTestId("call-lang-panel"));
    fireEvent.click(panel.getByRole("checkbox", { name: "Spanish" }));
    expect((panel.getByRole("checkbox", { name: "Italian" }) as HTMLInputElement).disabled).toBe(true);
    expect(screen.getByTestId("call-lang-panel").textContent).toContain("Up to 5 languages.");
    for (const n of ["Ukrainian", "English", "German", "French", "Spanish"]) fireEvent.click(panel.getByRole("checkbox", { name: n }));
    expect(kept).toBe("es");
    expect(screen.getByTestId("call-lang-panel").textContent).toContain("everyone is written in Spanish");
  });

  it("starts with the project's own languages when nothing was picked for it", async () => {
    answers.pn_projects = list(project({ callLanguages: "de", clientLanguage: "en" }));
    render(<App />);
    await openForm();
    await waitFor(() => expect(screen.getByTestId("call-lang").textContent).toContain("German + English"));
  });
});

describe("the other places", () => {
  it("a recording is transcribed in the languages picked for it", async () => {
    answers.pn_transcribe_pick = "C:\\Users\\Mike\\Music\\Interview.m4a";
    answers.pn_transcribe_start = { stage: "stopped" };
    render(<App />);
    await openNew("Transcribe a recording");
    const card = within(await screen.findByTestId("transcribe"));
    fireEvent.click(card.getByRole("button", { name: /Choose file/ }));
    fireEvent.click(await card.findByTestId("tr-lang"));
    fireEvent.click(card.getByRole("checkbox", { name: "Cantonese" }));
    fireEvent.click(card.getByRole("button", { name: "Transcribe" }));
    await waitFor(() => expect(calls.find((c) => c.cmd === "pn_transcribe_start")?.args).toMatchObject({ langs: ["uk", "en", "yue"] }));
    expect(kept).toBeNull();
  });

  it("the wizard and Settings > Projects take the project's and the client's languages", async () => {
    render(<App />);
    await openForm();                                      // PB-403: the project bar is in the call form
    fireEvent.click(await screen.findByRole("button", { name: /New project/ }));
    fireEvent.change(within(screen.getByTestId("project-wizard")).getByRole("textbox"), { target: { value: "Globex" } });
    const next = () => fireEvent.click(within(screen.getByTestId("project-wizard")).getByRole("button", { name: "Next" }));
    next();
    next();
    fireEvent.click(screen.getByTestId("proj-client-lang"));
    expect(screen.getByTestId("proj-client-lang").textContent).toContain("Same");
    fireEvent.click(within(screen.getByTestId("proj-client-lang-panel")).getByRole("checkbox", { name: "German" }));
    next();
    fireEvent.click(within(screen.getByTestId("project-wizard")).getByRole("button", { name: /Create|Finish/ }));
    const sent = (cmd: string) => (calls.find((c) => c.cmd === "pn_projects" && (c.args as { cmd: string }).cmd === cmd)?.args as { req: unknown })?.req;
    await waitFor(() => expect(sent("create")).toMatchObject({ name: "Globex", language: "uk+en", clientLanguage: "de" }));

    fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    fireEvent.click(await screen.findByRole("button", { name: "Projects" }));
    fireEvent.click(await screen.findByTestId("langs-acme"));
    fireEvent.click(screen.getByTestId("proj-lang"));
    fireEvent.click(within(screen.getByTestId("proj-lang-panel")).getByRole("checkbox", { name: "Polish" }));
    expect(sent("language")).toEqual({ slug: "acme", language: "uk+en+pl", clientLanguage: "" });
  });
});
