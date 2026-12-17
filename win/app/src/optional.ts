// Contract commands that parallel pipelines add (pn_mic_check, pn_open_privacy_settings: PB-293; pn_engine_info,
// pn_engine_remove: PB-291) may be missing in this build. A missing command is "not available", never an error.
import { invoke } from "@tauri-apps/api/core";

export type Optional<T> = { available: true; value: T } | { available: false };

/** Tauri rejects an unregistered command with a string like `Command pn_x not found`. */
export function isUnknownCommand(err: unknown, cmd: string): boolean {
  const s = String((err as { message?: unknown })?.message ?? err).toLowerCase();
  return s.includes(cmd.toLowerCase()) && /not found|unknown|not registered|no such/.test(s);
}

export async function optional<T>(cmd: string, args?: Record<string, unknown>): Promise<Optional<T>> {
  try {
    return { available: true, value: await invoke<T>(cmd, args) };
  } catch (e) {
    if (isUnknownCommand(e, cmd)) return { available: false };
    throw e;
  }
}
