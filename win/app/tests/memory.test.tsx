// @vitest-environment jsdom
// B16: Settings > Project memory (the Mac's EvidenceSettingsView) over pn_memory.
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

const answers: Record<string, unknown> = {};
const invoke = vi.fn(async (cmd: string, args?: unknown) => {
  const a = answers[cmd];
  return typeof a === "function" ? (a as (x: unknown) => unknown)(args) : a;
});
vi.mock("@tauri-apps/api/core", () => ({ invoke: (c: string, a?: unknown) => invoke(c, a) }));

import { MemoryCard, projectLine, summary, type MemStatus } from "../src/memory";
import { translator } from "../src/i18n";

const t = translator("en");
const status: MemStatus = {
  on: true, paused: false, call_active: false, orphans: [],
  projects: [
    { slug: "northwind", name: "Northwind", uid: "u1", last_pass: "2026-12-21T10:00:00Z", failed: false },
    { slug: "contoso", name: "Contoso", uid: "u2", last_pass: null, failed: false },
  ],
};

afterEach(() => { cleanup(); invoke.mockClear(); for (const k of Object.keys(answers)) delete answers[k]; });

describe("project memory", () => {
  it("says each project's state in the Mac's words", () => {
    expect(summary(t, status)).toBe("On. 1 of 2 projects up to date, no AI used today.");
    expect(projectLine(t, status.projects[1]!, "en")).toBe("Not ready yet, it builds by itself");
    expect(projectLine(t, { ...status.projects[0]!, failed: true }, "en")).toBe("Could not update. Pacenote tries again later.");
    expect(projectLine(t, status.projects[0]!, "en")).toMatch(/^Up to date, /);
    expect(summary(t, { ...status, on: false })).toBe("Off. Pacenote does not keep a memory of your projects.");
  });

  it("runs Update now for one project and reads the status again", async () => {
    answers.pn_memory = (a: unknown) => ((a as { op: string }).op === "status" ? status : { ok: true, ran: [] });
    render(<MemoryCard t={t} lang="en" />);
    await screen.findByText("Northwind");
    fireEvent.click(screen.getAllByText("Update now")[0]!);
    await waitFor(() => expect(invoke).toHaveBeenCalledWith("pn_memory", { op: "tick", args: { trigger: "index_now", slug: "northwind" } }));
    await waitFor(() => expect(invoke.mock.calls.filter((c) => (c[1] as { op: string }).op === "status").length).toBe(2));
  });

  it("turns memory off through the switch", async () => {
    answers.pn_memory = (a: unknown) => ((a as { op: string }).op === "status" ? status : { ok: true });
    render(<MemoryCard t={t} lang="en" />);
    fireEvent.click(await screen.findByRole("checkbox"));
    await waitFor(() => expect(invoke).toHaveBeenCalledWith("pn_memory", { op: "flag", args: { on: false } }));
  });

  it("is not shown in a build without the command", async () => {
    answers.pn_memory = () => { throw "Command pn_memory not found"; };
    const { container } = render(<MemoryCard t={t} lang="en" />);
    await waitFor(() => expect(invoke).toHaveBeenCalled());
    expect(container.querySelector("#h-mem")).toBeNull();
  });
});
