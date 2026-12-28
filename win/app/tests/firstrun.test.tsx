// @vitest-environment jsdom
// PB-452 (Daybook: the new project window and the first launch): QA of 27.12 on c0c67962, findings 1 to 8, each with a
// test; and the first start and the new project window in the Daybook's frame and parts.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { join } from "node:path";

let answers: Record<string, unknown> = {};
const invoke = vi.fn(async (cmd: string, _args?: unknown) => {
  if (!(cmd in answers)) throw `Command ${cmd} not found`;
  const a = answers[cmd];
  if (a instanceof Error) throw a.message;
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
import { translator } from "../src/i18n";
import { addRawLine, stepLine, todoItem } from "../src/setup";
import { ENTRIES } from "../src/settingspanes";
import { StepChips } from "../src/daybook";

const REPO = join(__dirname, "..", "..", "..");
const read = (p: string) => readFileSync(join(REPO, p), "utf8");
const overview = {
  line: { line: "dev", productName: "Pacenote Dev", identifier: "x", api: "" },
  dataDir: "C:\\data", core: { python: "p", root: "r", source: "s" }, coreError: null, setup: { ready: true, todo: [] },
};
const noEngine = { ...overview, core: null, coreError: "The speech engine is not installed yet",
  setup: { ready: false, todo: ["Python 3.13.18, about 22 MB", "42 packages", "the recorder"] } };

beforeEach(() => {
  localStorage.clear();
  answers = { pn_overview: overview, pn_key_status: false, pn_call_state: null, pn_calls_list: [], pn_speech_model: { model: "Systran/faster-whisper-small", source: "default", wanted: null } };
});
afterEach(cleanup);
const stepAt = (n: number) => localStorage.setItem("pn.firstrun.step", String(n));

describe("QA 27.12, 1: the engine step speaks the window's language, and says once that no admin rights are needed", () => {
  it("names what is installed in plain words (en), not the raw items of the shell", async () => {
    answers.pn_overview = noEngine;
    stepAt(1);
    render(<App />);
    await screen.findByRole("heading", { name: "Speech engine" });
    const text = (await screen.findByText(/^To install:/)).textContent!;
    expect(text).toBe("To install: Python 3.13.18 (about 22 MB), 42 speech packages, the recording component.");
    expect(text).not.toContain("the recorder");
    // the admin rights sentence is in the step's text once, not twice
    expect(document.body.textContent!.match(/admin rights/g)).toHaveLength(1);
  });

  it("every item and step line of the shell has a Ukrainian text with no English words left in it", () => {
    const uk = translator("uk");
    const lines = [todoItem("Python 3.13.18, about 22 MB"), todoItem("42 packages"), todoItem("the recorder"),
      stepLine("Downloading Python 3.13.18..."), stepLine("Unpacking Python..."), stepLine("Making the Python environment..."),
      stepLine("Installing 42 packages..."), stepLine("Python 3.13.18 and 42 packages are installed"), stepLine("The speech engine is ready"),
      stepLine("Recorder files placed: 12"), stepLine("Downloading the voice model, about 26 MB...")];
    expect(stepLine("Collecting numpy==2.5.4")).toBeNull();
    expect(stepLine("Installing collected packages: numpy")).toBeNull();
    for (const p of lines) {
      expect(p).not.toBeNull();
      const s = uk(p!.key, p!.args);
      expect(s).not.toBe(p!.key);
      expect(s.replace(/Python \d[\d.]*/g, "")).not.toMatch(/\b(packages|recorder|Downloading|Unpacking|Installing|Making|environment)\b/i);
    }
  });

  it("the admin sentence of the Ukrainian step is also once", () => {
    const uk = translator("uk");
    const both = `${uk("firstrun.engine.body")} ${uk("firstrun.engine.todo", { items: "x" })}`;
    expect(both.match(/адміністратор/g)).toHaveLength(1);
  });
});

describe("QA 27.12, 2: the install shows plain words; pip's raw lines are under Details", () => {
  const start = async () => {
    answers.pn_overview = noEngine;
    answers.pn_setup = null;
    stepAt(1);
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Install the speech engine" }));
    await waitFor(() => expect(invoke).toHaveBeenCalledWith("pn_setup", undefined));
  };

  it("shows the step in words, and the long pip line only inside Details", async () => {
    await start();
    emit("pn://setup-line", { text: "Installing 42 packages..." });
    emit("pn://setup-line", { text: "Collecting numpy==2.5.4 from C:\\Users\\Mike\\AppData\\Roaming\\Pacenote\\python\\Lib\\site-packages\\pip\\cache\\wheels\\numpy.whl" });
    const step = await screen.findByTestId("setup-step");
    expect(step.textContent).toBe("Installing 42 packages...");
    const details = screen.getByTestId("setup-details");
    expect(details.textContent).toContain("Collecting numpy==2.5.4");
    expect(details.tagName).toBe("DETAILS");
    // outside Details nothing of the raw line is on the page
    const outside = document.body.cloneNode(true) as HTMLElement;
    outside.querySelector("[data-testid=setup-details]")!.remove();
    expect(outside.textContent).not.toContain("Collecting numpy");
    expect(outside.textContent).not.toContain("AppData");
  });

  it("a pip line does not wipe the package bar (the bar and the raw line used to arrive in one breath)", async () => {
    await start();
    emit("pn://setup-line", { text: "Installing 42 packages..." });
    emit("pn://setup-line", { text: "PROGRESS 3 42 pkg" });
    emit("pn://setup-line", { text: "Collecting numpy==2.5.4" });
    const bar = await screen.findByRole("progressbar");
    expect(bar.getAttribute("aria-valuenow")).toBe("7");
    expect(screen.getByTestId("setup-step").textContent).toBe("Installing 42 packages...");
  });

  it("keeps the newest 200 raw lines and cuts a very long one", () => {
    let l: string[] = [];
    for (let i = 0; i < 250; i++) l = addRawLine(l, `line ${i}`);
    expect(l).toHaveLength(200);
    expect(l[0]).toBe("line 50");
    expect(addRawLine([], "x".repeat(1000))[0]).toHaveLength(400);
    expect(addRawLine(["a"], "   ")).toEqual(["a"]);
  });
});

describe("QA 27.12, 3: the speed test shows that it works", () => {
  it("shows a bar and the seconds while it measures, and says it can take minutes the first time", async () => {
    answers.pn_bench = null;
    stepAt(2);
    render(<App />);
    expect((await screen.findByText(/downloads the speech model/)).textContent).toContain("a few minutes");
    // "short" promised a quick test; the first one is not (QA saw 2 to 3 minutes)
    expect(document.body.textContent).not.toMatch(/short test/i);
    expect(translator("uk")("firstrun.speed.body")).not.toMatch(/Коротка/);
  });

  it("the bar is there from the press until the result", async () => {
    answers.pn_bench = null;
    stepAt(2);
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Run the speed test" }));
    const box = await screen.findByTestId("speed-progress");
    expect(within(box).getByRole("progressbar")).toBeTruthy();
    expect(box.textContent).toContain("Measuring: 0 s. Please keep this window open.");
    emit("pn://bench-line", { text: "Speech model Systran/faster-whisper-small: real-time factor 0.70 (power)" });
    expect((await screen.findByTestId("speed-tested")).textContent).toBe("Speech models tested so far: 1.");
    emit("pn://bench-done", { ok: true, error: null });
    await waitFor(() => expect(screen.queryByTestId("speed-progress")).toBeNull());
  });
});

describe("QA 27.12, 4: the microphone advice is in sight and in the window's language", () => {
  it("shows the advice outside Details when the check fails; the raw error stays under Details", async () => {
    answers.pn_mic_check = { ok: false, message: "Stream error 0x88890004" };
    stepAt(3);
    render(<App />);
    fireEvent.click(await screen.findByText("Check the microphone"));
    const tip = await screen.findByTestId("mic-tip");
    expect(tip.closest("details")).toBeNull();
    expect(tip.textContent).toContain("not muted");
    const result = screen.getByTestId("mic-result");
    expect(result.querySelector("details")?.textContent).toContain("0x88890004");
    expect(translator("uk")("firstrun.mic.tip")).toMatch(/заглушено/);
    expect(translator("uk")("firstrun.mic.tip")).not.toMatch(/muted/);
  });
});

describe("QA 27.12, 5: step 5 offers Claude Code, a ChatGPT account and a key, as Home says", () => {
  it("names the three ways, and keeps the key field", async () => {
    stepAt(4);
    render(<App />);
    await screen.findByRole("heading", { name: "AI for tips and notes" });
    expect(screen.getByTestId("key-chatgpt").textContent).toContain("ChatGPT account (Codex)");
    expect(document.body.textContent).toContain("Claude Code");
    expect(screen.queryByTestId("key-claude-code")).toBeNull();
    expect(document.querySelector('input[type="password"]')).toBeTruthy();
  });

  it("signs in to the ChatGPT account from the step, through the command Settings > AI uses", async () => {
    answers.pn_ai_signin = null;
    stepAt(4);
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Sign in with ChatGPT" }));
    expect((await screen.findByTestId("key-chatgpt-note")).textContent).toContain("A console window opens");
    expect(invoke).toHaveBeenCalledWith("pn_ai_signin", { kind: "codex" });
  });

  it("says that Claude Code is found when the core finds it", async () => {
    answers.pn_ai_way = { key: false, claudeCode: true, route: "code" };
    stepAt(4);
    render(<App />);
    expect((await screen.findByTestId("key-claude-code")).textContent).toContain("Claude Code is installed");
  });
});

describe("QA 27.12, 6: a recording never goes wider than its card", () => {
  it("the player has a width limit in the style sheet", () => {
    const css = read("win/app/src/daybook.css").replace(/\/\*[\s\S]*?\*\//g, "");
    const rule = /\.player\s*\{([^}]*)\}/.exec(css);
    expect(rule).not.toBeNull();
    expect(rule![1]).toMatch(/max-width:\s*100%/);
  });
});

describe("QA 27.12, 7: the notice of an interrupted move opens the projects list", () => {
  it("names a page the Settings menu knows, and the shell uses that name", () => {
    const rs = read("win/app/src-tauri/src/notices.rs");
    const target = /pub const MOVE_CUT_TARGET: &str = "([^"]+)"/.exec(rs)![1]!;
    expect(ENTRIES.some((e) => e.id === target)).toBe(true);
    expect(read("win/app/src-tauri/src/lib.rs")).toContain("notices::MOVE_CUT_TARGET");
  });
});

