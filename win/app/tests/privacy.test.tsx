// @vitest-environment jsdom
// W15 (parity G7): Settings > Privacy > Help improve Pacenote over the core's analytics consent.
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

let consent = true;
const invoke = vi.fn(async (cmd: string, args?: { op: string; on?: boolean }) => {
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
afterEach(() => { cleanup(); invoke.mockClear(); consent = true; });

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
  });

  it("is not shown in a build without analytics", async () => {
    invoke.mockRejectedValueOnce(new Error("Command pn_analytics not found"));
    render(<PrivacyCard t={t} />);
    await waitFor(() => expect(invoke).toHaveBeenCalled());
    expect(screen.queryByText("Help improve Pacenote")).toBeNull();
  });
});
