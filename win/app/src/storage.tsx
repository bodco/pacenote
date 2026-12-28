// G8, G9: where a project is kept, on Windows (the Mac's ProjectStoragePage, StorageSwitchWindow and the migration
// screen): the three modes, the check before a move or a switch (the dry run or the switch plan, the organization's
// rule for This Mac only), the move with its progress and the 90-day backfill of the project memory, and Export. The
// core decides and runs the SX3 worker (livetips_m0.sx3_drive through pn_sx3); progress comes as pn://sx3 events.
import { useEffect, useState } from "react";
import { CopyFiles, Exclusions } from "./storagefiles";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import type { T } from "./i18n";

/** G8 (M2): the shell's refusal of Delete or Change project for a call whose files left this PC (calls.rs
 * KEPT_ON_SERVER) in the window's language, with the way out; any other error as it came. */
export const KEPT_ON_SERVER = "This call is kept on the Pacenote server:";
export function refusalText(t: T, e: unknown): string {
  const s = String(e);
  return s.startsWith(KEPT_ON_SERVER) ? t("storageWin.keptOnServer") : s;
}

export type Mode = "local" | "server" | "server_copy";
const MODES: Mode[] = ["local", "server", "server_copy"];
const NAME: Record<Mode, string> = { local: "m1", server: "m2", server_copy: "m3" };
type Plan = { event: string; files?: number; bytes?: number; expired?: number; plan_id?: string; blockers?: string[]; code?: string; remove_files?: number; remove_bytes?: number };
/** QA live (0.36.1): the reason a switch is refused or stops, in the window's words (the Mac shows one sentence for all). */
const WHY: Record<string, string> = {
  pending_here: "storageWin.why.pendingHere", pending_unknown: "storageWin.why.unknown", org_policy_unknown: "storageWin.why.unknown",
  other_mac_pending: "storageWin.why.otherPc", server_unreadable: "storageWin.why.serverUnreadable", busy: "storageWin.why.busy",
  org_forbids_m1: "storage.orgNoLocal", no_backup_copy: "storageWin.why.backup", call_unfinished: "storageWin.why.unfinished",
};

export function switchWhy(t: (k: string, v?: Record<string, string | number>) => string, codes: string[]): string {
  const k = codes.map((c) => WHY[c]).find(Boolean);
  return k ? t(k) : t("storage.switch.refused");
}

/** Why a move stopped, inside "The move stopped: {reason}." (QA live, 0.36.1: the raw code stood there). */
const MOVE_WHY = new Set(["stopped", "incomplete", "offline", "unauthorized", "forbidden", "quota", "upgrade_required", "uploads_paused",
  "rate_limited", "not_enabled", "needs_fetch", "not_settled", "mode_not_set"]);

export function moveWhy(t: (k: string, v?: Record<string, string | number>) => string, why: string, a?: { pending?: number; flagged?: number } | null): string {
  if (MOVE_WHY.has(why)) return t(`storageWin.why.${why}`, { n: (a?.pending ?? 0) + (a?.flagged ?? 0) });
  return /^[a-z0-9_]+$/.test(why) ? t("storageWin.why.code", { code: why }) : why;
}

type Answer = { ok: boolean; error?: string; unchanged?: boolean; org_set?: boolean; signed_in?: boolean; offline?: boolean; mode?: Mode; kind?: string; refused?: string;
  plan?: Plan | null; answer?: (MoveEnd & { state?: string; reason?: string; code?: string; event?: string; pending?: number; flagged?: number }) | null;
  state?: string; reason?: string; files?: number; missing?: number; cancelled?: boolean;
  unsynced_calls?: number; calls_left?: { call: string; why: string }[]; org_mode?: Mode | null };
type Ev = { slug: string; event: { event: string; files_done?: number; files_total?: number; calls_done?: number; calls_total?: number; state?: string; reason?: string | null; mode?: string; done?: number; total?: number } };

export function size(b: number | undefined, lang = "en"): string {
  const n = b ?? 0;
  const u = lang === "uk" ? ["Б", "КБ", "МБ", "ГБ"] : ["B", "KB", "MB", "GB"];
  let v = n, i = 0;
  while (v >= 1024 && i < u.length - 1) { v /= 1024; i++; }
  return `${i === 0 ? v : v.toFixed(1)} ${u[i]}`;
}

