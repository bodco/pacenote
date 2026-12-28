// G8, G9: where a project is kept, on Windows (the Mac's ProjectStoragePage, StorageSwitchWindow and the migration
// screen): the three modes, the check before a move or a switch (the dry run or the switch plan, the organization's
// rule for This Mac only), the move with its progress and the 90-day backfill of the project memory, and Export. The
// core decides and runs the SX3 worker (livetips_m0.sx3_drive through pn_sx3); progress comes as pn://sx3 events.
import { useEffect, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import type { T } from "./i18n";

export type Mode = "local" | "server" | "server_copy";
const MODES: Mode[] = ["local", "server", "server_copy"];
const NAME: Record<Mode, string> = { local: "m1", server: "m2", server_copy: "m3" };
type Plan = { event: string; files?: number; bytes?: number; plan_id?: string; blockers?: string[]; code?: string; remove_files?: number; remove_bytes?: number };
type Answer = { ok: boolean; error?: string; signed_in?: boolean; offline?: boolean; mode?: Mode; kind?: string; refused?: string;
  plan?: Plan | null; answer?: (MoveEnd & { state?: string; reason?: string; code?: string; event?: string }) | null;
  state?: string; reason?: string; files?: number; missing?: number; cancelled?: boolean };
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
    default: return t("storage.toLocal.m", { n, size: s });
  }
}

/** The Mac's words that name the Mac have their own Windows keys (storageWin.*, "this PC"). */
const PC = new Set(["m1.name", "m1.sub", "m2.sub", "m3.name", "migrate.failed", "migrate.then", "orgNoLocal", "toCopy.m", "toCopy.progress", "toLocal.done",
  "toLocal.m", "toServer.m", "toServerFromCopy.m"]);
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

export const pcWords = (t: T): T => (k, v) => t(k.startsWith("storage.") && PC.has(k.slice(8)) ? `storageWin.${k.slice(8)}` : k, v);

function sx3<R = Answer>(op: string, slug: string, args: Record<string, unknown> = {}): Promise<R> {
  return invoke<R>("pn_sx3", { op, slug, args });
}

type Stage = { at: "idle" } | { at: "checking"; to: Mode } | { at: "confirm"; to: Mode; kind: string; plan: Plan }
  | { at: "refused"; text: string } | { at: "running"; to: Mode; kind: string; line: string; graph: string }
  | { at: "result"; text: string; error: boolean; moved?: boolean };

