// @vitest-environment jsdom
// The window's entry (main.tsx) renders with Tauri 2's real shape: __TAURI_INTERNALS__ and its invoke are read-only.
// Since 13d1f62e a write to invoke threw before React rendered and the main window stayed empty; vitest did not see it.
import { describe, expect, it, vi } from "vitest";

vi.mock("../src/App", () => ({ App: () => <p data-testid="app">Pacenote</p> }));

describe("main.tsx", () => {
  it("renders the window when Tauri's invoke is read-only", async () => {
    document.body.innerHTML = '<div id="root"></div>';
    const internals = {};
    Object.defineProperty(internals, "invoke", { value: async () => null });
    Object.defineProperty(window, "__TAURI_INTERNALS__", { value: internals });
    Object.freeze(internals);
    await import("../src/main");
    await vi.waitFor(() => expect(document.querySelector('[data-testid="app"]')).not.toBeNull());
  });
});