/** What the check before a switch says (the Mac's confirmation texts). */
export function planText(mac: T, kind: string, p: Plan, lang = "en"): string {
  const t = pcWords(mac);
  const s = size(p.bytes, lang), n = p.files ?? 0;
  switch (kind) {
    case "m1_to_m2": return t("storage.toServer.m", { n, size: s });
    case "m1_to_m3": return t("storage.toCopy.m", { n, size: s });
    case "m2_to_m3": return t("storage.toCopyFromServer.m", { size: s });
    case "m3_to_m2": return t("storage.toServerFromCopy.m");
    // QA live (53ddc1eb): the count of all files stood where the expired recordings are counted
    default: return t("storage.toLocal.m", { size: s }) + (p.expired ? " " + t("storageWin.toLocal.expired", { n: p.expired }) : "");
  }
}

/** The Mac's words that name the Mac have their own Windows keys (storageWin.*, "this PC"). */
const PC = new Set(["m1.name", "m1.sub", "m2.sub", "m3.name", "migrate.failed", "migrate.then", "orgNoLocal", "toCopy.m", "toCopy.progress", "toLocal.done",
  "toLocal.m", "toServer.m", "toServerFromCopy.m", "wait.line", "failed.line", "failed.step.files"]);
/** PB-279: the Mac's pause texts (storage.migrate.paused.*), used until win/app/src/i18n/shared.json lists the keys. */
type PausedWords = { call: string; battery: string; metered: string } & Record<string, string>;
const PAUSED_EN: PausedWords = { call: "Paused during a call", battery: "Paused: battery is under 20%", metered: "Paused on a metered network" };
const PAUSED: Record<string, PausedWords> = {
  en: PAUSED_EN,
  uk: { call: "Призупинено на час дзвінка", battery: "Призупинено: заряд батареї нижче 20%", metered: "Призупинено в мережі з обмеженим трафіком" },
};
export function pausedText(t: T, reason: string, lang = "en"): string {
  const k = `storage.migrate.paused.${reason}`;
  const got = t(k);
  const own: PausedWords = PAUSED[lang] ?? PAUSED_EN;
  return got && got !== k ? got : own[reason] ?? own.call;
}

/** G8: a call the move could not send, by its name without the extension and the reason in words. */
// PB-438: every code the move's pass names (sx3/move_calls.py `_code`), each with what to do; an unknown code says
// "not sent yet" in words, never the bare code
const LEFT = new Set(["hidden", "skipped", "other_account", "active", "removed", "deleted_elsewhere", "not_signed_in",
  "offline", "refused", "too_large", "quota", "update_required", "state_unreadable", "unreadable", "not_saved", "call",
  "no_server", "no_file", "not_syncing", "not_registered"]);
export function callLeftText(t: T, c: { call: string; why: string }): string {
  const name = c.call.replace(/(\.app)?\.md$/, "");
  return `${name}: ${t(`storageWin.callLeft.${LEFT.has(c.why) ? c.why : "not_registered"}`)}`;
}

/** PB-438: the engine's end of a move (the final `state` event: `reason` and its counts). */
export type MoveEnd = { reason?: string | null; code?: string; calls?: string[]; call_files?: number; fetch?: number; upload?: number; kept_here?: number; kept_calls?: string[] };

/** PB-438: the calls the person keeps off the server (Don't sync) are never sent; the window names them. */
export function keptCallsWords(t: T, calls: string[] | undefined): string {
  if (!calls || calls.length === 0) return "";
  const list = calls.slice(0, 5).join(", ") + (calls.length > 5 ? ", ..." : "");
  return t("storage.migrate.keptCalls", { n: calls.length, calls: ` (${list})` });
}

/** PB-438: why a move stopped, in words with counts and what to do. Never the bare code ("incomplete", "bad_op"). */
export function moveStopWords(t: T, a: MoveEnd | null | undefined): string {
  const why = a?.reason ?? "";
  if (why === "folder_missing" || why === "folder_unreadable") return t(`storage.migrate.why.${why}`);
  const parts: string[] = [];
  const calls = a?.calls ?? [];
  const list = calls.slice(0, 5).join(", ") + (calls.length > 5 ? ", ..." : "");
  const named = list ? ` (${list})` : "";
  if ((a?.call_files ?? 0) > 0 || calls.length > 0) parts.push(t("storage.migrate.why.calls", { n: calls.length || (a?.call_files ?? 0), calls: named }));
  if ((a?.fetch ?? 0) > 0) parts.push(t("storage.migrate.why.fetch", { n: a?.fetch ?? 0 }));
  if ((a?.upload ?? 0) > 0) parts.push(t("storage.migrate.why.upload", { n: a?.upload ?? 0 }));
  return parts.length ? parts.join("; ") : t("storage.migrate.why.other");
}

