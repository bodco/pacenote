// W4 step 5: what the window says about a running call, from the shell's CallView (status.json numbers and states).
export type CallView = {
  state: string;
  title: string;
  file: string;
  startedAt: string;
  lines: number;
  mic: string;
  systemAudio: string;
  queueS: number;
  behind: boolean;
  callAudio: string | null;
  /// PB-293: "ok", "blocked" (Windows blocks the microphone) or "zeros" (only digital zeros for 60 s).
  micAudio: string | null;
  errors: string[];
};

const STATES: Record<string, string> = {
  loading_model: "Starting: loading the speech model",
  recording: "Recording",
  standby: "Ready: waiting for the call to start",
  stopping: "Ending the call",
  finishing: "Finishing the transcript",
  done: "Done",
  error: "Stopped with an error",
  idle: "Stopped",
  stopped: "Call ended",
};

export function stateLabel(v: CallView): string {
  return STATES[v.state] ?? (v.state ? v.state.replace(/_/g, " ") : "Starting");
}

/// mm:ss (or h:mm:ss) since the recorder's start time; "" before it is known.
export function elapsed(startedAt: string, now: number): string {
  const t = Date.parse(startedAt);
  if (!startedAt || Number.isNaN(t)) return "";
  const s = Math.max(0, Math.floor((now - t) / 1000));
  const two = (n: number) => String(n).padStart(2, "0");
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60);
  return h > 0 ? `${h}:${two(m)}:${two(s % 60)}` : `${m}:${two(s % 60)}`;
}

/// The lag line (decision 05.12): shown once speech waits 5 s or more, or while the core flags it is behind (PB-271).
export function lagLine(v: CallView): string | null {
  if (v.state !== "recording") return null;
  const n = Math.round(v.queueS);
  if (n >= 5) return `The transcript is ${n} s behind`;
  if (v.behind) return "The transcript is behind";
  return null;
}

/// PB-293: Windows blocks the microphone, or the mic gave only digital zeros for 60 s (a quiet room never warns: it is
/// not exact zeros). PB-245: the other side gave only digital zeros for 45 s while the output was in use.
export function audioWarning(v: CallView): string | null {
  if (v.micAudio === "blocked")
    return "Windows blocks the microphone: open Settings > Privacy & security > Microphone and allow desktop apps";
  if (v.micAudio === "zeros") return "The microphone gives no sound at all: check that it is on and not muted";
  if (v.callAudio && v.callAudio !== "ok") return "Can't hear the other side: check the sound output of the call app";
  return null;
}

/// The numbers of the "call ended" line (livetips_m0.quality, row C2); the rest stays in <stem>.quality.json.
export type Quality = { minutes: number; lines: number; tips: number; help_now: number };

const many = (n: number, one: string, more: string) => `${n} ${n === 1 ? one : more}`;

export function qualityLine(q: Quality): string {
  const parts = [q.minutes < 1 ? "under a minute" : many(q.minutes, "minute", "minutes"), many(q.lines, "line", "lines"), many(q.tips, "tip", "tips")];
  if (q.help_now > 0) parts.push(`HELP NOW ${q.help_now}`);
  return `Call ended: ${parts.join(", ")}`;
}
