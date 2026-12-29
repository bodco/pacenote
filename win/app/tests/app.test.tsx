// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

const calls: { cmd: string; args: unknown }[] = [];
let answers: Record<string, unknown> = {};
const invoke = vi.fn(async (cmd: string, args?: unknown) => {
  calls.push({ cmd, args });
  if (!(cmd in answers)) throw `Command ${cmd} not found`;
  const a = answers[cmd];
  if (a instanceof Error) throw a.message;
  return a;
});
vi.mock("@tauri-apps/api/core", () => ({ invoke: (c: string, a?: unknown) => invoke(c, a) }));
// every listener of an event hears it, as in Tauri (the sign-in gate and the app both listen to pn://call-done, PB-445)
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
import { forgetRights } from "../src/gate";

const overview = {
  line: { line: "dev", productName: "Pacenote Dev", identifier: "x", api: "" },
  dataDir: "C:\\data", core: { python: "p", root: "r", source: "s" }, coreError: null, setup: { ready: true, todo: [] },
};

beforeEach(() => {
  calls.length = 0;
  localStorage.clear();
  answers = { pn_overview: overview, pn_key_status: false, pn_call_state: null, pn_calls_list: [], pn_speech_model: { model: "Systran/faster-whisper-small", source: "default", wanted: null } };
});
afterEach(cleanup);
// PB-403: the call form opens from Home by one button (Start a call now)
const openForm = async () => fireEvent.click(await screen.findByTestId("start-form"));

describe("first run", () => {
  it("opens the guide on a new install and walks to Home, skipping what this build lacks", async () => {
    render(<App />);
    expect(await screen.findByRole("heading", { name: "Welcome to Pacenote" })).toBeTruthy();
    fireEvent.click(screen.getByText("Next")); // engine
    await screen.findByRole("heading", { name: "Speech engine" });
    fireEvent.click(screen.getByText("Next")); // speed
    fireEvent.click(screen.getByText("Next")); // mic
    await screen.findByRole("heading", { name: "Microphone" });
    fireEvent.click(screen.getByText("Check the microphone"));
    expect((await screen.findByTestId("mic-unavailable")).textContent).toBe("Not available in this build");
    fireEvent.click(screen.getByText("Open privacy settings"));
    await waitFor(() => expect(screen.getAllByText("Not available in this build").length).toBe(2));
    fireEvent.click(screen.getByText("Next")); // key
    fireEvent.click(screen.getByText("Skip"));
    fireEvent.click(await screen.findByText("Open Home"));
    expect(await screen.findByRole("heading", { name: "Start a call" })).toBeTruthy();
    expect(localStorage.getItem("pn.firstrun.done")).toBe("1");
  });

  it("checks this PC quietly on the first screen and offers Copy diagnostics when one is not right (F10)", async () => {
    answers.pn_diagnostics = { ok: true, text: "Pacenote 0.1.0 diagnostics",
      rows: [{ id: "windows", state: "ok", detail: "Windows 11" }, { id: "audio_helper", state: "fail", detail: "blocked by Smart App Control", fix: "settings" }] };
    render(<App />);
    const box = await screen.findByTestId("first-check");
    expect(box.querySelectorAll("li")).toHaveLength(2);
    expect(box.textContent).toContain("blocked by Smart App Control");
    expect(box.textContent).not.toContain("Windows 11");
    expect(box.textContent).toContain("Audio helper (microphone and call sound)");
    expect(screen.getByText("Next")).toBeTruthy();
    fireEvent.click(screen.getByText("Copy diagnostics"));
    await waitFor(() => expect(calls.some((c) => c.cmd === "pn_diagnostics" && (c.args as { op: string }).op === "text")).toBe(true));
  });

  it("uses the mic check when this build has it", async () => {
    answers.pn_mic_check = { ok: true };
    localStorage.setItem("pn.firstrun.step", "3");
    render(<App />);
    fireEvent.click(await screen.findByText("Check the microphone"));
    expect((await screen.findByTestId("mic-result")).textContent).toBe("The microphone works.");
  });

  it("shows the microphone's Windows privacy state live, and the key field even with a saved key (H6)", async () => {
    answers.pn_diagnostics = { ok: true, mic: "denied" };
    localStorage.setItem("pn.firstrun.step", "3");
    const first = render(<App />);
    expect((await screen.findByTestId("mic-access")).textContent).toContain("Windows blocks the microphone");
    answers.pn_diagnostics = { ok: true, mic: "allowed" };
    await waitFor(() => expect(screen.getByTestId("mic-access").textContent).toBe("Windows lets apps use the microphone."), { timeout: 4500 });
    first.unmount();
    answers.pn_key_status = true;
    localStorage.setItem("pn.firstrun.step", "4");
    render(<App />);
    await screen.findByRole("heading", { name: "AI for tips and notes" });
    expect(await screen.findByText("Saved in Windows Credential Manager for this computer.")).toBeTruthy();
    expect(document.querySelector('input[type="password"]')).toBeTruthy();
  });

  it("resumes where it stopped, and a finished guide opens Home", async () => {
    localStorage.setItem("pn.firstrun.step", "4");
    const first = render(<App />);
    expect(await screen.findByRole("heading", { name: "AI for tips and notes" })).toBeTruthy();
    first.unmount();
    localStorage.setItem("pn.firstrun.done", "1");
    render(<App />);
    expect(await screen.findByRole("heading", { name: "Start a call" })).toBeTruthy();
  });
});