/** The end of a move: the engine's counts first (PB-438), else its own reason in the window's words (QA live, 0.36.1). */
const COUNTED = new Set(["", "calls_not_synced", "files_not_uploaded", "files_not_fetched", "folder_missing", "folder_unreadable"]);
export function moveEndWords(t: T, a: MoveEnd & { pending?: number; flagged?: number }): string {
  const counted = (a.calls?.length ?? 0) + (a.call_files ?? 0) + (a.fetch ?? 0) + (a.upload ?? 0) > 0;
  const why = a.reason ?? a.code ?? "";
  if (counted || COUNTED.has(why) || (why === "incomplete" && !((a.pending ?? 0) + (a.flagged ?? 0)))) return moveStopWords(t, a);
  return moveWhy(t, why, a);
}

export const pcWords = (t: T): T => (k, v) => t(k.startsWith("storage.") && PC.has(k.slice(8)) ? `storageWin.${k.slice(8)}` : k, v);

function sx3<R = Answer>(op: string, slug: string, args: Record<string, unknown> = {}): Promise<R> {
  return invoke<R>("pn_sx3", { op, slug, args });
}

type Stage = { at: "idle" } | { at: "checking"; to: Mode } | { at: "confirm"; to: Mode; kind: string; plan: Plan; unsynced: number }
  | { at: "refused"; text: string } | { at: "running"; to: Mode; kind: string; line: string; graph: string }
  | { at: "result"; text: string; error: boolean; left?: string[]; moved?: boolean };

/** The storage part of one project in Settings > Projects. `mode` is projects.json's `storage_mode`. */
type Kept = { ok: boolean; error?: string; others?: number; calls?: Record<string, { id: string; kind: string }[]>; cut?: boolean };

/** G8: What the server keeps of this project, read only (sx3_drive `server_objects`: GET /v1/objects, which never lists
 *  a deleted file). A deleted call is not in the list; nothing is registered, uploaded or changed. */
export function ServerKeeps({ t, slug }: { t: T; slug: string }) {
  const [busy, setBusy] = useState(false);
  const [kept, setKept] = useState<Kept | null>(null);
  const ask = () => {
    setBusy(true);
    sx3<Kept>("server_objects", slug).then((a) => { setKept(a); setBusy(false); },
      (e) => { setKept({ ok: false, error: String(e) }); setBusy(false); });
  };
  const rows = kept?.ok ? Object.entries(kept.calls ?? {}).filter(([, v]) => v.length > 0).sort(([a], [b]) => a.localeCompare(b)) : [];
  return (
    <div data-testid="server-keeps">
      <button disabled={busy} onClick={ask}>{t("storageWin.serverKeeps.button")}</button>
      {kept && !kept.ok && <p className="muted" role="status">{kept.error === "not_on_server" ? t("storageWin.serverKeeps.notOnServer")
        : t("storageWin.serverKeeps.failed", { why: kept.error ?? "" })}</p>}
      {kept?.ok && rows.length === 0 && <p className="muted" role="status">{t("storageWin.serverKeeps.none")}</p>}
      {kept?.ok && rows.length > 0 && <ul role="status">{rows.map(([k, v]) => <li key={k}>{t("storageWin.serverKeeps.call", { call: k, n: v.length })}</li>)}</ul>}
      {kept?.ok && (kept.others ?? 0) > 0 && <p className="muted">{t("storageWin.serverKeeps.others", { n: kept.others ?? 0 })}</p>}
    </div>
  );
}

/** PB-331: the organization's mode of a project, when the server tells it (`org_mode` op). */
type OrgMode = { org_mode?: Mode | null; may_set?: boolean; org_name?: string };

/** ProjectModeChoice.offered: with an organization mode set, only that mode and the current one can be chosen; a person
 * who may set it (`may_set`, PB-455) gets every mode, and the choice sets it for everyone. */
