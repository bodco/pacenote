// @vitest-environment jsdom
// W15 (parity E5): the Pacenote browser in Prepare: open a page, Add this page to sources, LinkedIn sections.
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

let shown: string | null = null;
const calls: [string, Record<string, unknown>][] = [];
const invoke = vi.fn(async (cmd: string, a: Record<string, unknown>) => {
  calls.push([cmd, a]);
  if (cmd === "pn_sheet") return { source: { type: "web_page", uri: shown, title: "Team | Lumenfield", path: "C:\\p\\team.txt" } };
  if (a.op === "open") {
    if (String(a.url).startsWith("javascript")) throw "bad_address";
    shown = String(a.url).includes("linkedin") ? "https://www.linkedin.com/in/emily-parker-lf/" : "https://lumenfield.example/team";
    return { ok: true, url: shown };
  }
  if (a.op === "state") return { open: true, url: shown, plan: shown?.includes("linkedin")
    ? { start: shown, kind: "linkedin_profile", offers_sections: true, sections: ["experience", "skills"], steps: [] }
    : { start: shown, kind: "web", offers_sections: false, steps: [] } };
  return { ok: true, pages: 1 };
});
vi.mock("@tauri-apps/api/core", () => ({ invoke: (c: string, a: never) => invoke(c, a) }));
vi.mock("@tauri-apps/api/event", () => ({ listen: async () => () => {} }));

import { BrowserSources } from "../src/browser";
import { translator } from "../src/i18n";
import type { Ctx } from "../src/ctx";

const c = { t: translator("en"), title: "Lumenfield weekly", inCall: false } as unknown as Ctx;
afterEach(() => { cleanup(); calls.length = 0; shown = null; });

describe("Pacenote browser", () => {
  it("opens the first link and adds the page shown as a stored source", async () => {
    const got: unknown[] = [];
    render(<BrowserSources c={c} links={["lumenfield.example/team"]} onPage={(s) => got.push(s)} />);
    fireEvent.click(screen.getByText("Open in Pacenote browser"));
    fireEvent.click(await screen.findByText("Add this page to sources"));
    await screen.findByText("Added to sources: Team | Lumenfield");
    expect(got).toEqual([{ type: "web_page", uri: "https://lumenfield.example/team", title: "Team | Lumenfield", path: "C:\\p\\team.txt" }]);
    expect(calls.map(([cmd, a]) => cmd === "pn_sheet" ? "sheet:" + String(a.cmd) : String(a.op))).toEqual(["open", "state", "capture", "sheet:capture"]);
    expect(calls[2]![1]).toEqual({ op: "capture", sections: [] });
  });

  it("offers a LinkedIn profile's detail pages and reads only the ticked ones; a bad address is named", async () => {
    render(<BrowserSources c={c} links={[]} onPage={() => {}} />);
    const box = screen.getByLabelText("Address for the Pacenote browser");
    fireEvent.change(box, { target: { value: "javascript:alert(1)" } });
    fireEvent.click(screen.getByText("Open in Pacenote browser"));
    await screen.findByText("Type a web address (http or https).");
    fireEvent.change(box, { target: { value: "linkedin.com/in/emily-parker-lf" } });
    fireEvent.click(screen.getByText("Open in Pacenote browser"));
    fireEvent.click(await screen.findByText("Add this page to sources"));
    await screen.findByTestId("browser-plan");
    fireEvent.click(screen.getByLabelText("Skills"));
    fireEvent.click(screen.getByText("Read these pages"));
    await waitFor(() => expect(calls.some(([, a]) => a.op === "capture")).toBe(true));
    expect(calls.find(([, a]) => a.op === "capture")![1]).toEqual({ op: "capture", sections: ["experience"] });
  });
});
