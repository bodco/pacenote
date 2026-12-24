// @vitest-environment jsdom
// PB-354: Settings > Load mode, Automatic / Full / Light, through the shell's pn_power (load).
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

let saved: string | null = "auto";
const invoke = vi.fn(async (cmd: string, args?: { load?: string }) => {
  if (cmd !== "pn_power") throw new Error(`Command ${cmd} not found`);
  if (args?.load) saved = args.load;
  return { battery: false, slowdown: 5, loadMode: saved };
});
vi.mock("@tauri-apps/api/core", () => ({ invoke: (c: string, a?: never) => invoke(c, a) }));

import { LoadModeCard } from "../src/w15settings";
import { translator } from "../src/i18n";

const t = translator("en");
afterEach(() => { cleanup(); invoke.mockClear(); saved = "auto"; });

describe("Load mode", () => {
  it("shows Automatic by default and saves Light through the shell", async () => {
    render(<LoadModeCard t={t} />);
    const pick = (await screen.findByLabelText(/^Load during calls/)) as HTMLSelectElement;
    expect(pick.value).toBe("auto");
    expect([...pick.options].map((o) => o.textContent)).toEqual(["Automatic", "Full", "Light"]);
    fireEvent.change(pick, { target: { value: "light" } });
    await waitFor(() => expect(invoke).toHaveBeenCalledWith("pn_power", { load: "light" }));
    await waitFor(() => expect(pick.value).toBe("light"));
    expect(screen.getByText(/The speech model stays the same/)).toBeTruthy();
  });

  it("is not shown when the shell has no data folder", async () => {
    saved = null;
    const { container } = render(<LoadModeCard t={t} />);
    await waitFor(() => expect(invoke).toHaveBeenCalled());
    expect(container.textContent).toBe("");
  });
});

describe("Load mode in Ukrainian", () => {
  it("has the same choices", async () => {
    render(<LoadModeCard t={translator("uk")} />);
    const pick = (await screen.findByLabelText(/^Навантаження під час дзвінків/)) as HTMLSelectElement;
    expect([...pick.options].map((o) => o.textContent)).toEqual(["Автоматично", "Повний", "Легкий"]);
  });
});