/** The storage part of one project in Settings > Projects. `mode` is projects.json's `storage_mode`. */
export function ProjectStorage({ t: mac, slug, mode, lang = "en", inCall = false, onChanged }:
  { t: T; slug: string; mode: Mode; lang?: string; inCall?: boolean; onChanged?: () => void }) {
  const t = pcWords(mac);
  const [stage, setStage] = useState<Stage>({ at: "idle" });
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
  const problem = (a: Answer) => (a.signed_in === false ? t("storageWin.signIn") : a.offline ? t("storage.serverDown") : a.error ?? "");
  const check = (to: Mode) => {
    setStage({ at: "checking", to });
    sx3("plan", slug, { to }).then((a) => {
      if (a.refused === "org_no_local") { setStage({ at: "refused", text: t("storage.orgNoLocal") }); return; }
      if (!a.ok || !a.plan || !a.kind) { setStage({ at: "refused", text: a.plan?.code ? t("storage.switch.refused") : problem(a) || t("storage.switch.refused") }); return; }
      if ((a.plan.blockers ?? []).length > 0) { setStage({ at: "refused", text: t("storage.switch.refused") }); return; }
      setStage({ at: "confirm", to, kind: a.kind, plan: a.plan });
    }, (e) => setStage({ at: "refused", text: String(e) }));
  };
  const go = (s: Extract<Stage, { at: "confirm" }>) => {
    const move = s.kind === "m1_to_m2" || s.kind === "m1_to_m3";
    setStage({ at: "running", to: s.to, kind: s.kind, line: t(move ? "storage.migrate.progress" : "storage.switch.checking", { done: 0, n: s.plan.files ?? 0 }), graph: "" });
    sx3(move ? "start" : "switch", slug, move ? { to: s.to } : { to: s.to, plan_id: s.plan.plan_id }).then((a) => {
      onChanged?.();
      if (a.ok) {
        const kept = move ? a.answer?.kept_here ?? 0 : 0;
        const done = s.kind === "to_m1" ? t("storage.toLocal.done") : move ? t("storage.migrate.done", { n: s.plan.files ?? 0 }) : t(`storage.${NAME[s.to]}.name`);
        const calls = move ? keptCallsWords(t, a.answer?.kept_calls) : "";
        setStage({ at: "result", error: false, moved: move, text: [done, kept > 0 ? t("storage.migrate.keptHere", { n: kept }) : "", calls].filter(Boolean).join(" ") });
      } else {
        const why = a.answer?.reason ?? a.answer?.code ?? problem(a);
        // PB-438: a move that stopped says why in words; a missing answer keeps the sign-in or offline words
        const words = a.answer ? moveStopWords(t, a.answer) : a.signed_in === false || a.offline ? problem(a) : t("storage.migrate.why.other");
        // PB-438: the files kept here, then the button that is really here (choose the mode again, Move this project)
        const keptCalls = keptCallsWords(t, a.answer?.kept_calls);
        const kept = ((a.answer?.kept_here ?? 0) > 0 ? ` ${t("storage.migrate.keptHere", { n: a.answer?.kept_here ?? 0 })}` : "")
          + (keptCalls ? ` ${keptCalls}` : "");
        const stopped = `${t("storage.migrate.failed", { reason: words })}${kept} ${t("storage.migrate.then")}`;
        setStage({ at: "result", error: true, text: why === "checksum" ? t("storage.switch.checksumFailed") : move ? stopped : t("storage.switch.interrupted") });
      }
    }, (e) => setStage({ at: "result", error: true, text: String(e) }));
  };
  const doExport = () => sx3("export", slug).then((a) => {
    if (a.cancelled) return;
    setExportNote(a.ok ? { error: false, text: a.missing ? t("storage.export.missing", { n: a.missing }) : t("orgcard.saved") }
      : { error: true, text: t("storage.migrate.failed", { reason: a.reason ?? problem(a) }) });
  }, (e) => setExportNote({ text: String(e), error: true }));
  const busy = stage.at === "checking" || stage.at === "running";
  return (
    <fieldset data-testid={`storage-${slug}`}>
      <legend>{t("storage.title")}</legend>
      {MODES.map((m) => (
        <label key={m} className="block">
          <input type="radio" name={`storage-${slug}`} checked={m === mode} disabled={busy || inCall || (m === "server" && mode !== "server")}
            onChange={() => m !== mode && check(m)} />
          {" "}<b>{t(`storage.${NAME[m]}.name`)}</b>
          <span className="muted"> {t(`storage.${NAME[m]}.sub`)}</span>
          {m === "server" && mode !== "server" && <span className="note"> {t("storageWin.m2Later")}</span>}
        </label>
      ))}
      {stage.at === "checking" && <p className="muted">{t("storage.switch.checking")}</p>}
      {stage.at === "refused" && <p className="error" role="alert">{stage.text}</p>}
      {stage.at === "confirm" && (
        <div className="note" role="status">
          {(stage.kind === "m1_to_m2" || stage.kind === "m1_to_m3") && <h3>{t("storage.migrate.dryRun.title")}</h3>}
          <p>{planText(t, stage.kind, stage.plan, lang)}</p>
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
      {mode !== "local" && (
        <p>
          <button disabled={busy} onClick={doExport} title={t("storage.export.sub")}>{t("storage.export.title")}</button>{" "}
          {exportNote && <span className={exportNote.error ? "error" : "note"}>{exportNote.text}</span>}
        </p>
      )}
    </fieldset>
  );
}
