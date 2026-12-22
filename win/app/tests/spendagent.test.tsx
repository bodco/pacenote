// @vitest-environment jsdom
// F8 and the call agent's component inside W15's Spending and Call agent cards, with the shell faked.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

const calls: { cmd: string; args: any }[] = [];
let answers: Record<string, unknown> = {};
vi.mock("@tauri-apps/api/core", () => ({
  invoke: async (cmd: string, args?: any) => {
    calls.push({ cmd, args });
    if (!(cmd in answers)) throw `Command ${cmd} not found`;
    return answers[cmd];
  },
}));
const handlers: Record<string, (e: { payload: unknown }) => void> = {};
vi.mock("@tauri-apps/api/event", () => ({
  listen: async (name: string, h: (e: { payload: unknown }) => void) => { handlers[name] = h; return () => { delete handlers[name]; }; },
}));

import { AgentComponent, ProviderLimits, spendLine, type SpendRow } from "../src/spendagent";
import { itemText } from "../src/aiview";
import { translator } from "../src/i18n";
import type { Settings } from "../src/settingsmodel";

const t = translator("en");
const s = { providerBudgets: { claude: { monthlyUSD: 10, alertPercent: 80 }, openai: { monthlyUSD: 0, alertPercent: 80 }, gemini: { monthlyUSD: 0, alertPercent: 80 } } } as unknown as Settings;
const row = (over: Partial<SpendRow> = {}): SpendRow => ({ provider: "claude", spent: 8.5, monthlyUSD: 10, alertPercent: 80, level: "alert", ...over });

beforeEach(() => { calls.length = 0; answers = {}; });
afterEach(cleanup);

describe("Settings > Spending: the monthly limit per provider", () => {
  it("words each level with the numbers", () => {
    expect(spendLine(t, row())).toBe("Claude: $8.50 of $10 this month, past the 80% alert.");
    expect(spendLine(t, row({ level: "capped", spent: 10 }))).toContain("the $10 limit is reached");
    expect(spendLine(t, row({ provider: "openai", monthlyUSD: 0, level: "ok", spent: 1 }))).toBe("OpenAI: $1.00 this month, no limit.");
    expect(itemText(t, { route: "api", reason: "spend_capped", used: true }, "en")).toContain("Claude API: the monthly limit is reached");
  });

  it("shows only the providers with a key and saves a limit", async () => {
    answers = { pn_ai: { spending: [row()] } };
    const save = vi.fn();
    render(<ProviderLimits t={t} s={s} save={save} />);
    const box = await screen.findByLabelText("Claude, USD a month (0 for none)");
    expect(screen.queryByTestId("spend-openai")).toBeNull();
    fireEvent.change(box, { target: { value: "25" } });
    fireEvent.blur(box);
    expect(save).toHaveBeenCalledWith({ providerBudgets: { claude: { monthlyUSD: 25 } } });
  });

  it("is hidden in a build without the AI commands", async () => {
    const { container } = render(<ProviderLimits t={t} s={s} save={vi.fn()} />);
    await waitFor(() => expect(calls.length).toBe(1));
    expect(container.textContent).toBe("");
  });
});

describe("Settings > Call agent: the pinned component", () => {
  it("installs on a click and shows the version when done", async () => {
    answers = { pn_agent_component: { pinned: true, installed: false, version: null }, pn_agent_install: null };
    render(<AgentComponent t={t} />);
    fireEvent.click(await screen.findByRole("button", { name: "Install the call agent" }));
    await waitFor(() => expect(calls.find((c) => c.cmd === "pn_agent_install")?.args).toEqual({ remove: false }));
    answers.pn_agent_component = { pinned: true, installed: true, version: "0.2.178" };
    await waitFor(() => expect(handlers["pn://agent-done"]).toBeDefined());
    handlers["pn://agent-done"]!({ payload: { ok: true, error: null } });
    expect(await screen.findByText("Claude Agent SDK 0.2.178 is installed.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Remove the call agent" })).toBeTruthy();
  });

  it("says nothing in a build that carries no pin", async () => {
    answers = { pn_agent_component: { pinned: false, installed: false, version: null } };
    const { container } = render(<AgentComponent t={t} />);
    await waitFor(() => expect(calls.length).toBe(1));
    expect(container.textContent).toBe("");
  });
});
