// The strip window's entry (strip.html): the shell's pushes in, the buttons out through pn_strip.
import { invoke } from "@tauri-apps/api/core";
import { render, type StripView } from "./strip";
import "./strip.css";

const root = document.getElementById("strip")!;
const send = (act: string) => {
  invoke("pn_strip", { act }).catch(() => {});
};
(window as unknown as { pnStrip: (v: StripView) => void }).pnStrip = (v) => render(root, v, send);
render(root, { state: "", paused: false, muted: false, canPause: false, lang: "en", keys: {} }, send);
send("ready");
