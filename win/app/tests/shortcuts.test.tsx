// @vitest-environment jsdom
// B9: the call shortcuts in Settings: keys pressed to the shell's form, saved through pn_shortcut_set, refusals in words.
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { accelOf, modifierOf, refusalText } from "../src/shortcuts";
import { translator } from "../src/i18n";

const calls: { cmd: string; args: unknown }[] = [];
let answer: (cmd: string, args: Record<string, string>) => unknown;
vi.mock("@tauri-apps/api/core", () => ({
  invoke: async (cmd: string, args: Record<string, string>) => {
    calls.push({ cmd, args });
    return answer(cmd, args);
  },
}));

import { ShortcutsCard } from "../src/ShortcutsCard";
import type { Ctx } from "../src/ctx";

const rows = [
  { name: "help", accel: "Ctrl+Alt+H", default: "Ctrl+Alt+H" },
  { name: "pause", accel: "Ctrl+Alt+P", default: "Ctrl+Alt+P" },
  { name: "mute", accel: "Ctrl+Alt+M", default: "Ctrl+Alt+M" },
];
const ctx = (lang: "en" | "uk" = "en") => ({ t: translator(lang), lang }) as unknown as Ctx;
afterEach(() => {
  cleanup();
  calls.length = 0;
});

describe("pressed keys", () => {
  const k = (code: string, m: Partial<Record<"ctrlKey" | "altKey" | "shiftKey" | "metaKey", boolean>> = {}) =>
    accelOf({ code, ctrlKey: false, altKey: false, shiftKey: false, metaKey: false, ...m });
  it("become the shell's form, nothing while only modifiers are down", () => {
    expect(k("KeyJ", { ctrlKey: true, altKey: true })).toBe("Ctrl+Alt+J");
    expect(k("Digit5", { ctrlKey: true, shiftKey: true })).toBe("Ctrl+Shift+5");
    expect(k("F7", { altKey: true, metaKey: true })).toBe("Alt+Win+F7");
    expect(k("H")).toBe("H");
    expect(k("ControlLeft", { ctrlKey: true })).toBeNull();
    expect(k("AltRight", { altKey: true })).toBeNull();
  });
  it("Ctrl+Alt reported as AltGraph (a layout with AltGr letters) still gives Ctrl+Alt", () => {
    // WebView2 on a Ukrainian layout: the J arrives with altKey only, Ctrl was seen going down
    expect(k("KeyJ", { altKey: true })).toBe("Alt+J");
    expect(accelOf({ code: "KeyJ", ctrlKey: false, altKey: true, shiftKey: false, metaKey: false }, new Set(["Ctrl", "Alt"]))).toBe("Ctrl+Alt+J");
    expect(accelOf({ code: "KeyJ", ctrlKey: false, altKey: false, shiftKey: false, metaKey: false, getModifierState: (m) => m === "AltGraph" })).toBe("Ctrl+Alt+J");
    expect(modifierOf("ControlRight")).toBe("Ctrl");
    expect(modifierOf("MetaLeft")).toBe("Win");
    expect(modifierOf("KeyJ")).toBeNull();
  });
  it("a refusal is said in the window's language", () => {
    expect(refusalText(translator("en"), { code: "same", other: "help" }, "Ctrl+Alt+H")).toBe("Ctrl+Alt+H is already the shortcut of HELP NOW.");
    expect(refusalText(translator("en"), { code: "taken", other: null }, "Ctrl+Alt+K")).toContain("Another app already uses Ctrl+Alt+K");
    expect(refusalText(translator("uk"), { code: "weird", other: null }, "x")).toBe("Не вдалося зберегти комбінацію.");
  });
});

describe("Settings card", () => {
  it("changes a shortcut by pressing the new keys", async () => {
    answer = (cmd, a) => (cmd === "pn_shortcuts" ? rows : rows.map((r) => (r.name === a.name ? { ...r, accel: a.accel } : r)));
    render(<ShortcutsCard c={ctx()} />);
    expect(await screen.findByText("Call shortcuts")).toBeTruthy();
    fireEvent.click(screen.getAllByText("Change")[1]!);
    expect(screen.getByText("Press the new keys (Esc to cancel)")).toBeTruthy();
    fireEvent.keyDown(window, { code: "ControlLeft", ctrlKey: true });
    fireEvent.keyDown(window, { code: "AltLeft", altKey: true });
    fireEvent.keyDown(window, { code: "KeyK", altKey: true }); // AltGraph: no ctrlKey on the letter
    await waitFor(() => expect(screen.getByText("Saved: Ctrl+Alt+K.")).toBeTruthy());
    expect(calls.find((c) => c.cmd === "pn_shortcut_set")?.args).toEqual({ name: "pause", accel: "Ctrl+Alt+K" });
    expect(screen.getByText("Ctrl+Alt+K")).toBeTruthy();
    fireEvent.click(screen.getByText("Default"));
    await waitFor(() => expect(calls.filter((c) => c.cmd === "pn_shortcut_set").at(-1)?.args).toEqual({ name: "pause", accel: "Ctrl+Alt+P" }));
  });

  it("reports a conflict and keeps the old shortcut; Esc cancels", async () => {
    answer = (cmd) => {
      if (cmd === "pn_shortcuts") return rows;
      throw { code: "taken", other: null };
    };
    render(<ShortcutsCard c={ctx()} />);
    fireEvent.click((await screen.findAllByText("Change"))[0]!);
    fireEvent.keyDown(window, { code: "KeyL", ctrlKey: true, altKey: true });
    await waitFor(() => expect(screen.getByText("Another app already uses Ctrl+Alt+L. Choose other keys.")).toBeTruthy());
    expect(screen.getByText("Ctrl+Alt+H")).toBeTruthy();
    fireEvent.click(screen.getAllByText("Change")[2]!);
    fireEvent.keyDown(window, { code: "Escape" });
    expect(screen.queryByText("Press the new keys (Esc to cancel)")).toBeNull();
    expect(calls.filter((c) => c.cmd === "pn_shortcut_set")).toHaveLength(1);
  });

  it("is not shown by a build without the command", async () => {
    answer = (cmd) => {
      throw `Command ${cmd} not found`;
    };
    render(<ShortcutsCard c={ctx()} />);
    await new Promise((r) => setTimeout(r, 10));
    expect(screen.queryByTestId("shortcuts")).toBeNull();
  });
});