export function orgAllows(org: OrgMode | null, cur: Mode, m: Mode): boolean {
  return !org?.org_mode || org.may_set === true || m === org.org_mode || m === cur;
}

/** ProjectModeChoice.orgLine: the line under the picker of an organization project: the choice applies to everyone, or
 * the organization keeps the project in its mode. "" for a personal project or when neither is told. */
export function orgLineOf(t: T, org: OrgMode | null): string {
  if (!org?.org_name) return "";
  if (org.may_set) return t("storage.org.setsForAll", { org: org.org_name });
  return org.org_mode ? t("storage.org.keeps", { org: org.org_name, mode: t(`storage.${NAME[org.org_mode]}.name`) }) : "";
}

export function ProjectStorage({ t: mac, slug, mode, lang = "en", inCall = false, onChanged, review }:
  { t: T; slug: string; mode: Mode; lang?: string; inCall?: boolean; onChanged?: () => void; review?: Mode }) {
  const t = pcWords(mac);
  const [stage, setStage] = useState<Stage>({ at: "idle" });
  const [org, setOrg] = useState<OrgMode | null>(null);
  useEffect(() => {
    let live = true;
    sx3<Answer & OrgMode>("org_mode", slug).then((a) => { if (live && a.ok) setOrg(a); }, () => undefined);
    return () => { live = false; };
  }, [slug]);
  const orgLine = orgLineOf(t, org);
  // PB-455: the organization's mode, set for everyone by a person who may: saved, or not taken by the server (choose again)
  const [orgNote, setOrgNote] = useState<"saved" | "unsaved" | null>(null);
  const setForAll = (m: Mode) => {
    setOrgNote(null);
    sx3<Answer & { org_mode?: Mode }>("set_org_mode", slug, { to: m }).then((a) => {
      if (a.ok) { setOrg((o) => (o ? { ...o, org_mode: m } : o)); setOrgNote(a.unchanged ? null : "saved"); } else setOrgNote("unsaved");
    }, () => setOrgNote("unsaved"));
  };
  // QA live (53ddc1eb): a move the app's exit cut, and the files that still wait for the server
  const [left, setLeft] = useState<{ move_to?: Mode | null; waiting?: number }>({});
  useEffect(() => {
    let live = true;
    sx3<Answer & { move_to?: Mode | null; waiting?: number }>("status", slug).then((a) => { if (live && a?.ok) setLeft(a); }, () => undefined);
    return () => { live = false; };
  }, [slug, mode]);
  const drop = () => { setLeft((l) => ({ ...l, move_to: null })); sx3("move_drop", slug).catch(() => undefined); };
  const [exportNote, setExportNote] = useState<{ text: string; error: boolean } | null>(null);
  useEffect(() => {
    let off: (() => void) | undefined;
    listen<Ev>("pn://sx3", (m) => {
      if (m.payload.slug !== slug) return;
      const e = m.payload.event;
      setStage((st) => {
        if (st.at !== "running") return st;
        if (e.event === "register_progress") return { ...st, line: t("storage.migrate.registering", { done: e.done ?? 0, n: e.total ?? 0 }) };
        if (e.event === "progress") {
          const k = st.kind === "to_m1" ? "storage.toLocal.progress" : st.kind === "m2_to_m3" ? "storage.toCopy.progress" : "storage.migrate.progress";
          return { ...st, line: t(k, { done: e.files_done ?? 0, n: e.files_total ?? 0 }) };
        }
        if (e.event === "state" && e.state === "paused") return { ...st, line: pausedText(t, e.reason ?? "call", lang) };
        if (e.event === "state" && e.reason === "finishing") return { ...st, line: t("storage.migrate.finishing") };
        if (e.event === "graph_progress") return { ...st, graph: t("storage.migrate.graph", { done: e.calls_done ?? 0, n: e.calls_total ?? 0 }) };
        return st;
      });
    }).then((u) => { off = u; });
    return () => off?.();
  }, [slug]);
  const problem = (a: Answer) => (a.signed_in === false ? t("storageWin.signIn") : a.offline ? t("storage.serverDown")
    : a.error === "org_mode_unknown" ? t("storageWin.orgModeUnknown") : a.error ?? "");
  const check = (to: Mode) => {
    setStage({ at: "checking", to });
    sx3("plan", slug, { to }).then((a) => {
      if (a.refused === "org_no_local") { setStage({ at: "refused", text: t("storage.orgNoLocal") }); return; }
      if (a.refused === "org_mode") { setStage({ at: "refused", text: orgLine || t("storage.switch.refused") }); return; }
      if (a.refused === "org_mode_unknown") { setStage({ at: "refused", text: t("storageWin.orgModeUnknown") }); return; }
      if (!a.ok || !a.plan || !a.kind) { setStage({ at: "refused", text: a.plan?.code ? t("storage.switch.refused") : problem(a) || t("storage.switch.refused") }); return; }
      if ((a.plan.blockers ?? []).length > 0) { setStage({ at: "refused", text: switchWhy(t, a.plan.blockers ?? []) }); return; }
      setStage({ at: "confirm", to, kind: a.kind, plan: a.plan, unsynced: a.unsynced_calls ?? 0 });
    }, (e) => setStage({ at: "refused", text: String(e) }));
  };
  const go = (s: Extract<Stage, { at: "confirm" }>) => {
    const move = s.kind === "m1_to_m2" || s.kind === "m1_to_m3";
    setStage({ at: "running", to: s.to, kind: s.kind, line: t(move ? "storage.migrate.progress" : "storage.switch.checking", { done: 0, n: s.plan.files ?? 0 }), graph: "" });
    sx3(move ? "start" : "switch", slug, move ? { to: s.to } : { to: s.to, plan_id: s.plan.plan_id }).then((a) => {
      onChanged?.();
      if (a.ok && a.org_set === true) { setOrg((o) => (o ? { ...o, org_mode: s.to } : o)); setOrgNote("saved"); }
      if (a.ok && a.org_set === false) setOrgNote("unsaved");
      if (a.ok) {
        const kept = move ? a.answer?.kept_here ?? 0 : 0;
        const done = s.kind === "to_m1" ? t("storage.toLocal.done") : move ? t("storage.migrate.done", { n: s.plan.files ?? 0 }) : t(`storage.${NAME[s.to]}.name`);
        const calls = move ? keptCallsWords(t, a.answer?.kept_calls) : "";
        setStage({ at: "result", error: false, moved: move, text: [done, kept > 0 ? t("storage.migrate.keptHere", { n: kept }) : "", calls].filter(Boolean).join(" ") });
      } else {
        const why = a.answer?.reason ?? a.answer?.code ?? problem(a);
        const left = move && a.calls_left?.length ? a.calls_left.map((c) => callLeftText(t, c)) : undefined;
        // PB-438: a move that stopped says why in words; a missing answer keeps the sign-in or offline words
        const words = a.answer ? moveEndWords(t, a.answer) : a.signed_in === false || a.offline ? problem(a) : t("storage.migrate.why.other");
        // PB-438: the files kept here, then the button that is really here (choose the mode again, Move this project)
        const keptCalls = keptCallsWords(t, a.answer?.kept_calls);
        const kept = ((a.answer?.kept_here ?? 0) > 0 ? ` ${t("storage.migrate.keptHere", { n: a.answer?.kept_here ?? 0 })}` : "")
          + (keptCalls ? ` ${keptCalls}` : "");
        const stopped = `${t("storage.migrate.failed", { reason: left ? t("storageWin.migrate.callsLeft", { n: left.length }) : words })}${kept} ${t("storage.migrate.then")}`;
        setStage({ at: "result", error: true, left, text: why === "checksum" ? t("storage.switch.checksumFailed")
          : why && WHY[why] ? switchWhy(t, [why]) : move ? stopped : t("storage.switch.interrupted") });
      }
    }, (e) => setStage({ at: "result", error: true, text: String(e) }));
  };
  const doExport = () => sx3("export", slug).then((a) => {
    if (a.cancelled) return;
    setExportNote(a.ok ? { error: false, text: a.missing ? t("storage.export.missing", { n: a.missing }) : t("orgcard.saved") }
      : { error: true, text: t("storage.migrate.failed", { reason: moveWhy(t, a.reason ?? problem(a)) }) });
  }, (e) => setExportNote({ text: String(e), error: true }));
  const busy = stage.at === "checking" || stage.at === "running";
  // Waiting for you > Review the move: the check of the waiting mode runs at once
  useEffect(() => { if (review && review !== mode) check(review); }, [review]);
  return (
    <fieldset data-testid={`storage-${slug}`}>
      <legend>{t("storage.title")}</legend>
      {MODES.map((m) => (
        <label key={m} className="option" data-testid={`storage-option-${m}`}>
          <input type="radio" name={`storage-${slug}`} checked={m === mode} disabled={busy || inCall || !orgAllows(org, mode, m)}
            onChange={() => m !== mode && check(m)}
            onClick={() => { if (m === mode && org?.may_set && org.org_mode !== m) setForAll(m); }} />
          {" "}<b>{t(`storage.${NAME[m]}.name`)}</b>
          <span className="muted"> {t(`storage.${NAME[m]}.sub`)}</span>
        </label>
      ))}
      {orgLine && <p className="note" data-testid="storage-org-line">{orgLine}</p>}
      {orgNote === "saved" && <p className="note" role="status" data-testid="storage-org-saved">{t("storageWin.orgModeSaved")}</p>}
      {orgNote === "unsaved" && <p className="error" role="alert" data-testid="storage-org-unsaved">{t("storageWin.orgModeNotSaved")}</p>}
      {stage.at === "idle" && left.move_to && left.move_to !== mode && (
        <div className="note" role="status" data-testid="storage-move-left">
          <p>{t("storage.switch.interrupted")}</p>
          <p>
            <button className="primary" disabled={inCall} onClick={() => check(left.move_to!)}>{t("storageWin.move.continue")}</button>{" "}
            <button onClick={drop}>{t("storageWin.move.drop")}</button>
          </p>
        </div>
      )}
      {mode !== "local" && (left.waiting ?? 0) > 0 && <p className="note" data-testid="storage-waiting">{t("storageWin.waiting", { n: left.waiting ?? 0 })}</p>}
      {stage.at === "checking" && <p className="muted">{t("storage.switch.checking")}</p>}
      {stage.at === "refused" && <p className="error" role="alert">{stage.text}</p>}
      {stage.at === "confirm" && (
        <div className="note" role="status">
          {(stage.kind === "m1_to_m2" || stage.kind === "m1_to_m3") && <h3>{t("storage.migrate.dryRun.title")}</h3>}
          <p>{planText(t, stage.kind, stage.plan, lang)}</p>
          {(stage.kind === "m1_to_m2" || stage.kind === "m1_to_m3") && stage.unsynced > 0 && <p>{t("storageWin.migrate.calls", { n: stage.unsynced })}</p>}
          {(stage.kind === "m1_to_m2" || stage.kind === "m1_to_m3") && <p>{t("storage.migrate.callsFirst")}</p>}
          <p>
            <button className="primary" onClick={() => go(stage)}>{t(stage.kind.startsWith("m1_") ? "storage.migrate.start" : "storage.switch.confirm")}</button>{" "}
            <button onClick={() => setStage({ at: "idle" })}>{t("common.cancel")}</button>
          </p>
        </div>
      )}
      {stage.at === "running" && <p role="status">{stage.line}{stage.graph ? <><br />{stage.graph}</> : null}</p>}
      {stage.at === "result" && stage.moved && (
        // PB-438: a move that ended says so with a check and the number of files
        <div className="note" role="status" data-testid="storage-moved">
          <h3><span aria-hidden="true">✓ </span>{t("storage.migrate.doneTitle")}</h3>
          <p>{stage.text}</p>
        </div>
      )}
      {stage.at === "result" && !stage.moved && <p className={stage.error ? "error" : "note"} role="status">{stage.text}</p>}
      {stage.at === "result" && stage.left && <ul>{stage.left.map((l) => <li key={l}>{l}</li>)}</ul>}
      {mode === "server_copy" && <CopyFiles t={mac} slug={slug} />}
      {mode !== "local" && <ServerKeeps t={t} slug={slug} />}
      <Exclusions t={mac} slug={slug} />
      {mode !== "local" && (
        <p>
          <button disabled={busy} onClick={doExport} title={t("storage.export.sub")}>{t("storage.export.title")}</button>{" "}
          {exportNote && <span className={exportNote.error ? "error" : "note"}>{exportNote.text}</span>}
        </p>
      )}
    </fieldset>
  );
}
