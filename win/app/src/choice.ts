// The words the Settings screen uses for the model the core picked (asr_choice show -> {model, source, wanted}).
export type Choice = { model: string; source: string; wanted: string | null };

const LABELS: Record<string, string> = {
  "Systran/faster-whisper-small": "Small",
  "Systran/faster-whisper-medium": "Medium",
};

export function modelLabel(repo: string): string {
  return LABELS[repo] ?? repo.split("/").pop() ?? repo;
}

export function describeChoice(c: Choice): string {
  const name = modelLabel(c.model);
  switch (c.source) {
    case "measured":
      return `${name}, chosen by the speed test on this computer`;
    case "person":
      return `${name}, chosen by you`;
    case "pinned":
      return `${name}, set for this call`;
    default:
      return c.wanted
        ? `${name} for now: ${modelLabel(c.wanted)} is not downloaded yet`
        : `${name} (default, the speed test has not run yet)`;
  }
}

// A bench line that says the transcript will fall behind live speech (owner rule 05.12: say it, never swap models).
export function lagsBehind(lines: string[]): boolean {
  return lines.some((l) => l.includes("the transcript will lag behind"));
}
