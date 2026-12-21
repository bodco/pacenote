// @vitest-environment jsdom
// B8: the call strip's page (strip.ts): what it shows for the shell's view and what its buttons send.
import { describe, expect, it } from "vitest";
import { buttons, render, type StripView } from "../src/strip";

const keys = { help: "Ctrl+Alt+H", pause: "Ctrl+Alt+P", mute: "Ctrl+Alt+M" };
const rec: StripView = { state: "recording", paused: false, muted: false, canPause: true, lang: "en", keys };

describe("call strip", () => {
  it("has pause, HELP NOW, the microphone and End, named with the person's keys", () => {
    const b = buttons(rec);
    expect(b.map((x) => x.act)).toEqual(["tips", "pause", "help", "mute", "end"]);
    expect(b[1]!.label).toBe("Pause tips (Ctrl+Alt+P)");
    expect(b[2]!.label).toBe("HELP NOW (Ctrl+Alt+H)");
    expect(b.every((x) => !x.disabled)).toBe(true);
    const mine = buttons({ ...rec, keys: { ...keys, help: "Ctrl+Shift+F9" } });
    expect(mine[2]!.label).toBe("HELP NOW (Ctrl+Shift+F9)");
  });

  it("follows the call: paused, muted, not yet recording, Ukrainian", () => {
    const p = buttons({ ...rec, paused: true, muted: true });
    expect([p[1]!.label, p[1]!.on, p[3]!.label, p[3]!.on]).toEqual(["Resume tips (Ctrl+Alt+P)", true, "Turn the microphone on (Ctrl+Alt+M)", true]);
    const starting = buttons({ ...rec, state: "loading_model", canPause: false });
    expect(starting.filter((x) => x.disabled).map((x) => x.act)).toEqual(["pause", "help", "mute"]);
    expect(starting.find((x) => x.act === "end")?.disabled).toBe(false);
    expect(buttons({ ...rec, lang: "uk" })[4]!.label).toBe("Завершити дзвінок");
  });

  it("sends the button's action, and a move from the grip", () => {
    const root = document.createElement("div");
    document.body.append(root);
    const sent: string[] = [];
    render(root, rec, (a) => sent.push(a));
    expect(root.getAttribute("aria-label")).toBe("Call controls");
    root.querySelector<HTMLButtonElement>('[data-act="help"]')!.click();
    root.querySelector<HTMLButtonElement>('[data-act="pause"]')!.click();
    root.querySelector<HTMLButtonElement>('[data-act="end"]')!.click();
    root.querySelector(".grip")!.dispatchEvent(new MouseEvent("mousedown", { button: 0, bubbles: true }));
    expect(sent).toEqual(["help", "pause", "end", "drag"]);
    render(root, { ...rec, state: "standby", canPause: false }, (a) => sent.push(a));
    expect(root.querySelector<HTMLButtonElement>('[data-act="help"]')!.disabled).toBe(true);
    expect(root.querySelector(".mark")!.className).toContain("idle");
  });

  it("offers Start now while the call waits in standby (A15)", () => {
    const b = buttons({ ...rec, state: "standby", canPause: false });
    expect(b.map((x) => x.act)).toEqual(["tips", "go", "help", "mute", "end"]);
    expect([b[1]!.label, b[1]!.disabled]).toEqual(["Start now", false]);
    expect(buttons({ ...rec, state: "standby", lang: "uk" })[1]!.label).toBe("Почати зараз");
    const root = document.createElement("div");
    const sent: string[] = [];
    render(root, { ...rec, state: "standby", canPause: false }, (a) => sent.push(a));
    root.querySelector<HTMLButtonElement>('[data-act="go"]')!.click();
    expect(sent).toEqual(["go"]);
  });
});
