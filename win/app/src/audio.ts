// PB-293: the microphone check (src-tauri/src/audio.rs), the contract with the main window (PB-295).
import { invoke } from "@tauri-apps/api/core";

export type Privacy = "allowed" | "denied" | "unknown";

export type MicInput = {
  /// The value a call start takes as micDevice ("uid:<id>").
  id: string;
  name: string;
  isDefault: boolean;
};

export type MicCheck = {
  privacy: Privacy;
  inputs: MicInput[];
  /// Peak of the default input over about 1.5 s in dBFS; null when nothing came or only exact zeros.
  levelDb: number | null;
  outputRunning: boolean;
  /// True when nothing stands in the way; `message` names the first problem otherwise.
  ok: boolean;
  message: string | null;
};

export const micCheck = (): Promise<MicCheck> => invoke<MicCheck>("pn_mic_check");

/// Opens Settings > Privacy & security > Microphone (ms-settings:privacy-microphone).
export const openPrivacySettings = (): Promise<void> => invoke<void>("pn_open_privacy_settings");

/// The level as the window says it: "-23 dB", or "no sound" for exact zeros.
export function levelLabel(levelDb: number | null): string {
  return levelDb === null ? "no sound" : `${Math.round(levelDb)} dB`;
}

/// The default input of the list, or the first one.
export function defaultInput(c: MicCheck): MicInput | null {
  return c.inputs.find((i) => i.isDefault) ?? c.inputs[0] ?? null;
}