describe("QA 27.12, 8: no English word in the middle of a Ukrainian sentence of the Windows texts", () => {
  it("the memory note names the button by its Ukrainian label, not by the English word Ask", () => {
    const uk = translator("uk");
    expect(uk("w15.memory.note")).not.toMatch(/\bAsk\b/);
    expect(uk("w15.memory.note")).toContain(`«${uk("w15.help.askButton")}»`);
  });
});

describe("the first start and the new project window stand in the Daybook's frame", () => {
  it("the first start has the frame, a card for the step and the list of steps beside it, without the side menu", async () => {
    render(<App />);
    const frame = await screen.findByTestId("first-frame");
    expect(frame.className).toContain("framed");
    expect(frame.querySelector(".frame-page .card.firstrun-card")).not.toBeNull();
    const list = screen.getByTestId("step-list");
    expect(list.querySelectorAll("li")).toHaveLength(6);
    expect(list.querySelector("li[aria-current=step]")?.textContent).toBe("Welcome to Pacenote");
    expect(screen.queryByRole("navigation")).toBeNull();
  });

  it("the New project window shows its steps as chips of the Daybook, the open one marked", () => {
    render(<StepChips title="Steps" names={["Name", "Folder", "Card", "Sources"]} at={1} />);
    const chips = screen.getByTestId("step-chips");
    expect(chips.querySelectorAll("li .chip")).toHaveLength(4);
    expect(chips.querySelector("li[aria-current=step]")?.textContent).toBe("Folder");
  });

  it("the list of steps follows the step", async () => {
    stepAt(2);
    render(<App />);
    const list = await screen.findByTestId("step-list");
    expect(list.querySelector("li[aria-current=step]")?.textContent).toBe("Speed test");
    expect([...list.querySelectorAll("li")].map((l) => l.getAttribute("data-state"))).toEqual(["done", "done", "now", "next", "next", "next"]);
  });
});
