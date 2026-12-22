// The window's sentences about calls, the speech engine and the model, in the chosen language (PB-295). The English
// originals stay in call.ts, choice.ts and setup.ts (their tests are the contract); these take the numbers from the
// same types and say them through the i18n tables.
import type { T } from "./i18n";
import type { CallView, Quality } from "./call";
import { modelLabel, type Choice } from "./choice";
import type { Progress } from "./setup";

export function stateText(t: T, v: CallView): string {
  if (!v.state) return t("call.starting");
  const key = `call.state.${v.state}`;
  const s = t(key);
  return s === key ? v.state.replace(/_/g, " ") : s;
}

export function lagText(t: T, v: CallView): string | null {
  if (v.state !== "recording") return null;
  const n = Math.round(v.queueS);
  if (n >= 5) return t("call.lag", { n });
  return v.behind ? t("call.behind") : null;
}

/// The same order as audioWarning in call.ts (PB-293): blocked by Windows, then digital zeros, then the other side.
export function audioText(t: T, v: CallView): string | null {
  if (v.micAudio === "blocked") return t("call.micBlocked");
  if (v.micAudio === "zeros") return t("call.micZeros");
  return v.callAudio && v.callAudio !== "ok" ? t("call.audio") : null;
}

export function linesText(t: T, n: number): string {
  return n === 1 ? t("call.lines.one") : t("call.lines", { n });
}

export function summaryText(t: T, q: Quality): string {
  const parts = [
    q.minutes < 1 ? t("after.under") : q.minutes === 1 ? t("after.minute") : t("after.minutes", { n: q.minutes }),
    q.lines === 1 ? t("after.line") : t("after.lines", { n: q.lines }),
    q.tips === 1 ? t("after.tip") : t("after.tips", { n: q.tips }),
  ];
  if (q.help_now > 0) parts.push(t("after.helpNow", { n: q.help_now }));
  return t("after.summary", { parts: parts.join(", ") });
}

export function progressText(t: T, p: Progress): string {
  if (p.unit === "B") {
    const pct = p.total > 0 ? Math.min(100, Math.floor((p.done * 100) / p.total)) : 0;
    return t("setup.progress.bytes", { done: (p.done / 1e6).toFixed(1), total: (p.total / 1e6).toFixed(1), pct });
  }
  return t("setup.progress.pkg", { done: Math.min(p.done, p.total), total: p.total });
}

export function progressPercent(p: Progress): number {
  return p.total > 0 ? Math.min(100, Math.floor((p.done * 100) / p.total)) : 0;
}

export function choiceText(t: T, c: Choice): string {
  const name = modelLabel(c.model);
  switch (c.source) {
    case "measured":
      return t("choice.measured", { name });
    case "person":
      return t("choice.person", { name });
    case "pinned":
      return t("choice.pinned", { name });
    default:
      return c.wanted ? t("choice.wanted", { name, wanted: modelLabel(c.wanted) }) : t("choice.default", { name });
  }
}

/** `<project>\live\<folder>\<stem>.md` or the old flat `live\<stem>.md` -> the id `pn_calls_list` uses: the file name. */
export function callIdOf(file: string): string | null {
  const seg = file.split(/[\\/]/).filter(Boolean);
  const at = seg.lastIndexOf("live");
  const rest = seg.length - at - 1;
  return at >= 0 && (rest === 2 || rest === 1) ? (seg[seg.length - 1] ?? null) : null;
}

export function lengthText(t: T, minutes: number | null): string {
  return minutes === null ? "" : t("home.recent.min", { n: minutes });
}
