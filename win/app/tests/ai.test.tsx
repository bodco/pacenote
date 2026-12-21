// @vitest-environment jsdom
// B2, B3, F6, F7, F9: Settings > AI with the shell faked.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

const calls: { cmd: string; args: any }[] = [];
let answers: Record<string, unknown | ((args: any) => unknown)> = {};
vi.mock("@tauri-apps/api/core", () => ({
  invoke: async (cmd: string, args?: any) => {
    calls.push({ cmd, args });
    if (!(cmd in answers)) throw `Command ${cmd} not found`;
    const a = answers[cmd];
    return typeof a === "function" ? (a as (x: any) => unknown)(args) : a;
  },
}));

import { AiCard, choicesFor, itemText, moved, type AiStatus } from "../src/aiview";
import { translator } from "../src/i18n";
import en from "../src/i18n/ai.en.json";
import uk from "../src/i18n/ai.uk.json";

const t = translator("en");
const chain = ["code", "codex", "api", "openai", "gemini", "local"].map((route) => ({ route, on: true })) as AiStatus["settings"]["chain"];
const status = (over: Partial<AiStatus> = {}): AiStatus => ({
  ok: true, connected: ["code", "api"],
  settings: { prep: "code", tips: "api", after: "code", autoSwitch: true, localFallback: true, geminiFallback: false, chain,
    openaiPrep: "gpt-6.1-sol", openaiTips: "gpt-6-luna", openaiAfter: "gpt-6.1-sol",
    geminiPrep: "gemini-3.8-flash", geminiTips: "gemini-3.5-flash-lite", geminiAfter: "gemini-3.8-flash" },
  ways: [
    { route: "code", connected: true, kind: "account", down: false, reason: null, installed: true, signed_in: true },
    { route: "codex", connected: false, kind: "account", down: false, reason: null, installed: true, signed_in: false },
    { route: "api", connected: true, kind: "key", down: false, reason: null, has_key: true },
    { route: "openai", connected: false, kind: "key", down: false, reason: null, has_key: false },
    { route: "gemini", connected: false, kind: "key", down: false, reason: null, has_key: false },
    { route: "local", connected: false, kind: "local", down: false, reason: null, models: [] },
  ],
  health: { level: "ok", items: [] },
  ...over,
});
const catalog = (args: any) => args.req.op === "catalog"
  ? { entries: [{ id: args.req.provider === "openai" ? "gpt-7-nova" : "gemini-4-argon", label: "New", known: false }] }
  : status();

beforeEach(() => { calls.length = 0; answers = {}; });
afterEach(cleanup);

describe("Settings > AI", () => {
  it("has the same words in English and Ukrainian", () => {
    expect(Object.keys(uk).sort()).toEqual(Object.keys(en).sort());
    const vars = (s: string) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();
    for (const k of Object.keys(en)) expect(vars((uk as any)[k]), k).toEqual(vars((en as any)[k]));
    expect(JSON.stringify(en) + JSON.stringify(uk)).not.toContain("\u2014");
  });

  it("is hidden in a build without the AI commands", async () => {
    const { container } = render(<AiCard t={t} lang="en" />);
    await waitFor(() => expect(calls.length).toBe(1));
    expect(container.textContent).toBe("");
  });

  it("shows the health, marks what is not connected and saves a job's AI", async () => {
    answers = { pn_ai: catalog };
    render(<AiCard t={t} lang="en" />);
    expect(await screen.findByTestId("ai-health-text")).toHaveProperty("textContent", "Every job has a working AI.");
    const prep = screen.getByTestId("ai-job-prep") as HTMLSelectElement;
    expect([...prep.options].map((o) => o.textContent)).toContain("ChatGPT account (Codex) (not connected)");
    expect([...(screen.getByTestId("ai-job-tips") as HTMLSelectElement).options].map((o) => o.value)).not.toContain("local");
    fireEvent.change(prep, { target: { value: "codex" } });
    await waitFor(() => expect(calls.some((c) => c.args?.req?.op === "set" && c.args.req.patch.prep === "codex")).toBe(true));
    await waitFor(() => expect((screen.getByTestId("ai-model-openai-prep") as HTMLSelectElement).options.length).toBe(2));
    expect(screen.getByTestId("ai-model-openai-prep").textContent).toContain("New (price not known yet)");
  });

  it("names a rejected key and no credit as alerts", async () => {
    answers = { pn_ai: () => status({ health: { level: "bad", items: [
      { route: "api", reason: "key_rejected", used: true }, { route: "gemini", reason: "no_credit", used: false }] } }) };
    render(<AiCard t={t} lang="en" />);
    const alerts = await screen.findByTestId("ai-alerts");
    expect(alerts.textContent).toContain("Claude API: the key was rejected");
    expect(alerts.textContent).toContain("Gemini API: no credit or quota");
    expect(screen.getByTestId("ai-health").getAttribute("aria-label")).toBe("A job needs your attention.");
  });

  it("saves an OpenAI key through the shell and opens the ChatGPT sign-in", async () => {
    answers = { pn_ai: catalog, pn_ai_key_set: status({ connected: ["code", "api", "openai"] }), pn_ai_signin: null };
    render(<AiCard t={t} lang="en" />);
    const box = await screen.findByLabelText("Paste the OpenAI API key");
    fireEvent.change(box, { target: { value: "sk-test-123" } });
    fireEvent.click(screen.getAllByRole("button", { name: "Save key" })[0]!);
    await waitFor(() => expect(calls.find((c) => c.cmd === "pn_ai_key_set")?.args).toEqual({ provider: "openai", key: "sk-test-123" }));
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => expect(calls.find((c) => c.cmd === "pn_ai_signin")?.args).toEqual({ kind: "codex" }));
  });

  it("moves an AI in the order and words the alerts", () => {
    expect(moved(chain, 0, 1).map((c) => c.route).slice(0, 2)).toEqual(["codex", "code"]);
    expect(moved(chain, 0, -1)).toBe(chain);
    expect(choicesFor("tips")).not.toContain("local");
    expect(itemText(t, { route: null, reason: "no_ai", job: "tips", used: true }, "en")).toBe("During the call: no AI is connected for this job.");
    expect(itemText(t, { route: "code", reason: "limit", used: true }, "en")).toBe("Claude account (Claude Code): the usage limit is reached.");
    expect(translator("uk")("winai.job.prep")).toBe("Підготовка");
  });
});
