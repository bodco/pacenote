// Access to one call and its comments (team calls, contract v1): the shapes the core answers (livetips_m0.call_share)
// and the rules of the page. Pure: the ticks are one nested level, threads are one level deep, a moment is m:ss.
import type { T } from "./i18n";
import { errorText, type Answer, type Detail } from "./team";

export type AccessLevel = "none" | "open" | "comment" | "edit";
export type Tick = "open" | "comment" | "edit";
export const TICKS: Tick[] = ["open", "comment", "edit"];
const RANK: Record<AccessLevel, number> = { none: 0, open: 1, comment: 2, edit: 3 };
const LEVELS: AccessLevel[] = ["none", "open", "comment", "edit"];

export type AccessRow = { id: string; name: string; level: AccessLevel; reason: "author" | "lead" | "granted"; locked: boolean };
export type Access = { rev: number; can_set: boolean; is_private: boolean; team_level: AccessLevel; people: AccessRow[]; candidates: { id: string; name: string }[] };
export type MyAccess = { level: AccessLevel; can_comment: boolean; can_edit: boolean; can_set: boolean };
export type Kind = "task" | "decision" | "risk";
export type Anchor = { kind: "call" } | { kind: "moment"; at_s: number } | { kind: Kind; ref: string };
export type Visible = "me" | "author" | "all";
export type Comment = { id: string; author_id: string; author: string; text: string; visible_to: Visible; anchor: Anchor; parent_id: string | null;
  created_at: string; edited_at: string | null; mine: boolean };
/** A write's answer: `off` the server has no sharing, `gone` it is not there any more, `conflict` someone was first. */
export type Wrote = Answer & { off?: boolean; gone?: boolean; conflict?: boolean };

/** Edit has Comment and Open in it, Comment has Open. */
export const ticked = (l: AccessLevel, k: Tick) => RANK[l] >= RANK[k];

/** The level after a click on a box: ticking gives that level, unticking the one under it. */
export function afterTick(k: Tick, on: boolean): AccessLevel {
  return on ? k : (LEVELS[RANK[k] - 1] as AccessLevel);
}

/** A person's lowest level: who held the call keeps everything, a lead keeps Comment and can get Edit. */
export function floorOf(p: Pick<AccessRow, "reason" | "locked" | "level">): AccessLevel {
  if (p.reason === "author") return "edit";
  if (p.reason === "lead") return "comment";
  return p.locked ? p.level : "none";
}

export const canTick = (p: AccessRow, k: Tick) => RANK[k] > RANK[floorOf(p)];

/** What a save sends: everyone with more than they have anyway. */
export function grantsOf(people: AccessRow[]): { id: string; level: AccessLevel }[] {
  return people.filter((p) => p.reason !== "author" && RANK[p.level] > RANK[p.reason === "lead" ? "comment" : "none"]).map((p) => ({ id: p.id, level: p.level }));
}

export function dirty(a: Access, b: Access): boolean {
  const s = (x: Access) => JSON.stringify([x.team_level, grantsOf(x.people).map((g) => `${g.id}:${g.level}`).sort()]);
  return s(a) !== s(b);
}

export const sameId = (a: string, b: string) => !!a && a.toLowerCase().replace(/-/g, "") === b.toLowerCase().replace(/-/g, "");

/** 754 -> "12:34", 3723 -> "1:02:03". */
export function clock(s: number): string {
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), x = String(Math.floor(s % 60)).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${x}` : `${m}:${x}`;
}

/** "12:34" -> 754, "1:02:03" -> 3723; null for anything else and past the end of the call. */
export function moment(text: string, duration = 0): number | null {
  const m = /^\s*(?:(\d{1,2}):)?(\d{1,3}):([0-5]\d)\s*$/.exec(text);
  if (!m || (m[1] && Number(m[2]) > 59)) return null;
  const s = Number(m[1] ?? 0) * 3600 + Number(m[2]) * 60 + Number(m[3]);
  return duration > 0 && s > duration ? null : s;
}

export type Thread = { top: Comment; replies: Comment[] };
/** The comments with their replies; a reply whose first comment I cannot see stands alone. */
export function threads(items: Comment[]): Thread[] {
  const ids = new Set(items.filter((c) => !c.parent_id).map((c) => c.id));
  return items.filter((c) => !c.parent_id || !ids.has(c.parent_id)).map((top) => ({ top, replies: items.filter((c) => c.parent_id === top.id) }));
}

export function lineOf(d: Detail, a: Anchor): string {
  if (a.kind === "call" || a.kind === "moment") return "";
  const rows = a.kind === "task" ? d.tasks : a.kind === "decision" ? d.decisions : d.risks;
  return rows.find((r) => r.id === a.ref)?.text ?? "";
}

export function anchorText(t: T, d: Detail, a: Anchor): string {
  if (a.kind === "call") return "";
  if (a.kind === "moment") return t("share.at", { time: clock(a.at_s) });
  const text = lineOf(d, a);
  return text ? `${t(`share.kind.${a.kind}`)}: ${text}` : t(`share.kind.${a.kind}`);
}

/** Who sees a comment, in words. `holder`: I held the call, so "the writer and me" names the writer. */
export function seenBy(t: T, c: Comment, holder: boolean, author: string): string {
  if (c.visible_to === "me") return t("share.see.me");
  if (c.visible_to === "all") return t("share.see.all");
  return t("share.see.two", { name: (holder ? c.author : author) || t("team.someone") });
}

/** What a writer may choose: me or the person who held the call; that person, me or everyone. */
export const choices = (holder: boolean): Visible[] => (holder ? ["all", "me"] : ["author", "me"]);

export function shareError(t: T, a: Wrote): string {
  if (a.off) return t("share.err.off");
  if (a.gone) return t("share.err.gone");
  if (a.error === "comments_full") return t("share.err.full");
  if (a.error === "items_full") return t("share.err.items");
  if (a.error === "has_replies") return t("share.err.replies");
  if (a.conflict) return t("share.err.conflict");
  if (a.code === 403) return t("share.err.denied");
  return errorText(t, a);
}

export const STATUS: Record<Kind, string[]> = { task: ["open", "done", "dropped"], decision: ["made", "proposed", "reverted"], risk: ["open", "closed"] };