describe("Home and Settings", () => {
  beforeEach(() => localStorage.setItem("pn.firstrun.done", "1"));

  it("says before a call that without an AI way it records and transcribes only, and Connect AI opens Settings (D17)", async () => {
    answers.pn_ai_way = { key: false, claudeCode: false, route: "none" };
    render(<App />);
    const card = await screen.findByTestId("ready-transcript");
    expect(card.textContent).toContain("Only recording and transcript");
    fireEvent.click(within(card).getByRole("button", { name: "Connect AI" }));
    expect(await screen.findByRole("heading", { name: "Settings" })).toBeTruthy();
  });

  it("finds a setting by its words, opens its page and marks it (H3 search, PB-404)", async () => {
    answers.pn_ai_way = { key: false, claudeCode: false, route: "none" };
    render(<App />);
    fireEvent.click(within(await screen.findByTestId("ready-transcript")).getByRole("button", { name: "Connect AI" }));
    await screen.findByRole("heading", { name: "Settings" });
    const box = screen.getByRole("searchbox", { name: "Search" });
    fireEvent.change(box, { target: { value: "UPDATES" } });
    await waitFor(() => expect(screen.getByTestId("settings-search-count").textContent).toMatch(/^Found: [1-9]/));
    fireEvent.click(within(screen.getByTestId("settings-results")).getByRole("button", { name: "Updates" }));
    const upd = document.getElementById("h-upd")!.closest("section")!;
    await waitFor(() => expect(upd.classList.contains("setting-mark")).toBe(true));
    expect(upd.closest(".settings-page")!.hasAttribute("hidden")).toBe(false);
    expect(upd.closest(".settings-page")!.getAttribute("data-pane")).toBe("about");
    expect((screen.getByRole("searchbox", { name: "Search" }) as HTMLInputElement).value).toBe("");
    fireEvent.change(screen.getByRole("searchbox", { name: "Search" }), { target: { value: "zebra quantum" } });
    await waitFor(() => expect(screen.getByTestId("settings-search-count").textContent).toContain("Nothing found"));
    fireEvent.keyDown(screen.getByRole("searchbox", { name: "Search" }), { key: "Escape" });
    await waitFor(() => expect(screen.queryByTestId("settings-results")).toBeNull());
  });

  it("shows no transcript-only card when the AI way is there", async () => {
    answers.pn_ai_way = { key: true, claudeCode: false, route: "api" };
    render(<App />);
    await screen.findByRole("heading", { name: "Start a call" });
    await waitFor(() => expect(calls.some((x) => x.cmd === "pn_ai_way")).toBe(true));
    expect(screen.queryByTestId("ready-transcript")).toBeNull();
  });

  it("offers to continue the last ended call and starts it with continueCall (A16)", async () => {
    answers.pn_continue_offer = { file: "C:\\Users\\Mike\\Documents\\Pacenote\\live\\2026-12-21-0930-weekly.app.md", title: "Weekly with Mike", until: "2026-12-21T11:00:00", parts: 1 };
    answers.pn_call_start = null;
    render(<App />);
    const box = await screen.findByTestId("continue");
    expect(box.textContent).toContain('Continue "Weekly with Mike" with live tips. Available until 11:00.');
    fireEvent.click(within(box).getByRole("button", { name: "Continue call" }));
    await waitFor(() => expect(calls.some((x) => x.cmd === "pn_call_start")).toBe(true));
    expect(calls.find((x) => x.cmd === "pn_call_start")?.args).toEqual({ args: { title: "Weekly with Mike", meLang: "uk", otherLangs: ["en"], uiLang: "en", continueCall: true } });
  });

  it("shows the variant's label next to the product name, and none for Prod (E8)", async () => {
    answers.pn_overview = { ...overview, line: { ...overview.line, badge: "Dev" } };
    const r = render(<App />);
    expect((await screen.findByTestId("variant-badge")).textContent).toBe("Dev");
    r.unmount();
    answers.pn_overview = overview;
    render(<App />);
    await screen.findByRole("heading", { name: "Start a call" });
    expect(screen.queryByTestId("variant-badge")).toBeNull();
  });

  it("starts a call with the chosen interface language", async () => {
    localStorage.setItem("pn.lang", "uk");
    render(<App />);
    await openForm();
    const input = await screen.findByLabelText("Назва дзвінка");
    fireEvent.change(input, { target: { value: "Weekly sync with Mike" } });
    answers.pn_call_start = null;
    fireEvent.click(screen.getByText("Почати дзвінок", { selector: "button" }));
    await waitFor(() => expect(calls.some((c) => c.cmd === "pn_call_start")).toBe(true));
    const start = calls.find((c) => c.cmd === "pn_call_start");
    expect(start?.args).toEqual({ args: { title: "Weekly sync with Mike", meLang: "uk", otherLangs: ["en"], uiLang: "uk", standby: true } });
    expect(document.documentElement.lang).toBe("uk");
    expect(calls.some((c) => c.cmd === "pn_set_lang")).toBe(true);
  });

  it("a plan without live tips shows why and starts no call (G3, ModuleGate)", async () => {
    forgetRights();
    localStorage.setItem("pn.firstrun.done", "1");
    answers.pn_account = { ok: true, rights: { basis: "live", stale_days: 0, org: "o1", plan: "Free", trial_days_left: null,
      levels: { live_tips: "off" }, ranks: { live_tips: ["off", "on"] }, locked: ["live_tips"], quotas_exhausted: [],
      all_plans_free: true, required_plan: { live_tips: "solo" }, can_request_plan: false, quotas: {}, quota_module: {} } };
    answers.pn_analytics = { ok: true };
    render(<App />);
    await openForm();
    const input = await screen.findByLabelText("Call title");
    fireEvent.change(input, { target: { value: "Weekly sync with Emily" } });
    answers.pn_call_start = null;
    fireEvent.click(screen.getByText("Start call", { selector: "button" }));
    const panel = await screen.findByTestId("module-locked");
    expect(panel.textContent).toContain("Included in the Solo plan");
    expect(calls.some((c) => c.cmd === "pn_call_start")).toBe(false);
    forgetRights();
  });

  it("lists recent calls and shows the notes as safe text, never as HTML", async () => {
    answers.pn_calls_list = [{ id: "2026-12-16-2121-weekly.app.md", title: "Weekly sync with Mike", date: "2026-12-16", time: "21:21", minutes: 34, hasNotes: true }];
    answers.pn_call_notes = "# Notes\n- <script>window.__x=1</script>\n- <img src=x onerror=\"window.__x=1\">\n- [click](javascript:alert(1))\n- **Emily** sends the plan";
    render(<App />);
    fireEvent.click(await screen.findByLabelText("Open the call Weekly sync with Mike"));
    const body = await screen.findByTestId("notes-body");
    expect(body.querySelector("script, img, a")).toBeNull();
    expect(body.textContent).toContain("<script>window.__x=1</script>");
    expect(body.textContent).toContain("click (javascript:alert(1))");
    expect(body.querySelector("strong")?.textContent).toBe("Emily");
    expect((window as unknown as { __x?: number }).__x).toBeUndefined();
    expect(calls.find((c) => c.cmd === "pn_call_notes")?.args).toEqual({ id: "2026-12-16-2121-weekly.app.md" });
  });

  it("settings: engine controls say 'Not available in this build' when the commands are missing, no error", async () => {
    render(<App />);
    fireEvent.click(await screen.findByText("Settings", { selector: "nav button" }));
    fireEvent.click(await screen.findByRole("button", { name: "Components" }));
    expect((await screen.findByTestId("engine-unavailable")).textContent).toBe("Not available in this build");
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.getByText("C:\\data")).toBeTruthy();
  });

  it("settings: shows the engine and removes it when the commands exist", async () => {
    answers.pn_engine_info = { installed: true, version: "1.2", sizeBytes: 640_000_000 };
    answers.pn_engine_remove = null;
    render(<App />);
    fireEvent.click(await screen.findByText("Settings", { selector: "nav button" }));
    fireEvent.click(await screen.findByRole("button", { name: "Components" }));
    expect(await screen.findByText(/Installed\. Version 1\.2\. 640 MB on disk\./)).toBeTruthy();
    expect(document.querySelector(".danger")).toBeNull(); // no red for actions: the opener
    fireEvent.click(screen.getByText("Remove the speech engine"));
    expect(document.querySelector(".danger")).toBeNull(); // and the confirm row
    fireEvent.click(within(screen.getByRole("alertdialog")).getByText("Remove"));
    await waitFor(() => expect(calls.some((c) => c.cmd === "pn_engine_remove")).toBe(true));
    expect(await screen.findByText("The speech engine was removed.")).toBeTruthy();
  });
});

