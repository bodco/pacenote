// B16: Settings > Project memory, the Mac's EvidenceSettingsView in the window. Everything comes from the core
// (livetips_m0.evidence.app through pn_memory): the switch, each project's state, Update now, Pause and Delete.
// The words are the Mac's `mem.*` keys (shared.json). B16, C6: the calls removed from Home (Show again) and the
// project index behind Ask (Reindex now) are Windows words (`memwin.*`).
import { useEffect, useState } from "react";
import { optional } from "./optional";
import { invoke } from "@tauri-apps/api/core";
import type { T } from "./i18n";

export type MemProject = {
  slug: string;
  name: string;
  uid: string;
  last_pass: string | null;
  failed: boolean;
  store?: { last_pass?: string | null; pending_extraction?: number; today?: { usd?: number; pct?: number } };
};
export type MemStatus = { on: boolean; paused: boolean; projects: MemProject[]; orphans: string[]; call_active: boolean };

/** When the project was last brought up to date, as the person reads it (the date only, in their language). */
export function when(iso: string | null | undefined, lang: string): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleString(lang === "uk" ? "uk-UA" : "en-US", { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

export function projectLine(t: T, p: MemProject, lang: string): string {
  if (p.failed) return t("mem.err.update");
  const last = p.store?.last_pass ?? p.last_pass;
  if (!last) return t("mem.p.none");
  return t("mem.p.ready", { when: when(last, lang) });
}

export type IndexStatus = { index: boolean; retry: { failures?: number; next_at?: string; signature?: string } | null };
export type IndexRun = { status: string; log?: string; until?: string };

/** The project index's line: ready, not built yet, waiting after a failure, or stopped until the components change. */
export function indexLine(t: T, s: IndexStatus | null, run: IndexRun | null): string {
  const st = run?.status;
  if (st === "call") return t("memwin.index.call");
  if (st === "stopped" || (s?.retry?.failures ?? 0) > 3) return t("memwin.index.stopped");
  if (st === "wait" || st === "failed" || s?.retry) return t("memwin.index.wait");
  if (st === "no_lt" || st === "no_folder") return t("memwin.index.none");
  return s?.index || st === "done" ? t("memwin.index.ready") : t("memwin.index.none");
}

export const callId = (file: string) => file.replace(/\\/g, "/").split("/").pop() ?? file;

export function summary(t: T, s: MemStatus): string {
  if (!s.on) return t("mem.line.off");
  const done = s.projects.filter((p) => !p.failed && (p.store?.last_pass ?? p.last_pass)).length;
  return t("mem.line.on", { done, total: s.projects.length, today: t("mem.today.none") });
}

export function MemoryCard({ t, lang }: { t: T; lang: string }) {
  const [s, setS] = useState<MemStatus | null | undefined>(undefined);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const load = () =>
    optional<MemStatus>("pn_memory", { op: "status" }).then((r) => setS(r.available ? r.value : null), (e) => { setS(null); setErr(String(e)); });
  const [hidden, setHidden] = useState<{ file: string }[]>([]);
  const [ix, setIx] = useState<IndexStatus | null>(null);
  const [ixRun, setIxRun] = useState<IndexRun | null>(null);
  const loadMore = () => {
    invoke<{ calls: { file: string }[] }>("pn_memory", { op: "hidden" }).then((r) => setHidden(r.calls ?? []), () => {});
    invoke<IndexStatus>("pn_memory", { op: "index_status" }).then(setIx, () => {});
  };
  useEffect(() => { load(); loadMore(); }, []);
  const reindex = () => {
    setBusy("index");
    invoke<IndexRun>("pn_memory", { op: "index" }).then((r) => setIxRun(r), (e) => setIxRun({ status: "failed", log: String(e) }))
      .finally(() => { setBusy(null); loadMore(); });
  };
  const showAgain = (file: string) => {
    setBusy("show:" + file);
    invoke("pn_memory", { op: "hide", args: { id: callId(file), hidden: false } }).catch((e) => setErr(String(e)))
      .finally(() => { setBusy(null); loadMore(); });
  };
  const step = async (op: string, args: Record<string, unknown>, mark: string) => {
    setBusy(mark);
    setErr(null);
    try {
      await invoke("pn_memory", { op, args });
    } catch (e) {
      setErr(String(e));
    }
    setBusy(null);
    load();
  };
  if (s === null && !err) return null; // a build without the command
  return (
    <section className="card" aria-labelledby="h-mem">
      <h2 id="h-mem">{t("mem.title")}</h2>
      <p className="muted">{t("mem.help")}</p>
      {s && (
        <>
          <label className="row">
            <input type="checkbox" checked={s.on} disabled={!!busy} onChange={(e) => step("flag", { on: e.target.checked }, "flag")} />
            <span>{t("mem.switch")}</span>
          </label>
          <p>{summary(t, s)}</p>
          {s.on && s.call_active && <p className="muted">{t("mem.err.call")}</p>}
          {s.on && s.projects.length > 0 && (
            <>
              <h3>{t("mem.projects", { count: s.projects.length })}</h3>
              <ul className="plain">
                {s.projects.map((p) => (
                  <li key={p.slug} className="row">
                    <span className="grow">
                      <strong>{p.name}</strong> <span className="muted">{busy === p.slug ? t("mem.updating", { project: p.name, pct: "" }) : projectLine(t, p, lang)}</span>
                    </span>
                    <button disabled={!!busy} onClick={() => step("tick", { trigger: "index_now", slug: p.slug }, p.slug)}>{t("mem.updateNow")}</button>
                    <button
                      disabled={!!busy}
                      onClick={() => { if (window.confirm(t("mem.delete.confirm", { project: p.name }))) step("delete", { slug: p.slug }, "del:" + p.slug); }}
                    >
                      {t("mem.delete")}
                    </button>
                  </li>
                ))}
              </ul>
              <button disabled={!!busy} onClick={() => step("pause", { on: !s.paused }, "pause")}>{t(s.paused ? "mem.resume" : "mem.pause")}</button>
            </>
          )}
          {s.orphans.length > 0 && <p className="muted">{t("mem.orphans", { count: s.orphans.length })}</p>}
          <div className="row" data-testid="index-row">
            <span className="grow"><strong>{t("memwin.index.title")}</strong> <span className="muted">{indexLine(t, ix, ixRun)}</span></span>
            <button disabled={!!busy} onClick={reindex}>{t("set.reindexNow")}</button>
          </div>
          {hidden.length > 0 && (
            <>
              <h3>{t("memwin.hidden.title", { count: hidden.length })}</h3>
              <ul className="plain" data-testid="hidden-calls">
                {hidden.map((h) => (
                  <li key={h.file} className="row">
                    <span className="grow">{callId(h.file)}</span>
                    <button disabled={!!busy} onClick={() => showAgain(h.file)}>{t("memwin.hidden.show")}</button>
                  </li>
                ))}
              </ul>
            </>
          )}
        </>
      )}
      {err && <p className="error">{err}</p>}
    </section>
  );
}
