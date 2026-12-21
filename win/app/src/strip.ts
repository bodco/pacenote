// B8: the floating call strip (FloatingCallControls.swift on the Mac). The shell pushes its view as
// window.pnStrip(view) and takes the buttons through pn_strip; nothing here keeps the call's state itself.
import { translator, type Lang } from "./i18n";

export type StripView = {
  state: string;
  paused: boolean;
  muted: boolean;
  canPause: boolean;
  lang: Lang;
  keys: Record<string, string>;
};

export type StripButton = { act: "tips" | "pause" | "go" | "help" | "mute" | "end"; label: string; icon: string; disabled: boolean; on: boolean };

const ICONS = {
  tips: '<path d="M4 5h16v10H9l-5 4z"/>',
  pause: '<path d="M7 5h3v14H7zM14 5h3v14h-3z"/>',
  play: '<path d="M8 5l11 7-11 7z"/>',
  mic: '<path d="M12 3a3 3 0 0 1 3 3v6a3 3 0 0 1-6 0V6a3 3 0 0 1 3-3zM6 11a6 6 0 0 0 12 0h-2a4 4 0 0 1-8 0zM11 18h2v3h-2z"/>',
  micOff: '<path d="M12 3a3 3 0 0 1 3 3v6a3 3 0 0 1-6 0V6a3 3 0 0 1 3-3zM6 11a6 6 0 0 0 12 0h-2a4 4 0 0 1-8 0zM11 18h2v3h-2zM4 3l17 17-1.4 1.4L2.6 4.4z"/>',
  end: '<path d="M6 6h12v12H6z"/>',
};

const withKey = (label: string, key?: string) => (key ? `${label} (${key})` : label);

/** The strip's buttons for a view: what each says and whether it can be pressed now. */
export function buttons(v: StripView): StripButton[] {
  const t = translator(v.lang);
  const live = v.state === "recording";
  // W15 (A15): while the call waits in standby the pause place is Start now (control/go), as the Mac strip
  const go: StripButton = { act: "go", label: t("standby.startNow"), icon: ICONS.play, disabled: false, on: false };
  return [
    { act: "tips", label: t("strip.tips"), icon: ICONS.tips, disabled: false, on: false },
    v.state === "standby" ? go : { act: "pause", label: withKey(t(v.paused ? "strip.resume" : "strip.pause"), v.keys.pause), icon: v.paused ? ICONS.play : ICONS.pause, disabled: !v.canPause, on: v.paused },
    { act: "help", label: withKey(t("strip.help"), v.keys.help), icon: "", disabled: !live, on: false },
    { act: "mute", label: withKey(t(v.muted ? "strip.unmute" : "strip.mute"), v.keys.mute), icon: v.muted ? ICONS.micOff : ICONS.mic, disabled: !live, on: v.muted },
    { act: "end", label: t("strip.end"), icon: ICONS.end, disabled: false, on: false },
  ];
}

const svg = (paths: string) => `<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" fill="currentColor">${paths}</svg>`;
const esc = (s: string) => s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]!);

/** Draws the strip into `root`; `send` is the shell's pn_strip. The grip starts a move on press. */
export function render(root: HTMLElement, v: StripView, send: (act: string) => void): void {
  const t = translator(v.lang);
  root.setAttribute("aria-label", t("strip.label"));
  document.documentElement.lang = v.lang;
  const dot = v.paused ? "paused" : v.state === "recording" ? "rec" : "idle";
  const bs = buttons(v);
  const html = (b: StripButton) =>
    `<button type="button" data-act="${b.act}" class="sb sb-${b.act}${b.on ? " on" : ""}" title="${esc(b.label)}" aria-label="${esc(b.label)}"${b.on ? ' aria-pressed="true"' : ""}${b.disabled ? " disabled" : ""}>${b.icon ? svg(b.icon) : "SOS"}</button>`;
  root.innerHTML =
    `<div class="grip" data-act="drag" title="${esc(t("strip.drag"))}" aria-label="${esc(t("strip.drag"))}"><span></span></div>` +
    `<div class="mark ${dot}" aria-hidden="true"></div><div class="sep"></div>` +
    bs.slice(0, 4).map(html).join("") +
    `<div class="sep"></div>` +
    html(bs[4]!);
  root.querySelector<HTMLElement>(".grip")?.addEventListener("mousedown", (e) => {
    if (e.button === 0) send("drag");
  });
  root.querySelectorAll<HTMLButtonElement>("button[data-act]").forEach((b) => b.addEventListener("click", () => send(b.dataset.act!)));
}