describe("D9 and D10: meetings", () => {
  beforeEach(() => localStorage.setItem("pn.firstrun.done", "1"));

  it("a meeting app on the microphone shows a banner; Start tips names the call and starts it, never by itself", async () => {
    render(<App />);
    await screen.findByRole("heading", { name: "Start a call" });
    expect(screen.queryByTestId("meeting-offer")).toBeNull();
    emit("pn://meeting-suggest", { app: "Zoom" });
    const offer = await screen.findByTestId("meeting-offer");
    expect(within(offer).getByRole("heading").textContent).toBe("Zoom is using the microphone");
    expect(calls.some((c) => c.cmd === "pn_call_start")).toBe(false);
    answers.pn_call_start = null;
    fireEvent.click(within(offer).getByText("Start tips"));
    await waitFor(() => expect(calls.some((c) => c.cmd === "pn_call_start")).toBe(true));
    expect(calls.find((c) => c.cmd === "pn_call_start")?.args).toEqual({ args: { title: "Zoom meeting", meLang: "uk", otherLangs: ["en"], uiLang: "en", standby: true } });
  });

  it("D9, the calendar half: a call that begins now is offered by its title and starts with its event, not opened again", async () => {
    render(<App />);
    await screen.findByRole("heading", { name: "Start a call" });
    const event = { key: "k1", id: "ev1", uid: "ev1-ical@google.com", account: "mike@example.com", title: "Weekly sync with Emily",
      start: "2026-12-21T10:00:00Z", end: "2026-12-21T10:30:00Z", link: "https://meet.google.com/abc", place: "now", people: [] };
    emit("pn://meeting-suggest", { app: "Google Meet", event });
    const offer = await screen.findByTestId("meeting-offer");
    expect(within(offer).getByRole("heading").textContent).toBe("Start tips for Weekly sync with Emily?");
    answers.pn_call_start = null;
    answers.pn_upnext_started = null;
    fireEvent.click(within(offer).getByText("Start tips"));
    await waitFor(() => expect(calls.some((c) => c.cmd === "pn_call_start")).toBe(true));
    const args = (calls.find((c) => c.cmd === "pn_call_start")?.args as { args: Record<string, unknown> }).args;
    expect(args.title).toBe("Weekly sync with Emily");
    expect(args.eventId).toBe("ev1");
    // C9 behind the plan's gate (G3): the event's Meet link and start still reach the shell for the read after the call
    expect(args.meetLink).toBe("https://meet.google.com/abc");
    expect(args.eventStartMs).toBe(Date.parse("2026-12-21T10:00:00Z"));
    expect(args.eventUid).toBe("ev1-ical@google.com");      // PB-388: the call's event key is made from it after the call
    expect(calls.some((c) => c.cmd === "pn_open_meeting")).toBe(false);
    expect(calls.find((c) => c.cmd === "pn_upnext_started")?.args).toEqual({ key: "k1" });
  });

  it("a typed title wins over the offer's name, Not now hides the banner, the shell's null hides it too", async () => {
    answers.pn_meeting_offer = { app: "Microsoft Teams" };
    answers.pn_meeting_dismiss = null;
    localStorage.setItem("pn.lang", "uk");
    render(<App />);
    const offer = await screen.findByTestId("meeting-offer");
    expect(within(offer).getByRole("heading").textContent).toBe("Microsoft Teams використовує мікрофон");
    fireEvent.click(within(offer).getByText("Не зараз"));
    await waitFor(() => expect(screen.queryByTestId("meeting-offer")).toBeNull());
    expect(calls.some((c) => c.cmd === "pn_meeting_dismiss")).toBe(true);
    emit("pn://meeting-suggest", { app: "Zoom" });
    await screen.findByTestId("meeting-offer");
    emit("pn://meeting-suggest", { app: null });
    await waitFor(() => expect(screen.queryByTestId("meeting-offer")).toBeNull());
    emit("pn://meeting-suggest", { app: "Zoom" });
    await openForm();
    fireEvent.change(screen.getByLabelText("Назва дзвінка"), { target: { value: "Weekly sync with Emily" } });
    answers.pn_call_start = null;
    fireEvent.click(within(await screen.findByTestId("meeting-offer")).getByText("Почати підказки"));
    await waitFor(() => expect(calls.some((c) => c.cmd === "pn_call_start")).toBe(true));
    expect((calls.find((c) => c.cmd === "pn_call_start")?.args as { args: { title: string } }).args.title).toBe("Weekly sync with Emily");
  });

  it("settings: both switches are on by default and save to the shell", async () => {
    answers.pn_meeting_prefs = { stopOnEnd: true, suggest: true };
    answers.pn_meeting_prefs_set = null;
    render(<App />);
    fireEvent.click(await screen.findByText("Settings", { selector: "nav button" }));
    const stop = (await screen.findByLabelText("Stop the call when the meeting ends")) as HTMLInputElement;
    const suggest = screen.getByLabelText("Suggest starting tips when a meeting app takes the microphone") as HTMLInputElement;
    expect(stop.checked && suggest.checked).toBe(true);
    fireEvent.click(suggest);
    await waitFor(() => expect(calls.some((c) => c.cmd === "pn_meeting_prefs_set")).toBe(true));
    expect(calls.find((c) => c.cmd === "pn_meeting_prefs_set")?.args).toEqual({ prefs: { stopOnEnd: true, suggest: false } });
    expect(suggest.checked).toBe(false);
  });

  it("a build without the meeting commands shows no meeting card and no error", async () => {
    render(<App />);
    fireEvent.click(await screen.findByText("Settings", { selector: "nav button" }));
    await screen.findByText("C:\\data");
    expect(screen.queryByText("Meetings")).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
  });
});

