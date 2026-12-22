// @vitest-environment jsdom
// W15 (parity E6): What's new on Windows: Home's card after an update, Got it, and the list in Help.
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

let view: unknown = null;
const invoke = vi.fn(async (cmd: string, args?: { op: string }) => {
  if (cmd !== "pn_whats_new") throw new Error(`Command ${cmd} not found`);
  return args!.op === "seen" ? { ok: true, last_seen: "0.35.0" } : view;
});
vi.mock("@tauri-apps/api/core", () => ({ invoke: (c: string, a?: never) => invoke(c, a) }));

import { WhatsNewCard, WhatsNewList } from "../src/whatsnew";
import { translator } from "../src/i18n";

const t = translator("en");
const item = { id: "win_call_page", version: "0.35.0", title: "Everything about a call on one page", body: "Open a call from Home." };
afterEach(() => { cleanup(); invoke.mockClear(); view = null; });

describe("What's new", () => {
  it("Home shows what changed since the last version seen, and Got it saves this one", async () => {
    view = { ok: true, pending: [item], history: [{ version: "0.35.0", items: [item] }], last_seen: "0.34.1" };
    render(<WhatsNewCard t={t} lang="en" />);
    const card = await screen.findByTestId("whatsnew");
    expect(card.textContent).toContain("What's new");
    expect(card.textContent).toContain("Everything about a call on one page");
    expect(invoke).toHaveBeenCalledWith("pn_whats_new", { op: "view", lang: "en" });
    fireEvent.click(screen.getByText("Got it"));
    await waitFor(() => expect(screen.queryByTestId("whatsnew")).toBeNull());
    expect(invoke).toHaveBeenCalledWith("pn_whats_new", { op: "seen", lang: "en" });
  });

  it("a first start or nothing new shows no card; Help lists every version", async () => {
    view = { ok: true, pending: [], history: [{ version: "0.35.0", items: [item] }, { version: "0.34.1", items: [{ ...item, id: "a", title: "Older" }] }], last_seen: "0.35.0" };
    render(<><WhatsNewCard t={t} lang="en" /><WhatsNewList t={t} lang="en" /></>);
    const list = await screen.findByTestId("whatsnew-list");
    expect(screen.queryByTestId("whatsnew")).toBeNull();
    expect(list.textContent).toContain("Version 0.35.0");
    expect(list.textContent).toContain("Older");
  });
});
