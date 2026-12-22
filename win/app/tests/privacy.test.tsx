// @vitest-environment jsdom
// W15 (parity G7): Settings > Privacy > Help improve Pacenote over the core's analytics consent.
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

let consent = true;
let settings: Record<string, unknown> | null = null;
const invoke = vi.fn(async (cmd: string, args?: { op: string; on?: boolean; patch?: Record<string, unknown> }) => {
  if (cmd === "pn_settings_get" && settings) return { settings, startAtLogin: false };
  if (cmd === "pn_settings_set" && settings) { settings = { ...settings, ...args!.patch }; return { settings, startAtLogin: false }; }
  if (cmd !== "pn_analytics") throw new Error(`Command ${cmd} not found`);
  if (args!.op === "consent") {
    if (args!.on !== undefined) consent = args!.on;
    return { ok: true, on: consent };
  }
  return { ok: true, batches: 2, path: "C:/data/usage/next-batch.json" };
});
vi.mock("@tauri-apps/api/core", () => ({ invoke: (c: string, a?: never) => invoke(c, a) }));

import { PrivacyCard } from "../src/w15settings";
import { translator } from "../src/i18n";

const t = translator("en");
afterEach(() => { cleanup(); invoke.mockClear(); consent = true; settings = null; });

describe("Help improve Pacenote", () => {
  it("is on by default as on the Mac, turns off through the core and shows what is sent", async () => {
    render(<PrivacyCard t={t} />);
    const box = (await screen.findByLabelText("Help improve Pacenote")) as HTMLInputElement;
    expect(box.checked).toBe(true);
    fireEvent.click(box);
    await waitFor(() => expect(invoke).toHaveBeenCalledWith("pn_analytics", { op: "consent", on: false }));
    await waitFor(() => expect(box.checked).toBe(false));
    fireEvent.click(screen.getByText("Show what is sent"));
    expect((await screen.findByTestId("telemetry-shown")).textContent).toContain("2 batches waiting");
    // G7: the click is an action event of the catalog, on the settings screen
    expect(invoke).toHaveBeenCalledWith("pn_analytics", { op: "track", event: "action", props: { name: "show_what_is_sent" }, scr: "settings" });
  });

  it("Rate tips is on by default, saved in settings.json and says when Help improve Pacenote is off (C4)", async () => {
    settings = { tipFrequency: "normal" };
    render(<PrivacyCard t={t} />);
    const rate = (await screen.findByLabelText("Rate tips on some calls")) as HTMLInputElement;
    expect(rate.checked).toBe(true);
    expect(screen.queryByTestId("rate-needs-analytics")).toBeNull();
    fireEvent.click(screen.getByLabelText("Help improve Pacenote"));
    expect((await screen.findByTestId("rate-needs-analytics")).textContent).toContain("no tips are rated");
    fireEvent.click(rate);
    await waitFor(() => expect(invoke).toHaveBeenCalledWith("pn_settings_set", { patch: { shareQuality: false } }));
    await waitFor(() => expect(rate.checked).toBe(false));
  });

  it("is not shown in a build without analytics", async () => {
    invoke.mockRejectedValueOnce(new Error("Command pn_analytics not found"));
    render(<PrivacyCard t={t} />);
    await waitFor(() => expect(invoke).toHaveBeenCalled());
    expect(screen.queryByText("Help improve Pacenote")).toBeNull();
  });
});