describe("problems speak the window's language, raw text only under Details", () => {
  beforeEach(() => localStorage.setItem("pn.firstrun.done", "1"));

  const rawOnlyInDetails = (box: HTMLElement, raw: string) => {
    const details = box.querySelector("details");
    expect(details?.textContent).toContain(raw);
    const outside = Array.from(box.childNodes).filter((n) => n !== details).map((n) => n.textContent).join(" ");
    expect(outside).not.toContain(raw);
  };

  it("a failed start shows a Ukrainian lead, the raw error under Details and a Close button", async () => {
    localStorage.setItem("pn.lang", "uk");
    answers.pn_call_start = new Error("recorder: spawn failed (os error 2)");
    render(<App />);
    await openForm();
    fireEvent.change(await screen.findByLabelText("Назва дзвінка"), { target: { value: "Weekly sync with Mike" } });
    fireEvent.click(screen.getByText("Почати дзвінок", { selector: "button" }));
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("Не вдалося почати дзвінок");
    expect(within(alert).getByText("Подробиці")).toBeTruthy();
    rawOnlyInDetails(alert.querySelector("[data-testid=problem-banner]") as HTMLElement, "recorder: spawn failed (os error 2)");
    fireEvent.click(within(alert).getByRole("button", { name: "Закрити" }));
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("the banner follows a language change made after the problem", async () => {
    render(<App />);
    await screen.findByRole("heading", { name: "Start a call" });
    emit("pn://setup-done", { ok: false, error: "pip exit 1" });
    expect((await screen.findByRole("alert")).textContent).toContain("Could not install the speech engine");
    fireEvent.click(screen.getByText("Settings", { selector: "nav button" }));
    fireEvent.change(await screen.findByLabelText("Language of the window"), { target: { value: "uk" } });
    expect((await screen.findByRole("alert")).textContent).toContain("Не вдалося встановити рушій мовлення");
  });

  it("a speech engine that cannot start says so plainly on Home", async () => {
    answers.pn_overview = { ...overview, core: null, coreError: "python.exe: No such file" };
    render(<App />);
    const box = await screen.findByTestId("problem-core");
    expect(box.textContent).toContain("The speech engine could not start.");
    rawOnlyInDetails(box, "python.exe: No such file");
  });

  it("call errors get one plain lead with the details folded", async () => {
    answers.pn_call_state = { state: "recording", title: "Weekly sync with Mike", file: "f", startedAt: "", lines: 3, mic: "ok", systemAudio: "ok", queueS: 0, behind: false, callAudio: null, errors: ["audiocap: device lost"] };
    render(<App />);
    const box = await screen.findByTestId("problem-call");
    expect(box.textContent).toContain("Something went wrong in the call.");
    rawOnlyInDetails(box, "audiocap: device lost");
  });

  it("QA live (0.36.1): the line about a late transcript has its place before it is needed", async () => {
    const call = { state: "recording", title: "Weekly sync with Mike", file: "f", startedAt: "", lines: 3, mic: "ok", systemAudio: "ok", queueS: 0, behind: false, callAudio: null, errors: [] };
    answers.pn_call_state = call;
    render(<App />);
    expect((await screen.findByTestId("call-lag")).textContent).toBe("\u00a0");
    cleanup();
    answers.pn_call_state = { ...call, queueS: 12 };
    render(<App />);
    expect((await screen.findByTestId("call-lag")).textContent).toContain("12 s behind");
  });

  it("notes that cannot be opened get a plain lead", async () => {
    answers.pn_calls_list = [{ id: "2026-12-16-2121-weekly.app.md", title: "Weekly sync with Mike", date: "2026-12-16", time: "21:21", minutes: 34, hasNotes: true }];
    answers.pn_call_notes = new Error("Access is denied. (os error 5)");
    render(<App />);
    fireEvent.click(await screen.findByLabelText("Open the call Weekly sync with Mike"));
    const box = await screen.findByTestId("notes-error");
    expect(box.textContent).toContain("Could not open the notes.");
    rawOnlyInDetails(box, "Access is denied. (os error 5)");
  });

  it("starts right away when the person picks it, and says the transcript is finished in the background (A15, A22)", async () => {
    render(<App />);
    await openForm();
    fireEvent.change(await screen.findByLabelText("Call title"), { target: { value: "Weekly sync with Mike" } });
    fireEvent.change(screen.getByTestId("standby"), { target: { value: "now" } });
    expect(localStorage.getItem("pn.standby")).toBe("0");
    answers.pn_call_start = null;
    fireEvent.click(screen.getByText("Start call", { selector: "button" }));
    await waitFor(() => expect(calls.some((c) => c.cmd === "pn_call_start")).toBe(true));
    expect((calls.find((c) => c.cmd === "pn_call_start")!.args as { args: { standby: boolean } }).args.standby).toBe(false);
    emit("pn://call-done", { ok: true, file: "C:\\Docs\\2026-12-16-2121-weekly.app.md", error: null, finishing: true });
    expect((await screen.findByTestId("tail-finishing")).textContent).toContain("You can start the next call");
    emit("pn://call-finished", null);
    await waitFor(() => expect(screen.queryByTestId("tail-finishing")).toBeNull());
  });

  it("G8 (M2): Home reads its calls again when a pass removed a call from this PC (QA of 7736983c)", async () => {
    localStorage.setItem("pn.firstrun.done", "1");
    render(<App />);
    await screen.findByRole("heading", { name: "Start a call" });
    await waitFor(() => expect(handlers["pn://m2-calls"]?.size).toBeTruthy());
    const before = calls.filter((c) => c.cmd === "pn_calls_list").length;
    emit("pn://m2-calls", null);
    await waitFor(() => expect(calls.filter((c) => c.cmd === "pn_calls_list").length).toBe(before + 1));
  });

  it("notes that cannot be written get a plain lead", async () => {
    render(<App />);
    await screen.findByRole("heading", { name: "Start a call" });
    emit("pn://call-done", { ok: true, file: "C:\\Docs\\2026-12-16-2121-weekly.app.md", error: null });
    emit("pn://call-notes", { ok: false, path: null, error: "claude: 401 invalid x-api-key" });
    const box = await screen.findByTestId("problem-notes");
    expect(box.textContent).toContain("Could not write the notes of the call.");
    rawOnlyInDetails(box, "claude: 401 invalid x-api-key");
  });
});

describe("the frame (PB-449)", () => {
  beforeEach(() => localStorage.setItem("pn.firstrun.done", "1"));

  it("the side menu opens every screen of today, and New leads to Home's own controls", async () => {
    answers.pn_calls_list = [{ id: "c1", title: "Weekly with Mike", date: "2026-12-20", time: "10:00", minutes: 30, hasNotes: true }];
    render(<App />);
    await screen.findByRole("heading", { name: "Start a call" });
    const nav = screen.getByRole("navigation", { name: "Main" });
    expect(within(nav).getByRole("button", { name: "Day" }).getAttribute("aria-current")).toBe("page");
    fireEvent.click(within(nav).getByRole("button", { name: "Calls" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Calls" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Open the call Weekly with Mike" })).toBeTruthy();
    expect(within(nav).getByRole("button", { name: "Calls" }).getAttribute("aria-current")).toBe("page");
    fireEvent.click(screen.getByRole("button", { name: "Insights" }));
    await waitFor(() => expect(within(nav).getByRole("button", { name: "Calls" }).getAttribute("aria-current")).toBe("page"));
    fireEvent.click(within(nav).getByRole("button", { name: "Search the calls" }));
    await waitFor(() => expect(document.activeElement?.getAttribute("type")).toBe("search"));
    fireEvent.click(within(nav).getByRole("button", { name: "Settings" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Settings" })).toBeTruthy();
    fireEvent.click(within(nav).getByRole("button", { name: "New call" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "New call" }));
    await waitFor(() => expect(document.activeElement?.id).toBe("call-title"));
    expect(within(nav).getByRole("button", { name: "Day" }).getAttribute("aria-current")).toBe("page");
    fireEvent.click(within(nav).getByRole("button", { name: "Tasks" }));
    await waitFor(() => expect(within(nav).getByRole("button", { name: "Tasks" }).getAttribute("aria-current")).toBe("page"));
  });

  it("PB-403: Home holds the next call, the day and the recent calls; the rest moved and nothing is lost", async () => {
    answers.pn_calls_list = [{ id: "c1", title: "Weekly with Mike", date: "2026-12-20", time: "10:00", minutes: 30, hasNotes: true }];
    answers.pn_register = { ok: true, mine: [], theirs: [], done: [] };
    render(<App />);
    await screen.findByRole("heading", { name: "Start a call" });
    const home = screen.getByRole("main");
    expect(within(home).getByTestId("next-call")).toBeTruthy();
    expect(within(home).getByRole("button", { name: "Open the call Weekly with Mike" })).toBeTruthy();
    // tasks are in Tasks, the numbers in Statistics (from Calls), the search in the header, Transcribe in New
    for (const id of ["week", "transcribe", "prepare", "home-form"]) expect(within(home).queryByTestId(id)).toBeNull();
    expect(within(home).queryByRole("searchbox")).toBeNull();
    expect(within(home).queryByLabelText("Call title")).toBeNull();
    expect(screen.getByTestId("head-search")).toBeTruthy();
    // a call by hand: one button opens the form, the languages are a button before Start, Close goes back to the day
    fireEvent.click(within(home).getByTestId("start-form"));
    const form = await screen.findByTestId("home-form");
    const buttons = within(form).getAllByRole("button").map((b) => b.getAttribute("data-testid") ?? b.textContent);
    expect(buttons.indexOf("call-lang")).toBeLessThan(buttons.indexOf("Start call"));
    expect(within(home).queryByTestId("next-call")).toBeNull();
    fireEvent.click(within(form).getByTestId("form-close"));
    expect(await screen.findByTestId("next-call")).toBeTruthy();
    // New > Transcribe a recording and New > Plan a call open their forms on Home
    const nav = screen.getByRole("navigation", { name: "Main" });
    fireEvent.click(within(nav).getByRole("button", { name: "New call" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "Transcribe a recording" }));
    expect(await screen.findByTestId("transcribe")).toBeTruthy();
    fireEvent.click(within(nav).getByRole("button", { name: "New call" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "Plan a call" }));
    // PB-400: the form holds the entry; the Meeting Sheet itself is on the call's own page. The title takes the focus
    expect(await screen.findByTestId("prepare-entry")).toBeTruthy();
    expect(screen.queryByTestId("prepare")).toBeNull();
    await waitFor(() => expect(document.activeElement).toBe(screen.getByLabelText("Call title")));
    // On you is on Tasks
    fireEvent.click(within(nav).getByRole("button", { name: "Tasks" }));
    await waitFor(() => expect(calls.some((x) => x.cmd === "pn_register")).toBe(true));
    expect(screen.getByTestId("tracker")).toBeTruthy();
  });

  it("the first run and a call keep the window to themselves: no side menu", async () => {
    localStorage.clear();
    render(<App />);
    await screen.findByRole("heading", { name: "Welcome to Pacenote" });
    expect(screen.queryByRole("navigation")).toBeNull();
  });
});
