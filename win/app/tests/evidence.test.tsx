// @vitest-environment jsdom
// B16, C6: the sheet wizard's related evidence row (the Mac's SheetEvidencePreviewRow), the calls removed from Home
// with Show again, and the project index behind Ask, over pn_memory.
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

type A = { op: string; args?: Record<string, unknown> };
let answer: (a: A) => unknown = () => ({});
const invoke = vi.fn(async (cmd: string, a?: unknown) => (cmd === "pn_memory" ? answer(a as A) : undefined));
vi.mock("@tauri-apps/api/core", () => ({ invoke: (c: string, a?: unknown) => invoke(c, a) }));

import { EvidenceRow, evidenceRequest, excludePaths, refKey, toggled, type EvChoices } from "../src/evidencewiz";
import { MemoryCard, callId, indexLine } from "../src/memory";
import { translator } from "../src/i18n";
import { useState } from "react";
import { hideCall } from "../src/screens";
import type { Ctx } from "../src/ctx";

const t = translator("en");
const IID = "0123456789abcdef";
const IID2 = "fedcba9876543210";
const ops = (op: string) => invoke.mock.calls.map((c) => c[1] as A).filter((a) => a.op === op);
afterEach(() => { cleanup(); invoke.mockClear(); answer = () => ({}); });

describe("the wizard's choices", () => {
  it("follows EvidencePrep", () => {
    expect(toggled([IID], IID2, false)).toEqual([IID, IID2]);
    expect(toggled([IID, IID2], IID, true)).toEqual([IID2]);
    expect(toggled([], "nope", false)).toEqual([]);
    expect(refKey({ uri: "https://www.linkedin.com/in/mike" })).toBeNull();
    expect(excludePaths([{ path: "C:/p/a.md" }], ["C:/p/a.md", "C:/p/old.md", "https://linkedin.com/in/emily"])).toEqual(["C:/p/old.md"]);
    const c: EvChoices = { off: true, unticked: [IID2, "bad", IID], exclude_paths: [] };
    expect(evidenceRequest(c, [])).toEqual({ exclude_paths: [], exclude_items: [IID, IID2], off: true });
  });
});

function Row({ start }: { start?: Partial<EvChoices> }) {
  const [c, setC] = useState<EvChoices | null>(null);
  answer = (a) => {
    if (a.op === "choices") return { on: true, choices: start ?? {} };
    if (a.op === "preview") return { on: true, preview: { items: [{ item_id: IID, reason: "Agreed on Nov 3" }] },
      lines: [{ key: "ev.wiz.items.one", vars: { n: "1" } }] };
    return {};
  };
  return (
    <>
      <EvidenceRow t={t} lang="en" title="Weekly sync" request={() => ({ title: "Weekly sync" })} sources={[]} choices={c} setChoices={setC} />
      <pre data-testid="req">{c ? JSON.stringify(evidenceRequest(c, [])) : ""}</pre>
    </>
  );
}

describe("the related evidence row", () => {
  it("shows the preview, unticks an item and leaves the block out", async () => {
    render(<Row />);
    expect(await screen.findByText(/1 related item/, {}, { timeout: 3000 })).toBeTruthy();
    expect(ops("choices")[0]!.args).toEqual({ title: "Weekly sync" });
    expect(ops("preview")[0]!.args).toMatchObject({ lang: "en", choices: { off: false } });
    fireEvent.click(screen.getByText("Show items"));
    fireEvent.click(screen.getByLabelText("Agreed on Nov 3"));
    expect(JSON.parse(screen.getByTestId("req").textContent!).exclude_items).toEqual([IID]);
    fireEvent.click(screen.getByLabelText("Related evidence (project memory)"));
    expect(await screen.findByText("Not used for this sheet.")).toBeTruthy();
    expect(JSON.parse(screen.getByTestId("req").textContent!).off).toBe(true);
  });

  it("starts from the series' remembered choices", async () => {
    render(<Row start={{ off: true, unticked: [IID] }} />);
    expect(await screen.findByText("Not used for this sheet.", {}, { timeout: 3000 })).toBeTruthy();
    expect((screen.getByLabelText("Related evidence (project memory)") as HTMLInputElement).checked).toBe(false);
  });

  it("is not there with project memory off", async () => {
    answer = (a) => (a.op === "choices" ? { on: false, choices: {} } : { on: false, preview: null, lines: [] });
    const Off = () => {
      const [c, setC] = useState<EvChoices | null>(null);
      return <EvidenceRow t={t} lang="en" title="Weekly sync" request={() => ({})} sources={[]} choices={c} setChoices={setC} />;
    };
    render(<Off />);
    await waitFor(() => expect(ops("preview").length).toBe(1), { timeout: 3000 });
    expect(screen.queryByTestId("evidence-row")).toBeNull();
  });
});

describe("Settings > Project memory", () => {
  const status = { on: true, paused: false, call_active: false, orphans: [], projects: [] };

  it("lists the calls removed from Home and shows one again", async () => {
    let hidden = [{ file: "C:\\p\\live\\2026-12-01-1000-weekly.md" }];
    answer = (a) => {
      if (a.op === "status") return status;
      if (a.op === "hidden") return { calls: hidden };
      if (a.op === "hide") { hidden = []; return { ok: true }; }
      if (a.op === "index_status") return { index: false, retry: null };
      return {};
    };
    render(<MemoryCard t={t} lang="en" />);
    expect(await screen.findByText("2026-12-01-1000-weekly.md")).toBeTruthy();
    fireEvent.click(screen.getByText("Show again"));
    await waitFor(() => expect(screen.queryByTestId("hidden-calls")).toBeNull());
    expect(ops("hide")[0]!.args).toEqual({ id: "2026-12-01-1000-weekly.md", hidden: false });
    expect(callId("/p/live/x.md")).toBe("x.md");
  });

  it("reindexes the project on a click and says the index's state", async () => {
    answer = (a) => (a.op === "status" ? status : a.op === "index" ? { status: "done", index: true } : a.op === "index_status" ? { index: false, retry: null } : {});
    render(<MemoryCard t={t} lang="en" />);
    expect(await screen.findByText(/Not built yet/)).toBeTruthy();
    fireEvent.click(screen.getByText("Reindex now"));
    expect(await screen.findByText(/Ready: Ask finds/)).toBeTruthy();
    expect(indexLine(t, { index: true, retry: { failures: 4 } }, null)).toContain("Stopped");
    expect(indexLine(t, null, { status: "wait" })).toContain("tries again");
    expect(indexLine(t, null, { status: "call" })).toContain("call to end");
  });
});

describe("Remove from this list on Home", () => {
  it("hides the call and loads Home again", async () => {
    answer = () => ({ ok: true, hidden: true });
    const reload = vi.fn();
    hideCall({ reload, report: vi.fn() } as unknown as Ctx, "2026-12-01-1000-weekly.md");
    await waitFor(() => expect(reload).toHaveBeenCalled());
    expect(ops("hide")[0]!.args).toEqual({ id: "2026-12-01-1000-weekly.md", hidden: true });
  });
});
