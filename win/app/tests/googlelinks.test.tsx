// @vitest-environment jsdom
// F1: Settings > Google, Allow reading Google links per account.
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";

const calls: { cmd: string; args: unknown }[] = [];
let answer: unknown = { email: "mike@example.com", links: true };
vi.mock("@tauri-apps/api/core", () => ({
  invoke: async (cmd: string, args?: unknown) => {
    calls.push({ cmd, args });
    if (answer instanceof Error) throw answer.message;
    return answer;
  },
}));

import { GoogleLinksRow } from "../src/GoogleLinks";
import { translator } from "../src/i18n";
import type { Ctx } from "../src/ctx";

const ctx = () => ({ t: translator("en"), lang: "en", report: vi.fn() }) as unknown as Ctx;
afterEach(() => { cleanup(); calls.length = 0; });

describe("Allow reading Google links", () => {
  it("asks for the second consent of that account and says it worked", async () => {
    const done = vi.fn();
    render(<GoogleLinksRow c={ctx()} email="mike@example.com" on={false} done={done} />);
    fireEvent.click(screen.getByRole("button", { name: "Allow reading Google links" }));
    expect(await screen.findByText(/mike@example.com can now read Google Docs/)).toBeTruthy();
    expect(calls[0]).toEqual({ cmd: "pn_google_allow_links", args: { email: "mike@example.com" } });
    expect(done).toHaveBeenCalled();
  });

  it("shows the state without a button once allowed, and a refusal", async () => {
    render(<GoogleLinksRow c={ctx()} email="mike@example.com" on={true} done={() => {}} />);
    expect(screen.getByText(/Reads Google Docs, Sheets and Slides links/)).toBeTruthy();
    expect(screen.queryByRole("button")).toBeNull();
    cleanup();
    answer = { email: "emily@example.com", links: false };
    render(<GoogleLinksRow c={ctx()} email="emily@example.com" on={false} done={() => {}} />);
    fireEvent.click(screen.getByRole("button"));
    expect(await screen.findByText("emily@example.com did not allow reading Google links.")).toBeTruthy();
  });
});
